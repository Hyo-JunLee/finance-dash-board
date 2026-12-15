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
