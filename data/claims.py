"""신규·계속 실업수당 청구(목 08:30 ET)를 발표 직후 FRED에서 받는다 (⚡ 속보용).

- 원 발표처(노동부 dol.gov/ui/data.pdf)는 스크립트 접근을 403으로 막음 (2026-12-15 확인)
- FRED ICSA·CCSA·IC4WSA는 노동부 발표 몇 분 뒤 갱신 (2026-12-10 발표분: 08:34:33 ET 갱신 = 발표 4분 반 뒤)
- 주 확인: 신규·4주 평균 = 발표일 직전 토요일 주, 계속 청구 = 그보다 1주 전 → 관측일이 맞을 때만 사용
- 표기는 Nasdaq과 같게: 193000 → '193K', 1661000 → '1,661K', 191750 → '191.75K'
- 발표 후 WINDOW 동안, 빈 행이 있을 때만 1분 간격 조회. 받은 값·몇 초 만에 받았는지(got_after_sec)를 .cache/claims_actuals.json에 저장
"""
import json
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import config

STORE = config.CACHE_DIR / "claims_actuals.json"
WINDOW = timedelta(minutes=40)
NY = ZoneInfo("America/New_York")
# Nasdaq 지표명 → (FRED 시리즈, 발표일 직전 토요일에서 더 거슬러 갈 주 수, 표기)
SERIES = {"initial jobless claims": ("ICSA", 0, "{:,.0f}K"), "continuing jobless claims": ("CCSA", 1, "{:,.0f}K"),
          "jobless claims 4-week avg.": ("IC4WSA", 0, "{:,.2f}K")}


def week_ending(release_day: date, weeks_back: int = 0) -> date:
    """발표일 직전 토요일 (− weeks_back주)."""
    return release_day - timedelta(days=(release_day.weekday() - 5) % 7 + 7 * weeks_back)


def latest(series_id: str, get=None) -> tuple[date, float] | None:
    """FRED 최신 관측 (관측일, 값)."""
    if get is None:
        from data.fred import _get as get
    obs = get("series/observations", series_id=series_id, sort_order="desc", limit=1).get("observations") or []
    if not obs or obs[0]["value"] in (".", ""):
        return None
    return date.fromisoformat(obs[0]["date"]), float(obs[0]["value"])


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, get=None) -> list[dict]:
    """Nasdaq 실업수당 청구 행이 비어 있으면 FRED 값으로 채운다 ("source": "FRED")."""
    from data.consensus import parse_value
    todo = [x for x in rows if (x.get("eventName") or "").strip().lower() in SERIES
            and ":" in (x.get("gmt") or "") and parse_value(x.get("actual")) is None]
    if not todo:
        return rows
    h, mi = map(int, todo[0]["gmt"].strip().split(":"))
    t = datetime(release_day.year, release_day.month, release_day.day, h, mi, tzinfo=NY)
    try:
        store = json.loads(STORE.read_text())
    except Exception:
        store = {}
    vals = store.setdefault("values", {})
    key = lambda name: f"{release_day.isoformat()}|{SERIES[name][0]}"
    names = {(x.get("eventName") or "").strip().lower() for x in todo}
    missing = [n for n in names if key(n) not in vals]
    if missing and t <= now <= t + WINDOW and time.time() - store.get("last_query", 0) >= 60:
        store["last_query"] = time.time()
        for n in missing:
            sid, back, fmt = SERIES[n]
            try:
                got = latest(sid, get)
                if got and got[0] == week_ending(release_day, back):
                    vals[key(n)] = fmt.format(got[1] / 1000)
                    store.setdefault("got_after_sec", {})[key(n)] = round((now - t).total_seconds())
                else:
                    store.setdefault("not_yet", {})[key(n)] = round((now - t).total_seconds())
            except Exception as e:
                store["last_error"] = str(e)[:200]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    for x in todo:
        k = key((x.get("eventName") or "").strip().lower())
        if k in vals:
            x["actual"], x["source"] = vals[k], "FRED"
    return rows
