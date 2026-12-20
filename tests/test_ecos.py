"""한국은행 ECOS: 값 계산, 새 값 = 발표 기록, 캘린더 행."""
from datetime import date, datetime

from data import ecos

KST = ecos.KST


def _search(rows):
    return {"StatisticSearch": {"row": rows}}


def fake_get(cpi_last="120.4", ks_cpi=("202611", "120.4")):
    """CPI만 실제 모양으로 돌려주는 가짜 ECOS (나머지 지표는 빈 응답)."""
    def get(path):
        if path.startswith("KeyStatisticList"):
            return {"KeyStatisticList": {"row": [{"KEYSTAT_NAME": "소비자물가지수", "CYCLE": ks_cpi[0], "DATA_VALUE": ks_cpi[1]}]}}
        if "/901Y009/" in path:
            rows = [{"TIME": "202510", "DATA_VALUE": "117.5"}, {"TIME": "202511", "DATA_VALUE": "117.2"},
                    {"TIME": "202512", "DATA_VALUE": "117.3"}, {"TIME": "202610", "DATA_VALUE": "120.73"},
                    {"TIME": "202611", "DATA_VALUE": cpi_last}]
            if ks_cpi[0] == "202612":
                rows.append({"TIME": "202612", "DATA_VALUE": "120.6"})
            return _search(rows)
        return _search([])
    return get


def test_value_and_shift():
    spec = ecos.BY_KEY["cpi"]
    vals = {"202511": 117.2, "202611": 120.4, "202610": 120.73, "202510": 117.5}
    assert ecos.value(spec, vals, "202611") == "2.7%"
    assert ecos.value(ecos.BY_KEY["ca"], {"202610": 50359.0}, "202610") == "503.6억달러"
    assert ecos.value(ecos.BY_KEY["fx"], {"202611": 449255974.0}, "202611") == "4,492.6억달러"
    assert ecos.value(ecos.BY_KEY["ip"], {"202610": 120.3, "202609": 122.9}, "202610") == "-2.1%"
    assert ecos._shift("202601", "M", 1) == "202512" and ecos._shift("2026Q1", "Q", 1) == "2025Q4"
    assert ecos.period_label("2026Q3") == "2026년 3분기" and ecos.period_label("202611") == "11월"


def test_check_baseline_then_release(tmp_path, monkeypatch):
    monkeypatch.setattr(ecos.config, "ECOS_API_KEY", "x")
    path = tmp_path / "e.json"
    t0 = datetime(2026, 12, 20, 12, 0, tzinfo=KST)
    assert ecos.check(t0, get=fake_get(), path=path) == []  # 처음: 기준점만
    assert ecos.load(path)["last"]["cpi"] == ["202611", "2.7%"]
    assert ecos.check(t0, get=fake_get(), path=path) == []  # 그대로면 발표 없음
    t1 = datetime(2027, 1, 5, 9, 12, tzinfo=KST)  # 12월 CPI가 보임 (발표 08:00)
    new = ecos.check(t1, get=fake_get(ks_cpi=("202612", "120.6")), path=path)
    assert [(r["key"], r["period"], r["actual"], r["previous"]) for r in new] == [("cpi", "202612", "2.8%", "2.7%")]
    rows = ecos.calendar_rows(date(2027, 1, 4), path=path)
    assert len(rows) == 1 and rows[0]["_act"] == "2.8%" and rows[0]["예상"] is None
    assert rows[0]["지표"] == "CPI (전년비) · 12월" and f"{rows[0]['일시(KST)']:%m/%d %H:%M}" == "01/05 08:00"
    assert ecos.calendar_rows(date(2026, 12, 21), path=path) == []


def test_shown_at_uses_seen_time_before_standard():
    r = {"key": "cpi", "seen": "2027-01-05T07:30:00+09:00"}
    assert f"{ecos.shown_at(r):%H:%M}" == "07:30"
    r = {"key": "ppi", "seen": "2027-01-21T06:20:00+09:00"}
    assert f"{ecos.shown_at(r):%H:%M}" == "06:00"
