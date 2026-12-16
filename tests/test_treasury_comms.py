"""🇺🇸 베센트 재무장관 공식 발언: 목록 거르기·본문·메시지·첫 실행."""
import json

from data import treasury_comms as tc

LIST = {"items": [
    {"datetime": "2026-12-08T15:30:00Z", "title": "Remarks from Secretary of the Treasury Scott Bessent on Operation Economic Outcast",
     "subcategory": {"slug": "statements-remarks"}, "url": "/news/press-releases/sb0707/"},
    {"datetime": "2026-12-08T14:30:00Z", "title": "Operation Economic Outcast Targets Major Oil Network",
     "subcategory": {}, "url": "/news/press-releases/sb0706/"},
    {"datetime": "2026-12-03T14:50:00Z", "title": "READOUT: Secretary of the Treasury Scott Bessent&#8217;s Call with Japanese Minister",
     "subcategory": {"slug": "readouts"}, "url": "/news/press-releases/sb0703/"},
    {"datetime": "2026-12-02T10:00:00Z", "title": "Remarks by Deputy Secretary Faulkender at a Conference",
     "subcategory": {"slug": "statements-remarks"}, "url": "/news/press-releases/sb0690/"},
]}


def test_parse_list_only_bessent_official():
    got = tc.parse_list(LIST)
    assert [g["link"].rsplit("/", 2)[1] for g in got] == ["sb0707", "sb0703"]  # 제재 발표·차관 발언 제외
    assert [tc.kind_ko(g) for g in got] == ["발언", "통화·회담 요약"]
    assert got[1]["title"].startswith("READOUT: Secretary of the Treasury Scott Bessent’s")


def test_body_text_stops_at_end_mark():
    page = ("<p>menu</p><div class='field--name-field-news-body'><p>As prepared for delivery.</p>"
            "<p>Iran has&nbsp;no oil <b>on the water</b>.</p><p>###</p><p>Footer</p></div>")
    assert tc.body_text(page) == "As prepared for delivery.\n\nIran has no oil on the water ."


def test_telegram_text():
    s = {"kind": "통화·회담 요약", "areas": ["달러·환율"], "headline": "베센트, 일본 재무상과 엔화 흐름 논의",
         "summary": ["엔화 전망과 외환시장 동향을 논의했음."], "quote": {"en": "", "ko": ""},
         "implication": "달러/엔에 대한 경계가 이어질 수 있음.", "link": "https://home.treasury.gov/news/press-releases/sb0703/"}
    assert tc.telegram_text(s) == ("<b>■ 베센트 재무장관 통화·회담 요약 · 달러·환율</b>\n\n"
                                   "- 엔화 전망과 외환시장 동향을 논의했음\n\n"
                                   "🔗 https://home.treasury.gov/news/press-releases/sb0703/")
    s["points"] = ["가토 재무상과 엔화 흐름을 논의했다고 밝힘", "과도한 변동성은 \"바람직하지 않다\"는 데 공감했다고 함"]
    assert tc.telegram_text(s).split("\n\n")[1] == ("- 가토 재무상과 엔화 흐름을 논의했다고 밝힘\n"
                                                    "- 과도한 변동성은 \"바람직하지 않다\"는 데 공감했다고 함")


def test_check_first_run_marks_only_then_sends_relevant(monkeypatch, tmp_path):
    monkeypatch.setattr(tc, "STORE", tmp_path / "t.json")
    items = tc.parse_list(LIST)
    monkeypatch.setattr(tc, "recent", lambda: items)
    sent = []
    assert tc.check(send=sent.append) == [] and sent == []  # 처음엔 표시만
    assert len(json.loads((tmp_path / "t.json").read_text())["seen"]) == 2
    new = {"title": "Statement from Secretary of the Treasury Scott Bessent on Tariffs", "link": "x/sb0710/",
           "time": "2026-12-09T15:00:00Z", "sub": "statements-remarks"}
    party = {**new, "title": "Statement from Secretary Bessent Congratulating Alaska", "link": "x/sb0711/"}
    monkeypatch.setattr(tc, "recent", lambda: items + [new, party])
    monkeypatch.setattr(tc, "analyze", lambda it: {**it, "kind": tc.kind_ko(it), "headline": it["title"], "summary": [],
                                                   "areas": [], "implication": "", "quote": {"en": "", "ko": ""},
                                                   "market_relevant": "Tariffs" in it["title"]})
    done = tc.check(send=sent.append)
    assert len(done) == 2 and len(sent) == 1 and "Tariffs" in sent[0]  # 시장 무관한 글은 저장만
    assert tc.check(send=sent.append) == []  # 이미 본 글은 다시 안 함
