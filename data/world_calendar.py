"""🗓️ 경제 캘린더 (매크로 화면): 이번 주 전 세계 경제지표·중앙은행 일정.

- 일정: ForexFactory 이번 주 일정(data/econ_calendar._load_ff_events) — 미국·유로·영국·일본·중국·호주
  · 캐나다·뉴질랜드·스위스는 국내·미국 증시 영향이 작아 뺌 (SKIP)
  · ForexFactory 무료 파일엔 이번 주만 있음 (다음 주 없음)
- 🇰🇷 국내: ForexFactory에 한국이 없어 따로 붙임
  · Nasdaq 전 세계 일정의 South Korea 항목 (통계청·한은·관세청 발표, 실제치 포함) — kr_nasdaq_rows, 중요도는 직접 지정 (_KR)
  · Nasdaq에 없으면(2026-12-18~ 봇 차단) 한국은행 ECOS에서 새 값이 처음 보인 때를 발표로 (data/ecos.py, 예상치 없음)
  · 금통위·수출입동향 (data/kr_calendar.upcoming) — 수출입동향은 Nasdaq에 같은 날 수출 항목이 있으면 뺌
- 실제치: 미국은 데일리 브리핑과 같은 경로(econ_calendar.get_week_actuals — BLS·BEA 직접 + Nasdaq),
  그 밖은 Nasdaq 전 세계 일정에서 같은 나라·같은 시각(±5분) 항목을 이전치·예상치·이름으로 맞춤 (consensus.match_actual)
  · Nasdaq에 없으면 FinancialJuice 텔레그램 '$MACRO' 글 (data/fjuice_macro — 2026-12-18부터 Nasdaq이 프로그램 요청 거부)
  · ECB·BOE·BOJ 금리 결정은 속보(data/cb_flash)가 발표문에서 직접 받아 둔 값을 먼저 씀 (Nasdaq은 해외 실제치가 몇 시간 늦음)
- 지표명: 미국은 econ_calendar.title_ko, 그 밖은 자주 나오는 이름만 한글로 (나머지는 원문)
"""
import re
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

COUNTRY = {"USD": "🇺🇸 미국", "EUR": "🇪🇺 유로", "GBP": "🇬🇧 영국", "JPY": "🇯🇵 일본", "CNY": "🇨🇳 중국",
           "KRW": "🇰🇷 한국", "AUD": "🇦🇺 호주", "All": "🌐 전체"}
SKIP = {"CAD", "NZD", "CHF"}  # 캐나다·뉴질랜드·스위스: 일정 수만 많고 국내·미국 증시 영향은 작음
BANK = {"EUR": "ECB", "GBP": "BOE", "JPY": "BOJ", "AUD": "RBA"}
# ForexFactory 통화 → Nasdaq 나라 이름 (부분 일치)
NASDAQ_COUNTRY = {"EUR": ("Euro Zone", "Germany", "France", "Italy", "Spain", "Belgium"), "GBP": ("United Kingdom",),
                  "JPY": ("Japan",), "CNY": ("China",), "AUD": ("Australia",)}

