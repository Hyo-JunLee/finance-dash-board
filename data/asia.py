"""🌏 아시아 세션 탭: 아시아 지수 + 나스닥100 선물·미 10년물·금·달러/엔·원/달러를 같은 시간축에서 비교.

- 순서(위→아래): KOSPI·KOSDAQ(네이버 실시간) · 니케이·대만 가권·항셍(Yahoo 1분봉, 약 15~20분 지연, 마감 후엔 공식 종가를 마감 시각에)
  · 나스닥100 선물·금(CNBC 1분봉, 실패하면 Yahoo) · 달러/엔·원/달러(Yahoo, 거의 24시간) · 미 10년물(CNBC, 아시아 시간에도 거래)
- 1일 가로축 = 한국 시각 09:00~17:10 (항셍 마감 16:00 HKT + 종가 동시호가). 장이 없는 시간은 빈칸
  · 니케이 점심 11:30~12:30, 항셍 점심 13:00~14:00, 대만 10:00~14:30만 거래 → 끊긴 구간은 선을 잇지 않음
- 1주 = 최근 5개 아시아 거래일(평일) 09:00 ~ 마지막 날 17:10, 밤사이 24시간 상품의 움직임도 그대로
- 1개월 이상 = 일봉
"""
from datetime import datetime

import pandas as pd
import requests
import streamlit as st

from data.intraday import CNBC_FUTURES, KST, cnbc_intraday, kr_intraday
from data.yahoo import download_closes

# 키 → (Yahoo 티커 또는 None) · market.ALL_ITEMS 키와 같음
ORDER = ["kospi", "kosdaq", "nikkei", "twii", "hsi", "nq", "gold", "usdjpy", "usdkrw", "us10y"]
YAHOO = {"nikkei": "^N225", "twii": "^TWII", "hsi": "^HSI", "nq": "NQ=F", "gold": "GC=F",
         "usdjpy": "JPY=X", "usdkrw": "KRW=X"}
NAVER = {"kospi": "KOSPI", "kosdaq": "KOSDAQ"}
# 1일 차트에 표시할 거래 시간 (한국 시각, 아시아 시장은 서머타임 없음) · 개장 None = 차트 왼쪽 끝(09:00)과 겹쳐 생략
HOURS = {"kospi": {"open": None, "close": "15:30"}, "kosdaq": {"open": None, "close": "15:30"},
         "nikkei": {"open": None, "close": "15:30", "lunch": ("11:30", "12:30")},
         "twii": {"open": "10:00", "close": "14:30"},
         "hsi": {"open": "10:30", "close": "17:00", "lunch": ("13:00", "14:00")}}
DELAYED = {"nikkei": "약 15분 지연", "twii": "약 20분 지연", "hsi": "약 15분 지연"}
SESSION_MARKETS = {"kospi", "kosdaq", "nikkei", "twii", "hsi"}  # 정규장만 있는 지수 → 휴장 구간에서 선을 끊음
DAY_START, DAY_END = (9, 0), (17, 10)


def asia_day(now: datetime | None = None) -> pd.Timestamp:
    """지금 보여줄 아시아 거래일 (자정 Timestamp, KST). 평일 09:00 전·주말이면 직전 평일."""
    now = pd.Timestamp(now) if now is not None else pd.Timestamp.now(tz=KST).tz_localize(None)
    d = now.normalize()
    if now.weekday() >= 5 or (now.hour, now.minute) < DAY_START:
        d -= pd.Timedelta(days=1)
    while d.weekday() >= 5:
        d -= pd.Timedelta(days=1)
    return d


def window(label: str, now: datetime | None = None) -> tuple[pd.Timestamp, pd.Timestamp]:
    """차트 가로축 (시작, 끝) KST naive. 1일: 그날 09:00~17:10, 1주: 5거래일 전 09:00~마지막 날 17:10."""
    d = asia_day(now)
    end = d + pd.Timedelta(hours=DAY_END[0], minutes=DAY_END[1])
    first = d
    if label == "1주":
        n = 0
        while n < 4:
            first -= pd.Timedelta(days=1)
            if first.weekday() < 5:
                n += 1
    return first + pd.Timedelta(hours=DAY_START[0], minutes=DAY_START[1]), end


def break_gaps(s: pd.Series, gap: pd.Timedelta = pd.Timedelta(minutes=30)) -> pd.Series:
    """gap보다 오래 끊긴 곳에 NaN을 넣어 차트가 휴장 구간(점심·밤)을 직선으로 잇지 않게."""
    if len(s) < 2:
        return s
    idx = s.index[1:][pd.Series(s.index).diff().iloc[1:].values > gap]
    if not len(idx):
        return s
    return pd.concat([s, pd.Series(float("nan"), index=idx - pd.Timedelta(seconds=1))]).sort_index()


