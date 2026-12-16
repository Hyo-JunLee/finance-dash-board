"""연준 커뮤니케이션: FOMC 성명서 비교 + 연준 인사 발언 추적 (매크로 화면 통화정책 탭 '🗣️ 연준 커뮤니케이션').

1) FOMC 성명서 비교 (federalreserve.gov 공식 보도자료 monetaryYYYYMMDDa.htm)
- 직전 회의 성명서와 단어 단위로 비교 → 삭제는 빨간 취소선, 추가는 초록 (코드만, AI 없음)
- 반대표(Voting against …) 문단은 따로 표시
- AI 요약: 바뀐 문장 쌍만 넘겨 "~음/~함" 체로 핵심 변화와 함의 3~4줄. 근거로 인용한 영어 표현이
  성명서에 실제로 있는지 코드가 확인하고, 없으면 그 줄을 버린다. 숫자도 입력과 대조
2) 연준 인사 발언 (연준 이사회 연설·의회 증언 RSS, 일정은 연준 공식 일정 JSON)
- 연설 원문을 AI가 주제별(금리 경로·물가·고용·성장·금융 여건)로 매파(+2)~비둘기파(−2) 판정, "~음/~함" 체 요약
- 판정 근거 인용문은 원문에 정말 있는 문장만 남긴다(코드 검증). 통화정책 내용이 없으면(감독·AI 등) 판정하지 않음
- 연준 이사는 모두 FOMC 상시 투표권자. 지역 연은 총재 연설은 출처 형식이 제각각이라 아직 미포함
- 블랙아웃: 회의 시작 전 두 번째 토요일 ~ 회의 다음 날 (이 기간엔 정책 관련 공개 발언 없음)
저장: .cache/fomc_statements/*.json(원문, 바뀌지 않음) · .cache/fomc_diff.json · .cache/fed_speeches.json
"""
import difflib
import html
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
BASE = "https://www.federalreserve.gov"
STMT_DIR = config.CACHE_DIR / "fomc_statements"
DIFF_STORE = config.CACHE_DIR / "fomc_diff.json"
SPEECH_STORE = config.CACHE_DIR / "fed_speeches.json"
NY, KST = ZoneInfo("America/New_York"), ZoneInfo("Asia/Seoul")
FEEDS = [f"{BASE}/feeds/speeches.xml", f"{BASE}/feeds/testimony.xml"]


def _get(url: str) -> str:
    r = requests.get(url, headers=_H, timeout=20)
    r.raise_for_status()
    return r.content.decode("utf-8", errors="replace").lstrip("﻿")


