"""BLS(노동통계국) 공식 API에서 발표 직후 실제치를 직접 받는다 (Nasdaq 캘린더보다 빠름).

- 대상: CPI·근원 CPI(전월비·전년비), PPI·근원 PPI(전월비), 비농업 고용, 실업률, 평균 시간당 임금, JOLTS 구인건수
- 발표 시각부터 BLS_WINDOW 동안만, 값을 못 받은 지표가 있을 때만 조회 (키 있으면 1분, 없으면 2분 간격)
  · .env의 BLS_API_KEY가 있으면 v2(하루 500회), 없으면 v1(하루 25회)
- 받은 값은 .cache/bls_actuals.json에 영구 저장 → 다시 조회하지 않음
- 기준월 확인: 발표월 − LAG개월(JOLTS는 2, 나머지 1)과 BLS 최신 기준월이 같을 때만 그 발표의 값으로 본다
  (아직 갱신 전이면 이전 달 값을 잘못 붙이지 않음 → Nasdaq 값으로 대체)
- 전월비·전년비는 BLS 방식대로 공표 지수(소수 3자리)로 계산해 소수 1자리 반올림
"""
import json
import time
from datetime import datetime, timedelta

import requests

import config

# FF 지표명 → (BLS 시리즈, 계산, 기준월 시차)
# 계산: m/m = 전월비 %, y/y = 전년비 %, diff = 전월 대비 증감(천 명 → K), level = 원값 %, jolts = 천 건 → M
SERIES = {
    "CPI m/m": ("CUSR0000SA0", "m/m", 1),
    "CPI y/y": ("CUUR0000SA0", "y/y", 1),
    "Core CPI m/m": ("CUSR0000SA0L1E", "m/m", 1),
    "Core CPI y/y": ("CUUR0000SA0L1E", "y/y", 1),
    "PPI m/m": ("WPSFD4", "m/m", 1),
    "PPI y/y": ("WPUFD4", "y/y", 1),
    "Core PPI m/m": ("WPSFD49104", "m/m", 1),
    "Core PPI y/y": ("WPUFD49104", "y/y", 1),
    "Non-Farm Employment Change": ("CES0000000001", "diff", 1),
    "Unemployment Rate": ("LNS14000000", "level", 1),
    "Average Hourly Earnings m/m": ("CES0500000003", "m/m", 1),
    "Average Hourly Earnings y/y": ("CES0500000003", "y/y", 1),
    "JOLTS Job Openings": ("JTS000000000000000JOL", "jolts", 2),
}
# Nasdaq 캘린더 지표명(소문자) → 후보 (전월비·전년비가 같은 이름으로 오면 이전치와 가까운 쪽)
NASDAQ = {
    "cpi": ["CPI m/m", "CPI y/y"], "core cpi": ["Core CPI m/m", "Core CPI y/y"],
    "ppi": ["PPI m/m", "PPI y/y"], "core ppi": ["Core PPI m/m", "Core PPI y/y"],
    "nonfarm payrolls": ["Non-Farm Employment Change"], "unemployment rate": ["Unemployment Rate"],
    # Nasdaq은 임금 전월비·전년비를 같은 이름으로 두 줄 올림 → 둘 다 후보, 이전치에 가까운 쪽으로 채움 (2026-12-04 전년비 줄에 전월비가 들어간 문제)
    "average hourly earnings": ["Average Hourly Earnings m/m", "Average Hourly Earnings y/y"],
    "average hourly earnings (yoy)": ["Average Hourly Earnings y/y"],
    "jolts job openings": ["JOLTS Job Openings"],
}
BLS_WINDOW = timedelta(minutes=40)
STORE = config.CACHE_DIR / "bls_actuals.json"
_V1 = "https://api.bls.gov/publicAPI/v1/timeseries/data/"
_V2 = "https://api.bls.gov/publicAPI/v2/timeseries/data/"


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def fetch(series_ids: list[str], year: int, start: int | None = None) -> dict[str, dict[tuple[int, int], float]]:
    """{시리즈: {(연, 월): 값}} — start년(기본: 작년) 1월부터 year년까지 (전년비 계산용)."""
    body = {"seriesid": series_ids, "startyear": str(year - 1 if start is None else start), "endyear": str(year)}
    key = getattr(config, "BLS_API_KEY", None)
    if key:
        body["registrationkey"] = key
    r = requests.post(_V2 if key else _V1, json=body, timeout=20)
    r.raise_for_status()
    j = r.json()
    if j.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError(f"BLS: {j.get('status')} {j.get('message')}")
    out = {}
    for s in j["Results"]["series"]:
        vals = {}
        for x in s["data"]:
            if x["period"].startswith("M") and x["period"] != "M13":
                try:
                    vals[(int(x["year"]), int(x["period"][1:]))] = float(x["value"])
                except ValueError:  # '-' (미발표·결측)
                    pass
        out[s["seriesID"]] = vals
    return out


