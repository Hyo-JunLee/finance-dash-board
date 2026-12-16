"""미국 주요 지표 발표 직후 AI 해석 (🧠 최근 발표 해석).

흐름 (alerts.py가 10분마다 호출):
1. 오늘(미 동부) Nasdaq 일정에서 중요 지표(CPI·PCE·고용·GDP·소매판매·PPI·JOLTS·ISM)가 발표된 시각 묶음을 찾는다
2. 발표 30분 뒤가 지나면 한 번만 실행: 숫자(실제·예상·이전, FRED 최근 추이)와
   발표 전후 30분 시장 반응(2년물·10년물 금리·달러·S&P/나스닥 선물)을 코드가 계산해 넘긴다
3. claude -p 가 4줄(결과·의미·연준/금리 함의·시장 반응/다음 확인)로 해석 ("~음/~함" 체)
   ※ CPI·PPI·고용·PCE·소매판매·JOLTS·ISM은 ⚡속보 바로 뒤(flash.py, 1분마다) quick_check가 숫자·세부 항목만으로 결론·의미·연준·금리를
     먼저 보내고(stage=quick) — 소매판매·JOLTS·ISM도 같은 방식, 30분 뒤에는 시장 반응(금리·달러·선물·FedWatch)만 해석해 같은 기록에 합침(stage=full)
4. 응답 속 숫자가 입력에 없는 숫자면 한 번 다시 요청, 그래도 있으면 그 문장을 뺀다
5. .cache/release_insights.json 에 저장(화면), collected/release_insights.jsonl 에 누적, 텔레그램 전송
6. 그날 미 동부 16:20 이후 장 마감까지 반응을 계산해 한 줄 덧붙임 (🔔 장 마감 반응)
"""
import json
import re
from html import escape as esc
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

import config

NY = ZoneInfo("America/New_York")
STORE = config.CACHE_DIR / "release_insights.json"
HISTORY = config.BASE_DIR / "collected" / "release_insights.jsonl"
WAIT = timedelta(minutes=30)       # 발표 후 시장 반응을 볼 시간
GIVE_UP = timedelta(hours=10)      # 이보다 늦으면(맥이 오래 꺼져 있었음) 건너뜀
MAX_WAIT = timedelta(minutes=90)   # 같은 시각 중요 지표 중 실제치가 아직 빈 게 있으면 이때까지 기다림 (예: ISM이 Nasdaq에 늦게 올라옴)
# 이 지표가 들어 있는 발표 묶음만 해석 (주간 실업수당 청구만 있는 날 등은 건너뜀)
TRIGGERS = {"cpi", "core cpi", "pce price index", "core pce price index", "nonfarm payrolls", "unemployment rate",
            "gdp", "retail sales", "ppi", "core ppi", "jolts job openings", "ism manufacturing pmi",
            "ism non-manufacturing pmi", "ism services pmi"}
# 시장 반응: 금리는 CNBC 장중 차트(1분봉, 미 동부 시각, 최근 5거래일), 나머지는 Yahoo 5분봉
# (2년물 국채 선물 ZT=F 가격 환산은 만기 교체 때 방향까지 틀려서 쓰지 않음)
YIELDS = [("미 2년물", "US2Y"), ("미 10년물", "US10Y")]
REACTION = [("달러인덱스", "DX-Y.NYB"), ("S&P 500 선물", "ES=F"), ("나스닥100 선물", "NQ=F")]
CNBC_CHART = "https://ts-api.cnbc.com/harmony/app/charts/5D.json"


def _cnbc_intraday(symbol: str) -> pd.Series:
    """CNBC 1분봉 (최근 5거래일 전부, 미 동부 시각)."""
    import requests
    bars = requests.get(CNBC_CHART, params={"symbol": symbol}, headers={"User-Agent": "Mozilla/5.0"},
                        timeout=15).json()["barData"]["priceBars"]
    s = pd.Series([float(b["close"]) for b in bars],
                  index=pd.to_datetime([b["tradeTime"] for b in bars], format="%Y%m%d%H%M%S"))
    return s.tz_localize(NY)

