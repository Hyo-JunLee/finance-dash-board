"""소매판매(전월비·전년비)를 Census 공식 페이지에서 발표 직후 직접 받는다.

- Census API는 키가 필요해서, 키 없이 열리는 소매판매 페이지(census.gov/retail/sales.html) 첫 문장을 읽는다
  예: "Advance estimates of U.S. retail and food services sales for October 2026, … were $748.2 billion,
       up 0.2 percent (±0.4 percent)* from the previous month, and up 6.8 percent (±0.5 percent) from October 2025."
- 기준월 확인: 문장의 월이 발표월 − 1일 때만 사용 (갱신 전 지난달 값을 붙이지 않음)
- 근원 소매판매(자동차 제외)·컨트롤 그룹은 이 문장에 없어 Nasdaq 값을 그대로 씀
- 발표 후 WINDOW 동안, 빈 행이 있을 때만 1분 간격 조회. 받은 값은 .cache/census_actuals.json에 영구 저장
"""
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

PAGE = "https://www.census.gov/retail/sales.html"
STORE = config.CACHE_DIR / "census_actuals.json"
WINDOW = timedelta(minutes=40)
NY = ZoneInfo("America/New_York")
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}
_MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                       "September", "October", "November", "December"], 1)}
# 보합도 '(±0.4 percent)*'가 붙음 (2026-12-16 "virtually unchanged (±0.4 percent)* from …, but up 6.2 percent")
_MOVE = r"(?:(up|down) ([\d.]+) percent[^)]*\)\*?|(virtually unchanged)(?: \([^)]*\)\*?)?)"


def parse(page: str) -> dict | None:
    """→ {"ref": "2026-10", "m/m": "0.2%", "y/y": "6.8%"} (못 읽으면 None)."""
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))
    m = re.search(r"retail and food services sales for (\w+) (\d{4}),.{0,300}?were \$[\d.,]+ billion, "
                  + _MOVE + r" from the previous month, (?:and|but) " + _MOVE + r" from", text)
    if not m or m.group(1) not in _MONTHS:
        return None

    def pct(sign, num, flat):
        if flat:
            return "0.0%"
        v = float(num) * (-1 if sign == "down" else 1)
        return f"{v + 0.0:.1f}%"
    return {"ref": f"{int(m.group(2))}-{_MONTHS[m.group(1)]:02d}",
            "m/m": pct(m.group(3), m.group(4), m.group(5)), "y/y": pct(m.group(6), m.group(7), m.group(8))}


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, fetch=None) -> list[dict]:
    """Nasdaq 'Retail Sales' 행(전월비·전년비 두 줄) 중 빈 것을 Census 값으로 채운다 ("source": "Census")."""
    from data.consensus import parse_value
    todo = []
    for x in rows:
        gmt = (x.get("gmt") or "").strip()
        if (x.get("eventName") or "").strip().lower() != "retail sales" or ":" not in gmt \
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
            got = parse(page)
            if got and got["ref"] == key:
                vals[key] = {"m/m": got["m/m"], "y/y": got["y/y"]}
                store.setdefault("got_after_sec", {})[key] = round((now - t).total_seconds())
        except Exception as e:
            store["last_error"] = str(e)[:200]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    if key not in vals:
        return rows
    for x, _ in todo:  # 전월비(0.2)·전년비(6.8) 중 이전치와 가까운 쪽
        ref_v = parse_value(x.get("previous"))
        ref_v = parse_value(x.get("consensus")) if ref_v is None else ref_v
        if ref_v is None:
            continue
        kind = min(("m/m", "y/y"), key=lambda k: abs(parse_value(vals[key][k]) - ref_v))
        x["actual"], x["source"] = vals[key][kind], "Census"
    return rows
