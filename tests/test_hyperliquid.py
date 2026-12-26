"""24시간 시세(하이퍼리퀴드): 직전 마감 시각과 주말 모드."""
import pandas as pd

from data.hyperliquid import is_weekend, last_close


def _kst(t):
    return pd.Timestamp(t, tz="Asia/Seoul")


OPEN = lambda d: True  # noqa: E731  한국 휴장일 없음 (네트워크 없이)


def test_last_close_on_saturday():
    now = _kst("2026-11-21 10:00")                                  # 토요일 오전
    assert last_close("us", now, OPEN) == pd.Timestamp("2026-11-21 06:00")   # 금 16:00 ET
    assert last_close("kr", now, OPEN) == pd.Timestamp("2026-11-20 15:30")   # 금 15:30 KST
    assert last_close("fut", now, OPEN) == pd.Timestamp("2026-11-21 07:00")  # 금 17:00 ET


def test_last_close_early_close_after_thanksgiving():
    now = _kst("2026-11-28 10:00")                                  # 11/27(금) 추수감사절 다음 날 조기 폐장
    assert last_close("us", now, OPEN) == pd.Timestamp("2026-11-28 03:00")   # 13:00 ET
    assert last_close("fut", now, OPEN) == pd.Timestamp("2026-11-28 03:15")  # 13:15 ET


def test_last_close_skips_christmas():
    now = _kst("2026-12-26 10:00")                                  # 12/25 미국·한국 휴장, 12/24 미국 조기 폐장
    kr_open = lambda d: str(d) != "2026-12-25"  # noqa: E731
    assert last_close("us", now, kr_open) == pd.Timestamp("2026-12-25 03:00")   # 12/24 13:00 ET
    assert last_close("fut", now, kr_open) == pd.Timestamp("2026-12-25 03:15")
    assert last_close("kr", now, kr_open) == pd.Timestamp("2026-12-24 15:30")


def test_last_close_weekday_before_close_uses_previous_day():
    assert last_close("kr", _kst("2026-11-30 10:00"), OPEN) == pd.Timestamp("2026-11-27 15:30")  # 월 오전 → 금요일


def test_weekend_mode():
    assert is_weekend(_kst("2026-11-28 07:00")) and is_weekend(_kst("2026-11-29 23:00"))
    assert is_weekend(_kst("2026-11-30 08:59")) and not is_weekend(_kst("2026-11-30 09:00"))
    assert not is_weekend(_kst("2026-11-28 05:59")) and not is_weekend(_kst("2026-11-27 16:00"))