_INTRO = "너는 미국 매크로·채권 이코노미스트다. 방금 발표된 미국 경제지표를 투자자에게 짧게 해석해 준다."
_RULES = """규칙
- 한국어 개조식 문체. 모든 문장은 "~음.", "~함.", "~임.", "~됨." 처럼 명사형으로 끝낸다. 경어체(~습니다, ~요) 금지.
  예: "근원 물가가 예상보다 높게 나옴." "연준의 12월 인하 기대를 낮추는 재료임." "2년물 금리가 5bp 올라 반응함."
- 숫자는 입력에 있는 숫자만 쓴다. 새 숫자를 계산하거나 지어내지 않는다(반올림 표기는 입력 그대로).
- 좋고 나쁨이 아니라 '물가·고용·성장 추세에 어떤 신호인지'와 '연준 정책·금리에 어떤 방향인지'를 말한다.
- 각 항목은 2~3문장 이내, 군더더기 없이.
- 발표 숫자(실제치·예상·이전)는 바로 앞 '발표 속보' 메시지에 이미 있으므로 그대로 다시 나열하지 않는다.
  추세를 말할 때만 필요한 숫자를 쓴다.
- 날짜·기간은 "10월", "최근 두 달"처럼 쓴다 ("26.10" 같은 표기 금지).
- 한자를 섞지 않는다 ("임금發" → "임금발" 또는 "임금에서 오는").
- "~을 점검할 필요가 있음", "~에 주목할 필요가 있음" 같은 정해진 마무리 문장을 쓰지 않는다. 다음에 볼 것은 이름만 짧게."""
_CONTRA = """- 시장 반응이 숫자의 직관과 반대면(예: 예상보다 높은 물가에 금리 하락) 그 점을 짚는다. 단정하지 말고 "~로 해석됨" 정도로."""
_MEANING = """- meaning: 의미 — 추세(최근 몇 달 흐름, 근원 vs 헤드라인)에서 어떤 신호인지. 입력에 '세부 항목'이 있으면
  헤드라인을 움직인 항목을 근거로 짚는다 (CPI: 주거비·슈퍼코어·상품, PPI: 서비스·유통 마진, 고용: 업종 쏠림·수정치·참가율,
  PCE: 슈퍼코어·서비스·실질 소비·저축률, 소매판매: 컨트롤 그룹·주유소(유가 효과)·자동차·온라인·음식점,
  JOLTS: 자발적 퇴직률(임금 압력)·채용·해고·실업자 1명당 구인, ISM: 신규주문·고용·가격·공급업체 배송).
  세부 항목을 전부 나열하지 말고 결론을 바꾸는 1~2개만"""
_FEDWATCH = """입력에 'FOMC 회의별 확률 변화'가 있으면
  그 숫자(예: "1월 인상 확률 67% → 70%")를 근거로 쓴다. 변화가 0~2%p면 "확률은 거의 그대로"처럼 짧게"""
_MARKET = "- market: 시장 반응·다음 확인 — 발표 후 30분 금리·달러·선물 움직임과 다음에 볼 지표/일정"

# 30분 뒤 한 번에 해석 (즉시 해석 대상이 아닌 지표 · 즉시 해석을 못 한 발표)
SYSTEM = f"""{_INTRO}

{_RULES}
{_CONTRA}

항목
- headline: 결론 한 줄. 지표 이름은 제목에 이미 있으니 쓰지 말고, 무슨 신호인지 → 시장이 어떻게 받았는지.
  (예: "노동수요 다시 강해짐 → 인하 기대 후퇴, 금리↑ 달러↑ 주식↓")
{_MEANING}
- fed: 연준·금리 함의 — 인하/동결/인상 기대와 2년물·10년물 방향. {_FEDWATCH}
{_MARKET}"""
SCHEMA = {
    "type": "object",
    "properties": {k: {"type": "string"} for k in ("headline", "meaning", "fed", "market")},
    "required": ["headline", "meaning", "fed", "market"], "additionalProperties": False,
}

# ⚡속보 직후 즉시 해석: 숫자·세부 항목만 (시장 반응 전)
QUICK_SYSTEM = f"""{_INTRO}
아직 시장 반응은 보지 않은 상태다. 발표 숫자·최근 추이·세부 항목만으로 해석한다.

{_RULES}
- 금리·달러·주가가 어떻게 움직였는지, FOMC 확률이 얼마인지는 아직 모르므로 쓰지 않는다.
- 다음에 볼 지표·일정은 쓰지 않는다 (30분 뒤 시장 반응 메시지에 들어감).

항목
- headline: 결론 한 줄. 지표 이름은 제목에 이미 있으니 쓰지 말고, 무슨 신호인지만.
  (예: "에너지에 가려진 근원 반등 — 압력은 지속, 가속은 아님")
{_MEANING}
- fed: 연준·금리 함의 — 숫자만 보면 인하/동결/인상 기대에 어느 쪽 재료인지, 2년물 금리에 어느 방향 압력인지.
  물가 목표 2%·기준금리 상단 대비 어디쯤인지. 단정하지 말고 "~쪽 재료임" 정도로"""
