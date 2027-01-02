"""🗓️ 이번 주 일정: 대상 주·ForexFactory 거르기·대체·전송 시각."""
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pandas as pd

from data import week_ahead as w

K = ZoneInfo("Asia/Seoul")
FF = [
    {"country": "USD", "date": "2026-12-14T08:30:00-05:00", "title": "Core PPI m/m", "impact": "High", "forecast": "0.2%", "previous": "0.3%"},
    {"country": "USD", "date": "2026-12-14T10:00:00-05:00", "title": "NAHB Housing Market Index", "impact": "Medium", "forecast": "", "previous": "38"},
    {"country": "USD", "date": "2026-12-14T11:00:00-05:00", "title": "Treasury Sec Bessent Speaks", "impact": "Medium", "forecast": "", "previous": ""},
    {"country": "USD", "date": "2026-12-15T13:00:00-05:00", "title": "20-y Bond Auction", "impact": "Medium", "forecast": "", "previous": ""},
    {"country": "USD", "date": "2026-12-15T12:00:00-05:00", "title": "FOMC Member Waller Speaks", "impact": "Medium", "forecast": "", "previous": ""},
    {"country": "USD", "date": "2026-12-15T10:00:00-05:00", "title": "Business Inventories m/m", "impact": "Low", "forecast": "", "previous": ""},
    {"country": "EUR", "date": "2026-12-14T05:00:00-05:00", "title": "ZEW", "impact": "High", "forecast": "", "previous": ""},
]


def test_target_week():
    assert w.target_week(datetime(2026, 12, 13, 20, 0, tzinfo=K)) == (date(2026, 12, 14), date(2026, 12, 18))
    assert w.target_week(datetime(2026, 12, 14, 9, 0, tzinfo=K)) == (date(2026, 12, 14), date(2026, 12, 18))


def test_ff_rows_filters_and_detects_old_week():
    rows = w.ff_rows(FF, date(2026, 12, 14), date(2026, 12, 18))
    assert [(f"{r['t']:%m/%d %H:%M}", r["mark"], r["name"]) for r in rows] == [
        ("12/14 22:30", "🔴", "근원 PPI (전월비)"), ("12/15 00:00", "🟠", "NAHB 주택시장지수"),
        ("12/15 01:00", "🟠", "재무장관 베센트 발언")]  # 낮음·유로·연준 발언·입찰 제외
    assert w.ff_rows(FF, date(2026, 12, 21), date(2026, 12, 25)) is None  # 아직 지난주 일정


def test_build_message():
    econ = w.ff_rows(FF, date(2026, 12, 14), date(2026, 12, 18))
    fed = [{"t": datetime(2026, 12, 16, 2, 0), "name": "월러 발언", "topic": "Economic Outlook", "timed": True}]
    auc = w.auction_rows(date(2026, 12, 14), date(2026, 12, 18), pd.DataFrame(
        {"입찰일": [pd.Timestamp("2026-12-15")], "만기": ["20-Year"], "재개행": [True], "발행액($bn)": [13.0],
         "낙찰금리(%)": [float("nan")]}))
    kr = [{"d": date(2026, 12, 17), "name": "한은 금통위 (기준금리 결정)", "note": "통상 오전 10시 전후 발표"}]
    text = w.build(date(2026, 12, 14), date(2026, 12, 18), econ, fed, auc, kr)
    assert text.startswith("<b>🗓️ 이번 주 일정 · 12/14~12/18</b>\n")
    assert " 22:30 근원 PPI (전월비) (0.2% / 0.3%)" in text and " 00:00 NAHB 주택시장지수 (- / 38)" in text
    assert "\n한국시간 · (예상 / 이전)\n" in text and "🔴" not in text and "🟠" not in text
    assert " 12/16(수) 02:00 월러 발언 · Economic Outlook" in text
    assert " 12/16(수) 03:00 20년물 입찰 (재발행) $13bn" in text
    assert " 12/17(목) 한은 금통위 (기준금리 결정) · 통상 오전 10시 전후 발표" in text


