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
