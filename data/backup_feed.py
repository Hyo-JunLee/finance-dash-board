"""⚡ 속보 대상 지표의 공통 보조 소스: 공식 발표처를 못 받으면 marketfeed 텔레그램 글로 채운다.

- 배경: 2026-12-22 컨퍼런스보드 발표 순간 공식 사이트 전체가 과부하로 503 → 속보가 6분 늦음.
  각 모듈(bls·bea·census·ism·adp·umich·claims…)은 공식 소스가 막히면 'Nasdaq 값으로 대체'하게 돼 있었지만
  Nasdaq 캘린더도 2026-12-18부터 봇 차단이라 사실상 보조 소스가 없었음
- marketfeed(FinancialJuice 중계)는 'US CORE PCE PRICE INDEX MOM ACTUAL 0.3% (FORECAST 0.2%, PREVIOUS 0.3%)'
  형식으로 발표 30초 안에 올림 → fetch_day 채우기 체인 맨 끝에서, 그때까지 비어 있는 속보 대상 행만 채움
- 공식 소스가 먼저 시도하게 발표 후 GRACE가 지나야 쓰고, 발표 후 WINDOW(속보 STALE과 같음) 안에서만 조회
- 잘못 붙이지 않게: 글 이름 핵심어가 행 이름과 똑같고(fjuice_macro._overlap의 same), 이전치·예상치 중 하나 이상이
  맞을 때만 (CPI ↔ 근원 CPI, 전월비 ↔ 전년비 혼동 방지). 행에 이전·예상치가 다 비면 쓰지 않음. 글 하나는 한 행에만
- 단위가 다르면(글 1.683M ↔ 행 1,668K) 행 쪽 단위로 바꿔 적음
- 채운 기록(행 → 글 이름·값)과 마지막 조회 시각을 .cache/backup_feed.json에 저장
"""
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import config

STORE = config.CACHE_DIR / "backup_feed.json"
GRACE = timedelta(seconds=60)
WINDOW = timedelta(minutes=60)
NY = ZoneInfo("America/New_York")
# Nasdaq 지표명(소문자) → marketfeed 글 이름에 가까운 FF식 제목 (이름이 같으면 생략)
TITLE = {
    "average hourly earnings": "Average Earnings", "average hourly earnings (yoy)": "Average Earnings",
    "gdp": "GDP Annualized", "ism non-manufacturing pmi": "ISM Services PMI",
    "adp nonfarm employment change": "ADP Employment Change", "adp employment change weekly": "ADP Wkly Employment Change",
    "michigan consumer sentiment": "UoM Consumer Sentiment",
}
_SCALE = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}
_V = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*([KMBT%])?\s*$", re.I)


def _val(text: str | None) -> tuple[float, str] | None:
    """'1,683K' → (1683000.0, 'K'), '0.3%' → (0.3, '%'), '92.2' → (92.2, '')."""
    m = _V.match((text or "").replace(",", "").replace("&nbsp;", ""))
    if not m:
        return None
    suf = (m.group(2) or "").upper()
    return float(m.group(1)) * _SCALE.get(suf, 1), suf


def _close(a: str | None, b: str | None) -> bool:
    """b(행 쪽, FF는 반올림해 적음: 1.25K → '1.3K')의 마지막 자리 반 단위 또는 2% 안이면 같다고 봄."""
    x, y = _val(a), _val(b)
    if not (x and y):
        return False
    dec = len(m.group(1)) if (m := re.search(r"\.(\d+)", b or "")) else 0
    half = 0.5 * 10 ** -dec * _SCALE.get(y[1], 1) + 1e-9
    return abs(x[0] - y[0]) <= max(half, 0.02 * abs(y[0]))


def _in_unit(actual: str, ref: str | None) -> str:
    """글 값을 행의 단위로: ('1.683M', '1,668K') → '1,683K'. 단위가 같거나 모르면 그대로."""
    a, r = _val(actual), _val(ref)
    if not a or not r or a[1] == r[1] or a[1] not in _SCALE or r[1] not in _SCALE:
        return actual.strip()
    x = a[0] / _SCALE[r[1]]
    return f"{x:,.2f}".rstrip("0").rstrip(".") + r[1]


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def pick(row: dict, posts: list[dict], when: datetime, used: set) -> dict | None:
    """행 1개에 맞는 글 (없으면 None)."""
    from data import fjuice_macro as fm
    name = (row.get("eventName") or "").strip().lower()
    want = fm._words(fm.ff_name("USD", TITLE.get(name, row.get("eventName") or "")))
    prev, cons = row.get("previous"), row.get("consensus")
    if _val(prev) is None and _val(cons) is None:
        return None
    t = when.astimezone(ZoneInfo("UTC"))
    best = None
    for p in posts:
        if p["id"] in used or not (t - fm.EARLY <= datetime.fromisoformat(p["time"]) <= t + WINDOW):
            continue
        if p["name"].split(" ", 1)[0] not in fm.COUNTRY["USD"] or not fm._overlap(want, fm._words(p["name"]))[1]:
            continue
        nums = _close(p.get("previous"), prev) + _close(p.get("forecast"), cons)
        if nums and (best is None or nums > best[0]):
            best = (nums, p)
    return best[1] if best else None


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, collect=None, posts=None) -> list[dict]:
    """발표 후 GRACE~WINDOW 사이인데 비어 있는 속보 대상 행을 marketfeed 글로 채운다 ("source": "marketfeed")."""
    from data.consensus import parse_value
    from data.release_flash import EXTRA
    from data.release_insight import TRIGGERS
    todo = []
    for x in rows:
        gmt = (x.get("gmt") or "").strip()
        if (x.get("eventName") or "").strip().lower() not in TRIGGERS | EXTRA or ":" not in gmt \
                or parse_value(x.get("actual")) is not None:
            continue
        h, mi = map(int, gmt.split(":"))
        t = datetime(release_day.year, release_day.month, release_day.day, h, mi, tzinfo=NY)
        if t + GRACE <= now <= t + WINDOW:
            todo.append((x, t))
    if not todo:
        return rows
    store = _load()
    if posts is None:
        from data import fjuice_macro
        if time.time() - store.get("last_collect", 0) >= 60:
            store["last_collect"] = time.time()
            try:
                (collect or (lambda: fjuice_macro.collect(max_pages=5)))()
            except Exception as e:
                store["last_error"] = str(e)[:200]
        posts = list((fjuice_macro.load().get("posts") or {}).values())
    used, filled = set(), store.setdefault("filled", {})
    for x, t in todo:
        p = pick(x, posts, t, used)
        if not p:
            continue
        used.add(p["id"])
        x["actual"] = _in_unit(p["actual"], x.get("previous") or x.get("consensus"))
        x["source"] = "marketfeed"
        filled[f"{t:%Y-%m-%d %H:%M}|{x['eventName']}|{x.get('previous')}"] = f"{p['name']} {p['actual']}"
    store["filled"] = dict(list(filled.items())[-200:])
    STORE.write_text(json.dumps(store, ensure_ascii=False))
    return rows
