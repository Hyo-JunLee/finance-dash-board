import pandas as pd

from ui import period_change

IDX = [pd.Timestamp(d) for d in ("2026-11-13", "2026-12-04", "2026-12-07", "2026-12-11")] + [pd.Timestamp("2026-12-14 13:47")]
SNAP = {"chg": 2.0, "pct": 2.0, "last": 102.0, "series": pd.Series([80.0, 95.0, 96.0, 100.0, 102.0], index=IDX)}


def test_one_day_is_unchanged():
    assert period_change(SNAP, 1) == (2.0, 2.0, "")


def test_week_vs_close_seven_days_before():
    c, p, tag = period_change(SNAP, 7)  # 12/07 13:47 이전 마지막 종가 = 12/07(96)
    assert c == 6.0 and abs(p - 6.25) < 1e-9 and tag == " · 1주"


def test_month_and_fallback_when_history_short():
    c, p, _ = period_change(SNAP, 30)                                   # 11/13(80) 대비
    assert c == 22.0 and abs(p - 27.5) < 1e-9
    assert period_change(SNAP, 365) == (2.0, 2.0, "")                  # 1년 이력 없음 → 전일 대비
