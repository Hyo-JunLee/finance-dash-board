"""AI 요약 (Claude Code 헤드리스 실행) — 하루 2회 08:30·16:00 (기업 뉴스는 08:30만), scripts/install_summarizer.sh
  · 오늘의 이슈(뉴스)만 12:00·22:00에 한 번 더 — 직전 요약 이후 새 기사가 NEWS_MIN_NEW건 이상일 때만 (적으면 건너뜀)

1) 텔레그램 리서치 6개 채널 최근 24시간 글 → 채권·매크로 논점 3~5개
2) 뉴스 헤드라인 최근 12시간 → 국내·해외 이슈 각 4~5개 (기사 수로 화제성 표시)
3) 바이사이드 관점 5개 채널 최근 24시간 글 → '무엇이 일어났나'가 아니라 논지·시장 반영과의 차이·확인/반증 신호
4) 10년물 판단 (매일 아님: 주간 정기·이벤트 때 alerts.py → data/bond_view_schedule.py, 수동은 --insight) → 규칙 기반 분해를 근거로 받아 맥락까지 보고 쉬운 말로 판단 + 규칙과 일치 여부 기록
5) 미국 기업 뉴스 (아침 08:30 회차만) 삼성 글로벌 AI/SW + 하나 글로벌 기업분석 데일리 뉴스 → 기업·테마별 5~10개, 미국 티커
6) 밤사이 정리 (화~토 00:00 개장 직후 · 06:30 마감 후) 시장 숫자·대형주 등락·지표·해외 헤드라인 → 미국 증시·금리·매크로 3~4줄
   자동 회차는 개인 봇(출처 포함)·내 채널(출처 없음)로도 보냄 (수동: --overnight [--send])
   한화 아침 시황 원문이 올라오기 전(보통 08:05~08:50)·공휴일에 데일리 브리핑 아침 시황 카드를 채움

- API 키 대신 이 맥에 로그인된 Claude Code(`claude -p`)를 써서 별도 결제 없이 구독 사용 한도에서 처리
- 도구는 모두 끄고(--tools ""), MCP도 불러오지 않으며(--strict-mcp-config), 정해진 JSON 형식으로만 받는다
- 결과마다 근거 글·기사 id를 달게 하고, 실제로 넘겨준 목록에 없는 id는 버린다 (출처 지어내기 방지)
- 한쪽이 실패해도 다른 쪽은 진행하고, 실패한 쪽은 직전 요약 파일을 그대로 둔다
"""
import json
import logging
import re
import shutil
import subprocess
import sys
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path

warnings.filterwarnings("ignore")

import pandas as pd
import streamlit.runtime.caching.cache_data_api  # noqa: F401

# Streamlit 밖에서 캐시 함수를 쓸 때 나는 "No runtime found" 경고 숨김
logging.getLogger("streamlit.runtime.caching.cache_data_api").disabled = True

sys.path.insert(0, str(Path(__file__).parent))
import config
from data.news import get_news
from data.telegram import fetch_since

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("summarize")

MODEL = "sonnet"
COLLECTED = config.BASE_DIR / "collected"


ERROR_LOG = COLLECTED / "claude_errors.log"  # 실패 때 claude 출력 전문 (alerts.log엔 마지막 500자만 남음)


def _log_failure(instruction: str, attempt: int, r: subprocess.CompletedProcess) -> None:
    try:
        COLLECTED.mkdir(exist_ok=True)
        with ERROR_LOG.open("a", encoding="utf-8") as f:
            f.write(f"===== {datetime.now():%Y-%m-%d %H:%M:%S} · 시도 {attempt} · exit {r.returncode} · {instruction[:60]}\n"
                    f"--- stdout\n{r.stdout}\n--- stderr\n{r.stderr}\n\n")
    except Exception:
        pass


def _json_failure(r: subprocess.CompletedProcess) -> bool:
    """구조화 출력(JSON)이 깨져 실패한 경우 — 2026-12-04·05 10년물 판단, 12-03 바이사이드 요약에서 간헐적으로 발생."""
    if r.returncode != 0:
        return "valid JSON" in (r.stdout or "") + (r.stderr or "")
    try:
        out = json.loads(r.stdout)
    except ValueError:
        return True
    if out.get("is_error") or out.get("structured_output") is not None:
        return False
    try:
        json.loads(out.get("result") or "")
        return False
    except (ValueError, TypeError):
        return True


# 모든 AI 요약 공통 문체 지침 (run_claude가 각 시스템 프롬프트 끝에 붙임)
STYLE_RULES = """공통 문체 지침 (위 규칙과 함께 지킨다)
- 번역투 금지: "~에 있어서", "~함에 따라", "~적인 측면에서", "~을 통한", 이중 피동("~되어지다"), 겹조사("~에서의", "~으로의")를 쓰지 않는다.
  예: "금리 인상에 따라 달러가 오름" → "금리를 올려 달러가 오름" · "물가 측면에서 부담" → "물가에 부담" · "대화를 통한 해결" → "대화로 해결"
- 모호한 표현을 단독으로 쓰지 않는다: "다소", "상당히", "일부", "우려됨", "주목됨" 같은 말은 근거나 숫자와 함께만 쓴다.
  예: "물가 우려가 커짐" → "근원 CPI가 예상(0.2%)보다 높은 0.3%라 물가 우려가 커짐"
- 일상적 비유·의인화·구어체를 쓰지 않는다: "시장이 놀람·겁먹음·환호함", "불난 집", "찬물을 끼얹음", "~인 셈", "꽤", "확" 같은 표현 금지.
  단 금융에서 굳은 용어(시장이 반영함, 달러 강세, 인상 여지를 열어 둠, 매파·비둘기파, 위험 선호)는 그대로 쓴다.
- 한자를 섞지 않는다: "에너지發" → "에너지발", "對중국" → "대중국"."""


def run_claude(system: str, schema: dict, text: str, instruction: str) -> tuple[dict, dict]:
    """claude -p 헤드리스 실행. 반환: (JSON 결과, 실행 메타).
    JSON이 깨져 실패하면 곧바로 한 번 더 실행하고, 실패 출력 전문은 collected/claude_errors.log에 남긴다."""
    exe = shutil.which("claude") or "/opt/homebrew/bin/claude"
    cmd = [exe, "-p", instruction, "--model", MODEL, "--tools", "", "--strict-mcp-config",
           "--no-session-persistence", "--system-prompt", f"{system}\n\n{STYLE_RULES}",
           "--json-schema", json.dumps(schema, ensure_ascii=False), "--output-format", "json"]
    for attempt in (1, 2):
        r = subprocess.run(cmd, input=text, capture_output=True, text=True, timeout=600)
        bad_json = _json_failure(r)
        if r.returncode != 0 or bad_json:
            _log_failure(instruction, attempt, r)
        if not (bad_json and attempt == 1):
            break
        log.warning("claude 응답 JSON 오류 → 바로 한 번 더 실행")
    if r.returncode != 0:
        raise RuntimeError(f"claude 실행 실패 (exit {r.returncode}): {(r.stderr or r.stdout)[-500:]}")
    out = json.loads(r.stdout)
    if out.get("is_error"):
        _log_failure(instruction, attempt, r)
        raise RuntimeError(f"claude 오류: {str(out.get('result'))[:500]}")
    data = out.get("structured_output")
    if data is None:  # 구조화 출력 필드가 없으면 본문 텍스트에서 JSON을 읽는다
        data = json.loads(out["result"])
    head = str(data.get("headline", "")).strip() if isinstance(data, dict) else ""
    if isinstance(data, dict) and "headline" in data and (len(head) < 8 or "placeholder" in head.lower()):
        # 2026-12-03: JSON 오류 뒤 재시도에서 'placeholder'·빈 목록이 형식만 맞춰 와 직전 요약을 덮어씀 → 실패로 처리
        raise RuntimeError(f"claude 결과가 빈 껍데기 (headline={head!r}) — 직전 요약을 그대로 둡니다")
    return data, {k: out.get(k) for k in ("duration_ms", "num_turns", "total_cost_usd")}


def save(path: Path, history_name: str, payload: dict) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1))
    COLLECTED.mkdir(exist_ok=True)
    with (COLLECTED / history_name).open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")


