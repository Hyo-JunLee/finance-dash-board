"""Nasdaq 경제 캘린더: 과거 날짜의 실제치·컨센서스·이전치 (API 키 불필요).

주의
- date=D로 조회하면 미 동부 D-1일 발표분이 나온다 (하루 밀림) → fetch_day()가 보정
- 'gmt' 칸은 서머타임 없이 늘 UTC−5 → fetch_day()가 뉴욕 현지 시각으로 바꿔 줌 (3~11월 +1시간)
- 전월비·전년비가 같은 이름으로 온다 → 기준값과 가장 가까운 행을 고른다
- 일부 실제치는 원 지수와도 맞지 않아(예: CPI 전년비) 실제치는 FRED를 쓰고 여기선 컨센서스 위주로 사용
- 요청은 모두 nasdaq_get()을 거친다: 실패하면 모든 프로세스가 공유하는 파일(.cache/nasdaq_backoff.json)에 적고
  30분 → 1시간 → … 최대 6시간 동안 요청하지 않는다 (2026-12-18 Akamai가 이 맥 요청을 거부 — 잦은 재시도로 차단이 길어지지 않게)
- Nasdaq 일정을 못 받고 저장본도 없으면 ForexFactory 이번 주 일정으로 같은 모양의 행을 만든다 (ff_rows, "frame": "FF")
  → 원 발표처 실제치 채우기·⚡속보·🔎즉시 해석이 그대로 돈다. FF에 없는 줄(전년비 일부·컨트롤 그룹·5년 기대인플레 등)은 빠짐
- 갱신 주기: 오늘 미국 일정은 발표 시간대(미 동부 평일 08:10~12:30)에만 1분, 그 밖엔 15분
"""
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

import config

API = "https://api.nasdaq.com/api/calendar/economicevents"
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.nasdaq.com",
    "Referer": "https://www.nasdaq.com/",
}
DISK_DIR = config.CACHE_DIR / "nasdaq"
DISK_DIR.mkdir(exist_ok=True)
BACKOFF = config.CACHE_DIR / "nasdaq_backoff.json"
BACKOFF_FIRST, BACKOFF_MAX = 30 * 60, 6 * 3600


class NasdaqBackoff(RuntimeError):
    """최근 실패로 Nasdaq 요청을 쉬는 중."""


def backoff_state(path=None) -> dict:
    """{'until': epoch초, 'fails': 연속 실패 수, 'error': 마지막 오류} (없으면 {})."""
    try:
        return json.loads((path or BACKOFF).read_text())
    except (FileNotFoundError, ValueError):
        return {}


def nasdaq_get(url: str, params: dict, timeout: int = 15, get=None, path=None, now: float | None = None):
    """api.nasdaq.com 요청 (모든 Nasdaq 호출 공용). 쉬는 중이면 NasdaqBackoff, 실패하면 쉬는 시간을 두 배로 늘린다.
    빈 응답은 실패로 보지 않는다 (호출하는 쪽이 처리)."""
    path, now = path or BACKOFF, time.time() if now is None else now
    st = backoff_state(path)
    if now < st.get("until", 0):
        raise NasdaqBackoff(f"Nasdaq 요청 쉬는 중 ({datetime.fromtimestamp(st['until']):%H:%M}까지 · "
                            f"연속 실패 {st.get('fails', 0)}회 · {st.get('error', '')[:80]})")
    try:
        r = (get or requests.get)(url, params=params, headers=_HEADERS, timeout=timeout)
        r.raise_for_status()
        data = r.json()
    except Exception as e:
        fails = st.get("fails", 0) + 1
        wait = min(BACKOFF_FIRST * 2 ** (fails - 1), BACKOFF_MAX)
        try:
            path.write_text(json.dumps({"until": now + wait, "fails": fails, "error": f"{type(e).__name__}: {e}"[:300],
                                        "since": st.get("since", now)}, ensure_ascii=False))
        except Exception:
            pass
        raise
    if st:
        path.unlink(missing_ok=True)
    return data

_NUM = re.compile(r"^(-?[\d.]+)\s*([%KMBT]?)")


def parse_value(text: str | None) -> float | None:
    """'0.3%' → 0.3, '197K' → 197, '1,774K' → 1774. 빈칸·&nbsp; → None."""
    m = _NUM.match((text or "").replace(",", "").replace("&nbsp;", "").strip())
    return float(m.group(1)) if m else None


