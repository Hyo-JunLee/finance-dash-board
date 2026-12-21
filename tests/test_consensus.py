

def test_nasdaq_get_backoff(tmp_path):
    import pytest

    from data import consensus as c
    path, calls = tmp_path / "b.json", []

    class Ok:
        def raise_for_status(self): pass
        def json(self): return {"data": {"rows": [1]}}

    def down(*a, **k):
        calls.append(1)
        raise ConnectionError("reset")
    with pytest.raises(ConnectionError):
        c.nasdaq_get(c.API, {}, get=down, path=path, now=1000)
    assert c.backoff_state(path)["fails"] == 1 and c.backoff_state(path)["until"] == 1000 + 1800
    with pytest.raises(c.NasdaqBackoff):  # 쉬는 중엔 요청 자체를 안 함
        c.nasdaq_get(c.API, {}, get=down, path=path, now=1000 + 1799)
    assert len(calls) == 1
    with pytest.raises(ConnectionError):
        c.nasdaq_get(c.API, {}, get=down, path=path, now=1000 + 1800)
    assert c.backoff_state(path)["until"] == 2800 + 3600  # 두 번째 실패 → 1시간
    for k in range(10):
        try:
            c.nasdaq_get(c.API, {}, get=down, path=path, now=10 ** 6 * (k + 1))
        except ConnectionError:
            pass
    st = c.backoff_state(path)
    assert st["until"] - 10 ** 7 == c.BACKOFF_MAX  # 최대 6시간
    assert c.nasdaq_get(c.API, {}, get=lambda *a, **k: Ok(), path=path, now=10 ** 8) == {"data": {"rows": [1]}}
    assert not path.exists()  # 성공하면 초기화


FF_WEEK = [
    {"title": "CPI m/m", "country": "USD", "date": "2026-12-10T08:30:00-05:00", "impact": "High", "forecast": "0.3%", "previous": "0.2%"},
    {"title": "CPI y/y", "country": "USD", "date": "2026-12-10T08:30:00-05:00", "impact": "High", "forecast": "2.9%", "previous": "3.0%"},
    {"title": "Unemployment Rate", "country": "GBP", "date": "2026-12-10T02:00:00-05:00", "impact": "High", "forecast": "4.6%", "previous": "4.6%"},
    {"title": "Crude Oil Inventories", "country": "USD", "date": "2026-12-10T10:30:00-05:00", "impact": "Low", "forecast": "", "previous": "2.4M"},
    {"title": "Unemployment Claims", "country": "USD", "date": "2026-12-11T08:30:00-05:00", "impact": "High", "forecast": "195K", "previous": "193K"},
]


def test_ff_rows_nasdaq_shape():
    from datetime import date

    from data import consensus as c
    rows = c.ff_rows(date(2026, 12, 10), FF_WEEK)
    assert [(r["gmt"], r["eventName"], r["consensus"], r["previous"]) for r in rows] == [
        ("08:30", "cpi", "0.3%", "0.2%"), ("08:30", "cpi", "2.9%", "3.0%"), ("10:30", "Crude Oil Inventories", "", "2.4M")]
    assert all(r["frame"] == "FF" and r["actual"] == "" for r in rows)
    assert [r["eventName"] for r in c.ff_rows(date(2026, 12, 11), FF_WEEK)] == ["initial jobless claims"]
    assert c.ff_rows(date(2026, 12, 20), FF_WEEK) == []


def test_fetch_day_falls_back_to_ff(monkeypatch):
    from datetime import date

    import pytest

    from data import consensus as c

    def blocked(d):
        raise c.NasdaqBackoff("쉬는 중")
    monkeypatch.setattr(c, "_fetch_day_nasdaq", blocked)
    orig = c.ff_rows
    monkeypatch.setattr(c, "ff_rows", lambda d: orig(d, FF_WEEK[:1]))
    from data import adp, bea, bls, cb, census, claims, fed_rate, fjuice, ism, umich
    for mod in (bea, census, ism, adp, umich, cb, fed_rate, claims, fjuice):  # 네트워크 없이
        monkeypatch.setattr(mod, "fill_nasdaq_rows", lambda day, rows, now: rows)
    monkeypatch.setattr(adp, "fill_weekly_rows", lambda day, rows, now: rows)
    monkeypatch.setattr(bls, "fill_nasdaq_rows", lambda day, rows, now: [{**r, "actual": "0.4%"} for r in rows])
    rows = c.fetch_day(date(2026, 12, 10))
    assert rows[0]["eventName"] == "cpi" and rows[0]["actual"] == "0.4%" and rows[0]["frame"] == "FF"
    with pytest.raises(c.NasdaqBackoff):  # FF에도 없는 날짜면 원래 오류
        c.fetch_day(date(2026, 12, 20))
