import pandas as pd

from data import global_markets as gm

IDX = pd.date_range("2026-11-30 04:00", periods=3, freq="5min", tz="America/New_York")


def _frame(ts, fail=()):
    return pd.concat({"Close": pd.DataFrame({t: [float("nan")] * 3 if t in fail else [1.0, 2.0, 3.0] for t in ts},
                                            index=IDX)}, axis=1)


def test_missing_retried_sequentially(monkeypatch):
    calls = []

    def fake(ts, threads, **kw):
        calls.append((tuple(ts), threads))
        return _frame(ts, fail={"B"} if threads else ())
    monkeypatch.setattr(gm.yf, "download", fake)
    gm._LAST_GOOD.clear()
    df = gm._download_filled(["A", "B"], period="5d")
    assert calls == [(("A", "B"), True), (("B",), False)]
    assert df["B"].iloc[-1] == 3.0


def test_falls_back_to_last_good(monkeypatch):
    gm._LAST_GOOD.clear()
    monkeypatch.setattr(gm.yf, "download", lambda ts, threads, **kw: _frame(ts))
    gm._download_filled(["A", "B"], period="5d")
    monkeypatch.setattr(gm.yf, "download", lambda ts, threads, **kw: _frame(ts, fail={"B"}))
    df = gm._download_filled(["A", "B"], period="5d")
    assert df["B"].iloc[-1] == 3.0 and df["A"].notna().all()
