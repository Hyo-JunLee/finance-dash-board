"""🧭 오늘 무엇이 바뀌었나 — 데일리 브리핑 맨 위 3~6줄 브리핑 (AI 없이 규칙으로, 토큰 0).

순서
1) 시세: 평소 하루 변동의 Z_ALERT배 이상 움직인 카드(⚡). 없으면 가장 크게 움직인 2개를 '평소 범위'로
2) 지난 24시간 새로 나온 것: 🧠 발표 해석 · 🏛️ FOMC 성명서 · 🗣️ 정책 관련 연준 발언 · 🧭 10년물 AI 판단
3) 앞으로 24시간 일정: 중요도 '높음' 미국 지표 (KST) + FOMC D-day(7일 안)
"""
from datetime import date, datetime, timedelta

import pandas as pd

WD = "월화수목금토일"


def _chg(snap: dict) -> str:
    if snap["kind"] in ("rate", "spread"):
        return f"{snap['chg'] * 100:+.1f}bp"
    return f"{snap['pct']:+.2f}%"


def moves(snaps: dict, z_alert: float, top: int = 2) -> list[str]:
    ok = [s for s in snaps.values() if s and s.get("z") == s.get("z")]
    big = sorted([s for s in ok if abs(s["z"]) >= z_alert], key=lambda s: -abs(s["z"]))
    if big:
        return ["⚡ " + " · ".join(f"{s['label']} {_chg(s)} (평소의 {abs(s['z']):.1f}배)" for s in big[:4])]
    calm = sorted(ok, key=lambda s: -abs(s["z"]))[:top]
    if not calm:
        return []
    return ["😌 이례적 변동 없음 · 가장 크게 움직인 것: "
            + " · ".join(f"{s['label']} {_chg(s)} (평소의 {abs(s['z']):.1f}배)" for s in calm)]


def _kst(t: datetime) -> str:
    return f"{t:%m/%d}({WD[t.weekday()]}) {t:%H:%M}"


def news(now: datetime, insights: list[dict], speeches: list[dict], fomc: dict, bond_view: dict | None,
         hours: int = 24) -> list[str]:
    """now: KST naive. 지난 hours시간에 새로 나온 해석·연준·판단."""
    since = now - timedelta(hours=hours)
    out = []
    for ins in insights:
        try:
            made = pd.Timestamp(ins["created"]).tz_convert("Asia/Seoul").tz_localize(None)
        except Exception:
            continue
        if made >= since and ins.get("headline"):
            out.append(f"🧠 {ins.get('when_kst', '')} 발표 해석: {ins['headline']}")
    for d, v in (fomc or {}).items():
        try:  # 분석을 다시 만든 시각이 아니라 성명서 발표 시각(미 동부 14:00) 기준
            made = pd.Timestamp(f"{d} 14:00").tz_localize("America/New_York").tz_convert("Asia/Seoul").tz_localize(None)
        except Exception:
            continue
        if since <= made <= now and v.get("headline"):
            out.append(f"🏛️ FOMC {pd.Timestamp(d):%m/%d} 성명서: {v['headline']}")
    rel = [s for s in speeches if str(s.get("policy_relevant")) == "True" and s.get("headline")]
    for s in rel:
        try:
            t = pd.Timestamp(s["time"])
        except Exception:
            continue
        if t >= since:
            out.append(f"🗣️ {s.get('speaker_ko') or s.get('speaker')}: {s['headline']}")
    if bond_view:
        try:
            made = pd.Timestamp(bond_view["generated_at"])
            w = bond_view["windows"].get("1주") or next(iter(bond_view["windows"].values()))
            if made >= since:
                out.append(f"🧭 10년물 판단 ({bond_view.get('reason', '')}): {w['headline']}")
        except Exception:
            pass
    return out


def ahead(now: datetime, cal: pd.DataFrame | None, fomc_days: list[date], hours: int = 24) -> list[str]:
    out = []
    if cal is not None and not cal.empty:
        t = cal["일시(KST)"].dt.tz_localize(None) if cal["일시(KST)"].dt.tz is not None else cal["일시(KST)"]
        hi = cal[(cal["_impact"] == "High") & (t >= now) & (t <= now + timedelta(hours=hours))]
        if len(hi):
            items = [f"{_kst(x['일시(KST)'])} {x['지표']}" + (f" (예상 {x['예상']})" if x["예상"] not in ("", "-", None) else "")
                     for _, x in hi.iterrows()]
            out.append("🗓️ 앞으로 24시간 주요 지표: " + " · ".join(items[:4]))
    nxt = [d for d in fomc_days if d >= now.date()]
    if nxt and (nxt[0] - now.date()).days <= 7:
        dd = (nxt[0] - now.date()).days
        out.append(f"🏛️ FOMC {nxt[0]:%m/%d}({WD[nxt[0].weekday()]}) 결정 " + ("오늘 밤(KST 새벽 발표)" if dd == 0 else f"D-{dd}")
                   + " — 채권 › FOMC 전후 탭에서 과거 평균 경로와 비교")
    return out


def build(now: datetime, snaps: dict, z_alert: float, insights: list[dict], speeches: list[dict], fomc: dict,
          bond_view: dict | None, cal: pd.DataFrame | None, fomc_days: list[date]) -> list[str]:
    return moves(snaps, z_alert) + news(now, insights, speeches, fomc, bond_view) + ahead(now, cal, fomc_days)
