"""지수 카드 미니 차트용 장중 시계열 (차트 기간 1일·1주).

- 국내: 네이버 증권 분봉 API (KOSPI·KOSDAQ·KPI200), 1분봉 → 1주는 10분 간격으로 줄임
- 미국·해외: Yahoo 1분봉(1일) / 15분봉(1주) — 지수는 정규장, 환율·달러인덱스는 거의 24시간, 비트코인은 24시간
- CME 선물(S&P·나스닥·금·WTI·구리)과 금리(미 국채·국고채): CNBC 1분봉(1일, 진행 중 세션) / 5분봉→15분(1주), 실패하면 선물은 Yahoo로
  (2026-12-07 CNBC 1D.json이 1분봉을 주는 것 확인: 선물·US2Y·US10Y·KR10YT=RR)
  (2026-12-04 Yahoo가 CME 선물 전체를 12:35~14:00 KST 비워 둠 · CNBC는 같은 시간 끊김 없음)
- 1일 = 마지막 거래일 장중(비트코인은 최근 24시간), 1주 = 최근 5거래일. 인덱스는 한국 시각(시간대 없음). 2분 캐시
"""
import pandas as pd
import requests
import streamlit as st

from data.yahoo import download_closes

KST = "Asia/Seoul"
NAVER_MINUTE = "https://api.stock.naver.com/chart/domestic/index/{code}/minute"
SESSIONS = {"1일": 1, "1주": 5}


def _last_sessions(s: pd.Series, n: int) -> pd.Series:
    """마지막 n개 거래일(날짜) 분만 남긴다."""
    days = sorted(set(s.index.date))[-n:]
    return s[pd.Index(s.index.date).isin(days)]


@st.cache_data(ttl=120, show_spinner=False)
def kr_intraday(code: str, label: str) -> pd.Series:
    """국내 지수 장중 시계열. code: KOSPI·KOSDAQ·KPI200, label: '1일'|'1주'."""
    now = pd.Timestamp.now(tz=KST).tz_localize(None)
    start = now - pd.Timedelta(days=10)
    rows = requests.get(NAVER_MINUTE.format(code=code), headers={"User-Agent": "Mozilla/5.0"}, timeout=15,
                        params={"startDateTime": f"{start:%Y%m%d}0900", "endDateTime": f"{now:%Y%m%d%H%M}"}).json()
    s = pd.Series([float(r["currentPrice"]) for r in rows],
                  index=pd.to_datetime([r["localDateTime"] for r in rows], format="%Y%m%d%H%M%S")).sort_index()
    s = _last_sessions(s, SESSIONS[label])
    if s.empty:
        raise RuntimeError(f"네이버 {code} 장중 데이터 빈 응답")
    return s.resample("10min").last().dropna() if label == "1주" else s


ROLL_6H = {"KRW=X", "DX-Y.NYB", "JPY=X", "EUR=X"}      # 거의 24시간 거래 → 선물처럼 미 동부 18시 기준 세션
ROLLING_24H = {"BTC-USD"}             # 24시간·365일 → 1일 = 최근 24시간


# Yahoo 티커 → CNBC 심볼 (같은 근월물: 2026-12-04 계약월·전일 종가 일치 확인)
CNBC_FUTURES = {"ES=F": "@SP.1", "NQ=F": "@ND.1", "GC=F": "@GC.1", "CL=F": "@CL.1", "HG=F": "@HG.1"}


@st.cache_data(ttl=120, show_spinner=False)
def us_intraday(tickers: tuple[str, ...], label: str) -> dict[str, pd.Series]:
    """미국 지수·선물 장중 시계열 {티커: Series}. label: '1일'|'1주'. CME 선물은 CNBC 우선, 실패하면 Yahoo."""
    out = {}
    for t in tickers:
        if t in CNBC_FUTURES:
            try:
                out[t] = cnbc_intraday(CNBC_FUTURES[t], label)
            except Exception:
                pass
    rest = tuple(t for t in tickers if t not in out)
    if rest:
        try:
            out.update(_yahoo_intraday(rest, label))
        except Exception:
            if not out:
                raise
    return out


def _yahoo_intraday(tickers: tuple[str, ...], label: str) -> dict[str, pd.Series]:
    period, interval = ("5d", "1m") if label == "1일" else ("5d", "15m")  # 1분봉은 최근 8일까지만
    df = download_closes(list(tickers), period=period, interval=interval, auto_adjust=False)
    if isinstance(df, pd.Series):
        df = df.to_frame(tickers[0])
    out = {}
    for t in tickers:
        if t not in df:
            continue
        s = df[t].dropna()
        if s.empty:
            continue
        ny = s.index.tz_convert("America/New_York")
        if t in ROLLING_24H and label == "1일":  # 24시간 거래: 최근 24시간
            s = s[s.index >= s.index[-1] - pd.Timedelta(hours=24)]
        else:
            # 거래일은 뉴욕 날짜 기준 (선물·환율은 전날 18시(17시)에 다음 거래일 세션이 시작되므로 +6시간으로 묶음)
            session = (ny + pd.Timedelta(hours=6)).date if t in ROLL_6H or t.endswith("=F") else ny.date
            days = sorted(set(session))[-SESSIONS[label]:]
            s = s[pd.Index(session).isin(days)]
        s.index = s.index.tz_convert(KST).tz_localize(None)
        out[t] = s
    if not out:  # Yahoo가 순간적으로 빈 결과를 주면 예외 → 빈 결과가 캐시에 남지 않게
        raise RuntimeError("Yahoo 장중 데이터 빈 응답")
    return out