# ── 1) 텔레그램 리서치 ───────────────────────────────
TG_WINDOW_HOURS = 24
TG_MAX_POST_CHARS = 1500  # 글 하나가 요약을 독차지하지 않도록
TG_SYSTEM = """너는 채권·매크로 리서치 에디터다. 증권사·리서치 텔레그램 채널의 최근 24시간 글을 읽고,
채권·매크로 투자자가 훑어볼 '논점 요약'을 한국어로 만든다.

규칙
- 비슷한 내용은 하나의 논점으로 묶어 3~5개 논점으로 정리한다. 중요한 순서대로.
- 각 논점 요약은 2~3문장. 수치(금리, bp, 성장률, 날짜)는 원문 그대로 보존한다.
- 의견은 작성 채널의 견해로 전달한다("~로 본다", "~를 지적"). 원인이나 전망을 단정하지 않는다.
- 글에 없는 사실을 덧붙이지 않는다. 광고·행사 안내·인사말은 무시한다.
- source_ids에는 그 논점의 근거가 된 글의 id(예: P3)만 넣는다. 없는 id를 만들지 않는다.
- rates_view는 그 논점이 금리에 주는 방향: 금리 상승 요인 / 금리 하락 요인 / 혼재 / 해당 없음.
- headline은 오늘 논점 전체를 한 문장으로.
- watch에는 글에서 언급된 앞으로의 일정·이벤트(지표 발표, 회의 등)를 짧게. 없으면 빈 목록.
  입력 첫 줄의 '오늘' 기준으로 이미 지난 일정은 넣지 않는다. 주간 일정표가 지난주 내용을 그대로 담고 있을 수 있으니
  (2026-12-14: 이미 끝난 FOMC·CPI가 '목요일'로 다시 올라옴) 날짜·요일이 맞지 않아 보이면 넣지 않는다."""
TG_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "themes": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "title": {"type": "string"}, "summary": {"type": "string"},
                "rates_view": {"type": "string", "enum": ["금리 상승 요인", "금리 하락 요인", "혼재", "해당 없음"]},
                "source_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["title", "summary", "rates_view", "source_ids"], "additionalProperties": False}},
        "watch": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "themes", "watch"], "additionalProperties": False,
}


def drop_stale_fomc(watch: list[str], today: date | None = None, meetings: list[date] | None = None) -> list[str]:
    """'앞으로 볼 것'에서 FOMC 항목은 실제로 곧(결정일이 어제~8일 뒤, 한국 발표는 다음 날 새벽) 회의가 있을 때만 남긴다.
    원문 주간 일정표가 지난주 FOMC를 그대로 담아 와도(2026-12-14) 걸러지게 하는 코드 확인 (AI 판단 아님)."""
    if not any("FOMC" in w.upper() for w in watch):
        return watch
    today = today or datetime.now().date()
    if meetings is None:
        try:
            from data.macro_regime import fomc_meetings
            meetings = fomc_meetings()
        except Exception:
            return watch  # 일정을 모르면 건드리지 않음
    soon = any(today - timedelta(days=1) <= d <= today + timedelta(days=8) for d in meetings)
    return watch if soon else [w for w in watch if "FOMC" not in w.upper()]


def summarize_telegram() -> None:
    since = pd.Timestamp.now() - pd.Timedelta(hours=TG_WINDOW_HOURS)
    posts = []
    errors = 0
    for handle in config.TELEGRAM_CHANNELS:
        try:
            posts += fetch_since(handle, since)
        except Exception as e:
            errors += 1
            log.warning(f"{handle} 글 수집 실패: {e}")
    if errors == len(config.TELEGRAM_CHANNELS):  # 네트워크 문제를 '새 글 없음'으로 덮어쓰지 않게
        raise RuntimeError("모든 채널 수집 실패 — 직전 요약을 그대로 둡니다")
    posts.sort(key=lambda p: p["time"])
    for i, p in enumerate(posts, 1):
        p["id"] = f"P{i}"
    log.info(f"[텔레그램] 최근 {TG_WINDOW_HOURS}시간 글 {len(posts)}개 ({len(config.TELEGRAM_CHANNELS)}개 채널)")

    meta, data = {}, {"headline": "최근 24시간 동안 새 글이 없습니다.", "themes": [], "watch": []}
    if posts:
        text = "\n\n---\n\n".join(
            f"[{p['id']}] {p['channel']}" + (f" (전달: {p['forwarded']})" if p.get("forwarded") else "")
            + f" | {p['time']:%m/%d %H:%M} KST\n" + (p["text"][:TG_MAX_POST_CHARS] if p["text"] else "[이미지만 있는 글]")
            for p in posts)
        now = datetime.now()
        text = f"오늘: {now:%Y-%m-%d}({'월화수목금토일'[now.weekday()]}) {now:%H:%M} KST\n\n" + text
        data, meta = run_claude(TG_SYSTEM, TG_SCHEMA, text, "아래 텔레그램 글들을 규칙에 따라 요약해 JSON으로만 답하라.")

    by_id = {p["id"]: p for p in posts}
    themes = []
    for t in data.get("themes", []):
        sources = [by_id[i] for i in dict.fromkeys(t.get("source_ids", [])) if i in by_id]  # 없는 id는 버림
        if sources:
            themes.append({"title": t["title"].strip(), "summary": t["summary"].strip(), "rates_view": t["rates_view"],
                           "sources": [{"channel": s["channel"], "time": s["time"].strftime("%Y-%m-%d %H:%M"),
                                        "link": s["link"]} for s in sources]})
    summary = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "window_hours": TG_WINDOW_HOURS,
        "post_count": len(posts),
        "channels": pd.Series([p["channel"] for p in posts]).value_counts().to_dict() if posts else {},
        "headline": data.get("headline", "").strip(), "themes": themes,
        "watch": drop_stale_fomc([w.strip() for w in data.get("watch", []) if w.strip()]), "model": MODEL, "meta": meta,
    }
    save(config.SUMMARY_FILE, "telegram_summaries.jsonl", summary)
    log.info(f"[텔레그램] 논점 {len(themes)}개 · {meta.get('duration_ms', 0) / 1000:.0f}초")


# ── 2) 뉴스 이슈 ─────────────────────────────────────
NEWS_WINDOW_HOURS = 12
NEWS_CATEGORIES = ["금리·연준", "경제지표", "증시", "기업·산업", "정책·정치", "환율·원자재", "기타"]
NEWS_SYSTEM = f"""너는 금융 뉴스 데스크 에디터다. 최근 {NEWS_WINDOW_HOURS}시간 국내·해외 금융 뉴스 헤드라인을 읽고,
투자자가 '지금 무슨 이슈가 있는지' 한눈에 알 수 있게 이슈별로 묶는다. 한국어로 쓴다.

규칙
- 같은 사건·주제를 다룬 기사들을 하나의 이슈로 묶는다.
- 국내 이슈 4~5개, 해외 이슈 4~5개를 고른다. 기사가 많이 몰린 이슈와 시장 영향이 큰 이슈를 우선한다.
  국내 기사가 훨씬 많더라도 해외 이슈를 따로 고른다. 지역은 기사의 출처가 아니라 사건이 일어난 곳 기준
  (예: 한국 언론이 다룬 엔비디아 실적·앤트로픽 나스닥 상장·미 연준은 해외, 국내 증시 반응은 국내).
- title은 15자 안팎의 짧은 이슈명. summary는 한 문장(60자 안팎), 기사에 있는 수치는 보존.
- 기사에 없는 사실이나 전망을 덧붙이지 않는다. 연예·스포츠·사건사고 등 금융과 무관한 기사는 무시한다.
- article_ids에는 그 이슈에 해당하는 기사의 id(예: N12)를 빠짐없이 모두 넣는다(기사 수가 화제성으로 쓰인다).
  없는 id를 만들지 않는다.
- category는 {", ".join(NEWS_CATEGORIES)} 중 하나."""
NEWS_SCHEMA = {
    "type": "object",
    "properties": {"issues": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "region": {"type": "string", "enum": ["국내", "해외"]},
            "title": {"type": "string"}, "summary": {"type": "string"},
            "category": {"type": "string", "enum": NEWS_CATEGORIES},
            "article_ids": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["region", "title", "summary", "category", "article_ids"], "additionalProperties": False}}},
    "required": ["issues"], "additionalProperties": False,
}


def new_since_last(news: pd.DataFrame) -> int | None:
    """직전 이슈 요약 이후 올라온 기사 수 (직전 요약이 없으면 None)."""
    try:
        prev = pd.Timestamp(json.loads(config.NEWS_SUMMARY_FILE.read_text())["generated_at"])
    except Exception:
        return None
    return int((news["time"] > prev).sum())