# ForexFactory 지표명 → Nasdaq 지표명(소문자) — 원 발표처 채우기(bls·bea·census·ism·adp·umich·claims·fjuice·fed_rate)가 쓰는 이름
FF_TO_NASDAQ = {
    "CPI m/m": "cpi", "CPI y/y": "cpi", "Core CPI m/m": "core cpi", "Core CPI y/y": "core cpi",
    "PPI m/m": "ppi", "PPI y/y": "ppi", "Core PPI m/m": "core ppi", "Core PPI y/y": "core ppi",
    "PCE Price Index m/m": "pce price index", "PCE Price Index y/y": "pce price index",
    "Core PCE Price Index m/m": "core pce price index", "Core PCE Price Index y/y": "core pce price index",
    "Non-Farm Employment Change": "nonfarm payrolls", "Unemployment Rate": "unemployment rate",
    "Average Hourly Earnings m/m": "average hourly earnings", "Average Hourly Earnings y/y": "average hourly earnings (yoy)",
    "Unemployment Claims": "initial jobless claims", "JOLTS Job Openings": "jolts job openings",
    "ADP Non-Farm Employment Change": "adp nonfarm employment change", "ADP Weekly Employment Change": "adp employment change weekly",
    "ISM Manufacturing PMI": "ism manufacturing pmi", "ISM Services PMI": "ism services pmi",
    "Retail Sales m/m": "retail sales", "Core Retail Sales m/m": "core retail sales",
    "Advance GDP q/q": "gdp", "Prelim GDP q/q": "gdp", "Final GDP q/q": "gdp",
    "Federal Funds Rate": "fed interest rate decision",
    "Prelim UoM Consumer Sentiment": "michigan consumer sentiment", "Revised UoM Consumer Sentiment": "michigan consumer sentiment",
    "Prelim UoM Inflation Expectations": "michigan 1-year inflation expectations",
    "Revised UoM Inflation Expectations": "michigan 1-year inflation expectations",
    "Flash Manufacturing PMI": "s&p global manufacturing pmi", "Final Manufacturing PMI": "s&p global manufacturing pmi",
    "Flash Services PMI": "s&p global services pmi", "Final Services PMI": "s&p global services pmi",
    "CB Consumer Confidence": "cb consumer confidence",
}


def ff_rows(release_day: date, events: list[dict] | None = None) -> list[dict]:
    """ForexFactory 이번 주 일정 중 미 동부 release_day의 미국 지표 → Nasdaq 모양 행 (gmt는 뉴욕 시각, actual 비움)."""
    if events is None:
        from data.econ_calendar import _load_ff_events
        events = _load_ff_events()
    ny, out = ZoneInfo("America/New_York"), []
    for e in events:
        if e.get("country") != "USD" or e.get("impact") == "Holiday":
            continue
        try:
            t = datetime.fromisoformat(e["date"]).astimezone(ny)
        except (KeyError, ValueError):
            continue
        if t.date() != release_day:
            continue
        title = (e.get("title") or "").strip()
        out.append({"gmt": f"{t:%H:%M}", "eventName": FF_TO_NASDAQ.get(title, title), "actual": "",
                    "consensus": (e.get("forecast") or "").strip(), "previous": (e.get("previous") or "").strip(),
                    "frame": "FF"})
    return out


