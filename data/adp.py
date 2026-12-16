"""ADP 민간 고용(전월 대비 증감)을 ADP 공식 보도자료실에서 발표 직후 직접 받는다.

- ADP는 보도자료 제목에 숫자를 그대로 쓴다 (mediacenter.adp.com, 2026-12-02 확인)
  예: "ADP National Employment Report: Private-Sector Employment Increased by 76,000 Jobs in November"
  · 감소: "Decreased by …" / 예전 형식 "Private Employers Shed …"도 받음
  · 주간 'Preliminary Estimate' 글은 제외 (월간 발표만)
- 기준월 확인: 제목의 월이 발표월 − 1일 때만 사용
- 발표(보통 수요일 08:15 ET) 후 WINDOW 동안, 빈 행이 있을 때만 1분 간격 조회.
  받은 값은 .cache/adp_actuals.json에 영구 저장 + 발표 후 몇 초 만에 받았는지(got_after_sec) 기록
"""
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

PAGE = "https://mediacenter.adp.com/"
STORE = config.CACHE_DIR / "adp_actuals.json"
WINDOW = timedelta(minutes=40)
NY = ZoneInfo("America/New_York")
NASDAQ_NAME = "adp nonfarm employment change"
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}
_MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                       "September", "October", "November", "December"], 1)}
_TITLE = re.compile(r"(?:Private[- ]Sector Employment (Increased|Decreased|Rose|Fell|Grew|Declined|Dropped)|Private Employers (Added|Shed|Lost|Cut))"
                    r" by ([\d,]+) Jobs in (\w+)|Private Employers (Added|Shed|Lost|Cut) ([\d,]+) Jobs in (\w+)")
# 보합: "Private-Sector Employment Was Unchanged in November" / "… Was Flat …" / "… Held Steady …" → 0K
_FLAT = re.compile(r"Private[- ]Sector Employment (?:Was |Remained |Held )?(?:Unchanged|Flat|Steady|Little Changed) in (\w+)", re.I)


def parse(page: str) -> dict[str, str]:
    """보도자료실 HTML → {'11': '76K', …} (제목의 월 번호 → Nasdaq 표기). 먼저 나온(최신) 것 우선."""
    out = {}
    for m in _TITLE.finditer(html.unescape(page)):
        verb = m.group(1) or m.group(2) or m.group(5)
        num, month = (m.group(3), m.group(4)) if m.group(3) else (m.group(6), m.group(7))
        if month not in _MONTHS:
            continue
        k = int(num.replace(",", "")) / 1000
        sign = -1 if verb in ("Decreased", "Fell", "Declined", "Dropped", "Shed", "Lost", "Cut") else 1
        out.setdefault(str(_MONTHS[month]), f"{sign * k:,.0f}K")
    for m in _FLAT.finditer(html.unescape(page)):
        if m.group(1).capitalize() in _MONTHS:
            out.setdefault(str(_MONTHS[m.group(1).capitalize()]), "0K")
    return out


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, fetch=None) -> list[dict]:
    """Nasdaq 'ADP Nonfarm Employment Change' 행이 비어 있으면 ADP 보도자료 값으로 채운다 ("source": "ADP")."""
    from data.consensus import parse_value
    todo = []
    for x in rows:
        gmt = (x.get("gmt") or "").strip()
        if (x.get("eventName") or "").strip().lower() != NASDAQ_NAME or ":" not in gmt \
                or parse_value(x.get("actual")) is not None:
            continue
        h, mi = map(int, gmt.split(":"))
        todo.append((x, datetime(release_day.year, release_day.month, release_day.day, h, mi, tzinfo=NY)))
    if not todo:
        return rows
    ref = (release_day.year, release_day.month - 1) if release_day.month > 1 else (release_day.year - 1, 12)
    key = f"{ref[0]}-{ref[1]:02d}"
    store = _load()
    vals = store.setdefault("values", {})
    t = todo[0][1]
    if key not in vals and t <= now <= t + WINDOW and time.time() - store.get("last_query", 0) >= 60:
        store["last_query"] = time.time()
        try:
            page = fetch() if fetch else requests.get(PAGE, headers=_H, timeout=20).content.decode("utf-8", "ignore")
            got = parse(page).get(str(ref[1]))
            if got:
                vals[key] = got
                store.setdefault("got_after_sec", {})[key] = round((now - t).total_seconds())
            else:
                store.setdefault("not_yet", {})[key] = round((now - t).total_seconds())
        except Exception as e:
            store["last_error"] = str(e)[:200]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    if key in vals:
        for x, _ in todo:
            x["actual"], x["source"] = vals[key], "ADP"
    return rows