QUICK_SCHEMA = {
    "type": "object",
    "properties": {k: {"type": "string"} for k in ("headline", "meaning", "fed")},
    "required": ["headline", "meaning", "fed"], "additionalProperties": False,
}

# 즉시 해석이 이미 나간 발표의 30분 뒤: 시장 반응만
MARKET_SYSTEM = f"""{_INTRO}
발표 직후 숫자 해석(의미·연준·금리)은 이미 따로 보냈다(입력의 '즉시 해석'). 이번에는 발표 후 30분 시장 반응만 정리한다.

{_RULES}
{_CONTRA}
- 즉시 해석의 내용을 되풀이하지 않는다. 시장이 그 해석대로 받았는지, 엇갈렸는지에 집중한다.
- market은 3~4문장 이내. 입력에 없는 자료는 "없음"이라고 언급하지 말고 그냥 건너뛴다.

항목
- headline: 결론 한 줄. 지표 이름은 쓰지 말고, 무슨 신호였는지 → 시장이 어떻게 받았는지.
  (예: "근원 반등에도 금리·달러 보합, 주식 선물 소폭 하락")
- market: 시장 반응·다음 확인 — 발표 후 30분 2년물·10년물 금리·달러·선물 움직임, {_FEDWATCH}.
  마지막에 다음에 볼 지표/일정 이름만"""
MARKET_SCHEMA = {
    "type": "object",
    "properties": {k: {"type": "string"} for k in ("headline", "market")},
    "required": ["headline", "market"], "additionalProperties": False,
}
SECTIONS = (("meaning", "의미"), ("fed", "연준·금리"), ("market", "시장 반응·다음"))


# ── 1) 발표 묶음 찾기 ──────────────────────────────────
def release_slots(rows: list[dict], day) -> list[tuple[datetime, list[dict]]]:
    """Nasdaq 하루 목록 → [(발표 시각 ET, 그 시각 행들)] 중 중요 지표가 있고 실제치가 나온 묶음."""
    by_time: dict[str, list[dict]] = {}
    for r in rows:
        t = (r.get("gmt") or "").strip()
        if re.fullmatch(r"\d{1,2}:\d{2}", t):
            by_time.setdefault(t, []).append(r)
    out = []
    for t, group in by_time.items():
        hit = [r for r in group if r["eventName"].strip().lower() in TRIGGERS and (r.get("actual") or "").strip()
               not in ("", "&nbsp;")]
        if hit:
            h, m = map(int, t.split(":"))
            out.append((datetime(day.year, day.month, day.day, h, m, tzinfo=NY), group))
    return sorted(out, key=lambda x: x[0])


def pending(group: list[dict]) -> list[str]:
    """같은 시각 묶음 중 실제치가 아직 안 나온 중요 지표 이름."""
    return [r["eventName"].strip() for r in group if r["eventName"].strip().lower() in TRIGGERS
            and (r.get("actual") or "").strip() in ("", "&nbsp;")]


