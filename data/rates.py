"""미국 국채 금리: 재무부 공식 종가(히스토리) + CNBC 실시간(최신값).

- 재무부 CSV: 당일 장 마감 후 공시되는 공식 종가. 키 불필요.
- CNBC 시세: 아시아·유럽 시간대 포함 실시간. 비공식 API라 실패 시 종가만 사용.
- 둘 다 실패하면 FRED(DGS*)로 대체.
"""
import io
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import streamlit as st

import config
from data.fred import get_fred_series

_HEADERS = {"User-Agent": "Mozilla/5.0"}
# 2026-12 재무부 사이트 개편: 예전 'daily-treasury-rates.csv/{연}/all?type=…' 주소는 404 →
# 연도별 보관 CSV(컬럼은 예전과 같음, 당일 발표분까지 들어 있음). 서버에는 최근 3년(2024~)만 있어 지난 연도는 디스크 캐시로
TREASURY_CSV = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                "daily-treasury-rate-archives/{base}-{year}.csv")
NOMINAL, REAL = "daily_treasury_yield_curve", "daily_treasury_real_yield_curve"  # 명목 / 실질(TIPS)
_ARCHIVE = {NOMINAL: "par-yield-curve-rates", REAL: "par-real-yield-curve-rates"}
CNBC_QUOTE = (
    "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
    "?symbols={symbols}&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json&events=0"
)

# 만기: (재무부 CSV 컬럼, CNBC 심볼, FRED ID)
TENORS = {
    "3M":  ("3 Mo",  "US3M",  "DGS3MO"),
    "2Y":  ("2 Yr",  "US2Y",  "DGS2"),
    "5Y":  ("5 Yr",  "US5Y",  "DGS5"),
    "10Y": ("10 Yr", "US10Y", "DGS10"),
    "30Y": ("30 Yr", "US30Y", "DGS30"),
}
CNBC_SYMBOLS = tuple(v[1] for v in TENORS.values()) + ("US10YTIP",)  # TIPS 10년 = 실질금리


def _ny_today() -> date:
    return datetime.now(ZoneInfo("America/New_York")).date()


@st.cache_data(ttl=60 * 60, show_spinner=False)
def _treasury_year(year: int, kind: str = NOMINAL) -> pd.DataFrame:
    # 지난 연도는 바뀌지 않으므로 디스크에 영구 저장. '지난 연도' 판단은 뉴욕 날짜로, 새해 사흘째부터
    # (2027-01-01 00:16 KST = 뉴욕 12/31 오전에 2026년 파일이 12/31 종가 없이 굳은 사례)
    path = config.CACHE_DIR / (f"treasury_{year}.pkl" if kind == NOMINAL else f"treasury_real_{year}.pkl")
    today = _ny_today()
    if year < today.year and path.exists():
        return pd.read_pickle(path)
    r = requests.get(TREASURY_CSV.format(base=_ARCHIVE[kind], year=year), headers=_HEADERS, timeout=15)
    if r.status_code == 404 and year != today.year - 1:  # 서버에서 내려간 옛 연도, 또는 새해 첫 거래일 전의 올해 파일 → 그 해만 비움
        return pd.DataFrame(index=pd.DatetimeIndex([], name="Date"))
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text))
    df.index = pd.to_datetime(df.pop("Date"), format="%m/%d/%Y")
    df = df.sort_index()
    if today >= date(year + 1, 1, 3):
        df.to_pickle(path)
    return df


def get_treasury_curve(start: date, kind: str = NOMINAL) -> pd.DataFrame:
    """start 이후 재무부 수익률 곡선. 명목 컬럼: '1 Mo', '2 Yr', '10 Yr' … / 실질 컬럼: '5 YR', '10 YR' …"""
    frames = [_treasury_year(y, kind) for y in range(start.year, max(date.today().year, _ny_today().year) + 1)]
    df = pd.concat(frames).sort_index()
    return df[df.index >= pd.Timestamp(start)]


@st.cache_data(ttl=60, show_spinner=False)
def _cnbc_raw(symbols: tuple[str, ...]) -> list[dict]:
    r = requests.get(CNBC_QUOTE.format(symbols="|".join(symbols)), headers=_HEADERS, timeout=10)
    r.raise_for_status()
    return r.json()["FormattedQuoteResult"]["FormattedQuote"]


def get_cnbc_prev_close(symbols: tuple[str, ...] = CNBC_SYMBOLS) -> dict[str, float]:
    """CNBC 자체 전일 종가(뉴욕 17시, 소수 셋째 자리). 실시간 값의 전일 대비는 같은 출처끼리 비교해야
    재무부 종가(15:30, 소수 둘째 자리)와의 기준·반올림 차이로 방향이 뒤집히지 않는다."""
    out = {}
    for q in _cnbc_raw(symbols):
        try:
            out[q["symbol"]] = float(str(q["previous_day_closing"]).rstrip("%"))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def get_cnbc_quotes(symbols: tuple[str, ...] = CNBC_SYMBOLS) -> dict[str, tuple[float, datetime]]:
    """{심볼: (금리%, 시각 KST)}"""
    out = {}
    for q in _cnbc_raw(symbols):
        try:
            val = float(str(q["last"]).rstrip("%"))
            ts = pd.Timestamp(q["last_time"]).tz_convert("Asia/Seoul").tz_localize(None)
        except (KeyError, TypeError, ValueError):
            continue
        out[q["symbol"]] = (val, ts.to_pydatetime())
    return out


def ny_date(ts) -> pd.Timestamp:
    """KST(시간대 없음) 시각 → 미국 동부 날짜(자정). CNBC 체결 시각과 미국 종가 날짜를 같은 기준으로 비교하려고 쓴다
    (12/24 14:29 ET 마지막 체결 = 한국 12/25 04:29 → 한국 날짜로 비교하면 12/24 종가 뒤의 '새 날'로 붙었음)."""
    return pd.Timestamp(ts).tz_localize("Asia/Seoul").tz_convert("America/New_York").tz_localize(None).normalize()


def get_yield_series(tenor: str, start: date) -> pd.Series:
    """종가 시계열 + 실시간 최신값 1개를 이어붙인 Series.

    실시간 값의 인덱스는 시각까지 포함(KST)하므로 종가(자정 인덱스)와 구분된다.
    """
    col, cnbc_sym, fred_id = TENORS[tenor]
    try:
        s = get_treasury_curve(start)[col].dropna()
    except Exception:
        s = get_fred_series(fred_id)
        s = s[s.index >= pd.Timestamp(start)]

    try:
        live = get_cnbc_quotes().get(cnbc_sym)
    except Exception:
        live = None
    # 실시간 값이 마지막 종가 이후 미국 거래일일 때만 추가 (종가 공시 이후엔 종가가 우선)
    if live and len(s) and ny_date(live[1]) > s.index[-1]:
        s = pd.concat([s, pd.Series([live[0]], index=[pd.Timestamp(live[1])])])
    return s
