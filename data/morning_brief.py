"""아침 시황 원문 카드 (데일리 브리핑 맨 위, AI 없이 원문 그대로).

- 월~금: 한화 리서치 전략 채널(@hanwhastrategy) ★ 채권·주식·환율 아침 시황 (보통 08:05~08:50 게시)
- 토: @ehdwl 아침 글의 '*FICC:' 부분 (보통 06:30경 게시, 금요일 미국장 마감 반영)
- 일: 토요일 FICC를 그대로
- 원문이 아직 없으면(공휴일·게시 전) 대시보드 데이터로 만든 숫자 줄만 보여준다
- 국내 증시 맨 위: 한화 ★ 채권·주식 마감 시황 (보통 15:45~17:10 게시) — 가장 최근 거래일 것
- 미국 증시 맨 위: 평일 한화 ★ 주식 아침 시황(가장 최근 것), 토·일 @ehdwl 글의 '*한국 증시 관련 수치:' 부분
- 채권 맨 위: 미 국채 = 한화 ★ 채권 아침 시황(토·일은 @ehdwl FICC '국채금리' 문단), 국고채 = 한화 ★ 채권 마감 시황

화면을 열 때 채널을 직접 읽고 10분간 캐시한다 → 정해진 실행 시각이나 맥 잠자기와 무관.
읽은 글은 채널별로 디스크(.cache/morning_posts_<채널>.json, 8일치)에 저장 → t.me가 막힌 망(학교·회사 와이파이 등)이나
일시 장애 때는 저장본으로 카드를 그리고 결과에 'saved'(실패 사유)를 담아 화면에 표시한다.
"""
import json
import re
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

import config
from data.telegram import fetch_since

KEEP_DAYS = 8


def _store(handle: str):
    return config.CACHE_DIR / f"morning_posts_{handle}.json"


def _load_saved(handle: str, path=None) -> list[dict]:
    try:
        rows = json.loads((path or _store(handle)).read_text())
    except (FileNotFoundError, ValueError):
        return []
    return [{**r, "time": pd.Timestamp(r["time"])} for r in rows]


def posts_since(handle: str, since: pd.Timestamp, max_pages: int = 4, fetch=None, path=None) -> tuple[list[dict], str | None]:
    """(since 이후 글, 저장본을 쓴 경우 실패 사유). 읽으면 저장본에 합쳐 두고, 못 읽으면 저장본에서 꺼낸다.
    저장본에도 없으면 예외를 그대로 올린다."""
    path = path or _store(handle)
    try:
        posts = (fetch or fetch_since)(handle, since, max_pages=max_pages)
    except Exception as e:
        saved = [p for p in _load_saved(handle, path) if p["time"] >= since]
        if not saved:
            raise
        return sorted(saved, key=lambda p: p["time"], reverse=True), f"{type(e).__name__}: {e}"
    try:
        merged = {p["link"]: p for p in _load_saved(handle, path)}
        merged.update({p["link"]: p for p in posts})
        cut = pd.Timestamp.now() - pd.Timedelta(days=KEEP_DAYS)
        keep = sorted((p for p in merged.values() if p["time"] >= cut), key=lambda p: p["time"], reverse=True)
        path.write_text(json.dumps([{**p, "time": p["time"].isoformat()} for p in keep], ensure_ascii=False))
    except Exception:
        pass  # 저장 실패는 화면에 영향 없음
    return posts, None


def saved_note(res: dict) -> str:
    """저장본을 보여 줄 때 캡션에 붙일 한 줄."""
    return f" · :orange[채널 읽기 실패 → 저장본 표시 ({res['saved'][:60]})]" if res.get("saved") else ""

HANWHA = "hanwhastrategy"
HANWHA_KINDS = ("채권", "주식", "환율")
CLOSING_KINDS = ("채권", "주식")
FICC_CHANNEL = "ehdwl"
FICC_FIRST = ("국채금리", "달러화")  # 펼쳐 둘 문단 (나머지는 '더 보기')
EQUITY_MARK = "*한국 증시 관련 수치:"  # @ehdwl 글의 증시 부분 (첫 문단 = 전날 미국장 관련 수치, 나머지 = 한국 증시 전망)
_HANWHA_HEAD = re.compile(r"\s*★\s*(\S+)\s*(아침|마감)\s*시황\s*\((\d{1,2})/(\d{1,2})\)")


