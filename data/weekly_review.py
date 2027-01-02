"""📝 주간 채권·매크로 리뷰 초안 (매주 토요일 아침, alerts.py가 10분마다 점검 → 화면·텔레그램·마크다운 파일).

1) 코드가 한 주의 숫자를 모은다 (금요일 종가 vs 직전 금요일 종가)
   - 미 국채 2·5·10·30년, 10Y−2Y, 10년 실질금리·BEI (재무부 종가)
   - 주요국 10년물 1주 변화 (CNBC) · FOMC 회의별 시장 금리 경로 1주 변화 (연방기금금리 선물)
   - 이번 주 중요 지표 결과(실제·예상·이전, ForexFactory+Nasdaq)와 🧠 발표 해석 한 줄
   - 국채 입찰 결과(응찰률·테일·평가) · FOMC 성명서·연준 인사 발언 판정 · 주식·달러·유가·금 주간 등락
   - 다음 주 일정: 중요 지표(Nasdaq), 국채 입찰 예정, 중앙은행 회의, 연준 인사 발언
   - 🧭 10년물 AI 판단(채권 화면, 같은 토요일 먼저 작성)의 결론 → 리뷰가 인용
2) claude -p 가 "~음/~함" 체로 리뷰 초안을 쓴다. 입력에 없는 숫자는 다시 요청 → 그래도 있으면 그 문장 삭제
3) 결과: .cache/weekly_review.json(주별 누적) · collected/weekly/YYYY-MM-DD.md(직접 고쳐 쓰는 초안) · 텔레그램 요약
"""
import html
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

import config

NY, KST = ZoneInfo("America/New_York"), ZoneInfo("Asia/Seoul")
STORE = config.CACHE_DIR / "weekly_review.json"
ARCHIVE = config.BASE_DIR / "collected" / "weekly"
READY_KST = (9, 0)     # 토요일 09:00 (미 동부 금요일 19~20시) 이후 — 재무부 금요일 종가 공개 뒤
WAIT_UNTIL_KST = 15    # 토요일 15시까지는 금요일 종가가 없으면 기다림, 그 뒤엔 있는 값으로 진행
KEY_EVENTS = ("CPI", "PCE", "Nonfarm Payrolls", "Unemployment Rate", "GDP", "Retail Sales", "ISM", "JOLTS", "PPI",
              "Average Hourly Earnings", "Michigan Consumer Sentiment", "Initial Jobless Claims", "Durable Goods",
              "Consumer Confidence", "ADP", "Fed Chair", "Interest Rate Decision", "FOMC")


def week_friday(now: datetime | None = None) -> date:
    """리뷰 대상 주의 금요일 (미 동부 기준 가장 최근에 끝난 금요일)."""
    ny = (now or datetime.now(KST)).astimezone(NY)
    d = ny.date() - timedelta(days=(ny.weekday() - 4) % 7)
    if d == ny.date() and ny.hour < 17:  # 금요일 장 마감 전이면 지난주
        d -= timedelta(days=7)
    return d


def due(now: datetime | None = None) -> bool:
    """토요일 09:00 KST 이후면 그 주 리뷰를 만들 때. (토~다음 금요일 사이 언제든 따라잡기)"""
    now = (now or datetime.now(KST)).astimezone(KST)
    fri = week_friday(now)
    ready = datetime(fri.year, fri.month, fri.day, *READY_KST, tzinfo=KST) + timedelta(days=1)
    return now >= ready


def _clean(v) -> str:
    return html.unescape(str(v or "")).replace("\xa0", " ").strip()


def kst_label(d: date, et_time: str | None) -> str:
    """미 동부 날짜·시각 → '12/02(수) 00:00 KST' (시각이 없으면 미 동부 날짜만)."""
    wd = "월화수목금토일"
    try:
        hh, mm = map(int, str(et_time).strip().split(":"))
    except (TypeError, ValueError):
        return f"{d:%m/%d}({wd[d.weekday()]}) (미 동부 날짜)"
    k = datetime(d.year, d.month, d.day, hh, mm, tzinfo=NY).astimezone(KST)
    return f"{k:%m/%d}({wd[k.weekday()]}) {k:%H:%M} KST"


def _last(s: pd.Series, d: date) -> tuple[float | None, date | None]:
    s = s.dropna()
    s = s[s.index.normalize() <= pd.Timestamp(d)]
    return (float(s.iloc[-1]), s.index[-1].date()) if len(s) else (None, None)


