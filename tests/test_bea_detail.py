from datetime import date, datetime

from data import bea_detail as bd


def make_fetch(revised):
    tables = {
        "T20807": {"28": {"2026M09": 0.4, "2026M10": 0.3}, "13": {"2026M09": 0.4, "2026M10": 0.3}},
        "T20600": {"1": {"2026M08": 100.0, "2026M09": 101.0, "2026M10": 102.01},
                   "41": {"2026M09": 0.3, "2026M10": 0.8}, "35": {"2026M09": 3.6, "2026M10": 4.1}},
        "T20806": {"1": {"2026M08": 1000.0, "2026M09": 1001.0, "2026M10": 1000.0}},
    }
    return lambda table, freq, year: {"revised": revised, "data": tables[table]}


def test_pce_detail_lines_when_tables_updated_today():
    t = datetime(2026, 11, 25, 8, 30)
    lines = bd.detail_lines(t, ["PCE Price Index", "Core PCE Price Index"], fetch=make_fetch(date(2026, 11, 25)))
    assert lines[0] == "PCE 물가 세부 (10월, 전월비):"
    assert "- 슈퍼코어(에너지·주거 제외 서비스): +0.3% (전월 +0.4%)" in lines
    assert "- 개인소득: +1.0% (전월 +1.0%)" in lines
    assert "- 명목 가처분소득: +0.8% (전월 +0.3%)" in lines
    assert "- 저축률: 3.6% → 4.1%" in lines
    assert "- 실질 소비지출: -0.1% (전월 +0.1%)" in lines


def test_stale_tables_are_skipped():
    t = datetime(2026, 11, 25, 8, 30)
    assert bd.detail_lines(t, ["PCE Price Index"], fetch=make_fetch(date(2026, 10, 30))) == []


def test_other_releases_ignored():
    assert bd.detail_lines(datetime(2026, 11, 13, 8, 30), ["CPI"], fetch=make_fetch(date(2026, 11, 13))) == []
