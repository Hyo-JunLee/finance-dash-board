"""미국 증시: 주요 지수, 섹터·스타일 ETF, S&P 500 대형주 히트맵 (Yahoo 일괄 조회)."""
import functools
import json
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import streamlit as st
import yfinance as yf

import config
from data.yahoo import download_closes

# 티커: (이름, 지역)
INDICES = {
    "^GSPC":     ("S&P 500",       "미국"),
    "^IXIC":     ("나스닥",         "미국"),
    "^DJI":      ("다우",           "미국"),
    "^RUT":      ("러셀 2000",      "미국"),
}

# 거래소 정규장 마감 시각 (현지). 시간대 변환으로 서머타임 자동 반영
CLOSE_TIMES = {
    "^GSPC": ("16:00", "America/New_York"), "^IXIC": ("16:00", "America/New_York"),
    "^DJI": ("16:00", "America/New_York"), "^RUT": ("16:00", "America/New_York"),
}
LIVE_MAX_AGE = pd.Timedelta(minutes=30)  # 이보다 오래된 1분봉은 장 마감으로 본다

SECTOR_ETFS = {
    "XLK": "기술", "XLC": "커뮤니케이션", "XLY": "경기소비재", "XLF": "금융", "XLV": "헬스케어",
    "XLI": "산업재", "XLP": "필수소비재", "XLE": "에너지", "XLB": "소재", "XLU": "유틸리티", "XLRE": "부동산",
}

# 상대강도 = 분자 ETF / 분모 ETF
STYLE_PAIRS = {
    "성장/가치 (IWF/IWD)": ("IWF", "IWD"),
    "소형/대형 (IWM/SPY)": ("IWM", "SPY"),
    "동일가중/시총가중 (RSP/SPY)": ("RSP", "SPY"),
}

# S&P 500 대형주 (섹터별). 구성은 연 1회 정도 점검
HEATMAP_STOCKS = {
    "기술": ["AAPL", "MSFT", "NVDA", "AVGO", "ORCL", "CRM", "AMD", "ADBE", "CSCO", "ACN", "IBM",
             "QCOM", "TXN", "INTU", "NOW", "AMAT", "MU", "PLTR"],
    "커뮤니케이션": ["GOOGL", "META", "NFLX", "TMUS", "DIS", "T", "VZ"],
    "경기소비재": ["AMZN", "TSLA", "HD", "MCD", "BKNG", "LOW", "NKE", "SBUX", "TJX"],
    "금융": ["BRK-B", "JPM", "V", "MA", "BAC", "WFC", "GS", "MS", "AXP", "BLK", "C"],
    "헬스케어": ["LLY", "UNH", "JNJ", "ABBV", "MRK", "TMO", "ABT", "ISRG", "AMGN", "PFE"],
    "필수소비재": ["WMT", "COST", "PG", "KO", "PEP", "PM"],
    "에너지": ["XOM", "CVX", "COP"],
    "산업재": ["GE", "CAT", "RTX", "UBER", "HON", "BA", "UNP", "DE"],
    "소재": ["LIN", "SHW"],
    "유틸리티": ["NEE", "SO"],
    "부동산": ["PLD", "AMT"],
}
STOCK_SECTOR = {t: sec for sec, ts in HEATMAP_STOCKS.items() for t in ts}

