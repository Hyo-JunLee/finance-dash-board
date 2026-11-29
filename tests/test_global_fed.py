from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from data import central_banks as cb
from data import fed_comms as fc
from data import weekly_review as wr
from data.fedwatch import path_on, rates_on
from data.global_rates import table

KST = ZoneInfo("Asia/Seoul")


# ── 중앙은행 일정 파서 ─────────────────────────────────
def test_parse_ecb_skips_day1_and_non_monetary():
    html = """<dt>16/12/2026</dt><dd>Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 1)</dd>
    <dt>17/12/2026</dt><dd>Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 2), followed by press conference</dd>
    <dt>24/02/2027</dt><dd>Governing Council of the ECB: non-monetary policy meeting</dd>"""
    assert cb.parse_ecb(html) == [date(2026, 12, 17)]


def test_parse_boe_years_and_nbsp():
    html = """<h2>2026 confirmed dates</h2><table><tr><td>Thursday&nbsp;17 December</td><td>x</td></tr></table>
    <h2>2027 confirmed dates</h2><table><tr><td>Thursday 4 February&nbsp;</td><td>x</td></tr></table>"""
    assert cb.parse_boe(html) == [date(2026, 12, 17), date(2027, 2, 4)]


def test_parse_boj_last_day_is_decision():
    html = """<h2 id="p2027">2027</h2><table><tbody>
    <tr> <td>Jan. 21 (Thurs.), 22 (Fri.)</td> <td>Jan. 22 (Fri.)</td></tr>
    <tr> <td>Apr. 30 (Fri.), May 1 (Sat.)</td> <td>-</td></tr></tbody></table>"""
    assert cb.parse_boj(html) == [date(2027, 1, 22), date(2027, 5, 1)]


def test_last_change_and_boj_target():
    s = pd.Series([1.0, 1.0, 1.25, 1.25], index=pd.date_range("2026-01-01", periods=4))
    v, when, step = cb.last_change(s)
    assert (v, when, step) == (1.25, pd.Timestamp("2026-01-03"), 0.25)
    assert list(cb.boj_target(pd.Series([1.227, 0.477]))) == [1.25, 0.5]


# ── 주요국 금리판 ─────────────────────────────────────
def test_global_table_changes():
    hist = pd.DataFrame({"DE10Y-DE": [3.0, 3.1, 3.2]},
                        index=pd.to_datetime(["2025-12-31", "2026-11-20", "2026-11-27"]))
    q = {"DE10Y-DE": {"last": 3.25, "prev": 3.2, "time": datetime(2026, 11, 28, 1, 0)}}
    t = table(q, hist, datetime(2026, 11, 28)).iloc[0]
    assert round(t["1일"], 6) == 5.0 and round(t["1주"], 6) == 15.0 and round(t["YTD"], 6) == 25.0


# ── 금리 경로 이력 ─────────────────────────────────────
def test_rates_on_uses_last_trading_day_and_month_filter():
    hist = pd.DataFrame({(2026, 11): [3.9, 3.95], (2026, 12): [4.0, 4.1]},
                        index=pd.to_datetime(["2026-11-26", "2026-11-27"]))
    assert rates_on(hist, date(2026, 11, 29)) == {(2026, 11): 3.95, (2026, 12): 4.1}
    assert rates_on(hist, date(2026, 12, 1)) == {(2026, 12): 4.1}
    assert rates_on(hist, date(2026, 11, 1)) == {}


def test_path_on_meeting_month():
    # 12월 회의(9일)가 있고 1월엔 회의 없음 → 회의 후 금리 = 1월 금리
    hist = pd.DataFrame({(2026, 11): [3.875], (2026, 12): [4.0], (2027, 1): [4.125]},
                        index=pd.to_datetime(["2026-11-27"]))
    p = path_on(hist, [date(2026, 12, 9)], date(2026, 11, 28))
    assert p == {date(2026, 12, 9): 4.125}


# ── FOMC 성명서 비교 ───────────────────────────────────
def test_diff_and_changed_sentences():
    old = ["Economic activity is expanding at a solid pace. Inflation remains elevated."]
    new = ["Economic activity is expanding at a strong pace. Inflation remains elevated."]
    h = fc.diff_html(old, new)
    assert "<del>solid</del>" in h and "<ins>strong</ins>" in h and "Inflation remains elevated." in h
    assert fc.changed_sentences(old, new) == [{"old": "Economic activity is expanding at a solid pace.",
                                               "new": "Economic activity is expanding at a strong pace."}]


def test_quote_ok_normalizes_quotes_and_spaces():
    src = "The Committee’s  2 percent goal — will be met."
    assert fc.quote_ok("the Committee's 2 percent goal", src)
    assert not fc.quote_ok("the Committee will cut rates", src)
    assert not fc.quote_ok("a", src)


