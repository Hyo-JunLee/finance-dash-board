"""🗓️ 경제 캘린더: 미국 외 지표명 한글, 국내 일정 행."""
from datetime import date

from data import world_calendar as w


def test_title_ko_world():
    t = w.title_ko_world
    assert t("German Flash Manufacturing PMI") == "독일 제조업 PMI (예비)"
    assert t("Final Core CPI y/y") == "근원 CPI (확정, 전년비)"
    assert t("CPI m/m") == "CPI (전월비)"
    assert t("Official Bank Rate") == "BOE 기준금리 (결정)" and t("BOJ Policy Rate") == "BOJ 정책금리 (결정)"
    assert t("MPC Member Mann Speaks") == "BOE MPC 위원 Mann 발언"
    assert t("RBA Assist Gov Kent Speaks") == "RBA 부총재 Kent 발언"
    assert t("Belgian NBB Business Climate") == "Belgian NBB Business Climate"   # 모르는 이름은 원문


def test_kr_rows():
    events = [{"날짜": date(2027, 1, 15), "일정": "한은 금통위 (기준금리 결정)", "비고": ""},
              {"날짜": date(2027, 1, 1), "일정": "12월 수출입동향", "비고": ""},
              {"날짜": date(2027, 1, 25), "일정": "한은 금통위 (기준금리 결정)", "비고": ""}]
    rows = w.kr_rows(date(2027, 1, 1), date(2027, 1, 18), events)
    assert [(f"{r['일시(KST)']:%m/%d %H:%M}", r["_impact"], r["나라"]) for r in rows] == [
        ("01/15 10:00", "High", "🇰🇷 한국"), ("01/01 09:00", "Medium", "🇰🇷 한국")]


def test_policy_statement_gets_bank():
    assert w._name("JPY", "Monetary Policy Statement") == "BOJ 통화정책 성명"
    assert w._name("EUR", "Monetary Policy Statement") == "ECB 통화정책 성명"


def test_kr_name():
    assert w.kr_name("GDP Growth Rate YoY Adv") == ("GDP (전년비, 속보)", "High")
    assert w.kr_name("Core Inflation Rate YoY") == ("근원 CPI (전년비)", "Medium")
    assert w.kr_name("Export Price Index") == ("수출물가지수", "Low")
    assert w.kr_name("Interest Rate Decision") == (None, None)  # 금통위 행과 겹침
    assert w.kr_name("Something New") == ("Something New", "Low")


def test_kr_nasdaq_rows():
    days = {date(2026, 12, 14): [{"gmt": "19:00", "country": "South Korea", "eventName": "Exports", "actual": "10%",
                                  "consensus": "", "previous": "9%"},
                                 {"gmt": "19:00", "country": "Japan", "eventName": "Exports", "actual": "1%"}],
            date(2026, 12, 15): [{"gmt": "18:00", "country": "South Korea", "eventName": "Unemployment Rate",
                                  "actual": "&nbsp;", "consensus": None, "previous": "2.5%"},
                                 {"gmt": "Tentative", "country": "South Korea", "eventName": "X"}],
            date(2026, 12, 21): [{"gmt": "10:00", "country": "South Korea", "eventName": "CPI"}]}  # 다음 주 → 제외
    rows = w.kr_nasdaq_rows(date(2026, 12, 14), fetch=lambda d: days.get(d, []))
    assert [(r["일시(KST)"].strftime("%m/%d %H:%M"), r["지표"], r["_impact"], r["_act"], r["예상"]) for r in rows] == [
        ("12/15 09:00", "수출", "Medium", "10%", None), ("12/16 08:00", "실업률", "Medium", None, None)]
    assert all(r["나라"] == w.COUNTRY["KRW"] for r in rows)


def test_skip_countries():
    assert not {"CAD", "NZD", "CHF"} & set(w.COUNTRY)


def test_brief_rows():
    import pandas as pd
    t = pd.Timestamp("2026-12-17 21:00", tz="Asia/Seoul")
    world = pd.DataFrame([
        {"일시(KST)": t, "나라": "🇬🇧 영국", "중요도": "🔴 높음", "지표": "BOE 기준금리 (결정)", "예상": "4.25%", "이전": "4.00%",
         "_cur": "GBP", "_impact": "High", "_key": "a"},
        {"일시(KST)": t, "나라": "🇬🇧 영국", "중요도": "🔴 높음", "지표": "BOE 통화정책 요약", "예상": None, "이전": None,
         "_cur": "GBP", "_impact": "High", "_key": "b"},
        {"일시(KST)": t, "나라": "🇺🇸 미국", "중요도": "🔴 높음", "지표": "CPI (결정)", "예상": None, "이전": None,
         "_cur": "USD", "_impact": "High", "_key": "c"},
        {"일시(KST)": t, "나라": "🇰🇷 한국", "중요도": "🟠 중간", "지표": "실업률", "예상": None, "이전": "2.5%",
         "_cur": "KRW", "_impact": "Medium", "_key": "d"}])
    out = w.brief_rows(world)
    assert out["지표"].tolist() == ["🇬🇧 BOE 기준금리 (결정)", "🇰🇷 실업률"]
    assert list(out.columns) == ["일시(KST)", "지표", "중요도", "예상", "이전", "_impact", "_key"]
    assert w.brief_rows(pd.DataFrame()).empty


def test_cb_actuals_from_flash_state():
    ev = [{"title": "Official Bank Rate", "date": "2026-12-17T07:00:00-05:00"},
          {"title": "Main Refinancing Rate", "date": "2026-12-17T08:15:00-05:00"},
          {"title": "BOJ Policy Rate", "date": "2026-12-17T21:53:00-05:00"},  # 도쿄 날짜로는 12/18
          {"title": "CPI y/y", "date": "2026-12-17T02:00:00-05:00"}]
    state = {"last": {}, "BOE|2026-12-17": {"value": {"rate": 4.0, "dir": 0}},
             "ECB|2026-12-17": {"value": {"rate": 2.75, "mro": 2.9}}, "BOJ|2026-12-18": {"value": {"rate": 1.5}}}
    assert w.cb_actuals(ev, state) == {"Official Bank Rate|2026-12-17T07:00:00-05:00": "4.00%",
                                       "Main Refinancing Rate|2026-12-17T08:15:00-05:00": "2.90%",
                                       "BOJ Policy Rate|2026-12-17T21:53:00-05:00": "1.50%"}
    assert w.cb_actuals(ev, {}) == {}