def _text(fragment: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<.*?>", " ", fragment))).strip()


def _article(page: str) -> list[str]:
    """본문 문단 (id="article" 이후, 각주·주소 제외)."""
    i = page.find('id="article"')
    body = page[i:] if i >= 0 else page
    body = body.split('id="lastUpdate"')[0]
    out = []
    for p in re.findall(r"<p[^>]*>(.*?)</p>", body, re.S):
        t = _text(p)
        if not t or t.endswith("Return to text") or t.startswith("For media inquiries"):
            continue
        if "Board of Governors of the Federal Reserve System" == t or t.startswith("20th Street and Constitution"):
            continue
        out.append(t)
    return out


def _load(path, default):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


# ── 1) FOMC 성명서 ─────────────────────────────────────
def statement_url(d: date) -> str:
    return f"{BASE}/newsevents/pressreleases/monetary{d:%Y%m%d}a.htm"


def parse_statement(page: str) -> dict:
    """{'paras': 성명서 문단, 'vote': 표결 문단들}. 'approved the following statement' 이후 ~ 'Implementation Note' 전."""
    paras = _article(page)
    start = next((i for i, p in enumerate(paras) if "following statement" in p), -1)
    tally = re.search(r"by an? (?:unanimous|\d+\s*\S\s*\d+) vote", paras[start]) if start >= 0 else None
    paras = paras[start + 1:]
    paras = [p for p in paras if not p.startswith("Implementation Note") and "For release at" not in p]
    vote = [p for p in paras if p.startswith("Voting for") or p.startswith("Voting against")]
    body = [p for p in paras if p not in vote]
    return {"paras": body, "vote": vote, "tally": tally.group(0) if tally else ""}


def statement(d: date) -> dict | None:
    """그 결정일 성명서 (디스크 영구 저장, 없으면 None)."""
    STMT_DIR.mkdir(exist_ok=True)
    path = STMT_DIR / f"{d:%Y%m%d}.json"
    if path.exists():
        return json.loads(path.read_text())
    try:
        page = _get(statement_url(d))
    except requests.HTTPError:
        return None
    st = parse_statement(page)
    if not st["paras"]:
        return None
    st["date"] = d.isoformat()
    path.write_text(json.dumps(st, ensure_ascii=False, indent=1))
    return st


def released_meetings(meetings: list[date], now: datetime | None = None) -> list[date]:
    """성명서가 이미 나왔을 회의 (결정일 미 동부 14:00 이후)."""
    now = (now or datetime.now(KST)).astimezone(NY)
    return [d for d in meetings if datetime(d.year, d.month, d.day, 14, 0, tzinfo=NY) <= now]


_TOK = re.compile(r"\s+|[^\s]+")


def diff_html(old: list[str], new: list[str]) -> str:
    """단어 단위 비교 HTML: <del>삭제</del> <ins>추가</ins>, 문단은 <p>."""
    a = " ¶ ".join(old).split(" ")
    b = " ¶ ".join(new).split(" ")
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            out.append(html.escape(" ".join(b[j1:j2])))
            continue
        if op in ("delete", "replace"):
            txt = " ".join(w for w in a[i1:i2] if w != "¶")
            if txt:
                out.append(f"<del>{html.escape(txt)}</del>")
        if op in ("insert", "replace"):
            txt = " ".join(w for w in b[j1:j2] if w != "¶")
            if txt:
                out.append(f"<ins>{html.escape(txt)}</ins>")
            if "¶" in b[j1:j2]:
                out.append("¶")
    joined = " ".join(out)
    return "".join(f"<p>{p.strip()}</p>" for p in joined.split("¶") if p.strip())


def _sentences(paras: list[str]) -> list[str]:
    return [s.strip() for p in paras for s in re.split(r"(?<=\.)\s+(?=[A-Z])", p) if s.strip()]


def changed_sentences(old: list[str], new: list[str]) -> list[dict]:
    """문장 단위 변경 [{old, new}] (삭제면 new = '', 추가면 old = '')."""
    a, b = _sentences(old), _sentences(new)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    out = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        olds, news = a[i1:i2], b[j1:j2]
        for k in range(max(len(olds), len(news))):
            out.append({"old": olds[k] if k < len(olds) else "", "new": news[k] if k < len(news) else ""})
    return out


def _norm(s: str) -> str:
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("—", "-").replace("–", "-")
    return re.sub(r"\s+", " ", s).strip().lower()


_FRAC = re.compile(r"(?:(\d+)[-\u2010\u2011\u2013])?(\d+)/(\d+)")  # 하이픈 변형(‐ ‑ –)도


def number_hints(text: str) -> str:
    """원문의 분수 표기를 소수·bp로 환산한 목록 (예: '3-3/4' → 3.75, '1/4' → 0.25·25bp).
    AI가 '3.75%', '25bp'로 바꿔 써도 숫자 검증에서 지워지지 않게 근거 텍스트에 덧붙인다."""
    out = []
    for whole, a, b in set(_FRAC.findall(text)):
        if int(b) == 0 or int(b) > 16:  # 날짜(11/20 같은)는 제외
            continue
        v = (int(whole) if whole else 0) + int(a) / int(b)
        frac = f"{whole + '-' if whole else ''}{a}/{b}"
        out.append(f"{frac} = {v:g}" + (f" (= {v * 100:g}bp)" if not whole and v < 1 else ""))
    return ("[숫자 환산] " + " · ".join(sorted(out))) if out else ""


def quote_ok(quote: str, source: str) -> bool:
    q = _norm(quote).strip(" .\"'")
    return len(q) >= 3 and q in _norm(source)


STMT_SYSTEM = """너는 미국 연준을 담당하는 채권 이코노미스트다. FOMC 성명서가 직전 회의 대비 어떻게 바뀌었는지 투자자에게 쉽고 구체적으로 설명한다.

규칙
- 한국어 개조식 문체. 모든 문장은 "~음.", "~함.", "~임.", "~됨." 처럼 명사형으로 끝낸다. 경어체(~습니다, ~요) 금지.
  예: "물가 판단 문구가 '완화'에서 '여전히 높음'으로 바뀜." "추가 인상 가능성을 열어 둔 매파적 변화로 읽힘."
- "~할 필요가 있음", "~에 주목할 필요가 있음" 같은 정해진 마무리 문장을 쓰지 않는다. 다음에 볼 것은 이름만 짧게.
- 바뀐 문장 목록·표결·성명서 전문만 근거로 쓴다. 입력에 없는 숫자·사실(시장 반응, 다른 지표 등)을 만들지 않는다.
- 전문 용어는 풀어서 쓴다(예: '점진적 조정' → 금리를 천천히 움직이겠다는 뜻).
- 각 포인트의 before/after에는 바뀐 영어 표현을 원문에서 글자 그대로 짧게 옮긴다(각 2~15단어).
  before = 직전 성명서 표현(새로 추가된 문장이면 빈 문자열), after = 이번 성명서 표현(삭제된 문장이면 빈 문자열).
- 바뀐 것이 거의 없으면 그 사실 자체를 말한다(“문구 변화 거의 없음, 현 기조 유지 신호”).

항목
- headline: 한 줄 요약 (예: "금리 동결, 물가 우려 문구 강화 — 매파적")
- tone: 매파적 / 다소 매파적 / 중립 / 다소 비둘기파적 / 비둘기파적 (직전 성명서 대비 변화 방향)
- decision: 결정 내용 1문장 (금리 목표 범위와 변경 여부, 찬반 표수가 입력에 있으면 포함)
- points: 2~4개, 중요한 순. 각 {what: 무엇이 바뀜(1문장), meaning: 왜 중요한지·금리 함의(1~2문장), before, after}
- dissent: 반대표가 있으면 누가 어떤 이유(인상/인하 선호)로 반대했는지 1문장, 없으면 빈 문자열
- implication: 종합 함의 1~2문장 — 다음 회의 금리 결정과 2년물(정책 기대) 쪽에 어떤 신호인지
- watch: 다음에 확인할 것 1문장 (성명서가 '데이터를 보겠다'고 한 부분과 연결, 예: 물가·고용 지표, 의장 기자회견)"""
STMT_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "tone": {"type": "string", "enum": ["매파적", "다소 매파적", "중립", "다소 비둘기파적", "비둘기파적"]},
        "decision": {"type": "string"},
        "points": {"type": "array", "items": {"type": "object", "properties": {
            "what": {"type": "string"}, "meaning": {"type": "string"},
            "before": {"type": "string"}, "after": {"type": "string"}},
            "required": ["what", "meaning", "before", "after"], "additionalProperties": False}},
        "dissent": {"type": "string"},
        "implication": {"type": "string"},
        "watch": {"type": "string"},
    },
    "required": ["headline", "tone", "decision", "points", "dissent", "implication", "watch"],
    "additionalProperties": False,
}


