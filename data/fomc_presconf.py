"""🎙️ FOMC 기자회견 녹취록 요약 (연준 공식 PDF, alerts.py가 10분마다).

연준은 회견 녹취록을 federalreserve.gov/mediacenter/files/FOMCpresconf{YYYYMMDD}.pdf 에 올린다.
- 예비본(PRELIMINARY): 회견 직후(12/9 회의는 15:46 ET 수정)엔 의장 개회 발언만 들어 있음
- 최종본(FINAL): 기자 질의응답까지 전부. 언제 올라오는지는 아직 모름 → 처음 본 시각을 저장해 확인
두 단계로 따로 보낸다
1) 개회 발언: 이미 보낸 성명서 요약과 겹치는 내용은 빼고 점도표·전망 해석, 성명서에 없는 표현, 의장의 강조점
2) 질의응답: 시장에 의미 있는 문답 3~4개 (최종본처럼 기자 발언이 들어 있으면)
PDF 글자는 macOS PDFKit(scripts/pdftext.swift → .cache/bin/pdftext, 처음 한 번 빌드)으로 뽑는다.
인용문은 원문(의장 발언)에 글자 그대로 있는지, 숫자는 원문에 있는지 코드가 확인해 아닌 것은 버린다.
저장: .cache/fomc_presconf.json {회의일: {status, lm, seen, opening, qa, fails}}
"""
import json
import re
import subprocess
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

import config
from data.fed_comms import BASE, DIFF_STORE, KST, NY, _H, _load, number_hints, quote_ok, released_meetings

STORE = config.CACHE_DIR / "fomc_presconf.json"
SWIFT_SRC = Path(__file__).resolve().parent.parent / "scripts" / "pdftext.swift"
BIN = config.CACHE_DIR / "bin" / "pdftext"
START_AFTER = (14, 30)     # 미 동부: 회견 시작 전엔 보지 않음
WATCH_DAYS = 21            # 최종본(질의응답)은 며칠 걸릴 수 있어 3주까지 확인
MAX_FAILS = 3


def pdf_url(d: date) -> str:
    return f"{BASE}/mediacenter/files/FOMCpresconf{d:%Y%m%d}.pdf"


# ── PDF → 발언 단위 ──────────────────────────────────────
def _binary() -> Path:
    if not BIN.exists() or BIN.stat().st_mtime < SWIFT_SRC.stat().st_mtime:
        BIN.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["/usr/bin/swiftc", "-O", str(SWIFT_SRC), "-o", str(BIN)], check=True,
                       capture_output=True, timeout=300)
    return BIN


