"""🌐 해외·기타 지표 실제치: 공개 텔레그램 채널 Market News Feed(t.me/s/marketfeed)의 FinancialJuice식
'… ACTUAL x (FORECAST y, PREVIOUS z)' 글을 모아 두고 일정(ForexFactory)에 맞춰 쓴다.

- 2026-12-22: 원래 읽던 t.me/s/financialjuice는 공식이 아닌 '트위터→텔레그램 자동 중계'(no affiliation)였고
  12/18 19:50 UTC 글을 끝으로 멈춤 → 같은 FinancialJuice 글을 같은 시각에 중계하는 marketfeed(구독 4만)로 교체.
  marketfeed는 '$MACRO' 꼬리표를 빼고 올리기도 해서 꼬리표 대신 ACTUAL·FORECAST·PREVIOUS 모양으로 고른다.
  자체 형식('US HOUSING STARTS NOV: 1191K (EST 1250K; PREV 1309K)')은 단위가 FF와 달라(1191K ↔ 1.25M) 쓰지 않음

- 2026-12-18부터 Nasdaq 캘린더가 프로그램 요청을 거부(브라우저는 열림, 봇 차단) → 해외 지표 실제치 출처가 없어짐
- 채널 웹 미리보기(t.me/s/financialjuice)에 발표 30초 안팎으로 이런 글이 올라옴:
  "‼ BREAKING: UK RETAIL SALES MOM ACTUAL 0.3% (FORECAST -0.3%, PREVIOUS 0.7%) $MACRO| FJ"
  "JAPANESE FOREIGN STOCK INVESTMENT ACTUAL 793.9B (FORECAST -, PREVIOUS 682.6B ,REVISION 682.5B) $MACRO| FJ"
- collect(): 알림 작업(alerts.py, 10분마다)이 최신 페이지부터 지난번 마지막 글까지 거슬러 읽어 .cache/fjuice_macro.json에 쌓음
  (한 페이지 약 20글, 하루 약 18페이지 → 평소엔 10분에 1~2페이지, 처음엔 최대 MAX_PAGES로 이틀치)
- match(): 일정 1건(나라·이름·시각·예상·이전) ↔ 같은 시각(발표 후 WINDOW 안) 같은 나라 글을
  이전치·예상치 일치와 이름 유사도로 고름. 수치가 하나도 안 맞으면 이름이 아주 비슷할 때만 씀
- 공식 발표처가 아니라 재전송 채널 → 원 발표처(BLS·BEA 등)·Nasdaq 값이 없을 때만 쓴다
"""
import html
import json
import re
import time
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

import requests

import config

CHANNEL = "https://t.me/s/marketfeed"
STORE = config.CACHE_DIR / "marketfeed_macro.json"  # 글 번호가 채널마다 달라 FinancialJuice 저장본과 분리
WINDOW = timedelta(minutes=40)
EARLY = timedelta(minutes=2)  # 일정 시각보다 살짝 먼저 찍힌 글 (시계 차이)
KEEP_DAYS = 10
MAX_PAGES = 40
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}
_POST = re.compile(r"([A-Z0-9][A-Z0-9 .,&'/()\-]*?)\s+ACTUAL\s+(\S+)\s*\(FORECAST\s+(.*?),\s*PREVIOUS\s+(.*?)"
                   r"(?:\s*,\s*REVISION\s+[^)]*)?\)")