def slot_key(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M ET")


# ── 2) 입력 숫자 만들기 ────────────────────────────────
def _clean(v) -> str:
    return (v or "").replace("&nbsp;", "").strip() or "-"


def _fred_context(rows: list[dict]) -> list[str]:
    """발표된 지표와 같은 FRED 계열의 최근 6개 값."""
    from data.econ_calendar import MACRO_RELEASES, _fmt, _period_label
    from data.fred import fetch_series, transform
    names = {r["eventName"].strip().lower() for r in rows}
    lines, seen = [], set()
    for items in MACRO_RELEASES.values():
        for name, sid, how, unit, freq, nasdaq_name, _ in items:
            if not nasdaq_name or nasdaq_name.lower() not in names or (sid, how) in seen:
                continue
            seen.add((sid, how))
            try:
                s = transform(fetch_series(sid), how).dropna().tail(6)
            except Exception:
                continue
            lines.append(f"- {name}: " + ", ".join(f"{_period_label(t, freq)} {_fmt(v, unit)}" for t, v in s.items()))
    return lines


def market_reaction(t: datetime, minutes: int = 30, until: datetime | None = None) -> list[str]:
    """발표 직전(5분 전)과 minutes분 뒤(또는 until 시각) 값 비교."""
    import yfinance as yf
    before, after = t - timedelta(minutes=5), until or t + timedelta(minutes=minutes)
    lines = []
    for label, sym in YIELDS:
        try:
            s = _cnbc_intraday(sym)
            if s.index[0] > pd.Timestamp(before):  # 5거래일 밖이면 값 없음
                continue
            a, b = float(s.asof(pd.Timestamp(before))), float(s.asof(pd.Timestamp(after)))
            lines.append(f"- {label}: {a:.3f}% → {b:.3f}% ({(b - a) * 100:+.1f}bp)")
        except Exception:
            continue
    for label, sym in REACTION:
        try:
            d = yf.download(sym, start=(t - timedelta(days=1)).date(), end=(t + timedelta(days=1)).date(),
                            interval="5m", progress=False, auto_adjust=False)["Close"].squeeze().dropna()
            d.index = d.index.tz_convert(NY)
            a, b = float(d.asof(pd.Timestamp(before))), float(d.asof(pd.Timestamp(after)))
        except Exception:
            continue
        if a != a or b != b:
            continue
        lines.append(f"- {label}: {a:,.2f} → {b:,.2f} ({(b / a - 1) * 100:+.2f}%)")
    return lines


def fed_reaction(t: datetime, after: datetime) -> list[str]:
    """FedWatch 방식 FOMC 확률 변화 (발표 5분 전 → after). 못 구하면 빈 목록 (해석은 그대로 진행)."""
    try:
        from data.fedwatch import reaction_lines
        return reaction_lines(t, after)
    except Exception:
        return []


def detail_reaction(t: datetime, rows: list[dict]) -> list[str]:
    """CPI·PPI·고용·JOLTS(BLS)·PCE(BEA)·소매판매(Census)·ISM 하위지수 세부 항목. 실패한 쪽은 빠짐 → 헤드라인만으로 해석."""
    import importlib
    events, out = [r["eventName"] for r in rows], []
    for mod in ("data.bls_detail", "data.bea_detail", "data.census", "data.ism"):
        try:
            out += importlib.import_module(mod).detail_lines(t, events)
        except Exception:
            continue
    return out


def build_facts(t: datetime, rows: list[dict], reaction: list[str] | None, fed: list[str] | None = None,
                detail: list[str] | None = None) -> str:
    """reaction=None → 시장 반응 칸 없이 (발표 즉시 해석용)."""
    kst = t.astimezone(ZoneInfo("Asia/Seoul"))
    lines = [f"발표 시각: 미 동부 {t:%Y-%m-%d %H:%M} (한국 {kst:%m/%d %H:%M})", "", "이번 발표 (지표 | 실제 | 예상 | 이전):"]
    lines += [f"- {r['eventName'].strip()} | {_clean(r.get('actual'))} | {_clean(r.get('consensus'))} | "
              f"{_clean(r.get('previous'))}" for r in rows]
    ctx = _fred_context(rows)
    if ctx:
        lines += ["", "FRED 최근 추이 (최근 6개, 이번 발표분이 이미 반영됐을 수 있음):"] + ctx
    if detail:
        lines += ["", "세부 항목 (BLS·BEA 공식):"] + detail
    if reaction is not None:
        lines += ["", "발표 전후 30분 시장 반응 (발표 5분 전 → 30분 뒤):"] + (reaction or ["- (자료 없음)"])
    if fed:
        lines += ["", "FOMC 회의별 확률 변화 (연방기금금리 선물, FedWatch 방식, 발표 5분 전 → 30분 뒤 · 지연 시세):"] + fed
    try:  # 정책금리 맥락
        from data.fed_rate import fred_with_statement
        upper = fred_with_statement()[0].iloc[-1]  # 결정 직후엔 FRED가 하루 늦어 성명서 범위로
        lines += ["", f"참고: 연준 기준금리 상단 {upper:.2f}%, 연준 물가 목표 2%"]
    except Exception:
        lines += ["", "참고: 연준 물가 목표 2%"]
    nxt = next_fomc(t.date())
    if nxt:  # 'X월 FOMC'를 지어내지 않게 (12/15 해석이 이미 지난 12월 회의를 '다음'으로 씀)
        lines.append(f"참고: 다음 FOMC 결정 {nxt.month}월 {nxt.day}일")
    return "\n".join(lines)


def next_fomc(day):
    """day 다음 FOMC 결정일 (.cache/fomc_meetings.json, 없으면 None)."""
    from datetime import date
    try:
        days = sorted(date.fromisoformat(d) for d in json.loads((config.CACHE_DIR / "fomc_meetings.json").read_text()))
    except Exception:
        return None
    return next((d for d in days if d > day), None)


# ── 3) 숫자 검증 ───────────────────────────────────────
_NUMS = re.compile(r"\d+(?:[.,]\d+)*")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMS.findall(text)}


