"""Nasdaq 'gmt'(UTC−5 고정) → 뉴욕 현지 시각: 서머타임 기간엔 1시간 더함, 겨울엔 그대로."""
from datetime import date

from data import consensus as c


def _rows(monkeypatch, gmt):
    monkeypatch.setattr(c, "_fetch_day_nasdaq_raw", lambda d: [{"gmt": gmt, "eventName": "CPI", "actual": "0.3%"},
                                                               {"gmt": "All Day", "eventName": "Holiday"}])


def test_summer_shifted(monkeypatch):
    _rows(monkeypatch, "07:30")
    rows = c._fetch_day_nasdaq(date(2026, 8, 12))
    assert rows[0]["gmt"] == "08:30" and rows[1]["gmt"] == "All Day"
    assert str(c.release_time_kst(date(2026, 8, 12), rows[0]["gmt"])) == "2026-08-12 21:30:00"


def test_winter_unchanged(monkeypatch):
    _rows(monkeypatch, "08:30")
    assert c._fetch_day_nasdaq(date(2026, 12, 10))[0]["gmt"] == "08:30"


def test_dst_boundaries(monkeypatch):
    _rows(monkeypatch, "13:00")
    assert c._fetch_day_nasdaq(date(2027, 3, 17))[0]["gmt"] == "14:00"   # 3/14 서머타임 시작 뒤 FOMC
    assert c._fetch_day_nasdaq(date(2026, 11, 2))[0]["gmt"] == "13:00"   # 11/1 서머타임 끝난 뒤