_NAME = re.compile(r"\b[A-Z][a-z]+(?: [A-Z]\.)? [A-Z][a-z]+(?:-[A-Z][a-z]+)?\b")


def vote_counts(vote: list[str], tally: str = "") -> str:
    """'찬성 N명 · 반대 M명' — 머리말의 'by a 10–2 vote'가 있으면 그것, 없으면 표결 문단의 이름을 센다.
    (AI가 이름을 직접 세면 입력에 없는 숫자가 되어 검증에서 지워짐)"""
    m = re.search(r"(\d+)\s*[-\u2010\u2011\u2013\u2014]\s*(\d+)", tally or "")
    if m:
        return f"찬성 {m.group(1)}명 · 반대 {m.group(2)}명"
    text = " ".join(vote)
    i, j = text.find("Voting for"), text.find("Voting against")
    if i < 0:
        return ""
    def count(seg: str) -> int:
        seg = seg.split(" were ", 1)[-1]
        return len([n for n in _NAME.findall(seg) if n not in ("Vice Chair",)])
    yes = count(text[i:j] if j > i else text[i:])
    no = count(text[j:]) if j >= 0 else 0
    return f"찬성 {yes}명 · 반대 {no}명"


def statement_facts(prev: dict, cur: dict) -> str:
    ch = changed_sentences(prev["paras"], cur["paras"])
    lines = [f"이번 회의: {cur['date']} · 직전 회의: {prev['date']}", "", "[바뀐 문장] (직전 → 이번)"]
    for i, c in enumerate(ch, 1):
        lines.append(f"{i}. 직전: {c['old'] or '(없음 — 새로 추가)'}\n   이번: {c['new'] or '(삭제됨)'}")
    if not ch:
        lines.append("(바뀐 문장 없음)")
    lines += ["", "[이번 표결]"] + (cur.get("vote") or ["(표결 문단 없음)"])
    vc = vote_counts(cur.get("vote") or [], cur.get("tally", ""))
    if vc:
        lines.append(f"(표결 집계: {vc})")
    lines += ["", "[이번 성명서 전문]"] + cur["paras"]
    hints = number_hints(" ".join(prev["paras"] + cur["paras"] + (cur.get("vote") or [])))
    if hints:
        lines += ["", hints]
    return "\n".join(lines)


def _point_ok(p: dict, prev_text: str, cur_text: str) -> bool:
    """before는 직전 성명서의 '바뀐 문장'에, after는 이번 성명서의 '바뀐 문장'(또는 표결 문단)에 글자 그대로
    있어야 함. 둘 다 비면 탈락 → 실제로 바뀌지 않은 문장을 변화처럼 쓰는 것을 막는다."""
    if not p["before"] and not p["after"]:
        return False
    return (not p["before"] or quote_ok(p["before"], prev_text)) and (not p["after"] or quote_ok(p["after"], cur_text))