# ── 지표명 한글 (미국 외) ───────────────────────────────
_EXACT = {
    "Main Refinancing Rate": "ECB 금리 (결정)", "Deposit Facility Rate": "ECB 예금금리 (결정)",
    "ECB Press Conference": "ECB 기자회견", "Official Bank Rate": "BOE 기준금리 (결정)",
    "MPC Official Bank Rate Votes": "BOE 금리 표결 (인상-동결-인하)", "Monetary Policy Summary": "BOE 통화정책 요약",
    "BOJ Policy Rate": "BOJ 정책금리 (결정)", "BOJ Press Conference": "BOJ 기자회견", "BOJ Outlook Report": "BOJ 전망 보고서",
    "Cash Rate": "RBA 기준금리 (결정)", "RBA Rate Statement": "RBA 성명", "Overnight Rate": "BOC 기준금리 (결정)",
    "BOC Rate Statement": "BOC 성명", "Official Cash Rate": "RBNZ 기준금리 (결정)", "SNB Policy Rate": "SNB 정책금리 (결정)",
    "Tankan Manufacturing Index": "단칸 대형 제조업", "Tankan Non-Manufacturing Index": "단칸 대형 비제조업",
    "Average Earnings Index 3m/y": "평균임금 (3개월 전년비)", "Claimant Count Change": "실업수당 청구 증감",
    "HMRC Payrolls Change": "HMRC 급여 고용 증감", "Employment Change": "고용 증감", "Unemployment Rate": "실업률",
    "Median CPI y/y": "CPI 중간값 (전년비)", "Trimmed CPI y/y": "CPI 절사평균 (전년비)",
    "Fixed Asset Investment ytd/y": "고정자산투자 (연초 누적 전년비)", "New Loans": "신규 위안화 대출",
    "M2 Money Supply y/y": "M2 통화량 (전년비)", "Housing Starts": "주택착공", "Trade Balance": "무역수지",
    "Current Account": "경상수지", "G20 Meetings": "G20 회의", "EU Economic Summit": "EU 정상회의",
    "NBS Press Conference": "중국 국가통계국 기자회견",
}
_PREFIX = {"German": "독일", "French": "프랑스", "Italian": "이탈리아", "Spanish": "스페인", "Belgian": "벨기에"}
_STAGE = {"Flash": "예비", "Prelim": "잠정", "Final": "확정", "Revised": "수정"}
_TERMS = [("Monetary Policy Statement", "통화정책 성명"), ("Manufacturing PMI", "제조업 PMI"), ("Services PMI", "서비스업 PMI"),
          ("Composite PMI", "종합 PMI"), ("Core CPI", "근원 CPI"), ("National Core CPI", "전국 근원 CPI"),
          ("Industrial Production", "산업생산"), ("Retail Sales", "소매판매"), ("Core Retail Sales", "근원 소매판매"),
          ("ZEW Economic Sentiment", "ZEW 경기기대"), ("ifo Business Climate", "ifo 기업환경"),
          ("GfK Consumer Confidence", "GfK 소비자신뢰"), ("GfK Consumer Climate", "GfK 소비자신뢰"),
          ("Consumer Confidence", "소비자신뢰"), ("Consumer Sentiment", "소비자심리"), ("Business Confidence", "기업신뢰"),
          ("New Home Prices", "신규 주택가격"), ("Trade Balance", "무역수지"), ("Unemployment Rate", "실업률"),
          ("Machinery Orders", "기계수주"), ("Core Machinery Orders", "근원 기계수주"), ("CPI", "CPI"), ("PPI", "PPI"),
          ("GDP", "GDP"), ("RPI", "RPI"), ("WPI", "WPI"), ("HPI", "주택가격"),
          ("Westpac Consumer Sentiment", "웨스트팩 소비자심리"), ("PPI Input", "PPI 투입물가"), ("PPI Output", "PPI 산출물가"),
          ("Manufacturing Sales", "제조업 판매"), ("Wholesale Sales", "도매판매"), ("Tertiary Industry Activity", "3차 산업활동"),
          ("MI Inflation Expectations", "MI 기대인플레"), ("CB Leading Index", "CB 경기선행지수"),
          ("MI Leading Index", "MI 경기선행지수"), ("ANZ Business Confidence", "ANZ 기업신뢰"),
          ("Rightmove HPI", "라이트무브 주택가격"), ("Foreign Securities Purchases", "외국인 증권 매입"),
          ("GDT Price Index", "GDT 유제품 가격"), ("SECO Consumer Climate", "SECO 소비자심리"),
          ("BusinessNZ Services Index", "BusinessNZ 서비스업지수"), ("CBI Industrial Order Expectations", "CBI 산업 주문 기대")]
_SUFFIX = {"m/m": "전월비", "y/y": "전년비", "q/q": "전기비"}
_SPEAK = re.compile(r"^(?:(\w+) )?(?:Gov|Governor|President|Assist Gov|Deputy Gov|MPC Member|Member) (\w+) Speaks$")