def unknown_numbers(answer: str, facts: str) -> set[str]:
    """응답 속 숫자 중 입력에 없는 것. 소수 끝 0 차이(4.30 vs 4.3)는 같은 숫자로 본다."""
    def norm(x: str) -> str:
        return x.rstrip("0").rstrip(".") if "." in x else x
    allowed = {norm(n) for n in _numbers(facts)} | {"2", "30", "10", "5"}  # 물가 목표·반응 창·만기 같은 상수
    return {n for n in _numbers(answer) if norm(n) not in allowed}


def drop_sentences(text: str, bad: set[str]) -> str:
    # 'Beth M. Hammack' 같은 영문 이니셜 뒤 마침표는 문장 끝으로 보지 않는다
    keep = [s for s in re.split(r"(?<=[.。])(?<![A-Z]\.)\s+", text) if not (_numbers(s) & bad)]
    return " ".join(keep).strip()


# ── 4) 실행 ───────────────────────────────────────────
def interpret(facts: str, system: str = SYSTEM, schema: dict = SCHEMA) -> tuple[dict, dict]:
    from summarize import run_claude
    data, meta = run_claude(system, schema, facts, "아래 발표 숫자와 시장 반응을 규칙에 따라 해석해 JSON으로만 답하라.")
    bad = set().union(*(unknown_numbers(v, facts) for v in data.values()))
    if bad:
        data, meta = run_claude(system, schema, facts,
                                f"입력에 없는 숫자({', '.join(sorted(bad))})를 쓰지 말고 다시 해석해 JSON으로만 답하라.")
        bad = set().union(*(unknown_numbers(v, facts) for v in data.values()))
        if bad:
            data = {k: drop_sentences(v, bad) for k, v in data.items()}
    return data, {**(meta or {}), "dropped_numbers": sorted(bad)}


CLOSE_AT = (16, 20)              # 미 동부 16:20 이후 (정규장 16:00 마감 + 데이터 여유) 장 마감 반응 덧붙임
CLOSE_GIVE_UP = timedelta(hours=30)
CLOSE_SYSTEM = """너는 미국 매크로·채권 이코노미스트다. 오늘 발표된 지표에 대한 시장 반응을
'발표 후 30분'과 '장 마감까지'로 비교해 한두 문장으로 정리한다.

규칙
- 한국어. 모든 문장은 "~음.", "~함.", "~임.", "~됨." 처럼 명사형으로 끝낸다. 경어체 금지.
- 숫자는 입력에 있는 숫자만 쓴다. 변화 수치는 메시지 위쪽 표에 이미 있으므로 되도록 반복하지 말고 해석에 집중한다.
- 'FOMC 회의별 확률'이 있으면 30분 뒤보다 기대가 더 움직였는지 되돌렸는지 한마디 덧붙인다.
- 30분 반응보다 커졌는지(확대), 되돌렸는지(반납), 방향이 바뀌었는지를 금리(2년물·10년물) 중심으로 말하고,
  지표 외 다른 재료가 섞였을 수 있으면 단정하지 않는다("~로 보임")."""
CLOSE_SCHEMA = {"type": "object", "properties": {"close": {"type": "string"}}, "required": ["close"],
                "additionalProperties": False}


def close_time(slot: str) -> datetime:
    day = datetime.strptime(slot[:10], "%Y-%m-%d")
    return datetime(day.year, day.month, day.day, *CLOSE_AT, tzinfo=NY)


def interpret_close(facts: str) -> str:
    from summarize import run_claude
    data, _ = run_claude(CLOSE_SYSTEM, CLOSE_SCHEMA, facts, "아래 반응을 규칙에 따라 정리해 JSON으로만 답하라.")
    text = data["close"]
    bad = unknown_numbers(text, facts)
    return drop_sentences(text, bad) if bad else text


