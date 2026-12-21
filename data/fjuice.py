"""S&P Global 미국 PMI(제조업·서비스업·종합)를 FinancialJuice 공개 텔레그램 채널에서 발표 직후 받는다 (⚡ 속보용).

- S&P 공식 PMI 사이트(pmi.spglobal.com)는 요청이 몇 번 쌓이면 AWS WAF 차단 → 쓰지 않음 (우회 안 함)
- FinancialJuice 채널 웹 미리보기(t.me/s/financialjuice)는 차단 없이 열림. 발표 30초 안에 올라옴
  예 (2026-12-16 09:45 ET 예비치, 09:45:25~31에 올라옴 · S&P 공식 PDF 숫자와 같음):
  "US S&P SERVICES PMI FLASH ACTUAL 51.7 (FORECAST 54.4, PREVIOUS 53.8) $MACRO| FJ"
- 공식 발표처가 아니라 재전송 채널이므로: 공식 소스가 없는 S&P PMI에만, Nasdaq이 비어 있을 때만 쓰고 출처를 표시
- 확인: 글이 발표 시각 이후(WINDOW 안)에 올라왔고, 글의 PREVIOUS가 Nasdaq 이전치와 같을 때만 (Nasdaq 이전치가 비면 시각만)
- 발표 후 WINDOW 동안, 빈 행이 있을 때만 1분 간격 조회. 받은 값·몇 초 만에 받았는지(got_after_sec)를 .cache/fjuice_actuals.json에
"""
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

CHANNEL = "https://t.me/s/marketfeed"  # 2026-12-22: financialjuice 중계 채널이 멈춰 같은 글을 중계하는 marketfeed로 (fjuice_macro 참고)
STORE = config.CACHE_DIR / "fjuice_actuals.json"
WINDOW = timedelta(minutes=40)
NY = ZoneInfo("America/New_York")
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}
# Nasdaq 지표명(소문자) → 글 속 이름
NASDAQ = {"s&p global services pmi": "SERVICES", "s&p global manufacturing pmi": "MANUFACTURING",
          "s&p global composite pmi": "COMPOSITE"}
_POST = re.compile(r"US S&P (SERVICES|MANUFACTURING|COMPOSITE) PMI(?: FINAL)?( FLASH)?(?: FINAL)?\s+ACTUAL ([\d.]+)"
                   r"\s*\((?:FORECAST [^,)]*,\s*)?PREVIOUS ([\d.]+)\)")


def parse(page: str) -> list[dict]:
    """채널 웹 미리보기 HTML → [{kind, flash, actual, previous, time(UTC)}] (S&P 미국 PMI 글만)."""
    out = []
    for block in page.split('<div class="tgme_widget_message_wrap')[1:]:
        m = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', block, re.S)
        tm = re.search(r'<time datetime="([^"]+)"', block)
        if not m or not tm:
            continue
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(1))))
        p = _POST.search(text)
        if p:
            out.append({"kind": p.group(1), "flash": bool(p.group(2)), "actual": p.group(3), "previous": p.group(4),
                        "time": datetime.fromisoformat(tm.group(1))})
    return out


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, fetch=None) -> list[dict]:
    """Nasdaq S&P PMI 행이 비어 있으면 FinancialJuice 글 값으로 채운다 ("source": "FinancialJuice")."""
    from data.consensus import parse_value
    todo = []
    for x in rows:
        kind = NASDAQ.get((x.get("eventName") or "").strip().lower())
        gmt = (x.get("gmt") or "").strip()
        if not kind or ":" not in gmt or parse_value(x.get("actual")) is not None:
            continue
        h, mi = map(int, gmt.split(":"))
        todo.append((x, kind, datetime(release_day.year, release_day.month, release_day.day, h, mi, tzinfo=NY)))
    if not todo:
        return rows
    store = _load()
    vals = store.setdefault("values", {})
    key = lambda kind, t: f"{t.isoformat()}|{kind}"
    due = [(k, t) for _, k, t in todo if key(k, t) not in vals and t <= now <= t + WINDOW]
    if due and time.time() - store.get("last_query", 0) >= 60:
        store["last_query"] = time.time()
        try:
            page = fetch() if fetch else requests.get(CHANNEL, headers=_H, timeout=15).text
            posts = parse(page)
            for x, kind, t in todo:
                k = key(kind, t)
                if k in vals:
                    continue
                prev = parse_value(x.get("previous"))
                hit = [p for p in posts if p["kind"] == kind and t <= p["time"] <= t + WINDOW
                       and (prev is None or abs(float(p["previous"]) - prev) < 0.05)]
                if hit:
                    p = min(hit, key=lambda p: p["time"])
                    vals[k] = p["actual"]
                    store.setdefault("got_after_sec", {})[k] = round((now - t).total_seconds())
        except Exception as e:
            store["last_error"] = str(e)[:200]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    for x, kind, t in todo:
        if key(kind, t) in vals:
            x["actual"], x["source"] = vals[key(kind, t)], "FinancialJuice"
    return rows
