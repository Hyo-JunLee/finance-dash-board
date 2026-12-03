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