def title_ko_world(title: str) -> str:
    """미국 외 ForexFactory 지표명 → 한글 (못 바꾸면 원문)."""
    t = title.strip()
    if t in _EXACT:
        return _EXACT[t]
    m = _SPEAK.match(t)
    if m:
        bank = {"MPC": "BOE MPC"}.get(m.group(1) or "", m.group(1) or "")
        role = "위원" if "Member" in t else "부총재" if ("Assist" in t or "Deputy" in t) else "총재"
        return f"{bank} {role} {m.group(2)} 발언".strip()
    if t.endswith(" Speaks"):
        return t[:-7] + " 발언"
    words, head, stage, suffix = t.split(), [], "", ""
    if words and words[0] in _PREFIX:
        head.append(_PREFIX[words.pop(0)])
    if words and words[0] in _STAGE:
        stage = _STAGE[words.pop(0)]
    if words and words[-1] in _SUFFIX:
        suffix = _SUFFIX[words.pop()]
    core = " ".join(words)
    for en, ko in sorted(_TERMS, key=lambda x: -len(x[0])):
        if core == en:
            core = ko
            break
    else:
        return t
    extra = ", ".join(x for x in (stage, suffix) if x)
    return " ".join(head + [core]) + (f" ({extra})" if extra else "")


def _name(cur: str, title: str) -> str:
    if cur == "USD":
        from data.econ_calendar import title_ko
        return title_ko(title)
    name = title_ko_world(title)
    bank = BANK.get(cur)
    return f"{bank} {name}" if bank and name in ("통화정책 성명",) else name


@st.cache_data(ttl=3600, show_spinner=False)
def get_world_calendar() -> pd.DataFrame:
    """이번 주 전 세계 일정 [일시(KST), 나라, 중요도, 지표, 예상, 이전, _cur, _impact, _key]."""
    from data.econ_calendar import IMPACT_KO, _load_ff_events
    events = _load_ff_events()
    rows = []
    for e in events:
        t = pd.Timestamp(e["date"]).tz_convert("Asia/Seoul")
        cur = e.get("country", "")
        if cur in SKIP:
            continue
        rows.append({"일시(KST)": t, "나라": COUNTRY.get(cur, cur), "중요도": IMPACT_KO.get(e["impact"], e["impact"]),
                     "지표": _name(cur, e.get("title", "")), "예상": (e.get("forecast") or "").strip() or None,
                     "이전": (e.get("previous") or "").strip() or None, "_cur": cur, "_impact": e["impact"],
                     "_key": f"{e.get('title', '')}|{e['date']}"})
    if rows:
        start = min(r["일시(KST)"] for r in rows).normalize()
        mon = start + pd.Timedelta(days=1) if start.weekday() == 6 else start - pd.Timedelta(days=start.weekday())
        try:
            kn = kr_nasdaq_rows(mon.date())
        except Exception:
            kn = []
        if not kn:  # Nasdaq 차단(2026-12-18~) → 한국은행 ECOS에서 새 값이 보인 때를 발표로 (data/ecos.py)
            try:
                from data import ecos
                kn = ecos.calendar_rows(mon.date())
            except Exception:
                kn = []
        export_days = {r["일시(KST)"].date() for r in kn if r["지표"].startswith("수출")}
        kr = [r for r in kr_rows(start.date(), (start + pd.Timedelta(days=7)).date())
              if not (r["지표"].startswith("수출입동향") and r["일시(KST)"].date() in export_days)]
        rows += kr + [{k: v for k, v in r.items() if k != "_act"} for r in kn]
    df = pd.DataFrame(rows)
    return df.sort_values("일시(KST)").reset_index(drop=True) if not df.empty else df


def kr_rows(start: date, end: date, events: list[dict] | None = None) -> list[dict]:
    """국내 일정(금통위·수출입동향) → 캘린더 행. 금통위는 10:00(높음), 그 밖엔 09:00(중간)."""
    if events is None:
        from data.kr_calendar import bok_meetings, upcoming
        events = upcoming(start, bok_meetings(start.year), days=(end - start).days)
    from data.econ_calendar import IMPACT_KO
    out = []
    for e in events:
        if not (start <= e["날짜"] < end):
            continue
        bok = "금통위" in e["일정"]
        imp = "High" if bok else "Medium"
        t = pd.Timestamp(datetime.combine(e["날짜"], time(10 if bok else 9)), tz="Asia/Seoul")
        out.append({"일시(KST)": t, "나라": COUNTRY["KRW"], "중요도": IMPACT_KO[imp], "지표": e["일정"], "예상": None,
                    "이전": None, "_cur": "KRW", "_impact": imp, "_key": f"KR|{e['일정']}|{e['날짜']}"})
    return out