def _cnbc_10y(label: str) -> pd.Series:
    """CNBC 미 10년물 1분봉 (최근 5거래일) → KST naive. 1주는 15분 간격."""
    bars = requests.get("https://ts-api.cnbc.com/harmony/app/charts/5D.json", params={"symbol": "US10Y"},
                        headers={"User-Agent": "Mozilla/5.0"}, timeout=15).json()["barData"]["priceBars"]
    s = pd.Series([float(b["close"]) for b in bars],
                  index=pd.to_datetime([b["tradeTime"] for b in bars], format="%Y%m%d%H%M%S")).sort_index()
    s.index = s.index.tz_localize("America/New_York").tz_convert(KST).tz_localize(None)
    return s.resample("15min").last().dropna() if label == "1주" else s


@st.cache_data(ttl=60, show_spinner=False)
def intraday(label: str) -> dict[str, pd.Series]:
    """{키: 장중 시계열 (KST naive, 가로축 구간으로 자름)}. label: '1일'|'1주'. 못 받은 키는 빠짐."""
    start, end = window(label)
    out: dict[str, pd.Series] = {}
    for key, code in NAVER.items():
        try:
            out[key] = kr_intraday(code, label)  # 1일 = 마지막 거래일 1분봉, 1주 = 5거래일 10분 간격
        except Exception:
            pass
    for key, t in YAHOO.items():  # CME 선물(나스닥·금)은 CNBC 우선 (Yahoo는 선물 공백·지연이 잦음)
        if t in CNBC_FUTURES:
            try:
                out[key] = cnbc_intraday(CNBC_FUTURES[t], label)
            except Exception:
                pass
    yahoo = {k: t for k, t in YAHOO.items() if k not in out}
    try:
        df = download_closes(list(yahoo.values()), period="5d", interval="1m" if label == "1일" else "15m",
                             auto_adjust=False)
        for key, t in yahoo.items():
            if t in df and df[t].notna().any():
                s = df[t].dropna()
                s.index = s.index.tz_convert(KST).tz_localize(None)
                out[key] = s
    except Exception:
        pass
    try:
        out["us10y"] = _cnbc_10y(label)
    except Exception:
        pass
    res = {}
    for key, s in out.items():
        s = s[(s.index >= start) & (s.index <= end)]
        if len(s):
            res[key] = break_gaps(s) if key in SESSION_MARKETS else break_gaps(s, pd.Timedelta(hours=3))  # 24시간 상품은 주말·휴장만
    return res


def daily(series: pd.Series, days: int, now: datetime | None = None) -> pd.Series:
    """일봉 시계열의 최근 days일 (장중 시각이 붙은 마지막 점은 그날 날짜로)."""
    now = pd.Timestamp(now) if now is not None else pd.Timestamp.now()
    s = series.copy()
    s.index = pd.DatetimeIndex(s.index).normalize()
    s = s[~s.index.duplicated(keep="last")]
    return s[s.index >= now.normalize() - pd.Timedelta(days=days)]


def pin_close(series: dict, snaps: dict, now=None) -> dict:
    """장이 끝난 지수는 공식 종가를 마감 시각에 마지막 점으로 붙인다.
    니케이·가권은 막판 동시호가 체결가가 Yahoo 분봉에 없어 선이 마감 5분 전에서 끊기고 끝 값이 카드(공식 종가)와 달랐음.
    항셍처럼 동시호가 체결까지 분봉에 있으면(마지막 봉 ≥ 마감 시각) 그대로 둔다.
    마감 시각이 아직 안 지났으면 붙이지 않는다: 일봉 기반 스냅샷은 장중에도 '오늘 15:30 종가'로 표시돼,
    점심 휴장 중 11:30 가격이 15:30까지 직선으로 이어졌음."""
    now = pd.Timestamp(now) if now is not None else pd.Timestamp.now()
    out = dict(series)
    for key in ("nikkei", "twii", "hsi"):
        s, snap = out.get(key), snaps.get(key)
        if s is None or s.dropna().empty or not snap or snap.get("asof_kind") != "close":
            continue
        t = pd.Timestamp(snap["asof"])
        last = s.dropna().index[-1]
        if t.normalize() == last.normalize() and last < t <= now:
            out[key] = pd.concat([s, pd.Series([float(snap["last"])], index=[t])])
    return out
