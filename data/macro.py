"""매크로 화면용 시계열.

- 경제지표: FRED (공식 발표 당일 반영)
- 금리·수익률 곡선: 재무부 종가 + CNBC 실시간 (data/rates.py)
- 기대인플레이션: FRED 종가 + CNBC 실시간(명목 10Y − TIPS 10Y)
- VIX·MOVE·달러인덱스: Yahoo (실시간)
- 신용 스프레드·금융여건지수: FRED (무료 실시간 대안 없음, 1일 지연)
"""
from datetime import date, timedelta

import FinanceDataReader as fdr
import pandas as pd
import streamlit as st

import config
from data.fred import fetch_series, prefetch, transform
from data.rates import get_cnbc_quotes, get_treasury_curve, get_yield_series

# 화면에서 쓰는 FRED 시계열 (첫 로딩 때 병렬로 미리 받아둠)
FRED_IDS = [
    "DFEDTARU", "CPIAUCNS", "CPILFENS", "PCEPILFE", "T10YIE", "T5YIFR",
    "PAYEMS", "UNRATE", "ICSA", "IC4WSA", "JTSJOL",
    "A191RL1Q225SBEA", "RSAFS", "INDPRO", "HOUST",
    "BAMLH0A0HYM2", "BAMLC0A0CM", "NFCI",
    # 국면·통화정책·물가 분해·경기 신호
    "DFEDTARL", "CPILFESL", "CUSR0000SACL1E", "CUSR0000SAH1", "CUSR0000SASL2RS",
    "SAHMREALTIME", "GDPNOW", "JTSQUR", "CFNAIMA3",
    # 유동성·실질금리·임금·대출태도
    "WALCL", "WRESBAL", "RRPONTSYD", "WTREGEN", "DFII10", "CES0500000003", "ECIWAG", "DRTSCILM", "DRTSCIS", "DRTSCLCC",
]

CURVE_COLS = ["1 Mo", "3 Mo", "6 Mo", "1 Yr", "2 Yr", "3 Yr", "5 Yr", "7 Yr", "10 Yr", "20 Yr", "30 Yr"]
CURVE_LABELS = ["1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y"]


@st.cache_data(ttl=config.TTL_MACRO, show_spinner=False)
def warmup() -> None:
    prefetch(FRED_IDS)


@st.cache_data(ttl=config.TTL_MACRO, show_spinner=False)
def fred(series_id: str, how: str = "level", years: int = 10) -> pd.Series:
    s = transform(fetch_series(series_id), how).dropna()
    return s[s.index >= pd.Timestamp.now() - pd.DateOffset(years=years)]


@st.cache_data(ttl=config.TTL_PRICE, show_spinner=False)
def yahoo(symbol: str, years: int = 10) -> pd.Series:
    start = date.today() - timedelta(days=365 * years)
    return fdr.DataReader(f"YAHOO:{symbol}", start)["Close"].dropna()


def _append_live(s: pd.Series, value: float | None, ts) -> pd.Series:
    from data.rates import ny_date
    if value is None or not len(s) or ny_date(ts) <= s.index[-1]:  # 같은 미국 거래일 종가가 있으면 종가 우선
        return s
    return pd.concat([s, pd.Series([value], index=[pd.Timestamp(ts)])])


def us_daily(s: pd.Series) -> pd.Series:
    """종가(자정) + 실시간(KST 시각) 섞인 금리 → 미국 날짜별 마지막 값. 실시간 값은 미국 동부 날짜로 묶는다."""
    from data.rates import ny_date
    idx = pd.DatetimeIndex([t if t == t.normalize() else ny_date(t) for t in s.index])
    return s.groupby(idx).last()


@st.cache_data(ttl=config.TTL_PRICE, show_spinner=False)
def yields(tenor: str, years: int = 10) -> pd.Series:
    return get_yield_series(tenor, date.today() - timedelta(days=365 * years))


@st.cache_data(ttl=config.TTL_PRICE, show_spinner=False)
def curve_spread(long: str, short: str, years: int = 10) -> pd.Series:
    """장단기 금리차(%p). 종가끼리 빼고, 실시간 값이 둘 다 있으면 마지막에 추가."""
    a, b = yields(long, years), yields(short, years)
    closes = (a[a.index.normalize() == a.index] - b[b.index.normalize() == b.index]).dropna()
    live_a, live_b = a.index[-1], b.index[-1]
    if live_a != live_a.normalize() and live_b != live_b.normalize():
        closes = _append_live(closes, a.iloc[-1] - b.iloc[-1], max(live_a, live_b))
    return closes


@st.cache_data(ttl=config.TTL_PRICE, show_spinner=False)
def breakeven_10y(years: int = 10) -> pd.Series:
    """10년 기대인플레이션 = 명목 10Y − TIPS 10Y. FRED 종가 + CNBC 실시간."""
    s = fred("T10YIE", years=years)
    try:
        q = get_cnbc_quotes()
        (nom, ts), (real, _) = q["US10Y"], q["US10YTIP"]
        s = _append_live(s, round(nom - real, 3), ts)
    except Exception:
        pass
    return s


@st.cache_data(ttl=60 * 60, show_spinner=False)
def yield_curves() -> pd.DataFrame:
    """최근 종가 / 1주 전 / 1개월 전 / 1년 전 수익률 곡선 (재무부 종가). 행=만기, 열=시점 라벨 '최근 (26/12/15)'."""
    df = get_treasury_curve(date.today() - timedelta(days=400))[CURVE_COLS].dropna(how="all")
    last = df.index[-1]
    picks = {"최근": last, "1주 전": last - pd.DateOffset(weeks=1), "1개월 전": last - pd.DateOffset(months=1),
             "1년 전": last - pd.DateOffset(years=1)}
    out = {}
    for label, target in picks.items():
        row = df[df.index <= target].iloc[-1]
        out[f"{label} ({row.name:%y/%m/%d})"] = row.values
    return pd.DataFrame(out, index=CURVE_LABELS)


@st.cache_data(ttl=3600, show_spinner=False)
def cnbc_history(symbol: str) -> pd.Series:
    """CNBC 일별 종가 이력 (예: DE2Y-DE·JP2Y-JP 독일·일본 2년물). 최근 2년 = 일봉(1Y), 그 전 = 주봉(5Y, 10년)."""
    import requests

    def bars(span: str) -> pd.Series:
        b = requests.get(f"https://ts-api.cnbc.com/harmony/app/charts/{span}.json", params={"symbol": symbol},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=20).json()["barData"]["priceBars"]
        return pd.Series([float(x["close"]) for x in b],
                         index=pd.to_datetime([x["tradeTime"][:8] for x in b], format="%Y%m%d"))
    daily, weekly = bars("1Y"), bars("5Y")
    s = pd.concat([weekly[weekly.index < daily.index[0]], daily]) if len(daily) else weekly
    return s[~s.index.duplicated(keep="last")].sort_index()


def nasdaq_actuals(name: str, weeks: int = 110) -> pd.Series:
    """Nasdaq 캘린더 발표치 시계열 (예: 'ISM 제조업 PMI', '미시간대 5년 기대인플레'). 최근 약 2년 · 발표일 기준."""
    from data.consensus import parse_value
    from data.surprise import get_surprises
    df = get_surprises(weeks)
    if df.empty:
        return pd.Series(dtype=float)
    x = df[df["지표"] == name]
    s = pd.Series([parse_value(v) for v in x["실제"]], index=pd.DatetimeIndex(x["발표(KST)"]).normalize()).dropna()
    return s[~s.index.duplicated(keep="last")].sort_index()