# 세부 업종 (GICS 하위 업종을 한국어로 묶음) — 시세표 '세부 업종' 열·섹터 아래 2단 필터용. 히트맵은 11개 섹터 그대로
SUB_INDUSTRIES = {
    "반도체": ["NVDA", "AVGO", "AMD", "QCOM", "TXN", "MU", "TSM"],
    "반도체 장비": ["AMAT"],
    "소프트웨어": ["MSFT", "ORCL", "CRM", "ADBE", "INTU", "NOW", "PLTR"],
    "하드웨어": ["AAPL", "CSCO"],
    "IT 서비스": ["ACN", "IBM"],
    "인터넷·미디어": ["GOOGL", "META", "NFLX", "DIS"],
    "통신": ["TMUS", "T", "VZ"],
    "은행": ["JPM", "BAC", "WFC", "C"],
    "투자은행·자산운용": ["GS", "MS", "BLK"],
    "결제·카드": ["V", "MA", "AXP"],
    "지주": ["BRK-B"],
    "제약·바이오": ["LLY", "JNJ", "ABBV", "MRK", "PFE", "AMGN"],
    "의료기기·장비": ["ABT", "ISRG", "TMO"],
    "건강보험": ["UNH"],
    "이커머스": ["AMZN"],
    "자동차": ["TSLA"],
    "유통": ["HD", "LOW", "TJX", "WMT", "COST"],
    "외식": ["MCD", "SBUX"],
    "여행": ["BKNG"],
    "의류": ["NKE"],
    "음료·식품": ["KO", "PEP"],
    "생활용품·담배": ["PG", "PM"],
    "항공우주·방산": ["GE", "RTX", "BA"],
    "기계": ["CAT", "DE"],
    "운송": ["UNP", "UBER"],
    "복합기업": ["HON"],
    "석유·가스": ["XOM", "CVX", "COP"],
    "화학": ["LIN", "SHW"],
    "전력": ["NEE", "SO"],
    "리츠": ["PLD", "AMT"],
    "반도체 ETF": ["SOXL", "SOXS"],
}
SUB_INDUSTRY = {t: sub for sub, ts in SUB_INDUSTRIES.items() for t in ts}

# 주요 종목 시세표: 히트맵 종목 + 추가 종목 (티커 → 섹터 표시)
EXTRA_QUOTES = {"TSM": "반도체 (ADR)", "SOXL": "반도체 3배 레버리지 ETF", "SOXS": "반도체 3배 인버스 ETF"}
KR_NAMES = {
    "AAPL": "애플", "MSFT": "마이크로소프트", "NVDA": "엔비디아", "AVGO": "브로드컴", "ORCL": "오라클",
    "CRM": "세일즈포스", "AMD": "AMD", "ADBE": "어도비", "CSCO": "시스코", "ACN": "액센추어", "IBM": "IBM",
    "QCOM": "퀄컴", "TXN": "텍사스 인스트루먼트", "INTU": "인튜이트", "NOW": "서비스나우", "AMAT": "어플라이드 머티리얼즈",
    "MU": "마이크론", "PLTR": "팔란티어", "GOOGL": "알파벳 A", "META": "메타", "NFLX": "넷플릭스",
    "TMUS": "T-모바일 US", "DIS": "디즈니", "T": "AT&T", "VZ": "버라이즌", "AMZN": "아마존", "TSLA": "테슬라",
    "HD": "홈디포", "MCD": "맥도날드", "BKNG": "부킹 홀딩스", "LOW": "로우스", "NKE": "나이키", "SBUX": "스타벅스",
    "TJX": "TJX", "BRK-B": "버크셔 해서웨이 B", "JPM": "JP모건", "V": "비자", "MA": "마스터카드",
    "BAC": "뱅크오브아메리카", "WFC": "웰스파고", "GS": "골드만삭스", "MS": "모건스탠리", "AXP": "아메리칸 익스프레스",
    "BLK": "블랙록", "C": "씨티그룹", "LLY": "일라이 릴리", "UNH": "유나이티드헬스", "JNJ": "존슨앤드존슨",
    "ABBV": "애브비", "MRK": "머크", "TMO": "써모피셔", "ABT": "애보트", "ISRG": "인튜이티브 서지컬", "AMGN": "암젠",
    "PFE": "화이자", "WMT": "월마트", "COST": "코스트코", "PG": "P&G", "KO": "코카콜라", "PEP": "펩시코",
    "PM": "필립모리스", "XOM": "엑슨모빌", "CVX": "셰브론", "COP": "코노코필립스", "GE": "GE 에어로스페이스",
    "CAT": "캐터필러", "RTX": "RTX", "UBER": "우버", "HON": "허니웰", "BA": "보잉", "UNP": "유니언 퍼시픽",
    "DE": "디어", "LIN": "린데", "SHW": "셔윈윌리엄스", "NEE": "넥스트에라 에너지", "SO": "서던", "PLD": "프롤로지스",
    "AMT": "아메리칸 타워", "TSM": "TSMC", "SOXL": "디렉시온 반도체 3X", "SOXS": "디렉시온 반도체 인버스 3X",
}