def _shift(ym: tuple[int, int], months: int) -> tuple[int, int]:
    n = ym[0] * 12 + ym[1] - 1 - months
    return n // 12, n % 12 + 1


def compute(vals: dict[tuple[int, int], float], calc: str, ref: tuple[int, int]) -> str | None:
    """기준월 ref의 표시값 (FF 표기: '0.3%', '94K', '4.1%', '7.74M'). 필요한 달이 없으면 None."""
    cur = vals.get(ref)
    if cur is None:
        return None
    if calc == "level":
        return f"{cur:.1f}%"
    if calc == "jolts":
        return f"{cur / 1000:.2f}M"
    base = vals.get(_shift(ref, 12 if calc == "y/y" else 1))
    if base is None:
        return None
    if calc == "diff":
        return f"{cur - base:,.0f}K"
    pct = (cur / base - 1) * 100
    return f"{round(pct + 1e-9, 1) + 0.0:.1f}%"  # + 0.0: -0.0 → 0.0


def actuals(events: list[tuple[str, datetime]], now: datetime) -> dict[tuple[str, str], str]:
    """events: [(FF 지표명, 발표 시각(미 동부, tz 포함))] → {(지표명, 발표시각 iso): 실제치}.
    저장된 값은 바로 돌려주고, 발표 후 BLS_WINDOW 안인데 아직 없는 것만 BLS에 묻는다."""
    store = _load()
    vals = store.setdefault("values", {})
    out, need = {}, []
    for title, t in events:
        if title not in SERIES or t > now:
            continue
        k = f"{title}|{t.isoformat()}"
        if k in vals:
            out[(title, t.isoformat())] = vals[k]
        elif now - t <= BLS_WINDOW:
            need.append((title, t, k))
    gap = 60 if getattr(config, "BLS_API_KEY", None) else 120
    if not need or time.time() - store.get("last_query", 0) < gap:
        return out
    store["last_query"] = time.time()
    try:
        # 기준월 연도로 범위를 잡음: 1월 발표(12월 자료)의 전년비는 재작년 12월 값이 필요
        # (2027-01 CPI 전년비: 발표 연도 기준 '작년 1월부터'면 2025-12가 없어 계산 안 됨)
        refs = [_shift((t.year, t.month), SERIES[ti][2])[0] for ti, t, _ in need]
        data = fetch(sorted({SERIES[ti][0] for ti, _, _ in need}), max(refs), start=min(refs) - 1)
    except Exception as e:
        store["last_error"] = str(e)[:200]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
        return out
    for title, t, k in need:
        sid, calc, lag = SERIES[title]
        v = compute(data.get(sid, {}), calc, _shift((t.year, t.month), lag))
        if v is not None:
            vals[k] = out[(title, t.isoformat())] = v
    STORE.write_text(json.dumps(store, ensure_ascii=False))
    return out


def fill_nasdaq_rows(release_day, rows: list[dict], now: datetime) -> list[dict]:
    """Nasdaq 캘린더 행 중 BLS 지표인데 실제치가 빈 것을 BLS 값으로 채운다 (채운 행엔 "source": "BLS").
    ⚡속보·🧠 발표 해석·금리 알림 등 Nasdaq 행을 쓰는 곳이 모두 BLS 값을 먼저 보게 된다."""
    from zoneinfo import ZoneInfo

    from data.consensus import parse_value
    ny = ZoneInfo("America/New_York")
    todo = []
    for x in rows:
        cands = NASDAQ.get((x.get("eventName") or "").strip().lower())
        gmt = (x.get("gmt") or "").strip()
        if not cands or parse_value(x.get("actual")) is not None or ":" not in gmt:
            continue
        h, m = map(int, gmt.split(":"))
        t = datetime(release_day.year, release_day.month, release_day.day, h, m, tzinfo=ny)
        todo.append((x, t, cands))
    if not todo:
        return rows
    got = actuals([(c, t) for _, t, cands in todo for c in cands], now)
    for x, t, cands in todo:
        vals = [(c, got[(c, t.isoformat())]) for c in cands if (c, t.isoformat()) in got]
        if not vals or len(vals) < len(cands):  # 전월비만 받고 전년비는 아직이면 전년비 줄에 전월비가 붙을 수 있어 기다림
            continue
        ref = parse_value(x.get("previous")) if parse_value(x.get("previous")) is not None else parse_value(x.get("consensus"))
        if len(vals) > 1 and ref is not None:  # 전월비(0.3)와 전년비(3.0) 중 이전치와 가까운 쪽
            vals.sort(key=lambda cv: abs(parse_value(cv[1]) - ref))
        x["actual"], x["source"] = vals[0][1], "BLS"
    return rows