def _bp(a, b) -> str:
    return f"{(a - b) * 100:+.1f}bp" if a is not None and b is not None else "-"


# ── 1) 숫자 모으기 ─────────────────────────────────────
def last_session(fri: date) -> date:
    """그 주 마지막 거래일 — 금요일이 휴장(1/1·성금요일 등)이면 그 전 평일."""
    from data.global_markets import nyse_holiday
    d = fri
    while d.weekday() >= 5 or nyse_holiday(d):
        d -= timedelta(days=1)
    return d


def _rates(fri: date, prev: date) -> tuple[list[str], bool]:
    from data.rates import NOMINAL, REAL, get_treasury_curve
    cur = get_treasury_curve(prev - timedelta(days=10), NOMINAL)
    real = get_treasury_curve(prev - timedelta(days=10), REAL)
    have_fri = len(cur) and cur.index[-1].date() >= last_session(fri)
    lines = []
    for col, name in (("2 Yr", "2년"), ("5 Yr", "5년"), ("10 Yr", "10년"), ("30 Yr", "30년")):
        a, da = _last(cur[col], fri)
        b, _ = _last(cur[col], prev)
        lines.append(f"미 국채 {name}: {a:.2f}% (주간 {_bp(a, b)}, 기준 {da:%m/%d})")
    s210 = (cur["10 Yr"] - cur["2 Yr"]) * 100
    a, _ = _last(s210, fri)
    b, _ = _last(s210, prev)
    lines.append(f"10Y−2Y: {a:+.0f}bp (주간 {a - b:+.1f}bp)")
    r_a, _ = _last(real["10 YR"], fri)
    r_b, _ = _last(real["10 YR"], prev)
    n_a, _ = _last(cur["10 Yr"], fri)
    n_b, _ = _last(cur["10 Yr"], prev)
    if r_a is not None and r_b is not None:
        lines.append(f"10년 실질금리(TIPS): {r_a:.2f}% (주간 {_bp(r_a, r_b)}) · 10년 BEI: {n_a - r_a:.2f}% "
                     f"(주간 {_bp(n_a - r_a, n_b - r_b)})")
    return lines, bool(have_fri)


def _global(fri: date) -> list[str]:
    from data import global_rates as gr
    q, hist = gr.quotes(), gr.history()
    t = gr.table(q, hist, datetime(fri.year, fri.month, fri.day) + timedelta(days=1))
    t10 = t[(t["만기"] == "10Y") & (t["나라"] != "미국")]  # 미국은 재무부 종가 쪽에 (출처가 다르면 숫자가 어긋남)
    return [f"{r['나라']} 10년: {r['금리']:.2f}% (주간 {r['1주']:+.1f}bp)" for _, r in t10.iterrows()
            if pd.notna(r["1주"])]


def _path(fri: date) -> list[str]:
    from data.fedwatch import path_compare
    pc = path_compare(fri + timedelta(days=1))
    snap = pc["snap"][["오늘", "1주 전"]].dropna()
    out = []
    for d, r in snap.head(6).iterrows():
        out.append(f"{d:%Y-%m-%d} FOMC 후 시장 금리: {r['오늘']:.2f}% (1주 전 {r['1주 전']:.2f}%, {(r['오늘'] - r['1주 전']) * 100:+.0f}bp)")
    return out


def _fedwatch_next(fri: date) -> list[str]:
    from data.fedwatch import fedwatch
    fw = fedwatch(fri + timedelta(days=1))
    if not fw:
        return []
    r = fw[0]
    return [f"다음 FOMC({r['날짜']:%m/%d}) 확률: 인하 {r['인하']:.0%} · 동결 {r['동결']:.0%} · 인상 {r['인상']:.0%}"]


def _releases(mon: date, fri: date) -> list[str]:
    """이번 주 중요 지표 결과 (Nasdaq 캘린더: 실제·예상·이전) + 🧠 발표 해석 헤드라인."""
    from data.consensus import fetch_day
    from data.release_insight import load as load_insights
    out = []
    d = mon
    while d <= fri:
        try:
            rows = fetch_day(d)
        except Exception:
            rows = []
        for r in rows:
            name = r.get("eventName") or ""
            actual = _clean(r.get("actual"))
            if actual and "Speaks" not in name and any(k.lower() in name.lower() for k in KEY_EVENTS):
                out.append(f"{d:%m/%d} {name}: 실제 {actual} · 예상 {_clean(r.get('consensus')) or '-'} · "
                           f"이전 {_clean(r.get('previous')) or '-'}")
        d += timedelta(days=1)
    for ins in load_insights():
        try:
            t = pd.Timestamp(ins["slot"].replace(" ET", ""))
        except Exception:
            continue
        if mon <= t.date() <= fri and ins.get("headline"):
            out.append(f"🧠 발표 해석({t:%m/%d}): {ins['headline']}" + (f" / 장 마감: {ins['close']['text']}"
                                                                     if isinstance(ins.get("close"), dict) else ""))
    return out


