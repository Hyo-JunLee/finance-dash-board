"""🇰🇷 한국 지표 실제치: 한국은행 ECOS Open API (키: .env ECOS_API_KEY).

- 2026-12-18부터 Nasdaq 캘린더가 프로그램 요청을 거부 → 한국 지표 일정·실제치 출처가 없어짐
- ECOS는 값만 주고 발표 일정·예상치는 주지 않음 → '새 값이 처음 보인 때'를 발표로 기록한다
  · 알림 작업(alerts.py, 10분마다)이 check(): 100대 통계지표(KeyStatisticList) 한 번 조회 → 바뀐 지표만 시계열 조회
    (6시간마다는 전부 다시 확인 — 100대 지표 갱신이 늦을 때 대비)
  · 지표마다 (기준 기간, 실제치)가 바뀌면 발표 1건 저장 (.cache/ecos_releases.json, 60일치). 처음 실행 땐 기준점만 잡고 발표로 안 봄
  · 표시 시각: 같은 날 정해진 발표 시각(통계청 08:00, 한은 06:00·08:00) 뒤에 확인됐으면 그 발표 시각, 아니면 확인 시각
- 실제치 계산: 지수는 전년동월비(%), 실업률·산업생산은 계절조정, GDP는 실질 계절조정 전기비, 경상수지·외환보유액은 억달러
- 예상치는 없음 ('-')
"""
import json
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

API = "https://ecos.bok.or.kr/api"
STORE = config.CACHE_DIR / "ecos_releases.json"
KST = ZoneInfo("Asia/Seoul")
KEEP_DAYS = 60
FULL_EVERY = 6 * 3600

# 키, 표시 이름, 중요도, 통계표, 주기, 항목, 항목2(이름에 포함), 계산, 정해진 발표 시각(KST), 100대 통계지표 이름
SERIES = [
    ("cpi", "CPI (전년비)", "High", "901Y009", "M", "0", None, "yoy", "08:00", "소비자물가지수"),
    ("core_cpi", "근원 CPI (농산물·석유류 제외, 전년비)", "Medium", "901Y010", "M", "QB", None, "yoy", "08:00",
     "농산물 및 석유류제외 소비자물가지수"),
    ("unemp", "실업률 (계절조정)", "Medium", "901Y027", "M", "I61BC", "계절조정", "level", "08:00", "실업률"),
    ("ip", "전산업생산 (전월비, 계절조정)", "Medium", "901Y033", "M", "A00", "계절조정", "mom", "08:00", "전산업생산지수"),
    ("gdp", "GDP (실질, 전기비)", "High", "200Y102", "Q", "10111", None, "level", "08:00",
     "경제성장률(실질, 계절조정 전기대비)"),
    ("ca", "경상수지", "Medium", "301Y013", "M", "000000", None, "usd_mn", "08:00", "경상수지"),
    ("ppi", "PPI (전년비)", "Low", "404Y014", "M", "*AA", None, "yoy", "06:00", "생산자물가지수"),
    ("xp", "수출물가지수 (원화, 전년비)", "Low", "402Y014", "M", "*AA", "원화", "yoy", "06:00", "수출물가지수"),
    ("mp", "수입물가지수 (원화, 전년비)", "Low", "401Y015", "M", "*AA", "원화", "yoy", "06:00", "수입물가지수"),
    ("fx", "외환보유액", "Low", "732Y001", "M", "99", None, "usd_k", "06:00", "외환보유액"),
]
BY_KEY = {s[0]: s for s in SERIES}


def _get(path: str) -> dict:
    if not config.ECOS_API_KEY:
        raise RuntimeError("ECOS_API_KEY 없음")
    r = requests.get(f"{API}/{path.format(key=config.ECOS_API_KEY)}", timeout=20)
    r.raise_for_status()
    d = r.json()
    if "RESULT" in d and d["RESULT"].get("CODE") not in ("INFO-000", None):
        raise RuntimeError(f"ECOS {d['RESULT'].get('CODE')}: {d['RESULT'].get('MESSAGE', '')[:80]}")
    return d


def key_stats(get=None) -> dict[str, tuple[str, str]]:
    """100대 통계지표 {이름: (기간, 값)}."""
    d = (get or _get)("KeyStatisticList/{key}/json/kr/1/120")
    return {x["KEYSTAT_NAME"]: (x.get("CYCLE"), x.get("DATA_VALUE")) for x in (d.get("KeyStatisticList") or {}).get("row") or []}


def _shift(period: str, cycle: str, n: int) -> str:
    """'202611' −n개월 / '2026Q3' −n분기."""
    if cycle == "Q":
        y, q = int(period[:4]), int(period[5])
        k = y * 4 + q - 1 - n
        return f"{k // 4}Q{k % 4 + 1}"
    y, m = int(period[:4]), int(period[4:])
    k = y * 12 + m - 1 - n
    return f"{k // 12}{k % 12 + 1:02d}"