def add_close(ins: dict, send=None, log=None, channel=None) -> dict:
    """해석에 장 마감 반응 한 줄을 덧붙여 저장하고 텔레그램으로 짧게 보낸다."""
    t = datetime.strptime(ins["slot"], "%Y-%m-%d %H:%M ET").replace(tzinfo=NY)
    close = datetime(t.year, t.month, t.day, 16, 0, tzinfo=NY)
    lines = market_reaction(t, until=close)
    if not lines:
        return ins
    thirty = ins["facts"].split("발표 전후 30분 시장 반응")[-1].split("참고:")[0].strip()
    facts = (f"발표: {ins['when_kst']} (KST) · {ins['headline']}\n\n발표 후 30분 반응 {thirty}\n\n"
             "발표 5분 전 → 장 마감(미 동부 16:00) 반응:\n" + "\n".join(lines))
    fed = fed_reaction(t, close)
    if fed:
        facts += "\n\nFOMC 회의별 확률 (발표 5분 전 → 장 마감):\n" + "\n".join(fed)
    text = interpret_close(facts)
    ins = {**ins, "close": {"text": text, "lines": lines, "facts": facts}}
    STORE.write_text(json.dumps([ins if x["slot"] == ins["slot"] else x for x in load()], ensure_ascii=False, indent=1))
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"slot": ins["slot"], "close": ins["close"]}, ensure_ascii=False) + "\n")
    if send:
        try:
            send(close_text(ins))
        except Exception as e:
            if log:
                log.warning(f"장 마감 반응 텔레그램 전송 실패: {e}")
    if channel:  # 내 채널 (send_channel은 실패해도 로그만)
        channel(close_text(ins))
    if log:
        log.info(f"장 마감 반응 덧붙임: {ins['slot']}")
    return ins


def number_lines(group: list[dict]) -> list[str]:
    """발표 숫자 줄 (발표 속보와 같은 형식, AI 아님). 예: 'ISM 서비스업 PMI 55.8 (예상 54.5 · 이전 54.5) ▲상회 [ISM]'.
    속보 대상 지표만, 헤드라인 지표 순서."""
    from data.release_flash import EXTRA, NAME_KO, _blank, _labels, line
    order = list(NAME_KO)
    key = lambda r: r["eventName"].strip().lower()
    rows = sorted([r for r in group if key(r) in TRIGGERS | EXTRA and not _blank(r.get("actual"))],
                  key=lambda r: order.index(key(r)) if key(r) in order else len(order))
    labels = _labels(rows)
    return [line(labels[id(r)], r).removeprefix("• ") for r in rows]


def indicator_names(ins: dict) -> str:
    """해석 대상 지표의 한글 이름 (헤드라인 지표 순서, 중복 제거). 예: 'JOLTS 구인건수·ISM 제조업 PMI'."""
    from data.release_flash import NAME_KO
    names = {e.strip().lower() for e in ins.get("events", [])} & TRIGGERS
    ko = list(dict.fromkeys(NAME_KO[n] for n in NAME_KO if n in names))
    return "·".join(ko) or "주요 지표"


_MOVE = re.compile(r"^- (.+?): .*?→ ([\d,.]+%?) \(([+-]?[\d.]+(?:bp|%))\)")


def _moves(lines) -> dict[str, tuple[str, str]]:
    """'- 미 2년물: 4.795% → 4.847% (+5.2bp)' 줄들 → {이름: (변화, 끝 값)}."""
    out = {}
    for ln in lines:
        m = _MOVE.match(ln.strip())
        if m:
            out[m.group(1)] = (m.group(3), m.group(2))
    return out


def close_text(ins: dict) -> str:
    """장 마감 반응: 발표 30분 뒤 변화 → 장 마감 변화를 한 줄씩, 그 아래 해석."""
    thirty = _moves(ins["facts"].split("발표 전후 30분 시장 반응")[-1].split("참고:")[0].splitlines())
    close = _moves(ins["close"]["lines"])
    rows = []
    for name, (chg, level) in close.items():
        first = thirty.get(name, ("", ""))[0]
        lvl = f" ({level})" if level.endswith("%") and "bp" in chg else ""
        rows.append(f"{name} {first + ' → ' if first else ''}{chg}{lvl}")
    head = f"<b>장 마감 · {esc(indicator_names(ins))}</b>\n발표 30분 뒤 → 장 마감"  # 첫 줄 굵게 (HTML)
    return head + "\n" + esc("\n".join(rows)) + f"\n\n{esc(ins['close']['text'])}"


