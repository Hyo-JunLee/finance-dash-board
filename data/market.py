"""요약 카드용 시세 수집 (FinanceDataReader/Yahoo + FRED 금리)."""
from datetime import date, timedelta

import re

import FinanceDataReader as fdr
import pandas as pd
import requests
import streamlit as st
import yfinance as yf

import config
from data.yahoo import download_closes
from data.fred import get_fred_series
from data.rates import get_yield_series

# key: (표시명, 소스, 심볼, 종류)
# 소스: naver=네이버 증권(국내 지수), yahoo=FDR(Yahoo), ust=재무부 종가+CNBC 실시간, fred=FRED,
#       spread=미 국채 장단기 금리차(재무부+CNBC), krx=KRX 국고채 지표물 종가(다음 영업일 공개)+CNBC 장중 시세
# 국내 지수는 Yahoo 일봉이 종종 비거나(NaN) 늦고 FDR의 KRX 소스도 멈춰 있어 네이버 사용
# 종류: index=지수, fx=환율, rate=금리(%), spread=금리차(%p), usd=달러 가격
SUMMARY_ITEMS = {
    "kospi":  ("KOSPI",        "naver", "KOSPI",   "index"),
    "kosdaq": ("KOSDAQ",       "naver", "KOSDAQ",  "index"),
    "kospi200": ("코스피 200",  "naver", "KPI200",  "index"),
    "spx":    ("S&P 500",      "yahoo", "^GSPC",   "index"),
    "ndx":    ("NASDAQ",       "yahoo", "^IXIC",   "index"),
    "es":     ("S&P 500 선물",  "yahoo", "ES=F",    "index"),   # 거의 24시간 거래 → 한국 낮에도 미국 분위기
    "nq":     ("나스닥100 선물", "yahoo", "NQ=F",    "index"),
    "us2y":   ("미국 2년물",    "ust",   "2Y",      "rate"),
    "us10y":  ("미국 10년물",   "ust",   "10Y",     "rate"),
    "us30y":  ("미국 30년물",   "ust",   "30Y",     "rate"),
    "us2s10s": ("10Y−2Y",      "spread", "10Y-2Y", "spread"),
    "kr3y":   ("국고 3년",      "krx",   "3Y",      "rate"),
    "usdkrw": ("원/달러",       "yahoo", "KRW=X",   "fx"),
    "dxy":    ("달러인덱스",     "yahoo", "DX-Y.NYB", "index"),
    "vix":    ("VIX",          "yahoo", "^VIX",    "index"),
    "wti":    ("WTI",          "yahoo", "CL=F",    "usd"),
    "gold":   ("금",            "yahoo", "GC=F",    "usd"),
    "btc":    ("비트코인",       "yahoo", "BTC-USD", "usd"),
    "usdjpy": ("달러/엔",       "yahoo", "JPY=X",   "fx"),      # 이례적 변동 알림·일별 수집 대상 (2026-12-03 추가)
}
# 아시아 세션 탭 전용 (SUMMARY_ITEMS와 분리 → 이례적 변동 알림·일별 수집 대상은 그대로)
ASIA_ITEMS = {
    "nikkei": ("니케이225",  "yahoo", "^N225", "index"),
    "twii":   ("대만 가권",   "yahoo", "^TWII", "index"),
    "hsi":    ("항셍",       "yahoo", "^HSI",  "index"),
}
# 데일리 브리핑 환율 줄 전용 (알림·수집 대상 아님): 달러 강세가 원화만의 문제인지 엔·유로와 비교
FX_ITEMS = {
    "usdeur": ("달러/유로", "yahoo", "EUR=X", "fx"),  # 1달러당 유로 → 오르면 달러 강세 (원/달러·달러/엔과 같은 방향)
}
# 국내 증시 탭 전용 (알림·수집 대상 아님): 국고 10년
KR_RATE_ITEMS = {
    "kr10y": ("국고 10년", "krx", "10Y", "rate"),
}
# 코스피200 야간선물 (한투 API, 알림·수집 대상 아님): 일봉은 네이버 주간 선물 종가, 마지막 점만 야간 값
NIGHT_ITEMS = {
    "k200n": ("코스피200 야간선물", "kisn", "FUT", "index"),
}
# 데일리 브리핑 원자재 줄 전용 (알림·수집 대상 아님): 구리 = 경기·제조업·중국 수요 지표 (COMEX, 달러/파운드)
COMMODITY_ITEMS = {
    "copper": ("구리", "yahoo", "HG=F", "usd"),
}
ALL_ITEMS = {**SUMMARY_ITEMS, **COMMODITY_ITEMS, **ASIA_ITEMS, **FX_ITEMS, **KR_RATE_ITEMS, **NIGHT_ITEMS}
# KRX 국고채 테너 → CNBC 장중 시세 심볼 (KRX 종가는 다음 영업일에야 공개 → 그 사이엔 CNBC 값)
# CNBC 하루 마지막 값과 KRX 종가 차이는 최근 2주 최대 1bp (2026-12-04 비교)
CNBC_KTB = {"3Y": "KR3YT=RR", "10Y": "KR10YT=RR"}