def fetch_day(release_day: date) -> list[dict]:
    """미 동부 release_day에 발표된 미국 지표 목록. BLS 지표(CPI·PPI·고용·JOLTS)·BEA 지표(PCE·GDP)·소매판매(Census)·ISM PMI는 Nasdaq이 비워 둔
    실제치를 원 발표처 값으로 채운다 (data/bls.py·data/ism.py — Nasdaq 게시가 30분 넘게 늦는 경우가 있음)."""
    err = None
    _STALE.discard(release_day)
    try:
        rows = _fetch_day_nasdaq(release_day)
    except Exception as e:
        rows, err = None, e
    if rows and release_day in _STALE:  # Nasdaq 차단 중 옛 저장본 → 그 뒤 추가된 지표·예상치를 ForexFactory로 보탬
        try:
            rows = merge_ff(rows, ff_rows(release_day))
        except Exception:
            pass
    if not rows:  # Nasdaq 차단·장애로 저장본도 없음 → ForexFactory 일정을 틀로
        try:
            ff = ff_rows(release_day)
        except Exception:
            ff = []
        if ff:
            rows = ff
        elif err is not None:
            raise err
    try:  # 빈 예상치는 Econoday 컨센서스로 (FF가 PCE 전월비·전년비 등을 안 줄 때)
        from data import econoday
        econoday.fill_consensus(release_day, rows)
    except Exception:
        pass
    try:
        rows = _gdp_previous(release_day, rows)
    except Exception:
        pass
    now = datetime.now(ZoneInfo("America/New_York"))
    from data import adp, backup_feed, bea, bls, cb, census, claims, fed_rate, fjuice, ism, umich  # PCE·GDP는 BEA, 소매판매는 Census, ISM PMI는 ISM 보도자료, 미시간대·컨퍼런스보드는 홈페이지, 기준금리는 연준 성명서
    for fill in (bls.fill_nasdaq_rows, bea.fill_nasdaq_rows, census.fill_nasdaq_rows, ism.fill_nasdaq_rows,
                 adp.fill_nasdaq_rows, adp.fill_weekly_rows, umich.fill_nasdaq_rows, cb.fill_nasdaq_rows, fed_rate.fill_nasdaq_rows,
                 claims.fill_nasdaq_rows, fjuice.fill_nasdaq_rows,
                 backup_feed.fill_nasdaq_rows):  # S&P PMI는 marketfeed 텔레그램(공식 사이트 WAF), 맨 끝은 빈 속보 대상 공통 보조 소스
        try:
            rows = fill(release_day, rows, now)
        except Exception:
            pass
    return rows


def _gdp_previous(release_day: date, rows: list[dict], ff: list[dict] | None = None) -> list[dict]:
    """GDP 이전치를 FF 값(같은 분기의 직전 추정치)으로. Nasdaq은 잠정치·확정치에도 전 분기 값을 줌
    (2026-12-23 3분기 확정치 속보가 '이전 2.2%'(2분기)로 나감 — 직전 추정치는 4.3%)."""
    gdp = [x for x in rows if (x.get("eventName") or "").strip().lower() == "gdp" and x.get("frame") != "FF"]
    if not gdp:
        return rows
    ff = [f for f in (ff_rows(release_day) if ff is None else ff) if f["eventName"] == "gdp" and parse_value(f.get("previous")) is not None]
    for x in gdp:
        same = [f for f in ff if f["gmt"] == (x.get("gmt") or "").strip()]
        if len(same) == 1:
            x["previous"] = same[0]["previous"]
    return rows


_STALE: set[date] = set()  # Nasdaq 요청이 실패해 디스크 저장본을 돌려준 날짜 (fetch_day가 ForexFactory로 보탬)
_ALIAS = {"ism non-manufacturing pmi": "ism services pmi"}


def merge_ff(rows: list[dict], ff: list[dict]) -> list[dict]:
    """옛 Nasdaq 저장본 + ForexFactory 일정. 2026-12-22: 12/15에 받아 둔 저장본에 ADP 주간 행이 없고 CB 예상치가 비어
    ADP 주간 속보가 안 나감 → 저장본에 없는 지표(같은 시각·같은 이름 기준)는 FF 행을 더하고, 빈 예상·이전치는 FF 값으로 채운다.
    같은 이름이 어느 쪽이든 두 줄 이상이면(근원 PCE 전월비·전년비 등 — FF엔 전월비만 있기도 함) 이전치가 같은 FF 행에서만 채운다.
    더하는 행은 속보·해석 대상 지표만 (이름만 다른 'Personal Income' ↔ 'Personal Income m/m' 같은 중복 방지)."""
    from data.release_flash import EXTRA
    from data.release_insight import TRIGGERS

    def key(x):
        n = (x.get("eventName") or "").strip().lower()
        return (x.get("gmt") or "").strip(), _ALIAS.get(n, n)
    out = [dict(x) for x in rows]
    for x in out:
        same = [f for f in ff if key(f) == key(x)]
        if len(same) > 1 or sum(key(y) == key(x) for y in out) > 1:
            prev = parse_value(x.get("previous"))
            same = [f for f in same if prev is not None and parse_value(f.get("previous")) == prev]
        if len(same) == 1:
            for k in ("consensus", "previous"):
                if parse_value(x.get(k)) is None and parse_value(same[0].get(k)) is not None:
                    x[k] = same[0][k]
    have = {key(x) for x in out}
    out += [dict(f) for f in ff if key(f) not in have and key(f)[1] in TRIGGERS | EXTRA]
    return sorted(out, key=lambda x: (x.get("gmt") or "").strip())


