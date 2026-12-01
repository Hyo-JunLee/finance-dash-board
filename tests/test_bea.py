"""BEA 직접 수신: 기준 기간·갱신일 확인·전월비/전년비/GDP."""
from datetime import date, datetime

from data import bea

NY = bea.NY
REV = date(2026, 11, 25)


def _tables(revised=REV):
    return {"T20807": {"revised": revised, "data": {"1": {"2026M10": 0.3}, "25": {"2026M10": 0.3}}},
            "T20804": {"revised": revised, "data": {"1": {"2025M10": 127.8, "2026M10": 132.703},
                                                    "25": {"2025M10": 127.1, "2026M10": 131.312}}},
            "T10101": {"revised": revised, "data": {"1": {"2026Q2": 2.2, "2026Q3": 4.3}}}}


def test_ref_period():
    assert bea.ref_period("m/m", date(2026, 11, 25)) == "2026M10"
    assert bea.ref_period("m/m", date(2027, 1, 29)) == "2026M12"
    assert bea.ref_period("gdp", date(2026, 11, 25)) == "2026Q3"
    assert bea.ref_period("gdp", date(2027, 1, 28)) == "2026Q4"


def test_fill_nasdaq_rows_only_when_revised_today(tmp_path, monkeypatch):
    monkeypatch.setattr(bea, "STORE", tmp_path / "bea.json")
    rows = [{"gmt": "08:30", "eventName": "PCE price index", "actual": "&nbsp;", "consensus": "0.3%", "previous": "0.5%"},
            {"gmt": "08:30", "eventName": "PCE Price index", "actual": "&nbsp;", "consensus": "3.7%", "previous": "3.7%"},
            {"gmt": "08:30", "eventName": "Core PCE Price Index", "actual": "&nbsp;", "consensus": "3.2%", "previous": "3.1%"},
            {"gmt": "08:30", "eventName": "GDP", "actual": "&nbsp;", "consensus": "4.0%", "previous": "3.4%"}]
    t = datetime(2026, 11, 25, 8, 31, tzinfo=NY)
    stale = [dict(r) for r in rows]
    monkeypatch.setattr(bea.config, "BEA_API_KEY", None, raising=False)
    calls = []
    bea_actuals = bea.actuals

    def run(rs, tables, now):
        monkeypatch.setattr(bea, "actuals", lambda ev, n: bea_actuals(ev, n, fetch=lambda c: calls.append(c) or tables))
        return bea.fill_nasdaq_rows(date(2026, 11, 25), rs, now)
    run(stale, _tables(revised=date(2026, 10, 29)), t)
    assert all(r["actual"] == "&nbsp;" for r in stale)            # 표가 아직 지난 발표 상태 → 붙이지 않음
    (tmp_path / "bea.json").unlink()
    out = run(rows, _tables(), datetime(2026, 11, 25, 8, 33, tzinfo=NY))
    assert [r["actual"] for r in out] == ["0.3%", "3.8%", "3.3%", "4.3%"] and out[3]["source"] == "BEA"