def summarize_statement(prev: dict, cur: dict) -> dict:
    from data.release_insight import drop_sentences, unknown_numbers
    from summarize import run_claude
    facts = statement_facts(prev, cur)
    ch = changed_sentences(prev["paras"], cur["paras"])
    prev_text = " ".join(c["old"] for c in ch)
    cur_text = " ".join([c["new"] for c in ch] + (cur.get("vote") or []))
    data, meta = run_claude(STMT_SYSTEM, STMT_SCHEMA, facts, "아래 성명서 변화를 규칙에 따라 정리해 JSON으로만 답하라.")
    pts = [p for p in data["points"] if _point_ok(p, prev_text, cur_text)]
    if data["points"] and not pts:  # 근거가 하나도 확인 안 되면 한 번 더
        data, meta = run_claude(STMT_SYSTEM, STMT_SCHEMA, facts,
                                "before/after는 성명서 영어 원문을 글자 그대로 옮겨야 한다. 다시 정리해 JSON으로만 답하라.")
        pts = [p for p in data["points"] if _point_ok(p, prev_text, cur_text)]
    dropped = len(data["points"]) - len(pts)
    for p in pts:  # 입력에 없는 숫자가 든 문장은 지운다
        for k in ("what", "meaning"):
            bad = unknown_numbers(p[k], facts)
            if bad:
                p[k] = drop_sentences(p[k], bad)
    for k in ("decision", "dissent", "implication", "watch"):
        bad = unknown_numbers(data[k], facts)
        if bad:
            data[k] = drop_sentences(data[k], bad)
    data["points"] = [p for p in pts if p["what"]]
    return {**data, "dropped_points": dropped, "meta": meta}


def build_statement_view(d: date, meetings: list[date]) -> dict | None:
    """결정일 d의 성명서 + 직전 성명서 + 비교 HTML (AI 요약은 저장된 것만)."""
    past = [m for m in meetings if m < d]
    cur = statement(d)
    if not cur:
        return None
    prev = None
    for m in reversed(past):  # 직전 회의 성명서 (임시 회의 등으로 없으면 더 앞)
        prev = statement(m)
        if prev:
            break
    view = {"date": d, "cur": cur, "prev": prev,
            "diff": diff_html(prev["paras"], cur["paras"]) if prev else None,
            "ai": _load(DIFF_STORE, {}).get(d.isoformat())}
    return view


def _change_en(p: dict) -> str:
    if p.get("before") and p.get("after"):
        return f"“{p['before']}” → “{p['after']}”"
    if p.get("after"):
        return f"추가: “{p['after']}”"
    if p.get("before"):
        return f"삭제: “{p['before']}”"
    return f"“{p['evidence']}”" if p.get("evidence") else ""


def statement_telegram(d: date, ai: dict) -> str:
    lines = [f"🏛️ FOMC 성명서 변화 ({d:%m/%d}) · {ai['tone']}", ai["headline"], ""]
    if ai.get("decision"):
        lines += [f"🔹 결정: {ai['decision']}", ""]
    lines.append("📝 바뀐 문구")
    for p in ai["points"]:
        lines.append(f"• {p['what']} {p['meaning']}")
        if _change_en(p):
            lines.append(f"   {_change_en(p)}")
    if ai.get("dissent"):
        lines += ["", f"🗳️ 반대표: {ai['dissent']}"]
    if ai.get("implication"):
        lines += ["", f"📈 함의: {ai['implication']}"]
    if ai.get("watch"):
        lines.append(f"👀 다음 확인: {ai['watch']}")
    return "\n".join(lines)


def check_statement(meetings: list[date], send=None, log=None, now: datetime | None = None, channel=None) -> dict | None:
    """가장 최근 발표된 성명서의 AI 요약이 없으면 만들어 저장하고 보낸다 (alerts.py가 10분마다)."""
    done = released_meetings(meetings, now)
    if not done:
        return None
    d = done[-1]
    store = _load(DIFF_STORE, {})
    if d.isoformat() in store:
        return None
    view = build_statement_view(d, meetings)
    if not view or not view["prev"]:
        return None  # 아직 페이지가 안 올라옴 → 다음 점검
    ai = summarize_statement(view["prev"], view["cur"])
    ai["generated_at"] = datetime.now().isoformat(timespec="seconds")
    store[d.isoformat()] = ai
    DIFF_STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1))
    if log:
        log.info(f"[FOMC 성명서] {d} 요약 · {ai['tone']} · 근거 미확인 {ai['dropped_points']}개 제외")
    if send:
        send(statement_telegram(d, ai) + (f"\n\n📊 {config.DASHBOARD_URL}" if config.DASHBOARD_URL else ""))
    if channel:  # 내 채널: 대시보드 주소(사설) 대신 연준 원문 링크
        channel(statement_telegram(d, ai) + f"\n\n🔗 {statement_url(d)}")
    return ai


