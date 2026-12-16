"""ISM PMI 보도자료 직접 수신."""
from datetime import date, datetime

from data import ism

PAGE = ('<a title="Manufacturing PMI&reg; at 55.4%; November 2026 ISM&reg; Manufacturing PMI&reg; Report">x</a>'
        '<h3>Services PMI® at 54.5%; October 2026 ISM® Services PMI® Report</h3>'
        '<h3>Manufacturing PMI® at 55.5%; October 2026 ISM® Manufacturing PMI® Report</h3>')


def test_parse():
    assert ism.parse(PAGE) == {"Manufacturing|2026-11": "55.4", "Services|2026-10": "54.5",
                               "Manufacturing|2026-10": "55.5"}


def test_fill_checks_month_and_window(tmp_path, monkeypatch):
    monkeypatch.setattr(ism, "STORE", tmp_path / "ism.json")
    rows = [{"gmt": "10:00", "eventName": "ISM Manufacturing PMI", "actual": "&nbsp;", "consensus": "55.0", "previous": "55.5"},
            {"gmt": "10:00", "eventName": "ISM Manufacturing Prices", "actual": "&nbsp;", "consensus": "71.4", "previous": "75.2"}]
    calls = []
    fetch = lambda: calls.append(1) or PAGE
    ism.fill_nasdaq_rows(date(2026, 12, 1), rows, datetime(2026, 12, 1, 9, 59, tzinfo=ism.NY), fetch)
    assert calls == [] and rows[0]["actual"] == "&nbsp;"                 # 발표 전엔 묻지 않음
    ism.fill_nasdaq_rows(date(2026, 12, 1), rows, datetime(2026, 12, 1, 10, 1, tzinfo=ism.NY), fetch)
    assert rows[0]["actual"] == "55.4" and rows[0]["source"] == "ISM"    # 12월 발표 → 11월 값
    assert rows[1]["actual"] == "&nbsp;"                                 # 세부 지수는 대상 아님
    jan = [{"gmt": "10:00", "eventName": "ISM Manufacturing PMI", "actual": "&nbsp;", "consensus": "", "previous": ""}]
    monkeypatch.setattr(ism, "STORE", tmp_path / "ism2.json")
    ism.fill_nasdaq_rows(date(2027, 1, 5), jan, datetime(2027, 1, 5, 10, 1, tzinfo=ism.NY), fetch)
    assert jan[0]["actual"] == "&nbsp;"                                  # 12월 보도자료 아직 없음 → 옛 값 안 붙임


def test_parse_tolerates_mojibake():
    assert ism.parse("Manufacturing PMIÂ® at 55.4%; November 2026 ISMÂ® Manufacturing PMIÂ® Report") == \
        {"Manufacturing|2026-11": "55.4"}


def test_glance_sub_indexes():
    from pathlib import Path
    here = Path(__file__).parent
    m = ism.glance((here / "fixtures_ism_mfg_2026-11.html").read_text(), "Manufacturing")
    s = ism.glance((here / "fixtures_ism_svc_2026-11.html").read_text(), "Services")
    assert m[:3] == [("PMI", 55.4, 55.5), ("신규주문", 56.9, 55.5), ("생산", 54.8, 59.0)] and ("가격", 70.2, 75.2) in m
    assert s[:3] == [("PMI", 55.8, 54.5), ("사업활동", 59.4, 53.8), ("신규주문", 61.9, 55.9)] and ("고용", 48.9, 51.4) in s


def test_detail_lines_finds_this_month_article():
    from datetime import datetime
    from pathlib import Path
    body = (Path(__file__).parent / "fixtures_ism_svc_2026-11.html").read_text()
    news = '<a href="/news-releases/services-pmi-at-55-8-november-2026-ism-services-pmi-report-302955892.html">x</a>'
    pages = {ism.NEWSROOM: news}
    get = lambda u: pages.get(u, body)
    lines = ism.detail_lines(datetime(2026, 12, 3, 10, 0, tzinfo=ism.NY), ["ISM Services PMI"], fetch=get)
    assert lines[0].startswith("ISM 서비스업 하위지수 (11월") and "- 신규주문: 61.9 (55.9)" in lines
    assert ism.detail_lines(datetime(2027, 1, 6, 10, 0, tzinfo=ism.NY), ["ISM Services PMI"], fetch=get) == []  # 12월분 아직
