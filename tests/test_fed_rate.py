"""연준 기준금리 결정: 성명서 문장 → 상단, Nasdaq 빈 칸 채우기."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from data import fed_rate

NY = ZoneInfo("America/New_York")
HOLD = ["The Committee decided to maintain the target range for the federal funds rate at 3-3/4 to 4 percent, in "
        "support of the Federal Reserve's dual mandate. In considering the extent and timing of additional adjustments..."]
HIKE = ["Recent indicators suggest... The Committee decided to raise the target range for the federal funds rate by "
        "1/4 percentage point to 4 to 4-1/4 percent. The Committee will continue reducing its holdings."]


def test_target_range():
    assert fed_rate.target_range(HOLD) == (3.75, 4.0)
    assert fed_rate.target_range(HIKE) == (4.0, 4.25)  # '1/4 percentage point'가 아니라 새 범위
    assert fed_rate.target_range(["Voting against was Beth M. Hammack, who preferred to raise the target range for "
                                 "the federal funds rate by 1/4 percentage point at this meeting."]) is None
    assert fed_rate._num("3-1/2") == 3.5 and fed_rate._num("1/4") == 0.25


def test_fill_rows(monkeypatch, tmp_path):
    monkeypatch.setattr(fed_rate, "STORE", tmp_path / "s.json")
    day = date(2026, 12, 9)
    rows = lambda: [{"eventName": "Fed Interest Rate Decision", "gmt": "14:00", "actual": " ", "consensus": "4.25%"},  # noqa: E731
                    {"eventName": "FOMC Statement", "gmt": "14:00", "actual": "&nbsp;"}]
    before = fed_rate.fill_nasdaq_rows(day, rows(), datetime(2026, 12, 9, 13, 59, tzinfo=NY), fetch=lambda d: {"paras": HIKE})
    assert before[0]["actual"].strip() == ""  # 발표 전엔 조회 안 함
    none = fed_rate.fill_nasdaq_rows(day, rows(), datetime(2026, 12, 9, 14, 0, 30, tzinfo=NY), fetch=lambda d: None)
    assert none[0]["actual"].strip() == ""  # 아직 페이지 없음
    monkeypatch.setattr(fed_rate.time, "time", lambda: 10 ** 10)  # 1분 간격 제한 통과
    got = fed_rate.fill_nasdaq_rows(day, rows(), datetime(2026, 12, 9, 14, 1, tzinfo=NY), fetch=lambda d: {"paras": HIKE})
    assert (got[0]["actual"], got[0]["range"], got[0]["source"]) == ("4.25%", (4.0, 4.25), "연준")
    assert "source" not in got[1]


def test_flash_line():
    from data.release_flash import line
    r = {"eventName": "Fed Interest Rate Decision", "actual": "4.25%", "consensus": "4.25%", "previous": "4.00%",
         "range": (4.0, 4.25), "source": "연준"}
    assert line("x", r) == "• 연준 기준금리 4.00% ~ 4.25% (25bp 인상) (예상 4.00% ~ 4.25%) = 부합 [연준]"
    hold = {"eventName": "Fed Interest Rate Decision", "actual": "4.00%", "consensus": "4.25%", "previous": "4.00%"}
    assert line("x", hold) == "• 연준 기준금리 3.75% ~ 4.00% (동결) (예상 4.00% ~ 4.25%) ▼하회"  # Nasdaq 값: 범위 = 상단 − 0.25
    cut = {**hold, "actual": "3.50%", "consensus": ""}
    assert line("x", cut) == "• 연준 기준금리 3.25% ~ 3.50% (50bp 인하)"
