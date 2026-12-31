"""10분마다 실행 (launchd, scripts/install_alerts.sh): 이례적 변동 알림 + 미국 지표 발표 AI 해석.

1) 이례적 변동 휴대폰 알림 (텔레그램 봇)
- 데일리 브리핑 카드 항목 중 오늘 변화가 평소 하루 변동의 Z_ALERT배(⚡와 같은 기준) 이상이면 보낸다
- 같은 항목·같은 기준일·같은 방향은 한 번만 (.cache/alert_state.json)
- 시간대 제한 없이 생기는 즉시 보냄 (미국장 새벽 변동 포함)
- .env에 TELEGRAM_BOT_TOKEN·TELEGRAM_CHAT_ID가 없으면 보내지 않는다
2) 🧠 발표 해석 (data/release_insight.py): 중요 지표 발표 30분 뒤 한 번 claude -p 로 해석 → 화면·텔레그램
3) 미 국채 2년·10년 큰 변동 (data/rate_alerts.py): 하루 ±8/12/16bp, 30분 ±4bp, 10Y−2Y 하루 ±6bp
   (이 세 항목은 1)의 이례적 변동 점검에서 뺀다)
4) 🏛️ FOMC 성명서 변화 요약 · 🗣️ 연준 인사 발언 판정 (data/fed_comms.py): 새로 나오면 claude -p 로 정리 → 화면·텔레그램
4-0) 🎙️ FOMC 기자회견 (data/fomc_presconf.py): 연준 녹취록 PDF → 개회 발언 요약, 최종본이 오면 질의응답 요약
4-0-1) 📜 FOMC 의사록 (data/fomc_minutes.py): 연준 보도자료 피드 → 의사록 AI 요약
4-1) 🇺🇸 베센트 재무장관 발언 (data/treasury_comms.py): 재무부 공식 발언·성명·증언·통화 요약 중 시장 관련만
4-2) 🗓️ 이번 주 일정 (data/week_ahead.py): 일요일 20:00 KST 미국 지표(중요도 높음·중간)·연준 인사·국채 입찰·국내 일정
5) 🧭 10년물 AI 판단 (data/bond_view_schedule.py): 토요일 정기 + CPI·고용·PCE·FOMC·10년물 급변 다음 날 아침만
6) 📝 주간 채권·매크로 리뷰 (data/weekly_review.py): 토요일 09:00(KST) 이후 그 주 초안 작성 → 화면·텔레그램·collected/weekly/
※ 1)·2)·3)·4)·4-1)·4-2)·6)은 TELEGRAM_CHANNEL_ID(내 채널)가 있으면 채널에도 올림 (대시보드 주소 없이)

  python alerts.py            # 점검 후 보냄
  python alerts.py --test     # 테스트 메시지 1건
  python alerts.py --test-channel  # 내 채널(TELEGRAM_CHANNEL_ID)에 테스트 메시지 1건
  python alerts.py --chat-id  # 봇에게 말을 건 내 채팅 id 찾기
"""
import json
import logging
import re
import sys
import warnings
from datetime import datetime

warnings.filterwarnings("ignore")
logging.getLogger("streamlit").setLevel(logging.ERROR)
import streamlit.runtime.caching.cache_data_api  # noqa: E402,F401  (아래 경고 로거를 먼저 만들어 두고 끔)
logging.getLogger("streamlit.runtime.caching.cache_data_api").disabled = True

import requests  # noqa: E402

import config  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("alerts")
STATE = config.CACHE_DIR / "alert_state.json"
RATE_KEYS = {"us2y", "us10y", "us2s10s"}
DASHBOARD_URL = config.DASHBOARD_URL  # 휴대폰에서 바로 열 주소 (.env, 예: Tailscale 주소)


def send(text: str, chat_id: str | None = None) -> None:
    """텔레그램 전송. '<b>'로 시작하는 글은 HTML 서식(첫 줄 굵게)으로 보냄 — 만드는 쪽에서 나머지 글자는 html.escape.
    서식 오류(400)면 태그를 지운 일반 글로 한 번 더 보냄."""
    data = {"chat_id": chat_id or config.TELEGRAM_CHAT_ID, "text": text, "disable_web_page_preview": "true"}
    if text.startswith("<b>"):
        data["parse_mode"] = "HTML"
    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    r = requests.post(url, timeout=15, data=data)
    if r.status_code == 400 and "parse_mode" in data:
        import html
        data.pop("parse_mode")
        data["text"] = html.unescape(re.sub(r"</?b>", "", text))
        r = requests.post(url, timeout=15, data=data)
    r.raise_for_status()


