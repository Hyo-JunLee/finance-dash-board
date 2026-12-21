"""FinancialJuice '$MACRO' 글 모으기·일정 맞추기."""
from datetime import datetime, timezone
from pathlib import Path

from data import fjuice_macro as f

PAGE = (Path(__file__).parent / "fixtures_fjuice_macro_2026-12-17.html").read_text()  # 12/17 13:18~13:31 UTC 글 11개


def _post(name, actual, fc, prev, t="2026-12-18T07:00:30+00:00"):
    return {"id": 1, "time": t, "name": name, "actual": actual, "forecast": fc, "previous": prev}


def test_parse_only_macro_posts():
    posts = f.parse(PAGE)
    assert [p["name"] for p in posts] == ["CANADIAN BUSINESS BAROMETER", "US BUILDING PERMITS", "US BUILDING PERMITS CHANGE MOM",
                                         "US CONTINUED JOBLESS CLAIMS", "US EXPORT PRICES MOM", "CANADIAN PPI MOM"]
    bp = posts[1]
    assert (bp["actual"], bp["forecast"], bp["previous"]) == ("1.191M", "1.31M", "1.297M")
    assert posts[0]["previous"] == "57.33"  # ',REVISION 56.61' 은 버림
    assert bp["time"] == "2026-12-17T13:30:25+00:00" and bp["id"] == 154202


def test_collect_pages_back_until_last_seen(tmp_path):
    path, asked = tmp_path / "s.json", []

    def fetch(before):
        asked.append(before)
        return PAGE
    now = datetime(2026, 12, 18, tzinfo=timezone.utc).timestamp()
    assert f.collect(fetch=fetch, path=path, now=now, max_pages=3) == 6
    assert asked == [None, 154198, 154198] and f.load(path)["last_id"] == 154207  # 처음엔 max_pages까지
    asked.clear()
    assert f.collect(fetch=fetch, path=path, now=now) == 0
    assert asked == [None]  # 지난번 마지막 글까지 왔으면 멈춤

    def down(before):
        raise ConnectionError("No route to host")
    f.collect(fetch=down, path=path, now=now)
    assert "No route" in f.load(path)["last_error"] and len(f.load(path)["posts"]) == 6  # 저장본 유지


def test_match_picks_right_post_and_rejects_lookalikes():
    when = datetime(2026, 12, 18, 7, 0, tzinfo=timezone.utc)
    uk = [_post("UK RETAIL SALES MOM", "0.3%", "-0.3%", "0.7%"), _post("UK CORE RETAIL SALES MOM", "0.1%", "-0.5%", "0.9%"),
          _post("GERMAN PPI MOM", "0.4%", "-0.1%", "1.4%")]
    assert f.match("GBP", "Retail Sales m/m", when, "-0.3%", "0.7%", uk)["actual"] == "0.3%"
    assert f.match("GBP", "Core Retail Sales m/m", when, "-0.5%", "0.9%", uk)["actual"] == "0.1%"
    assert f.match("EUR", "German PPI m/m", when, "-0.1%", "1.4%", uk)["actual"] == "0.4%"
    assert f.match("JPY", "Retail Sales m/m", when, "-0.3%", "0.7%", uk) is None  # 다른 나라
    late = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
    assert f.match("GBP", "Retail Sales m/m", late, "-0.3%", "0.7%", uk) is None  # 발표 시각 전 글

    us = [_post("US BUILDING PERMITS", "1.191M", "1.31M", "1.297M"), _post("US EXPORT PRICES MOM", "-0.7%", "-0.8%", "1.1%")]
    assert f.match("USD", "Building Permits", when, "1.31M", "1.30M", us)["actual"] == "1.191M"
    assert f.match("USD", "Housing Starts", when, "1.26M", "1.31M", us) is None   # 이전치가 우연히 비슷해도 핵심어가 다름
    assert f.match("USD", "Import Prices m/m", when, "-0.4%", "1.1%", us) is None  # IMPORT ↔ EXPORT

    ez = [_post("EUROZONE CORE CPI YOY FINAL", "2.4%", "2.4%", "2.4%")]
    assert f.match("EUR", "Final CPI y/y", when, "3.7%", "3.7%", ez) is None      # 근원만 있으면 헤드라인에 안 씀
    assert f.match("EUR", "Final Core CPI y/y", when, "2.4%", "2.4%", ez)["actual"] == "2.4%"
    boe = [_post("BOE MPC VOTE HIKE", "4", "5", "9"), _post("BOE BANK RATE", "4%", "4.25%", "4.00%")]
    assert f.match("GBP", "MPC Official Bank Rate Votes", when, "5-0-4", "9-0-0", boe) is None
    assert f.match("GBP", "Official Bank Rate", when, "4.25%", "4.00%", boe)["actual"] == "4%"
    ecb = [_post("ECB INTEREST RATE", "2.9%", "2.9%", "2.65%"), _post("ECB DEPOSIT RATE", "2.75%", "2.75%", "2.50%")]
    assert f.match("EUR", "Main Refinancing Rate", when, "2.90%", "2.65%", ecb)["actual"] == "2.9%"


def test_ff_name():
    assert f.ff_name("GBP", "Retail Sales m/m") == "UK RETAIL SALES MOM"
    assert f.ff_name("EUR", "German ifo Business Climate") == "GERMAN IFO BUSINESS CLIMATE"
    assert f.ff_name("JPY", "National Core CPI y/y") == "JAPANESE NATIONAL CORE CPI YOY"


def test_parse_marketfeed_without_macro_tag():
    """2026-12-22~ marketfeed 채널: '$MACRO' 꼬리표 없는 ACTUAL 글도 받고, 자체 형식(EST·PREV)은 받지 않음."""
    page = (Path(__file__).parent / "fixtures_marketfeed_2026-12-21.html").read_text()
    posts = f.parse(page)
    assert [(p["name"], p["actual"], p["forecast"], p["previous"]) for p in posts] == [
        ("CHICAGO NATIONAL ACTIVITY INDEX", "-0.15", "-0.02", "-0.06")]
    assert "US CHICAGO FED NATIONAL ACTIVITY INDEX NOV" in page.replace("&amp;", "&")  # 자체 형식 글은 페이지에 있지만 버림
    assert f.CHANNEL.endswith("/marketfeed")
