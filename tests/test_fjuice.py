"""S&P PMI: FinancialJuice 텔레그램 글로 빈 Nasdaq 행 채우기."""
from datetime import date, datetime
from pathlib import Path

from data import fjuice

PAGE = (Path(__file__).parent / "fixtures_fjuice_2026-12-16.html").read_text()  # 2026-12-16 09:45 ET 예비치


def test_parse_posts():
    posts = {p["kind"]: p for p in fjuice.parse(PAGE)}
    assert posts["SERVICES"]["actual"] == "51.7" and posts["SERVICES"]["previous"] == "53.8" and posts["SERVICES"]["flash"]
    assert posts["COMPOSITE"]["actual"] == "51.3" and posts["MANUFACTURING"]["actual"] == "52.2"


def test_fill_rows_time_and_previous_check(tmp_path, monkeypatch):
    monkeypatch.setattr(fjuice, "STORE", tmp_path / "f.json")
    rows = [{"gmt": "09:45", "eventName": "S&P Global Services PMI", "actual": "&nbsp;", "consensus": "54.4", "previous": "53.8"},
            {"gmt": "09:45", "eventName": "S&P Global Composite PMI", "actual": "&nbsp;", "consensus": "54.2", "previous": "99.9"}]
    fjuice.fill_nasdaq_rows(date(2026, 12, 16), rows, datetime(2026, 12, 16, 9, 47, tzinfo=fjuice.NY), lambda: PAGE)
    assert rows[0]["actual"] == "51.7" and rows[0]["source"] == "FinancialJuice"
    assert rows[1]["actual"] == "&nbsp;"                      # 이전치가 안 맞으면 다른 달 글로 보고 안 씀
    monkeypatch.setattr(fjuice, "STORE", tmp_path / "g.json")
    late = [dict(rows[0], actual="&nbsp;", gmt="10:00")]       # 발표 시각보다 먼저 올라온 글은 안 씀
    fjuice.fill_nasdaq_rows(date(2026, 12, 16), late, datetime(2026, 12, 16, 10, 1, tzinfo=fjuice.NY), lambda: PAGE)
    assert late[0]["actual"] == "&nbsp;"


def test_parse_marketfeed_pmi_page():
    """marketfeed가 중계한 S&P PMI 예비치 (2026-12-16 09:45 ET, 앞에 🔴 표시가 붙음)."""
    page = (Path(__file__).parent / "fixtures_marketfeed_pmi_2026-12-16.html").read_text()
    posts = {p["kind"]: p for p in fjuice.parse(page)}
    assert (posts["SERVICES"]["actual"], posts["SERVICES"]["previous"], posts["SERVICES"]["flash"]) == ("51.7", "53.8", True)
    assert posts["MANUFACTURING"]["actual"] == "52.2" and posts["COMPOSITE"]["actual"] == "51.3"