def send_channel(text: str) -> None:
    """내 채널(TELEGRAM_CHANNEL_ID)에 올림. 실패해도 개인 알림·저장은 그대로 (로그만)."""
    try:
        send(text, config.TELEGRAM_CHANNEL_ID)
    except Exception as e:
        log.warning(f"채널 전송 실패: {e}")


def alert_text(snap: dict) -> str:
    rate = snap["kind"] in ("rate", "spread")
    chg = f"{snap['chg'] * 100:+.1f}bp" if rate else f"{snap['pct']:+.2f}%"
    last = f"{snap['last']:.3f}%" if rate else f"{snap['last']:,.2f}"
    up = snap["z"] > 0
    return (f"⚡ {snap['label']} 이례적 {'상승' if up else '하락'} {chg} ({last})\n"
            f"평소 하루 변동의 {abs(snap['z']):.1f}배 · 기준 {snap['asof']:%m/%d %H:%M}")


def check(now: datetime | None = None, channel=None) -> list[str]:
    from data.market import SUMMARY_ITEMS, get_snapshot
    from ui import Z_ALERT
    now = now or datetime.now()
    try:
        sent = set(json.loads(STATE.read_text()))
    except Exception:
        sent = set()
    out, new_keys = [], []
    for key in SUMMARY_ITEMS:
        if key in RATE_KEYS:  # 미 2년·10년·10Y−2Y는 금리 전용 알림(data/rate_alerts.py)이 맡음
            continue
        try:
            snap = get_snapshot(key)
        except Exception:
            continue
        if not snap or snap["z"] != snap["z"] or abs(snap["z"]) < Z_ALERT:
            continue
        k = f"{key}:{snap['asof']:%Y-%m-%d}:{'+' if snap['z'] > 0 else '-'}"
        if k not in sent:
            out.append(alert_text(snap))
            new_keys.append(k)
    if out:
        body = "\n\n".join(out)
        send(body + (f"\n\n📊 {DASHBOARD_URL}" if DASHBOARD_URL else ""))
        if channel:  # 내 채널: 대시보드 주소(사설) 없이
            channel(body)
        STATE.write_text(json.dumps(sorted(sent | set(new_keys))[-300:]))
        log.info(f"알림 {len(out)}건 보냄: {', '.join(new_keys)}")
    return out


