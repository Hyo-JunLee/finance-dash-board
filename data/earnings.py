"""미국 대형주 실적 발표 일정 (Yahoo — yfinance 종목별 실적 날짜).

- 지난 날짜: 실제 EPS·서프라이즈(%) / 앞으로의 날짜: 예상 EPS·발표 시점(장 전·장 후)
- 대상: 히트맵 대형주 + TSM (종목별로 물어야 해서 감시 목록만)
- 2026-12-22: Nasdaq 실적 캘린더(api.nasdaq.com)가 12/18부터 프로그램 요청을 끊어(봇 차단, 우회 안 함) Yahoo로 교체.
  Nasdaq은 전체 기업이라 감시 밖 시총 1,000억 달러 이상도 잡았지만 Yahoo는 종목별이라 감시 목록만 됨
- 시점: Yahoo 발표 시각(뉴욕) 09:30 전 = 장 전, 16:00 이후 = 장 후, 그 밖(시각 미정 등) = 미정
- 종목당 약 2초(79종목 ≈ 1~2분)라 화면에서 받지 않는다: 알림 작업(alerts.py, 10분마다)이 6시간마다 refresh()로
  .cache/earnings_dates.json에 받아 두고 화면은 그 파일만 읽음 (파일이 아예 없을 때만 화면에서 직접 받음)
"""
import json
import time
from datetime import date, timedelta

import pandas as pd
import streamlit as st

import config
from data.global_markets import KR_NAMES, STOCK_SECTOR

CACHE = config.CACHE_DIR / "earnings_dates.json"
REFRESH_HOURS = 6

WATCH = sorted(set(STOCK_SECTOR) | {"TSM"})
# 한국 시간으로 대략 언제 결과를 보게 되는지 (미국 날짜 기준)
KST_HINT = {"장 전": "그날 밤 21~22시", "장 후": "다음 날 아침 6~7시"}


def _timing(t: pd.Timestamp) -> str:
    hm = t.hour * 60 + t.minute
    if hm == 0:
        return "미정"  # 시각 없이 날짜만 있는 경우
    return "장 전" if hm < 9 * 60 + 30 else "장 후" if hm >= 16 * 60 else "미정"