# ── 주간 'NER Pulse' (화요일 08:15 ET): 최근 4주 평균 주당 증감 ─────────────
# 자료실 목록(workforce-data-releases) 요약에 본문 첫 문장이 그대로 나옴 (2026-12-15 확인)
#   "ROSELAND, N.J. – December 8, 2026 – For the four weeks ending November 21, 2026,
#    U.S. private employers added an average of 9,000 jobs per week, according to the NER Pulse, …"
# Nasdaq 'ADP Employment Change Weekly'와 같은 표기('9.00K')로 맞춤. 발표일(날짜 줄)로 이번 주 값인지 확인.
WEEKLY_PAGE = "https://mediacenter.adp.com/workforce-data-releases"
WEEKLY_STORE = config.CACHE_DIR / "adp_weekly_actuals.json"
WEEKLY_NAME = "adp employment change weekly"
_WEEKLY = re.compile(r"(" + "|".join(_MONTHS) + r") (\d{1,2}), (\d{4})\s*[–—-]\s*For the four weeks ending [^,]+, \d{4},"
                     r"\s*U\.S\. private employers (added|gained|lost|shed|cut|dropped) an average of ([\d,]+) jobs per week")


def parse_weekly(page: str) -> dict[str, str]:
    """자료실 HTML → {'2026-12-08': '9.00K', …} (발표일 → Nasdaq 표기)."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(page)))
    out = {}
    for mon, d, y, verb, num in _WEEKLY.findall(text):
        k = int(num.replace(",", "")) / 1000 * (1 if verb in ("added", "gained") else -1)
        out.setdefault(date(int(y), _MONTHS[mon], int(d)).isoformat(), f"{k:.2f}K")
    return out


def fill_weekly_rows(release_day: date, rows: list[dict], now: datetime, fetch=None) -> list[dict]:
    """Nasdaq 'ADP Employment Change Weekly'를 한 줄로 줄이고(12/8처럼 08:14·08:15 두 줄이 오기도 함 → 마지막 시각만),
    비어 있으면 ADP 자료실 값으로 채운다 ("source": "ADP")."""
    from data.consensus import parse_value
    weekly = [x for x in rows if (x.get("eventName") or "").strip().lower() == WEEKLY_NAME
              and ":" in (x.get("gmt") or "")]
    if not weekly:
        return rows
    keep = max(weekly, key=lambda x: x["gmt"].strip())
    rows = [x for x in rows if x is keep or x not in weekly]
    if parse_value(keep.get("actual")) is not None:
        return rows
    h, mi = map(int, keep["gmt"].strip().split(":"))
    t = datetime(release_day.year, release_day.month, release_day.day, h, mi, tzinfo=NY)
    key = release_day.isoformat()
    try:
        store = json.loads(WEEKLY_STORE.read_text())
    except Exception:
        store = {}
    vals = store.setdefault("values", {})
    if key not in vals and t <= now <= t + WINDOW and time.time() - store.get("last_query", 0) >= 60:
        store["last_query"] = time.time()
        try:
            page = fetch() if fetch else requests.get(WEEKLY_PAGE, headers=_H, timeout=20).content.decode("utf-8", "ignore")
            got = parse_weekly(page).get(key)
            if got:
                vals[key] = got
                store.setdefault("got_after_sec", {})[key] = round((now - t).total_seconds())
            else:
                store.setdefault("not_yet", {})[key] = round((now - t).total_seconds())
        except Exception as e:
            store["last_error"] = str(e)[:200]
        WEEKLY_STORE.write_text(json.dumps(store, ensure_ascii=False))
    if key in vals:
        keep["actual"], keep["source"] = vals[key], "ADP"
    return rows
