"""BLS 직접 수신: 계산·기준월 확인·조회 간격·저장."""
from datetime import datetime
from zoneinfo import ZoneInfo

from data import bls

NY = ZoneInfo("America/New_York")
CPI = {(2025, 10): 324.0, (2026, 9): 336.298, (2026, 10): 337.476}


def test_compute_formats():
    assert bls.compute(CPI, "m/m", (2026, 10)) == "0.4%"
    assert bls.compute(CPI, "y/y", (2026, 10)) == "4.2%"
    assert bls.compute({(2026, 9): 100.0, (2026, 10): 100.0}, "m/m", (2026, 10)) == "0.0%"   # -0.0 아님
    assert bls.compute({(2026, 9): 159128, (2026, 10): 159293}, "diff", (2026, 10)) == "165K"
    assert bls.compute({(2026, 10): 4.1}, "level", (2026, 10)) == "4.1%"
    assert bls.compute({(2026, 10): 7739}, "jolts", (2026, 10)) == "7.74M"
    assert bls.compute(CPI, "m/m", (2026, 11)) is None   # 아직 없는 달


def _setup(tmp_path, monkeypatch, data):
    monkeypatch.setattr(bls, "STORE", tmp_path / "bls.json")
    monkeypatch.setattr(bls.config, "BLS_API_KEY", None, raising=False)
    calls = []

    def fake(ids, year, start=None):
        calls.append(ids)
        return data
    monkeypatch.setattr(bls, "fetch", fake)
    return calls


def test_jolts_lag_and_store(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch, {"JTS000000000000000JOL": {(2026, 9): 7525, (2026, 10): 7739}})
    t = datetime(2026, 12, 1, 10, 0, tzinfo=NY)
    ev = [("JOLTS Job Openings", t), ("ISM Manufacturing PMI", t)]
    out = bls.actuals(ev, datetime(2026, 12, 1, 10, 1, tzinfo=NY))
    assert out == {("JOLTS Job Openings", t.isoformat()): "7.74M"}   # 12월 발표 → 10월 기준(시차 2)
    out = bls.actuals(ev, datetime(2026, 12, 1, 10, 30, tzinfo=NY))   # 저장값 재사용, 다시 안 물음
    assert len(calls) == 1 and out


def test_not_updated_yet_then_throttled(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch, {"CUSR0000SA0": CPI})   # 11월 값 아직 없음
    t = datetime(2026, 12, 10, 8, 30, tzinfo=NY)
    assert bls.actuals([("CPI m/m", t)], datetime(2026, 12, 10, 8, 31, tzinfo=NY)) == {}  # 10월 값을 붙이지 않음
    bls.actuals([("CPI m/m", t)], datetime(2026, 12, 10, 8, 31, 30, tzinfo=NY))           # 2분 안: 조회 안 함
    assert len(calls) == 1


def test_outside_window_or_future_not_queried(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch, {})
    t = datetime(2026, 12, 10, 8, 30, tzinfo=NY)
    bls.actuals([("CPI m/m", t)], datetime(2026, 12, 10, 8, 0, tzinfo=NY))    # 발표 전
    bls.actuals([("CPI m/m", t)], datetime(2026, 12, 10, 10, 0, tzinfo=NY))   # 40분 지난 뒤 → Nasdaq에 맡김
    assert calls == []


def test_fill_nasdaq_rows_picks_mom_vs_yoy(tmp_path, monkeypatch):
    from datetime import date
    nsa = {(2025, 11): 324.0, (2026, 10): 337.511, (2026, 11): 338.4}
    sa = {(2026, 10): 337.476, (2026, 11): 338.5}
    _setup(tmp_path, monkeypatch, {"CUSR0000SA0": sa, "CUUR0000SA0": nsa})
    rows = [{"gmt": "08:30", "eventName": "CPI", "actual": "&nbsp;", "consensus": "0.3%", "previous": "0.4%"},
            {"gmt": "08:30", "eventName": "CPI", "actual": "&nbsp;", "consensus": "4.1%", "previous": "4.2%"},
            {"gmt": "08:30", "eventName": "Core CPI", "actual": "0.2%", "consensus": "0.3%", "previous": "0.3%"},
            {"gmt": "10:00", "eventName": "ISM Manufacturing PMI", "actual": "&nbsp;", "consensus": "55", "previous": "55.5"}]
    out = bls.fill_nasdaq_rows(date(2026, 12, 10), rows, datetime(2026, 12, 10, 8, 32, tzinfo=NY))
    assert out[0]["actual"] == "0.3%" and out[0]["source"] == "BLS"      # 전월비
    assert out[1]["actual"] == "4.4%" and out[1]["source"] == "BLS"      # 전년비
    assert out[2]["actual"] == "0.2%" and "source" not in out[2]        # Nasdaq 값 있으면 그대로
    assert out[3]["actual"] == "&nbsp;"                                 # BLS 지표 아님