def brief_rows(world: pd.DataFrame) -> pd.DataFrame:
    """데일리 브리핑 일정표에 미국과 함께 넣을 행: 한국 전부 + 해외 중앙은행 금리 결정 (지표명 앞에 국기).
    열은 미국 일정표(econ_calendar.get_week_calendar)와 같게 [일시(KST), 지표, 중요도, 예상, 이전, _impact, _key]."""
    cols = ["일시(KST)", "지표", "중요도", "예상", "이전", "_impact", "_key"]
    if world is None or world.empty:
        return pd.DataFrame(columns=cols)
    keep = (world["_cur"] == "KRW") | ((world["_cur"] != "USD") & world["지표"].str.endswith("(결정)"))
    out = world[keep].copy()
    out["지표"] = out["나라"].str.split().str[0] + " " + out["지표"]
    return out[cols]


# ── 한국 (Nasdaq South Korea) ─────────────────────────
# (영문 이름에 들어 있으면, 한글 이름, 중요도) — 위에서부터 먼저 맞는 것. None = 금통위와 겹쳐 뺌
_KR = [("interest rate", None, None), ("export price", "수출물가지수", "Low"), ("import price", "수입물가지수", "Low"),
       ("exports", "수출", "High"), ("imports", "수입", "Medium"), ("trade balance", "무역수지", "Medium"),
       ("core inflation", "근원 CPI", "Medium"), ("inflation rate", "CPI", "High"), ("cpi", "CPI", "High"),
       ("gdp", "GDP", "High"), ("unemployment", "실업률", "Medium"), ("current account", "경상수지", "Medium"),
       ("industrial production", "산업생산", "Medium"), ("retail sales", "소매판매", "Low"), ("ppi", "PPI", "Low"),
       ("producer price", "PPI", "Low"), ("consumer confidence", "소비자심리", "Low"),
       ("business confidence", "기업경기", "Low"), ("manufacturing pmi", "제조업 PMI", "Low"),
       ("m2", "M2 통화량", "Low"), ("m3", "M3 통화량", "Low"), ("foreign exchange reserves", "외환보유액", "Low")]
_KR_SUFFIX = [("yoy", "전년비"), ("mom", "전월비"), ("qoq", "전기비"), ("adv", "속보"), ("prel", "잠정"), ("final", "확정")]


def kr_name(event: str) -> tuple[str | None, str | None]:
    """Nasdaq 한국 지표명 → (한글 이름, 중요도). 모르는 이름은 (원문, 'Low'), 뺄 항목은 (None, None)."""
    low = event.lower()
    for en, ko, imp in _KR:
        if en in low:
            if ko is None:
                return None, None
            tags = [k for w, k in _KR_SUFFIX if re.search(rf"\b{w}", low)]
            return ko + (f" ({', '.join(tags)})" if tags else ""), imp
    return event.strip(), "Low"


def _clean(v) -> str | None:
    v = (v or "").replace("&nbsp;", "").strip()
    return v or None


def kr_nasdaq_rows(start: date, fetch=None) -> list[dict]:
    """한국 날짜 start(월요일)부터 7일 안의 Nasdaq South Korea 일정 → 캘린더 행 (실제치는 '_act')."""
    from data.consensus import EST, fetch_day_world
    from data.econ_calendar import IMPACT_KO
    fetch = fetch or fetch_day_world
    lo = pd.Timestamp(start, tz="Asia/Seoul")
    hi = lo + pd.Timedelta(days=7)
    out = []
    for k in range(-1, 7):  # 한국 월요일 0시 = 미국 동부(UTC−5) 일요일 10시
        d = start + timedelta(days=k)
        try:
            rows = fetch(d)
        except Exception:
            continue
        for x in rows:
            if "Korea" not in (x.get("country") or ""):
                continue
            m = re.fullmatch(r"(\d{1,2}):(\d{2})", (x.get("gmt") or "").strip())
            if not m:
                continue
            t = pd.Timestamp(datetime.combine(d, time(int(m[1]), int(m[2]))), tz=EST).tz_convert("Asia/Seoul")
            if not (lo <= t < hi):
                continue
            name, imp = kr_name(x.get("eventName") or "")
            if name is None:
                continue
            if name.startswith("수출") and imp == "High" and 12 <= t.day <= 20:
                imp = "Medium"  # 월 중순 수출은 확정치 (1일 잠정·11일/21일 순별 잠정이 시장을 움직임)
            out.append({"일시(KST)": t, "나라": COUNTRY["KRW"], "중요도": IMPACT_KO[imp], "지표": name,
                        "예상": _clean(x.get("consensus")), "이전": _clean(x.get("previous")), "_cur": "KRW",
                        "_impact": imp, "_key": f"KRN|{x.get('eventName')}|{t.isoformat()}", "_act": _clean(x.get("actual"))})
    return out


