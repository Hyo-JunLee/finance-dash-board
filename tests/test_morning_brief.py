"""아침 시황 원문 카드: 한화 글·FICC 글 파싱과 요일별 원천 선택."""
from datetime import date, datetime

import pandas as pd
import pytest

from data.morning_brief import parse_ficc, parse_hanwha, pick_ficc, pick_hanwha, plan

BOND = """★ 채권 아침 시황 (11/24)
- 미 국채 2년물 4.694% +4.7bp
  미 국채 10년물 4.944% -0.0bp
- 미 국채 시장은 증시와 국제유가를 살피며 혼조 마감. 이에 단기 금리 반등."""
STOCK = """★ 주식 아침 시황 (11/24)
- 다우지수 49,595.31pt +3.01%   S&P500지수 7,237.17pt +4.73%   나스닥지수 24,089.56pt +6.51%
- 뉴욕 증시는 급등 마감."""


def _post(text, t="2026-11-24 08:11", n=1):
    return {"text": text, "time": pd.Timestamp(t), "link": f"https://t.me/x/{n}"}


def test_parse_hanwha_numbers_and_comment():
    p = parse_hanwha(BOND)
    assert (p["kind"], p["month"], p["day"]) == ("채권", 11, 24)
    assert p["numbers"] == ["미 국채 2년물 4.694% +4.7bp", "미 국채 10년물 4.944% -0.0bp"]
    assert p["comment"].startswith("미 국채 시장은") and p["comment"].endswith("단기 금리 반등.")


def test_parse_hanwha_splits_numbers_on_one_line():
    assert parse_hanwha(STOCK)["numbers"] == ["다우지수 49,595.31pt +3.01%", "S&P500지수 7,237.17pt +4.73%",
                                              "나스닥지수 24,089.56pt +6.51%"]


def test_pick_hanwha_today_only_and_skips_closing_posts():
    posts = [_post(BOND, n=1), _post(STOCK.replace("11/24", "11/23"), n=2),
             _post("★ 채권 마감 시황 (11/24)\n- 국고채 3년물", n=3), _post("", n=4)]
    assert list(pick_hanwha(posts, date(2026, 11, 24))) == ["채권"]


def test_parse_ficc_puts_rates_and_dollar_first():
    text = ("한국 증시는 …\n\n*FICC: 금, 은 급락, 국채 금리 큰 폭 하락\n\n국제유가는 상승.\n\n"
            "달러화는 약세.\n\n국채금리는 큰 폭으로 하락. 특히 단기물의 하락이 컸음\n\n금은 급락.")
    f = parse_ficc(text)
    assert f["title"] == "금, 은 급락, 국채 금리 큰 폭 하락"
    assert [x[:4] for x in f["first"]] == ["국채금리", "달러화는"]
    assert [x[:2] for x in f["rest"]] == ["국제", "금은"]
    assert parse_ficc("FICC 없음") is None


def test_pick_ficc_uses_that_day_post():
    posts = [_post("*FICC: 금요일 것\n\n국채금리는 하락", "2026-11-21 06:33", 1),
             _post("*FICC: 목요일 것\n\n국채금리는 상승", "2026-11-20 06:33", 2)]
    assert pick_ficc(posts, date(2026, 11, 21))["title"] == "금요일 것"
    assert pick_ficc(posts, date(2026, 11, 22)) is None


@pytest.mark.parametrize("now, expected", [
    (datetime(2026, 11, 23, 9), ("hanwha", date(2026, 11, 23))),  # 월
    (datetime(2026, 11, 27, 9), ("hanwha", date(2026, 11, 27))),  # 금
    (datetime(2026, 11, 28, 9), ("ficc", date(2026, 11, 28))),    # 토: 당일 FICC
    (datetime(2026, 11, 29, 9), ("ficc", date(2026, 11, 28))),    # 일: 토요일 FICC
])
def test_plan_by_weekday(now, expected):
    assert plan(now) == expected