def summarize_news(min_new: int = 0) -> bool:
    """오늘의 이슈. min_new > 0이면 직전 요약 이후 새 기사가 그만큼 안 되면 AI를 부르지 않고 False."""
    news = get_news()
    news = news[news["time"] >= pd.Timestamp.now() - pd.Timedelta(hours=NEWS_WINDOW_HOURS)].sort_values("time")
    news = news.reset_index(drop=True)
    news["id"] = [f"N{i}" for i in range(1, len(news) + 1)]
    log.info(f"[뉴스] 최근 {NEWS_WINDOW_HOURS}시간 기사 {len(news)}건")
    if news.empty:
        raise RuntimeError("최근 기사 0건 (네트워크·피드 문제로 보임) — 직전 요약을 그대로 둡니다")
    if min_new:
        n = new_since_last(news)
        if n is not None and n < min_new:
            log.info(f"[뉴스] 직전 요약 이후 새 기사 {n}건 < {min_new}건 → 이번 회차 건너뜀")
            return False
    text = "\n".join(f"[{r.id}] ({r.source}·{r.category}) {r.title}" + (f" — {r.summary[:80]}" if r.summary else "")
                     for r in news.itertuples())
    data, meta = run_claude(NEWS_SYSTEM, NEWS_SCHEMA, text, "아래 헤드라인을 규칙에 따라 이슈별로 묶어 JSON으로만 답하라.")

    by_id = news.set_index("id")
    issues = []
    for it in data.get("issues", []):
        ids = [i for i in dict.fromkeys(it.get("article_ids", [])) if i in by_id.index]  # 없는 id는 버림
        if not ids:
            continue
        arts = by_id.loc[ids].sort_values("time", ascending=False)
        # 대표 기사 후보: 잡기사([포토]·[표]·종목 추천 등)는 뒤로, 화면에서 잡기사를 빼고 3개를 채울 수 있게 6개까지 저장
        from data.news_rank import is_junk
        arts = arts.assign(_junk=arts["title"].map(is_junk)).sort_values("_junk", kind="stable")
        issues.append({
            "region": it["region"], "title": it["title"].strip(), "summary": it["summary"].strip(),
            "category": it["category"], "count": len(ids),
            "articles": [{"title": a.title, "source": a.source, "time": a.time.strftime("%Y-%m-%d %H:%M"),
                          "link": a.link} for a in arts.head(6).itertuples()],
        })
    issues.sort(key=lambda x: x["count"], reverse=True)
    payload = {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "window_hours": NEWS_WINDOW_HOURS,
               "article_count": len(news), "issues": issues, "model": MODEL, "meta": meta}
    save(config.NEWS_SUMMARY_FILE, "news_summaries.jsonl", payload)
    log.info(f"[뉴스] 이슈 {len(issues)}개 (국내 {sum(i['region'] == '국내' for i in issues)}, "
             f"해외 {sum(i['region'] == '해외' for i in issues)}) · {meta.get('duration_ms', 0) / 1000:.0f}초")
    return True


# ── 3) 바이사이드 관점 ───────────────────────────────
BS_WINDOW_HOURS = 24
BS_HORIZONS = ["단기 (이벤트·수주)", "중기 (수개월)", "장기 (구조적·1년+)", "불명"]
BS_SYSTEM = """너는 바이사이드 운용역의 리서치 어시스턴트다. 매크로·시장 텔레그램 채널의 최근 24시간 글에서
'시장이 왜 움직였나'라는 사후 설명이 아니라, 앞으로의 판단에 쓸 수 있는 '관점(view)'만 골라 한국어로 정리한다.

관점으로 볼 글
- 시장 가격(금리 선물·OIS·밸류에이션·컨센서스)에 무엇이 반영돼 있고, 작성자가 어디가 다르다고 보는지
- 여러 뉴스 중 무엇이 더 중요한지 우선순위를 매기는 판단 (예: "A보다 B가 더 의미 있다")
- 자금 흐름·포지셔닝·수급이 말해 주는 것
- 국면(레짐) 가설과 그 근거
단순 뉴스 전달, 실시간 중계, 인사·광고, 판단 없는 지정학 소식은 관점으로 만들지 않는다.
같은 논지를 다룬 글은 하나로 묶고, 중요하고 구체적인 순서로 3~6개.

필드
- title: 관점을 한 구절로 (예: "AI 수요가 대중 수출 공백을 상쇄").
- thesis: 작성자의 논지 1~2문장. 작성자 견해로 전달("~로 본다"). 수치는 원문 그대로.
- vs_market: 시장에 이미 반영된 것과 이 관점이 다른 지점. 글에 언급이 없으면 빈 문자열.
- evidence: 글에 나온 근거 데이터·사실 1~3개. 글에 없는 것은 넣지 않는다.
- confirm / refute: 앞으로 이 관점이 맞는지 확인할 신호와 틀렸음을 보여줄 신호 각 1~2개.
  관찰 가능한 지표·이벤트로 구체적으로 쓴다(예: "12월 FOMC 점도표 상향", "외국인 반도체 순매수 전환").
- signals_inferred: confirm/refute를 글이 직접 말하지 않아 네가 논지에서 끌어냈으면 true.
- horizon: 관점의 시간축.
- assets: 영향받는 자산 1~4개를 짧게 (예: "미 2년물", "KOSPI 반도체", "엔화").
- source_ids: 근거 글 id(예: P3)만. 없는 id를 만들지 않는다.
- headline: 오늘 관점들을 꿰는 한 문장. 관점이 없으면 그렇다고 쓴다."""
BS_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "views": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "title": {"type": "string"}, "thesis": {"type": "string"}, "vs_market": {"type": "string"},
                "evidence": {"type": "array", "items": {"type": "string"}},
                "confirm": {"type": "array", "items": {"type": "string"}},
                "refute": {"type": "array", "items": {"type": "string"}},
                "signals_inferred": {"type": "boolean"},
                "horizon": {"type": "string", "enum": BS_HORIZONS},
                "assets": {"type": "array", "items": {"type": "string"}},
                "source_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["title", "thesis", "vs_market", "evidence", "confirm", "refute", "signals_inferred",
                         "horizon", "assets", "source_ids"], "additionalProperties": False}},
    },
    "required": ["headline", "views"], "additionalProperties": False,
}


def summarize_buyside() -> None:
    since = pd.Timestamp.now() - pd.Timedelta(hours=BS_WINDOW_HOURS)
    posts = []
    errors = 0
    for handle in config.BUYSIDE_CHANNELS:
        try:
            posts += fetch_since(handle, since)
        except Exception as e:
            errors += 1
            log.warning(f"{handle} 글 수집 실패: {e}")
    if errors == len(config.BUYSIDE_CHANNELS):  # 네트워크 문제를 '새 글 없음'으로 덮어쓰지 않게
        raise RuntimeError("모든 채널 수집 실패 — 직전 요약을 그대로 둡니다")
    posts = [p for p in posts if p["text"]]  # 이미지만 있는 글은 논지를 읽을 수 없음
    posts.sort(key=lambda p: p["time"])
    for i, p in enumerate(posts, 1):
        p["id"] = f"P{i}"
    log.info(f"[바이사이드] 최근 {BS_WINDOW_HOURS}시간 글 {len(posts)}개 ({len(config.BUYSIDE_CHANNELS)}개 채널)")

    meta, data = {}, {"headline": "최근 24시간 동안 새 글이 없습니다.", "views": []}
    if posts:
        text = "\n\n---\n\n".join(
            f"[{p['id']}] {p['channel']}" + (f" (전달: {p['forwarded']})" if p.get("forwarded") else "")
            + f" | {p['time']:%m/%d %H:%M} KST\n" + p["text"][:TG_MAX_POST_CHARS] for p in posts)
        data, meta = run_claude(BS_SYSTEM, BS_SCHEMA, text, "아래 텔레그램 글에서 관점을 규칙에 따라 정리해 JSON으로만 답하라.")

    by_id = {p["id"]: p for p in posts}
    clean = lambda xs: [x.strip() for x in xs if x.strip()]
    views = []
    for v in data.get("views", []):
        sources = [by_id[i] for i in dict.fromkeys(v.get("source_ids", [])) if i in by_id]  # 없는 id는 버림
        if not sources:
            continue
        views.append({
            "title": v["title"].strip(), "thesis": v["thesis"].strip(), "vs_market": v["vs_market"].strip(),
            "evidence": clean(v["evidence"]), "confirm": clean(v["confirm"]), "refute": clean(v["refute"]),
            "signals_inferred": bool(v["signals_inferred"]), "horizon": v["horizon"], "assets": clean(v["assets"]),
            "sources": [{"channel": s["channel"], "time": s["time"].strftime("%Y-%m-%d %H:%M"), "link": s["link"]}
                        for s in sources],
        })
    if len(posts) >= 10 and not views:  # 글이 충분한데 관점 0개 = 비정상 응답 (없는 id만 왔거나 빈 목록)
        raise RuntimeError(f"글 {len(posts)}개인데 관점 0개 — 직전 요약을 그대로 둡니다 (따라잡기에서 재시도)")
    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "window_hours": BS_WINDOW_HOURS,
        "post_count": len(posts),
        "channels": pd.Series([p["channel"] for p in posts]).value_counts().to_dict() if posts else {},
        "headline": data.get("headline", "").strip(), "views": views, "model": MODEL, "meta": meta,
    }
    save(config.BUYSIDE_SUMMARY_FILE, "buyside_summaries.jsonl", payload)
    log.info(f"[바이사이드] 관점 {len(views)}개 · {meta.get('duration_ms', 0) / 1000:.0f}초")


