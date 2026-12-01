"""BEA(경제분석국) 공식 API에서 PCE 물가·GDP 실제치를 발표 직후 직접 받는다 (Nasdaq 캘린더보다 빠름).

- 대상: PCE·근원 PCE 물가(전월비·전년비), 실질 GDP(전기비 연율: 속보치·잠정치·확정치)
  · 전월비: 표 2.8.7(BEA 공표 전월비 그대로), 전년비: 표 2.8.4 지수로 계산, GDP: 표 1.1.1 1행
- .env의 BEA_API_KEY 필요 (없으면 아무것도 하지 않음 → Nasdaq 값)
- 갱신 확인: 표의 'LastRevised' 날짜가 발표일과 같고, 기준 기간(PCE = 발표월 − 1, GDP = 발표 분기 − 1)이 있을 때만 사용
  → GDP 잠정치·확정치처럼 해당 분기 값이 이미 있는 발표도 BEA 갱신 전 옛 값을 붙이지 않음
- 발표 후 WINDOW 동안, 빈 지표가 있을 때만 1분 간격 조회. 받은 값은 .cache/bea_actuals.json에 영구 저장
- BEA API가 가끔 503·빈 응답을 줘서 몇 번 다시 시도
"""
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

API = "https://apps.bea.gov/api/data/"
STORE = config.CACHE_DIR / "bea_actuals.json"
WINDOW = timedelta(minutes=40)
NY = ZoneInfo("America/New_York")
# 지표 → (계산, 표 2.8.x 행 번호). m/m·y/y는 PCE(1행)·근원(25행), gdp는 표 1.1.1 1행
SERIES = {
    "PCE Price Index m/m": ("m/m", "1"), "PCE Price Index y/y": ("y/y", "1"),
    "Core PCE Price Index m/m": ("m/m", "25"), "Core PCE Price Index y/y": ("y/y", "25"),
    "Advance GDP q/q": ("gdp", "1"), "Prelim GDP q/q": ("gdp", "1"), "Final GDP q/q": ("gdp", "1"),
}
# Nasdaq 지표명(소문자) → 후보 (전월비·전년비가 같은 이름으로 오면 이전치와 가까운 쪽)
NASDAQ = {"pce price index": ["PCE Price Index m/m", "PCE Price Index y/y"],
          "core pce price index": ["Core PCE Price Index m/m", "Core PCE Price Index y/y"],
          "gdp": ["Advance GDP q/q"]}
_MONTH = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                      "September", "October", "November", "December"], 1)}


def _get(table: str, freq: str, year: int, key: str, tries: int = 4) -> dict:
    """BEA 표 1개 1년치 → {"revised": date, "data": {행: {기간: 값}}}."""
    params = {"UserID": key, "ResultFormat": "JSON", "method": "GetData", "DataSetName": "NIPA",
              "TableName": table, "Frequency": freq, "Year": str(year)}
    for i in range(tries):
        try:
            r = requests.get(API, params=params, timeout=30)
            if r.status_code == 200 and r.text.startswith("{"):
                break
        except requests.RequestException:
            pass
        time.sleep(2 * (i + 1))
    else:
        raise RuntimeError(f"BEA {table} 응답 없음")
    res = r.json()["BEAAPI"]["Results"]
    if "Error" in res:
        raise RuntimeError(f"BEA {table}: {res['Error']}")
    note = next((n["NoteText"] for n in res.get("Notes", []) if n.get("NoteRef") == table), "")
    m = re.search(r"LastRevised:\s*(\w+) (\d{1,2}), (\d{4})", note)
    revised = date(int(m.group(3)), _MONTH[m.group(1)], int(m.group(2))) if m and m.group(1) in _MONTH else None
    data = {}
    for x in res["Data"]:
        try:
            data.setdefault(x["LineNumber"], {})[x["TimePeriod"]] = float(x["DataValue"].replace(",", ""))
        except ValueError:
            pass
    return {"revised": revised, "data": data}


def ref_period(calc: str, release: date) -> str:
    """발표일 → 기준 기간 ('2026M10' 또는 '2026Q3')."""
    if calc == "gdp":
        q = (release.month - 1) // 3  # 1~3월 발표 → 전년 4분기
        return f"{release.year - 1}Q4" if q == 0 else f"{release.year}Q{q}"
    y, m = (release.year, release.month - 1) if release.month > 1 else (release.year - 1, 12)
    return f"{y}M{m:02d}"


