"""미시간대 소비자심리·기대인플레(1년·5년)를 미시간대 소비자조사 홈페이지에서 발표 직후 직접 받는다.

- 홈페이지(www.sca.isr.umich.edu) 첫 화면에 10:00 ET 발표와 동시에 표·해설이 올라옴 (2026-12-05 00:02 KST 확인:
  발표 2분 뒤 홈페이지엔 12월 예비치가 있었고 Nasdaq은 비어 있었음)
  · 표: "Preliminary|Final Results for December 2026" + "Index of Consumer Sentiment 55.7 51.5 …" (첫 숫자 = 이번 달)
  · 기대인플레는 표에 없고 해설 문장에만 있음: "Year-ahead inflation expectations ticked down from 3.7% last month
    to 3.5% this month." "Long-run inflation expectations ticked down from 3.3% last month to 3.2%"
    → 'to X%'(없으면 'at X%')를 이번 값으로. 문장 형식이 바뀌어 못 읽으면 그 항목만 비워 둠 (Nasdaq 값이 나중에 채움)
- 기준월 확인: 제목의 월·연도가 발표월과 같을 때만 사용 (예비·확정 모두 같은 달 자료)
- 공식 CSV(files/tbmics.csv 등)는 확정치만 들어가 예비치 발표 직후엔 쓸 수 없음
- 발표 후 WINDOW 동안, 빈 행이 있을 때만 1분 간격 조회. 받은 값과 발표 후 몇 초 만에 받았는지(got_after_sec)를
  .cache/umich_actuals.json에 저장
"""
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

PAGE = "https://www.sca.isr.umich.edu/"
STORE = config.CACHE_DIR / "umich_actuals.json"
WINDOW = timedelta(minutes=40)
NY = ZoneInfo("America/New_York")
SENTIMENT, INFL_1Y, INFL_5Y = ("michigan consumer sentiment", "michigan 1-year inflation expectations",
                               "michigan 5-year inflation expectations")
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"]


def _text(page: str) -> str:
    t = re.sub(r"<[^>]+>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(t)).replace("﻿", "")


def _expectation(text: str, lead: str) -> str | None:
    """'Year-ahead inflation expectations … to 3.5% this month.' 문장에서 이번 값."""
    m = re.search(re.escape(lead) + r"(.*?)(?:\.\s|$)", text)
    if not m:
        return None
    sent = m.group(1)
    # 'from 3.7% … to 3.5%' → to · 'reaching/hitting 4.1%' · 'unchanged at 3.5%' · 'a reading of 3.5%' 순으로
    v = next((m for pat in (r"\bto (\d+(?:\.\d)?)%", r"\b(?:reaching|hitting|landing at) (\d+(?:\.\d)?)%",
                            r"\bat (\d+(?:\.\d)?)%", r"\bof (\d+(?:\.\d)?)%")
              for m in [re.search(pat, sent)] if m), None)
    return f"{float(v.group(1)):.1f}%" if v else None


def parse(page: str) -> dict:
    """홈페이지 → {"year", "month", "kind": 예비|확정, SENTIMENT: '55.7', INFL_1Y: '3.5%', INFL_5Y: '3.2%'}. 못 읽은 항목은 빠짐."""
    t = _text(page)
    head = re.search(r"(Preliminary|Final) Results for (\w+) (\d{4})", t)
    if not head or head.group(2) not in _MONTHS:
        return {}
    out = {"year": int(head.group(3)), "month": _MONTHS.index(head.group(2)) + 1,
           "kind": "예비" if head.group(1) == "Preliminary" else "확정"}
    s = re.search(r"Index of Consumer Sentiment (\d+(?:\.\d)?)", t)
    if s:
        out[SENTIMENT] = f"{float(s.group(1)):.1f}"
    for name, lead in ((INFL_1Y, "Year-ahead inflation expectations"), (INFL_5Y, "Long-run inflation expectations")):
        v = _expectation(t, lead)
        if v:
            out[name] = v
    return out


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, fetch=None) -> list[dict]:
    """Nasdaq 미시간대 행(심리·1년·5년 기대인플레)이 비어 있으면 홈페이지 값으로 채운다 ("source": "미시간대")."""
    from data.consensus import parse_value
    todo = []
    for x in rows:
        name, gmt = (x.get("eventName") or "").strip().lower(), (x.get("gmt") or "").strip()
        if name not in (SENTIMENT, INFL_1Y, INFL_5Y) or ":" not in gmt or parse_value(x.get("actual")) is not None:
            continue
        h, mi = map(int, gmt.split(":"))
        todo.append((x, name, datetime(release_day.year, release_day.month, release_day.day, h, mi, tzinfo=NY)))
    if not todo:
        return rows
    key = release_day.isoformat()
    store = _load()
    vals = store.setdefault("values", {})
    t = todo[0][2]
    missing = any(name not in vals.get(key, {}) for _, name, _ in todo)
    if missing and t <= now <= t + WINDOW and time.time() - store.get("last_query", 0) >= 60:
        store["last_query"] = time.time()
        try:
            page = fetch() if fetch else requests.get(PAGE, headers=_H, timeout=20).content.decode("utf-8", "ignore")
            got = parse(page)
            if got and (got["year"], got["month"]) == (release_day.year, release_day.month):
                new = {k: v for k, v in got.items() if k in (SENTIMENT, INFL_1Y, INFL_5Y)}
                if new and key not in vals:
                    store.setdefault("got_after_sec", {})[key] = round((now - t).total_seconds())
                vals.setdefault(key, {}).update(new)
            else:
                store.setdefault("not_yet", {})[key] = round((now - t).total_seconds())
        except Exception as e:
            store["last_error"] = str(e)[:200]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    for x, name, _ in todo:
        if name in vals.get(key, {}):
            x["actual"], x["source"] = vals[key][name], "미시간대"
    return rows
