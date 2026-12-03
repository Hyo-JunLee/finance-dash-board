"""FedWatch 방식 FOMC 확률: 25bp 단위 분할과 회의 전후 금리 계산."""
from datetime import date

from data.fedwatch import meeting_probs, split


def test_split():
    assert {k: round(v, 2) for k, v in split(16).items()} == {0: 0.36, 25: 0.64}
    assert {k: round(v, 2) for k, v in split(-40).items()} == {-25: 0.4, -50: 0.6}
    assert split(0) == {0: 1.0}


def test_meeting_probs_chain():
    # 11월(회의 없음) 3.88 → 12/9 회의, 1월은 회의 없음(가정) → 12월 회의 후 금리 = 1월 평균 4.13
    rates = {(2026, 11): 3.88, (2026, 12): 4.055, (2027, 1): 4.13}
    out = meeting_probs(rates, [date(2026, 12, 9)], date(2026, 11, 28))
    assert len(out) == 1
    r = out[0]
    assert abs(r["전"] - 3.88) < 1e-9 and abs(r["후"] - 4.13) < 1e-9
    assert round(r["변화bp"]) == 25 and round(r["인상"], 2) == 1.0 and round(r["동결"], 2) == 0.0


def test_meeting_probs_solves_post_rate_when_next_month_has_meeting():
    # 12/9 회의, 1월에도 회의 → 12월 평균에서 회의 후 금리를 풀어냄: (4.055*31 - 3.88*9) / 22
    rates = {(2026, 11): 3.88, (2026, 12): 4.055, (2027, 1): 4.2}
    out = meeting_probs(rates, [date(2026, 12, 9), date(2027, 1, 27)], date(2026, 11, 28))
    assert abs(out[0]["후"] - (4.055 * 31 - 3.88 * 9) / 22) < 1e-9


def test_meeting_in_current_month_uses_spot_effr():
    # 12/3: 12/9 회의 전인데 12월물 평균 4.075 (회의 뒤 인상분 포함) → 회의 전 금리는 지금 실효금리 3.89
    rates = {(2026, 12): 4.075, (2027, 1): 4.175, (2027, 2): 4.345}
    meetings = [date(2026, 12, 9), date(2027, 1, 27)]
    old = meeting_probs(rates, meetings, date(2026, 12, 3))
    assert round(old[0]["변화bp"]) == 0                                   # spot 없으면 12월 회의가 '동결'로 잘못 나옴
    new = meeting_probs(rates, meetings, date(2026, 12, 3), spot=3.89)
    assert abs(new[0]["전"] - 3.89) < 1e-9 and abs(new[0]["후"] - (4.075 * 31 - 3.89 * 9) / 22) < 1e-9
    assert new[0]["인상"] > 0.9 and new[1]["누적bp"] > new[0]["누적bp"]


def test_after_meeting_in_current_month_next_uses_spot():
    # 12/20: 12월 회의는 지남 → 1월 회의 전 금리 = 지금 실효금리 (12월 평균은 회의 전후가 섞임)
    rates = {(2026, 12): 4.0, (2027, 1): 4.1, (2027, 2): 4.15}
    out = meeting_probs(rates, [date(2026, 12, 9), date(2027, 1, 27)], date(2026, 12, 20), spot=4.12)
    assert out[0]["날짜"] == date(2027, 1, 27) and abs(out[0]["전"] - 4.12) < 1e-9


def test_second_meeting_chains_from_first_when_first_is_this_month():
    rates = {(2026, 12): 4.075, (2027, 1): 4.175, (2027, 2): 4.345}
    out = meeting_probs(rates, [date(2026, 12, 9), date(2027, 1, 27)], date(2026, 12, 3), spot=3.89)
    assert abs(out[1]["전"] - out[0]["후"]) < 1e-9
