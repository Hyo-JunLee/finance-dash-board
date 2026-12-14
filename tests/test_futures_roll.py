import pandas as pd

from data import market


def _patch(monkeypatch, last, ts_kst, prev):
    ts = pd.Timestamp(ts_kst, tz="Asia/Seoul").tz_convert("UTC")
    monkeypatch.setattr(market, "get_cnbc_futures_last", lambda: {"ES=F": (last, ts, prev)})


def test_roll_adjust_uses_same_contract(monkeypatch):
    # Yahoo 일봉 = 12월물(7,068.75), CNBC = 3월물 (전일 7,132.50 → 지금 7,171.25)
    s = pd.Series([7053.0, 7068.75, 7171.25],
                  index=[pd.Timestamp("2026-12-10"), pd.Timestamp("2026-12-11"), pd.Timestamp("2026-12-14 13:47")])
    _patch(monkeypatch, 7171.25, "2026-12-14 13:47", 7132.50)
    adj, prev = market._roll_adjust(s, "ES=F")
    assert prev == 7132.50
    assert abs(adj.iloc[-2] - 7132.50) < 1e-6 and adj.iloc[-1] == 7171.25
    assert abs((adj.iloc[-1] / prev - 1) * 100 - 0.543) < 0.01


def test_roll_adjust_same_contract_untouched(monkeypatch):
    s = pd.Series([7068.75, 7100.0], index=[pd.Timestamp("2026-12-11"), pd.Timestamp("2026-12-14 13:47")])
    _patch(monkeypatch, 7100.0, "2026-12-14 13:47", 7070.0)  # 정산가 차이 수준 → 이력은 그대로
    adj, prev = market._roll_adjust(s, "ES=F")
    assert adj.iloc[0] == 7068.75 and prev == 7070.0


def test_roll_adjust_skips_when_last_not_cnbc(monkeypatch):
    s = pd.Series([7068.75, 7100.0], index=[pd.Timestamp("2026-12-11"), pd.Timestamp("2026-12-14 13:40")])
    _patch(monkeypatch, 7171.25, "2026-12-14 13:47", 7132.50)
    adj, prev = market._roll_adjust(s, "ES=F")
    assert prev is None and adj.equals(s)
