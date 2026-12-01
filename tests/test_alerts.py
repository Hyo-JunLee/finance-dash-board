"""휴대폰 알림: 시간대 제한 없이 보내고, 같은 항목은 하루 한 번."""
from datetime import datetime

import pandas as pd

import alerts


def _snap(z=-2.5):
    return {"label": "나스닥", "kind": "index", "last": 23000.0, "chg": -500.0, "pct": -2.1, "z": z,
            "asof": pd.Timestamp("2026-11-27 06:00")}


def test_check_dedupes_and_respects_quiet_hours(tmp_path, monkeypatch):
    import data.market as mk
    monkeypatch.setattr(alerts, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(mk, "SUMMARY_ITEMS", {"ndx": None, "spx": None})
    monkeypatch.setattr(mk, "get_snapshot", lambda k: _snap() if k == "ndx" else _snap(z=0.3))
    sent = []
    monkeypatch.setattr(alerts, "send", sent.append)

    alerts.check(datetime(2026, 11, 27, 3, 0))   # 새벽에도 바로 보냄
    assert len(sent) == 1 and "나스닥 이례적 하락 -2.10%" in sent[0] and "2.5배" in sent[0]
    alerts.check(datetime(2026, 11, 27, 3, 10))  # 같은 날 같은 항목: 다시 안 보냄
    assert len(sent) == 1


def test_check_also_posts_to_channel_without_url(tmp_path, monkeypatch):
    import data.market as mk
    monkeypatch.setattr(alerts, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(alerts, "DASHBOARD_URL", "http://100.0.0.1:8501")
    monkeypatch.setattr(mk, "SUMMARY_ITEMS", {"ndx": None})
    monkeypatch.setattr(mk, "get_snapshot", lambda k: _snap())
    sent, posted = [], []
    monkeypatch.setattr(alerts, "send", sent.append)
    alerts.check(datetime(2026, 11, 27, 3, 0), channel=posted.append)
    assert "8501" in sent[0] and len(posted) == 1
    assert "나스닥 이례적 하락" in posted[0] and "8501" not in posted[0]


def test_rate_alert_channel_without_url(tmp_path, monkeypatch):
    import data.rate_alerts as ra
    import data.rates as rt
    import data.release_insight as ri
    monkeypatch.setattr(ra, "STATE", tmp_path / "rate.json")
    monkeypatch.setattr(ri, "_cnbc_intraday", lambda s: pd.Series(dtype=float))
    monkeypatch.setattr(rt, "get_cnbc_prev_close", lambda syms: {})
    monkeypatch.setattr(ra, "evaluate", lambda *a: [{"kind": "day", "sym": "US10Y", "day": 9.0, "fast": 0.0,
                                                     "last": 4.5, "level": 8}])
    monkeypatch.setattr(ra, "message", lambda events, snap, now, url="": "📈 10년 +9bp" + url)
    sent, posted = [], []
    ra.check_and_send(sent.append, "http://x:8501", channel=posted.append)
    assert sent == ["📈 10년 +9bp\n\n📊 http://x:8501"] and posted == ["📈 10년 +9bp"]