def session_bounds(s: pd.Series, market: str) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """마지막 거래일 장 시작·마감 시각 (한국 시각, 시간대 없음). market: kr | us | fut.
    미국 정규장 09:30~16:00, 선물 전날 18:00~당일 17:00 (미 동부) → 서머타임은 시간대 변환으로 자동 반영.
    (미국 조기 폐장일은 반영하지 않아 오른쪽 끝이 16:00으로 남음)"""
    if s is None or s.empty:
        return None
    last = s.index[-1]
    if market == "24h":
        return last - pd.Timedelta(hours=24), last
    if market == "kr":
        d = last.normalize()
        return d + pd.Timedelta(hours=9), d + pd.Timedelta(hours=15, minutes=30)
    if market == "krnight":  # 코스피200 야간선물 18:00 ~ 다음 날 06:00
        start = (last - pd.Timedelta(hours=6, minutes=1)).normalize() + pd.Timedelta(hours=18)  # 06:00 마지막 봉도 전날 세션
        return start, start + pd.Timedelta(hours=12)
    ny = last.tz_localize(KST).tz_convert("America/New_York")
    if market == "vix":  # VIX는 정규장 전 시간외부터: 03:15~16:15 ET
        day = ny.normalize()
        start, end = day + pd.Timedelta(hours=3, minutes=15), day + pd.Timedelta(hours=16, minutes=15)
        return tuple(t.tz_convert(KST).tz_localize(None) for t in (start, end))
    if market == "fut":
        day = (ny + pd.Timedelta(hours=6)).normalize()
        start, end = day - pd.Timedelta(hours=6), day + pd.Timedelta(hours=17)
    else:
        day = ny.normalize()
        start, end = day + pd.Timedelta(hours=9, minutes=30), day + pd.Timedelta(hours=16)
    return tuple(t.tz_convert(KST).tz_localize(None) for t in (start, end))


def us_open_mark(session: tuple | None) -> list[tuple[pd.Timestamp, str]]:
    """선물 1일 차트용: 그 세션 날짜의 미국 정규장 개장 09:30 ET (한국 시각 23:30, 서머타임 22:30) → [(시각, 라벨)]."""
    if not session:
        return []
    ny_day = session[1].tz_localize(KST).tz_convert("America/New_York").normalize()  # 선물 세션 마감(17:00 ET) 날짜
    t = (ny_day + pd.Timedelta(hours=9, minutes=30)).tz_convert(KST).tz_localize(None)
    return [(t, f"{t:%H:%M} 개장")] if session[0] < t < session[1] else []


@st.cache_data(ttl=120, show_spinner=False)
def _cnbc_bars(symbol: str, span: str, n: int) -> pd.Series:
    """CNBC 차트 봉(span: 1D = 1분봉·진행 중 세션, 5D = 5분봉·최근 5거래일) 중 마지막 n개 세션. 세션 = 미 동부 18시 기준."""
    bars = requests.get(f"https://ts-api.cnbc.com/harmony/app/charts/{span}.json", params={"symbol": symbol},
                        headers={"User-Agent": "Mozilla/5.0"}, timeout=15).json()["barData"]["priceBars"]
    s = pd.Series([float(b["close"]) for b in bars],
                  index=pd.to_datetime([b["tradeTime"] for b in bars], format="%Y%m%d%H%M%S")).sort_index()
    if s.empty:
        return s
    ny = s.index.tz_localize("America/New_York")
    session = (ny + pd.Timedelta(hours=6)).date
    days = sorted(set(session))[-n:]
    return pd.Series(s.values, index=ny.tz_convert(KST).tz_localize(None))[pd.Index(session).isin(days)]


def cnbc_intraday(symbol: str, label: str) -> pd.Series:
    """CNBC 장중 시계열 (미 국채 금리·CME 선물·국고채). 1일 = 1분봉(1D, 못 받으면 5분봉), 1주 = 5분봉을 15분 간격으로."""
    if label == "1일":
        try:
            s = _cnbc_bars(symbol, "1D", 1)
        except Exception:
            s = pd.Series(dtype=float)
        if s.empty:  # 1D가 비면 (세션 사이·응답 오류) 5분봉의 마지막 세션
            s = _cnbc_bars(symbol, "5D", 1)
    else:
        s = _cnbc_bars(symbol, "5D", SESSIONS[label])
        s = s.resample("15min").last().dropna()
    if s.empty:
        raise RuntimeError(f"CNBC {symbol} 장중 데이터 빈 응답")
    return s