def _auctions(mon: date, fri: date, nxt_mon: date, nxt_fri: date) -> tuple[list[str], list[str]]:
    from data.bonds import auctions
    a = auctions()
    done, plan = [], []
    for _, r in a.iterrows():
        d = r["입찰일"].date()
        if mon <= d <= fri and pd.notna(r["응찰률"]):
            tail = f", 근사 테일 {r['근사 테일(bp)']:+.1f}bp" if pd.notna(r["근사 테일(bp)"]) else ""
            done.append(f"{d:%m/%d} {r['만기']} 입찰: 낙찰 {r['낙찰금리(%)']:.3f}%, 응찰률 {r['응찰률']:.2f}배"
                        f"(직전 6회 평균 {r['응찰률 6회평균']:.2f}){tail} → {r['평가']}")
        elif nxt_mon <= d <= nxt_fri:
            plan.append(f"{d:%m/%d} {r['만기']} 국채 입찰 (${r['발행액($bn)']:.0f}bn)")
    return done, plan


def _fed(mon: date, fri: date) -> list[str]:
    from data import fed_comms as fc
    out = []
    for d, ai in json.loads(fc.DIFF_STORE.read_text()).items() if fc.DIFF_STORE.exists() else []:
        if mon <= date.fromisoformat(d) <= fri:
            out.append(f"FOMC 성명서({d}): {ai['tone']} — {ai['headline']}")
    from data.macro_regime import fomc_meetings
    bo = fc.blackout(fomc_meetings(), fri)
    if bo and bo[0] <= fri + timedelta(days=7) and bo[1] >= mon:
        out.append(f"FOMC 블랙아웃 {bo[0]:%m/%d}~{bo[1]:%m/%d} ({bo[2]:%m/%d} FOMC) — 이 기간엔 연준 인사의 정책 발언 없음")
    for s in fc.load_speeches():
        t = datetime.fromisoformat(s["time"]).replace(tzinfo=KST).astimezone(NY).date()
        if mon <= t <= fri and s["policy_relevant"]:
            score = "판정 보류" if s.get("stance_unverified") else fc.STANCE_LABEL[s["stance"]]
            out.append(f"{s.get('speaker_ko') or s['speaker']} {s['kind']}({t:%m/%d}, {score}): {s['headline']}"
                       + (f" / 함의: {s['implication']}" if s.get("implication") else ""))
    return out


def _markets(fri: date, prev: date) -> list[str]:
    from data.market import SUMMARY_ITEMS, get_price_series
    out = []
    for key in ("spx", "ndx", "dxy", "wti", "gold", "vix", "usdkrw"):
        label, src, sym, kind = SUMMARY_ITEMS[key]
        s = get_price_series(src, sym, 30)
        s = s.groupby(s.index.normalize()).last() if len(s) else s
        a, _ = _last(s, fri)
        b, _ = _last(s, prev)
        if a is not None and b:
            out.append(f"{label}: {a:,.2f} (주간 {(a / b - 1) * 100:+.2f}%)")
    return out


