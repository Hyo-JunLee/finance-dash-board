from datetime import date, datetime
from zoneinfo import ZoneInfo

from data import backup_feed as b

NY = ZoneInfo("America/New_York")


def _post(i, name, actual, fc, prev, t="2026-12-10T13:30:20+00:00"):
    return {"id": i, "time": t, "name": name, "actual": actual, "forecast": fc, "previous": prev}


POSTS = [_post(1, "US CPI MOM", "0.4%", "0.3%", "0.3%"), _post(2, "US CPI YOY", "3.1%", "3.0%", "2.9%"),
         _post(3, "US CORE CPI MOM", "0.2%", "0.3%", "0.3%"), _post(4, "US CORE CPI YOY", "2.9%", "3.0%", "3.0%"),
         _post(5, "US CONTINUED JOBLESS CLAIMS", "1.683M", "1.67M", "1.668M")]


def _row(name, prev, cons="", gmt="08:30"):
    return {"gmt": gmt, "eventName": name, "actual": "", "consensus": cons, "previous": prev}


def _fill(rows, minute=31, posts=POSTS, tmp=None):
    return b.fill_nasdaq_rows(date(2026, 12, 10), rows, datetime(2026, 12, 10, 8, minute, tzinfo=NY), posts=posts)


def test_dual_rows_and_core_not_mixed(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "STORE", tmp_path / "b.json")
    rows = _fill([_row("CPI", "0.3%", "0.3%"), _row("CPI", "2.9%", "3.0%"),
                  _row("Core CPI", "0.3%", "0.3%"), _row("Core CPI", "3.0%", "3.0%")])
    assert [r["actual"] for r in rows] == ["0.4%", "3.1%", "0.2%", "2.9%"]
    assert all(r["source"] == "marketfeed" for r in rows)


def test_headline_missing_does_not_take_core(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "STORE", tmp_path / "b.json")
    rows = _fill([_row("CPI", "0.3%", "0.3%")], posts=[p for p in POSTS if "CORE" in p["name"]])
    assert rows[0]["actual"] == ""


def test_unit_conversion_and_alias_word(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "STORE", tmp_path / "b.json")
    rows = _fill([_row("Continuing Jobless Claims", "1,668K", "1,670K")])
    assert rows[0]["actual"] == "1,683K"


def test_grace_window_and_no_numbers(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "STORE", tmp_path / "b.json")
    assert _fill([_row("CPI", "0.3%", "0.3%")], minute=30)[0]["actual"] == ""  # 공식 소스 먼저 (GRACE)
    assert _fill([_row("CPI", "", "")])[0]["actual"] == ""                      # 이전·예상치 없으면 안 씀
    assert _fill([_row("Retail Sales", "0.3%")])[0]["actual"] == ""             # 글 없음


def test_already_filled_and_non_target_untouched(tmp_path, monkeypatch):
    monkeypatch.setattr(b, "STORE", tmp_path / "b.json")
    rows = _fill([{**_row("CPI", "0.3%", "0.3%"), "actual": "0.5%"}, _row("Export Prices", "0.3%")])
    assert rows[0]["actual"] == "0.5%" and rows[1]["actual"] == ""


def test_cb_from_real_post(tmp_path, monkeypatch):
    """2026-12-22 실제 글: 공식 페이지 503 때 marketfeed에 올라온 값."""
    monkeypatch.setattr(b, "STORE", tmp_path / "b.json")
    post = _post(9, "US CB CONSUMER CONFIDENCE", "92.2", "101.8", "103.3", t="2026-12-22T15:00:25+00:00")
    rows = b.fill_nasdaq_rows(date(2026, 12, 22), [_row("CB Consumer Confidence", "103.3", "101.6", gmt="10:00")],
                              datetime(2026, 12, 22, 10, 2, tzinfo=NY), posts=[post])
    assert rows[0]["actual"] == "92.2"