def spread(a: pd.Series, b: pd.Series, tolerance: pd.Timedelta = pd.Timedelta(minutes=10)) -> pd.Series:
    """a − b 장중 차이. CNBC 5분봉은 종목마다 분 단위가 어긋나(2년물 08:30, 10년물 08:26 …) 같은 시각끼리 맞추면
    비어 버리므로, a의 각 시각에 그 직전(tolerance 안)의 b 값을 붙여 뺀다."""
    if a is None or b is None or a.empty or b.empty:
        return pd.Series(dtype=float)
    b_on_a = b.sort_index().reindex(a.index, method="ffill", tolerance=tolerance)
    return (a - b_on_a).dropna()


# ── 종목 캔들 차트 (미국 증시 > 주요 종목 시세에서 행을 누르면) ──
# 기간 → (Yahoo period, interval, 시간외 포함). 1분봉은 최근 8일·분봉은 최근 60일까지만 있어 기간마다 봉 크기를 바꿈
STOCK_SPANS = {"1일": ("1d", "1m", True), "5일": ("5d", "5m", True), "1개월": ("1mo", "30m", False),
               "6개월": ("6mo", "1d", False), "1년": ("1y", "1d", False), "5년": ("5y", "1wk", False)}


@st.cache_data(ttl=60, show_spinner=False)
def stock_ohlc(ticker: str, span: str) -> pd.DataFrame:
    """[Open, High, Low, Close, Volume] (분봉은 한국 시각, 시간대 없음). 1일·5일은 프리·애프터마켓 포함."""
    import yfinance as yf
    period, interval, prepost = STOCK_SPANS[span]
    df = yf.download(ticker, period=period, interval=interval, prepost=prepost, progress=False,
                     auto_adjust=False, threads=False)
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df = df.xs(ticker, axis=1, level=-1) if ticker in df.columns.get_level_values(-1) else df.droplevel(-1, axis=1)
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
    if interval.endswith("m"):
        df.index = df.index.tz_convert(KST).tz_localize(None)
    elif df.index.tz is not None:
        df.index = df.index.tz_localize(None)
    return df


# ── 국내 종목 캔들 차트 (국내 증시 > 종목 차트) — 네이버 증권 차트 API ──
# 분봉은 최근 약 1주만 있음(2026-12-21 확인) → 1일 1분봉, 5일 5분봉(1분봉 묶음), 그 밖엔 일봉·주봉
# 1분봉엔 넥스트레이드(NXT) 애프터마켓(15:30~20:00) 봉도 들어 있음. 분봉 거래량은 봉마다의 거래량
NAVER_ITEM = "https://api.stock.naver.com/chart/domestic/item/{code}/{kind}"
KR_SPANS = {"1일": ("minute", 1), "5일": ("minute", 5), "1개월": ("day", 31), "6개월": ("day", 183),
            "1년": ("day", 366), "5년": ("week", 5 * 366)}


def _naver_bars(rows: list[dict], minute: bool) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    t = pd.to_datetime([r["localDateTime" if minute else "localDate"] for r in rows],
                       format="%Y%m%d%H%M%S" if minute else "%Y%m%d")
    df = pd.DataFrame({"Open": [r["openPrice"] for r in rows], "High": [r["highPrice"] for r in rows],
                       "Low": [r["lowPrice"] for r in rows], "Close": [r["currentPrice" if minute else "closePrice"] for r in rows],
                       "Volume": [r.get("accumulatedTradingVolume") or 0 for r in rows]}, index=t).astype(float)
    return df[~df.index.duplicated(keep="last")].sort_index()


@st.cache_data(ttl=60, show_spinner=False)
def kr_stock_ohlc(code: str, span: str) -> pd.DataFrame:
    """국내 종목·ETF [Open, High, Low, Close, Volume] (한국 시각). 1일 = 마지막 거래일 1분봉, 5일 = 최근 5거래일 5분봉."""
    kind, n = KR_SPANS[span]
    now = pd.Timestamp.now(tz=KST).tz_localize(None)
    start = now - pd.Timedelta(days=10 if kind == "minute" else n)
    rows = requests.get(NAVER_ITEM.format(code=code, kind=kind), headers={"User-Agent": "Mozilla/5.0"}, timeout=15,
                        params={"startDateTime": f"{start:%Y%m%d}0000", "endDateTime": f"{now:%Y%m%d%H%M}"}).json()
    df = _naver_bars(rows, kind == "minute")
    if df.empty or kind != "minute":
        return df
    df = df[pd.Index(df.index.date).isin(sorted(set(df.index.date))[-n:])]
    if n == 1:
        return df
    return df.resample("5min").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last",
                                     "Volume": "sum"}).dropna(subset=["Close"])
