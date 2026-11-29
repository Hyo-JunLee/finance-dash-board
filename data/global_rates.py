"""주요국 국채 금리 (채권 화면 '🌍 글로벌 금리' 탭).

- 현재가: CNBC 시세 (미국·독일·영국·프랑스·이탈리아·일본 2·10·30년, 실시간에 가까움, 시각 표시)
- 이력: CNBC 일별 차트(약 2년, 그 나라 시장 종가 기준)
- 변화: 1일 = CNBC 전일 종가 대비, 1주·1개월·YTD = 일별 이력의 그 날짜 이전 마지막 종가 대비 (bp)
- 금리차: 미국−독일 10년(대서양 금리차), 이탈리아·프랑스−독일 10년(유로존 재정 위험), 일본 30년(초장기물 수급)
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import pandas as pd
import requests
import streamlit as st

from data.rates import _cnbc_raw

_H = {"User-Agent": "Mozilla/5.0"}
CHART = "https://ts-api.cnbc.com/harmony/app/charts/1Y.json"  # '1Y'라고 되어 있지만 일별 약 2년치를 준다

COUNTRIES = {"미국": "US", "독일": "DE", "영국": "GB", "프랑스": "FR", "이탈리아": "IT", "일본": "JP"}
FLAGS = {"미국": "🇺🇸", "독일": "🇩🇪", "영국": "🇬🇧", "프랑스": "🇫🇷", "이탈리아": "🇮🇹", "일본": "🇯🇵"}
TENORS = ["2Y", "10Y", "30Y"]


def symbol(country: str, tenor: str) -> str:
    c = COUNTRIES[country]
    return f"US{tenor}" if c == "US" else f"{c}{tenor}-{c}"


ALL = [(c, t, symbol(c, t)) for c in COUNTRIES for t in TENORS]


def _pct(v) -> float | None:
    try:
        return float(str(v).replace("%", "").replace(",", ""))
    except (TypeError, ValueError):
        return None


def quotes() -> dict[str, dict]:
    """{심볼: {last, prev, time(KST)}} — CNBC 시세 한 번에."""
    out = {}
    for q in _cnbc_raw(tuple(s for _, _, s in ALL)):
        last, prev = _pct(q.get("last")), _pct(q.get("previous_day_closing"))
        if last is None:
            continue
        try:
            t = pd.Timestamp(q["last_time"]).tz_convert("Asia/Seoul").tz_localize(None).to_pydatetime()
        except Exception:
            t = None
        out[q["symbol"]] = {"last": last, "prev": prev, "time": t}
    if not out:
        raise RuntimeError("CNBC 주요국 금리 빈 응답")
    return out


def _daily(sym: str) -> pd.Series:
    j = requests.get(CHART, params={"symbol": sym}, headers=_H, timeout=15).json()
    bars = (j.get("barData") or {}).get("priceBars") or []
    s = pd.Series({pd.Timestamp(b["tradeTime"][:8]): float(b["close"]) for b in bars if b.get("close")})
    return s.sort_index()


@st.cache_data(ttl=3 * 3600, show_spinner=False)
def history() -> pd.DataFrame:
    """일별 종가 (열 = 심볼, 약 2년). 그 나라 시장 기준 날짜."""
    with ThreadPoolExecutor(max_workers=6) as ex:
        got = dict(zip([s for _, _, s in ALL], ex.map(lambda s: _safe(_daily, s), [s for _, _, s in ALL])))
    df = pd.DataFrame({k: v for k, v in got.items() if v is not None and len(v)})
    if df.empty:
        raise RuntimeError("CNBC 주요국 금리 이력 빈 응답")
    return df.sort_index()


def _safe(f, *a):
    try:
        return f(*a)
    except Exception:
        return None


def _before(s: pd.Series, when: pd.Timestamp) -> float | None:
    s = s.dropna()
    s = s[s.index <= when]
    return float(s.iloc[-1]) if len(s) else None


def table(q: dict, hist: pd.DataFrame, today: datetime | None = None) -> pd.DataFrame:
    """행 = (나라, 만기): 금리 · 1일·1주·1개월·YTD 변화(bp) · 시각."""
    today = pd.Timestamp(today or datetime.now()).normalize()
    refs = {"1주": today - pd.Timedelta(days=7), "1개월": today - pd.DateOffset(months=1),
            "YTD": pd.Timestamp(today.year - 1, 12, 31)}
    rows = []
    for country, tenor, sym in ALL:
        if sym not in q:
            continue
        last = q[sym]["last"]
        row = {"나라": country, "만기": tenor, "금리": last,
               "1일": (last - q[sym]["prev"]) * 100 if q[sym]["prev"] is not None else None, "시각": q[sym]["time"]}
        for k, when in refs.items():
            base = _before(hist[sym], when) if sym in hist else None
            row[k] = (last - base) * 100 if base is not None else None
        rows.append(row)
    return pd.DataFrame(rows)


def series(hist: pd.DataFrame, q: dict, country: str, tenor: str) -> pd.Series:
    """일별 이력 + 최신 시세 1개 (오늘 날짜 종가가 아직 없으면 붙임)."""
    sym = symbol(country, tenor)
    s = hist[sym].dropna() if sym in hist else pd.Series(dtype=float)
    if sym in q and q[sym]["time"]:
        d = pd.Timestamp(q[sym]["time"]).normalize()
        s = s[s.index < d]
        s.loc[d] = q[sym]["last"]
    return s.sort_index()


def spreads(hist: pd.DataFrame, q: dict) -> dict[str, pd.Series]:
    """주요 금리차 (bp). 날짜가 맞는 날만."""
    def sp(a, b):
        x = (series(hist, q, *a) - series(hist, q, *b)) * 100
        return x.dropna()
    return {"미국 − 독일 10년": sp(("미국", "10Y"), ("독일", "10Y")),
            "이탈리아 − 독일 10년": sp(("이탈리아", "10Y"), ("독일", "10Y")),
            "프랑스 − 독일 10년": sp(("프랑스", "10Y"), ("독일", "10Y"))}
