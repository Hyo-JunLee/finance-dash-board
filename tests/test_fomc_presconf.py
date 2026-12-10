from datetime import date, datetime

from data import fomc_presconf as fp
from data.fed_comms import KST

PRELIM = """December 9, 2026 Chairman Warsh’s Press Conference PRELIMINARY
Transcript of Chairman Warsh’s Press Conference Opening Statement
December 9, 2026
CHAIRMAN WARSH. Good day. The FOMC decided to raise the federal funds rate by
¼ percentage point to 4 to 4¼ percent. Inflation remains elevated—
owing to energy.
Page 1 of 2
December 9, 2026 Chairman Warsh’s Press Conference PRELIMINARY
We will deliver price stability. Thank you.
Page 2 of 2
"""
QA = PRELIM.replace("PRELIMINARY", "FINAL") + """MICHELLE SMITH. Colby.
COLBY SMITH. Thank you. Colby Smith with the New York Times. Will you raise rates again in January, given that inflation has not come down at all this year?
CHAIRMAN WARSH. We will decide meeting by meeting. Nothing is off the table.
MICHELLE SMITH. Steve.
STEVE LIESMAN. Thanks.
CHAIRMAN WARSH. Thank you.
"""


def test_parse_prelim_opening_only():
    doc = fp.parse(PRELIM)
    assert doc["status"] == "PRELIMINARY"
    opening, qa = fp.split_turns(doc["turns"])
    assert "4 to 4-1/4 percent" in opening and "1/4 percentage point" in opening
    assert "elevated—owing" in opening and "price stability" in opening
    assert "Page" not in opening and "PRELIMINARY" not in opening
    assert qa == [] and not fp.has_qa(qa)


def test_parse_final_with_qa():
    doc = fp.parse(QA)
    assert doc["status"] == "FINAL"
    opening, qa = fp.split_turns(doc["turns"])
    assert opening.startswith("Good day.")
    assert qa[0] == ("MICHELLE SMITH", "Colby.") and fp.has_qa(qa)


class _Resp:
    def __init__(self, status=200, lm="x"):
        self.status_code, self.headers, self.content = status, {"Last-Modified": lm}, b"%PDF"

    def raise_for_status(self):
        pass


def _run(monkeypatch, tmp_path, text, now, lm="x"):
    monkeypatch.setattr(fp, "STORE", tmp_path / "pc.json")
    monkeypatch.setattr(fp, "pdf_text", lambda content: text)
    monkeypatch.setattr(fp, "summarize_opening", lambda d, op: {"headline": "개회", "tone": "매파적", "points": ["p"],
                                                               "projections": "", "quotes": [], "implication": ""})
    monkeypatch.setattr(fp, "summarize_qa", lambda d, qa, o: {"headline": "문답", "tone": "중립", "qas": [],
                                                             "surprise": "", "implication": ""})
    sent = []
    fp.check([date(2026, 12, 9)], send=sent.append, now=now, fetch=lambda url: _Resp(lm=lm))
    return sent


def test_check_sends_opening_then_qa(monkeypatch, tmp_path):
    early = datetime(2026, 12, 10, 4, 20, tzinfo=KST)  # 14:20 ET: 회견 전
    assert _run(monkeypatch, tmp_path, PRELIM, early) == []
    t = datetime(2026, 12, 10, 6, 0, tzinfo=KST)
    sent = _run(monkeypatch, tmp_path, PRELIM, t)
    assert len(sent) == 1 and "개회 발언" in sent[0] and "FOMCpresconf20261209.pdf" in sent[0]
    assert _run(monkeypatch, tmp_path, PRELIM, t) == []  # 같은 파일이면 다시 안 보냄
    sent = _run(monkeypatch, tmp_path, QA, datetime(2026, 12, 11, 6, 0, tzinfo=KST), lm="y")
    assert len(sent) == 1 and "질의응답" in sent[0]
    rec = fp._load(fp.STORE, {})["2026-12-09"]
    assert set(rec["seen"]) == {"PRELIMINARY", "FINAL"}


def test_check_404(monkeypatch, tmp_path):
    monkeypatch.setattr(fp, "STORE", tmp_path / "pc.json")
    assert fp.check([date(2026, 12, 9)], now=datetime(2026, 12, 10, 6, 0, tzinfo=KST),
                    fetch=lambda url: _Resp(status=404)) is None