def pdf_text(content: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(content)
        f.flush()
        r = subprocess.run([str(_binary()), f.name], capture_output=True, text=True, timeout=60, check=True)
    return r.stdout


_HEADER = re.compile(r"^[A-Z][a-z]+ \d{1,2}, \d{4} .*Press Conference\s+(PRELIMINARY|FINAL)\s*$")
_PAGE = re.compile(r"^Page \d+ of \d+$")
_SPEAKER = re.compile(r"^([A-Z][A-Z.’'\- ]{2,40})\.\s+(.*)$")


_VULGAR = {"¼": "1/4", "½": "1/2", "¾": "3/4"}


def _fractions(text: str) -> str:
    """'4¼' → '4-1/4', '¼' → '1/4' (number_hints가 4.25·25bp로 환산할 수 있게, 인용 대조도 이 글자 기준)."""
    for ch, frac in _VULGAR.items():
        text = re.sub(rf"(\d){ch}", rf"\1-{frac}", text).replace(ch, frac)
    return text


def parse(text: str) -> dict:
    """녹취록 글자 → {status: PRELIMINARY|FINAL|'', turns: [(화자, 발언)]}. 쪽 머리말·쪽 번호는 버린다."""
    status, turns = "", []
    text = _fractions(text)
    for raw in text.splitlines():
        line = raw.strip()
        if not line or _PAGE.match(line) or line.startswith("Transcript of"):
            continue
        m = _HEADER.match(line)
        if m:
            status = status or m.group(1)
            continue
        sp = _SPEAKER.match(line)
        if sp and sp.group(1).upper() == sp.group(1) and any(c.isalpha() for c in sp.group(1)):
            turns.append([sp.group(1).strip(), sp.group(2).strip()])
        elif turns:
            prev = turns[-1][1]
            turns[-1][1] = prev + ("" if prev.endswith(("-", "—", "–")) else " ") + line
    return {"status": status, "turns": [tuple(t) for t in turns]}


def is_chair(name: str) -> bool:
    return name.startswith("CHAIR")


def split_turns(turns: list[tuple]) -> tuple[str, list[tuple]]:
    """(개회 발언, 질의응답 발언들). 개회 발언 = 처음 의장이 아닌 사람이 말하기 전까지의 의장 발언."""
    opening, i = [], 0
    while i < len(turns) and is_chair(turns[i][0]):
        opening.append(turns[i][1])
        i += 1
    return " ".join(opening), list(turns[i:])


def has_qa(qa: list[tuple]) -> bool:
    """기자 질문과 의장 답변이 실제로 있는지 (사회자 한마디만 있는 경우 제외)."""
    return sum(1 for n, _ in qa if is_chair(n)) >= 2 and sum(1 for n, t in qa if not is_chair(n) and len(t) > 80) >= 1


# ── AI 요약 ──────────────────────────────────────────────
_STYLE = """- 한국어 개조식 문체. 모든 문장은 "~음.", "~함.", "~임.", "~됨." 처럼 명사형으로 끝낸다. 경어체(~습니다, ~요) 금지.
- "~할 필요가 있음", "~에 주목할 필요가 있음" 같은 정해진 마무리 문장을 쓰지 않는다.
- 녹취록에 있는 내용만 쓴다. 숫자는 원문 숫자만. 의장의 말로 전달하고 단정하지 않는다. 전문 용어는 풀어서 쓴다.
- 인용(quote en)은 의장 발언 원문 문장을 글자 그대로(한 글자도 바꾸지 말고) 짧게(5~30단어) 옮긴다."""

OPEN_SYSTEM = f"""너는 미국 연준을 담당하는 채권 이코노미스트다. FOMC 직후 의장 기자회견의 개회 발언을 읽고 투자자에게 정리한다.
투자자는 이미 성명서 요약(아래 [이미 보낸 성명서 요약])을 받았다. 그와 겹치는 내용(결정 자체, 성명서 문구 변화)은 반복하지 말고
성명서에 없던 것 위주로 쓴다: 점도표·경제전망 해석, 앞으로의 금리 경로에 대한 언급, 위험 평가, 새 표현, 의장이 특히 강조한 점.

규칙
{_STYLE}

항목
- headline: 한 줄 요약 (예: "워시, 추가 인상 여지 열어 둠 — 점도표는 내년 한 차례 인하")
- tone: 성명서 대비 개회 발언의 결 (매파적 / 다소 매파적 / 중립 / 다소 비둘기파적 / 비둘기파적)
- points: 2~4개, 각 1~2문장, 중요한 순 — 성명서에 없던 내용
- projections: 점도표·경제전망(성장·실업·물가·금리 중간값) 언급 요약 1~2문장. 언급이 없으면 빈 문자열
- quotes: 핵심 근거 문장 1~2개 {{en: 원문 그대로, ko: 뜻(명사형 종결)}}
- implication: 다음 회의·2년물(정책 기대)에 주는 함의 1~2문장"""

QA_SYSTEM = f"""너는 미국 연준을 담당하는 채권 이코노미스트다. FOMC 의장 기자회견의 질의응답 녹취록을 읽고 투자자에게 정리한다.
개회 발언 요약은 이미 보냈다(아래 [이미 보낸 개회 발언 요약]). 같은 내용 반복보다 질의응답에서 새로 드러난 것을 우선한다.

규칙
{_STYLE}
- 금리 경로·물가·고용·대차대조표·금융 여건 등 시장에 의미 있는 문답만 고른다. 절차·인사말·개인 신상 질문은 뺀다.

항목
- headline: 한 줄 요약 (예: "질의응답: 1월 추가 인상 배제 안 함, 대차대조표 축소 속도 논의 시작")
- tone: 질의응답 전체의 결 (매파적 / 다소 매파적 / 중립 / 다소 비둘기파적 / 비둘기파적)
- qas: 3~4개, 중요한 순. 각 {{topic: 주제 2~6글자, asker: 질문한 기자 소속(원문에 있으면, 없으면 빈 문자열),
  question: 질문 요지 1문장, answer: 의장 답변 요지 1~2문장, quote_en: 답변 중 핵심 원문 문장(글자 그대로, 없으면 빈 문자열)}}
- surprise: 성명서·개회 발언에 없던 새 신호 1문장. 없으면 빈 문자열
- implication: 다음 회의·2년물에 주는 종합 함의 1~2문장"""

_TONE = {"type": "string", "enum": ["매파적", "다소 매파적", "중립", "다소 비둘기파적", "비둘기파적"]}
_QUOTE = {"type": "object", "properties": {"en": {"type": "string"}, "ko": {"type": "string"}},
          "required": ["en", "ko"], "additionalProperties": False}
OPEN_SCHEMA = {
    "type": "object",
    "properties": {"headline": {"type": "string"}, "tone": _TONE, "points": {"type": "array", "items": {"type": "string"}},
                   "projections": {"type": "string"}, "quotes": {"type": "array", "items": _QUOTE},
                   "implication": {"type": "string"}},
    "required": ["headline", "tone", "points", "projections", "quotes", "implication"], "additionalProperties": False,
}
QA_SCHEMA = {
    "type": "object",
    "properties": {"headline": {"type": "string"}, "tone": _TONE,
                   "qas": {"type": "array", "items": {"type": "object", "properties": {
                       "topic": {"type": "string"}, "asker": {"type": "string"}, "question": {"type": "string"},
                       "answer": {"type": "string"}, "quote_en": {"type": "string"}},
                       "required": ["topic", "asker", "question", "answer", "quote_en"], "additionalProperties": False}},
                   "surprise": {"type": "string"}, "implication": {"type": "string"}},
    "required": ["headline", "tone", "qas", "surprise", "implication"], "additionalProperties": False,
}


def _statement_brief(d: date) -> str:
    ai = _load(DIFF_STORE, {}).get(d.isoformat())
    if not ai:
        return "(성명서 요약 없음)"
    return "\n".join([f"{ai['headline']} ({ai['tone']})", ai.get("decision", "")] +
                     [f"- {p['what']} {p['meaning']}" for p in ai.get("points", [])])


def _opening_brief(ai: dict | None) -> str:
    if not ai:
        return "(개회 발언 요약 없음)"
    return "\n".join([ai["headline"]] + [f"- {p}" for p in ai["points"]] + ([ai["projections"]] if ai["projections"] else []))


def _cleaner(src: str):
    from data.release_insight import drop_sentences, unknown_numbers

    def clean(t: str) -> str:
        bad = unknown_numbers(t, src)
        return drop_sentences(t, bad) if bad else t
    return clean


def summarize_opening(d: date, opening: str) -> dict:
    from summarize import run_claude
    hints = number_hints(opening)
    src = (f"[이미 보낸 성명서 요약]\n{_statement_brief(d)}\n\n[의장 개회 발언 · {d}]\n{opening}"
           + (f"\n\n{hints}" if hints else ""))
    data, meta = run_claude(OPEN_SYSTEM, OPEN_SCHEMA, src, "아래 개회 발언을 규칙에 따라 정리해 JSON으로만 답하라.")
    clean = _cleaner(src)
    data["points"] = [x for x in (clean(p) for p in data["points"]) if x]
    data["projections"], data["implication"] = clean(data["projections"]), clean(data["implication"])
    data["quotes"] = [q for q in data["quotes"] if quote_ok(q["en"], opening)]
    return {**data, "meta": meta, "generated_at": datetime.now().isoformat(timespec="seconds")}


def summarize_qa(d: date, qa: list[tuple], opening_ai: dict | None) -> dict:
    from summarize import run_claude
    body = "\n".join(f"{n}: {t}" for n, t in qa)
    chair = " ".join(t for n, t in qa if is_chair(n))
    hints = number_hints(body)
    src = (f"[이미 보낸 개회 발언 요약]\n{_opening_brief(opening_ai)}\n\n[질의응답 녹취록 · {d}]\n{body}"
           + (f"\n\n{hints}" if hints else ""))
    data, meta = run_claude(QA_SYSTEM, QA_SCHEMA, src, "아래 질의응답을 규칙에 따라 정리해 JSON으로만 답하라.")
    clean = _cleaner(src)
    for x in data["qas"]:
        x["question"], x["answer"] = clean(x["question"]), clean(x["answer"])
        if x["quote_en"] and not quote_ok(x["quote_en"], chair):
            x["quote_en"] = ""
    data["qas"] = [x for x in data["qas"] if x["answer"]]
    data["surprise"], data["implication"] = clean(data["surprise"]), clean(data["implication"])
    return {**data, "meta": meta, "generated_at": datetime.now().isoformat(timespec="seconds")}


# ── 텔레그램 ─────────────────────────────────────────────
def opening_telegram(d: date, ai: dict) -> str:
    lines = [f"🎙️ FOMC 기자회견 · 의장 개회 발언 ({d:%m/%d}) · {ai['tone']}", ai["headline"], ""]
    lines += ["📌 성명서 밖 핵심"] + [f"• {p}" for p in ai["points"]]
    if ai.get("projections"):
        lines += ["", f"📊 점도표·전망: {ai['projections']}"]
    if ai["quotes"]:
        q = ai["quotes"][0]
        lines += ["", f"💬 {q['ko']}", f"   “{q['en']}”"]
    if ai.get("implication"):
        lines += ["", f"📈 함의: {ai['implication']}"]
    return "\n".join(lines) + f"\n🔗 {pdf_url(d)}"


def qa_telegram(d: date, ai: dict) -> str:
    lines = [f"🎙️ FOMC 기자회견 · 질의응답 ({d:%m/%d}) · {ai['tone']}", ai["headline"]]
    for x in ai["qas"]:
        lines += ["", f"❓ {x['topic']}" + (f" ({x['asker']})" if x["asker"] else ""),
                  f"Q. {x['question']}", f"A. {x['answer']}"]
        if x["quote_en"]:
            lines.append(f"   “{x['quote_en']}”")
    if ai.get("surprise"):
        lines += ["", f"⚡ 새 신호: {ai['surprise']}"]
    if ai.get("implication"):
        lines.append(f"📈 함의: {ai['implication']}")
    return "\n".join(lines) + f"\n🔗 {pdf_url(d)}"


# ── 실행 ─────────────────────────────────────────────────
def _save(store: dict) -> None:
    STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1))


