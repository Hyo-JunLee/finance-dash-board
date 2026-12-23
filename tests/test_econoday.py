from datetime import date
from pathlib import Path

from data import econoday as e

HERE = Path(__file__).parent
PIO = (HERE / "fixtures_econoday_pio_2026-12-23.html").read_text()
WEEK = (HERE / "fixtures_econoday_week_2026-12-23.html").read_text()


def test_parse_week_keeps_target_events():
    names = [n for _, n in e.parse_week(WEEK)]
    assert "personal income and outlays" in names and "gdp" in names
    assert "durable goods orders" not in names and "mba mortgage applications" not in names
    assert all(p.startswith("byevent?fid=") for p, _ in e.parse_week(WEEK))


def test_parse_event_pce():
    got = e.parse_event(PIO)
    assert got["release"] == "2026-12-23T08:30"
    rows = {r["label"]: (r["prior"], r["consensus"]) for r in got["rows"]}
    assert rows["PCE Price Index - M/M"] == ("0.3%", "0.1%") and rows["PCE Price Index - Y/Y"] == ("3.8%", "3.7%")
    assert rows["Core PCE Price Index - Y/Y"] == ("3.3%", "3.4%")


def _row(name, prev, cons=" "):
    return {"gmt": "08:30", "eventName": name, "actual": "", "consensus": cons, "previous": prev}


def test_fill_consensus_dual_rows_by_prior():
    store = {"events": {"x": {"name": "personal income and outlays", **e.parse_event(PIO)}}}
    rows = [_row("PCE price index", "0.3%"), _row("PCE Price index", "3.8%"),
            _row("Core PCE Price Index", "0.3%", "0.2%"), _row("Core PCE Price Index", "3.3%"),
            _row("Personal Income", "0.7%")]  # 속보 대상 아님 → 그대로
    e.fill_consensus(date(2026, 12, 23), rows, store=store)
    assert [r["consensus"] for r in rows] == ["0.1%", "3.7%", "0.2%", "3.4%", " "]


def test_fill_consensus_other_time_or_prior_mismatch():
    store = {"events": {"x": {"name": "personal income and outlays", **e.parse_event(PIO)}}}
    rows = [{**_row("PCE price index", "0.3%"), "gmt": "10:00"}, _row("Core PCE Price Index", "9.9%"),
            _row("Core PCE Price Index", "0.3%")]
    e.fill_consensus(date(2026, 12, 23), rows, store=store)
    assert rows[0]["consensus"] == " " and rows[1]["consensus"] == " " and rows[2]["consensus"] == "0.2%"


def test_gdp_previous_from_ff():
    from data.consensus import _gdp_previous
    rows = [{"gmt": "08:30", "eventName": "GDP", "actual": "", "consensus": "4.3%", "previous": "2.2%"}]
    ff = [{"gmt": "08:30", "eventName": "gdp", "actual": "", "consensus": "4.3%", "previous": "4.3%", "frame": "FF"}]
    assert _gdp_previous(date(2026, 12, 23), rows, ff=ff)[0]["previous"] == "4.3%"
