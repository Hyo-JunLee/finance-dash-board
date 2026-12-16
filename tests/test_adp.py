"""ADP 민간 고용: 보도자료 제목 파싱, 기준월 확인, Nasdaq 빈 행 채우기."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from data import adp

NY = ZoneInfo("America/New_York")
PAGE = """<a href="/2026-12-02-ADP">ADP National Employment Report: Private-Sector Employment Increased by 76,000 Jobs in November</a>
<a>ADP National Employment Report Preliminary Estimate for November 7, 2026</a>
<a>ADP National Employment Report: Private-Sector Employment Decreased by 32,000 Jobs in September</a>
<a>ADP National Employment Report: Private Employers Shed 3,000 Jobs in August; Annual Pay was Up 4.4%</a>"""


def test_parse_up_down_and_old_format():
    got = adp.parse(PAGE)
    assert got["11"] == "76K" and got["9"] == "-32K" and got["8"] == "-3K"


def _rows():
    return [{"eventName": "ADP Nonfarm Employment Change", "gmt": "08:15", "actual": "&nbsp;", "consensus": "80K",
             "previous": "67K"}]


def test_fill_rows_after_release(tmp_path, monkeypatch):
    monkeypatch.setattr(adp, "STORE", tmp_path / "adp.json")
    rows = adp.fill_nasdaq_rows(date(2026, 12, 2), _rows(), datetime(2026, 12, 2, 8, 16, tzinfo=NY), fetch=lambda: PAGE)
    assert rows[0]["actual"] == "76K" and rows[0]["source"] == "ADP"


def test_no_fill_before_release_or_wrong_month(tmp_path, monkeypatch):
    monkeypatch.setattr(adp, "STORE", tmp_path / "adp.json")
    before = adp.fill_nasdaq_rows(date(2026, 12, 2), _rows(), datetime(2026, 12, 2, 8, 0, tzinfo=NY), fetch=lambda: PAGE)
    assert "source" not in before[0]
    monkeypatch.setattr(adp, "STORE", tmp_path / "adp2.json")
    # 1월 발표인데 페이지가 아직 11월 기사뿐 → 12월 값이 없으니 채우지 않음
    old = adp.fill_nasdaq_rows(date(2027, 1, 6), _rows(), datetime(2027, 1, 6, 8, 16, tzinfo=NY), fetch=lambda: PAGE)
    assert "source" not in old[0]


def test_weekly_parse_and_fill():
    from datetime import date, datetime
    from zoneinfo import ZoneInfo
    from data import adp
    page = ('<div>ROSELAND, N.J. &ndash; December 8, 2026 &ndash; For the four weeks ending November 21, 2026, '
            'U.S. private employers added an average of 9,000 jobs per week, according to the NER Pulse</div>'
            '<div>For the four weeks ending October 31, 2026, U.S. private employers added an average of 23,750 jobs</div>'
            '<div>N.J. – November 24, 2026 – For the four weeks ending November 7, 2026, U.S. private employers lost '
            'an average of 1,250 jobs per week</div>')
    assert adp.parse_weekly(page) == {"2026-12-08": "9.00K", "2026-11-24": "-1.25K"}
    rows = [{"gmt": "08:14", "eventName": "ADP Employment Change Weekly", "actual": "16.50K"},
            {"gmt": "08:15", "eventName": "ADP Employment Change Weekly", "actual": "&nbsp;"},
            {"gmt": "08:30", "eventName": "CPI", "actual": "0.3%"}]
    store = adp.WEEKLY_STORE
    try:
        adp.WEEKLY_STORE = store.parent / "adp_weekly_test.json"
        out = adp.fill_weekly_rows(date(2026, 12, 8), rows, datetime(2026, 12, 8, 8, 16, tzinfo=ZoneInfo("America/New_York")),
                                   fetch=lambda: page)
    finally:
        adp.WEEKLY_STORE.unlink(missing_ok=True)
        adp.WEEKLY_STORE = store
    weekly = [r for r in out if "Weekly" in r["eventName"]]
    assert len(weekly) == 1 and weekly[0]["gmt"] == "08:15" and weekly[0]["actual"] == "9.00K" and len(out) == 2


def test_parse_flat_title():
    assert adp.parse("ADP National Employment Report: Private-Sector Employment Was Unchanged in November") == {"11": "0K"}
    assert adp.parse("ADP National Employment Report: Private-Sector Employment Declined by 12,000 Jobs in May") == {"5": "-12K"}
