"""⚡ 발표 속보: 중요 지표 실제치가 나오면 AI 없이 숫자만 바로 텔레그램(개인 + 내 채널)으로 보낸다.

- 대상: 🧠 발표 해석과 같은 중요 지표(data/release_insight.TRIGGERS) — CPI·PCE·고용·실업률·GDP·소매판매·PPI·JOLTS·ISM
  + 시간당 임금(전월비·전년비) · ADP 민간 고용(월간·주간) · 실업수당 청구(신규·계속) · S&P PMI (제조업·서비스업·종합)
- 실제치: Nasdaq 캘린더 + 원 발표처 직접(BLS·BEA·Census·ISM·ADP, 실업수당은 FRED — data/consensus.fetch_day)
- 같은 행은 한 번만 (.cache/release_flash_state.json). 같은 시각 지표가 따로 나오면(ISM만 늦게 등) 나온 것부터 보냄
- 발표 후 STALE(60분)이 지난 행은 보내지 않음 (맥이 잠들었다 깬 뒤 옛 속보가 몰려가지 않게)
- 30분 뒤 🧠 발표 해석은 그대로 따로 나감
실행: flash.py (launchd 1분 간격, 발표 시간대에만 실제 점검)
"""
import html
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import config

NY = ZoneInfo("America/New_York")
KST = ZoneInfo("Asia/Seoul")
STATE = config.CACHE_DIR / "release_flash_state.json"
STALE = timedelta(minutes=60)
NAME_KO = {
    "cpi": "CPI", "core cpi": "근원 CPI", "pce price index": "PCE 물가", "core pce price index": "근원 PCE 물가",
    "nonfarm payrolls": "비농업 고용", "unemployment rate": "실업률", "gdp": "GDP", "retail sales": "소매판매",
    "ppi": "PPI", "core ppi": "근원 PPI", "jolts job openings": "JOLTS 구인건수",
    "ism manufacturing pmi": "ISM 제조업 PMI", "ism non-manufacturing pmi": "ISM 서비스업 PMI",
    "ism services pmi": "ISM 서비스업 PMI",
    "average hourly earnings": "시간당 임금 (전월비)", "average hourly earnings (yoy)": "시간당 임금 (전년비)",
    "adp nonfarm employment change": "ADP 민간 고용", "adp employment change weekly": "ADP 주간 고용 (4주 평균)",
    "s&p global services pmi": "S&P 서비스업 PMI",
    "s&p global manufacturing pmi": "S&P 제조업 PMI", "s&p global composite pmi": "S&P 종합 PMI",
    "initial jobless claims": "신규 실업수당 청구", "continuing jobless claims": "계속 실업수당 청구",
    "michigan consumer sentiment": "미시간대 소비자심리", "michigan 1-year inflation expectations": "미시간대 1년 기대인플레",
    "michigan 5-year inflation expectations": "미시간대 5년 기대인플레",
}
# 🧠 해석 대상(TRIGGERS) 외에 속보에만 더하는 지표: 고용 보고서의 임금, ADP 민간 고용(08:15 ET), S&P PMI 제조업·서비스업·종합(09:45 ET)
EXTRA = {"average hourly earnings", "average hourly earnings (yoy)", "adp nonfarm employment change",
         "initial jobless claims", "continuing jobless claims",  # 실업수당 청구 (목 08:30 ET, FRED에서 직접)
         "adp employment change weekly",  # ADP 주간 NER Pulse (화 08:15 ET, 4주 평균 주당 증감, 자료실에서 직접)
         "s&p global services pmi", "s&p global manufacturing pmi", "s&p global composite pmi",
         # 미시간대 소비자심리·기대인플레 (10:00 ET, 월 2회 예비·확정) — 속보만, AI 해석 없음
         "michigan consumer sentiment", "michigan 1-year inflation expectations", "michigan 5-year inflation expectations",
         # FOMC 기준금리 결정 (14:00 ET, 연준 성명서에서 직접) — 속보만, 성명서 요약·시장 반응은 🏛️ 메시지(data/fed_comms.py)
         "fed interest rate decision"}
