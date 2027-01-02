"""주요 지표의 다음 발표일을 발표 기관 공식 일정에서 찾는다 (FRED 일정보다 먼저 씀).

- 배경: FRED는 새해 발표 일정을 늦게 올림. 2027-01-02 기준 CPI·PPI·고용·소매판매·PCE·GDP 모두 2026년 12월이 마지막이라
  대시보드 '다음 발표'가 '일정 미등록'으로 나옴
- BEA(PCE·GDP): apps.bea.gov/API/signup/release_dates.json, {발표 이름: {"release_dates": [UTC ISO 시각…]}}
- Census(소매판매): economic-indicators/calendar-listview.html, 표 줄 '<a>Advance Monthly Sales for Retail and Food Services</a>'
  + '<td sorttable_customkey="202701150830">' (뉴욕 시각 YYYYMMDDHHMM)
- BLS(CPI·PPI·고용): 일정 페이지·ICS 모두 봇 차단(403) → 우회하지 않음. 대신
  · OMB '주요 연방 경제지표 발표 일정' PDF (해마다 9~10월에 다음 해 것이 나옴, 주소가 해마다 달라 PFEI에 직접 적어 둠).
    표: 지표 이름 줄 → '(Data are for …)' 줄 → 1~12월 날짜 12칸('--'는 그달 없음). pypdf로 글자만 뽑아 읽음
  · Econoday 이번 주 페이지에 보이는 발표일 (Econoday는 이번 주만 보여줌. 다른 주를 요청하면 이번 주로 돌려보냄)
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

# 해마다 OMB가 새 PDF를 올리면 여기에 한 줄 추가 (2026-10 게시분 = 2027년 일정)
PFEI = {2027: "https://www.whitehouse.gov/wp-content/uploads/2026/10/FY2027-PFEI.pdf"}
PFEI_REFRESH = 7 * 86400
PFEI_ROWS = ("The Employment Situation", "Consumer Price Index", "Producer Price Indexes", "Personal Income and Outlays",
             "Advance Monthly Sales for Retail and Food Services", "Advance Report on Durable Goods",
             "Employment Cost Index")

_CPI = [("pfei", "Consumer Price Index"), ("econoday", "consumer price index")]
_PPI = [("pfei", "Producer Price Indexes"), ("econoday", "producer price index")]
_JOBS = [("pfei", "The Employment Situation"), ("econoday", "employment situation")]
_PCE = [("bea", "Personal Income and Outlays"), ("pfei", "Personal Income and Outlays")]
_RETAIL = [("census", "Advance Monthly Sales for Retail and Food Services"),
           ("pfei", "Advance Monthly Sales for Retail and Food Services")]
_GDP = [("bea", "Gross Domestic Product")]
# FRED 시계열 → [(출처, 발표 이름)] — 출처 여럿 중 가장 이른 날
SOURCE = {
    "PCEPI": _PCE, "PCEPILFE": _PCE, "A191RL1Q225SBEA": _GDP, "RSAFS": _RETAIL,
    "CPIAUCNS": _CPI, "CPIAUCSL": _CPI, "CPILFENS": _CPI, "PPIFIS": _PPI, "PPIFES": _PPI,
    "PAYEMS": _JOBS, "UNRATE": _JOBS,
}
# 주간 일정용: (짧은 이름, 주간 리뷰용 이름, 출처 목록). 모두 08:30 ET 발표
EVENTS = [
    ("CPI", "CPI (Consumer Price Index)", _CPI),
    ("PPI", "PPI (Producer Price Index)", _PPI),
    ("고용보고서", "Employment Situation (Nonfarm Payrolls·Unemployment Rate)", _JOBS),
    ("PCE", "PCE (Personal Income and Outlays)", _PCE),
    ("GDP", "GDP", _GDP),
    ("소매판매", "Retail Sales", _RETAIL),
    ("내구재", "Durable Goods Orders", [("pfei", "Advance Report on Durable Goods")]),
    ("고용비용지수", "Employment Cost Index", [("pfei", "Employment Cost Index")]),
]
RELEASE_ET = "08:30"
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


_ROW12 = re.compile(r"^\s*((?:\d{1,2}|--)\s+){11}(?:\d{1,2}|--)\s*$")


def parse_pfei(text: str, year: int) -> dict[str, list[str]]:
    """OMB PDF 글자 → {지표 이름: [날짜 ISO…]} (PFEI_ROWS만). 이름 줄 뒤 몇 줄 안의 '12칸 날짜' 줄을 1~12월로 읽음."""
    lines = text.splitlines()
    out = {}
    for name in PFEI_ROWS:
        for i, line in enumerate(lines):
            if not line.strip().startswith(name):
                continue
            for nxt in lines[i + 1:i + 5]:
                if _ROW12.match(nxt):
                    days = []
                    for mo, tok in enumerate(nxt.split(), 1):
                        if tok != "--":
                            try:
                                days.append(date(year, mo, int(tok)).isoformat())
                            except ValueError:
                                pass
                    out[name] = days
                    break
            if name in out:
                break
    return out


def _pfei(store: dict, now: float, get) -> None:
    """해마다의 OMB PDF를 PFEI_REFRESH마다 다시 받아 store['pfei']에 합침 (해별로 따로 저장)."""
    if now - store.get("pfei_fetched", 0) < PFEI_REFRESH:
        return
    import io
    from pypdf import PdfReader
    years = store.get("pfei_years", {})
    for year, url in PFEI.items():
        try:
            r = get(url, headers=_H, timeout=30)
            r.raise_for_status()
            text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(r.content)).pages)
            got = parse_pfei(text, year)
            if got:
                years[str(year)] = got
        except Exception:
            continue
    merged: dict[str, set] = {}
    for got in years.values():
        for k, v in got.items():
            merged.setdefault(k, set()).update(v)
    store["pfei_years"] = years
    store["pfei"] = {k: sorted(v) for k, v in merged.items()}
    store["pfei_fetched"] = now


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
    try:
        _pfei(store, now, get)
    except Exception:
        pass
    store["fetched"] = now
    try:
        STORE.parent.mkdir(parents=True, exist_ok=True)
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    except OSError:
        pass
    return store


def _days(store: dict, sources: list) -> list[str]:
    return sorted({d for src, name in sources for d in store.get(src, {}).get(name, [])})


def _store(store: dict | None) -> dict | None:
    if store is not None:
        return store
    try:
        return refresh()
    except Exception:
        return None


def next_date(series_id: str, start: date, store: dict | None = None) -> date | None:
    """공식 일정에서 start 이후(당일 포함) 첫 발표일. 출처가 없거나 일정이 없으면 None (→ FRED 일정 사용)."""
    sources = SOURCE.get(series_id)
    if not sources or (store := _store(store)) is None:
        return None
    upcoming = [d for d in _days(store, sources) if d >= start.isoformat()]
    return date.fromisoformat(upcoming[0]) if upcoming else None


def events(start: date, end: date, store: dict | None = None) -> list[dict]:
    """start~end(미 동부 날짜, 양끝 포함) 공식 일정의 주요 지표 [{date, et, short, name}], 날짜순."""
    if (store := _store(store)) is None:
        return []
    out = []
    for short, name, sources in EVENTS:
        for d in _days(store, sources):
            if start.isoformat() <= d <= end.isoformat():
                out.append({"date": date.fromisoformat(d), "et": RELEASE_ET, "short": short, "name": name})
    return sorted(out, key=lambda x: (x["date"], x["short"]))