# ── 1-2) FOMC 시장 반응 (코드 계산, AI 없음) ─────────────────
# 구간: 회의 전 24시간(전날 14:00 → 결정 5분 전, 사전 포지셔닝) · 성명서 30분(13:55 → 14:25, 기자회견 전 순수 반응)
#       · 기자회견까지(13:55 → 15:30). 기자회견(14:30~15:30경)이 성명서 첫 반응을 뒤집는 경우가 많아 둘을 나눠 보여 줌
REACTION_STORE = config.CACHE_DIR / "fomc_reaction.json"
REACTION_READY = (15, 35)   # 미 동부: 기자회견이 끝난 뒤 보냄
REACTION_SHORT = {"미 2년물": "2년", "미 10년물": "10년", "달러인덱스": "달러", "S&P 500 선물": "S&P 선물",
                  "나스닥100 선물": "나스닥 선물"}


def _short(lines: list[str]) -> str:
    """market_reaction 줄('- 미 2년물: 4.800% → 4.850% (+5.0bp)') → '2년 +5.0bp · …'."""
    out = []
    for x in lines:
        m = re.match(r"- (.+?): .* \(([^)]+)\)$", x)
        if m:
            out.append(f"{REACTION_SHORT.get(m.group(1), m.group(1))} {m.group(2)}")
    return " · ".join(out)


def fomc_reaction(d: date) -> dict:
    """회의일 d의 세 구간 반응 {구간 이름: '2년 -3.1bp · …'} (못 구한 구간은 빠짐)."""
    from data.release_insight import market_reaction
    t = datetime(d.year, d.month, d.day, 14, 0, tzinfo=NY)
    prev = t - timedelta(days=1)  # 회의 결정일은 수요일 → 전날(화) 같은 시각
    windows = {
        "회의 전 24시간": market_reaction(prev + timedelta(minutes=5), until=t - timedelta(minutes=5)),
        "성명서 30분": market_reaction(t, minutes=25),
        "기자회견까지": market_reaction(t, until=t + timedelta(minutes=90)),
    }
    return {k: _short(v) for k, v in windows.items() if _short(v)}


def reaction_telegram(d: date, r: dict) -> str:
    t = datetime(d.year, d.month, d.day, 14, 0, tzinfo=NY)
    k = lambda x: x.astimezone(KST).strftime("%H:%M")  # noqa: E731
    spans = {"회의 전 24시간": f"전날 {k(t)} → {k(t - timedelta(minutes=5))}",
             "성명서 30분": f"{k(t - timedelta(minutes=5))} → {k(t + timedelta(minutes=25))}",
             "기자회견까지": f"{k(t - timedelta(minutes=5))} → {k(t + timedelta(minutes=90))}"}
    lines = [f"<b>🏛️ FOMC 시장 반응 ({d:%m/%d} 결정 · 한국 시각)</b>"]
    for name, text in r.items():
        lines.append(f"• {name} ({spans[name]}): {html.escape(text)}")
    lines.append("<i>회의 전 = 결정 전 미리 들어온 베팅 · 성명서 = 기자회견 전 첫 반응 · 기자회견까지 = 최종 소화</i>")
    return "\n".join(lines)


def check_reaction(meetings: list[date], send=None, log=None, now: datetime | None = None, channel=None) -> dict | None:
    """가장 최근 회의의 시장 반응을 기자회견이 끝난 뒤(15:35 ET~다음 날) 한 번 보낸다 (alerts.py가 10분마다)."""
    now = (now or datetime.now(KST)).astimezone(NY)
    done = released_meetings(meetings, now)
    if not done:
        return None
    d = done[-1]
    ready = datetime(d.year, d.month, d.day, *REACTION_READY, tzinfo=NY)
    if not (ready <= now <= ready + timedelta(hours=20)):  # 맥이 잠들었다 깨도 다음 날 오전(미 동부)까지는 보냄
        return None
    store = _load(REACTION_STORE, {})
    if d.isoformat() in store:
        return None
    r = fomc_reaction(d)
    if not r:
        return None  # 시세를 못 받음 → 다음 점검
    store[d.isoformat()] = r
    REACTION_STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1))
    text = reaction_telegram(d, r)
    if log:
        log.info(f"[FOMC 시장 반응] {d} · {len(r)}개 구간")
    if send:
        send(text)
    if channel:
        channel(text)
    return r