@st.cache_data(ttl=config.TTL_PRICE, show_spinner=False)
def get_price_series(source: str, symbol: str, days: int = 400) -> pd.Series:
    """종가 시계열 (최근 days일). 실패 시 빈 Series."""
    start = date.today() - timedelta(days=days)
    if source in ("naver", "kisn"):
        return _naver_daily(symbol, days)
    if source == "ust":
        return get_yield_series(symbol, start)
    if source == "spread":  # 10Y-2Y: 종가끼리 빼고 실시간 값이 있으면 마지막에 추가
        from data.macro import curve_spread
        long, short = symbol.split("-")
        return curve_spread(long, short, years=2)
    if source == "krx":
        from data.krx import kts_yields
        return kts_yields(1)[symbol].dropna()
    if source == "fred":
        s = get_fred_series(symbol)
        return s[s.index >= pd.Timestamp(start)]
    df = fdr.DataReader(f"YAHOO:{symbol}", start)
    return df["Close"].dropna()


_NAVER_HEADERS = {"User-Agent": "Mozilla/5.0"}


def _naver_daily(code: str, days: int) -> pd.Series:
    """네이버 증권 지수 일봉 종가. 응답 형식: data="20261006|시가|고가|저가|종가|거래량" """
    r = requests.get("https://fchart.stock.naver.com/sise.nhn", headers=_NAVER_HEADERS, timeout=10,
                     params={"symbol": code, "timeframe": "day", "count": days, "requestType": 0})
    r.raise_for_status()
    rows = [x.split("|") for x in re.findall(r'data="([^"]+)"', r.text)]
    return pd.Series([float(x[4]) for x in rows], index=pd.to_datetime([x[0] for x in rows]), name=code)


@st.cache_data(ttl=60, show_spinner=False)
def get_naver_quote(code: str) -> tuple[float, pd.Timestamp, bool]:
    """(현재가, 체결 시각 KST, 장중 여부)"""
    j = requests.get(f"https://m.stock.naver.com/api/index/{code}/basic", headers=_NAVER_HEADERS, timeout=10).json()
    ts = pd.Timestamp(j["localTradedAt"]).tz_convert("Asia/Seoul").tz_localize(None)
    return float(j["closePrice"].replace(",", "")), ts, j.get("marketStatus") == "OPEN"


def _with_naver_live(s: pd.Series, code: str) -> pd.Series:
    """장중이면 마지막 값을 네이버 실시간 값으로 바꾸고 인덱스에 시각을 넣는다. 마감이면 일봉 그대로."""
    try:
        value, ts, is_open = get_naver_quote(code)
    except Exception:
        return s
    if not is_open:
        return s
    base = s.iloc[:-1] if s.index[-1].date() >= ts.date() else s
    return pd.concat([base, pd.Series([value], index=[ts])])