def main() -> int:
    telegram = bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID)
    if "--chat-id" in sys.argv and config.TELEGRAM_BOT_TOKEN:
        r = requests.get(f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/getUpdates", timeout=15).json()
        ids = {(u["message"]["chat"]["id"], u["message"]["chat"].get("first_name", ""))
               for u in r.get("result", []) if "message" in u}
        print(ids or "봇에게 아무 메시지나 먼저 보낸 뒤 다시 실행하세요")
        return 0
    if "--test-channel" in sys.argv and telegram and config.TELEGRAM_CHANNEL_ID:
        send(f"✅ Macro Desk 채널 연결 확인 ({datetime.now():%m/%d %H:%M})", config.TELEGRAM_CHANNEL_ID)
        print("채널에 테스트 메시지를 보냈습니다")
        return 0
    if "--test" in sys.argv and telegram:
        send(f"✅ Macro Desk 알림 연결 확인 ({datetime.now():%m/%d %H:%M})" + (f"\n📊 {DASHBOARD_URL}" if DASHBOARD_URL else ""))
        print("테스트 메시지를 보냈습니다")
        return 0
    failed = False
    channel = send_channel if telegram and config.TELEGRAM_CHANNEL_ID else None
    if telegram:
        try:
            check(channel=channel)
        except Exception as e:
            log.exception(f"알림 점검 실패: {e}")
            failed = True
        try:
            from data.rate_alerts import check_and_send
            check_and_send(send, DASHBOARD_URL, log=log, channel=channel)
        except Exception as e:
            log.exception(f"금리 알림 실패: {e}")
            failed = True
    try:  # 발표 해석은 텔레그램 설정이 없어도 만들어 화면에 둔다
        from data.release_insight import check_and_run
        check_and_run(send=send if telegram else None, log=log, channel=channel)
    except Exception as e:
        log.exception(f"발표 해석 실패: {e}")
        failed = True
    try:  # 🏛️ FOMC 성명서 비교 요약 · 🗣️ 연준 인사 발언 판정 (data/fed_comms.py)
        from data import fed_comms
        from data.macro_regime import fomc_meetings
        fed_comms.check_statement(fomc_meetings(), send=send if telegram else None, log=log, channel=channel)
        fed_comms.check_reaction(fomc_meetings(), send=send if telegram else None, log=log, channel=channel)
        fed_comms.check_speeches(send=send if telegram else None, log=log, channel=channel)
    except Exception as e:
        log.exception(f"연준 커뮤니케이션 점검 실패: {e}")
        failed = True
    try:  # 🎙️ FOMC 기자회견 녹취록: 개회 발언 → 질의응답 (data/fomc_presconf.py)
        from data import fomc_presconf
        from data.macro_regime import fomc_meetings
        fomc_presconf.check(fomc_meetings(), send=send if telegram else None, log=log, channel=channel)
    except Exception as e:
        log.exception(f"FOMC 기자회견 점검 실패: {e}")
        failed = True
    try:  # 📜 FOMC 의사록 (회의 3주 뒤 14:00 ET, 늦게 깨도 공개 후 7일 안이면 보냄 — data/fomc_minutes.py)
        from data import fomc_minutes
        fomc_minutes.check(send=send if telegram else None, log=log, channel=channel)
    except Exception as e:
        log.exception(f"FOMC 의사록 점검 실패: {e}")
        failed = True
    try:  # 🇺🇸 베센트 재무장관 공식 발언·성명·증언·통화 요약 (data/treasury_comms.py)
        from data import treasury_comms
        treasury_comms.check(send=send if telegram else None, log=log, channel=channel)
    except Exception as e:
        log.exception(f"재무장관 발언 점검 실패: {e}")
        failed = True
    try:  # 🌐 FinancialJuice식 ACTUAL 실제치 글 모으기 (marketfeed 채널 — 해외 지표 실제치, Nasdaq 차단 대체, data/fjuice_macro.py)
        from data import fjuice_macro
        fjuice_macro.collect()
    except Exception as e:
        log.exception(f"marketfeed 실제치 수집 실패: {e}")
    try:  # 📅 미국 대형주 실적 날짜 (Yahoo, 6시간마다 · 화면은 받아 둔 파일만 읽음 — data/earnings.py)
        from data import earnings
        earnings.refresh()
    except Exception as e:
        log.exception(f"실적 날짜 수집 실패: {e}")
    try:  # 🇰🇷 한국 지표 실제치: ECOS 새 값 확인 (data/ecos.py)
        from data import ecos
        for r in ecos.check():
            log.info(f"ECOS 새 값: {r['key']} {r['period']} {r['actual']}")
    except Exception as e:
        log.exception(f"ECOS 점검 실패: {e}")
    try:  # 🗓️ 이번 주 일정 (일요일 20:00 KST, data/week_ahead.py)
        from data import week_ahead
        week_ahead.check(send=send if telegram else None, channel=channel, log=log)
    except Exception as e:
        log.exception(f"주간 일정 실패: {e}")
        failed = True
    try:  # 🧭 10년물 AI 판단: 주간 정기(토) + 이벤트(CPI·고용·PCE·FOMC·10년물 급변) — 주간 리뷰보다 먼저 (리뷰가 인용)
        from data.bond_view_schedule import check_and_run as bond_view
        bond_view(log=log)
    except Exception as e:
        log.exception(f"10년물 판단 실패: {e}")
        failed = True
    try:  # 📝 주간 채권·매크로 리뷰 (토요일 09:00 이후, data/weekly_review.py)
        from data.weekly_review import check_and_run as weekly_review
        weekly_review(send=send if telegram else None, log=log,
                      channel=channel)
    except Exception as e:
        log.exception(f"주간 리뷰 실패: {e}")
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