# ── 2) 연준 인사 발언 ──────────────────────────────────
def parse_feed(xml: str) -> list[dict]:
    out = []
    for it in re.findall(r"<item>(.*?)</item>", xml, re.S):
        def tag(k):
            m = re.search(rf"<{k}>(.*?)</{k}>", it, re.S)
            return html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1)).strip()) if m else ""
        title, link = tag("title"), tag("link")
        speaker, _, topic = title.partition(",")
        try:
            when = datetime.strptime(tag("pubDate"), "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=ZoneInfo("UTC"))
        except ValueError:
            continue
        out.append({"speaker": speaker.strip(), "title": topic.strip() or title, "link": link,
                    "kind": "증언" if "testimony" in link else "연설", "venue": _text(tag("description")),
                    "time": when.astimezone(KST).replace(tzinfo=None).isoformat(timespec="minutes")})
    return out


def recent_speeches(days: int = 14) -> list[dict]:
    items = []
    for url in FEEDS:
        try:
            items += parse_feed(_get(url))
        except Exception:
            pass
    try:  # 지역 연은 총재 연설 (data/fed_regional.py)
        from data import fed_regional
        items += fed_regional.recent()
    except Exception:
        pass
    cut = datetime.now() - timedelta(days=days)
    return sorted([i for i in items if datetime.fromisoformat(i["time"]) >= cut], key=lambda i: i["time"])


ROLE_KO = [("Vice Chair for Supervision", "감독 담당 부의장"), ("Vice Chairman", "부의장"), ("Vice Chair", "부의장"),
           ("Chairman", "의장"), ("Chair", "의장"), ("Governor", "이사"), ("President", "총재")]
NAME_KO = {"Warsh": "워시", "Powell": "파월", "Jefferson": "제퍼슨", "Bowman": "보먼", "Waller": "월러", "Barr": "바",
           "Cook": "쿡", "Miran": "미란", "Kugler": "쿠글러", "Williams": "윌리엄스", "Hammack": "해맥", "Logan": "로건",
           "Kashkari": "카시카리", "Paulson": "폴슨", "Goolsbee": "굴스비", "Musalem": "무살렘", "Schmid": "슈미드",
           "Collins": "콜린스", "Daly": "데일리", "Bostic": "보스틱", "Barkin": "바킨", "Harker": "하커"}


def speaker_role(paras: list[str]) -> str:
    """머리말의 'Governor Lisa D. Cook' → '이사' (못 찾으면 빈 문자열)."""
    for p in paras[:5]:
        for en, ko in ROLE_KO:
            if p.startswith(en + " ") and len(p) < 80:
                return ko
    return ""


def speaker_ko(surname: str, role: str, ai_name: str = "") -> str:
    name = NAME_KO.get(surname) or ai_name or surname
    return f"{name} {role}".strip()


def speech_page(url: str, limit: int = 30000) -> tuple[str, str]:
    """(직책 한글, 본문). 본문은 날짜·연사·장소 줄을 빼고 첫 긴 문단부터."""
    paras = _article(_get(url))
    start = next((i for i, p in enumerate(paras) if len(p) > 200), 0)
    return speaker_role(paras), "\n\n".join(paras[start:])[:limit]


def speech_text(url: str, limit: int = 30000) -> str:
    return speech_page(url, limit)[1]


SPEECH_SYSTEM = """너는 미국 연준을 담당하는 채권 이코노미스트다. 연준 인사의 연설·증언을 읽고 통화정책 관점에서 투자자에게 쉽고 구체적으로 정리한다.

규칙
- 한국어 개조식 문체. 모든 문장은 "~음.", "~함.", "~임.", "~됨." 처럼 명사형으로 끝낸다. 경어체(~습니다, ~요) 금지.
  예: "물가 둔화가 아직 충분하지 않다고 봄." "당분간 금리를 유지하자는 쪽으로 읽힘."
- "~할 필요가 있음", "~에 주목할 필요가 있음" 같은 정해진 마무리 문장을 쓰지 않는다. 다음에 볼 것은 이름만 짧게.
- 원문에 있는 내용만 쓴다. 숫자는 원문 숫자만. 연사의 견해로 전달하고 단정하지 않는다. 일반론보다 연사가 실제로 든 근거·수치를 우선한다.
- 금리·물가·고용·성장 같은 통화정책 내용이 거의 없으면(은행 감독, AI·결제 기술, 인사말 등) policy_relevant=false 로 두고
  stance는 0, topics는 빈 목록, summary 1~2줄로 무엇에 관한 연설인지만, implication은 빈 문자열.
- stance: 정책 성향 점수. +2 강한 매파(인상·긴축 선호), +1 다소 매파, 0 중립, -1 다소 비둘기파, -2 강한 비둘기파(인하·완화 선호).
- topics: 언급한 주제만. topic은 금리 경로 / 물가 / 고용 / 성장 / 금융 여건 중 하나, view는 연사의 판단과 근거 1문장, stance는 위와 같은 척도.
- quotes: 판단 근거가 된 문장 1~3개, 가장 중요한 것부터. 영어 원문 그대로(글자 하나 바꾸지 말고) en에, 한국어 뜻을 ko에(명사형 종결).
- speaker_name_ko: 연사 성의 한글 표기(예: Cook → 쿡).

항목
- headline: 한 줄 요약 (예: "월러, 물가 재가속 우려 — 추가 인상 열어 둠")
- policy_relevant, stance, topics
- summary: 2~4개, 각 1문장 — 연사의 핵심 주장과 그 근거
- implication: 다음 FOMC 결정·금리 경로에 주는 함의 1~2문장 (투표권·직책의 무게도 고려, 단정 금지)
- quotes, speaker_name_ko
- points: 텔레그램용 요점 4~8개 (통화정책 내용이 적으면 빈 목록). 원문 흐름 순서대로, 각 항목 1~2문장.
  연사의 말을 전하는 간접화법으로 "~라고 함", "~고 봄", "~고 평가함", "~라고 강조함"처럼 끝내고 마침표는 찍지 않는다.
  인상적인 표현은 한국어로 옮겨 큰따옴표로 인용한다 (예: 성장은 견고하지만 "문제는 인플레이션"이라고 함).
  연사가 든 근거·수치·사례를 구체적으로 담고, 한 항목에 관련된 주장 두 개까지 묶어도 된다. 함의·평가는 넣지 않는다.
  예: - 이전의 양호한 물가 지표는 일시적이었다고 봄. 서비스 인플레이션이 공급 충격형에서 과잉수요형으로 바뀌고 있어 우려스럽다고 함"""
SPEECH_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "policy_relevant": {"type": "boolean"},
        "stance": {"type": "integer", "minimum": -2, "maximum": 2},
        "topics": {"type": "array", "items": {"type": "object", "properties": {
            "topic": {"type": "string", "enum": ["금리 경로", "물가", "고용", "성장", "금융 여건"]},
            "view": {"type": "string"}, "stance": {"type": "integer", "minimum": -2, "maximum": 2}},
            "required": ["topic", "view", "stance"], "additionalProperties": False}},
        "summary": {"type": "array", "items": {"type": "string"}},
        "implication": {"type": "string"},
        "quotes": {"type": "array", "items": {"type": "object", "properties": {
            "en": {"type": "string"}, "ko": {"type": "string"}}, "required": ["en", "ko"], "additionalProperties": False}},
        "speaker_name_ko": {"type": "string"},
        "points": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "policy_relevant", "stance", "topics", "summary", "implication", "quotes",
                 "speaker_name_ko", "points"], "additionalProperties": False,
}
TOPIC_TONE = {1: "매파", 0: "중립", -1: "비둘기"}
STANCE_LABEL = {2: "강한 매파", 1: "다소 매파", 0: "중립", -1: "다소 비둘기파", -2: "강한 비둘기파"}