LIVE_MAX_AGE = pd.Timedelta(minutes=30)  # 이보다 오래된 1분봉은 장 마감으로 본다

# 정규장이 있는 지수·국채: 장 마감 후 카드에 표시할 공식 마감 시각 (현지 시각, 서머타임은 시간대 변환으로 반영)
# 국채는 재무부 수익률 곡선 기준 시각(뉴욕 연은이 15:30경 호가로 산출)
CLOSE_TIMES = {
    "kospi": ("15:30", "Asia/Seoul"), "kosdaq": ("15:30", "Asia/Seoul"), "kospi200": ("15:30", "Asia/Seoul"),
    "spx": ("16:00", "America/New_York"), "ndx": ("16:00", "America/New_York"),
    "us2y": ("15:30", "America/New_York"), "us10y": ("15:30", "America/New_York"),
    "us30y": ("15:30", "America/New_York"),
    "us2s10s": ("15:30", "America/New_York"), "kr3y": ("15:30", "Asia/Seoul"), "kr10y": ("15:30", "Asia/Seoul"),
    "vix": ("16:15", "America/New_York"),
    "nikkei": ("15:30", "Asia/Tokyo"), "twii": ("13:30", "Asia/Taipei"), "hsi": ("16:00", "Asia/Hong_Kong"),
}
# 24시간·선물(환율·비트코인·WTI·금)은 정해진 마감이 없어 '마지막 체결 시각'을 쓴다
SESSIONLESS = {"KRW=X", "JPY=X", "EUR=X", "BTC-USD", "CL=F", "GC=F", "HG=F", "DX-Y.NYB", "ES=F", "NQ=F"}


@st.cache_data(ttl=60, show_spinner=False)
def get_intraday_last(symbols: tuple[str, ...]) -> dict[str, tuple[float, pd.Timestamp]]:
    """Yahoo 1분봉의 마지막 값과 시각(UTC). 일봉엔 시각이 없어 장중 갱신 시각을 따로 받는다."""
    df = download_closes(list(symbols), period="1d", interval="1m", auto_adjust=False)
    if isinstance(df, pd.Series):
        df = df.to_frame(symbols[0])
    out = {}
    for sym in df.columns:
        col = df[sym].dropna()
        if len(col):
            ts = col.index[-1]
            ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
            out[sym] = (float(col.iloc[-1]), ts)
    return out


@st.cache_data(ttl=60, show_spinner=False)
def get_cnbc_futures_last() -> dict[str, tuple[float, pd.Timestamp, float | None]]:
    """CME 선물 최신 체결가·시각(UTC)·같은 월물 전일 종가, CNBC 시세 (Yahoo 티커 키). Yahoo 선물 시세는 공백·지연이 잦음."""
    from data.intraday import CNBC_FUTURES
    from data.rates import _cnbc_raw
    back = {v: k for k, v in CNBC_FUTURES.items()}
    out = {}
    for q in _cnbc_raw(tuple(CNBC_FUTURES.values())):
        try:
            last = float(str(q["last"]).replace(",", ""))
            ts = pd.Timestamp(q["last_time"]).tz_convert("UTC")
        except (KeyError, TypeError, ValueError):
            continue
        try:
            prev = float(str(q["previous_day_closing"]).replace(",", ""))
        except (KeyError, TypeError, ValueError):
            prev = None
        out[back[q["symbol"]]] = (last, ts, prev)
    return out


ROLL_GAP = 0.002  # Yahoo 일봉과 CNBC 전일 종가가 이보다 벌어지면 월물이 다른 것으로 본다 (같은 월물이면 정산가 차이 수준)