def parse_hanwha(text: str) -> dict | None:
    """'★ 채권 아침 시황 (11/24)\\n- 숫자줄…\\n- 해설…' → {kind, month, day, numbers: [..], comment}."""
    m = _HANWHA_HEAD.match(text or "")
    if not m:
        return None
    body = text[m.end():]
    items = [x.strip() for x in re.split(r"(?:^|\n)\s*-\s+", body) if x.strip()]
    if not items:
        return None
    # 첫 항목 = 숫자 줄 (한 줄에 여러 개가 공백 2칸 이상으로 이어져 있음), 나머지 = 해설
    numbers = [x.strip() for line in items[0].splitlines() for x in re.split(r"\s{2,}", line) if x.strip()]
    return {"kind": m.group(1), "session": m.group(2), "month": int(m.group(3)), "day": int(m.group(4)),
            "numbers": numbers, "comment": "\n".join(items[1:])}


def pick_hanwha(posts: list[dict], day: date, session: str = "아침", kinds: tuple = HANWHA_KINDS) -> dict[str, dict]:
    """그날 날짜가 적힌 ★ 채권·주식·환율 아침(또는 마감) 시황 {종류: {numbers, comment, time, link}}."""
    out = {}
    for p in sorted(posts, key=lambda p: p["time"]):
        parsed = parse_hanwha(p.get("text") or "")
        if (parsed and parsed["session"] == session and parsed["kind"] in kinds
                and (parsed["month"], parsed["day"]) == (day.month, day.day)):
            out.setdefault(parsed["kind"], {**parsed, "time": p["time"], "link": p["link"]})
    return out


def pick_latest(posts: list[dict], session: str, kinds: tuple) -> tuple[date | None, dict[str, dict]]:
    """가장 최근 날짜의 ★ 아침/마감 시황. 오늘 것이 아직이면 직전 거래일 것."""
    for day in sorted({p["time"].date() for p in posts}, reverse=True):
        cards = pick_hanwha(posts, day, session, kinds)
        if cards:
            return day, cards
    return None, {}


def pick_latest_closing(posts: list[dict]) -> tuple[date | None, dict[str, dict]]:
    return pick_latest(posts, "마감", CLOSING_KINDS)


def _section(text: str, marker: str) -> tuple[str, list[str]] | None:
    """'*표제: 제목\n\n문단\n\n문단…' 에서 (제목, 문단들). 다음 '*표제:'가 나오면 거기서 끊는다."""
    i = (text or "").find(marker)
    if i < 0:
        return None
    body = text[i + len(marker):]
    nxt = re.search(r"\n\s*\*[^\n*:]{1,30}:", body)
    body = body[:nxt.start()] if nxt else body
    title, _, rest = body.strip().partition("\n")
    return title.strip(), [x.strip() for x in re.split(r"\n\s*\n", rest) if x.strip()]


def parse_equity(text: str) -> dict | None:
    """@ehdwl '*한국 증시 관련 수치:' → {title, numbers: 첫 문단(전날 미국장 관련 수치), rest: 한국 증시 전망 문단들}."""
    sec = _section(text, EQUITY_MARK)
    if not sec or not sec[1]:
        return None
    title, paras = sec
    return {"title": title, "numbers": paras[0], "rest": paras[1:]}


def parse_ficc(text: str) -> dict | None:
    """'*FICC: 제목\\n\\n국제유가는…\\n\\n달러화는…' → {title, first: [문단], rest: [문단]}."""
    i = (text or "").find("*FICC:")
    if i < 0:
        return None
    section = text[i + len("*FICC:"):].strip()
    title, _, rest = section.partition("\n")
    paras = [x.strip() for x in re.split(r"\n\s*\n", rest) if x.strip()]
    first = [p for key in FICC_FIRST for p in paras if p.startswith(key)][:len(FICC_FIRST)]
    return {"title": title.strip(), "first": first, "rest": [p for p in paras if p not in first]}


def pick_ficc(posts: list[dict], day: date) -> dict | None:
    for p in sorted(posts, key=lambda p: p["time"], reverse=True):
        if p["time"].date() == day:
            parsed = parse_ficc(p.get("text") or "")
            if parsed:
                return {**parsed, "equity": parse_equity(p.get("text") or ""), "time": p["time"], "link": p["link"]}
    return None


def plan(now: datetime) -> tuple[str, date]:
    """오늘 보여줄 원문 종류와 그 글이 올라오는 날짜. 월~금 한화, 토 FICC(당일), 일 FICC(토요일)."""
    wd = now.weekday()
    if wd < 5:
        return "hanwha", now.date()
    return "ficc", now.date() - timedelta(days=wd - 5)


