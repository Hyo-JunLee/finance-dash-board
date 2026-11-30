"""서프라이즈 지수 · FOMC 이벤트 스터디 · 오늘 무엇이 바뀌었나."""
from datetime import date, datetime

import pandas as pd

from data import fomc_event as fe
from data import surprise as su
from data import today_brief as tb


# ── 씨티식 서프라이즈 지수 ─────────────────────────────
def _sup(rows):
    return pd.DataFrame([{"발표(KST)": pd.Timestamp(t), "분야": f, "지표": n, "_diff": d, "실제": "", "예상": ""}
                         for t, f, n, d in rows])


def test_standardized_sign_and_min_sample():
    rows = [(f"2026-0{m}-05", "고용", "실업률", d) for m, d in zip(range(1, 6), [0.1, -0.1, 0.1, -0.1, 0.2])]
    rows += [("2026-01-05", "물가", "CPI (전월비)", 0.1)] * 3  # 표본 3개 → 제외
    z = su.standardized(_sup(rows))
    assert set(z["지표"]) == {"실업률"}
    assert z.iloc[-1]["z"] < 0 and z.iloc[-1]["그룹"] == "성장"  # 실업률 상회 = 경기에 나쁨


def test_citi_index_decay_weights():
    z = pd.DataFrame({"발표(KST)": pd.to_datetime(["2026-01-01", "2026-01-31"]), "그룹": ["성장", "성장"], "z": [1.0, -1.0]})
    idx = su.citi_index(z, pd.to_datetime(["2026-01-01", "2026-01-31", "2026-05-01"]))
    assert round(idx.loc["2026-01-01", "성장"]) == 100
    # 30일 지난 +1은 무게 0.5, 새 −1은 1 → (0.5 − 1) / 1.5 × 100 = −33
    assert round(idx.loc["2026-01-31", "성장"]) == -33
    assert idx.loc["2026-05-01", "성장"] != idx.loc["2026-05-01", "성장"]  # 90일 창 밖 → 비움


# ── FOMC 이벤트 스터디 ─────────────────────────────────
def test_decision_kinds():
    tgt = pd.Series([4.0, 4.0, 4.25, 4.25], index=pd.to_datetime(["2026-09-15", "2026-09-16", "2026-09-17", "2026-10-29"]))
    assert fe.decision(tgt, date(2026, 9, 16)) == "인상"
    assert fe.decision(tgt, date(2026, 10, 28)) == "동결"


def test_windows_past_and_upcoming():
    idx = pd.bdate_range("2026-11-02", "2026-11-27")
    panel = pd.DataFrame({"2년": [4.0 + i * 0.01 for i in range(len(idx))]}, index=idx)
    p = fe.windows(panel, "2년", [date(2026, 11, 18)], before=3, after=3)
    assert p[date(2026, 11, 18)].loc[-1] == 0 and round(p[date(2026, 11, 18)].loc[3]) == 4
    # 아직 안 열린 회의(12/02): 마지막 데이터 11/27은 결정일까지 영업일 3일 → k = −3
    up = fe.windows(panel, "2년", [date(2026, 12, 2)], before=5, after=3, base_k=-5)[date(2026, 12, 2)]
    assert up.dropna().index.max() == -3 and up.loc[-5] == 0 and up.loc[0] != up.loc[0]


# ── 오늘 무엇이 바뀌었나 ───────────────────────────────
def _snap(label, z, chg=0.1, kind="rate"):
    return {"label": label, "z": z, "chg": chg, "pct": 1.0, "kind": kind}


def test_moves_alert_or_calm():
    assert tb.moves({"a": _snap("미 10년물", 2.5), "b": _snap("VIX", 0.3, kind="index")}, 2.0)[0].startswith("⚡ 미 10년물 +10.0bp")
    calm = tb.moves({"a": _snap("미 10년물", 1.2), "b": _snap("달러", 0.4, kind="index")}, 2.0)[0]
    assert calm.startswith("😌") and "미 10년물" in calm


def test_news_uses_release_time_not_regenerated_time():
    now = datetime(2026, 12, 10, 9, 0)
    fomc = {"2026-10-28": {"headline": "지난 회의"}, "2026-12-09": {"headline": "이번 회의"}}  # 12/09 14:00 ET = 12/10 04:00 KST
    out = tb.news(now, [], [], fomc, None)
    assert out == ["🏛️ FOMC 12/09 성명서: 이번 회의"]


def test_ahead_events_and_fomc_dday():
    cal = pd.DataFrame({"일시(KST)": pd.to_datetime(["2026-12-05 22:30", "2026-12-07 22:30"]).tz_localize("Asia/Seoul"),
                        "지표": ["비농업 고용", "CPI"], "예상": ["150K", "-"], "_impact": ["High", "High"]})
    out = tb.ahead(datetime(2026, 12, 5, 9, 0), cal, [date(2026, 12, 9)])
    assert out[0] == "🗓️ 앞으로 24시간 주요 지표: 12/05(토) 22:30 비농업 고용 (예상 150K)"
    assert out[1].startswith("🏛️ FOMC 12/09(수) 결정 D-4")


# ── 장중 🟢 판정 ───────────────────────────────────────
def test_session_open_kr_and_cme():
    from data.market import session_open
    T = pd.Timestamp
    assert session_open("kospi", "", T("2026-11-30 15:29"))
    assert not session_open("kospi", "", T("2026-11-30 15:45"))          # 마감 직후 30분 안이어도 장중 아님
    assert not session_open("kospi", "", T("2026-11-29 11:00"))          # 일요일
    assert session_open("es", "ES=F", T("2026-12-01 06:30"))             # 11/30 16:30 ET
    assert not session_open("es", "ES=F", T("2026-12-01 07:20"))         # 17:20 ET 일일 휴장
    assert not session_open("es", "ES=F", T("2026-11-28 07:20"))         # 금 17:20 ET 이후 주말
    assert session_open("es", "ES=F", T("2026-11-30 08:30"))             # 일 18:30 ET 재개
    assert session_open("btc", "BTC-USD", T("2026-11-29 03:00"))