def _fetch_day_nasdaq(release_day: date) -> list[dict]:
    """미 동부 release_day에 발표된 미국 지표 목록. 'gmt'는 실제 뉴욕 시각으로 바꿔 돌려준다
    (Nasdaq 원본은 서머타임 없이 늘 UTC−5라 3~11월엔 1시간 이름: 8월 CPI 08:30 EDT → '07:30', 7월 FOMC 14:00 → '13:00')."""
    return [_to_new_york(release_day, x) for x in _fetch_day_nasdaq_raw(release_day)]


def _to_new_york(release_day: date, x: dict) -> dict:
    """Nasdaq 행의 'gmt'(UTC−5 고정) → 뉴욕 현지 시각 'HH:MM'. 시각이 아니거나 날짜가 넘어가면 그대로."""
    t = (x.get("gmt") or "").strip()
    if not re.fullmatch(r"\d{1,2}:\d{2}", t):
        return x
    h, m = map(int, t.split(":"))
    ny = datetime(release_day.year, release_day.month, release_day.day, h, m,
                  tzinfo=timezone(timedelta(hours=-5))).astimezone(ZoneInfo("America/New_York"))
    return {**x, "gmt": f"{ny:%H:%M}"} if ny.date() == release_day else x


def _fetch_day_nasdaq_raw(release_day: date) -> list[dict]:
    """미 동부 release_day에 발표된 미국 지표 목록 (Nasdaq 원본, 시각은 UTC−5 그대로). 지난 날짜는 디스크에 영구 저장."""
    path = DISK_DIR / f"{release_day.isoformat()}.json"
    us_today = datetime.now(ZoneInfo("America/New_York")).date()
    settled = release_day < us_today - timedelta(days=1)  # 실제치까지 확정된 날짜 (미 동부 기준)
    cached = json.loads(path.read_text()) if path.exists() else None
    age = time.time() - path.stat().st_mtime if path.exists() else 0
    # Nasdaq이 가끔 평일을 통째로 빈 목록으로 준다(11/19·11/23 사례) → 빈 결과는 확정으로 보지 않고 30분마다 다시 받는다
    from data.release_flash import in_window
    if release_day >= us_today:  # 오늘 발표분: 발표 시간대엔 1분 (속보용), 그 밖엔 15분
        fresh = 60 if in_window(datetime.now(ZoneInfo("America/New_York"))) else 900
    else:
        fresh = 300
    if cached is not None and ((settled and cached) or age < (fresh if cached or not settled else 1800)):
        return cached
    query_day = release_day + timedelta(days=1)  # API 날짜가 하루 밀려 있음
    try:
        rows = (nasdaq_get(API, {"date": query_day.isoformat()}).get("data") or {}).get("rows") or []
    except Exception:
        if cached is not None:
            _STALE.add(release_day)
            return cached
        raise
    us = [
        {k: x.get(k) for k in ("gmt", "eventName", "actual", "consensus", "previous")}
        for x in rows if x.get("country") == "United States"
    ]
    if not us and cached:  # 일시적인 빈 응답이 이미 받은 값을 지우지 않게
        path.touch()
        return cached
    path.write_text(json.dumps(us, ensure_ascii=False))
    return us


def find_event(release_day: date, event_name: str, near: float | None) -> dict | None:
    """이름이 같은 행 중 실제치가 near(FRED 값)에 가장 가까운 행.

    반환: {"actual", "consensus", "previous"} (숫자, 없으면 None), "time" (미 동부 "HH:MM")
    """
    # 대소문자 무시: Nasdaq은 PCE 전월비/전년비를 'PCE price index'/'PCE Price index'로 준다
    rows = [x for x in fetch_day(release_day) if x["eventName"].lower() == event_name.lower()]
    rows = [
        {"actual": parse_value(x["actual"]), "consensus": parse_value(x["consensus"]),
         "previous": parse_value(x["previous"]), "time": (x.get("gmt") or "").strip()}
        for x in rows
    ]
    rows = [x for x in rows if x["actual"] is not None or x["consensus"] is not None]
    if not rows:
        return None
    if near is None or len(rows) == 1:
        return rows[0]
    return min(rows, key=lambda x: abs((x["actual"] if x["actual"] is not None else x["previous"] or 0) - near))


