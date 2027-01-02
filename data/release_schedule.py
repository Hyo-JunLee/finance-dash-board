"""주요 지표의 다음 발표일을 발표 기관 공식 일정에서 찾는다 (FRED 일정보다 먼저 씀).

- 배경: FRED는 새해 발표 일정을 늦게 올림. 2027-01-02 기준 CPI·PPI·고용·소매판매·PCE·GDP 모두 2026년 12월이 마지막이라
  대시보드 '다음 발표'가 '일정 미등록'으로 나옴
- BEA(PCE·GDP): apps.bea.gov/API/signup/release_dates.json, {발표 이름: {"release_dates": [UTC ISO 시각…]}}
- Census(소매판매): economic-indicators/calendar-listview.html, 표 줄 '<a>Advance Monthly Sales for Retail and Food Services</a>'
  + '<td sorttable_customkey="202701150830">' (뉴욕 시각 YYYYMMDDHHMM)
- BLS(CPI·PPI·고용): 일정 페이지·ICS 모두 봇 차단(403) → 우회하지 않음. 대신 Econoday 이번 주 페이지에 보이는 발표일을 모음
  (Econoday는 이번 주만 보여줌. 다른 주를 요청하면 이번 주로 돌려보냄). 한 번 본 날짜는 저장해 둠
- 저장: .cache/release_schedule.json, REFRESH마다 다시 받음. 받기 실패면 저장된 것을 그대로 씀
"""
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

STORE = config.CACHE_DIR / "release_schedule.json"
REFRESH = 12 * 3600
NY = ZoneInfo("America/New_York")
BEA = "https://apps.bea.gov/API/signup/release_dates.json"
CENSUS = "https://www.census.gov/economic-indicators/calendar-listview.html"
ECONODAY = "https://us.econoday.com/byweek?cust=us"
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}

# FRED 시계열 → (출처, 발표 이름)
SOURCE = {
    "PCEPI": ("bea", "Personal Income and Outlays"),
    "PCEPILFE": ("bea", "Personal Income and Outlays"),
    "A191RL1Q225SBEA": ("bea", "Gross Domestic Product"),
    "RSAFS": ("census", "Advance Monthly Sales for Retail and Food Services"),
    "CPIAUCNS": ("econoday", "consumer price index"),
    "CPIAUCSL": ("econoday", "consumer price index"),
    "CPILFENS": ("econoday", "consumer price index"),
    "PPIFIS": ("econoday", "producer price index"),
    "PPIFES": ("econoday", "producer price index"),
    "PAYEMS": ("econoday", "employment situation"),
    "UNRATE": ("econoday", "employment situation"),
}
_MON = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def _text(s: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ").split())


def parse_bea(data: dict) -> dict[str, list[str]]:
    """BEA JSON → {발표 이름: [뉴욕 날짜 ISO…]}."""
    out = {}
    for name, v in data.items():
        days = set()
        for ts in (v or {}).get("release_dates", []) if isinstance(v, dict) else []:
            try:
                days.add(datetime.fromisoformat(ts).astimezone(NY).date().isoformat())
            except ValueError:
                continue
        if days:
            out[name] = sorted(days)
    return out


def parse_census(page: str) -> dict[str, list[str]]:
    """Census 일정 표 → {발표 이름: [날짜 ISO…]}."""
    out: dict[str, set] = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        m = re.search(r'sorttable_customkey="(\d{8})\d{4}"', tr)
        a = re.search(r"<a[^>]*>(.*?)</a>", tr, re.S)
        if m and a:
            d = m.group(1)
            out.setdefault(_text(a.group(1)), set()).add(f"{d[:4]}-{d[4:6]}-{d[6:]}")
    return {k: sorted(v) for k, v in out.items()}


def parse_econoday_week(page: str, today: date) -> dict[str, list[str]]:
    """Econoday 주간 페이지 → {행사 이름(소문자): [날짜 ISO…]}. 요일 머리칸('Monday Dec 28')과 events 칸을 순서대로 짝지음.
    연도는 머리칸에 없어서 오늘에서 가장 가까운 해로 정함."""
    heads = [_text(h) for h in re.findall(r"<td[^>]*class='navwkday'[^>]*>(.*?)</td>", page, re.S)]
    cells = re.split(r"<td[^>]*class='events'[^>]*>", page)[1:]
    if not heads or len(heads) != len(cells):
        return {}
    out: dict[str, set] = {}
    for head, cell in zip(heads, cells):
        m = re.search(r"([A-Z][a-z]{2}) (\d{1,2})$", head)
        if not m or m.group(1) not in _MON:
            continue
        day = min((date(y, _MON[m.group(1)], int(m.group(2))) for y in (today.year - 1, today.year, today.year + 1)),
                  key=lambda d: abs((d - today).days))
        for name in re.findall(r"byevent\?fid=\d+[^']*'>([^<]+)<", cell):
            out.setdefault(_text(name).lower(), set()).add(day.isoformat())
    return {k: sorted(v) for k, v in out.items()}


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except (OSError, ValueError):
        return {}


def refresh(now: float | None = None, get=requests.get) -> dict:
    """REFRESH가 지났으면 세 곳을 다시 받아 저장. 출처별로 실패하면 그 출처는 저장된 것을 유지."""
    now = time.time() if now is None else now
    store = _load()
    if now - store.get("fetched", 0) < REFRESH:
        return store
    today = datetime.fromtimestamp(now, NY).date()
    try:
        r = get(BEA, headers=_H, timeout=20)
        r.raise_for_status()
        store["bea"] = parse_bea(r.json()) or store.get("bea", {})
    except Exception:
        pass
    try:
        r = get(CENSUS, headers=_H, timeout=20)
        r.raise_for_status()
        store["census"] = parse_census(r.text) or store.get("census", {})
    except Exception:
        pass
    try:
        r = get(ECONODAY, headers=_H, timeout=20)
        r.raise_for_status()
        seen = store.get("econoday", {})
        for k, v in parse_econoday_week(r.text, today).items():  # 지난 주에 본 날짜도 남김
            seen[k] = sorted(set(seen.get(k, [])) | set(v))
        store["econoday"] = seen
    except Exception:
        pass
    store["fetched"] = now
    try:
        STORE.parent.mkdir(parents=True, exist_ok=True)
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    except OSError:
        pass
    return store


def next_date(series_id: str, start: date, store: dict | None = None) -> date | None:
    """공식 일정에서 start 이후(당일 포함) 첫 발표일. 출처가 없거나 일정이 없으면 None (→ FRED 일정 사용)."""
    src = SOURCE.get(series_id)
    if not src:
        return None
    if store is None:
        try:
            store = refresh()
        except Exception:
            return None
    days = store.get(src[0], {}).get(src[1], [])
    upcoming = [d for d in days if d >= start.isoformat()]
    return date.fromisoformat(upcoming[0]) if upcoming else None