# 수익률 기간: (라벨, pandas offset 또는 특수값)
PERIODS = {"1일": "1D", "1주": pd.DateOffset(weeks=1), "1개월": pd.DateOffset(months=1),
           "YTD": "YTD", "1년": pd.DateOffset(years=1)}

SHARES_CACHE = config.CACHE_DIR / "shares_outstanding.json"


def get_closes(tickers: tuple[str, ...], period: str = "2y") -> pd.DataFrame:
    """종가(수정주가) 일괄 조회. 열=티커. 실패하면 빈 표 (빈 결과는 캐시하지 않아 다음 조회 때 다시 받는다)."""
    try:
        return _closes(tickers, period)
    except Exception:
        return pd.DataFrame(columns=list(tickers))


@st.cache_data(ttl=config.TTL_PRICE, show_spinner=False)
def _closes(tickers: tuple[str, ...], period: str) -> pd.DataFrame:
    df = download_closes(list(tickers), period=period, auto_adjust=True)
    if df.dropna(how="all").empty:  # Yahoo가 순간적으로 빈 결과를 주면 예외 → 빈 표가 캐시에 남지 않게
        raise RuntimeError(f"Yahoo 종가 빈 응답: {', '.join(tickers[:3])}…")
    if len(df) and df.iloc[-1].isna().any():
        from data.market import get_intraday_last  # 1분봉 일괄 조회 재사용
        try:
            df = fill_missing_last(df, get_intraday_last(tuple(df.columns[df.iloc[-1].isna()])))
        except Exception:
            pass
    try:
        df = fill_gap_day(df)
    except Exception:
        pass
    return df


def _is_us(t: str) -> bool:
    """뉴욕 정규장 종목·ETF·주요 지수 (한국·아시아 종목, 선물·환율, VIX류 지수 제외)."""
    return "." not in t and "=" not in t and (not t.startswith("^") or t in CLOSE_TIMES)


def _chart_prev(t: str) -> tuple | None:
    """Yahoo 차트 메타의 공식 전일 종가(chartPreviousClose)와 그 기준 세션 날짜(뉴욕).
    yfinance fast_info.previous_close는 시간외 포함 1시간봉 마지막 값이라 종가가 아닐 수 있어 쓰지 않는다."""
    tk = yf.Ticker(t)
    h = tk.history(period="1d", interval="1m", auto_adjust=False)
    prev = (tk.history_metadata or {}).get("chartPreviousClose")
    if h.empty or prev is None:
        return None
    return h.index[-1].tz_convert(NY).date(), float(prev)


@st.cache_data(ttl=3600, show_spinner=False)
def previous_closes(tickers: tuple[str, ...]) -> dict[str, tuple]:
    """{티커: (세션 날짜, 공식 전일 종가)}. 종목별 요청이라 일봉에 빠진 거래일이 있을 때만 부른다."""
    with ThreadPoolExecutor(6) as ex:
        got = dict(zip(tickers, ex.map(lambda t: _safe(_chart_prev, t), tickers)))
    return {t: v for t, v in got.items() if v}


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None


def fill_gap_day(df: pd.DataFrame, fetch=None) -> pd.DataFrame:
    """Yahoo 일봉이 직전 거래일 행을 통째로 빼먹는 경우가 있다 (2026-12-23 장중: 12/22 행 없음 → 전일 등락이
    이틀치로 계산됨). 마지막 행 직전 평일이 비어 있으면 공식 전일 종가로 그 행을 채운다.
    직전 행 값이 이미 전일 종가와 같으면(0.01% 이내 = 그 평일이 휴장) 손대지 않는다. fetch: 테스트용 previous_closes 대체."""
    if df.empty:
        return df
    last = df.index[-1]
    cand = last - pd.offsets.BDay(1)
    need = tuple(t for t in df.columns if _is_us(t) and pd.notna(df.at[last, t])
                 and (cand not in df.index or pd.isna(df.at[cand, t])))
    if not need:
        return df
    prev = (fetch or previous_closes)(need)
    df = df.copy()
    for t, (day, p) in prev.items():
        before = df[t].dropna()
        before = before[before.index < last]
        if day != last.date() or before.empty or abs(before.iloc[-1] / p - 1) < 1e-4:
            continue
        df.loc[cand, t] = p
    return df.sort_index()


