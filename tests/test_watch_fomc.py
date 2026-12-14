from datetime import date

from summarize import drop_stale_fomc

MEETINGS = [date(2026, 12, 9), date(2027, 1, 27)]
WATCH = ["12월 FOMC(목 04:00)", "미국 11월 CPI(목 22:30)", "BOJ 회의(금)"]


def test_drops_past_fomc():
    assert drop_stale_fomc(WATCH, date(2026, 12, 14), MEETINGS) == WATCH[1:]


def test_keeps_upcoming_fomc():
    assert drop_stale_fomc(WATCH, date(2026, 12, 3), MEETINGS) == WATCH        # 결정 6일 전
    assert drop_stale_fomc(WATCH, date(2026, 12, 10), MEETINGS) == WATCH       # 한국 발표 당일(결정일 다음 날)


def test_no_fomc_untouched():
    assert drop_stale_fomc(["BOJ 회의(금)"], date(2026, 12, 14), []) == ["BOJ 회의(금)"]
