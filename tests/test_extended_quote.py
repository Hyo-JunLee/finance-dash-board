import pandas as pd
import pytest

from data.global_markets import extended_quote

NY = "America/New_York"
DAILY = pd.Series([100.0, 110.0], index=pd.to_datetime(["2026-11-19", "2026-11-20"]))


def _bars(*pairs):
    return pd.Series([p for _, p in pairs], index=pd.DatetimeIndex([pd.Timestamp(t, tz=NY) for t, _ in pairs]))


def test_after_hours_vs_same_day_close():
    bars = _bars(("2026-11-20 15:55", 110.0), ("2026-11-20 19:55", 113.3))
    q = extended_quote(bars, DAILY, pd.Timestamp("2026-11-20 20:05", tz=NY))
    assert q["session"] == "애프터마켓" and q["pct"] == pytest.approx(3.0) and q["live"]


def test_pre_market_vs_previous_close():
    bars = _bars(("2026-11-20 19:55", 113.3), ("2026-11-23 08:00", 104.5))
    q = extended_quote(bars, DAILY, pd.Timestamp("2026-11-23 08:03", tz=NY))
    assert q["session"] == "프리마켓" and q["pct"] == pytest.approx(-5.0)


def test_weekend_keeps_last_after_hours_but_not_live():
    bars = _bars(("2026-11-20 19:55", 113.3))
    q = extended_quote(bars, DAILY, pd.Timestamp("2026-11-22 12:00", tz=NY))
    assert q["session"] == "애프터마켓" and not q["live"]


def test_regular_session_bar_returns_none():
    bars = _bars(("2026-11-20 19:55", 113.3), ("2026-11-23 10:30", 111.0))
    assert extended_quote(bars, DAILY, pd.Timestamp("2026-11-23 10:31", tz=NY)) is None


@pytest.mark.parametrize("ts, session", [
    ("2026-11-23 08:50", "프리마켓"), ("2026-11-23 10:00", "정규장"), ("2026-11-23 17:00", "애프터마켓"),
    ("2026-11-23 20:30", "휴장"), ("2026-11-22 08:50", "휴장"),  # 20:00~21:00 정비 · 일요일 낮
    ("2026-11-23 21:00", "야간"), ("2026-11-24 03:59", "야간"), ("2026-11-22 22:00", "야간"),  # 일요일 밤부터
    ("2026-11-20 22:00", "휴장"), ("2026-11-21 02:00", "휴장"),  # 금요일 밤·토요일 새벽은 없음
    ("2026-12-25 05:00", "휴장"), ("2026-12-25 10:00", "휴장"), ("2026-12-25 17:00", "휴장"),  # 성탄절 휴장
    ("2026-12-24 22:00", "휴장"), ("2026-12-25 02:00", "휴장"),  # 휴장일로 넘어가는 야간 세션 없음
    ("2026-12-24 12:59", "정규장"), ("2026-12-24 13:00", "애프터마켓"), ("2026-12-24 17:00", "휴장"),  # 조기 폐장
    ("2026-11-26 22:00", "야간"),  # 추수감사절 밤 → 다음 날(조기 폐장일) 세션
])
def test_market_session_by_clock(ts, session):
    from data.global_markets import market_session
    assert market_session(pd.Timestamp(ts, tz=NY)) == session


def test_night_quote_only_this_session():
    from data.global_markets import night_quote
    daily = pd.Series([100.0], index=[pd.Timestamp("2026-11-20")])
    now = pd.Timestamp("2026-11-22 23:00", tz=NY)  # 일요일 밤
    q = night_quote((101.0, pd.Timestamp("2026-11-22 22:58", tz=NY)), daily, now)
    assert q["session"] == "야간" and abs(q["pct"] - 1.0) < 1e-9 and q["live"]
    assert night_quote((101.0, pd.Timestamp("2026-11-20 19:59", tz=NY)), daily, now) is None  # 금요일 애프터 값
