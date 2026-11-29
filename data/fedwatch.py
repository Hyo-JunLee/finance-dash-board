"""FOMC 회의별 금리 변경 확률 (CME FedWatch와 같은 방식, 30일 연방기금금리 선물로 직접 계산).

- 월물 가격 P → 그 달 평균 실효금리 기대 R = 100 − P (Yahoo ZQ{월코드}{연도}.CBT, 지연 시세)
- 회의가 있는 달: R = (회의 전 금리 S × 회의일까지 일수 + 회의 후 금리 E × 나머지 일수) / 그 달 일수
  · S = 직전 달에 회의가 없으면 직전 달 R, 있으면 직전 회의의 E
  · E = 다음 달에 회의가 없으면 다음 달 R, 있으면 위 식을 E로 풀어 계산
- 회의 변화 = E − S → 25bp 단위로 나눠 확률 (예: +16bp = 인상 25bp 64% · 동결 36%)
- CME 내부 데이터(실효금리 등)와 미세하게 달라 소수점 차이는 날 수 있음. 먼 월물은 거래가 적어 덜 정확
"""
import calendar
from datetime import date

import pandas as pd
import streamlit as st
import yfinance as yf

MONTH_CODES = "FGHJKMNQUVXZ"
STEP = 0.25


def _symbol(y: int, m: int) -> str:
    return f"ZQ{MONTH_CODES[m - 1]}{y % 100:02d}.CBT"


