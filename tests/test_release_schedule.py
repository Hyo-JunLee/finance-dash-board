from datetime import date

from data import fred, release_schedule as rs

CENSUS = """<table>
<tr height="20"><td><a href="/retail">Advance Monthly Sales for Retail and Food Services</a></td>
<td sorttable_customkey="202701150830">January 15, 2027</td><td>8:30 AM</td></tr>
<tr height="20"><td><a href="/mtis/">Manufacturing and Trade: Inventories and Sales</a></td>
<td sorttable_customkey="202701151000">January 15, 2027</td></tr>
<tr height="20">
   <td height="20"><a href="/retail">Advance Monthly Sales for Retail and Food Services</a></td>
\t  <td sorttable_customkey="202702170830">February 17, 2027</td></tr>
</table>"""

WEEK = ("<tr><td rowspan='1' class='navwkday'>Monday&nbsp;Jan&nbsp;4</td>"
        "<td rowspan='1' class='navwkday'>Friday&nbsp;Jan&nbsp;8</td></tr><tr>"
        "<td rowspan='1' class='events'><div><a href='byevent?fid=1&year=2027&lid=0#top'>ISM Manufacturing Index<br/></a></div></td>"
        "<td rowspan='1' class='events'><div><a href='byevent?fid=2&year=2027&lid=0#top'>Employment Situation<br/></a>"
        "<a href='byevent?fid=3&year=2027&lid=0#top'>Market Focus&nbsp;<span>x</span></a></div></td></tr>")


def test_parse_bea_uses_ny_date():
    data = {"Gross Domestic Product": {"release_dates": ["2027-01-28T13:30:00+00:00", "2027-02-25T13:30:00+00:00"]},
            "Empty": {"release_dates": []}}
    assert rs.parse_bea(data) == {"Gross Domestic Product": ["2027-01-28", "2027-02-25"]}


def test_parse_census():
    out = rs.parse_census(CENSUS)
    assert out["Advance Monthly Sales for Retail and Food Services"] == ["2027-01-15", "2027-02-17"]


def test_parse_econoday_week_year_near_today():
    out = rs.parse_econoday_week(WEEK, date(2026, 12, 31))
    assert out["employment situation"] == ["2027-01-08"]
    assert out["ism manufacturing index"] == ["2027-01-04"]
    assert rs.parse_econoday_week(WEEK.replace("navwkday'>Friday", "x'>Friday"), date(2027, 1, 2)) == {}  # 칸 수 불일치


def test_next_date():
    store = {"census": {"Advance Monthly Sales for Retail and Food Services": ["2027-01-15", "2027-02-17"]}}
    assert rs.next_date("RSAFS", date(2027, 1, 2), store) == date(2027, 1, 15)
    assert rs.next_date("RSAFS", date(2027, 1, 15), store) == date(2027, 1, 15)  # 발표 당일 포함
    assert rs.next_date("RSAFS", date(2027, 1, 16), store) == date(2027, 2, 17)
    assert rs.next_date("CPIAUCNS", date(2027, 1, 2), store) is None
    assert rs.next_date("ICSA", date(2027, 1, 2), store) is None


def test_refresh_keeps_old_on_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(rs, "STORE", tmp_path / "s.json")
    rs.STORE.write_text('{"fetched": 0, "bea": {"X": ["2027-01-28"]}, "econoday": {"employment situation": ["2026-12-04"]}}')

    class R:
        def __init__(self, text): self.text = text
        def raise_for_status(self): pass

    def get(url, **kw):
        if url == rs.ECONODAY:
            return R(WEEK)
        raise OSError("down")
    out = rs.refresh(now=1.8e9, get=get)
    assert out["bea"] == {"X": ["2027-01-28"]}
    assert out["econoday"]["employment situation"] == ["2026-12-04", "2027-01-08"]  # 본 날짜는 쌓임


def test_fred_next_uses_official_when_fred_empty(monkeypatch):
    def get(path, **kw):
        if path == "series/release":
            return {"releases": [{"id": 9}]}
        return {"release_dates": [{"date": "2026-12-16"}]}
    monkeypatch.setattr(fred, "_get", get)
    monkeypatch.setattr(fred, "fred_today", lambda: date(2027, 1, 2))
    monkeypatch.setattr(rs, "next_date", lambda sid, start, store=None: date(2027, 1, 15) if sid == "RSAFS" else None)
    fred.fetch_next_release_date.clear()
    assert fred.fetch_next_release_date("RSAFS") == date(2027, 1, 15)
    assert fred.fetch_next_release_date("PAYEMS") is None