@pytest.mark.parametrize("now, brief, status", [
    (datetime(2026, 11, 28, 7), {"ficc": None}, "ok"),                       # 토 07시: 게시 전
    (datetime(2026, 11, 28, 10), {"ficc": None}, "ok"),                      # 토 10시: 없어도 AI 마감 정리로 대체
    (datetime(2026, 11, 29, 10), {"ficc": {"title": "t", "first": ["국채금리는"], "rest": [],
                                           "time": pd.Timestamp("2026-11-28 06:30")}}, "warn"),  # 문단 하나만
    (datetime(2026, 11, 28, 10), {"ficc": {"title": "t", "first": ["국채금리는", "달러화는"], "rest": [],
                                           "time": pd.Timestamp("2026-11-28 06:30")}}, "ok"),
    (datetime(2026, 11, 28, 10), {"error": "timeout"}, "fail"),
    (datetime(2026, 11, 25, 9), {"cards": {}}, "ok"),                        # 평일 09시: 게시 전
    (datetime(2026, 11, 25, 10), {"cards": {"채권": {}}}, "warn"),           # 평일 10시: 일부만
])
def test_health_check_morning_brief(monkeypatch, now, brief, status):
    import data.morning_brief as mb
    from data.health import check_morning_brief
    monkeypatch.setattr(mb, "load_brief", lambda kind, day: brief)
    assert check_morning_brief(now)["상태"] == status


def test_closing_picks_latest_day_and_ignores_morning():
    from data.morning_brief import pick_latest_closing
    posts = [_post("★ 채권 마감 시황 (11/23)\n- 국고채 3년물 3.624% -1.3bp\n- 강세 마감", "2026-11-23 15:45", 1),
             _post("★ 주식 마감 시황 (11/23)\n- KOSPI 4,708.54pt -3.31%\n- 하락 마감", "2026-11-23 15:46", 2),
             _post("★ 채권 아침 시황 (11/24)\n- 미 국채 2년물 4.694% +4.7bp\n- 혼조", "2026-11-24 08:11", 3)]
    day, cards = pick_latest_closing(posts)  # 11/24 마감은 아직 → 11/23 것
    assert day == date(2026, 11, 23) and list(cards) == ["채권", "주식"]
    assert cards["주식"]["numbers"] == ["KOSPI 4,708.54pt -3.31%"]


def test_parse_equity_section_stops_at_next_heading():
    from data.morning_brief import parse_equity
    text = ("*한국 증시 관련 수치: 큰 폭 하락 후 심리 안정 여부 주목\n\n필라델피아 반도체 지수는 10.73% 급락.\n\n"
            "한국 증시는 하락 출발 예상.\n\n*FICC: 금, 은 급락\n\n국채금리는 하락.")
    e = parse_equity(text)
    assert e["title"] == "큰 폭 하락 후 심리 안정 여부 주목"
    assert e["numbers"].startswith("필라델피아") and e["rest"] == ["한국 증시는 하락 출발 예상."]
    assert parse_equity("*FICC: 제목\n\n본문") is None


def test_pick_latest_morning_falls_back_to_previous_day():
    from data.morning_brief import pick_latest
    posts = [_post(BOND, "2026-11-24 08:11", 1), _post(STOCK, "2026-11-24 08:12", 2),
             _post("★ 주식 마감 시황 (11/25)\n- KOSPI\n- 마감", "2026-11-25 15:46", 3)]
    day, cards = pick_latest(posts, "아침", ("채권", "주식", "환율"))   # 11/25 아침 글 없음 → 11/24
    assert day == date(2026, 11, 24) and list(cards) == ["채권", "주식"]