def analyze_speech(item: dict) -> dict:
    from data.release_insight import drop_sentences, unknown_numbers
    from summarize import run_claude
    if item.get("bank"):  # 지역 연은: 은행별 원고 (보스턴은 PDF)
        from data import fed_regional
        role, text = "총재", fed_regional.speech_text(item)
        if not text:
            fed_regional.mark_seen(item["link"])
            raise RuntimeError("원고 없음 (행사 안내만) — 다시 보지 않음")
    else:
        role, text = speech_page(item["link"])
    who = f"{item['venue'].replace(' 연은', '')} 연은 " if item.get("bank") else ""
    head = f"연사: {item['speaker']} ({who}{role or '직책 미상'}) · 제목: {item['title']} · 장소: {item['venue']}\n"
    hints = number_hints(text)
    head += (hints + "\n\n") if hints else "\n"
    data, meta = run_claude(SPEECH_SYSTEM, SPEECH_SCHEMA, head + text, "아래 연설을 규칙에 따라 정리해 JSON으로만 답하라.")
    quotes = [q for q in data["quotes"] if quote_ok(q["en"], text)]
    if data["policy_relevant"] and data["quotes"] and not quotes:  # 인용이 하나도 원문과 안 맞으면 한 번 더
        data, meta = run_claude(SPEECH_SYSTEM, SPEECH_SCHEMA, head + text,
                                "quotes.en은 연설 원문 문장을 글자 그대로 옮겨야 한다. 다시 정리해 JSON으로만 답하라.")
        quotes = [q for q in data["quotes"] if quote_ok(q["en"], text)]
    dropped = len(data["quotes"]) - len(quotes)
    data["quotes"] = quotes
    src = head + text

    def clean(t: str) -> str:
        bad = unknown_numbers(t, src)
        return drop_sentences(t, bad) if bad else t
    data["summary"] = [x for x in (clean(t) for t in data["summary"]) if x]
    # 요점은 2문장을 묶어 써서 한 문장만 빼면 주어가 사라짐 → 원문에 없는 숫자가 있으면 항목째 뺌
    data["points"] = [t.strip().removeprefix("- ").rstrip(".") for t in data.get("points", [])
                      if t.strip() and not unknown_numbers(t, src)]
    data["implication"] = clean(data["implication"])
    for tp in data["topics"]:
        tp["view"] = clean(tp["view"])
    data["topics"] = [tp for tp in data["topics"] if tp["view"]]
    if data["policy_relevant"] and not quotes:  # 근거를 확인할 수 없으면 점수는 매기지 않는다
        data["stance_unverified"] = True
    who_ko = speaker_ko(item["speaker"], role, data.pop("speaker_name_ko", ""))
    if item.get("bank"):  # '뉴욕 연은 윌리엄스 총재'
        who_ko = f"{item['venue']} {who_ko}"
    return {**item, **data, "role": role, "speaker_ko": who_ko,
            "dropped_quotes": dropped, "meta": meta, "generated_at": datetime.now().isoformat(timespec="seconds")}