def load() -> list[dict]:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return []


def flash_sent(slot: str) -> bool:
    """이 발표 시각의 ⚡속보가 나갔는지 (release_flash 기록: 'YYYY-MM-DD HH:MM|지표', 미 동부 시각)."""
    from data.release_flash import STATE
    try:
        sent = json.loads(STATE.read_text())
    except Exception:
        return True  # 기록을 못 읽으면 나간 것으로 (발표 시각 줄을 괜히 붙이지 않게)
    prefix = slot.removesuffix(" ET") + "|"
    return any(k.startswith(prefix) for k in sent)


def telegram_text(ins: dict) -> str:
    """맨 위 = '🧠 경제 지표 발표 해석 · 발표 시각' 제목 (속보 ⚡와 구분, 속보가 안 나간 발표도 시각을 알 수 있게),
    그 아래 발표 숫자 굵게 (HTML, 지표가 여러 개면 여러 줄 · 예전 기록은 지표 이름), 결론 한 줄·항목.
    즉시 해석(의미·연준)이 이미 나간 발표는 30분 뒤 '시장 반응'만."""
    quick = bool(ins.get("quick"))
    sections = [x for x in SECTIONS if x[0] == "market"] if quick else SECTIONS
    body = "\n".join(f"• {lab}: {ins[k]}" for k, lab in sections if ins.get(k))
    nums = "\n".join(f"<b>{esc(x)}</b>" for x in ins.get("numbers") or [indicator_names(ins)])
    when = f" · {esc(ins['when_kst'])} KST" if ins.get("when_kst") else ""
    title = "📈 발표 30분 시장 반응" if quick else "🧠 경제 지표 발표 해석"
    return f"<b>{title}{when}</b>\n{nums}\n{esc(ins['headline'])}\n\n{esc(body)}"


def quick_text(ins: dict) -> str:
    """⚡속보 바로 뒤 즉시 해석: 숫자는 속보에 있으니 결론·의미·연준·금리만."""
    body = "\n".join(f"• {lab}: {ins[k]}" for k, lab in SECTIONS if k != "market" and ins.get(k))
    return (f"<b>🔎 {esc(indicator_names(ins))} 즉시 해석 · {esc(ins['when_kst'])} KST</b>\n"
            f"{esc(ins['headline'])}\n\n{esc(body)}")


# ── 발표 즉시 해석 (flash.py가 1분마다, ⚡속보 바로 뒤) ─────────────
# 세부 항목(BLS·BEA·Census·ISM)이 있는 지표만 — 나머지(GDP 등)는 30분 뒤 한 번에 해석
QUICK = {"cpi", "core cpi", "ppi", "core ppi", "nonfarm payrolls", "unemployment rate", "pce price index",
         "core pce price index", "retail sales", "jolts job openings", "ism manufacturing pmi",
         "ism non-manufacturing pmi", "ism services pmi"}
QUICK_DETAIL_WAIT = timedelta(minutes=6)  # 세부 항목·같은 시각 지표가 아직이면 이때까지 기다림, 그 뒤엔 있는 것만으로
QUICK_GIVE_UP = timedelta(minutes=20)     # 이보다 늦으면(맥이 잠들었다 깸) 즉시 해석 없이 30분 해석이 전부 맡음


def _save(ins: dict) -> None:
    store = [ins] + [x for x in load() if x["slot"] != ins["slot"]]
    STORE.write_text(json.dumps(store[:60], ensure_ascii=False, indent=1))
    HISTORY.parent.mkdir(exist_ok=True)
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ins, ensure_ascii=False) + "\n")


def _post(text: str, send=None, channel=None, log=None) -> None:
    if send:
        try:
            send(text)
        except Exception as e:
            if log:
                log.warning(f"해석 텔레그램 전송 실패: {e}")
    if channel:
        channel(text)


