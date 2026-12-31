"""📜 FOMC 의사록 요약 (연준 공식, alerts.py가 10분마다).

- 회의 3주 뒤 14:00 ET(한국 새벽 3~4시)에 공개. 연준 통화정책 보도자료 피드(press_monetary.xml)에서
  'Minutes of the Federal Open Market Committee' 새 글을 찾고, 보도자료 페이지에서 의사록 주소(fomcminutesYYYYMMDD.htm)를 얻는다
- 본문(참석자 명단 앞까지)을 AI가 정리: 정책 판단·다음 행보 논의(위원 분포 표현 그대로), 물가·고용·성장 위험,
  대차대조표·금융 여건, 성명서·기자회견과 달랐던 점. 인용문은 원문에 글자 그대로 있는지, 숫자는 원문에 있는지 코드가 확인
- 맥이 잠들어 늦게 깨도 보낸다 (공개 후 FRESH_DAYS 안이면). 처음 켰을 때 옛 의사록을 한꺼번에 보내지 않게 이 기간만 본다
저장: .cache/fomc_minutes.json {결정일(YYYY-MM-DD): {title, url, published, ai | fails}}
"""
import html
import json
import re
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime

import config
from data.fed_comms import BASE, KST, _article, _get, _load, number_hints, quote_ok

FEED = f"{BASE}/feeds/press_monetary.xml"
STORE = config.CACHE_DIR / "fomc_minutes.json"
FRESH_DAYS = 7
MAX_FAILS = 3
TITLE = "Minutes of the Federal Open Market Committee"


# ── 찾기 ─────────────────────────────────────────────────
def parse_feed(xml: str) -> list[dict]:
    """피드에서 의사록 글만: [{title, release, published(UTC datetime)}]."""
    out = []
    for item in re.findall(r"<item>(.*?)</item>", xml, re.S):
        title = re.search(r"<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>", item, re.S)
        link = re.search(r"<link>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</link>", item, re.S)
        pub = re.search(r"<pubDate>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</pubDate>", item, re.S)
        if not (title and link and pub) or not title.group(1).strip().startswith(TITLE):
            continue
        out.append({"title": title.group(1).strip(), "release": link.group(1).strip(),
                    "published": parsedate_to_datetime(pub.group(1).strip())})
    return out


def minutes_url(release_page: str) -> str | None:
    m = re.search(r'href="(/monetarypolicy/fomcminutes(\d{8})\.htm)"', release_page)
    return BASE + m.group(1) if m else None


def meeting_day(url: str) -> date:
    """의사록 주소의 날짜 = 회의 마지막 날(결정일)."""
    return datetime.strptime(re.search(r"fomcminutes(\d{8})", url).group(1), "%Y%m%d").date()


def body(page: str) -> str:
    """본문 문단 (참석자 명단 'Attendance' 앞까지)."""
    out = []
    for p in _article(page):
        if p.startswith("Attendance"):
            break
        out.append(p)
    return "\n".join(out)


def meeting_label(title: str) -> str:
    """'Minutes of the Federal Open Market Committee, December 8-9, 2026' → '12/8~9 회의'."""
    m = re.search(r",\s*([A-Z][a-z]+) (\d{1,2})[–-](?:([A-Z][a-z]+) )?(\d{1,2}), (\d{4})", title)
    if not m:
        return "회의"
    mon1, d1, mon2, d2, y = m.groups()
    a = datetime.strptime(f"{mon1} {d1} {y}", "%B %d %Y")
    b = datetime.strptime(f"{mon2 or mon1} {d2} {y}", "%B %d %Y")
    return f"{a:%-m/%-d}~{b:%-d} 회의" if a.month == b.month else f"{a:%-m/%-d}~{b:%-m/%-d} 회의"


# ── AI 요약 ──────────────────────────────────────────────
SYSTEM = """너는 미국 연준을 담당하는 채권 이코노미스트다. 공개된 FOMC 의사록을 읽고 투자자에게 핵심을 정리한다.
의사록은 회의 3주 뒤에 나오므로 결정 자체보다 위원들 사이의 논의(다음 행보에 대한 생각, 위험 평가, 의견이 갈린 지점)가 중요하다.

규칙
- 한국어 개조식 문체. 모든 문장은 "~음.", "~함.", "~임.", "~됨." 처럼 명사형으로 끝낸다. 경어체(~습니다, ~요) 금지.
- "~할 필요가 있음", "~에 주목할 필요가 있음" 같은 정해진 마무리 문장을 쓰지 않는다.
- 의사록에 있는 내용만 쓴다. 숫자는 원문 숫자만. 입력에 없는 시장 반응·다른 지표를 만들지 않는다.
- 위원 분포 표현은 원문 그대로 옮긴다: all/almost all(거의 모든), most(대부분), many(많은), several(몇몇), some(일부),
  a few(소수), a couple(두어 명). 예: "몇몇(several) 참석자는 추가 인상이 적절할 수 있다고 봄."
- 'participants'(참석자 전원, 투표권 없는 총재 포함)와 'members'(투표권자)를 구분한다.
- 전문 용어는 풀어서 쓴다. 인용(quote en)은 의사록 원문 문장을 글자 그대로(한 글자도 바꾸지 말고) 짧게(5~30단어) 옮긴다.

항목
- headline: 한 줄 요약 (예: "의사록: 다수 위원 추가 인상 여지 열어 둠, 몇몇은 동결 선호")
- tone: 결정 당시 성명서·기자회견 대비 의사록의 결 (매파적 / 다소 매파적 / 중립 / 다소 비둘기파적 / 비둘기파적)
- policy: 이번 결정과 앞으로의 금리 경로에 대한 논의 1~2문장 (위원 분포 표현 포함)
- points: 3~5개, 중요한 순. 각 1~2문장 — 물가·고용·성장 위험 평가, 의견이 갈린 지점, 대차대조표·금융 여건 등
- quotes: 핵심 근거 문장 1~2개 {en: 원문 그대로, ko: 뜻(명사형 종결)}
- implication: 다음 회의·2년물(정책 기대)에 주는 함의 1~2문장"""
_TONE = {"type": "string", "enum": ["매파적", "다소 매파적", "중립", "다소 비둘기파적", "비둘기파적"]}
SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"}, "tone": _TONE, "policy": {"type": "string"},
        "points": {"type": "array", "items": {"type": "string"}},
        "quotes": {"type": "array", "items": {"type": "object", "properties": {
            "en": {"type": "string"}, "ko": {"type": "string"}}, "required": ["en", "ko"], "additionalProperties": False}},
        "implication": {"type": "string"},
    },
    "required": ["headline", "tone", "policy", "points", "quotes", "implication"], "additionalProperties": False,
}