# ── 5) 미국 기업 뉴스 (아침 회차에만) ─────────────────────
CN_WINDOW_HOURS = 24
CN_MAX_POST_CHARS = 5000  # 하나 데일리 뉴스는 한 글에 10여 개 기업이 들어 있어 2~3천 자
HANA_DAILY = "하나 글로벌 기업분석 데일리 뉴스"
TICKER_RE = re.compile(r"^[A-Z]{1,5}(?:[.-][A-Z])?$")
CN_SYSTEM = """너는 미국 주식 데스크의 뉴스 에디터다. 증권사 텔레그램 채널의 최근 24시간 기업 뉴스를 읽고,
미국 증시를 보는 투자자가 아침에 훑어볼 '기업 뉴스 요약'을 한국어로 만든다.

규칙
- 같은 기업·같은 사건은 채널이 달라도 하나로 합친다. 서로 연결된 소식(예: 같은 규제의 여러 기업 영향)도 묶는다.
- 주가·실적·업계 판도에 영향이 클 만한 순서로 5~10개. 인사말·행사 안내·리포트 홍보는 무시한다.
- title: 기업명 + 사건을 한 구절로 (예: "엔비디아, AI 칩 수출 통제·보안 체계 강화").
- summary: 2~3문장, 명사형 종결(~음/~함/~임/~됨). 수치·날짜는 원문 그대로. 글에 없는 사실·전망을 덧붙이지 않는다.
- why: 투자자 입장에서 왜 중요한지 한 문장(~음/~함). 글이 근거를 주지 않으면 빈 문자열.
- tickers: 관련된 미국 상장 종목 티커(예: NVDA, GOOGL, BRK-B). 비상장(오픈AI·앤트로픽·스페이스X 등)이나
  미국 밖 상장 기업은 넣지 않는다. 확실하지 않으면 넣지 않는다. 최대 4개.
- theme: AI·소프트웨어 / 반도체·하드웨어 / 플랫폼·소비 / 헬스케어 / 금융 / 에너지·산업 / 정책·규제 / 기타 중 하나.
- source_ids: 근거 글 id(예: P3)만. 없는 id를 만들지 않는다.
- headline: 오늘 기업 뉴스 전체를 꿰는 한 문장(~음/~함)."""
CN_THEMES = ["AI·소프트웨어", "반도체·하드웨어", "플랫폼·소비", "헬스케어", "금융", "에너지·산업", "정책·규제", "기타"]
CN_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "title": {"type": "string"}, "summary": {"type": "string"}, "why": {"type": "string"},
                "tickers": {"type": "array", "items": {"type": "string"}},
                "theme": {"type": "string", "enum": CN_THEMES},
                "source_ids": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["title", "summary", "why", "tickers", "theme", "source_ids"], "additionalProperties": False}},
    },
    "required": ["headline", "items"], "additionalProperties": False,
}


def company_news_posts(posts: list[dict]) -> list[dict]:
    """요약에 쓸 글만: 하나 채널은 데일리 뉴스만(중국 Spot News·리포트 링크 제외), 텍스트 없는 글 제외."""
    out = []
    for p in posts:
        text = p.get("text") or ""
        if not text.strip():
            continue
        if p["handle"] == "hanaglobalbottomup" and HANA_DAILY not in text[:80]:
            continue
        out.append(p)
    return out


def clean_tickers(xs: list[str]) -> list[str]:
    out = []
    for x in xs:
        t = x.strip().upper().replace(".", "-")
        if TICKER_RE.match(t) and t not in out:
            out.append(t)
    return out[:4]


def summarize_company_news() -> None:
    since = pd.Timestamp.now() - pd.Timedelta(hours=CN_WINDOW_HOURS)
    posts, errors = [], 0
    for handle in config.COMPANY_NEWS_CHANNELS:
        try:
            posts += fetch_since(handle, since)
        except Exception as e:
            errors += 1
            log.warning(f"{handle} 글 수집 실패: {e}")
    if errors == len(config.COMPANY_NEWS_CHANNELS):
        raise RuntimeError("모든 채널 수집 실패 — 직전 요약을 그대로 둡니다")
    posts = company_news_posts(posts)
    posts.sort(key=lambda p: p["time"])
    for i, p in enumerate(posts, 1):
        p["id"] = f"P{i}"
    log.info(f"[기업 뉴스] 최근 {CN_WINDOW_HOURS}시간 글 {len(posts)}개")

    meta, data = {}, {"headline": "최근 24시간 동안 새 기업 뉴스가 없음", "items": []}
    if posts:
        text = "\n\n---\n\n".join(f"[{p['id']}] {p['channel']} | {p['time']:%m/%d %H:%M} KST\n"
                                     + p["text"][:CN_MAX_POST_CHARS] for p in posts)
        data, meta = run_claude(CN_SYSTEM, CN_SCHEMA, text, "아래 텔레그램 글에서 기업 뉴스를 규칙에 따라 정리해 JSON으로만 답하라.")

    by_id = {p["id"]: p for p in posts}
    items = []
    for v in data.get("items", []):
        sources = [by_id[i] for i in dict.fromkeys(v.get("source_ids", [])) if i in by_id]
        if not sources:
            continue
        items.append({
            "title": v["title"].strip(), "summary": v["summary"].strip(), "why": v["why"].strip(),
            "tickers": clean_tickers(v.get("tickers", [])), "theme": v["theme"],
            "sources": [{"channel": s["channel"], "time": s["time"].strftime("%Y-%m-%d %H:%M"), "link": s["link"]}
                        for s in sources],
        })
    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "window_hours": CN_WINDOW_HOURS,
        "post_count": len(posts),
        "channels": pd.Series([p["channel"] for p in posts]).value_counts().to_dict() if posts else {},
        "headline": data.get("headline", "").strip(), "items": items, "model": MODEL, "meta": meta,
    }
    save(config.COMPANY_NEWS_FILE, "company_news.jsonl", payload)
    log.info(f"[기업 뉴스] {len(items)}개 · {meta.get('duration_ms', 0) / 1000:.0f}초")


# ── 공용: 10년물 판단에 넣는 일정·지표 텍스트 ─────────────
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _calendar_text(hours: int = 40) -> str:
    from data.econ_calendar import get_week_calendar
    cal = get_week_calendar()
    now = pd.Timestamp.now(tz="Asia/Seoul")
    cal = cal[(cal["일시(KST)"] >= now) & (cal["일시(KST)"] <= now + pd.Timedelta(hours=hours))
              & (cal["_impact"].isin(["High", "Medium"]))]
    return "\n".join(f"- {r['일시(KST)']:%m/%d %H:%M} {r['지표']} ({r['중요도']}) 예상 {r['예상'] or '-'} 이전 {r['이전'] or '-'}"
                     for _, r in cal.iterrows()) or "- 중요 일정 없음"


def _recent_text(n: int = 8) -> str:
    from data.econ_calendar import get_recent_indicators
    r = get_recent_indicators().sort_values("발표", ascending=False).head(n)
    return "\n".join(f"- {x['지표']}: {x['최신']} (예상 {x['예상'] or '-'}, {x['서프라이즈'] or '-'}) 발표 {x['발표']:%m/%d}"
                     for _, x in r.iterrows())


