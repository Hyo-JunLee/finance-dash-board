"""CNBC 실시간 금리를 미국 날짜로 비교: 장 마감 뒤 마지막 체결(한국 다음 날 새벽)이 같은 날 종가 뒤에 붙지 않게."""
import pandas as pd

from data import macro, rates


def _curve():
    return pd.DataFrame({"2 Yr": [4.86, 4.85]}, index=pd.to_datetime(["2026-12-23", "2026-12-24"]))


def test_after_close_tick_not_appended(monkeypatch):
    monkeypatch.setattr(rates, "get_treasury_curve", lambda start: _curve())
    # 12/24 14:29 ET 마지막 체결 = 한국 12/25 04:29 → 12/24 종가가 이미 있으니 붙이지 않음
    monkeypatch.setattr(rates, "get_cnbc_quotes", lambda: {"US2Y": (4.855, pd.Timestamp("2026-12-25 04:29"))})
    s = rates.get_yield_series("2Y", pd.Timestamp("2026-12-01").date())
    assert list(s.values) == [4.86, 4.85]


def test_next_session_tick_appended(monkeypatch):
    monkeypatch.setattr(rates, "get_treasury_curve", lambda start: _curve())
    # 12/28 10:00 ET (한국 12/29 00:00) 장중 → 붙음
    monkeypatch.setattr(rates, "get_cnbc_quotes", lambda: {"US2Y": (4.9, pd.Timestamp("2026-12-29 00:00"))})
    s = rates.get_yield_series("2Y", pd.Timestamp("2026-12-01").date())
    assert s.iloc[-1] == 4.9 and s.index[-1] == pd.Timestamp("2026-12-29 00:00")


def test_append_live_uses_us_date():
    s = pd.Series([2.17], index=pd.to_datetime(["2026-12-24"]))
    assert len(macro._append_live(s, 2.18, pd.Timestamp("2026-12-25 04:30"))) == 1
    assert len(macro._append_live(s, 2.18, pd.Timestamp("2026-12-29 00:30"))) == 2


def test_us_daily_groups_live_by_us_date():
    s = pd.Series([4.85, 4.9], index=[pd.Timestamp("2026-12-24"), pd.Timestamp("2026-12-29 03:00")])  # 12/28 13:00 ET
    assert list(macro.us_daily(s).index) == list(pd.to_datetime(["2026-12-24", "2026-12-28"]))