# 전월비·전년비가 같은 이름으로 두 줄 오는 지표 → 이전치 절댓값이 작은 쪽이 전월비
DUAL = {"cpi", "core cpi", "ppi", "core ppi", "pce price index", "core pce price index", "retail sales",
        "average hourly earnings"}


# 속보 대상은 아니지만 금리 알림 '그 시각 발표' 등에 나오는 지표의 한글 이름 (Nasdaq 지표명, 소문자)
OTHER_KO = {
    "average weekly hours": "주당 근로시간", "private nonfarm payrolls": "민간 고용", "government payrolls": "정부 고용",
    "manufacturing payrolls": "제조업 고용", "participation rate": "경제활동참가율", "u6 unemployment rate": "U-6 실업률",
    "continuing jobless claims": "계속 실업수당 청구", "jobless claims 4-week avg.": "실업수당 청구 4주 평균",
    "challenger job cuts": "챌린저 감원", "pce prices": "PCE 물가 (분기)", "core pce prices": "근원 PCE 물가 (분기)",
    "gdp price index": "GDP 물가지수", "personal income": "개인소득", "personal spending": "개인지출",
    "real personal consumption": "실질 개인소비", "core durable goods orders": "근원 내구재 주문",
    "factory orders": "공장 주문", "construction spending": "건설 지출",
    "ism manufacturing prices": "ISM 제조업 가격",
    "ism non-manufacturing prices": "ISM 서비스업 가격", "ism manufacturing employment": "ISM 제조업 고용",
    "ism non-manufacturing employment": "ISM 서비스업 고용", "ism manufacturing new orders index": "ISM 제조업 신규주문",
    "ism non-manufacturing new orders": "ISM 서비스업 신규주문", "michigan consumer expectations": "미시간대 기대지수",
    "michigan current conditions": "미시간대 현재여건", "atlanta fed gdpnow": "애틀랜타 연은 GDPNow",
    "crude oil inventories": "원유 재고", "natural gas storage": "천연가스 재고",
    "fed interest rate decision": "연준 기준금리 (상단)", "fomc statement": "FOMC 성명서",
    "fomc press conference": "FOMC 기자회견", "fomc economic projections": "FOMC 경제전망",
    "interest rate projection - current": "점도표 올해 말", "interest rate projection - 1st yr": "점도표 내년 말",
    "interest rate projection - 2nd yr": "점도표 2년 뒤", "interest rate projection - 3rd yr": "점도표 3년 뒤",
    "interest rate projection - longer": "점도표 장기",
}


def ko_name(event_name: str) -> str:
    """Nasdaq 지표명 → 한글 (속보용 이름 → 서프라이즈 표 이름 → 기타 → 없으면 원문)."""
    from data.surprise import INDICATORS
    key = event_name.strip().lower()
    return (NAME_KO.get(key) or (INDICATORS[key][0] if key in INDICATORS else None)
            or OTHER_KO.get(key) or event_name.strip())


def in_window(now: datetime) -> bool:
    """미 동부 평일 08:10~12:30 (ADP 8:15 · 8:30 · S&P PMI 9:45 · 10:00 발표 + 늦게 올라오는 값 여유)."""
    t = now.astimezone(NY)
    return t.weekday() < 5 and "08:10" <= f"{t:%H:%M}" < "12:30"


def _blank(v) -> bool:
    return (v or "").replace("&nbsp;", "").strip() == ""


def _labels(group: list[dict]) -> dict[int, str]:
    """행 id → 표시 이름 (전월비/전년비 구분 포함)."""
    from data.consensus import parse_value
    out, by_name = {}, {}
    for r in group:
        by_name.setdefault(r["eventName"].strip().lower(), []).append(r)
    for name, rs in by_name.items():
        ko = ko_name(rs[0]["eventName"])
        if name in DUAL and len(rs) == 2:
            ko = ko.replace(" (전월비)", "")  # 시간당 임금: 이름에 붙은 (전월비)를 떼고 둘로 나눔
            rs = sorted(rs, key=lambda r: abs(parse_value(r.get("previous")) or 0))
            out[id(rs[0])], out[id(rs[1])] = f"{ko} (전월비)", f"{ko} (전년비)"
        else:
            for r in rs:
                out[id(r)] = ko
    return out