def fill_missing_last(df: pd.DataFrame, live: dict[str, tuple[float, pd.Timestamp]]) -> pd.DataFrame:
    """Yahoo가 개별 종목·ETF의 마지막 거래일 일봉을 거래량만 넣고 종가는 비워 보내는 경우가 있다
    (지수는 정상, 다음 날 아침까지 지속). 같은 날 1분봉이 있으면 그 마지막 값(정규장 종가와 거의 같음)으로 채운다.
    live: {티커: (값, UTC 시각)} — get_intraday_last 결과. 1분봉 날짜(뉴욕)가 마지막 행 날짜와 같을 때만 채운다."""
    if df.empty:
        return df
    df, last = df.copy(), df.index[-1]
    for t, (value, ts) in live.items():
        if t in df and pd.isna(df.at[last, t]) and ts.tz_convert("America/New_York").date() == last.date():
            df.at[last, t] = value
    return df


def period_return(s: pd.Series, period) -> float | None:
    """마지막 값 기준 기간 수익률(%). 휴장일이 달라 티커별로 계산."""
    s = s.dropna()
    if len(s) < 2:
        return None
    last_date, last = s.index[-1], s.iloc[-1]
    if period == "1D":
        base = s.iloc[-2]
    elif period == "YTD":
        prior = s[s.index.year < last_date.year]
        base = prior.iloc[-1] if len(prior) else None
    else:
        base = s.asof(last_date - period)
    return None if base is None or pd.isna(base) else (last / base - 1) * 100


def returns_table(closes: pd.DataFrame) -> pd.DataFrame:
    """행=티커, 열=기간별 수익률 + 현재값·기준일."""
    rows = {}
    for t in closes.columns:
        s = closes[t].dropna()
        if s.empty:
            continue
        rows[t] = {"현재": s.iloc[-1], "기준일": s.index[-1].date(),
                   **{label: period_return(s, p) for label, p in PERIODS.items()}}
    return pd.DataFrame.from_dict(rows, orient="index")


def _fetch_shares(ticker: str) -> float | None:
    try:
        return float(yf.Ticker(ticker).fast_info["shares"])
    except Exception:
        return None


def get_shares(tickers: list[str]) -> dict[str, float]:
    """발행주식수. 자주 바뀌지 않으므로 하루 한 번만 받아 디스크에 저장."""
    cached = json.loads(SHARES_CACHE.read_text()) if SHARES_CACHE.exists() else {}
    fresh = SHARES_CACHE.exists() and time.time() - SHARES_CACHE.stat().st_mtime < 86400
    missing = [t for t in tickers if t not in cached or not fresh]
    if missing:
        with ThreadPoolExecutor(max_workers=8) as ex:
            for t, n in zip(missing, ex.map(_fetch_shares, missing)):
                if n:
                    cached[t] = n
        SHARES_CACHE.write_text(json.dumps(cached))
    return {t: cached[t] for t in tickers if t in cached}


@st.cache_data(ttl=config.TTL_PRICE, show_spinner=False)
def heatmap_data(period_label: str) -> pd.DataFrame:
    """히트맵용: 종목, 섹터, 시가총액(=주식수×현재가), 기간 수익률."""
    tickers = list(STOCK_SECTOR)
    closes = get_closes(tuple(tickers), "2y")
    shares = get_shares(tickers)
    rows = []
    for t in tickers:
        if t not in closes or t not in shares:
            continue
        s = closes[t].dropna()
        ret = period_return(s, PERIODS[period_label])
        if s.empty or ret is None:
            continue
        rows.append({"종목": t, "섹터": STOCK_SECTOR[t], "현재가": s.iloc[-1],
                     "시가총액": shares[t] * s.iloc[-1], "수익률": ret})
    return pd.DataFrame(rows)


