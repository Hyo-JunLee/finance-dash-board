"""ISM 제조업·서비스업 PMI를 ISM 공식 보도자료(PR Newswire)에서 발표 직후 직접 받는다.

- ISM 홈페이지는 자동 접속을 막지만, ISM은 같은 보도자료를 PR Newswire에 발표 정각(미 동부 10:00)에 올린다
  제목 예: "Manufacturing PMI® at 55.4%; November 2026 ISM® Manufacturing PMI® Report"
- Nasdaq 캘린더가 ISM 실제치를 30분 넘게 비워 두는 경우가 있어(2026-12-01) 빈 행을 이 값으로 채운다
- 발표 후 WINDOW 동안, 빈 행이 있을 때만 1분 간격으로 조회. 받은 값은 .cache/ism_actuals.json에 영구 저장
- 기준월 확인: 발표월 − 1과 제목의 월이 같을 때만 사용
"""
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

NEWSROOM = "https://www.prnewswire.com/news/institute-for-supply-management/"
STORE = config.CACHE_DIR / "ism_actuals.json"
WINDOW = timedelta(minutes=90)
NY = ZoneInfo("America/New_York")
# Nasdaq 지표명(소문자) → 보도자료 종류
NASDAQ = {"ism manufacturing pmi": "Manufacturing", "ism non-manufacturing pmi": "Services",
          "ism services pmi": "Services"}
_MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                       "September", "October", "November", "December"], 1)}
_TITLE = re.compile(r"(Manufacturing|Services) PMI\S{0,3} at ([\d.]+)%;\s*(\w+) (\d{4}) ISM\S{0,3} \1 PMI\S{0,3} Report")  # ®가 깨져 와도 매칭
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}


def parse(page: str) -> dict[str, str]:
    """보도자료 목록 HTML → {'Manufacturing|2026-11': '55.4', ...}."""
    out = {}
    for kind, value, month, year in _TITLE.findall(html.unescape(page)):
        if month in _MONTHS:
            out.setdefault(f"{kind}|{int(year)}-{_MONTHS[month]:02d}", value)
    return out


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, fetch=None) -> list[dict]:
    """Nasdaq 행 중 ISM PMI인데 실제치가 빈 것을 보도자료 값으로 채운다 (채운 행엔 "source": "ISM")."""
    from data.consensus import parse_value
    todo = []
    for x in rows:
        kind = NASDAQ.get((x.get("eventName") or "").strip().lower())
        gmt = (x.get("gmt") or "").strip()
        if not kind or parse_value(x.get("actual")) is not None or ":" not in gmt:
            continue
        h, m = map(int, gmt.split(":"))
        t = datetime(release_day.year, release_day.month, release_day.day, h, m, tzinfo=NY)
        ref = (release_day.year, release_day.month - 1) if release_day.month > 1 else (release_day.year - 1, 12)
        todo.append((x, t, f"{kind}|{ref[0]}-{ref[1]:02d}"))
    if not todo:
        return rows
    store = _load()
    vals = store.setdefault("values", {})
    due = [k for _, t, k in todo if k not in vals and t <= now <= t + WINDOW]
    if due and time.time() - store.get("last_query", 0) >= 60:
        store["last_query"] = time.time()
        try:
            page = fetch() if fetch else requests.get(NEWSROOM, headers=_H, timeout=15).content.decode("utf-8", "ignore")
            vals.update({k: v for k, v in parse(page).items() if k in due})
        except Exception as e:
            store["last_error"] = str(e)[:200]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    for x, t, k in todo:
        if k in vals:
            x["actual"], x["source"] = vals[k], "ISM"
    return rows
