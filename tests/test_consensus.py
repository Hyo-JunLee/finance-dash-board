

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
    from data import adp, backup_feed, bea, bls, cb, census, claims, fed_rate, fjuice, ism, umich
    for mod in (bea, census, ism, adp, umich, cb, fed_rate, claims, fjuice, backup_feed):  # 네트워크 없이
        monkeypatch.setattr(mod, "fill_nasdaq_rows", lambda day, rows, now: rows)
    monkeypatch.setattr(adp, "fill_weekly_rows", lambda day, rows, now: rows)
    from data import econoday
    monkeypatch.setattr(econoday, "refresh", lambda: {})
    monkeypatch.setattr(bls, "fill_nasdaq_rows", lambda day, rows, now: [{**r, "actual": "0.4%"} for r in rows])
    rows = c.fetch_day(date(2026, 12, 10))
    assert rows[0]["eventName"] == "cpi" and rows[0]["actual"] == "0.4%" and rows[0]["frame"] == "FF"
    with pytest.raises(c.NasdaqBackoff):  # FF에도 없는 날짜면 원래 오류
        c.fetch_day(date(2026, 12, 20))


def test_merge_ff_into_stale_nasdaq_cache():
    """2026-12-22: 차단 전 저장본에 ADP 주간 행이 없고 CB 예상치가 비어 있던 사례."""
    from data.consensus import merge_ff
    stale = [{"gmt": "10:00", "eventName": "CB Consumer Confidence", "actual": "&nbsp;", "consensus": " ", "previous": "103.3"},
             {"gmt": "10:00", "eventName": "ISM Non-Manufacturing PMI", "actual": "", "consensus": "", "previous": "52"},
             {"gmt": "08:30", "eventName": "CPI", "actual": "", "consensus": "", "previous": "0.3%"},
             {"gmt": "08:30", "eventName": "CPI", "actual": "", "consensus": "", "previous": "2.9%"}]
    ff = [{"gmt": "08:15", "eventName": "adp employment change weekly", "actual": "", "consensus": "", "previous": "1.3K"},
          {"gmt": "10:00", "eventName": "cb consumer confidence", "actual": "", "consensus": "101.6", "previous": "103.3"},
          {"gmt": "10:00", "eventName": "ism services pmi", "actual": "", "consensus": "52.5", "previous": "52"},
          {"gmt": "08:30", "eventName": "cpi", "actual": "", "consensus": "0.2%", "previous": "0.3%"},
          {"gmt": "08:30", "eventName": "cpi", "actual": "", "consensus": "2.8%", "previous": "2.9%"}]
    rows = merge_ff(stale, ff)
    names = [r["eventName"].lower() for r in rows]
    assert names.count("adp employment change weekly") == 1 and rows[0]["gmt"] == "08:15"
    assert names.count("cb consumer confidence") == 1 and names.count("ism services pmi") == 0  # 별칭은 중복 추가 안 함
    by = {(r["eventName"].lower(), r["previous"]): r["consensus"] for r in rows}
    assert by[("cb consumer confidence", "103.3")] == "101.6" and by[("ism non-manufacturing pmi", "52")] == "52.5"
    assert by[("cpi", "0.3%")] == "0.2%" and by[("cpi", "2.9%")] == "2.8%"


def test_merge_ff_dual_rows_need_matching_previous():
    """12/23 근원 PCE: 저장본엔 전월비·전년비 두 줄, FF엔 전월비 한 줄 → 전년비 줄에 전월비 예상치를 넣지 않음.
    속보 대상이 아닌 FF 전용 행(이름만 다른 중복)은 더하지 않음."""
    from data.consensus import merge_ff
    stale = [{"gmt": "08:30", "eventName": "Core PCE Price Index", "actual": "", "consensus": " ", "previous": "0.3%"},
             {"gmt": "08:30", "eventName": "Core PCE Price Index", "actual": "", "consensus": " ", "previous": "3.3%"},
             {"gmt": "08:30", "eventName": "Personal Income", "actual": "", "consensus": " ", "previous": "0.7%"}]
    ff = [{"gmt": "08:30", "eventName": "core pce price index", "actual": "", "consensus": "0.2%", "previous": "0.3%"},
          {"gmt": "08:30", "eventName": "Personal Income m/m", "actual": "", "consensus": "0.3%", "previous": "0.7%"}]
    rows = merge_ff(stale, ff)
    by = {r["previous"]: r["consensus"] for r in rows if r["eventName"] == "Core PCE Price Index"}
    assert by == {"0.3%": "0.2%", "3.3%": " "}
    assert len(rows) == 3 and not any(r["eventName"] == "Personal Income m/m" for r in rows)