def fed_line(r: dict) -> str:
    """FOMC 결정: '• 연준 기준금리 4.00% ~ 4.25% (25bp 인상) (예상 4.00% ~ 4.25%) = 부합'.
    범위는 성명서 값(r['range']), 없으면(Nasdaq 값) 상단 − 0.25%p. 변화는 Nasdaq 이전 상단 대비."""
    from data.consensus import parse_value
    hi, c, prev = parse_value(r.get("actual")), parse_value(r.get("consensus")), parse_value(r.get("previous"))
    lo, hi = r.get("range") or (hi - 0.25, hi)
    move = ""
    if prev is not None:
        bp = round((hi - prev) * 100)
        move = f" ({abs(bp)}bp {'인상' if bp > 0 else '인하'})" if bp else " (동결)"
    verdict = "" if c is None else " ▲상회" if hi > c + 1e-9 else " ▼하회" if hi < c - 1e-9 else " = 부합"
    src = f" [{r['source']}]" if r.get("source") else ""
    cons = f" (예상 {c - 0.25:.2f}% ~ {c:.2f}%)" if c is not None else ""  # 예상은 상단만 옴 → 범위 = 상단 − 0.25%p
    return f"• 연준 기준금리 {lo:.2f}% ~ {hi:.2f}%{move}{cons}{verdict}{src}"


def line(label: str, r: dict) -> str:
    from data.consensus import parse_value
    if (r.get("eventName") or "").strip().lower() == "fed interest rate decision":
        return fed_line(r)
    a, c = parse_value(r.get("actual")), parse_value(r.get("consensus"))
    cons, prev = (r.get("consensus") or "").strip(), (r.get("previous") or "").replace("&nbsp;", "").strip()
    meta = " · ".join(x for x in (f"예상 {cons}" if cons else "", f"이전 {prev}" if prev else "") if x)
    verdict = "" if a is None or c is None else " ▲상회" if a > c + 1e-9 else " ▼하회" if a < c - 1e-9 else " = 부합"
    src = f" [{r['source']}]" if r.get("source") else ""
    return f"• {label} {r['actual'].strip()}" + (f" ({meta})" if meta else "") + verdict + src


def check(now: datetime | None = None, send=None, channel=None, url: str = "", log=None) -> list[str]:
    """새로 나온 중요 지표 속보를 보내고 보낸 메시지 목록을 돌려준다."""
    from data.consensus import fetch_day
    from data.release_insight import TRIGGERS
    now = (now or datetime.now(NY)).astimezone(NY)
    try:
        sent = set(json.loads(STATE.read_text()))
    except Exception:
        sent = set()
    rows = fetch_day(now.date())
    by_time: dict[str, list[dict]] = {}
    for r in rows:
        gmt = (r.get("gmt") or "").strip()
        if ":" in gmt and r["eventName"].strip().lower() in TRIGGERS | EXTRA:
            by_time.setdefault(gmt, []).append(r)
    msgs, new = [], []
    for gmt, group in sorted(by_time.items()):
        h, m = map(int, gmt.split(":"))
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if not (t <= now <= t + STALE):
            continue
        order = list(NAME_KO)  # 표시 순서: 헤드라인 지표 먼저 (Nasdaq은 알파벳순)
        group = sorted(group, key=lambda r: order.index(r["eventName"].strip().lower())
                       if r["eventName"].strip().lower() in order else len(order))
        labels = _labels(group)
        lines = []
        for r in group:
            key = f"{t:%Y-%m-%d %H:%M}|{labels[id(r)]}"
            if _blank(r.get("actual")) or key in sent:
                continue
            lines.append(line(labels[id(r)], r))
            new.append(key)
        if lines:
            msgs.append(f"<b>⚡ 발표 속보 · {t.astimezone(KST):%m/%d %H:%M} KST</b>\n"  # 첫 줄 굵게 (HTML)
                        + "\n".join(html.escape(x) for x in lines))
    if not msgs:
        return []
    body = "\n\n".join(msgs)
    if send:
        send(body + (f"\n\n📊 {html.escape(url)}" if url else ""))
    if channel:
        channel(body)
    STATE.write_text(json.dumps(sorted(sent | set(new))[-300:], ensure_ascii=False))
    if log:
        log.info(f"발표 속보 {len(new)}건: {', '.join(new)}")
    return msgs