def release_time_kst(release_day: date, et_time: str | None) -> datetime | None:
    """미 동부 발표일·시각 → KST. 'gmt'는 fetch_day()가 뉴욕 현지 시각으로 바꿔 둔 값 (원본은 UTC−5 고정)."""
    if not et_time or not re.fullmatch(r"\d{1,2}:\d{2}", et_time):
        return None
    h, m = map(int, et_time.split(":"))
    et = datetime(release_day.year, release_day.month, release_day.day, h, m, tzinfo=ZoneInfo("America/New_York"))
    return et.astimezone(ZoneInfo("Asia/Seoul")).replace(tzinfo=None)


_SUFFIX = re.compile(r"[%KMBT]$")


def _decimals(text: str | None) -> int:
    m = re.search(r"\.(\d+)", text or "")
    return len(m.group(1)) if m else 0


WORLD_DIR = config.CACHE_DIR / "nasdaq_world"
EST = timezone(timedelta(hours=-5))  # Nasdaq 'gmt' 원본은 서머타임 없이 늘 UTC−5 (ECB 14:15 CET → 08:15, 8월 CPI 08:30 EDT → 07:30)


def fetch_day_world(release_day: date) -> list[dict]:
    """Nasdaq 일정 원본 (모든 나라, release_day는 UTC−5 날짜). 지난 날짜는 디스크에 영구 저장, 오늘·어제 15분, 앞으로 3시간."""
    WORLD_DIR.mkdir(exist_ok=True)
    path = WORLD_DIR / f"{release_day.isoformat()}.json"
    today = datetime.now(EST).date()
    cached = json.loads(path.read_text()) if path.exists() else None
    age = time.time() - path.stat().st_mtime if path.exists() else 0
    # 지난 날짜는 영구, 오늘·어제는 15분 (실제치), 앞으로 날짜는 3시간 (예상·이전만 바뀜)
    ttl = 900 if release_day <= today else 3 * 3600
    if cached and (release_day < today - timedelta(days=1) or age < ttl):
        return cached
    try:
        data = nasdaq_get(API, {"date": (release_day + timedelta(days=1)).isoformat()})
        rows = [{k: x.get(k) for k in ("gmt", "country", "eventName", "actual", "consensus", "previous")}
                for x in (data.get("data") or {}).get("rows") or []]
    except Exception:
        if cached is not None:
            _STALE.add(release_day)
            return cached
        raise
    if rows:  # 가끔 오는 빈 응답은 저장하지 않음
        path.write_text(json.dumps(rows, ensure_ascii=False))
        return rows
    return cached or []


def match_actual(release_et: datetime, title: str, forecast: str | None, previous: str | None,
                 rows: list[dict] | None = None) -> str | None:
    """ForexFactory 일정 1건에 해당하는 Nasdaq 실제치를 FF 표기 형식으로 반환 (없으면 None).

    두 사이트의 지표 이름이 달라(예: 'ISM Services PMI' ↔ 'ISM Non-Manufacturing PMI')
    같은 날 ±5분에 발표된 항목 중 이전치·예상치 일치와 이름 유사도로 가장 그럴듯한 것을 고른다.
    """
    from difflib import SequenceMatcher

    cands, rows = (fetch_day(release_et.date()) if rows is None else rows), []
    for x in cands:
        t = (x.get("gmt") or "").strip()
        if not re.fullmatch(r"\d{1,2}:\d{2}", t) or parse_value(x["actual"]) is None:
            continue
        h, m = map(int, t.split(":"))
        if abs((h * 60 + m) - (release_et.hour * 60 + release_et.minute)) <= 5:
            rows.append(x)
    fc, prev = parse_value(forecast), parse_value(previous)

    def same(a, b):
        return a is not None and b is not None and abs(a - b) < 1e-6

    def score(x):
        s = SequenceMatcher(None, title.lower(), x["eventName"].lower()).ratio()
        s += 2 if same(prev, parse_value(x["previous"])) else 0
        s += 2 if same(fc, parse_value(x["consensus"])) else 0
        return s

    if not rows:
        return None
    best = max(rows, key=score)
    if score(best) < 0.9:  # 이름도 안 비슷하고 수치도 안 맞으면 다른 지표로 본다
        return None
    value = parse_value(best["actual"])
    ref = forecast or previous or ""
    suffix = (_SUFFIX.search(ref.strip()) or _SUFFIX.search(best["actual"].strip()) or [""])[0]
    return f"{value:,.{_decimals(ref) if ref else _decimals(best['actual'])}f}{suffix}"
