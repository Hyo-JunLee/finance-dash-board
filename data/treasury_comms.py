"""🇺🇸 베센트 재무장관 공식 발언·성명·증언·통화 요약 → AI가 시장 관련 여부·분야를 판정해 관련 있는 것만 텔레그램.

- 목록: 재무부 보도자료 검색 JSON (/news-data/press-releases/search/{연도}.json) — 2026-12-09 확인
  · 분류(subcategory): statements-remarks(발언·성명) · readouts(통화·회담 요약) · testimonies(의회 증언)
  · 제목에 'Bessent'가 있는 것만 (제재 발표·차관 발언·홍보 글 제외)
- 본문: 보도자료 페이지의 'field--name-field-news-body' 이후 <p> 문단 ('###'에서 끝)
- 방송 인터뷰·SNS 발언은 재무부 홈페이지에 안 올라와 잡히지 않음 (공식 발언만)
- alerts.py가 10분마다 check() 호출. 처음 실행 때는 기존 글을 '본 것'으로만 표시 (지난 글 몰아 보내기 방지)
"""
import html
import json
import re
from datetime import datetime, timedelta

import requests

import config

BASE = "https://home.treasury.gov"
STORE = config.CACHE_DIR / "treasury_comms.json"
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36",
      "Accept": "application/json,text/html,*/*", "Accept-Language": "en-US,en;q=0.9"}
KINDS = {"statements-remarks", "readouts", "testimonies"}
AREAS = ["금리·국채", "국채 발행·재정", "달러·환율", "연준", "관세·무역", "제재·유가", "경기·성장", "기타"]


def _get(url: str) -> str:
    """재무부 사이트는 가끔 응답 없이 멈춤 (2026-12-09 한 번 20초 시간 초과, 바로 다시 하면 1~3초) → 한 번 더."""
    for attempt in (1, 2):
        try:
            r = requests.get(url, headers=_H, timeout=20)
            r.raise_for_status()
            return r.content.decode("utf-8", errors="replace")
        except requests.Timeout:
            if attempt == 2:
                raise


def kind_ko(item: dict) -> str:
    sub, title = item.get("sub", ""), item.get("title", "").lower()
    if sub == "readouts":
        return "통화·회담 요약"
    if sub == "testimonies":
        return "의회 증언"
    return "성명" if title.startswith("statement") else "발언"


def parse_list(j: dict) -> list[dict]:
    """검색 JSON → 베센트 관련 [{title, link, time, sub}] (최신순)."""
    out = []
    for it in j.get("items", []):
        sub = (it.get("subcategory") or {}).get("slug", "")
        if sub in KINDS and "bessent" in it.get("title", "").lower():
            out.append({"title": html.unescape(it["title"]).strip(), "link": BASE + it["url"],
                        "time": it.get("datetime") or it.get("date"), "sub": sub})
    return out


def recent(days: int = 3, now: datetime | None = None) -> list[dict]:
    now = now or datetime.now()
    items = []
    for y in sorted({now.year, (now - timedelta(days=days)).year}):
        try:
            items += parse_list(json.loads(_get(f"{BASE}/news-data/press-releases/search/{y}.json")))
        except Exception:
            pass
    cut = (now - timedelta(days=days)).date().isoformat()
    return sorted([i for i in items if i["time"][:10] >= cut], key=lambda i: i["time"])


def body_text(page: str, limit: int = 30000) -> str:
    i = page.find("field--name-field-news-body")
    body = page[i:] if i >= 0 else page
    paras = []
    for p in re.findall(r"<p[^>]*>(.*?)</p>", body, re.S):
        t = html.unescape(re.sub(r"\s+", " ", re.sub(r"<.*?>", " ", p))).replace("\xa0", " ").strip()
        if t == "###":
            break
        if t:
            paras.append(t)
    return "\n\n".join(paras)[:limit]


SYSTEM = """너는 미국 재무부와 채권·외환시장을 담당하는 이코노미스트다. 베센트 재무장관의 공식 발언·성명·증언·통화 요약을 읽고
시장(금리·달러·주식·유가) 관점에서 투자자에게 쉽고 짧게 정리한다.

규칙
- 한국어 개조식. 모든 문장은 "~음.", "~함.", "~임.", "~됨." 처럼 명사형으로 끝낸다. 경어체 금지.
- "~할 필요가 있음", "~에 주목할 필요가 있음" 같은 정해진 마무리 문장을 쓰지 않는다.
- 원문에 있는 내용만 쓴다. 숫자는 원문 숫자만. 장관의 견해·발표로 전달하고 단정하지 않는다.
- market_relevant: 금리·국채 발행·재정 적자·달러·환율·연준·관세·제재(특히 원유 공급에 영향)·경기 전망 중 하나라도
  시장에 의미 있는 내용이 있으면 true. 의례적 인사·홍보·교육·인사(人事) 축하·일반 외교 수사뿐이면 false.
  예: 일본 재무상과 엔화·외환시장 논의 → true. 지역 행사 축사 → false.
- areas: 관련 분야만 (market_relevant=false면 빈 목록).
- summary: 1~3개, 각 1문장 — 무엇을 말했고 무엇을 발표했는지 구체적으로.
- implication: 시장 함의 1문장 (market_relevant=false면 빈 문자열). 어느 자산에 어떤 방향 압력인지, 단정 금지.
- quote: 가장 시장에 중요한 원문 문장 1개를 en에 글자 그대로, 한국어 뜻을 ko에 (통화 요약처럼 장관의 직접 발언이 없으면 둘 다 빈 문자열).

- points: 텔레그램용 요점 2~8개 (market_relevant=false면 빈 목록, 짧은 성명은 2~3개로 충분). 원문 흐름 순서대로, 각 항목 1~2문장.
  장관의 말을 전하는 간접화법으로 "~라고 함", "~고 봄", "~고 강조함", "~라고 밝힘"처럼 끝내고 마침표는 찍지 않는다.
  통화·회담 요약(readout)은 재무부가 쓴 요약이므로 "~을 논의했다고 밝힘", "~에 합의했다고 함"처럼 쓴다.
  인상적인 표현은 한국어로 옮겨 큰따옴표로 인용한다 (예: 이란은 "바다 위에 떠 있는 원유가 없다"고 함).
  근거·수치·대상(국가·품목)을 구체적으로 담고, 함의·평가는 넣지 않는다.

항목
- headline: 한 줄 요약 (예: "베센트, 일본 재무상과 엔화 흐름 논의")
- market_relevant, areas, summary, implication, quote, points"""
SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "market_relevant": {"type": "boolean"},
        "areas": {"type": "array", "items": {"type": "string", "enum": AREAS}},
        "summary": {"type": "array", "items": {"type": "string"}},
        "implication": {"type": "string"},
        "quote": {"type": "object", "properties": {"en": {"type": "string"}, "ko": {"type": "string"}},
                  "required": ["en", "ko"], "additionalProperties": False},
        "points": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "market_relevant", "areas", "summary", "implication", "quote", "points"],
    "additionalProperties": False,
}