def _roll_adjust(s: pd.Series, symbol: str) -> tuple[pd.Series, float | None]:
    """CNBC 최신값(@SP.1 등 = 거래 많은 월물)이 붙은 선물 시계열을 같은 월물 기준으로 맞춘다.
    만기 주간엔 Yahoo 일봉(ES=F)은 아직 근월물(12월물), CNBC는 다음 월물(3월물)이라 두 월물 가격 차(~1%)가
    등락률에 섞인다 (2026-12-14: 카드 +1.45%, 실제 +0.54%). → 일봉 이력에 비율(CNBC 전일 종가 ÷ Yahoo 전일 종가)을 곱해
    CNBC 월물 기준으로 잇고(비율 조정 연결), 전일 대비는 CNBC 전일 종가로. 반환: (시계열, 전일 종가 또는 None)."""
    try:
        q = get_cnbc_futures_last().get(symbol)
    except Exception:
        return s, None
    if not q or q[2] is None or len(s) < 2:
        return s, None
    if s.index[-1] != q[1].tz_convert("Asia/Seoul").tz_localize(None):
        return s, None  # 마지막 점이 CNBC 값이 아님 (Yahoo 분봉 대체 등)
    prev = q[2]
    ratio = prev / float(s.iloc[-2])
    if abs(ratio - 1) > ROLL_GAP:
        s = pd.concat([s.iloc[:-1] * ratio, s.iloc[-1:]])
    return s, prev


@st.cache_data(ttl=60, show_spinner=False)
def get_cnbc_ktb() -> dict[str, tuple[float, pd.Timestamp, float]]:
    """국고채 CNBC 시세 {KRX 테너: (금리%, 시각 KST, CNBC 전일 종가)}."""
    from data.rates import _cnbc_raw
    back = {v: k for k, v in CNBC_KTB.items()}
    out = {}
    for q in _cnbc_raw(tuple(CNBC_KTB.values())):
        try:
            out[back[q["symbol"]]] = (float(str(q["last"]).rstrip("%")),
                                      pd.Timestamp(q["last_time"]).tz_convert("Asia/Seoul").tz_localize(None),
                                      float(str(q["previous_day_closing"]).rstrip("%")))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _with_ktb_live(s: pd.Series, tenor: str) -> pd.Series:
    """KRX 종가에 아직 없는 날이면 CNBC 최신값(시각 포함)을 붙인다. KRX가 그날 종가를 공개하면 KRX 그대로."""
    try:
        live = get_cnbc_ktb().get(tenor)
    except Exception:
        return s
    if not live or live[1].date() <= s.index[-1].date():
        return s
    return pd.concat([s, pd.Series([live[0]], index=[live[1]])])


def _with_kis_night(s: pd.Series) -> tuple[pd.Series, float | None]:
    """주간 일봉에 야간 세션 값(마지막 분봉 시각)을 붙인다. 그 세션 시작일 이후 주간 일봉은 빼서 순서가 꼬이지 않게.
    반환: (시계열, 기준가=직전 주간 종가). 한투 키가 없거나 실패하면 (s, None)."""
    from data import kis
    if not kis.available():
        return s, None
    try:
        q, bars = kis.night_session()
    except Exception:
        return s, None
    ts = bars.index[-1]
    start = bars.index[0].normalize()                        # 세션 시작일 (18:00 첫 봉의 날짜)
    base = s[s.index <= start]
    return pd.concat([base, pd.Series([q["price"]], index=[ts])]), q["base"]


def _before_close(symbol: str, ts: pd.Timestamp, now: pd.Timestamp | None = None) -> bool:
    """마지막 체결(ts, tz 포함)이 오늘 장이고 공식 마감 시각 전인가. 니케이 점심 휴장(11:30~12:30) 중에는
    1분봉이 30분 넘게 끊겨 일봉으로 돌아가고, 일봉은 '오늘 15:30 종가'로 표시돼 카드가 장 마감처럼 보였음."""
    key = next((k for k, v in ALL_ITEMS.items() if v[2] == symbol and k in CLOSE_TIMES), None)
    if key is None:
        return False
    hhmm, tz = CLOSE_TIMES[key]
    now = (now if now is not None else pd.Timestamp.now(tz="UTC")).tz_convert(tz)
    local = ts.tz_convert(tz)
    return local.date() == now.date() and now < pd.Timestamp(f"{now.date()} {hhmm}").tz_localize(tz)


