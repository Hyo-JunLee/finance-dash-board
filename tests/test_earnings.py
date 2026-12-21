"""실적 일정 (Yahoo 실적 날짜): 기간 거르기, 발표 시점, EPS 숫자."""
from datetime import date

import pandas as pd

from data.earnings import rows_from_dates


def test_rows_from_dates_filters_and_converts():
    idx = pd.DatetimeIndex([pd.Timestamp("2027-03-24 16:00", tz="America/New_York"),   # 기간 밖
                            pd.Timestamp("2026-12-17 16:00", tz="America/New_York"),   # 장 후, 발표 끝남
                            pd.Timestamp("2026-12-22 07:00", tz="America/New_York"),   # 장 전, 예정
                            pd.Timestamp("2026-12-23 00:00", tz="America/New_York")])  # 시각 없음 → 미정
    d = pd.DataFrame({"EPS Estimate": [43.59, 38.44, 1.2, -0.2], "Reported EPS": [None, 39.93, None, None],
                      "Surprise(%)": [None, 3.87, None, None]}, index=idx)
    df = rows_from_dates("MU", d, date(2026, 12, 15), date(2026, 12, 31))
    assert list(df["날짜"].dt.day) == [17, 22, 23]
    assert list(df["시점"]) == ["장 후", "장 전", "미정"]
    assert df.loc[0, "종목"] == "마이크론" and df.loc[0, "실제 EPS"] == 39.93 and df.loc[0, "서프라이즈(%)"] == 3.87
    assert pd.isna(df.loc[1, "실제 EPS"]) and df.loc[2, "예상 EPS"] == -0.2
    assert rows_from_dates("MU", pd.DataFrame(), date(2026, 12, 15), date(2026, 12, 31)).empty


def test_refresh_keeps_old_on_failure_and_skips_when_fresh(tmp_path):
    from data import earnings as e
    path = tmp_path / "e.json"
    idx = pd.DatetimeIndex([pd.Timestamp("2026-12-17 16:00", tz="America/New_York"),
                            pd.Timestamp("2026-09-30 16:00", tz="America/New_York")])  # 서머타임(-04:00)과 섞임
    good = pd.DataFrame({"EPS Estimate": [38.44, 31.82], "Reported EPS": [39.93, 33.42], "Surprise(%)": [3.87, 5.03]},
                        index=idx)
    assert e.refresh(path=path, fetch=lambda t: good)
    assert e.load_cache(path)["tickers"]["MU"][0]["rep"] == 39.93
    assert not e.refresh(path=path, fetch=lambda t: good)  # 6시간 안이면 건너뜀

    def bad(t):
        raise ConnectionError("down")
    assert e.refresh(force=True, path=path, fetch=bad)
    c = e.load_cache(path)
    assert c["tickers"]["MU"][0]["rep"] == 39.93 and "MU" in c["failed"]  # 실패해도 직전 값 유지
    back = e._from_records(c["tickers"]["MU"])
    assert e.rows_from_dates("MU", back, date(2026, 12, 15), date(2026, 12, 31)).loc[0, "시점"] == "장 후"