def _next_week(nxt_mon: date, nxt_fri: date) -> list[str]:
    from data.central_banks import meetings
    from data.consensus import fetch_day
    out = []
    d = nxt_mon
    while d <= nxt_fri:
        try:
            rows = fetch_day(d)
        except Exception:
            rows = []
        for r in rows:
            name = r.get("eventName") or ""
            if any(k.lower() in name.lower() for k in KEY_EVENTS) or ("Speaks" in name and ("Fed" in name or "FOMC" in name)):
                cons = _clean(r.get("consensus"))
                out.append(f"{kst_label(d, r.get('gmt'))} {name}"
                           + (f" (예상 {cons})" if cons else ""))
        d += timedelta(days=1)
    # Nasdaq 차단 중엔 위 목록이 ForexFactory(이번 주만)라 다음 주가 비어 있음 → 발표 기관 공식 일정(BEA·Census·OMB)으로 보탬
    have = " ".join(out).lower()
    try:
        from data.release_schedule import events
        for e in events(nxt_mon, nxt_fri):
            keys = {"CPI": ["cpi"], "PPI": ["ppi"], "고용보고서": ["nonfarm", "unemployment rate"], "PCE": ["pce"],
                    "GDP": ["gdp"], "소매판매": ["retail sales"], "내구재": ["durable"],
                    "고용비용지수": ["employment cost"]}.get(e["short"], [e["short"].lower()])
            if not any(k in have for k in keys):
                out.append(f"{kst_label(e['date'], e['et'])} {e['name']}")
    except Exception:
        pass
    if not any("Speaks" in x for x in out):  # 연준 인사 발언: 연준 공식 일정 (Nasdaq 목록에 발언이 없을 때)
        try:
            from data.fed_comms import upcoming_events
            wd = "월화수목금토일"
            for e in upcoming_events(14, nxt_mon):
                if nxt_mon <= e["date"] <= nxt_fri:
                    t = e["time"]
                    when = (f"{t:%m/%d}({wd[t.weekday()]}) {t:%H:%M} KST" if t
                            else f"{e['date']:%m/%d}({wd[e['date'].weekday()]}) (미 동부 날짜)")
                    out.append(f"{when} {e['speaker']} {e['kind']}"
                               + (f" — {e['topic']}" if e.get("topic") and "announced" not in e["topic"] else ""))
        except Exception:
            pass
    for bank, days in meetings().items():
        for m in days:
            if nxt_mon <= m <= nxt_fri + timedelta(days=1):
                out.append(f"{m:%m/%d} {bank} 통화정책 결정")
    return out


def bond_view(fri: date) -> dict | None:
    """그 주 금요일 이후 만든 10년물 AI 판단(채권 화면) — 주간 리뷰가 인용."""
    try:
        v = json.loads(config.BOND_VIEW_FILE.read_text())
    except Exception:
        return None
    if datetime.fromisoformat(v["generated_at"]).date() < fri:
        return None
    return v


def _bond_view(fri: date) -> list[str]:
    v = bond_view(fri)
    if not v:
        return ["(이번 주 판단 없음)"]
    out = [f"작성: {v['generated_at']} KST · 이유: {v.get('reason', '-')}"]
    for w, x in v.get("windows", {}).items():
        drv = ", ".join(f"{d['factor']} {d['direction']}({d['role']})" for d in x.get("drivers", []))
        out.append(f"{w}: {x['headline']} / {x['explanation']}" + (f" / 요인: {drv}" if drv else "")
                   + f" / 확신도 {x['confidence']}")
    return out


def build_facts(fri: date) -> tuple[str, dict]:
    mon, prev = fri - timedelta(days=4), fri - timedelta(days=7)
    nxt_mon, nxt_fri = fri + timedelta(days=3), fri + timedelta(days=7)
    sections, info = {}, {}

    def put(name, fn):
        try:
            sections[name] = fn()
        except Exception as e:
            sections[name] = [f"(불러오기 실패: {str(e)[:60]})"]
    try:
        sections["미 국채 (금요일 종가 vs 직전 금요일)"], info["have_friday"] = _rates(fri, prev)
    except Exception as e:
        sections["미 국채 (금요일 종가 vs 직전 금요일)"], info["have_friday"] = [f"(불러오기 실패: {str(e)[:60]})"], False
    put("10년물 AI 판단 (채권 화면, 텀 프리미엄 모형 분해 기반)", lambda: _bond_view(fri))
    put("FOMC 확률·시장 금리 경로 1주 변화", lambda: _fedwatch_next(fri) + _path(fri))
    put("이번 주 지표·발표 해석", lambda: _releases(mon, fri))
    try:
        done, plan = _auctions(mon, fri, nxt_mon, nxt_fri)
    except Exception:
        done, plan = ["(불러오기 실패)"], []
    sections["이번 주 국채 입찰"] = done
    put("연준 (성명서·인사 발언)", lambda: _fed(mon, fri))
    put("해외 10년물 (CNBC, 그 나라 종가 기준)", lambda: _global(fri))
    put("위험자산·달러·원자재", lambda: _markets(fri, prev))
    put("다음 주 일정", lambda: _next_week(nxt_mon, nxt_fri) + plan)
    lines = [f"리뷰 대상: {mon:%Y-%m-%d}(월) ~ {fri:%Y-%m-%d}(금), 미 동부 기준"]
    for name, rows in sections.items():
        lines += ["", f"[{name}]"] + (rows or ["(해당 없음)"])
    return "\n".join(lines), info


