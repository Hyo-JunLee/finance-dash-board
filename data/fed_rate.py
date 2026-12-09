"""연준 기준금리 결정을 연준 성명서(federalreserve.gov)에서 발표 직후 직접 받는다 (⚡ 속보용).

- 성명서는 결정일 14:00 ET에 연준 홈페이지에 올라옴 → Nasdaq 'Fed Interest Rate Decision' 칸이 비어 있으면 이 값으로 채움
- 결정 문장: "The Committee decided to maintain the target range for the federal funds rate at 3-3/4 to 4 percent"
  · 인상·인하: "... raise ... by 1/4 percentage point to 3-3/4 to 4 percent" → 마지막 'A to B percent'가 새 범위
  · 소수 대신 분수(3-3/4 = 3.75)로 씀 (2026-07·09·10월 성명서로 확인)
- actual은 Nasdaq 표기와 같게 상단 '4.25%', 속보 표시용 범위는 x['range'] = (4.0, 4.25)
- 발표 후 WINDOW 동안, 빈 행이 있을 때만 1분 간격 조회. 받은 시각(got_after_sec)을 .cache/fed_rate_actuals.json에 저장
"""
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import config

STORE = config.CACHE_DIR / "fed_rate_actuals.json"
WINDOW = timedelta(minutes=40)
NY = ZoneInfo("America/New_York")
NAME = "fed interest rate decision"
_NUM = r"\d+(?:-\d/\d)?|\d/\d"
_RANGE = re.compile(rf"({_NUM}) to ({_NUM}) percent")


def _num(s: str) -> float:
    """'3-3/4' → 3.75, '4' → 4.0, '1/4' → 0.25."""
    whole, _, frac = s.partition("-")
    if "/" in whole:
        frac, whole = whole, "0"
    a, b = (frac.split("/") if frac else ("0", "1"))
    return int(whole) + int(a) / int(b)


def target_range(paras: list[str]) -> tuple[float, float] | None:
    """성명서 문단 → 새 목표 범위 (4.0, 4.25). 결정 문장을 못 찾으면 None."""
    for p in paras:
        for sent in re.split(r"(?<=\.)\s+", p):
            if "decided to" in sent and "target range for the federal funds rate" in sent:
                m = _RANGE.findall(sent)
                if m:
                    return _num(m[-1][0]), _num(m[-1][1])
    return None


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, fetch=None) -> list[dict]:
    """Nasdaq 'Fed Interest Rate Decision' 행이 비어 있으면 성명서 값으로 채운다 ("source": "연준")."""
    from data.consensus import parse_value
    todo = [x for x in rows if (x.get("eventName") or "").strip().lower() == NAME
            and ":" in (x.get("gmt") or "") and parse_value(x.get("actual")) is None]
    if not todo:
        return rows
    h, mi = map(int, todo[0]["gmt"].strip().split(":"))
    t = datetime(release_day.year, release_day.month, release_day.day, h, mi, tzinfo=NY)
    key = release_day.isoformat()
    store = _load()
    vals = store.setdefault("values", {})
    if key not in vals and t <= now <= t + WINDOW and time.time() - store.get("last_query", 0) >= 60:
        store["last_query"] = time.time()
        try:
            if fetch:
                st = fetch(release_day)
            else:
                from data.fed_comms import statement
                st = statement(release_day)  # 404(아직 안 올라옴)면 None
            v = target_range(st["paras"]) if st else None
            if v:
                vals[key] = v
                store.setdefault("got_after_sec", {})[key] = round((now - t).total_seconds())
            else:
                store.setdefault("not_yet", {})[key] = round((now - t).total_seconds())
        except Exception as e:
            store["last_error"] = str(e)[:200]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    if key in vals:
        for x in todo:
            lo, hi = vals[key]
            x["actual"], x["range"], x["source"] = f"{hi:.2f}%", (lo, hi), "연준"  # actual = 상단 (Nasdaq 표기와 같게)
    return rows