def compute(calc: str, line: str, ref: str, tables: dict) -> str | None:
    """tables: {"T20807": 표, "T20804": 표(올해·작년 합친 data), "T10101": 표} — 발표일 갱신 확인은 호출 쪽에서."""
    if calc == "m/m":
        v = tables["T20807"]["data"].get(line, {}).get(ref)
        return None if v is None else f"{v + 0.0:.1f}%"
    if calc == "y/y":
        idx = tables["T20804"]["data"].get(line, {})
        y, m = int(ref[:4]), ref[5:]
        cur, base = idx.get(ref), idx.get(f"{y - 1}M{m}")
        return None if cur is None or base is None else f"{round((cur / base - 1) * 100 + 1e-9, 1) + 0.0:.1f}%"
    v = tables["T10101"]["data"].get(line, {}).get(ref)
    return None if v is None else f"{v + 0.0:.1f}%"


def fetch_tables(calcs: set[str], year: int, key: str) -> dict:
    t = {}
    if "m/m" in calcs:
        t["T20807"] = _get("T20807", "M", year, key)
    if "y/y" in calcs:
        cur, prev = _get("T20804", "M", year, key), _get("T20804", "M", year - 1, key)
        data = {ln: {**prev["data"].get(ln, {}), **v} for ln, v in cur["data"].items()}
        t["T20804"] = {"revised": cur["revised"], "data": data}
    if "gdp" in calcs:
        t["T10101"] = _get("T10101", "Q", year, key)
    return t


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def actuals(events: list[tuple[str, datetime]], now: datetime, fetch=None) -> dict[tuple[str, str], str]:
    """events: [(지표명, 발표 시각(미 동부))] → {(지표명, 발표시각 iso): 실제치}. bls.actuals와 같은 방식."""
    key = getattr(config, "BEA_API_KEY", None)
    store = _load()
    vals = store.setdefault("values", {})
    out, need = {}, []
    for title, t in events:
        if title not in SERIES or t > now:
            continue
        k = f"{title}|{t.isoformat()}"
        if k in vals:
            out[(title, t.isoformat())] = vals[k]
        elif now - t <= WINDOW:
            need.append((title, t, k))
    if not need or not (key or fetch) or time.time() - store.get("last_query", 0) < 60:
        return out
    store["last_query"] = time.time()
    try:
        calcs = {SERIES[ti][0] for ti, _, _ in need}
        year = min(int(ref_period(SERIES[ti][0], t.date())[:4]) for ti, t, _ in need)  # 1월 발표 → 전년 표
        tables = fetch(calcs) if fetch else fetch_tables(calcs, year, key)
    except Exception as e:
        store["last_error"] = str(e)[:200]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
        return out
    table_of = {"m/m": "T20807", "y/y": "T20804", "gdp": "T10101"}
    for title, t, k in need:
        calc, line = SERIES[title]
        tb = tables.get(table_of[calc])
        v = (compute(calc, line, ref_period(calc, t.date()), tables)
             if tb and tb["revised"] == t.date() else None)  # 발표일에 갱신된 표만 (아직이면 다음 조회에서)
        if v is not None:
            vals[k] = out[(title, t.isoformat())] = v
            # 발표 후 몇 초 만에 API에 반영됐는지 기록 (BEA API 갱신 지연 측정용)
            store.setdefault("got_after_sec", {})[k] = round((now - t).total_seconds())
        else:
            store.setdefault("not_yet", {})[k] = round((now - t).total_seconds())  # 이때까지는 아직 갱신 전
    STORE.write_text(json.dumps(store, ensure_ascii=False))
    return out


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime) -> list[dict]:
    """Nasdaq 행 중 PCE 물가·GDP인데 실제치가 빈 것을 BEA 값으로 채운다 (채운 행엔 "source": "BEA")."""
    from data.consensus import parse_value
    todo = []
    for x in rows:
        cands = NASDAQ.get((x.get("eventName") or "").strip().lower())
        gmt = (x.get("gmt") or "").strip()
        if not cands or parse_value(x.get("actual")) is not None or ":" not in gmt:
            continue
        h, m = map(int, gmt.split(":"))
        todo.append((x, datetime(release_day.year, release_day.month, release_day.day, h, m, tzinfo=NY), cands))
    if not todo:
        return rows
    got = actuals([(c, t) for _, t, cands in todo for c in cands], now)
    for x, t, cands in todo:
        vals = [(c, got[(c, t.isoformat())]) for c in cands if (c, t.isoformat()) in got]
        if not vals:
            continue
        ref = parse_value(x.get("previous"))
        ref = parse_value(x.get("consensus")) if ref is None else ref
        if len(vals) > 1 and ref is not None:
            vals.sort(key=lambda cv: abs(parse_value(cv[1]) - ref))
        x["actual"], x["source"] = vals[0][1], "BEA"
    return rows
