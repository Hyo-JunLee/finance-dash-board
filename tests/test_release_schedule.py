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