# ── 4) 10년물 판단 (채권 › 곡선 분해 맨 위) ──────────────
BOND_SYSTEM = """너는 미국 국채 애널리스트이자 설명을 잘하는 선생님이다. 독자는 금융을 공부하는 사람이다.
'미국 10년물 금리가 왜 움직였나'를 기간별(1주, 1개월)로 판단해 쉬운 한국어로 쓴다.

판단 방법
- '규칙 기반 근거'는 정해진 공식으로 계산한 숫자와 판정이다. 참고하되 그대로 따르지 않는다.
  커브 모양, 실질금리와 기대인플레의 움직임, 수급, 입찰, 최근 지표, 뉴스·리서치 맥락까지 보고 스스로 판단한다.
- 공통 기간 분해(ACM 모형)는 며칠 늦게 공개된다. '최신 기준' 숫자와 크게 다르면 그 차이를 판단에 반영하고 짚어 준다.
- 규칙 판정과 같은지 다른지(vs_rule)를 정하고, 다르면 왜 다르게 보는지 vs_rule_reason에 쓴다.
- 맥락 자료(뉴스·리서치·관점)는 최근 하루치다. 기간 초반의 원인을 이것으로 지어내지 않는다.
- '텀 프리미엄 모형 3종 비교'에서 모형끼리 기대경로·텀 프리미엄 방향이 같으면 확신도를 높이고, 엇갈리면 낮추고 그 사실을 짚는다.
  모형마다 텀 프리미엄 수준은 원래 다르므로 수준이 아니라 변화 방향을 비교한다.
- 2년물 분해는 '연준 정책 기대가 바뀌었는지'를 확인하는 보조 근거로 쓴다.
- 이 판단은 매일이 아니라 주 1회(토요일)와 큰 이벤트(CPI·고용·PCE·FOMC·10년물 급변) 뒤에만 만든다.
  '작성 이유'가 이벤트면 그 이벤트가 판단에 준 영향을 explanation에 한 문장 넣는다.
  원인으로 쓸 때는 context_ids에 그 id(예: N2, R1, B3)를 넣고, 데이터로 확인되지 않으면 '가능성'으로 쓴다.
- 수급 스트레스가 '주의' 이상이거나 유동성 경고가 있으면 반드시 언급한다.

쓰는 방법 (가장 중요)
- 문체: 한국어 개조식. 모든 문장(headline·explanation·evidence·이유·change_mind)은 "~음.", "~함.", "~임.", "~됨."처럼
  명사형으로 끝낸다. 경어체(~습니다, ~요)와 평서체(~했다, ~이다) 금지.
  예: "10년물은 1개월간 15bp 내림." "물가 걱정이 줄어든 영향이 큼." "BEI가 다시 오르면 판단을 바꿀 것임."
- headline: 결론 한 문장(55자 이내). 전문용어 없이, 무엇이 금리를 움직였는지가 바로 보이게. 명사형으로 끝낸다.
  좋은 예: "이번 주 금리 하락은 경기 걱정보다 '물가가 덜 오를 것'이라는 기대가 이끎"
- explanation: 2~4문장. ① 무엇이 움직였나 → ② 왜 그렇게 보나 → ③ 그래서 무슨 뜻인가.
  A·B·C·D 같은 기호는 쓰지 않는다. 텀프리미엄, BEI 같은 용어는 처음 쓸 때 괄호로 풀어 쓴다
  (예: 텀프리미엄(장기채를 오래 들고 있는 대가로 더 받는 금리)).
- evidence: 판단을 받치는 근거 2~3개. 각각 짧은 한 문장에 숫자 하나 이상. (예: "BEI가 1개월간 22bp 내림.")
- confidence: 높음/중간/낮음과 그 이유 한 문장 (예: 모형 데이터가 며칠 늦음, 움직임이 작음, 근거끼리 어긋남).
- drivers: 금리를 움직인 요인 1~3개를 화면 칩으로 보여준다. factor(기대 단기금리 경로/텀 프리미엄/실질금리/기대인플레),
  direction(상승/하락), role(주도/보조). 주도는 하나만. 움직임이 노이즈 수준이면 넣지 않는다.
- change_mind: 이게 나오면 판단을 바꾸겠다는 관찰 가능한 신호 1~2개. (예: "BEI가 10bp 넘게 반등하면 물가 기대 약화 해석을 바꿈.")
- 숫자는 아래 데이터에 있는 값만 그대로 쓴다. 새로 계산하지 않는다. 단정하지 않고 투자 권유를 하지 않는다."""
_BOND_WINDOW_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"}, "explanation": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "vs_rule": {"type": "string", "enum": ["일치", "부분 일치", "다름"]}, "vs_rule_reason": {"type": "string"},
        "confidence": {"type": "string", "enum": ["높음", "중간", "낮음"]}, "confidence_reason": {"type": "string"},
        "change_mind": {"type": "array", "items": {"type": "string"}},
        "context_ids": {"type": "array", "items": {"type": "string"}},
        "drivers": {"type": "array", "items": {
            "type": "object",
            "properties": {"factor": {"type": "string", "enum": ["기대 단기금리 경로", "텀 프리미엄", "실질금리", "기대인플레"]},
                           "direction": {"type": "string", "enum": ["상승", "하락"]},
                           "role": {"type": "string", "enum": ["주도", "보조"]}},
            "required": ["factor", "direction", "role"], "additionalProperties": False}},
    },
    "required": ["headline", "explanation", "evidence", "vs_rule", "vs_rule_reason", "confidence", "confidence_reason",
                 "change_mind", "context_ids", "drivers"], "additionalProperties": False,
}


def _context_items() -> tuple[str, dict]:
    """뉴스 이슈(N)·리서치 논점(R)·바이사이드 관점(B)을 id와 함께. 반환: (텍스트, {id: 출처 정보})."""
    from data.news import load_news_summary
    from data.telegram import load_summary
    items, rows = {}, []
    news = load_news_summary()
    for i, it in enumerate((news or {}).get("issues", []), 1):
        items[f"N{i}"] = {"kind": "뉴스", "title": it["title"], "link": it["articles"][0]["link"] if it["articles"] else ""}
        rows.append(f"[N{i}] 뉴스 이슈({it['region']}, 기사 {it['count']}건): {it['title']} — {it['summary']}")
    res = load_summary()
    for i, t in enumerate((res or {}).get("themes", []), 1):
        items[f"R{i}"] = {"kind": "리서치", "title": t["title"], "link": t["sources"][0]["link"] if t["sources"] else ""}
        rows.append(f"[R{i}] 리서치 논점({t['rates_view']}): {t['title']} — {t['summary']}")
    bs = load_summary(config.BUYSIDE_SUMMARY_FILE)
    for i, v in enumerate((bs or {}).get("views", []), 1):
        items[f"B{i}"] = {"kind": "바이사이드", "title": v["title"], "link": v["sources"][0]["link"] if v["sources"] else ""}
        rows.append(f"[B{i}] 바이사이드 관점: {v['title']} — {v['thesis']}" + (f" (시장 반영과 차이: {v['vs_market']})" if v["vs_market"] else ""))
    return "\n".join(rows) or "- 맥락 자료 없음", items


def summarize_bond_view(reason: str = "수동 실행") -> None:
    """10년물 AI 판단. 매일이 아니라 주간 정기(토) + 이벤트 때만 (data/bond_view_schedule.py가 부름)."""
    from data.bond_story import WINDOWS, rule_snapshot, snapshot_text
    snaps = {w: rule_snapshot(w) for w in WINDOWS}
    context, items = _context_items()
    try:
        from data.term_models import models_text
        models = models_text(WINDOWS)
    except Exception as e:
        models = f"(불러오기 실패: {str(e)[:60]})"
    text = (f"작성 시각: {datetime.now():%Y-%m-%d %H:%M} KST · 작성 이유: {reason}\n\n"
            + "\n\n".join(f"[규칙 기반 근거 · {w}]\n{snapshot_text(s)}" for w, s in snaps.items())
            + f"\n\n[텀 프리미엄 모형 3종 비교 (ACM·Kim-Wright·SF연은, 2년·10년)]\n{models}"
            + f"\n\n[최근 발표 지표 (예상 대비)]\n{_recent_text()}\n\n[향후 40시간 미국 주요 일정 (KST)]\n{_calendar_text()}"
            + f"\n\n[맥락: 최근 하루 뉴스·리서치·관점 (id)]\n{context}")
    keys = {"1주": "week", "1개월": "month"}  # 스키마 키는 영문만 허용
    schema = {"type": "object", "properties": {keys[w]: _BOND_WINDOW_SCHEMA for w in WINDOWS},
              "required": [keys[w] for w in WINDOWS], "additionalProperties": False}
    data, meta = run_claude(BOND_SYSTEM, schema, text,
                            "아래 데이터로 기간별 10년물 판단을 규칙에 따라 JSON으로만 답하라. week = 1주, month = 1개월.")

    source_nums = {n.replace(",", "") for n in _NUM.findall(text)}
    windows = {}
    for w, s in snaps.items():
        v = data.get(keys[w]) or {}
        if not v.get("headline"):
            continue
        written = [v["headline"], v["explanation"], *v["evidence"], v["vs_rule_reason"], v["confidence_reason"], *v["change_mind"]]
        windows[w] = {
            "headline": v["headline"].strip(), "explanation": v["explanation"].strip(),
            "evidence": [x.strip() for x in v["evidence"] if x.strip()], "vs_rule": v["vs_rule"],
            "vs_rule_reason": v["vs_rule_reason"].strip(), "confidence": v["confidence"],
            "confidence_reason": v["confidence_reason"].strip(),
            "change_mind": [x.strip() for x in v["change_mind"] if x.strip()],
            "drivers": [d for d in v.get("drivers", []) if d.get("factor")][:3],
            "sources": [{"id": i, **items[i]} for i in dict.fromkeys(v.get("context_ids", [])) if i in items],  # 없는 id는 버림
            "unverified_numbers": sorted({n for line in written for n in _NUM.findall(line) if n.replace(",", "") not in source_nums}),
            # 나중에 AI·규칙 비교와 사후 채점에 쓰는 기록
            "rule_verdict": s["attr"].verdict, "rule_leader": s["attr"].leader, "nominal_bp": round(s["attr"].nominal, 1),
            "fresh_nominal_bp": round(float(s["fresh"]["명목 10년"]), 1), "end": f"{s['end']:%Y-%m-%d}",
            "panel1_end": f"{s['panel1_end']:%Y-%m-%d}", "stress": s["stress"]["level"],
        }
    payload = {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "reason": reason, "windows": windows, "input": text,
               "model": MODEL, "meta": meta}
    save(config.BOND_VIEW_FILE, "bond_views.jsonl", payload)
    log.info(f"[10년물 판단] " + " · ".join(f"{w}: {v['vs_rule']}" for w, v in windows.items())
             + f" · {meta.get('duration_ms', 0) / 1000:.0f}초")