def series(spec, now: datetime, get=None) -> dict[str, float]:
    """{기간: 값} 최근 약 2년."""
    _, _, _, stat, cycle, item, item2, *_ = spec
    end = f"{now.year}Q4" if cycle == "Q" else f"{now.year}12"
    start = _shift(end, cycle, 10 if cycle == "Q" else 28)
    d = (get or _get)(f"StatisticSearch/{{key}}/json/kr/1/200/{stat}/{cycle}/{start}/{end}/{item}")
    out = {}
    for x in (d.get("StatisticSearch") or {}).get("row") or []:
        if item2 and item2 not in (x.get("ITEM_NAME2") or ""):
            continue
        try:
            out[x["TIME"]] = float(x["DATA_VALUE"])
        except (TypeError, ValueError):
            pass
    return out


def value(spec, vals: dict[str, float], period: str) -> str | None:
    """그 기간의 표시값 ('2.4%', '503.6억달러'). 계산에 필요한 값이 없으면 None."""
    calc, cycle = spec[7], spec[4]
    v = vals.get(period)
    if v is None:
        return None
    if calc in ("yoy", "mom"):
        base = vals.get(_shift(period, cycle, 12 if calc == "yoy" else 1))
        return f"{(v / base - 1) * 100:.1f}%" if base else None
    if calc == "level":
        return f"{v:.1f}%"
    if calc == "usd_mn":
        return f"{v / 100:,.1f}억달러"
    if calc == "usd_k":
        return f"{v / 1e5:,.1f}억달러"
    return None


def period_label(period: str) -> str:
    return f"{period[:4]}년 {period[5]}분기" if "Q" in period else f"{int(period[4:])}월"


def load(path=None) -> dict:
    try:
        return json.loads((path or STORE).read_text())
    except (FileNotFoundError, ValueError):
        return {}


def check(now: datetime | None = None, get=None, path=None) -> list[dict]:
    """새로 보인 발표 목록을 돌려주고 저장한다."""
    path = path or STORE
    now = (now or datetime.now(KST)).astimezone(KST)
    store = load(path)
    last, rels = store.setdefault("last", {}), store.setdefault("releases", [])
    ks_prev = store.get("key_stats", {})
    full = time.time() - store.get("full_at", 0) >= FULL_EVERY
    try:
        ks = key_stats(get)
    except Exception as e:  # 100대 지표조차 못 받으면 이번엔 쉼
        store["last_error"] = f"{type(e).__name__}: {e}"[:200]
        path.write_text(json.dumps(store, ensure_ascii=False, indent=1))
        return []
    store.pop("last_error", None)
    new = []
    for spec in SERIES:
        key, ks_name = spec[0], spec[9]
        cur = list(ks.get(ks_name) or ())
        if not full and cur == ks_prev.get(ks_name) and key in last:
            continue
        try:
            vals = series(spec, now, get)
        except Exception as e:
            store["last_error"] = f"{key} {type(e).__name__}: {e}"[:200]
            continue
        if not vals:
            continue
        period = max(vals)
        act = value(spec, vals, period)
        if act is None:
            continue
        if key not in last:  # 처음: 기준점만
            last[key] = [period, act]
            continue
        if [period, act] != last[key]:
            rel = {"key": key, "period": period, "actual": act, "previous": value(spec, vals, _shift(period, spec[4], 1)),
                   "seen": now.isoformat(timespec="seconds"), "revised": period == last[key][0]}
            rels.append(rel)
            new.append(rel)
            last[key] = [period, act]
    store["key_stats"] = {k: list(v) for k, v in ks.items()}
    if full:
        store["full_at"] = time.time()
    cut = now - timedelta(days=KEEP_DAYS)
    store["releases"] = [r for r in rels if datetime.fromisoformat(r["seen"]) >= cut]
    path.write_text(json.dumps(store, ensure_ascii=False, indent=1))
    return new


def shown_at(rel: dict) -> datetime:
    """표시 시각: 같은 날 정해진 발표 시각 뒤에 확인됐으면 그 시각, 아니면 확인 시각."""
    seen = datetime.fromisoformat(rel["seen"]).astimezone(KST)
    h, m = map(int, BY_KEY[rel["key"]][8].split(":"))
    std = seen.replace(hour=h, minute=m, second=0, microsecond=0)
    return std if std <= seen else seen


def calendar_rows(start, days: int = 7, path=None) -> list[dict]:
    """한국 날짜 start부터 days일 안에 보인 발표 → 경제 캘린더 행 (world_calendar 모양, 실제치는 '_act')."""
    import pandas as pd

    from data.econ_calendar import IMPACT_KO
    lo = pd.Timestamp(start, tz=KST)
    hi = lo + pd.Timedelta(days=days)
    out = []
    for r in load(path).get("releases", []):
        spec = BY_KEY.get(r["key"])
        if not spec:
            continue
        t = pd.Timestamp(shown_at(r))
        if not (lo <= t < hi):
            continue
        name = f"{spec[1]} · {period_label(r['period'])}" + (" (수정)" if r.get("revised") else "")
        out.append({"일시(KST)": t, "나라": "🇰🇷 한국", "중요도": IMPACT_KO[spec[2]], "지표": name, "예상": None,
                    "이전": r.get("previous"), "_cur": "KRW", "_impact": spec[2],
                    "_key": f"ECOS|{r['key']}|{r['period']}|{r['seen']}", "_act": r["actual"]})
    return sorted(out, key=lambda x: x["일시(KST)"])
