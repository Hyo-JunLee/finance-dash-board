"""KRX 하루치 캐시: 거래일에 온 빈 응답은 휴장으로 영구 저장하지 않음 (2026-10-08 사례)."""
from datetime import date

import pandas as pd

from data import krx


def _setup(monkeypatch, tmp_path, naver_days):
    monkeypatch.setattr(krx, "DISK_DIR", tmp_path)
    monkeypatch.setattr(krx, "_call", lambda service, day: [])
    monkeypatch.setattr(krx, "_TRADED", {"at": 0.0, "since": date.max, "days": frozenset()})
    import data.market as m
    s = pd.Series(1.0, index=pd.to_datetime(naver_days))
    monkeypatch.setattr(m, "_naver_daily", lambda code, days: s)


def test_empty_on_trading_day_not_saved(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, ["2026-10-07", "2026-10-08", "2026-10-12"])
    assert krx.fetch_day("idx/kospi_dd_trd", date(2026, 10, 8)) == []
    assert not list(tmp_path.iterdir())               # 다음 조회 때 다시 받음


def test_empty_on_holiday_saved(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, ["2026-10-07", "2026-10-08", "2026-10-12"])
    krx.fetch_day("idx/kospi_dd_trd", date(2026, 10, 9))  # 한글날
    assert [p.name for p in tmp_path.iterdir()] == ["idx_kospi_dd_trd_20261009.json"]


def test_naver_failure_not_saved(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, [])
    import data.market as m

    def boom(code, days):
        raise RuntimeError("네이버 장애")
    monkeypatch.setattr(m, "_naver_daily", boom)
    krx.fetch_day("idx/kospi_dd_trd", date(2026, 10, 9))
    assert not list(tmp_path.iterdir())