# ForexFactory 통화 → 글 이름 첫 단어(나라·기관)
COUNTRY = {
    "EUR": {"EUROZONE", "EU", "ECB", "GERMAN", "GERMANY", "FRENCH", "FRANCE", "ITALIAN", "ITALY", "SPANISH", "SPAIN"},
    "GBP": {"UK", "BOE", "BRITISH", "BRC", "CBI", "RICS", "NATIONWIDE"},
    "JPY": {"JAPANESE", "JAPAN", "BOJ", "TOKYO", "TANKAN", "FOREIGN"},
    "CNY": {"CHINA", "CHINESE", "PBOC", "CAIXIN"},
    "AUD": {"AUSTRALIAN", "AUSTRALIA", "RBA", "WESTPAC", "NAB"},
    "USD": {"US", "EIA", "UNIVERSITY", "KANSAS", "PHILLY", "PHILADELPHIA", "NY", "EMPIRE", "RICHMOND", "CHICAGO",
            "DALLAS", "CONFERENCE", "ADP", "ISM", "JOLTS", "API", "NAHB", "BAKER", "FED", "FOMC"},
}
# FF 이름 앞에 붙일 나라 (FF는 나라를 이름에 안 붙임: 'CPI y/y' + EUR)
PREFIX = {"EUR": "EUROZONE", "GBP": "UK", "JPY": "JAPANESE", "CNY": "CHINA", "AUD": "AUSTRALIAN", "USD": "US"}
_FF_WORDS = {"m/m": "MOM", "y/y": "YOY", "q/q": "QOQ", "German": "GERMAN", "French": "FRENCH", "Italian": "ITALIAN",
             "Spanish": "SPANISH"}


def parse(page: str) -> list[dict]:
    """채널 웹 미리보기 HTML → [{id, time(UTC ISO), name, actual, forecast, previous}] (ACTUAL·FORECAST·PREVIOUS 실제치 글만)."""
    out = []
    for block in page.split('<div class="tgme_widget_message_wrap')[1:]:
        pid = re.search(r'data-post="[^"/]+/(\d+)"', block)
        m = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', block, re.S)
        tm = re.search(r'<time datetime="([^"]+)"', block)
        if not (pid and m and tm):
            continue
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))).strip()
        if " ACTUAL " not in text:  # '$MACRO' 꼬리표는 채널에 따라 빠지기도 함 → 아래 _POST 모양으로 판단
            continue
        text = re.sub(r"^[^A-Z0-9]*(?:BREAKING:\s*)?", "", text)
        p = _POST.match(text)
        if p:
            out.append({"id": int(pid.group(1)), "time": datetime.fromisoformat(tm.group(1)).astimezone(timezone.utc).isoformat(),
                        "name": p.group(1).strip(), "actual": p.group(2), "forecast": p.group(3).strip(),
                        "previous": p.group(4).strip()})
    return out


def _ids(page: str) -> list[int]:
    return [int(x) for x in re.findall(r'data-post="[^"/]+/(\d+)"', page)]


def load(path=None) -> dict:
    try:
        return json.loads((path or STORE).read_text())
    except (FileNotFoundError, ValueError):
        return {}


def collect(fetch=None, path=None, now: float | None = None, max_pages: int = MAX_PAGES) -> int:
    """최신 페이지부터 지난번 마지막 글까지 거슬러 읽어 저장. 새로 저장한 글 수를 돌려준다."""
    path, now = path or STORE, time.time() if now is None else now
    fetch = fetch or (lambda before: requests.get(CHANNEL + (f"?before={before}" if before else ""),
                                                 headers=_H, timeout=15).text)
    store = load(path)
    posts = {int(k): v for k, v in (store.get("posts") or {}).items()}
    last, before, added = store.get("last_id", 0), None, 0
    try:
        for _ in range(max_pages):
            page = fetch(before)
            ids = _ids(page)
            for p in parse(page):
                if p["id"] not in posts:
                    posts[p["id"]], added = p, added + 1
            if not ids or min(ids) <= last:
                break
            before = min(ids)
        store.pop("last_error", None)
    except Exception as e:
        store["last_error"] = f"{type(e).__name__}: {e}"[:200]
    cut = datetime.fromtimestamp(now, timezone.utc) - timedelta(days=KEEP_DAYS)
    posts = {k: v for k, v in posts.items() if datetime.fromisoformat(v["time"]) >= cut}
    if posts and "last_error" not in store:
        store["last_id"] = max(posts)
    store.update(posts={str(k): v for k, v in sorted(posts.items())}, last_run=now)
    path.write_text(json.dumps(store, ensure_ascii=False))
    return added


def _num(text: str | None) -> float | None:
    from data.consensus import parse_value
    return parse_value((text or "").replace(",", ""))


