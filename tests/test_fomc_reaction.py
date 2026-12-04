from datetime import date, datetime

import pandas as pd

from data import fed_comms as fc
from data import rate_alerts

D = date(2026, 12, 9)


def test_short_line():
    lines = ["- 미 2년물: 4.800% → 4.769% (-3.1bp)", "- S&P 500 선물: 6,800.00 → 6,834.00 (+0.50%)"]
    assert fc._short(lines) == "2년 -3.1bp · S&P 선물 +0.50%"


def test_check_reaction_after_press_conference_once(tmp_path, monkeypatch):
    monkeypatch.setattr(fc, "REACTION_STORE", tmp_path / "r.json")
    monkeypatch.setattr(fc, "fomc_reaction", lambda d: {"성명서 30분": "2년 -3.1bp"})
    sent = []
    at = lambda h, m, day=9: datetime(2026, 12, day, h, m, tzinfo=fc.NY)  # noqa: E731
    assert fc.check_reaction([D], send=sent.append, now=at(14, 40)) is None      # 기자회견 중
    assert fc.check_reaction([D], send=sent.append, now=at(15, 40)) is not None  # 끝난 뒤
    assert fc.check_reaction([D], send=sent.append, now=at(15, 50)) is None      # 한 번만
    assert len(sent) == 1 and sent[0].startswith("<b>🏛️ FOMC 시장 반응 (12/09 결정")
    assert "성명서 30분 (03:55 → 04:25)" in sent[0]                              # 한국 시각 (겨울: +14시간)


def test_check_reaction_too_late_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(fc, "REACTION_STORE", tmp_path / "r.json")
    monkeypatch.setattr(fc, "fomc_reaction", lambda d: {"성명서 30분": "2년 -3.1bp"})
    assert fc.check_reaction([D], now=datetime(2026, 12, 10, 12, 0, tzinfo=fc.NY)) is None


def test_rate_alert_fomc_decision_korean_and_first(monkeypatch):
    rows = [{"eventName": "Atlanta Fed GDPNow", "gmt": "13:50", "actual": "3.3%", "consensus": ""},
            {"eventName": "Fed Interest Rate Decision", "gmt": "14:00", "actual": "4.25%", "consensus": "4.25%"}]
    import data.consensus as cs
    monkeypatch.setattr(cs, "fetch_day", lambda d: rows)
    out = rate_alerts._releases_near(pd.Timestamp("2026-12-09 14:10", tz="America/New_York"))
    assert out[0] == "04:00 연준 기준금리 (상단) 4.25% (예상 4.25%)" and "애틀랜타 연은 GDPNow" in out[1]
