"""2026-12-04 고용보고서: Nasdaq이 시간당 임금 전월비·전년비를 같은 이름으로 두 줄 올려
전년비 줄에 전월비 값·이름이 붙었던 문제."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from data import bls, rate_alerts, release_flash

NY = ZoneInfo("America/New_York")


def _rows():
    return [
        {"eventName": "Average Hourly Earnings", "gmt": "08:30", "actual": "&nbsp;", "consensus": "0.3%", "previous": "0.4%"},
        {"eventName": "Average Hourly Earnings", "gmt": "08:30", "actual": "&nbsp;", "consensus": "3.0%", "previous": "3.1%"},
        {"eventName": "Nonfarm Payrolls", "gmt": "08:30", "actual": "&nbsp;", "consensus": "92K", "previous": "165K"},
    ]


def test_bls_fills_mom_and_yoy_rows(monkeypatch):
    t = datetime(2026, 12, 4, 8, 30, tzinfo=NY).isoformat()
    got = {("Average Hourly Earnings m/m", t): "0.2%", ("Average Hourly Earnings y/y", t): "3.2%",
           ("Non-Farm Employment Change", t): "-6K"}
    monkeypatch.setattr(bls, "actuals", lambda events, now: {k: v for k, v in got.items() if k in {(c, s.isoformat()) for c, s in events}})
    rows = bls.fill_nasdaq_rows(date(2026, 12, 4), _rows(), datetime(2026, 12, 4, 8, 32, tzinfo=NY))
    assert [r["actual"] for r in rows] == ["0.2%", "3.2%", "-6K"]


def test_flash_labels_split_mom_yoy():
    rows = _rows()
    labels = release_flash._labels(rows)
    assert labels[id(rows[0])] == "시간당 임금 (전월비)" and labels[id(rows[1])] == "시간당 임금 (전년비)"
    assert labels[id(rows[2])] == "비농업 고용"


def test_rate_alert_release_names_in_korean(monkeypatch):
    rows = [dict(r, actual=a) for r, a in zip(_rows(), ["0.2%", "3.2%", "-6K"])]
    rows.append({"eventName": "Unemployment Rate", "gmt": "08:30", "actual": "4.0%", "consensus": "4.1%", "previous": "4.1%"})
    import data.consensus as cs
    monkeypatch.setattr(cs, "fetch_day", lambda d: rows)
    out = rate_alerts._releases_near(pd.Timestamp("2026-12-04 08:42", tz=NY))
    text = " / ".join(out)
    assert "비농업 고용 -6K (예상 92K)" in text and "실업률 4.0%" in text
    assert "Nonfarm" not in text and "Unemployment" not in text
