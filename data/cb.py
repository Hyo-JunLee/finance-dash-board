"""컨퍼런스보드 소비자신뢰지수를 공식 페이지에서 발표 직후 직접 받는다.

- 페이지: https://www.conference-board.org/topics/consumer-confidence/ (봇 차단 없이 열림, 2026-12-22 확인)
  본문 'Latest Press Release Updated: Tuesday, November 24, 2026' 아래 첫 문장:
  "The Conference Board Consumer Confidence Index® rose by 11.4 points to 103.3 (1985=100) in November, up from 91.9 in October."
  → '(1985=100) in 월' 앞의 숫자를 이번 값으로 (rose/fell by … to X · was unchanged at X · decreased to X 모두)
- 기준월 확인: 문장의 월과 갱신일 연도가 발표일과 같을 때만 사용 (CB는 그달 자료를 그달 마지막 화요일에 발표)
- 2026-12-18부터 Nasdaq 캘린더가 봇 차단, 중계 채널(marketfeed)도 이 지표를 안 올릴 수 있어 원 발표처를 직접 씀
- 발표 후 WINDOW 동안은 빈 행이 있을 때 1분 간격, 그 뒤 LATE 동안은 30분 간격으로만 조회 (맥이 잠들어 놓친 경우)
  받은 값·발표 후 몇 초 만에 받았는지(got_after_sec)를 .cache/cb_actuals.json에 저장
"""
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

PAGE = "https://www.conference-board.org/topics/consumer-confidence/"
STORE = config.CACHE_DIR / "cb_actuals.json"
WINDOW = timedelta(minutes=40)
LATE = timedelta(days=2)
NY = ZoneInfo("America/New_York")
NAME = "cb consumer confidence"  # Nasdaq 지표명(소문자) — FF 'CB Consumer Confidence'도 이 이름으로 맞춤 (consensus.FF_TO_NASDAQ)
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"]


def _text(page: str) -> str:
    t = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t))


def parse(page: str) -> dict:
    """공식 페이지 → {"year", "month", "updated": date, NAME: '103.3'}. 못 읽으면 {}."""
    t = _text(page)
    up = re.search(r"Latest Press Release Updated: \w+, (\w+) (\d{1,2}), (\d{4})", t)
    m = re.search(r"Consumer Confidence Index\s*®?.{0,80}?(\d+(?:\.\d+)?)\s*\(1985\s*=\s*100\)\s*in (\w+)", t)
    if not (up and m and up.group(1) in _MONTHS and m.group(2) in _MONTHS):
        return {}
    updated = date(int(up.group(3)), _MONTHS.index(up.group(1)) + 1, int(up.group(2)))
    return {"year": updated.year, "month": _MONTHS.index(m.group(2)) + 1, "updated": updated,
            NAME: f"{float(m.group(1)):.1f}"}


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def _marketfeed(t: datetime, row: dict) -> str | None:
    """보조 소스: marketfeed 텔레그램 'US CB CONSUMER CONFIDENCE ACTUAL 92.2 (FORECAST 101.8, PREVIOUS 103.3)'.
    12/22 발표 때 공식 페이지가 503(과부하)이라 속보가 늦어짐 → 공식 값을 못 받으면 이 글로 채움."""
    from data import fjuice_macro
    fjuice_macro.collect(max_pages=5)
    got = fjuice_macro.match("USD", "CB Consumer Confidence", t, row.get("consensus"), row.get("previous"))
    return got["actual"] if got else None


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, fetch=None, marketfeed=None) -> list[dict]:
    """컨퍼런스보드 소비자신뢰 행이 비어 있으면 공식 페이지 값으로, 못 받으면 marketfeed 글로 채운다 ("source": "Conference Board")."""
    from data.consensus import parse_value
    todo = []
    for x in rows:
        name, gmt = (x.get("eventName") or "").strip().lower(), (x.get("gmt") or "").strip()
        if name != NAME or ":" not in gmt or parse_value(x.get("actual")) is not None:
            continue
        h, mi = map(int, gmt.split(":"))
        todo.append((x, datetime(release_day.year, release_day.month, release_day.day, h, mi, tzinfo=NY)))
    if not todo:
        return rows
    key = release_day.isoformat()
    store = _load()
    vals = store.setdefault("values", {})
    t = todo[0][1]
    gap = 60 if now <= t + WINDOW else 30 * 60
    if key not in vals and t <= now <= t + LATE and time.time() - store.get("last_query", 0) >= gap:
        store["last_query"] = time.time()
        got = {}
        try:
            if fetch:
                page = fetch()
            else:
                r = requests.get(PAGE, headers=_H, timeout=20)
                r.raise_for_status()  # 12/22 발표 때 503 '일시적으로 사용할 수 없음' (과부하) → 오류로 기록
                page = r.text
            got = parse(page)
        except Exception as e:
            store["last_error"] = str(e)[:200]
        if got and (got["year"], got["month"]) == (release_day.year, release_day.month):
            vals[key] = got[NAME]
            store.setdefault("got_after_sec", {})[key] = round((now - t).total_seconds())
        else:
            mf = (marketfeed or _marketfeed)(t, todo[0][0])
            if mf:
                vals[key] = mf
                store.setdefault("got_after_sec", {})[key] = round((now - t).total_seconds())
                store.setdefault("via", {})[key] = "marketfeed"
            else:
                store.setdefault("not_yet", {})[key] = round((now - t).total_seconds())
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    for x, _ in todo:
        if key in vals:
            x["actual"], x["source"] = vals[key], "Conference Board"
    return rows
