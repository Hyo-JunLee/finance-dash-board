from datetime import date

from data import fred


def _fake(monkeypatch, today):
    def get(path, **kw):
        if path == "series/release":
            return {"releases": [{"id": 180}]}
        return {"release_dates": [{"date": d} for d in ("2026-12-03", "2026-12-10", "2026-12-17")]}
    monkeypatch.setattr(fred, "_get", get)
    monkeypatch.setattr(fred, "fred_today", lambda: today)
    fred.fetch_next_release_date.clear()


def test_release_day_skips_just_released(monkeypatch):
    _fake(monkeypatch, date(2026, 12, 3))
    assert fred.fetch_next_release_date("ICSA") == date(2026, 12, 3)  # 발표 전(flash 판단용)엔 오늘
    assert fred.fetch_next_release_date("ICSA", after=date(2026, 12, 3)) == date(2026, 12, 10)


def test_old_after_does_not_move_past_today(monkeypatch):
    _fake(monkeypatch, date(2026, 12, 3))
    assert fred.fetch_next_release_date("ICSA", after=date(2026, 11, 26)) == date(2026, 12, 3)
