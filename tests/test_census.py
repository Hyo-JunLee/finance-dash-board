"""소매판매 Census 페이지 직접 수신."""
from datetime import date, datetime

from data import census

PAGE = ("<p>Advance estimates of U.S. retail and food services sales for October 2026, adjusted for seasonal variation "
        "and holiday and trading-day differences, but not for price changes, were $748.2 billion, up 0.2 percent "
        "(&plusmn;0.4 percent)* from the previous month, and up 6.8 percent (&plusmn;0.5 percent) from October 2025.</p>")


def test_parse():
    assert census.parse(PAGE) == {"ref": "2026-10", "m/m": "0.2%", "y/y": "6.8%"}
    down = PAGE.replace("up 0.2 percent", "down 0.3 percent")
    assert census.parse(down)["m/m"] == "-0.3%"
    flat = PAGE.replace("up 0.2 percent (&plusmn;0.4 percent)*", "virtually unchanged")
    assert census.parse(flat)["m/m"] == "0.0%"


def test_fill_rows_month_check(tmp_path, monkeypatch):
    monkeypatch.setattr(census, "STORE", tmp_path / "c.json")
    rows = [{"gmt": "08:30", "eventName": "Retail Sales", "actual": "&nbsp;", "consensus": "", "previous": "6.57%"},
            {"gmt": "08:30", "eventName": "Retail Sales", "actual": "&nbsp;", "consensus": "0.1%", "previous": "0.8%"},
            {"gmt": "08:30", "eventName": "Core Retail Sales", "actual": "&nbsp;", "consensus": "0.4%", "previous": "1.1%"}]
    old = [dict(r) for r in rows]
    census.fill_nasdaq_rows(date(2026, 12, 16), old, datetime(2026, 12, 16, 8, 31, tzinfo=census.NY), lambda: PAGE)
    assert old[0]["actual"] == "&nbsp;"                       # 12월 발표인데 페이지는 아직 10월분 → 안 붙임
    monkeypatch.setattr(census, "STORE", tmp_path / "c2.json")   # 1분 조회 간격과 무관하게 새로
    census.fill_nasdaq_rows(date(2026, 11, 17), rows, datetime(2026, 11, 17, 8, 31, tzinfo=census.NY), lambda: PAGE)
    assert rows[0]["actual"] == "6.8%" and rows[1]["actual"] == "0.2%" and rows[1]["source"] == "Census"
    assert rows[2]["actual"] == "&nbsp;"                      # 근원은 Nasdaq에 맡김


def test_parse_unchanged_with_margin_and_but():
    page = ("<p>Advance estimates of U.S. retail and food services sales for November 2026, adjusted for seasonal variation "
            "and holiday and trading-day differences, but not for price changes, were $748.7 billion, virtually unchanged "
            "(±0.4 percent)* from the previous month, but up 6.2 percent (±0.7 percent) from November 2025.</p>")
    assert census.parse(page) == {"ref": "2026-11", "m/m": "0.0%", "y/y": "6.2%"}


def test_xlsx_core_control_and_fill(tmp_path, monkeypatch):
    from pathlib import Path
    data = (Path(__file__).parent / "fixtures_census_2026-11.xlsx").read_bytes()  # 2026-12-16 발표 원본
    assert census.parse_xlsx(data) == {"ref": "2026-11", "m/m": "0.0%", "y/y": "6.2%", "core": "0.0%",
                                       "ex_auto_gas": "0.7%", "control": "0.7%"}
    monkeypatch.setattr(census, "STORE", tmp_path / "c.json")
    rows = [{"gmt": "08:30", "eventName": "Retail Sales", "actual": "&nbsp;", "consensus": "", "previous": "6.82%"},
            {"gmt": "08:30", "eventName": "Retail Sales", "actual": "&nbsp;", "consensus": "0.0%", "previous": "0.2%"},
            {"gmt": "08:30", "eventName": "Core Retail Sales", "actual": "&nbsp;", "consensus": "-0.1%", "previous": "0.6%"},
            {"gmt": "08:30", "eventName": "Retail Control", "actual": "&nbsp;", "consensus": "0.4%", "previous": "0.6%"},
            {"gmt": "08:30", "eventName": "Retail Sales Ex Gas/Autos", "actual": "&nbsp;", "consensus": "", "previous": "0.5%"}]
    census.fill_nasdaq_rows(date(2026, 12, 16), rows, datetime(2026, 12, 16, 8, 31, tzinfo=census.NY),
                            fetch=lambda: "", fetch_xlsx=lambda: data)
    assert [r["actual"] for r in rows] == ["6.2%", "0.0%", "0.0%", "0.7%", "0.7%"]
    assert all(r["source"] == "Census" for r in rows)


def test_detail_lines_sectors():
    from pathlib import Path
    data = (Path(__file__).parent / "fixtures_census_2026-11.xlsx").read_bytes()
    lines = census.detail_lines(datetime(2026, 12, 16, 8, 30, tzinfo=census.NY), ["Retail Sales"], lambda: data)
    assert "- 컨트롤 그룹(GDP 소비 계산에 쓰임): 0.7%" in lines and "- 주유소: -5.3% (+1.9%)" in lines
    assert "- 건축자재: -0.1% (+0.9%)" in lines and len([x for x in lines if x.startswith("- ")]) == 4 + 13
    assert census.detail_lines(datetime(2027, 1, 15, 8, 30, tzinfo=census.NY), ["Retail Sales"], lambda: data) == []
