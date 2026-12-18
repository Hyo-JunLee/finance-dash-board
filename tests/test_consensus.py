

def test_nasdaq_get_backoff(tmp_path):
    import pytest

    from data import consensus as c
    path, calls = tmp_path / "b.json", []

    class Ok:
        def raise_for_status(self): pass
        def json(self): return {"data": {"rows": [1]}}

    def down(*a, **k):
        calls.append(1)
        raise ConnectionError("reset")
    with pytest.raises(ConnectionError):
        c.nasdaq_get(c.API, {}, get=down, path=path, now=1000)
    assert c.backoff_state(path)["fails"] == 1 and c.backoff_state(path)["until"] == 1000 + 1800
    with pytest.raises(c.NasdaqBackoff):  # 쉬는 중엔 요청 자체를 안 함
        c.nasdaq_get(c.API, {}, get=down, path=path, now=1000 + 1799)
    assert len(calls) == 1
    with pytest.raises(ConnectionError):
        c.nasdaq_get(c.API, {}, get=down, path=path, now=1000 + 1800)
    assert c.backoff_state(path)["until"] == 2800 + 3600  # 두 번째 실패 → 1시간
    for k in range(10):
        try:
            c.nasdaq_get(c.API, {}, get=down, path=path, now=10 ** 6 * (k + 1))
        except ConnectionError:
            pass
    st = c.backoff_state(path)
    assert st["until"] - 10 ** 7 == c.BACKOFF_MAX  # 최대 6시간
    assert c.nasdaq_get(c.API, {}, get=lambda *a, **k: Ok(), path=path, now=10 ** 8) == {"data": {"rows": [1]}}
    assert not path.exists()  # 성공하면 초기화