def _close(a: float | None, b: float | None) -> bool:
    """FF는 반올림해 적음 (2.4M ↔ 2.360M)."""
    return a is not None and b is not None and abs(a - b) <= 0.0051 + 0.02 * abs(b)


def ff_name(cur: str, title: str) -> str:
    """FF 이름 → 글 이름 모양: ('GBP', 'Retail Sales m/m') → 'UK RETAIL SALES MOM'."""
    words = [_FF_WORDS.get(w, w) for w in title.split()]
    name = " ".join(words).upper()
    first = name.split(" ", 1)[0]
    return name if first in COUNTRY.get(cur, set()) else f"{PREFIX.get(cur, '')} {name}".strip()


# 이름 비교에서 뺄 말 (주기·단계·흔한 꼬리) — 'Import Prices' ↔ 'EXPORT PRICES'처럼 핵심어가 다르면 걸러지게
STOP = {"MOM", "YOY", "QOQ", "FINAL", "FLASH", "PRELIM", "PRELIMINARY", "REVISED", "ADVANCE", "CHANGE", "CHG", "CHG.",
        "INDEX", "PRICES", "PRICE", "SA", "NSA", "THE", "OF", "AND", "RATE", "LEVEL", "1", "YR", "BCF"}
ALIAS = {"UOM": "MICHIGAN", "NATIONAL": "NATIONWIDE", "REFINANCING": "INTEREST", "MAIN": "INTEREST"}


_VOTES = re.compile(r"\d+-\d+-\d+")


def _words(name: str) -> list[str]:
    out = []
    for w in name.upper().replace("/", " ").split():
        w = ALIAS.get(w, w)
        if w not in STOP and not any(w in v for v in COUNTRY.values()):
            out.append(w)
    return out


def _same_word(a: str, b: str) -> bool:
    return a == b or (len(a) >= 4 and len(b) >= 4 and a[:4] == b[:4])  # ORDER~ORDERS, NATIONAL~NATIONWIDE


def _overlap(a: list[str], b: list[str]) -> tuple[float, bool]:
    """(겹치는 비율 = 공통 핵심어 / 짧은 쪽 개수, 양쪽 핵심어가 똑같은지)."""
    if not a or not b:
        return 0.0, False
    common = sum(any(_same_word(x, y) for y in b) for x in a)
    same = common == len(a) and all(any(_same_word(y, x) for x in a) for y in b)
    return common / min(len(a), len(b)), same


def match(cur: str, title: str, when: datetime, forecast: str | None, previous: str | None,
          posts: list[dict] | None = None) -> dict | None:
    """일정 1건에 맞는 글 {name, actual, …} (없으면 None). when은 시간대 있는 발표 시각.
    받아들이는 경우: 이전치·예상치 중 하나 이상 맞고 핵심어가 절반 이상 겹침, 또는 수치는 안 맞아도 핵심어가 똑같음."""
    if _VOTES.search(f"{forecast} {previous}"):  # BOE 표결 '5-0-4'는 글이 인상·동결·인하 따로라 맞추지 않음
        return None
    if posts is None:
        posts = list((load().get("posts") or {}).values())
    t = when.astimezone(timezone.utc)
    country = COUNTRY.get(cur, set())
    cands = [p for p in posts if t - EARLY <= datetime.fromisoformat(p["time"]) <= t + WINDOW
             and p["name"].split(" ", 1)[0] in country]
    if not cands:
        return None
    want, fc, prev = ff_name(cur, title), _num(forecast), _num(previous)
    ww = _words(want)

    def score(p):
        nums = 2 * _close(_num(p["previous"]), prev) + 2 * _close(_num(p["forecast"]), fc)
        ratio, same = _overlap(ww, _words(p["name"]))
        ok = (nums >= 2 and ratio >= 0.5) or (nums == 0 and same)
        return ok, nums, ratio, SequenceMatcher(None, want, p["name"]).ratio()

    best = max(cands, key=score)
    return best if score(best)[0] else None
