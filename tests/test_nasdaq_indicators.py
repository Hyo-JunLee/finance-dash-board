from datetime import date

from data import econ_calendar as ec


def test_nth_business_day_skips_weekends_and_holidays():
    assert ec.nth_business_day(2026, 12, 1) == date(2026, 12, 1)   # 화
    assert ec.nth_business_day(2026, 12, 3) == date(2026, 12, 3)
    assert ec.nth_business_day(2027, 1, 1) == date(2027, 1, 4)     # 1/1 공휴일(금) → 1/4(월)
    assert ec.nth_business_day(2026, 11, 1) == date(2026, 11, 2)   # 11/1 일요일


def test_ism_row_uses_latest_release_with_actual(monkeypatch):
    events = {(date(2026, 12, 3), "ISM Non-Manufacturing PMI"):
              {"actual": 55.8, "consensus": 54.6, "previous": 54.5, "time": "10:00"}}
    monkeypatch.setattr(ec, "find_event", lambda d, n, near: events.get((d, n)))
    row = ec._nasdaq_row(ec.NASDAQ_INDICATORS[1], today=date(2026, 12, 4))
    assert row["최신"] == "55.8" and row["예상"] == "54.6" and row["이전"] == "54.5"
    assert row["서프라이즈"] == "▲ 상회 +1.2" and row["기준"] == "26년 11월"
    assert row["_next"] == date(2027, 1, 6)                         # 1월 3번째 영업일 (1/1 공휴일)
    assert row["발표"].strftime("%m/%d %H:%M") == "12/04 00:00"      # 10:00 ET = 다음 날 00:00 KST


def test_ism_row_before_release_falls_back_to_previous_month(monkeypatch):
    events = {(date(2026, 11, 2), "ISM Manufacturing PMI"):
              {"actual": 55.5, "consensus": 55.0, "previous": 54.0, "time": "10:00"},
              (date(2026, 12, 1), "ISM Manufacturing PMI"):
              {"actual": None, "consensus": 55.0, "previous": 55.5, "time": "10:00"}}
    monkeypatch.setattr(ec, "find_event", lambda d, n, near: events.get((d, n)))
    row = ec._nasdaq_row(ec.NASDAQ_INDICATORS[0], today=date(2026, 12, 1))
    assert row["최신"] == "55.5" and row["기준"] == "26년 10월"