def _with_live(s: pd.Series, symbol: str) -> pd.Series:
    """장중이면 마지막 값을 1분봉 최신값으로 바꾸고 인덱스에 시각(KST)을 넣는다. CME 선물은 CNBC 우선."""
    yahoo_syms = tuple(v[2] for v in ALL_ITEMS.values() if v[1] == "yahoo")
    live = None
    try:
        live = get_cnbc_futures_last().get(symbol)
        live = live[:2] if live else None
    except Exception:
        pass
    try:
        live = live or get_intraday_last(yahoo_syms).get(symbol)
    except Exception:
        return s
    if not live:
        return s
    stale = pd.Timestamp.now(tz="UTC") - live[1] > LIVE_MAX_AGE
    if stale and symbol not in SESSIONLESS and not _before_close(symbol, live[1]):
        return s  # 정규장 종목은 장 마감 후 일봉 종가 그대로 (점심 휴장처럼 마감 전이면 마지막 체결 유지)
    value, ts = live
    label = ts.tz_convert("Asia/Seoul").tz_localize(None)
    # 일봉 마지막이 오늘 장중 봉이면 교체, 아직 없으면 추가
    base = s.iloc[:-1] if s.index[-1].date() >= ts.date() else s
    return pd.concat([base, pd.Series([value], index=[label])])


ASIA_INDEX_TZ = {"^N225": "Asia/Tokyo", "^TWII": "Asia/Taipei", "^HSI": "Asia/Hong_Kong"}


@st.cache_data(ttl=300, show_spinner=False)
def _recent_closes(symbol: str) -> pd.Series:
    """최근 5거래일 5분봉의 현지 날짜별 마지막 값 (자정 인덱스)."""
    df = download_closes([symbol], period="5d", interval="5m", auto_adjust=False)
    s = (df[symbol] if not isinstance(df, pd.Series) else df).dropna()
    local = s.index.tz_convert(ASIA_INDEX_TZ[symbol])
    return s.groupby(pd.DatetimeIndex(local.date)).last()


def fill_daily_gaps(s: pd.Series, symbol: str) -> pd.Series:
    """Yahoo 아시아 지수 일봉이 하루씩 빠지는 경우(2026-12-01 니케이·대만·항셍)가 있어 분봉 종가로 채운다.
    일봉에 없는 날짜만 더한다 (오늘 장중 값은 _with_live가 따로 붙임)."""
    try:
        recent = _recent_closes(symbol)
    except Exception:
        return s
    today = pd.Timestamp.now(tz=ASIA_INDEX_TZ[symbol]).tz_localize(None).normalize()
    add = recent[(~recent.index.isin(s.index)) & (recent.index < today) & (recent.index > s.index[0])]
    return pd.concat([s, add]).sort_index() if len(add) else s


