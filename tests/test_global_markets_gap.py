"""Yahoo 일봉이 직전 거래일 행을 빼먹을 때 → 공식 전일 종가(차트 메타)로 그 행을 채워 전일 등락을 바로잡음."""
from datetime import date

import pandas as pd

from data.global_markets import fill_gap_day

D21, D22, D23 = (pd.Timestamp(d) for d in ("2026-12-21", "2026-12-22", "2026-12-23"))


def _gap_df():  # 2026-12-23 장중 실제 상황: 12/22(화) 행이 통째로 없음
    return pd.DataFrame({"NVDA": [141.44, 135.11], "MSFT": [458.76, 455.07], "005930.KS": [1.0, 2.0]},
                        index=[D21, D23])


def test_inserts_missing_previous_day():
    calls = []

    def fetch(ts):
        calls.append(ts)
        return {"NVDA": (date(2026, 12, 23), 134.93), "MSFT": (date(2026, 12, 23), 458.91)}

    out = fill_gap_day(_gap_df(), fetch)
    assert calls == [("NVDA", "MSFT")]                  # 한국 종목은 조회하지 않음
    assert list(out.index) == [D21, D22, D23]
    assert out.at[D22, "NVDA"] == 134.93
    assert out.at[D22, "MSFT"] == 458.91                # 전날과 0.03% 차이여도 채움
    assert pd.isna(out.at[D22, "005930.KS"])
    s = out["NVDA"].dropna()
    assert round((s.iloc[-1] / s.iloc[-2] - 1) * 100, 2) == 0.13


def test_holiday_left_alone():
    # 12/28(월) 직전 평일 12/25는 휴장: 직전 행(12/24) = 공식 전일 종가 → 행을 만들지 않음
    df = pd.DataFrame({"AAPL": [340.0, 342.0]}, index=pd.to_datetime(["2026-12-24", "2026-12-28"]))
    out = fill_gap_day(df, lambda ts: {"AAPL": (date(2026, 12, 28), 340.0)})
    assert len(out) == 2


def test_session_mismatch_skipped():
    # 메타의 세션 날짜가 일봉 마지막 날과 다르면 (예: 프리마켓) 전일 종가의 기준일을 알 수 없어 건드리지 않음
    out = fill_gap_day(_gap_df(), lambda ts: {"NVDA": (date(2026, 12, 24), 134.93)})
    assert D22 not in out.index


def test_no_gap_no_fetch():
    df = pd.DataFrame({"NVDA": [141.44, 134.93, 135.3]}, index=[D21, D22, D23])

    def fetch(ts):
        raise AssertionError("빠진 날이 없으면 조회하지 않아야 함")

    assert fill_gap_day(df, fetch).equals(df)


def test_nyse_holidays():
    from data.global_markets import nyse_holiday
    closed = ["2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03",
              "2026-09-07", "2026-11-26", "2026-12-25", "2027-01-01", "2027-03-26", "2027-06-18", "2027-07-05",
              "2027-12-24", "2028-01-17"]
    opened = ["2026-12-24", "2026-11-27", "2026-10-12", "2026-11-11", "2026-12-28", "2027-12-31", "2026-07-02"]
    assert all(nyse_holiday(d) for d in closed)
    assert not any(nyse_holiday(d) for d in opened)