# ── 2) AI 초안 ────────────────────────────────────────
SYSTEM = """너는 미국 채권·매크로 리서치 애널리스트다. 한 주의 숫자를 바탕으로 '주간 채권·매크로 리뷰' 초안을 쓴다.
독자는 채권·매크로 투자자이고, 이 초안은 사람이 고쳐서 쓸 바탕이다.

규칙
- 한국어 개조식 문체. 모든 문장은 "~음.", "~함.", "~임.", "~됨." 처럼 명사형으로 끝낸다. 경어체(~습니다, ~요) 금지.
- 숫자는 입력에 있는 숫자만 그대로 쓴다. 새로 계산하거나 지어내지 않는다.
- 사건 나열이 아니라 '왜 금리가 그렇게 움직였는지'를 연결한다: 지표 서프라이즈 → 연준 기대(시장 금리 경로) 변화 → 곡선 모양.
- 2년물(정책 기대)과 10년물(성장·물가·텀프리미엄)을 구분하고, 곡선이 스티프닝/플래트닝(불/베어)인지 짚는다.
- 원인은 단정하지 말고 "~로 해석됨", "~영향으로 보임" 정도로. 입력에 없는 뉴스·사건을 덧붙이지 않는다.
- 각 항목은 2~4문장. 해당 재료가 없으면 짧게 "특이 사항 없음."
- '10년물 AI 판단'이 있으면 rates 항목 첫 문장에서 그 1주 결론을 인용한다(예: "채권 화면 판단: ~로 봄.").
  다른 숫자와 어긋나면 그 점을 짚는다. 판단이 없으면 언급하지 않는다.

항목
- headline: 이번 주를 한 줄로 (예: "고용 서프라이즈에 2년물 주도 베어 플래트닝, 12월 인상 확률 확대")
- summary: 핵심 3줄 (배열, 각 1문장)
- rates: 미 국채 곡선 흐름과 원인 (실질금리·BEI 포함)
- data: 이번 주 지표 결과와 의미
- fed: 연준 — 시장 금리 경로 변화, 성명서·인사 발언
- auctions: 국채 입찰 수요
- global: 해외 금리 (독일·영국·일본 등)와 미국과의 관계
- cross_asset: 주식·달러·유가·금과 금리의 관계
- next_week: 다음 주 체크포인트 (배열, 각 "날짜·시각(KST, 입력 표기 그대로) 이벤트 — 왜 중요한지" 1문장). 중요도순: 주요 지표(고용보고서·CPI·PCE·GDP 등)·FOMC·중앙은행 결정을 먼저, 국채 입찰 다음, 연준 인사 발언은 맨 뒤 (앞의 5개만 텔레그램에 나감)
- takeaway: 다음 주를 보는 관점 1~2문장 (방향 단정 대신 '무엇을 확인하면 어느 쪽인지')"""
TEXT_KEYS = ("headline", "rates", "data", "fed", "auctions", "global", "cross_asset", "takeaway")
SCHEMA = {
    "type": "object",
    "properties": {**{k: {"type": "string"} for k in TEXT_KEYS},
                   "summary": {"type": "array", "items": {"type": "string"}},
                   "next_week": {"type": "array", "items": {"type": "string"}}},
    "required": list(TEXT_KEYS) + ["summary", "next_week"], "additionalProperties": False,
}
SECTIONS = (("rates", "📐 금리"), ("data", "📊 지표"), ("fed", "🏛️ 연준"), ("auctions", "🏦 국채 입찰"),
            ("global", "🌍 해외 금리"), ("cross_asset", "💹 위험자산·달러·원자재"))


def _all_text(d: dict) -> list[str]:
    return [d[k] for k in TEXT_KEYS] + list(d["summary"]) + list(d["next_week"])


def write(facts: str) -> tuple[dict, dict]:
    from data.release_insight import drop_sentences, unknown_numbers
    from summarize import run_claude
    data, meta = run_claude(SYSTEM, SCHEMA, facts, "아래 한 주의 숫자로 규칙에 따라 리뷰 초안을 써서 JSON으로만 답하라.")
    bad = set().union(*(unknown_numbers(t, facts) for t in _all_text(data)))
    if bad:
        data, meta = run_claude(SYSTEM, SCHEMA, facts,
                                f"입력에 없는 숫자({', '.join(sorted(bad))})를 쓰지 말고 다시 써서 JSON으로만 답하라.")
        bad = set().union(*(unknown_numbers(t, facts) for t in _all_text(data)))
        if bad:
            for k in TEXT_KEYS:
                data[k] = drop_sentences(data[k], bad)
            data["summary"] = [x for x in (drop_sentences(s, bad) for s in data["summary"]) if x]
            data["next_week"] = [x for x in (drop_sentences(s, bad) for s in data["next_week"]) if x]
    return data, {**(meta or {}), "dropped_numbers": sorted(bad)}