def get_snapshot(key: str) -> dict | None:
    """카드 하나에 필요한 값: 최신값, 전일 대비, 기준일, 시계열."""
    label, source, symbol, kind = ALL_ITEMS[key]
    try:
        s = get_price_series(source, symbol)
    except Exception:
        return None
    if symbol in ASIA_INDEX_TZ and len(s):
        s = fill_daily_gaps(s, symbol)
    fut_prev = None
    if source == "yahoo" and len(s):
        s = _with_live(s, symbol)
        s, fut_prev = _roll_adjust(s, symbol)
    elif source == "naver" and len(s):
        s = _with_naver_live(s, symbol)
    elif source == "krx" and len(s):
        s = _with_ktb_live(s, symbol)
    elif source == "kisn":
        s, night_base = _with_kis_night(s)
        if night_base is None:
            return None
    if len(s) < 2:
        return None
    last, prev = float(s.iloc[-1]), float(s.iloc[-2])
    live_prev = _cnbc_prev(source, symbol, s.index[-1])
    if live_prev is not None:  # 실시간 금리는 같은 출처(CNBC) 전일 종가 대비
        prev = live_prev
    if fut_prev is not None:  # CME 선물은 같은 월물(CNBC) 전일 종가 대비
        prev = fut_prev
    if source == "kisn":  # 야간선물은 직전 주간 종가(기준가) 대비
        prev = night_base
    asof, asof_kind = _asof(key, symbol, s.index[-1])
    return {
        "key": key,
        "label": label,
        "kind": kind,
        "last": last,
        "chg": last - prev,
        "pct": (last / prev - 1) * 100,
        "asof": asof,            # KST, 항상 시각 포함
        "asof_kind": asof_kind,  # live=실시간, close=공식 종가, last=마지막 체결, date=시각 모름
        "series": s,
        **card_context(s, kind, last - prev),
    }


def _cnbc_prev(source: str, symbol: str, last_ts: pd.Timestamp) -> float | None:
    """마지막 점이 CNBC 실시간 값(시각 포함)이면 CNBC 자체 전일 종가. 아니면 None(종가끼리 비교)."""
    if source not in ("ust", "spread", "krx") or (last_ts.hour, last_ts.minute, last_ts.second) == (0, 0, 0):
        return None
    if source == "krx":  # KRX 종가와 최대 1bp 차이 → 등락은 같은 출처(CNBC)끼리
        try:
            return get_cnbc_ktb()[symbol][2]
        except Exception:
            return None
    from data.rates import TENORS, get_cnbc_prev_close
    try:
        prev = get_cnbc_prev_close()
        if source == "ust":
            return prev[TENORS[symbol][1]]
        long, short = symbol.split("-")
        return prev[TENORS[long][1]] - prev[TENORS[short][1]]
    except Exception:
        return None


def _changes(s: pd.Series, kind: str) -> pd.Series:
    """일간 변화: 금리·금리차는 bp, 나머지는 %."""
    return s.diff() * 100 if kind in ("rate", "spread") else s.pct_change() * 100


def card_context(s: pd.Series, kind: str, chg: float) -> dict:
    """카드 맥락 정보: 1년 범위 위치, 오늘 변화가 평소의 몇 배인지(z), 기간별 변화."""
    now = s.index[-1]
    y1 = s[s.index >= now - pd.Timedelta(days=365)]
    lo, hi, last = float(y1.min()), float(y1.max()), float(s.iloc[-1])
    pos = (last - lo) / (hi - lo) * 100 if hi > lo else 50.0
    ch = _changes(y1, kind).dropna()
    sigma = float(ch.iloc[:-1].std()) if len(ch) > 20 else float("nan")
    today = chg * 100 if kind in ("rate", "spread") else chg / float(s.iloc[-1] - chg) * 100
    z = today / sigma if sigma and sigma == sigma else float("nan")

    def since(target):
        base = s[s.index <= target]
        if base.empty:
            return float("nan")
        b = float(base.iloc[-1])
        return (last - b) * 100 if kind in ("rate", "spread") else (last / b - 1) * 100
    periods = {"1주": since(now - pd.Timedelta(days=7)), "1개월": since(now - pd.Timedelta(days=30)),
               "YTD": since(pd.Timestamp(year=now.year, month=1, day=1) - pd.Timedelta(days=1))}
    return {"range": (lo, hi, pos), "z": z, "periods": periods}


