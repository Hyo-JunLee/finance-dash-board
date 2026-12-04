import json
"""발표 해석: 중요 지표 묶음 찾기, 30분 뒤 한 번만 실행, 입력에 없는 숫자 거르기."""
from datetime import date, datetime

import data.release_insight as ri

ROWS = [{"gmt": "8:30", "eventName": "Core PCE Price Index", "actual": "0.3%", "consensus": "0.3%", "previous": "0.3%"},
        {"gmt": "8:30", "eventName": "Initial Jobless Claims", "actual": "189K", "consensus": "201K", "previous": "202K"},
        {"gmt": "10:00", "eventName": "New Home Sales", "actual": "700K", "consensus": "690K", "previous": "680K"},
        {"gmt": "14:00", "eventName": "CPI", "actual": "&nbsp;", "consensus": "0.3%", "previous": "0.2%"}]
DAY = date(2026, 11, 25)


def test_release_slots_only_with_released_key_indicator():
    slots = ri.release_slots(ROWS, DAY)
    assert [ri.slot_key(t) for t, _ in slots] == ["2026-11-25 08:30 ET"]   # 10:00 중요 지표 없음, 14:00 아직 미발표
    assert len(slots[0][1]) == 2                                            # 같은 시각 행은 함께 넘김


def test_unknown_numbers_and_drop():
    facts = "근원 PCE 0.3% 예상 0.3% 10년물 4.850% → 4.836% (-1.4bp)"
    assert ri.unknown_numbers("근원 PCE 0.3%로 부합함. 10년물 4.85%에서 1.4bp 내림.", facts) == set()
    assert ri.unknown_numbers("12월 인하 확률 65%로 내려감.", facts) == {"12", "65"}
    assert ri.drop_sentences("근원 PCE 부합함. 인하 확률 65%로 내려감.", {"65"}) == "근원 PCE 부합함."


def test_check_and_run_waits_30min_and_runs_once(tmp_path, monkeypatch):
    monkeypatch.setattr(ri, "STORE", tmp_path / "s.json")
    monkeypatch.setattr(ri, "HISTORY", tmp_path / "h.jsonl")
    import data.consensus as dc
    monkeypatch.setattr(dc, "fetch_day", lambda d: ROWS if d == DAY else [])
    monkeypatch.setattr(ri, "market_reaction", lambda t: [])
    monkeypatch.setattr(ri, "build_facts", lambda t, g, r, fed=None, detail=None: "facts")
    monkeypatch.setattr(ri, "fed_reaction", lambda t, after: [])
    monkeypatch.setattr(ri, "detail_reaction", lambda t, rows: [])
    monkeypatch.setattr(ri, "flash_sent", lambda slot: True)
    calls, sent = [], []
    monkeypatch.setattr(ri, "interpret", lambda f: (calls.append(f) or {"headline": "h", "result": "r", "meaning": "m",
                                                                         "fed": "f", "market": "k"}, {}))
    ny = lambda h, m: datetime(2026, 11, 25, h, m, tzinfo=ri.NY)
    assert ri.check_and_run(ny(8, 50), send=sent.append) == []             # 30분 전
    posted = []
    assert len(ri.check_and_run(ny(9, 5), send=sent.append, channel=posted.append)) == 1  # 30분 지남 → 실행
    assert posted == sent                                                   # 내 채널에도 같은 해석
    assert ri.check_and_run(ny(9, 15), send=sent.append) == []             # 이미 함
    assert len(calls) == 1 and sent[0].split("\n", 1)[1].startswith("<b>근원 PCE 물가 0.3% (예상 0.3% · 이전 0.3%) = 부합</b>\n")  # 제목 다음 줄 = 발표 숫자
    assert ri.load()[0]["slot"] == "2026-11-25 08:30 ET"