def summarize(label: str, text: str) -> dict:
    from data.fomc_presconf import _cleaner
    from summarize import run_claude
    hints = number_hints(text)
    src = f"[FOMC 의사록 · {label}]\n{text}" + (f"\n\n{hints}" if hints else "")
    data, meta = run_claude(SYSTEM, SCHEMA, src, "아래 의사록을 규칙에 따라 정리해 JSON으로만 답하라.")
    clean = _cleaner(src)
    data["points"] = [x for x in (clean(p) for p in data["points"]) if x]
    data["policy"], data["implication"] = clean(data["policy"]), clean(data["implication"])
    data["quotes"] = [q for q in data["quotes"] if quote_ok(q["en"], text)]
    return {**data, "meta": meta, "generated_at": datetime.now().isoformat(timespec="seconds")}


# ── 텔레그램 ─────────────────────────────────────────────
def telegram_text(rec: dict) -> str:
    """다른 알림(밤사이 정리 등)과 같은 형식: 굵은 제목 → 굵은 한 줄 요약 → 굵은 '■ 섹션'별 내용 (이모티콘 없음)."""
    e = lambda x: html.escape(x, False)  # noqa: E731
    ai = rec["ai"]
    parts = [f"<b>FOMC 의사록 ({meeting_label(rec['title'])}) · {e(ai['tone'])}</b>", "", f"<b>{e(ai['headline'])}</b>"]
    if ai.get("policy"):
        parts += ["", "<b>■ 금리 논의</b>", e(ai["policy"])]
    if ai["points"]:
        parts += ["", "<b>■ 핵심</b>"] + [f"- {e(p)}" for p in ai["points"]]
    if ai["quotes"]:
        q = ai["quotes"][0]
        parts += ["", "<b>■ 원문 인용</b>", e(q["ko"]), f"“{e(q['en'])}”"]
    if ai.get("implication"):
        parts += ["", "<b>■ 함의</b>", e(ai["implication"])]
    return "\n".join(parts)


def _save(store: dict) -> None:
    STORE.write_text(json.dumps(store, ensure_ascii=False, indent=1, default=str))


def check(send=None, log=None, channel=None, now: datetime | None = None, get=None) -> dict | None:
    """피드의 최근(FRESH_DAYS 안) 의사록 중 아직 요약 안 한 것을 요약 → 저장 → 개인 채팅(대시보드 링크)·채널(원문 링크)."""
    get = get or _get
    now = now or datetime.now(KST)
    store = _load(STORE, {})
    for item in parse_feed(get(FEED)):
        if now - item["published"] > timedelta(days=FRESH_DAYS):
            continue
        url = minutes_url(get(item["release"]))
        if not url:
            continue
        key = meeting_day(url).isoformat()
        rec = store.setdefault(key, {"title": item["title"], "url": url,
                                     "published": item["published"].astimezone(KST).isoformat(timespec="minutes")})
        if rec.get("ai") or rec.get("fails", 0) >= MAX_FAILS:
            continue
        try:
            rec["ai"] = summarize(meeting_label(item["title"]), body(get(url)))
        except Exception as e:
            rec["fails"] = rec.get("fails", 0) + 1
            _save(store)
            if log:
                log.warning(f"[FOMC 의사록] {key} 요약 실패 ({rec['fails']}회): {e}")
            continue
        _save(store)
        if log:
            log.info(f"[FOMC 의사록] {key} · {rec['ai']['tone']} · {rec['ai']['headline']}")
        text = telegram_text(rec)
        if send:
            send(text + (f"\n\n대시보드: {html.escape(config.DASHBOARD_URL)}" if config.DASHBOARD_URL else ""))
        if channel:  # 내 채널: 대시보드 주소(사설) 대신 연준 원문 링크
            channel(text + f"\n\n원문: {html.escape(url)}")
        return rec
    return None