def test_check_sends_once_sunday_evening(monkeypatch, tmp_path):
    monkeypatch.setattr(w, "STATE", tmp_path / "s.json")
    monkeypatch.setattr(w, "watch_rollover", lambda now: None)
    monkeypatch.setattr(w, "compose", lambda now: (f"msg {w.target_week(now)[0]}", {"source": "ForexFactory"}))
    sent = []
    assert w.check(send=sent.append, now=datetime(2026, 12, 13, 19, 50, tzinfo=K)) is None  # 20시 전
    assert w.check(send=sent.append, now=datetime(2026, 12, 13, 20, 0, tzinfo=K)) == "msg 2026-12-14"
    assert w.check(send=sent.append, now=datetime(2026, 12, 13, 20, 10, tzinfo=K)) is None  # 한 번만
    monkeypatch.setattr(w, "STATE", tmp_path / "s2.json")  # 맥이 잠들어 있었으면 월요일 아침에 따라잡음
    assert w.check(send=sent.append, now=datetime(2026, 12, 14, 8, 0, tzinfo=K)) == "msg 2026-12-14"
    monkeypatch.setattr(w, "STATE", tmp_path / "s3.json")
    assert w.check(send=sent.append, now=datetime(2026, 12, 14, 21, 0, tzinfo=K)) is None  # 24시간 지나면 포기


def test_next_week_line():
    days = {date(2026, 12, 22): [{"eventName": "GDP", "gmt": "08:30"}, {"eventName": "Core PCE Price Index", "gmt": "10:00"},
                                 {"eventName": "PCE Price Index", "gmt": "10:00"}, {"eventName": "Building Permits", "gmt": "08:30"}],
            date(2026, 12, 23): [{"eventName": "Fed Interest Rate Decision", "gmt": "14:00"}]}
    line = w.next_week_line(date(2026, 12, 21), fetch=lambda d: days.get(d, []), bok=[date(2026, 12, 24)],
                          official=lambda a, b: [])
    assert line == "12/22(화) GDP · 12/23(수) PCE · 12/24(목) FOMC·금통위"  # 발표 시각 KST 날짜로, 중복·비주요 제외


def test_cb_rows_kst_times_and_range():
    from datetime import date
    days = {"ECB": {date(2026, 12, 17), date(2027, 2, 4)}, "BOE": {date(2026, 12, 17)}, "BOJ": {date(2026, 12, 18)}}
    nas = lambda b, d: {"ECB": {"consensus": 2.75, "previous": 2.5}}.get(b, {})
    rows = w.cb_rows(date(2026, 12, 14), date(2026, 12, 18), days, nasdaq=nas)
    assert [(f"{x['t']:%m/%d %H:%M}", x["name"], x["timed"]) for x in rows] == [
        ("12/17 21:00", "BOE 기준금리", True), ("12/17 22:15", "ECB 예금금리", True), ("12/18 12:00", "BOJ 정책금리", False)]
    assert rows[1]["cons"] == "2.75%" and rows[1]["prev"] == "2.50%" and rows[0]["cons"] == ""
    msg = w.build(date(2026, 12, 14), date(2026, 12, 18), [], [], [], [], cb=rows)
    assert "🌐 해외 중앙은행" in msg and " 12/17(목) 22:15 ECB 예금금리 (2.75% / 2.50%)" in msg
    assert " 12/18(금) 낮 (시각 미정) BOJ 정책금리" in msg


def test_kr_data_rows_and_build():
    t = lambda s: pd.Timestamp(s, tz="Asia/Seoul")
    rows = [{"일시(KST)": t("2026-12-16 08:00"), "지표": "실업률", "예상": None, "이전": "2.5%", "_impact": "Medium"},
            {"일시(KST)": t("2026-12-15 12:00"), "지표": "M2 통화량", "예상": None, "이전": "7.0%", "_impact": "Low"},
            {"일시(KST)": t("2026-12-22 08:00"), "지표": "CPI", "예상": None, "이전": None, "_impact": "High"}]
    krd = w.kr_data_rows(date(2026, 12, 14), date(2026, 12, 18), rows)
    assert [(f"{x['t']:%m/%d %H:%M}", x["name"]) for x in krd] == [("12/16 08:00", "실업률")]  # 낮음·다음 주 제외
    kr = [{"d": date(2026, 12, 17), "name": "한은 금통위 (기준금리 결정)", "note": "통상 오전 10시 전후 발표"}]
    msg = w.build(date(2026, 12, 14), date(2026, 12, 18), [], [], [], kr, krd=krd)
    assert "🇰🇷 국내\n 12/16(수) 08:00 실업률 (- / 2.5%)\n 12/17(목) 한은 금통위" in msg
