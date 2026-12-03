"""지역 연은 총재 연설: 목록 파싱(총재만), 날짜 창, 처음 실행 시 기존 글은 본 것으로, PDF 글자."""
import zlib
from datetime import date

from data import fed_regional as fr

NY = ('<a href="/newsevents/speeches/2026/wil261123">Williams: The Economic Mixdown</a>'
      '<a href="/newsevents/speeches/2026/nor261116">Nordstrom: Reflections on Foreign Exchange</a>')
SF = '<a href="/news-and-media/speeches/mary-c-daly/2026/12/policy-outlook/">Policy Outlook and the Economy</a>'
BOS = '<a href="/news-and-events/speeches/2026/housing-market.aspx">Observations on Housing Market Challenges</a>'


def test_parse_list_president_only():
    items = fr.parse_list("ny", NY)
    assert [i["title"] for i in items] == ["The Economic Mixdown"]   # 직원(노드스트롬) 제외, 'Williams:' 접두어 제거
    assert items[0]["day"] == date(2026, 11, 23) and items[0]["prec"] == 3


def test_recent_seeds_then_returns_new(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "SEEN", tmp_path / "seen.json")
    pages = {fr.BANKS["ny"][0]: NY}
    fetch = lambda u: pages.get(u, "")
    assert fr.recent(date(2026, 11, 25), fetch) == []                  # 첫 실행: 기존 글은 본 것으로만
    pages[fr.BANKS["ny"][0]] = NY + '<a href="/newsevents/speeches/2026/wil261124">Williams: Policy Outlook Now</a>'
    new = fr.recent(date(2026, 11, 25), fetch)
    assert [n["title"] for n in new] == ["Policy Outlook Now"] and new[0]["venue"] == "뉴욕 연은"


def test_date_window_by_precision(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "SEEN", tmp_path / "seen.json")
    fr.SEEN.write_text("[]")
    pages = {fr.BANKS["sf"][0]: SF, fr.BANKS["boston"][0]: BOS,
             fr.BANKS["ny"][0]: '<a href="/newsevents/speeches/2026/wil261231">Williams: Future Event Talk</a>'}
    got = {n["bank"] for n in fr.recent(date(2026, 12, 3), lambda u: pages.get(u, ""))}
    assert got == {"sf", "boston"}                                       # 연·월 / 연도만 아는 글은 그 정밀도로, 미래 날짜는 제외
    assert fr.recent(date(2027, 2, 1), lambda u: pages.get(u, "")) == []  # 오래된 것은 제외


def test_pdf_text():
    stream = zlib.compress(b"BT (The views expressed) Tj (today are my own.) Tj ET")
    pdf = b"%PDF-1.7\n1 0 obj << >> stream\n" + stream + b"\nendstream endobj"
    assert "views expressed" in fr.pdf_text(pdf)
