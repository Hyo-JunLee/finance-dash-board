"""10년물 AI 판단(채권 › 곡선 분해 맨 위)을 언제 새로 만들지 정한다 — 매일 대신 '주간 정기 + 이벤트'.

alerts.py가 10분마다 check_and_run()을 부른다.
- 주간 정기: 토요일 09:00 KST 이후 (주간 리뷰와 같은 시점, 재무부 금요일 종가를 기다림) → 주간 리뷰가 이 결론을 인용
- 이벤트: 평일 08:30 KST 이후, 지난 판단 뒤에 아래 중 하나가 있었으면 그날 한 번
  · CPI·고용(비농업)·PCE 발표 (🧠 발표 해석 기록 기준)
  · FOMC 결정 (미 동부 14:00 성명서)
  · 10년물 하루 변화 |Δ| ≥ 10bp (재무부 종가)
"""
import json
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

import config

KST, NY = ZoneInfo("Asia/Seoul"), ZoneInfo("America/New_York")
BIG_EVENTS = {"cpi": "CPI", "core cpi": "CPI", "nonfarm payrolls": "고용", "pce price index": "PCE",
              "core pce price index": "PCE"}
MOVE_BP = 10.0
ATTEMPTS = config.CACHE_DIR / "bond_view_attempts.json"
MAX_ATTEMPTS = 3
EVENT_TIME = (8, 30)


def last_generated() -> datetime | None:
    try:
        return datetime.fromisoformat(json.loads(config.BOND_VIEW_FILE.read_text())["generated_at"]).replace(tzinfo=KST)
    except Exception:
        return None


def next_weekly(now: datetime) -> datetime:
    """다음 정기 갱신 시각 (토요일 09:00 KST)."""
    from data.weekly_review import READY_KST
    now = now.astimezone(KST)
    d = now.date() + timedelta(days=(5 - now.weekday()) % 7)
    t = datetime.combine(d, time(*READY_KST), tzinfo=KST)
    return t if t > now else t + timedelta(days=7)


def weekly_due(now: datetime, last: datetime | None) -> bool:
    from data.weekly_review import READY_KST, due, week_friday
    if not due(now):
        return False
    fri = week_friday(now)
    ready = datetime.combine(fri + timedelta(days=1), time(*READY_KST), tzinfo=KST)
    return last is None or last < ready


def weekly_pending(now: datetime) -> bool:
    """토요일 정기 10년물 판단을 아직 못 만들었고 재시도 횟수도 남아 있음 → 주간 리뷰가 기다릴 때.
    (2026-12-05: 판단이 JSON 오류로 실패한 사이 주간 리뷰가 먼저 작성돼 전날 이벤트 판단을 인용함)"""
    now = now.astimezone(KST)
    if not weekly_due(now, last_generated()):
        return False
    try:
        state = json.loads(ATTEMPTS.read_text())
    except Exception:
        return True
    return not (state.get("key") == f"{now:%Y-%m-%d}|주간 정기" and state.get("n", 0) >= MAX_ATTEMPTS)


def event_reason(now: datetime, last: datetime | None, insights: list[dict], fomc: list[date],
                 ten_y: pd.Series | None) -> str | None:
    now = now.astimezone(KST)
    if now.weekday() >= 5 or (now.hour, now.minute) < EVENT_TIME:
        return None
    if last is not None and last.astimezone(KST).date() >= now.date():
        return None  # 하루 한 번
    since = last or now - timedelta(days=3)
    reasons = []
    for ins in insights:
        try:
            made = datetime.fromisoformat(ins["created"])
        except Exception:
            continue
        if since < made <= now:
            hit = {BIG_EVENTS[e.lower()] for e in ins.get("events", []) if e.lower() in BIG_EVENTS}
            reasons += sorted(hit - set(reasons))
    for d in fomc:
        if since < datetime.combine(d, time(14, 0), tzinfo=NY) <= now and "FOMC" not in reasons:
            reasons.append("FOMC")
    if ten_y is not None and len(ten_y) > 1:
        chg = ten_y.diff().dropna() * 100
        first_new = (since.astimezone(KST) - timedelta(days=1)).date()  # KST 아침 판단엔 전날 미 동부 종가까지 들어 있음
        big = chg[(chg.index.date > first_new) & (chg.abs() >= MOVE_BP)]
        if len(big):
            reasons.append(f"10년물 하루 {big.iloc[-1]:+.0f}bp({big.index[-1]:%m/%d})")
    return "이벤트: " + " · ".join(reasons) if reasons else None


def check_and_run(log=None, now: datetime | None = None) -> str | None:
    """할 때면 summarize_bond_view(reason)을 실행하고 이유를 돌려준다."""
    now = (now or datetime.now(KST)).astimezone(KST)
    last = last_generated()
    reason = None
    if weekly_due(now, last):
        from data.weekly_review import WAIT_UNTIL_KST, week_friday
        fri = week_friday(now)
        if now.weekday() == 5 and now.hour < WAIT_UNTIL_KST:
            from data.rates import NOMINAL, get_treasury_curve
            try:
                cur = get_treasury_curve(fri - timedelta(days=10), NOMINAL)
                if not len(cur) or cur.index[-1].date() < fri:
                    return None  # 금요일 종가를 기다림
            except Exception:
                return None
        reason = "주간 정기"
    else:
        from data.macro_regime import fomc_meetings
        from data.rates import NOMINAL, get_treasury_curve
        from data.release_insight import load as load_insights
        try:
            ten_y = get_treasury_curve(now.date() - timedelta(days=20), NOMINAL)["10 Yr"].dropna()
        except Exception:
            ten_y = None
        try:
            fomc = fomc_meetings()
        except Exception:
            fomc = []
        reason = event_reason(now, last, load_insights(), fomc, ten_y)
    if not reason:
        return None
    key = f"{now:%Y-%m-%d}|{reason}"  # 실패가 반복되면 10분마다 토큰을 쓰지 않게 하루·이유당 3번까지만
    try:
        state = json.loads(ATTEMPTS.read_text())
    except Exception:
        state = {}
    n = state.get("n", 0) if state.get("key") == key else 0
    if n >= MAX_ATTEMPTS:
        return None
    ATTEMPTS.write_text(json.dumps({"key": key, "n": n + 1}, ensure_ascii=False))
    from summarize import summarize_bond_view
    if log:
        log.info(f"[10년물 판단] 실행 — {reason}")
    summarize_bond_view(reason)
    return reason