def test_close_reaction_added_once_after_us_close(tmp_path, monkeypatch):
    monkeypatch.setattr(ri, "STORE", tmp_path / "s.json")
    monkeypatch.setattr(ri, "HISTORY", tmp_path / "h.jsonl")
    import data.consensus as dc
    monkeypatch.setattr(dc, "fetch_day", lambda d: [])
    ins = {"slot": "2026-11-25 08:30 ET", "when_kst": "11/25 22:30", "headline": "h",
           "facts": "발표 전후 30분 시장 반응 (…):\n- 미 10년물: 4.850% → 4.836% (-1.4bp)\n\n참고: 목표 2%"}
    (tmp_path / "s.json").write_text(__import__("json").dumps([ins]))
    seen = {}
    monkeypatch.setattr(ri, "market_reaction", lambda t, minutes=30, until=None: seen.setdefault("until", until) and
                        ["- 미 10년물: 4.850% → 4.900% (+5.0bp)"])
    monkeypatch.setattr(ri, "fed_reaction", lambda t, after: ["- 12/09 회의 인상 확률: 60% → 75% (+15%p) · 그 회의까지 누적 +15bp → +19bp"])
    monkeypatch.setattr(ri, "detail_reaction", lambda t, rows: [])
    monkeypatch.setattr(ri, "flash_sent", lambda slot: True)
    monkeypatch.setattr(ri, "interpret_close", lambda f: (seen.setdefault("facts", f), "30분 뒤보다 상승폭이 커짐.")[1])
    sent = []
    ri.check_and_run(datetime(2026, 11, 25, 16, 0, tzinfo=ri.NY), send=sent.append)   # 16:20 전 → 아직
    assert "close" not in ri.load()[0]
    ri.check_and_run(datetime(2026, 11, 25, 16, 25, tzinfo=ri.NY), send=sent.append)
    ri.check_and_run(datetime(2026, 11, 25, 16, 35, tzinfo=ri.NY), send=sent.append)  # 이미 덧붙임 → 다시 안 함
    assert ri.load()[0]["close"]["text"] == "30분 뒤보다 상승폭이 커짐." and len(sent) == 1
    assert seen["until"].hour == 16 and "-1.4bp" in seen["facts"] and "+5.0bp" in seen["facts"]
    assert "FOMC 회의별 확률 (발표 5분 전 → 장 마감)" in seen["facts"] and "60% → 75%" in seen["facts"]
    assert "확률" not in sent[0].split("\n\n")[0]                       # 표(30분 뒤 → 마감)에는 확률 줄이 섞이지 않음
    assert sent[0].startswith("<b>장 마감 · ") and "발표 30분 뒤 → 장 마감" in sent[0] and "+5.0bp" in sent[0]


def test_insight_age_and_fresh_rule():
    import pandas as pd
    import ui
    ins = {"slot": "2026-11-25 08:30 ET"}
    assert ui.insight_age(ins, pd.Timestamp("2026-11-25 23:00", tz="Asia/Seoul")) == 0
    assert ui.insight_age(ins, pd.Timestamp("2026-11-26 09:00", tz="Asia/Seoul")) == 1
    assert ui._age_label(8) == "8일 전"


def test_waits_for_other_key_indicator_up_to_90min(tmp_path, monkeypatch):
    """JOLTS만 나오고 ISM이 아직 비어 있으면 기다렸다가 함께 해석 (90분 넘으면 있는 것만)."""
    monkeypatch.setattr(ri, "STORE", tmp_path / "s.json")
    monkeypatch.setattr(ri, "HISTORY", tmp_path / "h.jsonl")
    rows = [{"gmt": "10:00", "eventName": "JOLTS Job Openings", "actual": "7.74M", "consensus": "7.44M", "previous": "7.52M"},
            {"gmt": "10:00", "eventName": "ISM Manufacturing PMI", "actual": "&nbsp;", "consensus": "55.0", "previous": "55.5"}]
    import data.consensus as dc
    monkeypatch.setattr(dc, "fetch_day", lambda d: rows if d == DAY else [])
    monkeypatch.setattr(ri, "market_reaction", lambda t: [])
    monkeypatch.setattr(ri, "build_facts", lambda t, g, r, fed=None, detail=None: "facts")
    monkeypatch.setattr(ri, "fed_reaction", lambda t, after: [])
    monkeypatch.setattr(ri, "detail_reaction", lambda t, rows: [])
    monkeypatch.setattr(ri, "flash_sent", lambda slot: True)
    monkeypatch.setattr(ri, "interpret", lambda f: ({"headline": "h", "result": "r", "meaning": "m", "fed": "f",
                                                     "market": "k"}, {}))
    ny = lambda h, m: datetime(2026, 11, 25, h, m, tzinfo=ri.NY)
    assert ri.check_and_run(ny(10, 35)) == []          # ISM 대기
    rows[1]["actual"] = "54.1"
    assert len(ri.check_and_run(ny(10, 45))) == 1      # 둘 다 나옴 → 실행
    monkeypatch.setattr(ri, "STORE", tmp_path / "s2.json")
    rows[1]["actual"] = "&nbsp;"
    assert len(ri.check_and_run(ny(11, 31))) == 1      # 90분 지나면 있는 것만으로