def _months(today: date, n: int) -> list[tuple[int, int]]:
    return [(today.year + (today.month - 1 + k) // 12, (today.month - 1 + k) % 12 + 1) for k in range(n)]


@st.cache_data(ttl=600, show_spinner=False)
def futures_rates(today: date, n: int = 10) -> dict[tuple[int, int], float]:
    """{(연, 월): 시장이 반영한 그 달 평균 실효금리 %} — 이번 달부터 n개월."""
    months = _months(today, n)
    syms = {_symbol(y, m): (y, m) for y, m in months}
    df = yf.download(list(syms), period="10d", progress=False, auto_adjust=False)["Close"]
    if isinstance(df, pd.Series):
        df = df.to_frame(next(iter(syms)))
    out = {}
    for sym, ym in syms.items():
        if sym in df and df[sym].dropna().size:
            out[ym] = 100 - float(df[sym].dropna().iloc[-1])
    if not out:
        raise RuntimeError("Yahoo 연방기금금리 선물 빈 응답")
    return out


def split(move_bp: float) -> dict[str, float]:
    """회의 변화(bp) → {변화 크기(bp): 확률}. 예: +16 → {0: 0.36, 25: 0.64}, +40 → {25: 0.4, 50: 0.6}."""
    steps = abs(move_bp) / (STEP * 100)
    k = int(steps)
    frac = steps - k
    sign = 1 if move_bp >= 0 else -1
    out = {sign * k * 25: 1 - frac}
    if frac > 1e-9:
        out[sign * (k + 1) * 25] = frac
    return {key: v for key, v in out.items() if v > 1e-9}


def meeting_probs(rates: dict, meetings: list[date], today: date) -> list[dict]:
    """회의별 [{날짜, 전, 후, 변화bp, 누적bp, 인하·동결·인상 확률, 분포}]. 선물 가격이 있는 달의 회의만."""
    meet_month = {(d.year, d.month): d for d in meetings if d >= today}
    months = sorted(rates)
    if not months:
        return []
    start_rate = rates[months[0]]
    s, out = None, []
    for ym in months:
        if ym not in meet_month:
            continue
        d = meet_month[ym]
        prev = (ym[0] - (ym[1] == 1), (ym[1] - 2) % 12 + 1)
        nxt = (ym[0] + (ym[1] == 12), ym[1] % 12 + 1)
        if s is None or (prev in rates and prev not in meet_month):
            s = rates.get(prev, start_rate) if prev in rates and prev not in meet_month else (s if s is not None else start_rate)
        n_days = calendar.monthrange(*ym)[1]
        if nxt in rates and nxt not in meet_month:
            e = rates[nxt]
        else:
            e = (rates[ym] * n_days - s * d.day) / (n_days - d.day)
        move = (e - s) * 100
        dist = split(move)
        out.append({"날짜": d, "전": s, "후": e, "변화bp": move, "누적bp": (e - start_rate) * 100,
                    "인하": sum(p for k, p in dist.items() if k < 0), "동결": dist.get(0, 0.0),
                    "인상": sum(p for k, p in dist.items() if k > 0), "분포": dist})
        s = e
    return out


def fedwatch(today: date | None = None) -> list[dict]:
    from data.macro_regime import fomc_meetings
    today = today or date.today()
    return meeting_probs(futures_rates(today), fomc_meetings(), today)


# ── 시장 금리 경로의 변화 (과거 선물 가격으로 그날의 경로를 다시 계산) ─────────
@st.cache_data(ttl=3600, show_spinner=False)
def futures_history(today: date, months_back: int = 3, n: int = 13) -> pd.DataFrame:
    """일별 '그 달 평균 실효금리 기대' (열 = (연, 월), 값 = 100 − 종가). months_back개월 전 달부터 n개월치 월물."""
    y0, m0 = today.year + (today.month - 1 - months_back) // 12, (today.month - 1 - months_back) % 12 + 1
    months = _months(date(y0, m0, 1), n + months_back)
    syms = {_symbol(y, m): (y, m) for y, m in months}
    df = yf.download(list(syms), period=f"{months_back + 1}mo", progress=False, auto_adjust=False)["Close"]
    if isinstance(df, pd.Series):
        df = df.to_frame(next(iter(syms)))
    df = df[[s for s in syms if s in df]].dropna(how="all")
    if df.empty:
        raise RuntimeError("Yahoo 연방기금금리 선물 이력 빈 응답")
    out = 100 - df
    out.columns = [syms[c] for c in out.columns]
    out.index = pd.to_datetime(out.index).tz_localize(None).normalize()
    return out


def rates_on(hist: pd.DataFrame, day: date) -> dict:
    """그날(또는 그 전 마지막 거래일) 기준 {(연, 월): 시장 금리}, 그날이 속한 달부터."""
    rows = hist[hist.index <= pd.Timestamp(day)]
    if rows.empty:
        return {}
    filled = rows.ffill().iloc[-1]
    return {ym: float(v) for ym, v in filled.items() if pd.notna(v) and ym >= (day.year, day.month)}


def path_on(hist: pd.DataFrame, meetings: list[date], day: date) -> dict[date, float]:
    """그날 시장이 반영한 {회의 결정일: 회의 후 금리}."""
    return {r["날짜"]: r["후"] for r in meeting_probs(rates_on(hist, day), meetings, day)}


@st.cache_data(ttl=600, show_spinner=False)
def path_compare(today: date | None = None) -> dict:
    """오늘·1주 전·1개월 전의 회의별 '회의 후 시장 금리' + 고정 회의 3개의 일별 이력.

    {"snap": DataFrame(행 = 오늘 이후 회의, 열 = 오늘/1주 전/1개월 전), "daily": DataFrame(행 = 날짜, 열 = 회의),
     "asof": {열 이름: 실제 기준 거래일}}
    """
    from data.macro_regime import fomc_meetings
    today = today or date.today()
    meetings = fomc_meetings()
    hist = futures_history(today)
    upcoming = [d for d in meetings if d >= today]
    snaps, asof = {}, {}
    for label, day in (("오늘", today), ("1주 전", today - pd.Timedelta(days=7)),
                       ("1개월 전", (pd.Timestamp(today) - pd.DateOffset(months=1)).date())):
        day = day if isinstance(day, date) else day.date()
        p = path_on(hist, meetings, day)
        snaps[label] = {d: p.get(d) for d in upcoming}
        rows = hist[hist.index <= pd.Timestamp(day)]
        asof[label] = rows.index[-1].date() if len(rows) else None
    snap = pd.DataFrame(snaps).dropna(how="all")
    snap = snap[snap["오늘"].notna()]
    # 고정 회의: 다음 회의, 약 3개월 뒤, 약 6개월 뒤 (그 시점에 선물 가격이 있는 것만)
    targets = []
    for k in (0, 90, 180):
        cand = [d for d in snap.index if (d - today).days >= k]
        if cand and cand[0] not in targets:
            targets.append(cand[0])
    daily = {}
    for ts in hist.index:
        day = ts.date()
        p = path_on(hist, meetings, day)
        daily[ts] = {d: p.get(d) for d in targets}
    return {"snap": snap, "daily": pd.DataFrame(daily).T.sort_index(), "asof": asof}