PFEI_TEXT = """SCHEDULE OF RELEASE DATES FOR
PRINCIPAL FEDERAL ECONOMIC INDICATORS FOR 2027
Advance Report on Durable Goods - Manufacturers' Shipments,
Inventories, and Orders5
(Data are for previous month)
27 25 25 27 27 25 28 25 27 27 24 22
The Employment Situation
(Data are for previous month)
8 5 5 2 7 4 2 6 3 8 5 3
Consumer Price Index
(Data are for previous month)
13 11 10 13 12 10 14 11 14 14 10 10
Employment Cost Index
(Data are for previous month)
29 -- -- 30 -- -- 30 -- -- 29 -- --
"""


def test_parse_pfei():
    out = rs.parse_pfei(PFEI_TEXT, 2027)
    assert out["The Employment Situation"][:2] == ["2027-01-08", "2027-02-05"]
    assert out["Consumer Price Index"][6] == "2027-07-14"  # BLS 일정표와 같음 (6월 CPI 7/14)
    assert out["Employment Cost Index"] == ["2027-01-29", "2027-04-30", "2027-07-30", "2027-10-29"]
    assert out["Advance Report on Durable Goods"][0] == "2027-01-27"
    assert "Producer Price Indexes" not in out


def test_next_date_earliest_of_sources_and_events():
    store = {"pfei": {"Consumer Price Index": ["2027-01-13"], "The Employment Situation": ["2027-01-08"]},
             "econoday": {"consumer price index": ["2027-01-12"]},
             "census": {"Advance Monthly Sales for Retail and Food Services": ["2027-01-15"]}}
    assert rs.next_date("CPIAUCNS", date(2027, 1, 2), store) == date(2027, 1, 12)
    ev = rs.events(date(2027, 1, 4), date(2027, 1, 8), store)
    assert [(e["date"], e["short"]) for e in ev] == [(date(2027, 1, 8), "고용보고서")]


def test_week_ahead_line_uses_official():
    from data import week_ahead as w
    ev = [{"date": date(2027, 1, 8), "et": "08:30", "short": "고용보고서", "name": "x"},
          {"date": date(2027, 1, 13), "et": "08:30", "short": "CPI", "name": "x"}]
    line = w.next_week_line(date(2027, 1, 4), fetch=lambda d: [], official=lambda a, b: [e for e in ev if a <= e["date"] <= b])
    assert line == "01/08(금) 고용보고서"  # 08:30 ET = 22:30 KST 같은 날


def test_weekly_review_telegram_format():
    from data import weekly_review as wr
    r = {"headline": "금리 <하락>", "summary": ["a", "b"], "bond_view": "중립", "next_week": [f"n{i}" for i in range(7)]}
    t = wr.telegram_text(date(2027, 1, 1), r)
    assert t.startswith("<b>주간 채권·매크로 리뷰 (12/28~01/01)</b>")
    assert "<b>금리 &lt;하락&gt;</b>" in t and "<b>■ 이번 주 요약</b>\n- a\n- b" in t
    assert "<b>■ 10년물 판단</b>\n중립" in t and "- n4" in t and "- n5" not in t
    assert "📝" not in t and "•" not in t


def test_weekly_review_last_session_skips_holiday_friday():
    from data import weekly_review as wr
    assert wr.last_session(date(2027, 1, 1)) == date(2026, 12, 31)  # 신정 휴장
    assert wr.last_session(date(2026, 12, 18)) == date(2026, 12, 18)


def test_bls_january_release_fetches_prior_december(monkeypatch, tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from data import bls
    calls = []

    def fake(ids, year, start=None):
        calls.append((year, start))
        return {"CUUR0000SA0": {(2025, 12): 320.0, (2026, 12): 332.8}}
    monkeypatch.setattr(bls, "fetch", fake)
    monkeypatch.setattr(bls, "STORE", tmp_path / "bls.json")
    t = datetime(2027, 1, 13, 8, 30, tzinfo=ZoneInfo("America/New_York"))
    out = bls.actuals([("CPI y/y", t)], t.replace(minute=35))
    assert calls == [(2026, 2025)]  # 기준월(2026-12) 연도 기준 → 2025-12 포함
    assert out[("CPI y/y", t.isoformat())] == "4.0%"


def test_collector_waits_for_dns_and_retries():
    import collect
    tries = iter([OSError, OSError, None, None, None])

    def resolve(h, port):
        e = next(tries)
        if e:
            raise e()
    slept = []
    assert collect.wait_for_network(timeout=60, step=10, resolve=resolve, sleep=slept.append)
    assert slept == [10, 10]
    assert not collect.wait_for_network(timeout=20, step=10, resolve=lambda h, p: (_ for _ in ()).throw(OSError()),
                                        sleep=lambda s: None)
    n = {"a": 0}

    def flaky():
        n["a"] += 1
        if n["a"] == 1:
            raise ConnectionError("dns")

    def bad():
        raise ConnectionError("down")
    assert collect.run_steps([flaky, bad], sleep=lambda s: None) == ["bad"]
    assert n["a"] == 2