def rows_from_dates(ticker: str, dates: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    """yfinance get_earnings_dates 결과(인덱스 = 발표 시각) → start~end(미국 날짜) 표 행."""
    if dates is None or dates.empty:
        return pd.DataFrame()
    out = []
    for t, r in dates.iterrows():
        t = pd.Timestamp(t)
        t = t.tz_convert("America/New_York") if t.tzinfo else t
        if not start <= t.date() <= end:
            continue
        num = lambda c: float(r[c]) if c in r and pd.notna(r[c]) else float("nan")
        out.append({"날짜": pd.Timestamp(t.date()), "시점": _timing(t), "티커": ticker,
                    "종목": KR_NAMES.get(ticker, ticker), "예상 EPS": num("EPS Estimate"),
                    "실제 EPS": num("Reported EPS"), "서프라이즈(%)": num("Surprise(%)")})
    return pd.DataFrame(out)


def _to_records(d: pd.DataFrame) -> list[dict]:
    val = lambda r, c: float(r[c]) if c in r and pd.notna(r[c]) else None
    return [{"t": pd.Timestamp(t).isoformat(), "est": val(r, "EPS Estimate"), "rep": val(r, "Reported EPS"),
             "sur": val(r, "Surprise(%)")} for t, r in d.iterrows()]


def _from_records(recs: list[dict]) -> pd.DataFrame:
    if not recs:
        return pd.DataFrame()
    # 서머타임 전후로 -05:00·-04:00이 섞여 있어 UTC로 읽고 뉴욕 시간으로 되돌림
    idx = pd.DatetimeIndex(pd.to_datetime([x["t"] for x in recs], utc=True)).tz_convert("America/New_York")
    return pd.DataFrame({"EPS Estimate": [x["est"] for x in recs], "Reported EPS": [x["rep"] for x in recs],
                         "Surprise(%)": [x["sur"] for x in recs]}, index=idx)


def load_cache(path=None) -> dict:
    try:
        return json.loads((path or CACHE).read_text())
    except (FileNotFoundError, ValueError):
        return {}


def refresh(force: bool = False, path=None, fetch=None) -> bool:
    """감시 종목 실적 날짜를 받아 파일에 저장 (REFRESH_HOURS 안에 받았으면 건너뜀). 실패한 종목은 직전 값 유지."""
    from concurrent.futures import ThreadPoolExecutor
    path = path or CACHE
    old = load_cache(path)
    if not force and time.time() - old.get("updated", 0) < REFRESH_HOURS * 3600:
        return False
    fetch = fetch or _fetch

    def one(t):
        try:
            return t, _to_records(fetch(t))
        except Exception:
            return t, None
    with ThreadPoolExecutor(max_workers=6) as ex:
        got = dict(ex.map(one, WATCH))
    tickers = {**old.get("tickers", {}), **{t: r for t, r in got.items() if r}}
    failed = sorted(t for t, r in got.items() if not r)
    path.write_text(json.dumps({"updated": time.time(), "tickers": tickers, "failed": failed}, ensure_ascii=False))
    return True


def _fetch(ticker: str) -> pd.DataFrame:
    import yfinance as yf
    d = yf.Ticker(ticker).get_earnings_dates(limit=8)
    if d is None or d.empty:  # 빈 응답은 캐시에 오래 남기지 않도록 예외로 (다음 조회 때 다시 시도)
        raise ValueError(f"{ticker} 실적 날짜 빈 응답")
    return d


@st.cache_data(ttl=30 * 60, show_spinner=False)
def upcoming(today: date, back: int = 4, ahead: int = 9) -> pd.DataFrame:
    """미국 날짜 기준 최근 back일 ~ 앞으로 ahead일 대형주 실적. 날짜·시점 순."""
    from concurrent.futures import ThreadPoolExecutor
    start, end = today - timedelta(days=back), today + timedelta(days=ahead)

    saved = load_cache().get("tickers") or {}
    if saved:  # 평소: 알림 작업이 받아 둔 파일만 읽음 (빠름)
        frames = [rows_from_dates(t, _from_records(saved.get(t, [])), start, end) for t in WATCH]
    else:  # 파일이 아직 없을 때만 직접 (1분 안팎)
        def one(t):
            try:
                return rows_from_dates(t, _fetch(t), start, end)
            except Exception:
                return None
        with ThreadPoolExecutor(max_workers=8) as ex:
            frames = list(ex.map(one, WATCH))
        if sum(f is not None for f in frames) < len(WATCH) // 2:  # 절반 넘게 실패면 예외 → 빈 결과가 30분 캐시에 남지 않게
            raise RuntimeError("실적 일정을 대부분 받지 못함")
    frames = [f for f in frames if f is not None and len(f)]
    if not frames:
        return pd.DataFrame(columns=["날짜", "시점", "티커", "종목", "시총($bn)", "예상 EPS", "실제 EPS", "서프라이즈(%)"])
    df = pd.concat(frames, ignore_index=True)
    try:  # 시가총액: 같은 페이지 위쪽 히트맵이 이미 계산한 값 (시세표 전체를 다시 받지 않게)
        from data.global_markets import heatmap_data
        caps = heatmap_data("1일").set_index("종목")["시가총액"] / 1e9
        df["시총($bn)"] = df["티커"].map(caps)
    except Exception:
        df["시총($bn)"] = float("nan")
    order = {"장 전": 0, "미정": 1, "장 후": 2}
    return df.sort_values(["날짜", "시점"], key=lambda c: c.map(order) if c.name == "시점" else c).reset_index(drop=True)
