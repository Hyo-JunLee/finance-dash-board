import pandas as pd

from data.intraday import session_bounds
from data.kis import _ts
from data.market import session_open


def test_after_midnight_bar_time():
    # 자정 이후 봉은 세션 시작일 + 24시 이후로 표기
    assert _ts("20261203", "300000") == pd.Timestamp("2026-12-04 06:00")
    assert _ts("20261203", "180500") == pd.Timestamp("2026-12-03 18:05")


def test_night_session_bounds_at_close():
    s = pd.Series([1.0, 2.0], index=pd.to_datetime(["2026-12-03 18:00", "2026-12-04 06:00"]))
    assert session_bounds(s, "krnight") == (pd.Timestamp("2026-12-03 18:00"), pd.Timestamp("2026-12-04 06:00"))
    s = pd.Series([1.0, 2.0], index=pd.to_datetime(["2026-12-03 18:00", "2026-12-03 23:30"]))
    assert session_bounds(s, "krnight")[0] == pd.Timestamp("2026-12-03 18:00")


def test_night_session_open():
    assert session_open("k200n", "FUT", pd.Timestamp("2026-12-04 20:00"))      # 금 밤
    assert session_open("k200n", "FUT", pd.Timestamp("2026-12-05 03:00"))      # 토 새벽 (금요일 세션)
    assert not session_open("k200n", "FUT", pd.Timestamp("2026-12-05 20:00"))  # 토 밤
    assert not session_open("k200n", "FUT", pd.Timestamp("2026-12-07 03:00"))  # 월 새벽 (일요일 세션 없음)
    assert not session_open("k200n", "FUT", pd.Timestamp("2026-12-04 10:00"))  # 낮


def test_night_session_falls_back_to_saved(tmp_path, monkeypatch):
    from data import kis
    monkeypatch.setattr(kis, "LAST_FILE", tmp_path / "last.json")
    bars = pd.Series([850.0, 868.85], index=pd.to_datetime(["2026-12-03 18:00", "2026-12-04 06:00"]))
    good = {"price": 868.85, "chg": 9.85, "pct": 1.15, "base": 859.0, "high": 874.75, "low": 838.25, "volume": 1.0, "name": ""}
    monkeypatch.setattr(kis, "night_quote", lambda: good)
    monkeypatch.setattr(kis, "night_intraday", lambda cls="300": bars)
    assert kis.night_session()[0]["price"] == 868.85          # 정상 응답 → 저장
    # 주간 마감 후 초기화 상태 (고가 0, 분봉 없음) → 저장된 직전 세션
    monkeypatch.setattr(kis, "night_quote", lambda: {**good, "price": 813.3, "high": 0.0})
    monkeypatch.setattr(kis, "night_intraday", lambda cls="300": pd.Series(dtype=float))
    q, b = kis.night_session()
    assert q["price"] == 868.85 and b.index[-1] == pd.Timestamp("2026-12-04 06:00")
