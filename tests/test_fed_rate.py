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


def test_with_statement_appends_until_fred_catches_up():
    import pandas as pd
    from datetime import date, datetime
    from data.fed_rate import NY, with_statement
    idx = pd.date_range("2026-12-07", "2026-12-09")
    up, lo = pd.Series(4.0, index=idx), pd.Series(3.75, index=idx)
    latest = {"date": date(2026, 12, 9), "lo": 4.0, "hi": 4.25}
    now = datetime(2026, 12, 10, 1, 0, tzinfo=NY)
    u, l, src = with_statement(up, lo, now=now, latest=latest)
    assert u.iloc[-1] == 4.25 and l.iloc[-1] == 4.0 and u.index[-1] == pd.Timestamp("2026-12-10")
    assert "성명서" in src
    # 결정 당일 밤(아직 적용일 전)에도 새 범위를 보여 줌
    u, _, _ = with_statement(up, lo, now=datetime(2026, 12, 9, 15, 0, tzinfo=NY), latest=latest)
    assert u.iloc[-1] == 4.25
    # FRED가 적용일을 반영하면 FRED 그대로
    up2 = pd.concat([up, pd.Series([4.25], index=[pd.Timestamp("2026-12-10")])])
    lo2 = pd.concat([lo, pd.Series([4.0], index=[pd.Timestamp("2026-12-10")])])
    u, _, src = with_statement(up2, lo2, now=now, latest=latest)
    assert src == "FRED" and len(u) == 4
    # 성명서를 못 읽으면 FRED
    assert with_statement(up, lo, now=now, latest={})[2] == "FRED"