def markdown(fri: date, r: dict) -> str:
    mon = fri - timedelta(days=4)
    lines = [f"# 주간 채권·매크로 리뷰 ({mon:%m/%d}~{fri:%m/%d})", "", f"**{r['headline']}**", ""]
    lines += [f"- {s}" for s in r["summary"]] + [""]
    if r.get("bond_view"):
        lines += [f"> 🧭 10년물 판단(채권 화면): {r['bond_view']}", ""]
    for k, title in SECTIONS:
        lines += [f"## {title}", r[k], ""]
    lines += ["## 🗓️ 다음 주 체크포인트"] + [f"- {s}" for s in r["next_week"]] + ["", "## 🧭 관점", r["takeaway"], "",
              f"_AI 초안 · {r['generated_at'][:16].replace('T', ' ')} · 숫자는 코드가 모은 값만 사용(입력 대조 검증)_"]
    return "\n".join(lines)


def telegram_text(fri: date, r: dict) -> str:
    e = lambda x: html.escape(str(x), False)
    lines = [f"<b>주간 채권·매크로 리뷰 ({fri - timedelta(days=4):%m/%d}~{fri:%m/%d})</b>", "", f"<b>{e(r['headline'])}</b>"]
    if r["summary"]:
        lines += ["", "<b>■ 이번 주 요약</b>"] + [f"- {e(s)}" for s in r["summary"]]
    if r.get("bond_view"):
        lines += ["", "<b>■ 10년물 판단</b>", e(r["bond_view"])]
    if r["next_week"]:
        lines += ["", "<b>■ 다음 주 체크포인트</b>"] + [f"- {e(s)}" for s in r["next_week"][:5]]
    return "\n".join(lines)


def load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def run(fri: date, send=None, log=None, channel=None) -> dict:
    facts, info = build_facts(fri)
    data, meta = write(facts)
    bv = bond_view(fri)
    week = (bv or {}).get("windows", {}).get("1주")
    r = {**data, "facts": facts, "have_friday": info.get("have_friday"), "meta": meta,
         "bond_view": week["headline"] if week else None,
         "generated_at": datetime.now().isoformat(timespec="seconds")}
    store = load()
    store[fri.isoformat()] = r
    STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1))
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    (ARCHIVE / f"{fri.isoformat()}.md").write_text(markdown(fri, r), encoding="utf-8")
    if log:
        log.info(f"[주간 리뷰] {fri} 작성 · 숫자 제외 {meta.get('dropped_numbers')}")
    if send:
        send(telegram_text(fri, r) + (f"\n\n대시보드: {html.escape(config.DASHBOARD_URL)}" if config.DASHBOARD_URL else ""))
    if channel:  # 내 채널: 대시보드 주소(사설) 없이
        channel(telegram_text(fri, r))
    return r


def check_and_run(send=None, log=None, now: datetime | None = None, channel=None) -> dict | None:
    """토요일 09:00 이후 그 주 리뷰가 없으면 작성 (금요일 종가가 아직이면 토요일 15시까지 기다림)."""
    now = (now or datetime.now(KST)).astimezone(KST)
    if not due(now):
        return None
    fri = week_friday(now)
    if fri.isoformat() in load():
        return None
    if now.weekday() == 5 and now.hour < WAIT_UNTIL_KST:
        from data.rates import NOMINAL, get_treasury_curve
        try:
            cur = get_treasury_curve(fri - timedelta(days=10), NOMINAL)
            if not len(cur) or cur.index[-1].date() < fri:
                return None  # 재무부 금요일 종가가 아직 → 다음 점검
        except Exception:
            return None
    if now.weekday() == 5 and now.hour < WAIT_UNTIL_KST:
        from data.bond_view_schedule import weekly_pending
        if weekly_pending(now):  # 정기 10년물 판단을 인용하려고 기다림 (실패가 3번이면 기다리지 않음, 15시 이후엔 진행)
            return None
    return run(fri, send=send, log=log, channel=channel)