KR_SESSION = ("kospi", "kosdaq", "kospi200", "kr3y", "kr10y")  # 평일 09:00~15:30 KST (국고채 CNBC 시세 포함)
# 아시아 지수 정규장 (한국 시각, 점심 휴장 포함 구간): 니케이 09:00~15:30, 대만 10:00~14:30, 항셍 10:30~17:10(종가 동시호가)
ASIA_SESSION = {"nikkei": ("09:00", "15:30"), "twii": ("10:00", "14:30"), "hsi": ("10:30", "17:10")}
CME_FUTURES = {"ES=F", "NQ=F", "CL=F", "GC=F", "HG=F", "DX-Y.NYB"}  # 일~금 18:00~17:00 ET (매일 17~18시 휴장)


def session_open(key: str, symbol: str, now: pd.Timestamp | None = None) -> bool:
    """지금 그 시장의 거래 시간인가 (KST naive now). '최근 30분 안 체결'만 보면 마감 직후 30분간 장중으로 보이므로
    정규 거래 시간이 있는 시장은 시간도 함께 본다. 휴장일(공휴일)은 마지막 체결 시각이 오래돼 걸러진다."""
    now = now if now is not None else pd.Timestamp.now()
    if key == "k200n":  # 야간선물: 월~금 18:00 ~ 다음 날 06:00
        start = now - pd.Timedelta(hours=18)                      # 세션 시작일 기준으로 옮김
        return start.weekday() < 5 and (now.hour >= 18 or now.hour < 6)
    if key in KR_SESSION:
        hm = now.hour * 60 + now.minute
        return now.weekday() < 5 and 9 * 60 <= hm < 15 * 60 + 30
    if key in ASIA_SESSION:
        a, b = ASIA_SESSION[key]
        return now.weekday() < 5 and a <= f"{now:%H:%M}" < b
    if symbol in CME_FUTURES:
        ny = now.tz_localize("Asia/Seoul").tz_convert("America/New_York")
        wd, h = ny.weekday(), ny.hour
        if wd == 5 or (wd == 6 and h < 18) or (wd == 4 and h >= 17):  # 금 17시 ~ 일 18시 주말 휴장
            return False
        return h != 17                                                   # 매일 17~18시 휴장
    return True


def _asof(key: str, symbol: str, ts: pd.Timestamp) -> tuple[pd.Timestamp, str]:
    """카드 기준 시각(KST)과 종류. 일봉(자정 인덱스)이면 공식 마감 시각을 붙인다."""
    has_time = (ts.hour, ts.minute, ts.second) != (0, 0, 0)
    if has_time:
        fresh = pd.Timestamp.now() - ts <= LIVE_MAX_AGE
        return ts, "live" if fresh and session_open(key, symbol) else "last"
    if key in CLOSE_TIMES:
        hhmm, tz = CLOSE_TIMES[key]
        close = pd.Timestamp(f"{ts.date()} {hhmm}").tz_localize(tz).tz_convert("Asia/Seoul").tz_localize(None)
        return close, "close"
    return ts, "date"


ASOF_SUFFIX = {"live": "", "close": " 종가", "last": " 마지막 체결", "date": ""}
DATE_ONLY_CLOSE = {"kr3y", "kr10y"}  # KRX 국고채: 다음 영업일 공개, 15:30 종가 고정이라 날짜만


def fmt_asof(snap: dict) -> str:
    """카드용 기준 시각 문구(KST). 실시간은 시각만, 장 마감 후엔 '종가'·'마지막 체결'을 붙인다."""
    ts, kind = snap["asof"], snap.get("asof_kind", "date")
    if kind == "date":
        return f"{ts:%m/%d}"
    if kind == "close" and snap.get("key") in DATE_ONLY_CLOSE:  # 마감 시각이 늘 같은 다음날 공개 데이터
        return f"{ts:%m/%d} 종가"
    day = "" if ts.date() == pd.Timestamp.now().date() else f"{ts:%m/%d} "  # 오늘이면 날짜 생략 (카드 폭 절약)
    return f"{day}{ts:%H:%M}{ASOF_SUFFIX[kind]}"
