"""아시아 세션 탭: 보여줄 거래일·가로축 구간·휴장 구간 끊기, 아시아 지수 일봉 빈 날 채우기."""
from datetime import datetime

import pandas as pd

from data import asia, market


def test_asia_day_before_open_and_weekend():
    assert asia.asia_day(datetime(2026, 12, 2, 10, 0)) == pd.Timestamp("2026-12-02")
    assert asia.asia_day(datetime(2026, 12, 2, 8, 59)) == pd.Timestamp("2026-12-01")   # 개장 전 → 어제
    assert asia.asia_day(datetime(2026, 11, 30, 8, 0)) == pd.Timestamp("2026-11-27")   # 월요일 개장 전 → 금요일
    assert asia.asia_day(datetime(2026, 11, 29, 15, 0)) == pd.Timestamp("2026-11-27")  # 일요일


def test_window_1d_and_1w():
    now = datetime(2026, 12, 2, 10, 0)
    assert asia.window("1일", now) == (pd.Timestamp("2026-12-02 09:00"), pd.Timestamp("2026-12-02 17:10"))
    # 1주 = 평일 5거래일 (주말 건너뜀): 11/26(목) 09:00 ~ 12/02(수) 17:10
    assert asia.window("1주", now) == (pd.Timestamp("2026-11-26 09:00"), pd.Timestamp("2026-12-02 17:10"))


def test_break_gaps_inserts_nan_at_lunch():
    idx = pd.to_datetime(["2026-12-02 11:20", "2026-12-02 11:25", "2026-12-02 12:30", "2026-12-02 12:35"])
    s = asia.break_gaps(pd.Series([1.0, 2.0, 3.0, 4.0], index=idx))
    assert len(s) == 5 and s.isna().sum() == 1
    assert s.index[s.isna()][0] < pd.Timestamp("2026-12-02 12:30")   # 점심 휴장 직전에 끊김
    assert asia.break_gaps(pd.Series([1.0, 2.0], index=idx[:2])).isna().sum() == 0


def test_fill_daily_gaps_adds_missing_past_day(monkeypatch):
    daily = pd.Series([100.0, 101.0], index=pd.to_datetime(["2026-11-27", "2026-11-30"]))
    recent = pd.Series([101.0, 102.5, 103.0], index=pd.to_datetime(["2026-11-30", "2026-12-01", "2099-01-01"]))
    monkeypatch.setattr(market, "_recent_closes", lambda sym: recent)
    out = market.fill_daily_gaps(daily, "^N225")
    assert out.loc["2026-12-01"] == 102.5            # 일봉에 빠진 12/01을 분봉 종가로
    assert pd.Timestamp("2099-01-01") not in out.index  # 오늘 이후(장중)는 더하지 않음
    assert out.loc["2026-11-30"] == 101.0            # 있는 날은 그대로


def test_asia_items_not_in_alert_list():
    # 이례적 변동 알림·일별 수집은 SUMMARY_ITEMS만 돎 → 아시아 탭 전용 항목은 섞이지 않음
    assert not set(market.ASIA_ITEMS) & set(market.SUMMARY_ITEMS)
    assert all(k in market.ALL_ITEMS for k in asia.ORDER)


def test_pin_close_adds_official_close():
    import pandas as pd
    from data.asia import pin_close
    idx = pd.to_datetime(["2026-12-10 15:20", "2026-12-10 15:25"])
    s = pd.Series([59800.0, 59830.19], index=idx)
    snap = {"last": 59814.04, "asof": pd.Timestamp("2026-12-10 15:30"), "asof_kind": "close"}
    out = pin_close({"nikkei": s}, {"nikkei": snap})["nikkei"]
    assert out.index[-1] == pd.Timestamp("2026-12-10 15:30") and out.iloc[-1] == 59814.04
    # 장중(live)이거나 이미 마감 시각 이후 봉이 있으면 그대로
    assert len(pin_close({"nikkei": s}, {"nikkei": {**snap, "asof_kind": "live"}})["nikkei"]) == 2
    hsi = pd.Series([1.0], index=pd.to_datetime(["2026-12-10 17:08"]))
    snap_h = {"last": 2.0, "asof": pd.Timestamp("2026-12-10 17:00"), "asof_kind": "close"}
    assert len(pin_close({"hsi": hsi}, {"hsi": snap_h})["hsi"]) == 1


def test_pin_close_skips_before_close_time():
    """점심 휴장 등 마감 전에는 '오늘 15:30 종가' 스냅샷이 있어도 마감 시각 점을 붙이지 않는다."""
    s = pd.Series([100.0, 101.0], index=pd.to_datetime(["2026-12-11 11:25", "2026-12-11 11:30"]))
    snap = {"asof": pd.Timestamp("2026-12-11 15:30"), "asof_kind": "close", "last": 101.0}
    out = asia.pin_close({"nikkei": s}, {"nikkei": snap}, now="2026-12-11 12:30")
    assert out["nikkei"].index[-1] == pd.Timestamp("2026-12-11 11:30")
    out = asia.pin_close({"nikkei": s}, {"nikkei": snap}, now="2026-12-11 15:40")
    assert out["nikkei"].index[-1] == pd.Timestamp("2026-12-11 15:30")


def test_before_close_lunch_break():
    """니케이 점심 휴장 중(마지막 체결 11:30, 지금 12:30 JST)은 마감 전, 15:40이면 마감 후."""
    ts = pd.Timestamp("2026-12-11 11:30", tz="Asia/Tokyo")
    assert market._before_close("^N225", ts, now=pd.Timestamp("2026-12-11 12:30", tz="Asia/Tokyo"))
    assert not market._before_close("^N225", ts, now=pd.Timestamp("2026-12-11 15:40", tz="Asia/Tokyo"))
    assert not market._before_close("^N225", ts, now=pd.Timestamp("2026-12-12 10:00", tz="Asia/Tokyo"))
    assert not market._before_close("KRW=X", ts)
