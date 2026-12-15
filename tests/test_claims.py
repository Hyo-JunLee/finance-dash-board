"""실업수당 청구: FRED 최신 관측이 이번 발표 주일 때만 Nasdaq 빈칸을 채움."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from data import claims

NY = ZoneInfo("America/New_York")


def test_week_ending():
    assert claims.week_ending(date(2026, 12, 10)) == date(2026, 12, 5)        # 목 → 직전 토
    assert claims.week_ending(date(2026, 12, 10), 1) == date(2026, 11, 28)    # 계속 청구는 1주 전
    assert claims.week_ending(date(2026, 11, 25)) == date(2026, 11, 21)       # 추수감사절 주 수요일 발표


def _rows():
    return [{"gmt": "08:30", "eventName": "Initial Jobless Claims", "actual": "&nbsp;"},
            {"gmt": "08:30", "eventName": "Continuing Jobless Claims", "actual": " "},
            {"gmt": "08:30", "eventName": "Jobless Claims 4-Week Avg.", "actual": ""}]


def test_fill_from_fred(tmp_path, monkeypatch):
    monkeypatch.setattr(claims, "STORE", tmp_path / "c.json")
    obs = {"ICSA": ("2026-12-05", "193000"), "CCSA": ("2026-11-28", "1661000"), "IC4WSA": ("2026-12-05", "191750")}
    get = lambda path, series_id, **kw: {"observations": [{"date": obs[series_id][0], "value": obs[series_id][1]}]}
    out = claims.fill_nasdaq_rows(date(2026, 12, 10), _rows(), datetime(2026, 12, 10, 8, 35, tzinfo=NY), get=get)
    assert [r["actual"] for r in out] == ["193K", "1,661K", "191.75K"] and out[0]["source"] == "FRED"


def test_old_week_not_used(tmp_path, monkeypatch):
    monkeypatch.setattr(claims, "STORE", tmp_path / "c.json")
    get = lambda path, series_id, **kw: {"observations": [{"date": "2026-11-28", "value": "200000"}]}  # 아직 지난주 값
    out = claims.fill_nasdaq_rows(date(2026, 12, 10), _rows()[:1], datetime(2026, 12, 10, 8, 31, tzinfo=NY), get=get)
    assert out[0]["actual"] == "&nbsp;" and "source" not in out[0]
