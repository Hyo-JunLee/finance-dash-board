"""데이터 상태: 새로 나빠진·회복된 소스만 알림 (맥 + 텔레그램 개인 봇), 알림 작업 종료 코드 점검."""
import pandas as pd

from data import health as h


def _df(**st):
    return pd.DataFrame([{"소스": k, "상태": v, "설명": f"{k} 설명"} for k, v in st.items()])


def test_alert_changes_sends_telegram_once(tmp_path, monkeypatch):
    monkeypatch.setattr(h, "STATE_FILE", tmp_path / "s.json")
    mac, tg = [], []
    monkeypatch.setattr(h, "notify", lambda t, m: mac.append(m))
    monkeypatch.setattr(h, "telegram", tg.append)
    assert h.alert_changes(_df(ADP=h.OK, BLS=h.OK)) == [] and tg == []
    h.alert_changes(_df(ADP=h.WARN, BLS=h.OK))
    assert len(tg) == 1 and tg[0].startswith("🩺 데이터 상태") and "ADP" in tg[0] and len(mac) == 1
    h.alert_changes(_df(ADP=h.WARN, BLS=h.OK))          # 같은 장애 → 다시 안 보냄
    assert len(tg) == 1
    h.alert_changes(_df(ADP=h.OK, BLS=h.OK))
    assert len(tg) == 2 and "회복: ADP" in tg[1]


def test_alert_jobs_exit_codes(monkeypatch):
    outs = {"alerts": "state = not running\n\tlast exit code = 0\n", "flash": "\tlast exit code = 1\n"}
    monkeypatch.setattr(h.subprocess, "run", lambda args, **k: type("R", (), {"stdout": outs[args[2].rsplit("-", 1)[1]]})())
    r = h.check_alert_jobs()
    assert r["상태"] == h.WARN and "종료 코드 1" in r["설명"]
    outs["flash"] = ""
    assert h.check_alert_jobs()["상태"] == h.FAIL