def test_parse_statement_splits_vote():
    page = """<div id="article"><p>October 28, 2026</p><p>The FOMC approved the following statement for release:</p>
    <p>The Committee decided to maintain the target range.</p><p>Inflation remains elevated.</p>
    <p>Voting against the monetary policy action were A and B.</p><p>For media inquiries, call.</p>
    <p>Implementation Note issued October 28, 2026</p></div>"""
    st = fc.parse_statement(page)
    assert st["paras"] == ["The Committee decided to maintain the target range.", "Inflation remains elevated."]
    assert st["vote"] == ["Voting against the monetary policy action were A and B."]


def test_released_meetings_after_2pm_et():
    m = [date(2026, 12, 9)]
    before = datetime(2026, 12, 10, 3, 59, tzinfo=KST)  # 미 동부 12/9 13:59
    after = datetime(2026, 12, 10, 4, 1, tzinfo=KST)
    assert fc.released_meetings(m, before) == [] and fc.released_meetings(m, after) == m


def test_blackout_second_saturday_before_meeting():
    # 12/8~9 회의 → 첫날 직전 토요일 12/5, 그 전 토요일 11/28 시작 · 회의 다음 날 12/10 끝
    assert fc.blackout([date(2026, 12, 9)], date(2026, 11, 29)) == (date(2026, 11, 28), date(2026, 12, 10),
                                                                     date(2026, 12, 9))
    assert fc.blackout([date(2026, 12, 9)], date(2026, 12, 11)) is None


def test_parse_feed():
    xml = """<item><title>Waller, Economic Outlook</title><link><![CDATA[https://www.federalreserve.gov/newsevents/speech/waller20261120a.htm]]></link>
    <description><![CDATA[Speech At X]]></description><pubDate><![CDATA[Fri, 20 Nov 2026 13:25:00 GMT]]></pubDate></item>"""
    it = fc.parse_feed(xml)[0]
    assert it["speaker"] == "Waller" and it["title"] == "Economic Outlook" and it["time"] == "2026-11-20T22:25"


# ── 주간 리뷰 시점 ─────────────────────────────────────
def test_week_friday_and_due():
    sat_8 = datetime(2026, 11, 28, 8, 0, tzinfo=KST)
    sat_10 = datetime(2026, 11, 28, 10, 0, tzinfo=KST)
    fri_kst_night = datetime(2026, 11, 27, 23, 0, tzinfo=KST)  # 미 동부 금요일 09시 → 지난주
    assert wr.week_friday(sat_10) == date(2026, 11, 27)
    assert wr.week_friday(fri_kst_night) == date(2026, 11, 20)
    assert not wr.due(sat_8) and wr.due(sat_10)


def test_kst_label():
    assert wr.kst_label(date(2026, 12, 1), "10:00") == "12/02(수) 00:00 KST"   # EST −14시간
    assert wr.kst_label(date(2026, 7, 1), "08:30") == "07/01(수) 21:30 KST"    # EDT −13시간
    assert wr.kst_label(date(2026, 12, 1), None) == "12/01(화) (미 동부 날짜)"


def test_number_hints_and_initials():
    from data.release_insight import drop_sentences, unknown_numbers
    h = fc.number_hints("maintain the target range at 3-3/4 to 4 percent ... by 1/4 percentage point on 11/20")
    assert "3-3/4 = 3.75" in h and "1/4 = 0.25 (= 25bp)" in h and "11/20" not in h
    facts = "range at 3-3/4 to 4 percent, raise by 1/4 percentage point\n" + h
    assert unknown_numbers("목표 범위 3.75~4.00% 동결, 25bp 인상 선호.", facts) == set()
    assert drop_sentences("Lisa D. Cook과 Beth M. Hammack이 반대함. 9.9% 상승함.", {"9.9"}) == \
        "Lisa D. Cook과 Beth M. Hammack이 반대함."


def test_number_hints_hyphen_variants_and_changed_only():
    assert "3-3/4 = 3.75" in fc.number_hints("3-1/2 to 3\u20113/4 percent")
    prev = ["Activity grew at a solid pace. Inflation remains elevated."]
    cur = ["Activity grew at a strong pace. Inflation remains elevated."]
    ch = fc.changed_sentences(prev, cur)
    pt, cur_t = " ".join(c["old"] for c in ch), " ".join(c["new"] for c in ch)
    assert fc._point_ok({"before": "a solid pace", "after": "a strong pace"}, pt, cur_t)
    assert not fc._point_ok({"before": "", "after": "Inflation remains elevated"}, pt, cur_t)  # 안 바뀐 문장


def test_vote_counts():
    vote = ["Voting for the monetary policy action were Jerome H. Powell, Chair; John C. Williams, Vice Chair; "
            "Michael S. Barr; Lisa D. Cook; and Christopher J. Waller. Voting against this action were Stephen I. Miran, "
            "who preferred to lower the target range by 1/2 percentage point; and Austan D. Goolsbee, who preferred no change."]
    assert fc.vote_counts(vote) == "찬성 5명 · 반대 2명"
    assert fc.vote_counts([], "by a 10 – 2 vote") == "찬성 10명 · 반대 2명"
