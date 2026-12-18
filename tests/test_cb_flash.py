"""🏦 연준·ECB·BOE·BOJ·한은 통화정책 결정 속보: 원 발표처 문장 파싱, 결정 창, 한 번만 보내기."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

from data import cb_flash as cb

KST = ZoneInfo("Asia/Seoul")
DAYS = {"ECB": {date(2026, 12, 17)}, "BOJ": {date(2026, 12, 18)}, "BOK": {date(2027, 1, 15)}}


def test_parse_ecb_hold_and_hike():
    hold = ("<p>The interest rates on the deposit facility, the main refinancing operations and the marginal lending "
            "facility will remain unchanged at 2.50%, 2.65% and 2.90% respectively.</p>")
    hike = ("Accordingly, the interest rates on the deposit facility, the main refinancing operations and the marginal "
            "lending facility will be increased to 2.25%, 2.40% and 2.65% respectively, with effect from 17 June 2026.")
    assert cb.parse_ecb(hold) == {"rate": 2.5, "mro": 2.65, "mlf": 2.9, "dir": 0}
    assert cb.parse_ecb(hike)["dir"] == 1 and cb.parse_ecb(hike)["rate"] == 2.25
    assert cb.parse_ecb("<p>no decision</p>") is None


def test_parse_boj_skips_dissent():
    text = ("decided to set the following guideline:\nThe Bank will encourage the uncollateralized overnight call rate to remain at around 1.25\n"
            "percent.\n[Note] He proposed ... the Bank would encourage the uncollateralized overnight call rate to remain at around 1.5 percent.")
    assert cb.parse_boj(text) == {"rate": 1.25}
    sep = ("the Policy Board of the Bank of Japan decided, by a 7-2 majority vote, to set the following guideline: [Note] "
           "The Bank will encourage the uncollateralized overnight call rate to remain at around 1.25 percent. ... decided, by a "
           "unanimous vote, to change the loan rate ... Voting for the action: UEDA Kazuo. Voting against the action: "
           "ASADA Toichiro and SATO Ayano. Asada Toichiro dissented")
    assert cb.parse_boj(sep) == {"rate": 1.25, "vote": "7–2", "dissent": "Asada·Sato"}
    octo = ("2. Guideline for money market operations (an 8-1 majority vote) [Note] ... The Bank will encourage the "
            "uncollateralized overnight call rate to remain at around 1.25 percent. Voting against the action: TAKATA Hajime.")
    assert cb.parse_boj(octo) == {"rate": 1.25, "vote": "8–1", "dissent": "Takata"}


def test_parse_bok_hike_and_hold():
    hike = "금융통화위원회는 다음 통화정책방향 결정시까지 한국은행 기준금리를 현재의 3.00% 수준에서 3.25% 로 상향 조정하여 통화정책을 운용하기로 하였다 ."
    hold = "금융통화위원회는 다음 통화정책방향 결정시까지 한국은행 기준금리를 현재의 3.00% 수준에서 유지하여 통화정책을 운용하기로 하였다 ."
    assert cb.parse_bok(hike) == {"rate": 3.25, "prev": 3.0, "dir": 1}
    assert cb.parse_bok(hold) == {"rate": 3.0, "prev": 3.0, "dir": 0}


def test_due_windows():
    at = lambda s: datetime.fromisoformat(s).replace(tzinfo=KST)
    assert cb.due(at("2026-12-17 22:20"), DAYS) == [("ECB", date(2026, 12, 17))]   # 14:20 프랑크푸르트
    assert cb.due(at("2026-12-17 22:10"), DAYS) == []                              # 발표 전
    assert cb.due(at("2026-12-18 12:30"), DAYS) == [("BOJ", date(2026, 12, 18))]   # 12:30 도쿄
    assert cb.due(at("2027-01-15 10:01"), DAYS) == [("BOK", date(2027, 1, 15))]
    assert cb.due(at("2027-01-16 10:01"), DAYS) == []                              # 회의일 아님


def test_line_formats():
    ecb = cb.line("ECB", {"rate": 2.75, "mro": 2.9, "mlf": 3.15, "dir": 1}, {"consensus": 2.75, "previous": 2.5})
    assert ecb.startswith("• 유럽중앙은행(ECB) 예금금리 2.75% (25bp 인상) (예상 2.75%) = 부합") and "MRO) 2.90%" in ecb
    assert cb.line("BOJ", {"rate": 1.25}, {}) == "• 일본은행(BOJ) 정책금리 1.25%"
    assert cb.line("BOJ", {"rate": 1.5, "vote": "8–1", "dissent": "Takata"}, {}, last=1.25) == \
        "• 일본은행(BOJ) 정책금리 1.50% (25bp 인상)\n  표결 8–1 · 반대 Takata"        # Nasdaq 이전 없으면 지난번 값
    assert cb.line("BOK", {"rate": 3.25, "prev": 3.0, "dir": 1}, {}) == "• 한국은행 기준금리 3.25% (25bp 인상)"
    fomc = {"rate": 4.0, "lo": 3.75, "vote": "10–2", "dissent": "Cook·Hammack 25bp 인상 주장"}
    assert cb.line("FOMC", fomc, {"consensus": 4.0, "previous": 4.0}) == \
        "• 연준(FOMC) 기준금리 3.75% ~ 4.00% (동결) (예상 3.75% ~ 4.00%) = 부합\n  표결 10–2 · 반대 Cook·Hammack 25bp 인상 주장"


def test_fomc_vote():
    assert cb.fomc_vote({"tally": "by a 12-0 vote", "vote": []}) == ("만장일치", None)
    st = {"tally": "by a 10 – 2 vote", "vote": [
        "Voting against the monetary policy action were Lisa D. Cook and Beth M. Hammack, who preferred to raise the "
        "target range for the federal funds rate by 1/4 percentage point at this meeting."]}
    assert cb.fomc_vote(st) == ("10–2", "Cook·Hammack 25bp 인상 주장")
    mixed = {"tally": "by a 10-2 vote", "vote": [
        "Voting against the action were Jeffrey R. Schmid, who preferred to maintain the target range at this meeting; "
        "and Stephen I. Miran, who preferred to lower it by 1/2 percentage point."]}
    assert cb.fomc_vote(mixed) == ("10–2", "Schmid 동결 주장; Miran 50bp 인하 주장")


def test_fomc_window_and_header():
    NY = ZoneInfo("America/New_York")
    days = {"FOMC": {date(2026, 12, 9)}}
    assert cb.due(datetime(2026, 12, 9, 14, 0, 20, tzinfo=NY), days) == [("FOMC", date(2026, 12, 9))]
    assert cb.due(datetime(2026, 12, 9, 13, 50, tzinfo=NY), days) == []
    assert cb.header("FOMC", date(2026, 12, 9), datetime(2026, 12, 9, 14, 1, tzinfo=NY)) == \
        "<b>🏦 통화정책 결정 · 12/10 04:00 KST</b>"                                   # 발표 시각 기준
    assert cb.header("ECB", date(2026, 12, 17), datetime(2026, 12, 17, 22, 25, tzinfo=KST)).endswith("22:15 KST (+10분)</b>")
    assert cb.header("BOJ", date(2026, 12, 18), datetime(2026, 12, 18, 12, 31, tzinfo=KST)) == \
        "<b>🏦 통화정책 결정 · 12/18 12:31 KST</b>"                                   # 발표 시각 없음 → 받은 시각


def test_check_sends_once(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "STATE", tmp_path / "s.json")
    now = datetime(2026, 12, 18, 12, 40, tzinfo=KST)
    sent, calls = [], {"n": 0}

    def boj(day):
        calls["n"] += 1
        return {"rate": 1.5}
    kw = dict(send=sent.append, fetch={"BOJ": boj}, days=DAYS, nasdaq=lambda b, d: {"consensus": 1.5, "previous": 1.25})
    assert len(cb.check(now, **kw)) == 1 and "일본은행(BOJ) 정책금리 1.50% (25bp 인상) (예상 1.50%) = 부합" in sent[0]
    assert sent[0].startswith("<b>🏦 통화정책 결정 · 12/18 12:40 KST</b>")
    import json
    assert json.loads(cb.STATE.read_text())["last"]["BOJ"] == 1.5                 # 다음 결정의 이전값
    assert cb.check(now, **kw) == [] and calls["n"] == 1                           # 이미 보냄 → 조회도 안 함


def test_check_waits_until_published(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "STATE", tmp_path / "s.json")
    now = datetime(2026, 12, 17, 22, 16, tzinfo=KST)
    sent = []
    assert cb.check(now, send=sent.append, fetch={"ECB": lambda d: None}, days=DAYS, nasdaq=lambda b, d: {}) == []
    assert sent == []


def test_parse_boe_title_vote_and_placeholder():
    page = ("<html><head><title>Bank rate increased to 4% - November 2026 Monetary Policy Summary and Minutes | Bank of England"
            "</title></head><body>Published on 05 November 2026 ... the Monetary Policy Committee (MPC) voted by a majority "
            "of 8–1 to increase Bank Rate by 0.25 percentage points, to 4%. Current Bank Rate 4%</body></html>")
    assert cb.parse_boe(page, date(2026, 11, 5)) == {"rate": 4.0, "dir": 1, "vote": "8–1"}
    assert cb.parse_boe(page, date(2026, 12, 17)) is None                         # 지난 회의 페이지
    hold = page.replace("increased to 4%", "maintained at 3.75%").replace("by a majority of 8–1", "unanimously")
    assert cb.parse_boe(hold, date(2026, 11, 5)) == {"rate": 3.75, "dir": 0, "vote": "만장일치"}
    placeholder = ("<title>Monetary Policy Summary and minutes of the Monetary Policy Committee meeting - December 2026 "
                   "(to be published at 12pm) | Bank of England</title> Current Bank Rate 4% Bank rate increased to 4%")
    assert cb.parse_boe(placeholder, date(2026, 12, 17)) is None


def test_boe_window_and_line():
    days = {"BOE": {date(2026, 12, 17)}}
    assert cb.due(datetime(2026, 12, 17, 21, 5, tzinfo=KST), days) == [("BOE", date(2026, 12, 17))]  # 12:05 런던
    assert cb.due(datetime(2026, 12, 17, 20, 55, tzinfo=KST), days) == []
    assert cb.line("BOE", {"rate": 4.0, "dir": 0, "vote": "7–2"}, {"consensus": 4.0, "previous": 4.0}) == \
        "• 영란은행(BOE) 기준금리 4.00% (동결) (예상 4.00%) = 부합\n  표결 7–2"


def test_nasdaq_row_fomc_falls_back_to_us_calendar(tmp_path, monkeypatch):
    from data import consensus
    monkeypatch.setattr(cb, "NASDAQ_DIR", tmp_path)
    monkeypatch.setattr(consensus, "BACKOFF", tmp_path / "backoff.json")

    class Empty:
        def raise_for_status(self): pass
        def json(self): return {"data": {"rows": []}}
    monkeypatch.setattr(cb.requests, "get", lambda *a, **k: Empty())
    us = [{"eventName": "Fed Interest Rate Decision", "consensus": "4.25%", "previous": "4.00%"}]
    now = datetime(2026, 12, 9, 14, 1, tzinfo=ZoneInfo("America/New_York"))
    assert cb.nasdaq_row("FOMC", date(2026, 12, 9), now, fetch_us=lambda d: us) == {"consensus": 4.25, "previous": 4.0}
    assert cb.nasdaq_row("ECB", date(2026, 12, 17), now, fetch_us=lambda d: us) == {}
