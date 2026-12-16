"""⚡ 발표 속보: 중요 지표만, 한 번만, 전월비/전년비 구분, 오래된 건 안 보냄."""
from datetime import datetime

import data.consensus as dc
import data.release_flash as rf

NY = rf.NY
ROWS = [{"gmt": "8:30", "eventName": "CPI", "actual": "0.4%", "consensus": "0.3%", "previous": "0.3%"},
        {"gmt": "8:30", "eventName": "CPI", "actual": "3.0%", "consensus": "3.0%", "previous": "2.9%"},
        {"gmt": "8:30", "eventName": "Initial Jobless Claims", "actual": "210K", "consensus": "215K", "previous": "220K"},
        {"gmt": "10:00", "eventName": "ISM Manufacturing PMI", "actual": "&nbsp;", "consensus": "55.0", "previous": "55.5"}]


def _setup(tmp_path, monkeypatch, rows):
    monkeypatch.setattr(rf, "STATE", tmp_path / "flash.json")
    monkeypatch.setattr(dc, "fetch_day", lambda d: rows)


def test_flash_once_with_labels(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, ROWS)
    sent, posted = [], []
    rf.check(datetime(2026, 12, 10, 8, 31, tzinfo=NY), send=sent.append, channel=posted.append, url="http://x:8501")
    assert len(sent) == 1 and "8501" in sent[0] and "8501" not in posted[0]
    assert "CPI (전월비) 0.4% (예상 0.3% · 이전 0.3%) ▲상회" in sent[0]
    assert "CPI (전년비) 3.0% (예상 3.0% · 이전 2.9%) = 부합" in sent[0]
    assert "• 신규 실업수당 청구 210K (예상 215K · 이전 220K) ▼하회" in sent[0]  # 2026-12 속보 대상에 추가
    rf.check(datetime(2026, 12, 10, 8, 32, tzinfo=NY), send=sent.append)
    assert len(sent) == 1                                                   # 다시 안 보냄


def test_late_indicator_sent_separately_and_stale_skipped(tmp_path, monkeypatch):
    rows = [dict(r) for r in ROWS]
    _setup(tmp_path, monkeypatch, rows)
    sent = []
    rf.check(datetime(2026, 12, 10, 10, 1, tzinfo=NY), send=sent.append)
    assert sent == []                                       # 8:30은 60분 지남, ISM은 아직 빔
    rows[3]["actual"] = "54.1"
    rf.check(datetime(2026, 12, 10, 10, 40, tzinfo=NY), send=sent.append)
    assert len(sent) == 1 and "ISM 제조업 PMI 54.1 (예상 55.0 · 이전 55.5) ▼하회" in sent[0]


def test_window():
    assert rf.in_window(datetime(2026, 12, 10, 8, 30, tzinfo=NY))
    assert not rf.in_window(datetime(2026, 12, 10, 13, 0, tzinfo=NY))
    assert not rf.in_window(datetime(2026, 12, 12, 9, 0, tzinfo=NY))      # 토요일


def test_jobs_report_includes_wages(tmp_path, monkeypatch):
    rows = [{"gmt": "08:30", "eventName": "Nonfarm Payrolls", "actual": "165K", "consensus": "65K", "previous": "60K"},
            {"gmt": "08:30", "eventName": "Unemployment Rate", "actual": "4.1%", "consensus": "4.2%", "previous": "4.2%"},
            {"gmt": "08:30", "eventName": "Average Hourly Earnings", "actual": "0.4%", "consensus": "0.3%", "previous": "0.3%"},
            {"gmt": "08:30", "eventName": "Average Hourly Earnings (YoY)", "actual": "3.8%", "consensus": "3.7%", "previous": "3.7%"},
            {"gmt": "08:30", "eventName": "Participation Rate", "actual": "62.4%", "consensus": "", "previous": "62.4%"}]
    _setup(tmp_path, monkeypatch, rows)
    sent = []
    rf.check(datetime(2026, 11, 6, 8, 31, tzinfo=NY), send=sent.append)
    assert "시간당 임금 (전월비) 0.4% (예상 0.3% · 이전 0.3%) ▲상회" in sent[0]
    assert "시간당 임금 (전년비) 3.8%" in sent[0] and "Participation" not in sent[0]


def test_adp_and_sp_pmi_in_flash():
    assert {"adp nonfarm employment change", "s&p global services pmi"} <= rf.EXTRA
    assert rf.in_window(datetime(2026, 12, 2, 8, 15, tzinfo=NY))   # ADP 08:15 ET


def test_missing_actual_warns_once_personal_only(tmp_path, monkeypatch):
    rows = [{"gmt": "8:30", "eventName": "Retail Sales", "actual": "&nbsp;", "consensus": "0.0%", "previous": "0.2%"},
            {"gmt": "8:30", "eventName": "Retail Control", "actual": "0.7%", "consensus": "0.4%", "previous": "0.6%"}]
    _setup(tmp_path, monkeypatch, rows)
    monkeypatch.setattr(rf, "_recent_error", lambda mod, minutes=30: "문장 못 읽음: Advance estimates …" if mod == "census" else "")
    sent, posted = [], []
    rf.check(datetime(2026, 12, 16, 8, 35, tzinfo=NY), send=sent.append, channel=posted.append)
    assert len(sent) == 1 and "⚠" not in sent[0] and "소매판매 컨트롤 그룹 0.7%" in sent[0]  # 10분 전: 경고 없음
    rf.check(datetime(2026, 12, 16, 8, 41, tzinfo=NY), send=sent.append, channel=posted.append)
    assert len(sent) == 2 and sent[1].startswith("<b>⚠ 실제치 미수신 · 12/16 22:30 KST 발표</b>")
    assert "• 소매판매 — Census" in sent[1] and "문장 못 읽음" in sent[1] and len(posted) == 1  # 채널엔 경고 안 감
    rf.check(datetime(2026, 12, 16, 8, 50, tzinfo=NY), send=sent.append)
    assert len(sent) == 2                                                    # 경고는 한 번만
    rows[0]["actual"] = "0.0%"
    rf.check(datetime(2026, 12, 16, 8, 55, tzinfo=NY), send=sent.append)
    assert len(sent) == 3 and "소매판매 0.0%" in sent[2]                     # 늦게 들어오면 속보는 그대로


def test_dual_labels_with_duplicate_rows():
    rows = [{"eventName": "Average Hourly Earnings", "previous": "0.4%"},
            {"eventName": "Average Hourly Earnings", "previous": "3.2%"},
            {"eventName": "Average Hourly Earnings", "previous": "0.4%"}]
    lab = rf._labels(rows)
    assert [lab[id(r)] for r in rows] == ["시간당 임금 (전월비)", "시간당 임금 (전년비)", "시간당 임금 (전월비)"]
