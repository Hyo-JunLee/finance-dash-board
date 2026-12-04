from datetime import datetime

from data import bls_detail as bd
from data import release_insight as ri


def _series(vals):  # [(월, 값)] → {(2026, 월): 값}
    return {(2026, m): v for m, v in vals}


def fake_fetch(ids, year):
    out = {s: _series([(8, 100.0), (9, 100.2), (10, 100.5)]) for s in ids}
    out[bd.PAYROLL] = _series([(7, 158882), (8, 159068), (9, 159128), (10, 159293)])
    out["CES0500000001"] = _series([(8, 1000), (9, 1050), (10, 1209)])
    out["LNS11300000"] = _series([(9, 61.8), (10, 61.9)])
    return out


def test_cpi_detail_lines():
    lines = bd.detail_lines(datetime(2026, 11, 13, 8, 30), ["CPI", "Core CPI"], fetch=fake_fetch)
    assert lines[0].startswith("CPI 세부 (10월")
    assert "- 주거비: +0.3% (전월 +0.2%)" in lines
    assert not any("업종별" in x for x in lines)


def test_jobs_detail_with_revisions():
    old = _series([(7, 158882), (8, 159015), (9, 159044)])
    lines = bd.detail_lines(datetime(2026, 11, 6, 8, 30), ["Nonfarm Payrolls"], fetch=fake_fetch, old_payroll=old)
    assert "- 민간: +159K (전월 +50K)" in lines
    assert "- 경제활동참가율: 61.8% → 61.9%" in lines
    assert "- 8월: +133K → +186K (+53K)" in lines and "- 9월: +29K → +60K (+31K)" in lines
    assert "- 직전 두 달 합계 수정: +84K" in lines


def test_not_yet_updated_returns_empty():
    def stale(ids, year):
        return {s: _series([(8, 100.0), (9, 100.2)]) for s in ids}
    assert bd.detail_lines(datetime(2026, 11, 13, 8, 30), ["PPI"], fetch=stale) == []


def test_unrelated_release_returns_empty():
    assert bd.detail_lines(datetime(2026, 12, 1, 10, 0), ["ISM Manufacturing PMI"], fetch=fake_fetch) == []


def test_build_facts_includes_detail_section():
    facts = ri.build_facts(datetime(2026, 11, 13, 8, 30, tzinfo=ri.NY), [], [], detail=["CPI 세부 (10월):", "- 주거비: +0.3%"])
    assert "세부 항목 (BLS·BEA 공식):" in facts and "- 주거비: +0.3%" in facts
