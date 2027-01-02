from datetime import date

import pytest
import requests

from data import rates

CSV = "Date,10 Yr\n12/31/2026,5.21\n12/30/2026,5.06\n"


class R:
    def __init__(self, code, text=""):
        self.status_code, self.text = code, text

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def _setup(monkeypatch, tmp_path, today, resp):
    monkeypatch.setattr(rates.config, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(rates, "_ny_today", lambda: today)
    monkeypatch.setattr(rates.requests, "get", lambda *a, **k: resp(a[0]))
    rates._treasury_year.clear()


def test_new_year_file_missing_is_empty(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, date(2027, 1, 2), lambda u: R(404) if "2027" in u else R(200, CSV))
    assert rates._treasury_year(2027).empty  # 새해 첫 거래일 전: 올해 파일 없음 → 빈 표 (예외 아님)
    assert rates._treasury_year(2026).index.max().date() == date(2026, 12, 31)
    assert not (tmp_path / "treasury_2026.pkl").exists()  # 새해 사흘째 전엔 지난해도 굳히지 않음


def test_last_year_saved_from_jan3(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, date(2027, 1, 4), lambda u: R(200, CSV))
    rates._treasury_year(2026)
    assert (tmp_path / "treasury_2026.pkl").exists()


def test_last_year_404_still_raises(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, date(2027, 1, 4), lambda u: R(404))
    with pytest.raises(requests.HTTPError):
        rates._treasury_year(2026)
