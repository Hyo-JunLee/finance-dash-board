from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from data import cb

NY = ZoneInfo("America/New_York")
PAGE = (Path(__file__).parent / "fixtures_cb_2026-11-24.html").read_text()


def test_parse_official_page():
    got = cb.parse(PAGE)
    assert got == {"year": 2026, "month": 11, "updated": date(2026, 11, 24), cb.NAME: "103.3"}


def test_parse_other_phrasings():
    head = "Latest Press Release Updated: Tuesday, December 22, 2026 "
    assert cb.parse(head + "The Conference Board Consumer Confidence Index® fell by 2.1 points to 101.2 "
                    "(1985=100) in December, down from 103.3 in November.")[cb.NAME] == "101.2"
    assert cb.parse(head + "The Consumer Confidence Index® was unchanged at 98.0 (1985=100) in December.")[cb.NAME] == "98.0"
    assert cb.parse("<p>nothing here</p>") == {}


def _rows():
    return [{"gmt": "10:00", "eventName": cb.NAME, "actual": "", "consensus": "101.6", "previous": "103.3"},
            {"gmt": "10:00", "eventName": "new home sales", "actual": ""}]


def test_fill_after_release(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "STORE", tmp_path / "cb.json")
    page = PAGE.replace("November 24, 2026", "November 24, 2026").replace("in November", "in December") \
               .replace("Tuesday, November 24", "Tuesday, December 22")
    rows = cb.fill_nasdaq_rows(date(2026, 12, 22), _rows(), datetime(2026, 12, 22, 10, 1, tzinfo=NY), fetch=lambda: page)
    assert rows[0]["actual"] == "103.3" and rows[0]["source"] == "Conference Board"
    assert rows[1]["actual"] == ""


def test_stale_month_not_used(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "STORE", tmp_path / "cb.json")
    rows = cb.fill_nasdaq_rows(date(2026, 12, 22), _rows(), datetime(2026, 12, 22, 10, 1, tzinfo=NY), fetch=lambda: PAGE,
                               marketfeed=lambda t, row: None)
    assert rows[0]["actual"] == ""  # 아직 11월 자료 → 쓰지 않음


def test_no_query_before_release(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "STORE", tmp_path / "cb.json")
    called = []
    cb.fill_nasdaq_rows(date(2026, 12, 22), _rows(), datetime(2026, 12, 22, 9, 59, tzinfo=NY),
                        fetch=lambda: called.append(1) or PAGE)
    assert not called


def test_ff_title_maps_to_cb():
    from data.consensus import FF_TO_NASDAQ
    assert FF_TO_NASDAQ["CB Consumer Confidence"] == cb.NAME


def test_marketfeed_fallback_when_official_fails(tmp_path, monkeypatch):
    """12/22: 공식 페이지 503 → marketfeed 'US CB CONSUMER CONFIDENCE ACTUAL 92.2'로 채움."""
    monkeypatch.setattr(cb, "STORE", tmp_path / "cb.json")

    def down():
        raise RuntimeError("503 Server Error: Service Unavailable")
    seen = []
    rows = cb.fill_nasdaq_rows(date(2026, 12, 22), _rows(), datetime(2026, 12, 22, 10, 2, tzinfo=NY), fetch=down,
                               marketfeed=lambda t, row: seen.append(row["consensus"]) or "92.2")
    assert rows[0]["actual"] == "92.2" and seen == ["101.6"]
    import json
    store = json.loads((tmp_path / "cb.json").read_text())
    assert store["via"]["2026-12-22"] == "marketfeed" and "503" in store["last_error"]


def test_official_value_skips_marketfeed(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "STORE", tmp_path / "cb.json")
    page = PAGE.replace("in November", "in December").replace("Tuesday, November 24", "Tuesday, December 22")
    rows = cb.fill_nasdaq_rows(date(2026, 12, 22), _rows(), datetime(2026, 12, 22, 10, 1, tzinfo=NY), fetch=lambda: page,
                               marketfeed=lambda t, row: 1 / 0)
    assert rows[0]["actual"] == "103.3"
