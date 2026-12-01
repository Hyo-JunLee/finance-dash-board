from data import watchlist as wl


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(wl.config, "WATCHLIST_FILE", tmp_path / "watchlist.json")


def test_normalize():
    assert wl.normalize(" brk.b ") == "BRK-B"


def test_short_name():
    assert wl.short_name("IonQ, Inc.") == "IonQ"
    assert wl.short_name("Robinhood Markets, Inc.") == "Robinhood Markets"
    assert wl.short_name("ProShares UltraPro QQQ") == "ProShares UltraPro QQQ"


def test_add_remove(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    ok, _ = wl.add("ionq", lookup=lambda t: {"name": "IonQ", "sector": "기술"})
    assert ok and wl.load() == {"IONQ": {"name": "IonQ", "sector": "기술"}}
    ok, msg = wl.add("IONQ", lookup=lambda t: {"name": "x", "sector": "y"})
    assert not ok and "이미" in msg
    wl.remove("IONQ")
    assert wl.load() == {}


def test_add_rejects_bad_or_unknown(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    assert not wl.add("엔비디아", lookup=lambda t: {"name": "", "sector": ""})[0]
    assert not wl.add("ZZZZQ", lookup=lambda t: None)[0]
    assert wl.load() == {}


def test_load_tolerates_broken_file(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    (tmp_path / "watchlist.json").write_text("{broken")
    assert wl.load() == {}
