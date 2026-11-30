"""FOMC 전후 이벤트 스터디: 과거 회의 전후 금리·곡선·텀 프리미엄의 평균 경로와 이번 회의 비교.

- 기준: 회의 결정일 전 영업일(t−1) 종가 = 0, 결정일 t=0 종가부터 반응이 들어감
- 시리즈: 미 2년·10년(재무부 종가), 10Y−2Y, 10년 텀 프리미엄(ACM, 며칠 늦게 공개)
- 결정 구분: 연방기금 목표 상단(FRED DFEDTARU)의 결정일 전후 변화 → 인상/인하/동결
- 2016~2020 회의는 아래 고정 목록, 2021년 이후는 연준 일정 페이지(data/macro_regime.fomc_meetings)
  긴급 회의(2020-03-03, 2020-03-15)는 정례 회의 비교를 흐려 제외
"""
from datetime import date

import numpy as np
import pandas as pd

PAST_MEETINGS = [date.fromisoformat(d) for d in (
    "2016-01-27 2016-03-16 2016-04-27 2016-06-15 2016-07-27 2016-09-21 2016-11-02 2016-12-14 "
    "2017-02-01 2017-03-15 2017-05-03 2017-06-14 2017-07-26 2017-09-20 2017-11-01 2017-12-13 "
    "2018-01-31 2018-03-21 2018-05-02 2018-06-13 2018-08-01 2018-09-26 2018-11-08 2018-12-19 "
    "2019-01-30 2019-03-20 2019-05-01 2019-06-19 2019-07-31 2019-09-18 2019-10-30 2019-12-11 "
    "2020-01-29 2020-04-29 2020-06-10 2020-07-29 2020-09-16 2020-11-05 2020-12-16").split()]
BEFORE, AFTER = 10, 10   # 영업일
SERIES = {"2년": "2 Yr", "10년": "10 Yr", "10Y−2Y": None, "10년 텀 프리미엄": None}


def meetings() -> list[date]:
    from data.macro_regime import fomc_meetings
    try:
        recent = fomc_meetings()
    except Exception:
        recent = []
    return sorted(set(PAST_MEETINGS) | set(recent))


def decision(target_upper: pd.Series, d: date) -> str:
    """결정일 전후 목표 상단 변화로 인상/인하/동결."""
    s = target_upper.dropna()
    before = s[s.index < pd.Timestamp(d)]
    after = s[s.index <= pd.Timestamp(d) + pd.Timedelta(days=3)]
    if before.empty or after.empty:
        return "미정"
    ch = after.iloc[-1] - before.iloc[-1]
    return "인상" if ch > 0.01 else "인하" if ch < -0.01 else "동결"


def series_panel(curve: pd.DataFrame, tp: pd.Series | None) -> pd.DataFrame:
    """이벤트 스터디 대상 일별 시리즈 (%)."""
    df = pd.DataFrame({"2년": curve["2 Yr"], "10년": curve["10 Yr"]})
    df["10Y−2Y"] = df["10년"] - df["2년"]
    if tp is not None:
        df = df.join(tp.rename("10년 텀 프리미엄"), how="left")
    return df.dropna(subset=["2년", "10년"])


def _rel_positions(idx: pd.DatetimeIndex, d: date, before: int, after: int) -> dict[int, int]:
    """상대 영업일 k → 데이터 위치. 결정일(또는 그 다음 거래일) = 0.
    아직 열리지 않은 회의는 남은 영업일 수로 음수 k를 매긴다(오늘이 t−8이면 마지막 값이 k=−8)."""
    t = pd.Timestamp(d)
    pos0 = idx.searchsorted(t)
    if pos0 < len(idx):
        return {k: pos0 + k for k in range(-before, after + 1) if 0 <= pos0 + k < len(idx)}
    out = {}
    for i in range(len(idx) - 1, -1, -1):
        k = -int(np.busday_count(idx[i].date(), d))
        if k < -before:
            break
        if k < 0:
            out.setdefault(k, i)
    return out


def windows(panel: pd.DataFrame, col: str, days: list[date], before: int = BEFORE, after: int = AFTER,
            base_k: int = -1) -> pd.DataFrame:
    """회의별 경로 (bp): 행 = 상대 영업일(−before..+after), 열 = 회의일. 기준일(base_k, 기본 t−1) 종가 = 0.
    데이터가 아직 없는 날(이번 회의의 미래 구간)은 비워 둔다."""
    s = panel[col].dropna()
    out = {}
    for d in days:
        pos = _rel_positions(s.index, d, before, after)
        if base_k not in pos:
            continue
        base = s.iloc[pos[base_k]]
        out[d] = pd.Series({k: (s.iloc[i] - base) * 100 for k, i in pos.items()})
    return pd.DataFrame(out).reindex(range(-before, after + 1))


def summary(paths: pd.DataFrame) -> pd.DataFrame:
    """상대일별 평균·중앙값·25/75% 구간 (bp)."""
    return pd.DataFrame({"평균": paths.mean(axis=1), "중앙값": paths.median(axis=1),
                         "하위25%": paths.quantile(0.25, axis=1), "상위75%": paths.quantile(0.75, axis=1),
                         "회의 수": paths.notna().sum(axis=1)})


def reaction_table(panel: pd.DataFrame, days: list[date], kinds: dict) -> pd.DataFrame:
    """회의별 반응: 결정일(t−1→t0), 1주 뒤(t−1→t+5), 회의 전 2주(t−11→t−1) — 2년·10년·10Y−2Y (bp)."""
    rows = []
    w = {c: windows(panel, c, days) for c in ("2년", "10년", "10Y−2Y")}
    for d in days:
        if d not in w["2년"].columns:
            continue
        r = {"회의": pd.Timestamp(d), "결정": kinds.get(d, "미정")}
        for c, p in w.items():
            col = p[d]
            r[f"{c} 당일"] = col.get(0)
            r[f"{c} +1주"] = col.get(5)
            r[f"{c} 회의 전 2주"] = (col.get(-1) - col.get(-BEFORE)) if pd.notna(col.get(-1)) and pd.notna(col.get(-BEFORE)) else None
        rows.append(r)
    return pd.DataFrame(rows).sort_values("회의", ascending=False)