# ForexFactory 결정 행 → (cb_flash 은행, 시간대, 값 키)
CB_FF = {"Official Bank Rate": ("BOE", "Europe/London", "rate"), "Main Refinancing Rate": ("ECB", "Europe/Berlin", "mro"),
         "Deposit Facility Rate": ("ECB", "Europe/Berlin", "rate"), "BOJ Policy Rate": ("BOJ", "Asia/Tokyo", "rate")}


def cb_actuals(events: list[dict], state: dict) -> dict[str, str]:
    """속보(cb_flash) 상태 파일의 결정 값 → {_key: '4.00%'} (FF 일정의 현지 날짜로 'BOE|2026-12-17' 항목을 찾음)."""
    out = {}
    for e in events:
        m = CB_FF.get(e.get("title", ""))
        if not m:
            continue
        bank, tz, field = m
        day = pd.Timestamp(e["date"]).tz_convert(tz).date()
        v = ((state.get(f"{bank}|{day.isoformat()}") or {}).get("value") or {}).get(field)
        if isinstance(v, (int, float)):
            out[f"{e.get('title', '')}|{e['date']}"] = f"{v:.2f}%"
    return out


@st.cache_data(ttl=300, show_spinner=False, max_entries=5)
def get_world_actuals(bucket: int = 0) -> dict[str, str]:
    """이번 주 미국 외 일정 중 지난 것의 실제치 {_key: '3.7%'} (Nasdaq 전 세계 일정에서 맞춤)."""
    from data import fjuice_macro
    from data.consensus import EST, fetch_day_world, match_actual
    from data.econ_calendar import _load_ff_events
    now = pd.Timestamp.now(tz="UTC")
    out, days = {}, {}
    fj = list((fjuice_macro.load().get("posts") or {}).values())
    for e in _load_ff_events():
        cur, t = e.get("country"), pd.Timestamp(e["date"])
        if cur not in NASDAQ_COUNTRY or t > now or e.get("impact") == "Holiday":
            continue
        est = t.tz_convert(EST).to_pydatetime()
        d = est.date()
        if d not in days:
            try:
                days[d] = fetch_day_world(d)
            except Exception:
                days[d] = []
        cands = [x for x in days[d] if any(c in (x.get("country") or "") for c in NASDAQ_COUNTRY[cur])]
        try:
            a = match_actual(est, e.get("title", ""), e.get("forecast"), e.get("previous"), rows=cands)
        except Exception:
            a = None
        if not a:  # Nasdaq에 없으면 FinancialJuice 글 (2026-12-18~ Nasdaq 봇 차단)
            hit = fjuice_macro.match(cur, e.get("title", ""), t.to_pydatetime(), e.get("forecast"), e.get("previous"), fj)
            a = hit["actual"] if hit else None
        if a:
            out[f"{e.get('title', '')}|{e['date']}"] = a
    try:  # 한국: Nasdaq 행에 실제치가 바로 있음
        mon = pd.Timestamp.now(tz="Asia/Seoul").normalize()
        mon -= pd.Timedelta(days=mon.weekday())
        kn = kr_nasdaq_rows(mon.date())
        if not kn:
            from data import ecos
            kn = ecos.calendar_rows(mon.date())
        out.update({r["_key"]: r["_act"] for r in kn if r["_act"]})
    except Exception:
        pass
    try:  # 해외 중앙은행 결정: 속보가 발표문에서 받은 값이 Nasdaq보다 먼저·정확
        import json

        from data import cb_flash
        out.update(cb_actuals(_load_ff_events(), json.loads(cb_flash.STATE.read_text())))
    except Exception:
        pass
    return out