# ── 6) 밤사이 정리 (데일리 브리핑 › 아침 시황, 한화 원문 전·공휴일용) ─────────
OVERNIGHT_SLOTS = ((0, 0), (6, 30))  # 개장 직후 · 마감 후 (서머타임엔 22:30 개장·05:00 마감이라 둘 다 30분+ 여유)
OVERNIGHT_WINDOW_HOURS = 14          # 06:30 회차 = 전날 16:30부터 (한국 장 마감 뒤 ~ 미국장 마감)
OVERNIGHT_CATCHUP_HOURS = 3          # 맥이 잠들어 놓쳤으면 3시간 안에만 따라잡음 (더 늦으면 '밤사이'가 아님)
OVERNIGHT_CATCHUP_STATE = config.CACHE_DIR / "overnight_catchup.json"
OVERNIGHT_MAX_NEWS = 260
OVERNIGHT_TOPICS = ["미국 증시", "금리·달러", "지표·연준", "원자재", "기타"]
OVERNIGHT_SYSTEM = """너는 아침 시황을 쓰는 증권사 리서치 에디터다. 한국 투자자가 아침에 훑어볼 '밤사이 미국 시장 정리'를 한국어로 쓴다.
입력: 지금 시각과 미국 장 상태, 시장 숫자, 대형주 등락 상하위, 밤사이 발표된 지표, 다가오는 일정,
근거 자료(id 포함) — [G] 주제·종목별 기사 검색 결과, [H] 해외 뉴스 헤드라인, [T] 리서치·바이사이드 텔레그램 글.

가장 중요한 것: 각 줄은 '무엇이 얼마나 움직였나'와 '왜 움직였나'를 함께 쓴다.
- 이유는 근거 자료에서 찾는다. 종목 등락은 그 종목 기사([G] 종목), 지수·금리·달러·유가·금은 해당 주제 기사에서 먼저 찾는다.
  근거로 쓴 자료의 id를 source_ids에 반드시 넣는다. source_ids가 비어 있는데 이유를 쓰면 안 된다.
- 근거 자료에 이유가 없으면 지어내지 않고 "뚜렷한 재료 보도 없음"이라고 쓴다.
- 기사 제목이 '보도·전망·관측'이면 그대로 전달한다("~ 보도에", "~ 기대에"). 여러 이유가 섞였으면 둘까지 쓴다.
- 'Why is X stock sliding today?'처럼 이유가 제목에 없는 기사는 근거로 쓰지 않는다.

형식
- lines는 3~4개. 순서는 미국 증시 → 금리·달러 → 지표·연준(있을 때) → 원자재(크게 움직였을 때). 중요하지 않으면 뺀다.
  topic마다 한 줄만 쓴다 (예: 유가와 금은 '원자재' 한 줄에 함께).
- 미국 증시 줄: 지수 등락과 그 이유 + 크게 움직인 종목 2~4개와 각각의 이유. 2~3문장, 160자 안팎.
- 나머지 줄: 1~2문장, 110자 안팎.
- 숫자는 '시장 숫자'·'대형주 등락'·'지표'에 있는 값만 그대로 쓴다. 새로 계산하지 않는다.
- 장이 아직 진행 중이면(장 상태가 정규장) '장중'임을 밝히고 마감처럼 쓰지 않는다. 마감 뒤면 종가 기준으로 쓴다.
- headline은 밤사이 전체를 한 문장(50자 이내)으로, 가능하면 이유를 담는다.
- watch는 오늘(한국 시간) 볼 일정 하나를 짧게 (예: "12/22 22:30 미국 GDP 확정치"). 없으면 빈 문자열.
- 문체: 개조식 명사형 종결("~음.", "~함.", "~임.", "~됨."). 경어체·평서체(~했다) 금지.
- 연예·스포츠·생활 기사는 무시한다. 투자 권유를 하지 않는다. 없는 id를 만들지 않는다."""
OVERNIGHT_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "lines": {"type": "array", "items": {
            "type": "object",
            "properties": {"topic": {"type": "string", "enum": OVERNIGHT_TOPICS}, "text": {"type": "string"},
                           "source_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["topic", "text", "source_ids"], "additionalProperties": False}},
        "watch": {"type": "string"},
    },
    "required": ["headline", "lines", "watch"], "additionalProperties": False,
}



# 주제·종목별 '왜' 근거: Google 뉴스 검색 RSS (공개 피드, data/news.py의 Reuters·Bloomberg 수집과 같은 방식)
OVERNIGHT_TOPIC_QUERIES = {"증시": "stock market today", "국채금리": "Treasury yields", "달러": "dollar forex",
                           "유가": "oil prices", "금": "gold prices"}
# 한두 글자 티커는 검색이 흐려서 회사 이름으로
_QUERY_NAME = {"T": "AT&T", "C": "Citigroup", "V": "Visa", "MA": "Mastercard", "MS": "Morgan Stanley",
               "GS": "Goldman Sachs", "GE": "GE Aerospace", "BA": "Boeing", "DE": "Deere", "HD": "Home Depot",
               "KO": "Coca-Cola", "PG": "Procter & Gamble", "PM": "Philip Morris", "SO": "Southern Company",
               "MU": "Micron", "BRK-B": "Berkshire Hathaway"}


def _gsearch(query: str, since: pd.Timestamp, n: int = 6) -> list[dict]:
    import html as _html
    import re as _re
    from urllib.parse import quote
    import requests
    url = "https://news.google.com/rss/search?q=" + quote(f"{query} when:1d") + "&hl=en-US&gl=US&ceid=US:en"
    t = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"}).text
    out = []
    for item in _re.findall(r"<item>(.*?)</item>", t, _re.S):
        ti = _re.search(r"<title>(.*?)</title>", item, _re.S)
        pd_ = _re.search(r"<pubDate>(.*?)</pubDate>", item)
        ln = _re.search(r"<link>(.*?)</link>", item)
        if not (ti and pd_):
            continue
        when = pd.Timestamp(pd_.group(1)).tz_convert("Asia/Seoul").tz_localize(None)
        if when < since:
            continue
        title, _, source = _html.unescape(ti.group(1)).rpartition(" - ")
        out.append({"title": title or source, "source": source if title else "", "time": when,
                    "link": ln.group(1).strip() if ln else ""})
    return sorted(out, key=lambda x: x["time"], reverse=True)[:n]


def _reason_items(since: pd.Timestamp, movers: list[tuple[str, str]]) -> list[dict]:
    """[G] 근거 기사: 주제별 + 크게 움직인 종목별. 각 항목에 무엇에 대한 기사인지(about)를 붙임."""
    items = []
    for about, q in list(OVERNIGHT_TOPIC_QUERIES.items()) + [(f"{name}({t})", f"{_QUERY_NAME.get(t, t)} stock")
                                                              for t, name in movers]:
        try:
            for x in _gsearch(q, since):
                items.append({**x, "about": about})
        except Exception as e:
            log.warning(f"[밤사이] 기사 검색 실패 ({q}): {e}")
    return items


def _channel_posts(since: pd.Timestamp) -> list[dict]:
    """[T] 밤사이 리서치·바이사이드 텔레그램 글 (한국 쪽 해석이 붙은 경우가 많음)."""
    out = []
    for ch, name in {**config.TELEGRAM_CHANNELS, **config.BUYSIDE_CHANNELS}.items():
        try:
            for p in fetch_since(ch, since, max_pages=2):
                out.append({"channel": name, "time": pd.Timestamp(p["time"]), "text": p["text"], "link": p.get("link", "")})
        except Exception:
            continue
    return sorted(out, key=lambda x: x["time"])[-40:]


def overnight_slot(now: datetime) -> datetime | None:
    """지금 돌릴 밤사이 정리 회차 (화~토 00:00·06:30 = 미국 월~금 장). 회차에서 3시간이 지났거나
    그 미국 거래일(한국 날짜 하루 전)이 뉴욕증시 휴장일이면 None (2026-12-25 성탄절에 휴장인데 정리가 나갔음)."""
    from data.global_markets import nyse_holiday
    slot = due_slot(now, OVERNIGHT_SLOTS)
    if slot.weekday() not in (1, 2, 3, 4, 5) or now - slot > timedelta(hours=OVERNIGHT_CATCHUP_HOURS):
        return None
    if nyse_holiday(slot.date() - timedelta(days=1)):
        return None
    return slot


def _market_lines() -> str:
    from data.market import get_snapshot
    out = []
    for key, name in (("spx", "S&P 500"), ("ndx", "나스닥"), ("vix", "VIX"), ("us2y", "미 2년물"), ("us10y", "미 10년물"),
                      ("dxy", "달러인덱스"), ("usdkrw", "원/달러"), ("wti", "WTI"), ("gold", "금"), ("btc", "비트코인")):
        try:
            x = get_snapshot(key)
        except Exception:
            x = None
        if not x:
            continue
        if x["kind"] == "rate":
            out.append(f"- {name} {x['last']:.3f}% ({x['chg'] * 100:+.1f}bp)")
        else:
            out.append(f"- {name} {x['last']:,.2f} ({x['pct']:+.2f}%)")
    return "\n".join(out) or "- (불러오기 실패)"


def _movers(n: int = 6) -> tuple[str, list[tuple[str, str]]]:
    """대형주 등락 상하위 글 + 기사를 찾아볼 종목 [(티커, 이름)] (상하위 3개씩, 1.5% 이상 움직인 것만)."""
    from data.global_markets import quote_table
    q = quote_table()
    if q.empty:
        return "- (불러오기 실패)", []
    q = q[~q["섹터"].str.contains("ETF", na=False)]  # 레버리지·인버스 ETF는 빼고 개별 종목만
    q = q.dropna(subset=["등락률"]).sort_values("등락률")
    fmt = lambda r: f"{r['종목']}({r['티커']}, {r['세부 업종'] or r['섹터']}) {r['등락률']:+.2f}%"
    up, down = q.tail(n)[::-1], q.head(n)
    text = ("상승: " + ", ".join(fmt(r) for _, r in up.iterrows()) + "\n"
            + "하락: " + ", ".join(fmt(r) for _, r in down.iterrows()))
    pick = [(r["티커"], r["종목"]) for _, r in pd.concat([up.head(3), down.head(3)]).iterrows() if abs(r["등락률"]) >= 1.5]
    return text, pick


def _released_text(since: pd.Timestamp) -> str:
    from data.econ_calendar import get_recent_indicators
    r = get_recent_indicators()
    r = r[pd.to_datetime(r["발표"]) >= since.normalize()].sort_values("발표", ascending=False)
    return "\n".join(f"- {x['지표']}: {x['최신']} (예상 {x['예상'] or '-'}, {x['서프라이즈'] or '-'})"
                     for _, x in r.iterrows()) or "- 없음"



# 출처 표시 순서: 주요 매체 먼저 (같은 내용을 여러 곳이 다뤘을 때 덜 알려진 매체가 앞에 서지 않게)
MAJOR_SOURCES = ["Reuters", "Bloomberg", "WSJ", "The Wall Street Journal", "CNBC", "FT", "Financial Times",
                 "MarketWatch", "Barron's", "AP News", "Associated Press", "Nasdaq", "Investing.com", "Yahoo Finance"]


def source_rank(source: str) -> int:
    s = (source or "").lower()
    for i, name in enumerate(MAJOR_SOURCES):
        if name.lower() in s:
            return i
    return len(MAJOR_SOURCES) + (0 if source else 1)


def overnight_message(d: dict, sources: bool) -> str:
    """텔레그램 글: 굵은 제목 → 굵은 한 줄 요약 → ■ 주제(굵게)별 내용. sources=True(개인 봇)면 줄 끝에 매체 이름."""
    import html
    e = lambda x: html.escape(x, quote=False)
    parts = [f"<b>{e(d['title'])}</b>", "", f"<b>{e(d['headline'])}</b>"]
    for ln in d["lines"]:
        srcs = list(dict.fromkeys(x["source"] for x in ln["sources"] if x["source"]))[:3]
        parts += ["", f"<b>■ {e(ln['topic'])}</b>", e(ln["text"]) + (f" ({e(', '.join(srcs))})" if sources and srcs else "")]
    if d.get("watch"):
        parts += ["", "<b>■ 오늘 볼 것</b>", e(d["watch"])]
    return "\n".join(parts)


def send_overnight(d: dict) -> None:
    """개인 봇(출처 포함) + 내 채널(출처 없음). 텔레그램 설정이 없으면 건너뜀. 대시보드 주소는 넣지 않음."""
    if not (config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID):
        return
    import alerts
    alerts.send(overnight_message(d, sources=True))
    if config.TELEGRAM_CHANNEL_ID:
        alerts.send_channel(overnight_message(d, sources=False))
    log.info("[밤사이] 텔레그램 전송 (개인" + (" + 채널)" if config.TELEGRAM_CHANNEL_ID else ")"))


def overnight_title(ny_now: pd.Timestamp, session: str) -> str:
    """미국 거래일 기준 제목: '12/21(월) 미 증시 장 초반 정리' / '마감 정리' / '개장 전 정리'."""
    stage = "장 초반 정리" if session == "정규장" else "개장 전 정리" if session in ("프리마켓", "야간") else "마감 정리"
    return f"{ny_now:%m/%d}({'월화수목금토일'[ny_now.weekday()]}) 미 증시 {stage}"


def summarize_overnight(send: bool = False) -> None:
    from data.global_markets import NY, market_session
    now = pd.Timestamp.now()
    since = now - pd.Timedelta(hours=OVERNIGHT_WINDOW_HOURS)
    ny_now = pd.Timestamp.now(tz=NY)
    session = market_session(ny_now)
    news = get_news()
    news = news[(news["time"] >= since) & (news["category"] != "국내")].sort_values("time").tail(OVERNIGHT_MAX_NEWS)
    if news.empty:
        raise RuntimeError("해외 헤드라인 0건 (네트워크·피드 문제로 보임) — 직전 정리를 그대로 둡니다")
    movers_text, movers = _movers()
    reasons = _reason_items(since, movers)
    posts = _channel_posts(since)
    # 근거 자료 하나로 모음: id → {title, source, time, link}
    refs, rows = {}, {"G": [], "H": [], "T": []}
    for i, x in enumerate(reasons, 1):
        refs[f"G{i}"] = {"title": x["title"], "source": x["source"], "time": x["time"], "link": x["link"]}
        rows["G"].append(f"[G{i}] ({x['about']}) {x['title']} — {x['source']}")
    for i, r in enumerate(news.itertuples(), 1):
        refs[f"H{i}"] = {"title": r.title, "source": r.source, "time": r.time, "link": r.link}
        rows["H"].append(f"[H{i}] ({r.source}) {r.title}" + (f" — {r.summary[:100]}" if r.summary else ""))
    for i, p in enumerate(posts, 1):
        refs[f"T{i}"] = {"title": p["text"][:80], "source": p["channel"], "time": p["time"], "link": p["link"]}
        rows["T"].append(f"[T{i}] ({p['channel']}) " + re.sub(r"\s+", " ", p["text"])[:300])
    log.info(f"[밤사이] 미국 {session} · 근거 기사 {len(reasons)} · 헤드라인 {len(news)} · 채널 글 {len(posts)}")
    sections = {
        "지금": f"{now:%Y-%m-%d %H:%M} (한국 시간) · 미국 {ny_now:%m/%d %H:%M} · 장 상태: {session}",
        "시장 숫자 (전일 대비)": _market_lines(),
        "대형주 등락 상하위 (전일 종가 대비)": movers_text,
        "밤사이 발표된 지표": _released_text(since),
        "다가오는 일정 (24시간)": _calendar_text(hours=24),
        "[G] 주제·종목별 기사 (괄호 = 무엇에 대한 기사)": "\n".join(rows["G"]) or "- 없음",
        "[H] 해외 뉴스 헤드라인": "\n".join(rows["H"]),
        "[T] 리서치·바이사이드 텔레그램 글": "\n".join(rows["T"]) or "- 없음",
    }
    text = "\n\n".join(f"[{k}]\n{v}" for k, v in sections.items())
    data, meta = run_claude(OVERNIGHT_SYSTEM, OVERNIGHT_SCHEMA, text, "아래 자료로 규칙에 따라 밤사이 정리를 JSON으로만 답하라.")

    lines = {}
    for ln in data.get("lines", []):
        ids = [i for i in dict.fromkeys(ln.get("source_ids", [])) if i in refs]  # 없는 id는 버림
        cur = lines.setdefault(ln["topic"], {"topic": ln["topic"], "text": "", "ids": []})
        cur["text"] = (cur["text"] + " " + ln["text"].strip()).strip()  # 같은 주제가 두 줄로 오면 한 줄로 합침
        cur["ids"] += [i for i in ids if i not in cur["ids"]]
    lines = [{"topic": x["topic"], "text": x["text"],
              "sources": [{**refs[i], "time": refs[i]["time"].strftime("%Y-%m-%d %H:%M")}
                          for i in sorted(x["ids"], key=lambda i: source_rank(refs[i]["source"]))[:4]]}
             for x in lines.values()]
    if not lines:
        raise RuntimeError("밤사이 정리 줄이 비어 있음 — 직전 정리를 그대로 둡니다")
    payload = {"generated_at": now.strftime("%Y-%m-%d %H:%M"), "session": session,
               "title": overnight_title(ny_now, session),
               "headline": data["headline"].strip(), "lines": lines, "watch": data.get("watch", "").strip(),
               "article_count": len(news) + len(reasons), "post_count": len(posts), "model": MODEL, "meta": meta}
    save(config.OVERNIGHT_FILE, "overnight_summaries.jsonl", payload)
    log.info(f"[밤사이] {payload['title']} · {len(lines)}줄 · {meta.get('duration_ms', 0) / 1000:.0f}초")
    if send:
        try:
            send_overnight(payload)
        except Exception as e:  # 전송이 실패해도 정리는 저장됐으니 화면엔 나옴
            log.warning(f"[밤사이] 텔레그램 전송 실패: {e}")


def run_overnight_catchup(now: datetime) -> None:
    """--catchup 때: 밤사이 정리 회차가 아직 성공 전이면 실행 (회차당 시도 상한, 인터넷 없으면 다음 점검으로)."""
    slot = overnight_slot(now)
    f = config.OVERNIGHT_FILE
    if slot is None or (f.exists() and datetime.fromtimestamp(f.stat().st_mtime) >= slot):
        return
    if _catchup_attempts(slot, path=OVERNIGHT_CATCHUP_STATE) >= CATCHUP_MAX_ATTEMPTS:
        return
    if not wait_for_network(timeout=60):
        return
    _catchup_attempts(slot, add=1, path=OVERNIGHT_CATCHUP_STATE)
    log.info(f"=== 밤사이 정리 ({slot:%m/%d %H:%M} 회차) ===")
    try:
        summarize_overnight(send=True)
    except Exception as e:
        log.exception(f"summarize_overnight 실패: {e}")


def wait_for_network(host: str = "t.me", timeout: int = 300) -> bool:
    """잠자기에서 깨어난 직후 실행되면 아직 인터넷이 안 붙어 있다 → 이름 풀이가 될 때까지 최대 5분 기다린다."""
    import socket
    import time
    start = time.time()
    while True:
        try:
            socket.getaddrinfo(host, 443)
            if time.time() - start > 1:
                log.info(f"네트워크 연결 확인 ({time.time() - start:.0f}초 대기)")
            return True
        except OSError:
            if time.time() - start > timeout:
                log.warning(f"{timeout}초 기다려도 네트워크 없음 — 그대로 진행")
                return False
            time.sleep(10)


SLOTS = ((8, 30), (16, 0))  # 정해진 실행 시각 (launchd StartCalendarInterval과 같게)
NEWS_SLOTS = ((12, 0), (22, 0))  # 오늘의 이슈만 한 번 더 (새 기사가 NEWS_MIN_NEW건 이상일 때만)
NEWS_MIN_NEW = 30
NEWS_SKIP_STATE = config.CACHE_DIR / "news_extra_skip.json"  # 새 기사가 적어 건너뛴 회차 (따라잡기에서 다시 안 돌게)
CATCHUP_MAX_ATTEMPTS = 6    # 한 회차당 따라잡기 재시도 상한 (인터넷 연결된 시도만 셈, 10분 간격 → 약 1시간)
CATCHUP_STATE = config.CACHE_DIR / "summarize_catchup.json"


def due_slot(now: datetime, slots=SLOTS) -> datetime:
    """지금 기준 가장 최근에 지나간 실행 회차 시각 (08:30 이전이면 전날 16:00)."""
    today = sorted(now.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in slots)
    past = [t for t in today if t <= now]
    if past:
        return past[-1]
    return today[-1] - timedelta(days=1)


def slot_jobs(slot: datetime) -> list:
    # 10년물 판단은 매일 돌리지 않는다 → 주간 정기 + 이벤트 (data/bond_view_schedule.py, alerts.py가 점검)
    jobs = [summarize_telegram, summarize_news, summarize_buyside]
    if slot.hour < 12:  # 기업 뉴스는 아침 채널 글(06~08시)을 하루 한 번만
        jobs.append(summarize_company_news)
    return jobs


def summarize_news_extra() -> None:
    """12:00·22:00 오늘의 이슈 추가 회차. 새 기사가 적어 건너뛰면 그 회차를 끝난 것으로 기록."""
    if not summarize_news(min_new=NEWS_MIN_NEW):
        slot = due_slot(datetime.now(), SLOTS + NEWS_SLOTS)
        NEWS_SKIP_STATE.write_text(json.dumps({"slot": slot.isoformat(timespec="minutes")}))


JOB_FILES = {"summarize_telegram": config.SUMMARY_FILE, "summarize_news": config.NEWS_SUMMARY_FILE,
             "summarize_news_extra": config.NEWS_SUMMARY_FILE,
             "summarize_buyside": config.BUYSIDE_SUMMARY_FILE, "summarize_bond_view": config.BOND_VIEW_FILE,
             "summarize_company_news": config.COMPANY_NEWS_FILE}


def pending_jobs(slot: datetime, jobs: list) -> list:
    """그 회차 시각 이후 결과 파일이 갱신되지 않은 작업 (성공하면 항상 파일을 쓰고, 실패하면 직전 것을 둔다)."""
    def done(job):
        f = JOB_FILES[job.__name__]
        if job.__name__ == "summarize_news_extra":
            try:
                if json.loads(NEWS_SKIP_STATE.read_text()).get("slot") == slot.isoformat(timespec="minutes"):
                    return True
            except Exception:
                pass
        return f.exists() and datetime.fromtimestamp(f.stat().st_mtime) >= slot
    return [j for j in jobs if not done(j)]


def _catchup_attempts(slot: datetime, add: int = 0, path: Path | None = None) -> int:
    path = path or CATCHUP_STATE
    key = slot.isoformat(timespec="minutes")
    try:
        state = json.loads(path.read_text())
    except Exception:
        state = {}
    n = (state.get("attempts", 0) if state.get("slot") == key else 0) + add
    if add:
        path.write_text(json.dumps({"slot": key, "attempts": n}))
    return n


def main() -> int:
    """기본: 가장 최근 회차의 작업을 모두 실행.
    --catchup: 그 회차에 아직 성공하지 못한 작업만 실행 (launchd가 정시 + 10분마다 호출 — 맥이 꺼져 있거나
    인터넷 없이 깨어나 정시 실행이 실패해도 연결되면 따라잡는다). 할 일이 없으면 조용히 끝낸다."""
    if "--overnight" in sys.argv:  # 수동: 밤사이 정리만
        wait_for_network()
        summarize_overnight(send="--send" in sys.argv)  # 수동 실행은 --send를 줄 때만 텔레그램으로
        return 0
    if "--catchup" in sys.argv:
        run_overnight_catchup(datetime.now())
    slot = due_slot(datetime.now())
    jobs = slot_jobs(slot)
    if "--insight" in sys.argv and summarize_bond_view not in jobs:
        jobs += [summarize_bond_view]
    if "--catchup" in sys.argv:
        jobs = pending_jobs(slot, jobs)
        news_slot = due_slot(datetime.now(), SLOTS + NEWS_SLOTS)
        if news_slot > slot and summarize_news not in jobs and pending_jobs(news_slot, [summarize_news_extra]):
            jobs.append(summarize_news_extra)  # 12:00·22:00 오늘의 이슈 추가 회차
            slot = news_slot
        if not jobs or _catchup_attempts(slot) >= CATCHUP_MAX_ATTEMPTS:
            return 0
        if not wait_for_network(timeout=60):  # 인터넷 없는 잠깐 깨어남: 시도 횟수를 쓰지 않고 다음 점검으로
            return 0
        _catchup_attempts(slot, add=1)
        log.info(f"=== AI 요약 ({slot:%m/%d %H:%M} 회차, {len(jobs)}개: {', '.join(j.__name__ for j in jobs)}) ===")
    else:
        log.info("=== AI 요약 시작 ===")
        wait_for_network()
    failed = []
    # 아침 인사이트는 AI 없이 화면에서 원문 카드로 보여준다 (data/morning_brief.py)
    for job in jobs:
        try:
            job()
        except Exception as e:  # 실패한 쪽은 직전 요약을 그대로 두어 화면에 남게 한다
            failed.append(job.__name__)
            log.exception(f"{job.__name__} 실패: {e}")
    log.info(f"=== AI 요약 종료 (실패 {len(failed)}개{': ' + ', '.join(failed) if failed else ''}) ===")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