def load_speeches() -> list[dict]:
    return _load(SPEECH_STORE, [])


def speech_title(s: dict) -> str:
    """'굴스비 시카고 연은 총재 연설' · '월러 이사 연설' · '보먼 감독 담당 부의장 증언'."""
    who = s.get("speaker_ko") or s["speaker"]
    venue = s.get("venue", "") if s.get("bank") else ""
    if venue and who.startswith(venue + " "):  # 저장 형식 '시카고 연은 굴스비 총재' → '굴스비 시카고 연은 총재'
        name, _, role = who.removeprefix(venue + " ").partition(" ")
        who = f"{name} {venue} {role}".strip()
    return f"{who} {s['kind']}"


def speech_telegram(s: dict) -> str:
    """■ 연사 직책 연설 · 성향 점수 + '- 요점' 목록 (간접화법). 요점이 없는 예전 기록은 핵심 요약으로."""
    points = s.get("points") or s.get("summary") or [s["headline"]]
    if not s.get("policy_relevant"):
        stance = " · 통화정책 내용 적음"
    elif s.get("stance_unverified"):
        stance = " · 판정 보류"
    else:
        stance = f" · {STANCE_LABEL[s['stance']]} ({s['stance']:+d})"
    return f"<b>■ {html.escape(speech_title(s), False)}{stance}</b>\n\n" + "\n".join(f"- {html.escape(x, False)}" for x in points)


def check_speeches(send=None, log=None, max_new: int = 2, channel=None) -> list[dict]:
    """새 연설·증언을 최대 max_new개 분석해 저장 (alerts.py가 10분마다). 통화정책 관련만 텔레그램."""
    store = load_speeches()
    seen = {s["link"] for s in store}
    new = [i for i in recent_speeches() if i["link"] not in seen][:max_new]
    done = []
    for item in new:
        try:
            s = analyze_speech(item)
        except Exception as e:
            if log:
                log.warning(f"[연준 발언] {item['speaker']} 분석 실패: {e}")
            continue
        store.append(s)
        SPEECH_STORE.write_text(json.dumps(store[-300:], ensure_ascii=False, indent=1))
        done.append(s)
        if log:
            log.info(f"[연준 발언] {s.get('speaker_ko') or s['speaker']} · 정책 관련 {s['policy_relevant']} · 점수 {s['stance']}")
        if send and s["policy_relevant"]:
            send(speech_telegram(s) + f"\n\n🔗 {html.escape(s['link'])}")
        if channel and s["policy_relevant"]:
            channel(speech_telegram(s) + f"\n\n🔗 {html.escape(s['link'])}")
    return done


# ── 3) 일정·블랙아웃 ───────────────────────────────────
def upcoming_events(days: int = 10, today: date | None = None) -> list[dict]:
    """연준 공식 일정 중 연설·증언 [{시각(KST), 연사, 종류, 주제}] (오늘부터 days일)."""
    today = today or date.today()
    j = json.loads(_get(f"{BASE}/json/calendar.json"))
    out = []
    for e in j.get("events", []):
        if e.get("type") not in ("Speeches", "Testimony"):
            continue
        try:
            y, m = map(int, e["month"].split("-"))
            day = int(str(e["days"]).split(",")[0].split("-")[0])
        except (KeyError, ValueError):
            continue
        t = None
        mt = re.match(r"(\d{1,2}):(\d{2})\s*([ap])\.m\.", e.get("time", ""))
        if mt:
            h = int(mt.group(1)) % 12 + (12 if mt.group(3) == "p" else 0)
            t = datetime(y, m, day, h, int(mt.group(2)), tzinfo=NY).astimezone(KST).replace(tzinfo=None)
        d = date(y, m, day)
        if not (today - timedelta(days=1) <= d <= today + timedelta(days=days)):
            continue
        kind, _, who = _text(e.get("title", "")).partition(" - ")
        out.append({"date": d, "time": t, "speaker": who or kind, "kind": kind, "topic": _text(e.get("description", ""))})
    return sorted(out, key=lambda x: (x["time"] or datetime(x["date"].year, x["date"].month, x["date"].day)))


def blackout(meetings: list[date], today: date) -> tuple[date, date, date] | None:
    """(시작, 끝, 결정일) — 지금 블랙아웃 중이거나 다음 블랙아웃. 회의 첫날 = 결정일 전날로 본다."""
    for d in meetings:
        end = d + timedelta(days=1)
        if end < today:
            continue
        first = d - timedelta(days=1)
        sat = first - timedelta(days=(first.weekday() - 5) % 7 or 7)  # 회의 첫날 직전 토요일
        return sat - timedelta(days=7), end, d
    return None
