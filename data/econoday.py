"""속보 대상 지표의 컨센서스(예상치)를 Econoday 공개 캘린더에서 채운다.

- 배경: 2026-12-23 PCE 발표 때 ForexFactory는 'Core PCE Price Index m/m' 예상치만 주고, Nasdaq은 2026-12-18부터
  봇 차단이라 PCE 전월비·전년비, 근원 PCE 전년비의 예상치가 비어 속보에 상회·하회 판정이 빠짐
- Econoday(us.econoday.com)는 차단 없이 열림 (MarketWatch 401·DailyFX 403·Yahoo는 예상치 칸이 비어 제외, 2026-12-23 확인)
  · 주간 페이지(byweek?cust=us): 행사 이름 + 상세 링크 'byevent?fid=667164&year=2026'
  · 상세 페이지: 'Released On 12/23/2026 8:30:00 AM' + 표 (머리줄 Prior | Prior Revised | Consensus | Consensus Range | Actual,
    칸 구성은 행사마다 다름 → 머리줄에서 Consensus·Prior 위치를 찾음)
    예: 'PCE Price Index - M/M | 0.3% | | 0.1% | 0.0% to 0.3% | 0.1%', 'PCE Price Index - Y/Y | 3.8% | | 3.7% | …'
- 대상 행사(EVENTS)의 상세 페이지만 REFRESH마다 다시 받음 (주에 10여 쪽). 저장: .cache/econoday.json
- 채우기: 예상치가 빈 속보 대상 행에, 같은 발표 시각(±5분)·같은 지표(LABEL 표)의 줄 중
  같은 이름 줄이 여럿이면(전월비·전년비) 이전치(Prior)가 행의 이전치와 같은 줄에서만
"""
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

BASE = "https://us.econoday.com/"
WEEK = BASE + "byweek?cust=us"
STORE = config.CACHE_DIR / "econoday.json"
REFRESH = 3 * 3600
NY = ZoneInfo("America/New_York")
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}
# Econoday 행사 이름(소문자) — 속보 대상이 들어 있는 것만 상세 페이지를 받음
EVENTS = {"personal income and outlays", "gdp", "consumer price index", "producer price index", "employment situation",
          "jolts", "retail sales", "ism manufacturing index", "ism services index", "adp employment report",
          "adp weekly employment report", "jobless claims", "consumer sentiment", "consumer confidence"}
# (행사, 표 줄 이름에서 ' - M/M'·' - Y/Y' 등을 뗀 것, 소문자) → Nasdaq 지표명. 없으면 줄 이름 그대로 Nasdaq 이름과 비교
LABEL = {
    ("personal income and outlays", "pce price index"): "pce price index",
    ("personal income and outlays", "core pce price index"): "core pce price index",
    ("gdp", "quarter over quarter"): "gdp",
    ("jobless claims", "initial claims"): "initial jobless claims",
    ("jobless claims", "continuing claims"): "continuing jobless claims",
    ("consumer confidence", "index"): "cb consumer confidence",
    ("consumer sentiment", "sentiment index"): "michigan consumer sentiment",
}
_LINK = re.compile(r"<a href='(byevent\?fid=\d+&(?:amp;)?year=\d+)[^']*'>([^<]+)<")


def _text(s: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ").split())


def parse_week(page: str) -> list[tuple[str, str]]:
    """주간 페이지 → [(상세 경로, 행사 이름)] (대상 행사만)."""
    out = []
    for path, name in _LINK.findall(page):
        name = _text(name).lower()
        if name in EVENTS and (path, name) not in out:
            out.append((path.replace("&amp;", "&"), name))
    return out


def parse_event(page: str) -> dict:
    """상세 페이지 → {"release": 'YYYY-MM-DDTHH:MM' (뉴욕), "rows": [{label, prior, consensus}]}. 못 읽으면 {}."""
    m = re.search(r"Released On\s*(\d{1,2})/(\d{1,2})/(\d{4}) (\d{1,2}):(\d{2}):\d{2} ([AP]M)", page)
    if not m:
        return {}
    mo, d, y, h, mi, ap = m.groups()
    h = int(h) % 12 + (12 if ap == "PM" else 0)
    rows, head = [], None
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = [_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if "Consensus" in cells and "Prior" in cells:
            head = cells
            continue
        if head and len(cells) == len(head) and cells[0]:
            rows.append({"label": cells[0], "prior": cells[head.index("Prior")],
                         "consensus": cells[head.index("Consensus")]})
    return {"release": f"{y}-{int(mo):02d}-{int(d):02d}T{h:02d}:{mi}", "rows": rows}


def _base(label: str) -> str:
    """'PCE Price Index - M/M' → 'pce price index', 'Quarter over Quarter - Annual Rate' → 'quarter over quarter'."""
    return label.split(" - ")[0].strip().lower()


def nasdaq_name(event: str, label: str) -> str:
    b = _base(label)
    return LABEL.get((event, b), b)


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def refresh(get=None, force=False) -> dict:
    """REFRESH가 지났으면 주간 페이지와 대상 행사 상세 페이지를 다시 받아 저장. 저장본을 돌려준다."""
    store = _load()
    if not force and time.time() - store.get("t", 0) < REFRESH:
        return store
    get = get or (lambda url: requests.get(url, headers=_H, timeout=20).text)
    store["t"] = time.time()
    events = store.setdefault("events", {})
    try:
        for path, name in parse_week(get(WEEK)):
            got = parse_event(get(BASE + path))
            if got:
                events[path] = {"name": name, **got}
            time.sleep(0.3)
        store.pop("last_error", None)
    except Exception as e:
        store["last_error"] = str(e)[:200]
    cut = (datetime.now(NY) - timedelta(days=14)).strftime("%Y-%m-%d")
    store["events"] = {k: v for k, v in events.items() if v.get("release", "") >= cut}
    STORE.write_text(json.dumps(store, ensure_ascii=False))
    return store


def fill_consensus(release_day: date, rows: list[dict], store: dict | None = None) -> list[dict]:
    """예상치가 빈 속보 대상 행을 Econoday 컨센서스로 채운다 (행 dict를 직접 고침)."""
    from data.consensus import parse_value
    from data.release_flash import EXTRA
    from data.release_insight import TRIGGERS
    todo = [x for x in rows if (x.get("eventName") or "").strip().lower() in TRIGGERS | EXTRA
            and ":" in (x.get("gmt") or "") and parse_value(x.get("consensus")) is None]
    if not todo:
        return rows
    store = refresh() if store is None else store
    for x in todo:
        name = x["eventName"].strip().lower()
        h, mi = map(int, x["gmt"].strip().split(":"))
        t = datetime(release_day.year, release_day.month, release_day.day, h, mi)
        cands = []
        for ev in (store.get("events") or {}).values():
            rel = datetime.fromisoformat(ev["release"])
            if abs((rel - t).total_seconds()) <= 300:
                cands += [r for r in ev["rows"] if nasdaq_name(ev["name"], r["label"]) == name
                          and parse_value(r["consensus"]) is not None]
        same = sum((y.get("eventName") or "").strip().lower() == name and y.get("gmt") == x.get("gmt") for y in rows)
        if len(cands) > 1 or same > 1:
            prev = parse_value(x.get("previous"))
            cands = [r for r in cands if prev is not None and parse_value(r["prior"]) == prev]
        if len(cands) == 1:
            x["consensus"] = cands[0]["consensus"]
    return rows