def _stage(store, rec, key, make, text_of, d, send, channel, log, label) -> bool:
    """한 단계(opening/qa) 요약 → 저장 → 전송. 실패는 세며 MAX_FAILS번이면 포기."""
    fails = rec.setdefault("fails", {})
    if rec.get(key) or fails.get(key, 0) >= MAX_FAILS:
        return False
    try:
        ai = make()
    except Exception as e:
        fails[key] = fails.get(key, 0) + 1
        _save(store)
        if log:
            log.warning(f"[FOMC 기자회견] {d} {label} 요약 실패 ({fails[key]}회): {e}")
        return False
    rec[key] = ai
    _save(store)
    if log:
        log.info(f"[FOMC 기자회견] {d} {label} · {ai['tone']} · {ai['headline']}")
    text = text_of(d, ai)
    if send:
        send(text)
    if channel:
        channel(text)
    return True


def check(meetings: list[date], send=None, log=None, now: datetime | None = None, channel=None,
          stages: tuple = ("opening", "qa"), fetch=None) -> dict | None:
    """가장 최근 회의의 녹취록 PDF를 보고, 새로 생긴 단계(개회 발언 → 질의응답)를 요약해 보낸다."""
    now = (now or datetime.now(KST)).astimezone(NY)
    done = released_meetings(meetings, now)
    if not done:
        return None
    d = done[-1]
    start = datetime(d.year, d.month, d.day, *START_AFTER, tzinfo=NY)
    if not (start <= now <= start + timedelta(days=WATCH_DAYS)):
        return None
    store = _load(STORE, {})
    rec = store.setdefault(d.isoformat(), {})
    if rec.get("opening") and rec.get("qa"):
        return None
    fetch = fetch or (lambda url: requests.get(url, headers=_H, timeout=30))
    r = fetch(pdf_url(d))
    if r.status_code == 404:
        return None
    r.raise_for_status()
    lm = r.headers.get("Last-Modified", "")
    pending = [k for k in stages if not rec.get(k) and rec.get("fails", {}).get(k, 0) < MAX_FAILS]
    if lm and lm == rec.get("lm") and not pending:
        return None
    doc = parse(pdf_text(r.content))
    opening, qa = split_turns(doc["turns"])
    seen = rec.setdefault("seen", {})
    if doc["status"] and doc["status"] not in seen:  # 예비본·최종본을 처음 본 시각 (올라오는 시각 파악용)
        seen[doc["status"]] = now.astimezone(KST).isoformat(timespec="minutes")
        if log:
            log.info(f"[FOMC 기자회견] {d} 녹취록 {doc['status']} 처음 확인 (PDF 수정 시각 {lm})")
    rec.update(status=doc["status"], lm=lm)
    _save(store)
    if "opening" in stages and opening:
        _stage(store, rec, "opening", lambda: summarize_opening(d, opening), opening_telegram, d, send, channel, log,
               "개회 발언")
    if "qa" in stages and has_qa(qa):
        _stage(store, rec, "qa", lambda: summarize_qa(d, qa, rec.get("opening")), qa_telegram, d, send, channel, log,
               "질의응답")
    return rec