def quick_check(now: datetime | None = None, send=None, channel=None, log=None) -> list[dict]:
    """방금 나온 CPI·PPI·고용·PCE를 숫자·세부 항목만으로 해석해 보낸다 (의미·연준·금리). 시장 반응은 30분 뒤."""
    from data.consensus import fetch_day
    now = (now or datetime.now(NY)).astimezone(NY)
    have = {x["slot"] for x in load()}
    new = []
    for t, group in release_slots(fetch_day(now.date()), now.date()):
        key = slot_key(t)
        if key in have or not (t <= now <= t + QUICK_GIVE_UP):
            continue
        if not any(r["eventName"].strip().lower() in QUICK and (r.get("actual") or "").strip() not in ("", "&nbsp;")
                   for r in group):
            continue
        early = now < t + QUICK_DETAIL_WAIT
        if early and pending(group):
            continue
        detail = detail_reaction(t, group)
        if early and not detail:  # BLS·BEA 세부 항목이 아직 → 다음 분에 다시
            continue
        facts = build_facts(t, group, None, detail=detail)
        data, meta = interpret(facts, QUICK_SYSTEM, QUICK_SCHEMA)
        kst = t.astimezone(ZoneInfo("Asia/Seoul"))
        ins = {"slot": key, "when_kst": f"{kst:%m/%d %H:%M}", "created": datetime.now(NY).isoformat(timespec="seconds"),
               "events": [r["eventName"].strip() for r in group], "numbers": number_lines(group),
               "flash_sent": flash_sent(key), "stage": "quick", **data, "facts": facts,
               "quick": {"headline": data["headline"], "facts": facts, "meta": meta,
                         "created": datetime.now(NY).isoformat(timespec="seconds")}, "meta": meta}
        _save(ins)
        _post(quick_text(ins), send, channel, log)
        if log:
            log.info(f"발표 즉시 해석: {key} (세부 항목 {len(detail)}줄)")
        new.append(ins)
    return new


def check_and_run(now: datetime | None = None, send=None, log=None, channel=None) -> list[dict]:
    """오늘 발표 묶음 중 30분이 지났고 아직 해석하지 않은 것을 해석. 새로 만든 해석 목록을 돌려준다."""
    from data.consensus import fetch_day
    now = (now or datetime.now(NY)).astimezone(NY)
    stored = load()
    done = {x["slot"] for x in stored if x.get("stage") != "quick"}
    quick = {x["slot"]: x for x in stored if x.get("stage") == "quick"}
    new = []
    for day in (now.date() - timedelta(days=1), now.date()):  # 자정 넘어 따라잡기용으로 전날도
        try:
            rows = fetch_day(day)
        except Exception:
            continue
        for t, group in release_slots(rows, day):
            key = slot_key(t)
            if key in done or not (t + WAIT <= now <= t + GIVE_UP):
                continue
            if now < t + MAX_WAIT and pending(group):  # 한 지표만으로 해석하고 끝내지 않게
                continue
            q = quick.get(key)
            facts = build_facts(t, group, market_reaction(t), fed_reaction(t, t + WAIT),
                                None if q else detail_reaction(t, group))
            if q:  # 의미·연준은 이미 나감 → 시장 반응만 (즉시 해석과 엇갈리는지 보도록 함께 넘김)
                facts += f"\n\n즉시 해석 (발표 직후 이미 보냄):\n- 의미: {q['meaning']}\n- 연준·금리: {q['fed']}"
                data, meta = interpret(facts, MARKET_SYSTEM, MARKET_SCHEMA)
            else:
                data, meta = interpret(facts)
            kst = t.astimezone(ZoneInfo("Asia/Seoul"))
            ins = {**(q or {}), "slot": key, "when_kst": f"{kst:%m/%d %H:%M}",
                   "created": datetime.now(NY).isoformat(timespec="seconds"),
                   "events": [r["eventName"].strip() for r in group], "numbers": number_lines(group),
                   "flash_sent": flash_sent(key), "stage": "full", **data, "facts": facts, "meta": meta}
            _save(ins)
            _post(telegram_text(ins), send, channel, log)
            if log:
                log.info(f"발표 해석 저장: {key} ({', '.join(ins['events'][:4])}…)")
            new.append(ins)
            done.add(key)
    # 장 마감 반응: 해석은 있는데 아직 마감 반응이 없고, 그날 미 동부 16:20이 지난 것
    for ins in load():
        if "close" not in ins and ins.get("stage") != "quick" and close_time(ins["slot"]) <= now <= close_time(ins["slot"]) + CLOSE_GIVE_UP:
            try:
                add_close(ins, send=send, log=log, channel=channel)
            except Exception as e:
                if log:
                    log.warning(f"장 마감 반응 실패 ({ins['slot']}): {e}")
    return new