def apply_market_status(closes: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """장중 지수는 마지막 값을 1분봉 최신값으로 갱신하고, 지수별 상태·기준 시각(KST)을 돌려준다.

    반환: (갱신된 종가표, 상태표[상태, 기준 시각])
    """
    from data.market import get_intraday_last  # 1분봉 일괄 조회 재사용

    try:
        live = get_intraday_last(tuple(closes.columns))
    except Exception:
        live = {}
    now = pd.Timestamp.now(tz="UTC")
    closes = closes.copy()
    status = {}
    for t in closes.columns:
        s = closes[t].dropna()
        if s.empty:
            continue
        hit = live.get(t)
        hhmm, tz = CLOSE_TIMES.get(t, ("16:00", "America/New_York"))  # 개별 종목·ETF도 뉴욕 정규장
        # 1분봉이 최근이어도 현지 마감 시각이 지났으면 마감 (지연 시세가 장중으로 보이지 않게)
        today_close = pd.Timestamp(f"{now.tz_convert(tz).date()} {hhmm}").tz_localize(tz)
        if hit and now - hit[1] <= LIVE_MAX_AGE and now < today_close:
            value, ts = hit
            last_day = s.index[-1]
            # 오늘 장중 봉이 이미 있으면 교체, 없으면 오늘 날짜로 추가
            today = pd.Timestamp(ts.tz_convert(tz).date())
            closes.loc[today if today >= last_day else last_day, t] = value
            status[t] = ("🟢 장중", ts.tz_convert("Asia/Seoul").tz_localize(None))
        else:
            close_at = pd.Timestamp(f"{s.index[-1].date()} {hhmm}").tz_localize(tz)
            status[t] = ("마감", close_at.tz_convert("Asia/Seoul").tz_localize(None))
    closes = closes.sort_index()
    return closes, pd.DataFrame.from_dict(status, orient="index", columns=["상태", "기준 시각"])


NY = "America/New_York"
PRE, REGULAR, POST, POST_END = "04:00", "09:30", "16:00", "20:00"  # 뉴욕 현지 세션 경계
NIGHT = "21:00"  # 야간 세션(2026-12-06~, 나스닥·NYSE Arca 등): 일~목 21:00 ~ 다음 날 04:00 (20:00~21:00 정비)
EXT_LIVE_AGE = pd.Timedelta(minutes=30)  # 마지막 시간외 봉이 이보다 오래되면 '진행 중'으로 보지 않음


@st.cache_data(ttl=60, show_spinner=False)
def _extended_bars(tickers: tuple[str, ...]) -> pd.DataFrame:
    """시간외 포함 5분봉 (최근 5일). 인덱스 = 뉴욕 시각."""
    df = download_closes(list(tickers), period="5d", interval="5m", prepost=True, auto_adjust=False)
    df.index = df.index.tz_convert(NY)
    return df


def nyse_holiday(d) -> bool:
    return _nyse_holiday(pd.Timestamp(d).date())


@functools.lru_cache(maxsize=512)
def _nyse_holiday(d) -> bool:
    """뉴욕증시 정규 휴장일 (주말 제외): 신정·MLK·대통령의 날·성금요일·메모리얼·준틴스·독립기념일·노동절·추수감사절·성탄절.
    토요일 휴일은 금요일, 일요일 휴일은 월요일에 쉼 (단 신정이 토요일이면 전년 12/31은 개장). 임시 휴장(국장 등)은 미반영."""
    from pandas.tseries.holiday import (GoodFriday, Holiday, USLaborDay, USMartinLutherKingJr, USMemorialDay,
                                        USPresidentsDay, USThanksgivingDay, nearest_workday, sunday_to_monday)
    ts = pd.Timestamp(d).normalize()
    rules = [Holiday("신정", month=1, day=1, observance=sunday_to_monday), USMartinLutherKingJr, USPresidentsDay,
             GoodFriday, USMemorialDay, Holiday("준틴스", month=6, day=19, start_date="2022-01-01", observance=nearest_workday),
             Holiday("독립기념일", month=7, day=4, observance=nearest_workday), USLaborDay, USThanksgivingDay,
             Holiday("성탄절", month=12, day=25, observance=nearest_workday)]
    return any(ts in r.dates(ts, ts) for r in rules)


def nyse_early_close(d) -> bool:
    """13:00 ET 조기 폐장일: 독립기념일 전날(7/3)·추수감사절 다음 날·성탄 전날(12/24). 그날이 휴장이거나 주말이면 아님."""
    ts = pd.Timestamp(d).normalize()
    if ts.weekday() >= 5 or nyse_holiday(ts):
        return False
    thanksgiving = ts.month == 11 and nyse_holiday(ts - pd.Timedelta(days=1)) and ts.weekday() == 4
    return (ts.month, ts.day) in ((7, 3), (12, 24)) or thanksgiving


def market_session(now: pd.Timestamp) -> str:
    """뉴욕 시계 기준 현재 세션: 야간 / 프리마켓 / 정규장 / 애프터마켓 / 휴장. 거래소 휴장일은 휴장,
    조기 폐장일은 정규장 13:00·애프터마켓 17:00까지.
    야간 = 일~목 21:00 ~ 다음 날(월~금) 04:00."""
    now = now.tz_convert(NY)
    hhmm, wd = f"{now:%H:%M}", now.weekday()
    if (hhmm >= NIGHT and wd in (6, 0, 1, 2, 3)) or (hhmm < PRE and wd <= 4):
        trade_day = now.date() + pd.Timedelta(days=1) if hhmm >= NIGHT else now.date()  # 야간 = 다음 거래일 세션
        return "휴장" if nyse_holiday(trade_day) else "야간"
    if wd >= 5 or nyse_holiday(now.date()):
        return "휴장"
    post, post_end = ("13:00", "17:00") if nyse_early_close(now.date()) else (POST, POST_END)
    if not PRE <= hhmm < post_end:
        return "휴장"
    return "프리마켓" if hhmm < REGULAR else "정규장" if hhmm < post else "애프터마켓"


def extended_quote(bars: pd.Series, daily: pd.Series, now: pd.Timestamp) -> dict | None:
    """마지막 시간외 체결과 기준 종가 대비 등락률. 마지막 봉이 정규장이면 None.
    애프터마켓(16:00~20:00)은 그날 정규장 종가 대비, 프리마켓(04:00~09:30)은 전 거래일 정규장 종가 대비.
    daily: 정규장 일봉 종가(날짜 인덱스), now: 뉴욕 현재 시각."""
    bars = bars.dropna()
    if bars.empty or daily.dropna().empty:
        return None
    ts, price = bars.index[-1], float(bars.iloc[-1])
    hhmm, day = f"{ts:%H:%M}", pd.Timestamp(ts.date())
    daily = daily.dropna()
    daily = daily[~daily.index.duplicated(keep="last")]
    if POST <= hhmm < POST_END:
        session, base = "애프터마켓", daily[daily.index.normalize() <= day]
    elif PRE <= hhmm < REGULAR:
        session, base = "프리마켓", daily[daily.index.normalize() < day]
    else:
        return None
    if base.empty:
        return None
    base_close = float(base.iloc[-1])
    return {"session": session, "price": price, "pct": (price / base_close - 1) * 100,
            "time": ts.tz_convert("Asia/Seoul").tz_localize(None), "live": now - ts <= EXT_LIVE_AGE}


def night_start(now: pd.Timestamp) -> pd.Timestamp:
    """지금 진행 중인 야간 세션의 시작(뉴욕 21:00)."""
    now = now.tz_convert(NY)
    day = now.normalize() if f"{now:%H:%M}" >= NIGHT else now.normalize() - pd.Timedelta(days=1)
    return day + pd.Timedelta(hours=21)


@st.cache_data(ttl=60, show_spinner=False)
def _cnbc_night(tickers: tuple[str, ...]) -> dict[str, tuple[float, pd.Timestamp]]:
    """CNBC 시간외 시세(ExtendedMktQuote) → {Yahoo 티커: (가격, 체결 시각 뉴욕)}. Yahoo는 야간 세션 시세가 없어
    CNBC로 받는다 (CNBC는 야간도 'PRE_MKT'로 표시 → 세션은 시계로 판정). 한 번에 여러 종목 (86개 0.5초 확인)."""
    from data.rates import _cnbc_raw
    sym = {t.replace("-", "."): t for t in tickers}  # BRK-B → BRK.B
    out = {}
    for q in _cnbc_raw(tuple(sym)):
        e = q.get("ExtendedMktQuote") or {}
        try:
            out[sym[q["symbol"]]] = (float(str(e["last"]).replace(",", "")), pd.Timestamp(e["last_time"]).tz_convert(NY))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def night_quote(q: tuple[float, pd.Timestamp] | None, daily: pd.Series, now: pd.Timestamp) -> dict | None:
    """야간 체결(CNBC)과 직전 정규장 종가 대비 등락률. 이번 야간 세션(21:00 ET 이후) 체결이 없으면 None."""
    daily = daily.dropna()
    if not q or daily.empty or q[1] < night_start(now):
        return None
    price, ts = q
    return {"session": "야간", "price": price, "pct": (price / float(daily.iloc[-1]) - 1) * 100,
            "time": ts.tz_convert("Asia/Seoul").tz_localize(None), "live": now - ts <= EXT_LIVE_AGE}


@st.cache_data(ttl=60, show_spinner=False)
def quote_table(watch: tuple[tuple[str, str, str], ...] = ()) -> pd.DataFrame:
    """주요 종목 시세표 (investing.com 스타일): 현재가, 전 거래일 종가 대비 변화·등락률, 상태, 기준 시각(KST).
    장중이면 1분봉 최신값(최대 15분 지연), 아니면 정규장 종가.
    watch: 관심 종목 ((티커, 이름, 섹터), ...) — 기본 목록에 없으면 더하고, '관심' 열을 True로 표시."""
    sectors = {**STOCK_SECTOR, **EXTRA_QUOTES}
    names = dict(KR_NAMES)
    for t, name, sec in watch:
        sectors.setdefault(t, sec)
        names.setdefault(t, name)
    starred = {t for t, _, _ in watch}
    tickers = tuple(sectors)
    daily = get_closes(tickers, "1mo")
    missing = [t for t in tickers if t not in daily or daily[t].isna().all()]
    if missing:  # 일괄 조회에서 비어 온 종목은 다시 받아 채움 (get_closes 캐시에 빈 채로 5분간 남지 않게)
        try:
            daily = daily.drop(columns=[t for t in missing if t in daily]).join(
                download_closes(missing, period="1mo", auto_adjust=True), how="outer")
        except Exception:
            pass
    closes, status = apply_market_status(daily)
    shares = get_shares(list(STOCK_SECTOR) + ["TSM"] + [t for t in starred if sectors[t] != "ETF"])  # ETF는 시가총액 제외
    try:
        ext_bars = _extended_bars(tickers)
    except Exception:
        ext_bars = pd.DataFrame()
    now = pd.Timestamp.now(tz=NY)
    session = market_session(now)
    night = {}
    if session == "야간":
        try:
            night = _cnbc_night(tickers)
        except Exception:
            night = {}
    rows = []
    for t in tickers:
        s = closes[t].dropna() if t in closes else pd.Series(dtype=float)
        if len(s) < 2 or t not in status.index:
            continue
        last, prev = float(s.iloc[-1]), float(s.iloc[-2])
        if session == "야간":
            ext = night_quote(night.get(t), s, now)
        else:
            ext = extended_quote(ext_bars[t], s, now) if t in ext_bars else None
        # 상태는 종목별 마지막 체결이 아니라 시계로 판정 (시간외에 거래가 뜸한 종목도 세션은 같음)
        state = {"프리마켓": "🌅 프리마켓", "애프터마켓": "🌙 애프터마켓", "야간": "🌃 야간"}.get(session, status.loc[t, "상태"])
        rows.append({"관심": t in starred, "종목": names.get(t, t), "티커": t, "섹터": sectors[t], "세부 업종": SUB_INDUSTRY.get(t), "현재가": last,
                     "전일 대비": last - prev, "등락률": (last / prev - 1) * 100,
                     "시간외 가격": ext["price"] if ext else None, "시간외 등락률": ext["pct"] if ext else None,
                     "시간외 구분": ext["session"] if ext else None, "시간외 시각": ext["time"] if ext else None,
                     "시가총액($bn)": shares[t] * last / 1e9 if t in shares else None,
                     "상태": state, "기준 시각": status.loc[t, "기준 시각"]})
    return pd.DataFrame(rows)


def breadth_history(closes: pd.DataFrame, windows=(50, 200)) -> pd.DataFrame:
    """이동평균 위에 있는 종목 비율(%) 이력. 열 = '50일선 위' 등. 이동평균을 계산할 수 있는 종목만 센다."""
    closes = closes.ffill()
    out = {}
    for w in windows:
        ma = closes.rolling(w, min_periods=w).mean()
        valid = ma.notna() & closes.notna()
        above = ((closes > ma) & valid).sum(axis=1).astype(float)
        out[f"{w}일선 위"] = above / valid.sum(axis=1).replace(0, float("nan")) * 100
    return pd.DataFrame(out).dropna()
