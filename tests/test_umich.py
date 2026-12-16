from datetime import date, datetime

from data import umich

PAGE = ("<h2>Preliminary Results for December 2026</h2><table><tr><td>Index of Consumer Sentiment</td><td>55.7</td>"
        "<td>51.5</td><td>52.9</td></tr></table><p>Year-ahead inflation expectations ticked down from 3.7% last month "
        "to 3.5% this month. Still, it remains above the 3.4% seen in February. Long-run inflation expectations ticked "
        "down from 3.3% last month to 3.2%, landing at the top of the 2024 range.</p>")


def test_parse_homepage():
    assert umich.parse(PAGE) == {"year": 2026, "month": 12, "kind": "예비", umich.SENTIMENT: "55.7",
                                 umich.INFL_1Y: "3.5%", umich.INFL_5Y: "3.2%"}
    p = PAGE.replace("ticked down from 3.7% last month to 3.5% this month", "were unchanged at 3.5%")
    assert umich.parse(p)[umich.INFL_1Y] == "3.5%"
    assert umich.INFL_1Y not in umich.parse(PAGE.replace("to 3.5% this month", "lower this month"))  # 못 읽으면 비움


def _rows():
    return [{"eventName": "Michigan Consumer Sentiment", "gmt": "10:00", "actual": "&nbsp;", "consensus": "53.4", "previous": "51.5"},
            {"eventName": "Michigan 1-Year Inflation Expectations", "gmt": "10:00", "actual": "&nbsp;", "consensus": " ", "previous": "3.7%"}]


def test_fill_rows_only_for_same_month(tmp_path, monkeypatch):
    monkeypatch.setattr(umich, "STORE", tmp_path / "u.json")
    now = datetime(2026, 12, 4, 10, 2, tzinfo=umich.NY)
    rows = umich.fill_nasdaq_rows(date(2026, 12, 4), _rows(), now, fetch=lambda: PAGE)
    assert [(r["actual"], r["source"]) for r in rows] == [("55.7", "미시간대"), ("3.5%", "미시간대")]
    monkeypatch.setattr(umich, "STORE", tmp_path / "u2.json")
    old = PAGE.replace("December 2026", "November 2026")  # 아직 지난달 페이지
    assert all(r["actual"] == "&nbsp;" for r in umich.fill_nasdaq_rows(date(2026, 12, 4), _rows(), now, fetch=lambda: old))


def test_expectation_phrasings():
    assert umich._expectation("Year-ahead inflation expectations surged, reaching 4.1% this month. Next", "Year-ahead inflation expectations") == "4.1%"
    assert umich._expectation("Year-ahead inflation expectations fell from 3.7% last month to 3.5% this month. x", "Year-ahead inflation expectations") == "3.5%"