@st.cache_data(ttl=600, show_spinner=False)
def load_brief(kind: str, day: date) -> dict:
    """{kind, day, cards | ficc, error}. 실패해도 예외 대신 error를 담아 돌려준다."""
    since = pd.Timestamp(day)
    try:
        if kind == "hanwha":
            posts, saved = posts_since(HANWHA, since)
            return {"kind": kind, "day": day, "cards": pick_hanwha(posts, day), "saved": saved}
        posts, saved = posts_since(FICC_CHANNEL, since, max_pages=2)
        return {"kind": kind, "day": day, "ficc": pick_ficc(posts, day), "saved": saved}
    except Exception as e:
        return {"kind": kind, "day": day, "error": str(e)}


@st.cache_data(ttl=600, show_spinner=False)
def load_latest_morning(today: date) -> dict:
    """가장 최근 한화 ★ 아침 시황 (최근 5일 안). 평일 08시 전·월요일 아침 게시 전엔 직전 거래일 것. today는 캐시 구분용."""
    try:
        posts, saved = posts_since(HANWHA, pd.Timestamp(today - timedelta(days=5)), max_pages=3)
        day, cards = pick_latest(posts, "아침", HANWHA_KINDS)
        return {"day": day, "cards": cards, "saved": saved}
    except Exception as e:
        return {"day": None, "cards": {}, "error": str(e)}


@st.cache_data(ttl=600, show_spinner=False)
def load_closing(today: date) -> dict:
    """국내 증시 맨 위 마감 시황 (최근 5일 안에서 가장 최근 것). today는 캐시 구분용."""
    try:
        posts, saved = posts_since(HANWHA, pd.Timestamp(today - timedelta(days=5)), max_pages=3)
        day, cards = pick_latest_closing(posts)
        return {"day": day, "cards": cards, "saved": saved}
    except Exception as e:
        return {"day": None, "cards": {}, "error": str(e)}


def numbers_line() -> str:
    """원문이 없을 때(토요일 위쪽·게시 전) 보여줄 숫자 줄: 대시보드 데이터 그대로."""
    from data.market import get_snapshot
    parts = []
    for key, name in (("spx", "S&P 500"), ("ndx", "나스닥"), ("us2y", "미 2년물"), ("us10y", "미 10년물"), ("dxy", "달러인덱스")):
        try:
            s = get_snapshot(key)
        except Exception:
            continue
        if not s:  # 시세 하나를 못 받아도(None) 페이지가 죽지 않게 그 항목만 뺌
            continue
        if s["kind"] == "rate":
            parts.append(f"{name} {s['last']:.3f}% ({s['chg'] * 100:+.1f}bp)")
        else:
            parts.append(f"{name} {s['last']:,.2f} ({s['pct']:+.2f}%)")
    return " · ".join(parts)


def load_overnight(now: datetime | None = None, max_age_hours: int = 12) -> dict | None:
    """summarize.py가 00:00·06:30에 만드는 밤사이 정리 (AI). 12시간 넘게 지난 것(전날 아침 것 등)은 None."""
    import json
    try:
        d = json.loads(config.OVERNIGHT_FILE.read_text())
        made = datetime.fromisoformat(d["generated_at"])
    except Exception:
        return None
    if (now or datetime.now()) - made > timedelta(hours=max_age_hours):
        return None
    from data.global_markets import nyse_holiday
    if made.hour < 12 and nyse_holiday(made.date() - timedelta(days=1)):  # 00:00·06:30 회차 = 전날 미국장 → 휴장이면 숨김
        return None
    return d


def _us_day_of(d: dict) -> date | None:
    """밤사이 정리 회차(00:00·06:30 KST)가 다룬 미국 거래일 = 작성 한국 날짜 하루 전."""
    try:
        made = datetime.fromisoformat(d["generated_at"])
    except Exception:
        return None
    return made.date() - timedelta(days=1) if made.hour < 12 else None


def load_closing_overnight(today: date, history=None) -> dict | None:
    """직전 미국 거래일의 AI '마감 정리' (06:30 회차). 주말·월요일 아침 시황 카드와 미국 증시 탭 주말 박스에 쓴다.
    12시간 제한 없이 기록(collected/overnight_summaries.jsonl)에서 찾는다. history: 테스트용 기록 목록."""
    import json
    if history is None:
        f = config.BASE_DIR / "collected" / "overnight_summaries.jsonl"
        try:
            history = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
        except Exception:
            return None
    target = last_us_session(today)
    for d in reversed(history):
        if _us_day_of(d) == target and "마감" in d.get("title", "") and d.get("lines"):
            return d
    return None


def last_us_session(today: date) -> date:
    """한국 날짜 today 아침에 볼 직전 미국 거래일 (주말·뉴욕증시 휴장일 건너뜀)."""
    from data.global_markets import nyse_holiday
    d = today - timedelta(days=1)
    while d.weekday() >= 5 or nyse_holiday(d):
        d -= timedelta(days=1)
    return d