def analyze(item: dict, text: str | None = None) -> dict:
    from data.fed_comms import quote_ok
    from data.release_insight import drop_sentences, unknown_numbers
    from summarize import run_claude
    text = text if text is not None else body_text(_get(item["link"]))
    if not text:
        raise RuntimeError("본문 없음")
    src = f"종류: {kind_ko(item)} · 제목: {item['title']} · 날짜: {item['time'][:10]}\n\n{text}"
    data, meta = run_claude(SYSTEM, SCHEMA, src, "아래 글을 규칙에 따라 정리해 JSON으로만 답하라.")

    def clean(t: str) -> str:
        bad = unknown_numbers(t, src)
        return drop_sentences(t, bad) if bad else t
    data["summary"] = [x for x in (clean(t) for t in data["summary"]) if x]
    data["implication"] = clean(data["implication"])
    # 요점은 2문장을 묶어 써서 한 문장만 빼면 주어가 사라짐 → 원문에 없는 숫자가 있으면 항목째 뺌
    data["points"] = [t.strip().removeprefix("- ").rstrip(".") for t in data.get("points", [])
                      if t.strip() and not unknown_numbers(t, src)][:8]
    # 통화·회담 요약은 재무부가 쓴 요약문이라 장관 발언 인용이 아님 · 원문과 안 맞는 인용도 버림
    if item.get("sub") == "readouts" or (data["quote"]["en"] and not quote_ok(data["quote"]["en"], text)):
        data["quote"] = {"en": "", "ko": ""}
    return {**item, **data, "kind": kind_ko(item), "meta": meta,
            "generated_at": datetime.now().isoformat(timespec="seconds")}


def telegram_text(s: dict) -> str:
    """■ 베센트 재무장관 발언 · 분야 (한 줄 띄우고) '- 요점' 목록 + 원문 링크. 요점이 없는 예전 기록은 요약으로."""
    areas = f" · {', '.join(s['areas'])}" if s.get("areas") else ""
    points = s.get("points") or [x.rstrip(".") for x in s.get("summary") or []] or [s["headline"]]
    return (f"<b>■ 베센트 재무장관 {html.escape(s['kind'], False)}{html.escape(areas, False)}</b>\n\n"
            + "\n".join(f"- {html.escape(x, False)}" for x in points) + f"\n\n🔗 {html.escape(s['link'], False)}")


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def check(send=None, log=None, channel=None, max_new: int = 2) -> list[dict]:
    """새 베센트 글을 최대 max_new개 분석·저장하고, 시장 관련인 것만 보낸다."""
    store = _load()
    items = recent()
    seen = set(store.get("seen", []))
    if "seen" not in store:  # 처음 실행: 기존 글은 보내지 않고 표시만
        store = {"seen": [i["link"] for i in items], "done": []}
        STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1))
        return []
    done = []
    for item in [i for i in items if i["link"] not in seen][:max_new]:
        try:
            s = analyze(item)
        except Exception as e:
            fails = store.setdefault("fails", {})
            fails[item["link"]] = fails.get(item["link"], 0) + 1
            if fails[item["link"]] >= 3:  # 세 번 실패하면 더 시도하지 않음 (10분마다 토큰 낭비 방지)
                store["seen"] = (store["seen"] + [item["link"]])[-300:]
            STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1))
            if log:
                log.warning(f"[재무장관] {item['title'][:50]} 분석 실패 ({fails[item['link']]}회): {e}")
            continue
        store["seen"] = (store["seen"] + [item["link"]])[-300:]
        store["done"] = (store.get("done", []) + [s])[-100:]
        STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1))
        done.append(s)
        if log:
            log.info(f"[재무장관] {s['kind']} · 시장 관련 {s['market_relevant']} · {s['headline']}")
        if s["market_relevant"]:
            if send:
                send(telegram_text(s))
            if channel:
                channel(telegram_text(s))
    return done