def test_posts_since_saves_and_falls_back(tmp_path):
    import pandas as pd
    import pytest

    from data import morning_brief as mb
    path = tmp_path / "posts.json"
    now = pd.Timestamp.now().floor("min")
    posts = [{"handle": "h", "time": now, "text": "★ 채권 아침 시황 (1/1)\n- a  b\n- c", "link": "https://t.me/h/2"},
             {"handle": "h", "time": now - pd.Timedelta(days=20), "text": "old", "link": "https://t.me/h/1"}]
    got, saved = mb.posts_since("h", now - pd.Timedelta(days=30), fetch=lambda *a, **k: posts, path=path)
    assert got == posts and saved is None

    def down(*a, **k):
        raise ConnectionError("No route to host")
    got, saved = mb.posts_since("h", now - pd.Timedelta(hours=1), fetch=down, path=path)
    assert [p["link"] for p in got] == ["https://t.me/h/2"] and got[0]["time"] == now  # 8일 지난 글은 저장 안 함
    assert "No route" in saved and "저장본" in mb.saved_note({"saved": saved})
    with pytest.raises(ConnectionError):
        mb.posts_since("h", now + pd.Timedelta(hours=1), fetch=down, path=path)


@pytest.mark.parametrize("now, brief, trading, status", [
    (datetime(2026, 12, 25, 10), {"cards": {}}, False, "ok"),      # 성탄절 국내 휴장 → 한화 글 없음이 정상
    (datetime(2026, 12, 23, 10), {"cards": {}}, True, "warn"),     # 거래일인데 없음
    (datetime(2026, 12, 26, 10), {"ficc": None}, True, "ok"),      # 금요일(12/25) 미국 휴장 → FICC 휴재
])
def test_health_morning_brief_holidays(monkeypatch, now, brief, trading, status):
    import data.krx as krx
    import data.morning_brief as mb
    from data.health import check_morning_brief
    monkeypatch.setattr(mb, "load_brief", lambda kind, day: brief)
    monkeypatch.setattr(krx, "is_trading_day", lambda d: trading)
    assert check_morning_brief(now)["상태"] == status


def test_last_us_session_skips_holidays():
    from datetime import date
    assert mb_last(date(2026, 12, 26)) == date(2026, 12, 24)   # 토: 금요일 성탄절 건너뜀
    assert mb_last(date(2026, 12, 28)) == date(2026, 12, 24)   # 월
    assert mb_last(date(2026, 12, 24)) == date(2026, 12, 23)


def mb_last(d):
    from data.morning_brief import last_us_session
    return last_us_session(d)


def test_overnight_hidden_when_us_holiday(monkeypatch, tmp_path):
    import json

    import config
    from data.morning_brief import load_overnight
    f = tmp_path / "o.json"
    monkeypatch.setattr(config, "OVERNIGHT_FILE", f)
    f.write_text(json.dumps({"generated_at": "2026-12-26 06:32", "title": "12/25(금) 미 증시 마감 정리"}))
    assert load_overnight(datetime(2026, 12, 26, 10)) is None
    f.write_text(json.dumps({"generated_at": "2026-12-25 06:50", "title": "12/24(목) 미 증시 마감 정리"}))
    assert load_overnight(datetime(2026, 12, 25, 10))["title"].startswith("12/24")


def test_closing_overnight_picks_last_us_session_close():
    from datetime import date
    from data.morning_brief import load_closing_overnight
    hist = [{"generated_at": "2026-12-25 00:01", "title": "12/24(목) 미 증시 장 초반 정리", "lines": [1]},
            {"generated_at": "2026-12-25 06:33", "title": "12/24(목) 미 증시 마감 정리", "lines": [1]},
            {"generated_at": "2026-12-26 06:32", "title": "12/25(금) 미 증시 마감 정리", "lines": [1]}]  # 휴장일 것
    for today in (date(2026, 12, 26), date(2026, 12, 27), date(2026, 12, 28)):  # 토·일·월 아침
        assert load_closing_overnight(today, hist)["generated_at"] == "2026-12-25 06:33"
    assert load_closing_overnight(date(2026, 12, 19), hist) is None  # 그 주 금요일 마감 정리 없음