def test_telegram_text_escapes_html():
    ins = {"events": ["Core PCE Price Index MoM"], "headline": "물가 < 예상 & 금리 하락", "result": "r"}
    t = ri.telegram_text(ins)
    assert t.startswith("<b>🧠 경제 지표 발표 해석</b>\n<b>") and "&lt; 예상 &amp;" in t


def test_build_facts_includes_fed_probabilities(monkeypatch):
    import data.fred as fred
    monkeypatch.setattr(ri, "_fred_context", lambda rows: [])
    monkeypatch.setattr(fred, "fetch_series", lambda sid: (_ for _ in ()).throw(RuntimeError()))
    t = datetime(2026, 12, 4, 8, 30, tzinfo=ri.NY)
    rows = [{"eventName": "Nonfarm Payrolls", "actual": "200K", "consensus": "150K", "previous": "100K"}]
    f = ri.build_facts(t, rows, ["- 미 2년물: 4.800% → 4.850% (+5.0bp)"], ["- 12/09 회의 인상 확률: 70% → 90% (+20%p) · …"])
    sec = f.split("발표 전후 30분 시장 반응")[-1].split("참고:")[0]
    assert "FOMC 회의별 확률 변화" in sec and "70% → 90%" in sec
    assert ri._moves(sec.splitlines()) == {"미 2년물": ("+5.0bp", "4.850%")}     # 장 마감 표에는 금리만


def test_number_lines_on_top_of_message_and_card():
    group = [{"eventName": "ISM Services PMI", "actual": "55.8", "consensus": "54.5", "previous": "54.5", "source": "ISM"},
             {"eventName": "Some Minor Index", "actual": "1.0", "consensus": "", "previous": ""}]
    nums = ri.number_lines(group)
    assert nums == ["ISM 서비스업 PMI 55.8 (예상 54.5 · 이전 54.5) ▲상회 [ISM]"]        # 속보 대상만, 속보와 같은 형식
    ins = {"events": ["ISM Services PMI"], "numbers": nums, "headline": "수요 견조 → 금리↑", "meaning": "m"}
    t = ri.telegram_text(ins)
    assert t.split("\n", 1)[1].startswith("<b>ISM 서비스업 PMI 55.8 (예상 54.5 · 이전 54.5) ▲상회 [ISM]</b>\n수요 견조")
    assert ri.telegram_text({**ins, "numbers": []}).split("\n", 1)[1].startswith("<b>ISM 서비스업 PMI</b>\n")  # 예전 기록: 이름만
    import ui
    card = ui._insight_html({**ins, "slot": "2026-12-03 10:00 ET", "when_kst": "12/04 00:00"})
    assert '<span class="up">▲상회</span>' in card and '<span class="src">[ISM]</span>' in card


def test_release_time_line_only_when_flash_missing(tmp_path, monkeypatch):
    from data import release_flash
    state = tmp_path / "flash.json"
    state.write_text(json.dumps(["2026-12-04 08:30|비농업 고용"]))
    monkeypatch.setattr(release_flash, "STATE", state)
    assert ri.flash_sent("2026-12-04 08:30 ET") is True
    assert ri.flash_sent("2026-12-05 08:30 ET") is False
    ins = {"when_kst": "12/04 22:30", "numbers": ["비농업 고용 +120K"], "headline": "결론", "meaning": "의미"}
    # 제목 줄에 발표 시각이 늘 들어감 (속보 전송 여부와 무관)
    head = "<b>🧠 경제 지표 발표 해석 · 12/04 22:30 KST</b>\n<b>비농업 고용 +120K</b>"
    for x in ({**ins, "flash_sent": False}, {**ins, "flash_sent": True}, ins):
        assert ri.telegram_text(x).startswith(head)
