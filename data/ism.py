"""ISM 제조업·서비스업 PMI를 ISM 공식 보도자료(PR Newswire)에서 발표 직후 직접 받는다.

- ISM 홈페이지는 자동 접속을 막지만, ISM은 같은 보도자료를 PR Newswire에 발표 정각(미 동부 10:00)에 올린다
  제목 예: "Manufacturing PMI® at 55.4%; November 2026 ISM® Manufacturing PMI® Report"
- Nasdaq 캘린더가 ISM 실제치를 30분 넘게 비워 두는 경우가 있어(2026-12-01) 빈 행을 이 값으로 채운다
- 발표 후 WINDOW 동안, 빈 행이 있을 때만 1분 간격으로 조회. 받은 값은 .cache/ism_actuals.json에 영구 저장
- 기준월 확인: 발표월 − 1과 제목의 월이 같을 때만 사용
"""
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

NEWSROOM = "https://www.prnewswire.com/news/institute-for-supply-management/"
STORE = config.CACHE_DIR / "ism_actuals.json"
WINDOW = timedelta(minutes=90)
NY = ZoneInfo("America/New_York")
# Nasdaq 지표명(소문자) → 보도자료 종류
NASDAQ = {"ism manufacturing pmi": "Manufacturing", "ism non-manufacturing pmi": "Services",
          "ism services pmi": "Services"}
_MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                       "September", "October", "November", "December"], 1)}
_TITLE = re.compile(r"(Manufacturing|Services) PMI\S{0,3} at ([\d.]+)%;\s*(\w+) (\d{4}) ISM\S{0,3} \1 PMI\S{0,3} Report")  # ®가 깨져 와도 매칭
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}


def parse(page: str) -> dict[str, str]:
    """보도자료 목록 HTML → {'Manufacturing|2026-11': '55.4', ...}."""
    out = {}
    for kind, value, month, year in _TITLE.findall(html.unescape(page)):
        if month in _MONTHS:
            out.setdefault(f"{kind}|{int(year)}-{_MONTHS[month]:02d}", value)
    return out


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, fetch=None) -> list[dict]:
    """Nasdaq 행 중 ISM PMI인데 실제치가 빈 것을 보도자료 값으로 채운다 (채운 행엔 "source": "ISM")."""
    from data.consensus import parse_value
    todo = []
    for x in rows:
        kind = NASDAQ.get((x.get("eventName") or "").strip().lower())
        gmt = (x.get("gmt") or "").strip()
        if not kind or parse_value(x.get("actual")) is not None or ":" not in gmt:
            continue
        h, m = map(int, gmt.split(":"))
        t = datetime(release_day.year, release_day.month, release_day.day, h, m, tzinfo=NY)
        ref = (release_day.year, release_day.month - 1) if release_day.month > 1 else (release_day.year - 1, 12)
        todo.append((x, t, f"{kind}|{ref[0]}-{ref[1]:02d}"))
    if not todo:
        return rows
    store = _load()
    vals = store.setdefault("values", {})
    due = [k for _, t, k in todo if k not in vals and t <= now <= t + WINDOW]
    if due and time.time() - store.get("last_query", 0) >= 60:
        store["last_query"] = time.time()
        try:
            page = fetch() if fetch else requests.get(NEWSROOM, headers=_H, timeout=15).content.decode("utf-8", "ignore")
            vals.update({k: v for k, v in parse(page).items() if k in due})
        except Exception as e:
            store["last_error"] = str(e)[:200]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    for x, t, k in todo:
        if k in vals:
            x["actual"], x["source"] = vals[k], "ISM"
    return rows


# ── 발표 즉시 해석용 세부 항목 (data/release_insight.detail_reaction) ──────────
# 보도자료 본문의 'AT A GLANCE' 표: 지수 이름 뒤 첫 세 숫자 = 이번 달 · 지난달 · 변화 (2026-12 제조업·서비스업 확인)
SUB = {
    "Manufacturing": [("Manufacturing PMI", "PMI"), ("New Orders", "신규주문"), ("Production", "생산"),
                      ("Employment", "고용"), ("Supplier Deliveries", "공급업체 배송(높을수록 지연)"),
                      ("Inventories", "재고"), ("Customers' Inventories", "고객 재고"), ("Prices", "가격"),
                      ("Backlog of Orders", "수주잔고"), ("New Export Orders", "신규 수출주문"), ("Imports", "수입")],
    "Services": [("Services PMI", "PMI"), ("Business Activity/ Production", "사업활동"), ("New Orders", "신규주문"),
                 ("Employment", "고용"), ("Supplier Deliveries", "공급업체 배송(높을수록 지연)"), ("Inventories", "재고"),
                 ("Prices", "가격"), ("Backlog of Orders", "수주잔고"), ("New Export Orders", "신규 수출주문"),
                 ("Imports", "수입")],
}
_ARTICLE = r'href="([^"]*{kind}-pmi-at-[^"]*-{month}-{year}-ism-{kind}-pmi-report-\d+\.html)"'


def glance(page: str, kind: str) -> list[tuple[str, float, float]]:
    """보도자료 HTML → [(한글 이름, 이번 달, 지난달)] ('AT A GLANCE' 표, 못 찾은 지수는 빠짐)."""
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))
    i = t.find("AT A GLANCE")
    if i < 0:
        return []
    t = t[i:i + 3000].replace("®", "").replace(" ,", ",")
    out = []
    for en, ko in SUB[kind]:
        m = re.search(re.escape(en) + r"\s+(\d+(?:\.\d+)?)\s+(\d+(?:\.\d+)?)\s+[+-]?\d", re.sub(r"\s+", " ", t))
        if m:
            out.append((ko, float(m.group(1)), float(m.group(2))))
    return out


def detail_lines(t: datetime, events: list[str], fetch=None) -> list[str]:
    """ISM 발표 묶음 → 하위지수 줄. 이번 달 보도자료를 아직 못 찾으면 빈 목록. fetch(url) → HTML (테스트용)."""
    kinds = {NASDAQ[e.strip().lower()] for e in events if e.strip().lower() in NASDAQ}
    if not kinds:
        return []
    get = fetch or (lambda u: requests.get(u, headers=_H, timeout=15).content.decode("utf-8", "ignore"))
    ref = (t.year, t.month - 1) if t.month > 1 else (t.year - 1, 12)
    month = [m for m, i in _MONTHS.items() if i == ref[1]][0].lower()
    news = get(NEWSROOM)
    lines = []
    for kind in sorted(kinds):
        m = re.search(_ARTICLE.format(kind=kind.lower(), month=month, year=ref[0]), news)
        if not m:
            continue
        url = m.group(1) if m.group(1).startswith("http") else "https://www.prnewswire.com" + m.group(1)
        rows = glance(get(url), kind)
        if rows:
            name = "제조업" if kind == "Manufacturing" else "서비스업"
            lines += [f"ISM {name} 하위지수 ({ref[1]}월, 50 위 = 확장 · 이번 달 (지난달)):"]
            lines += [f"- {ko}: {now:.1f} ({prev:.1f})" for ko, now, prev in rows]
    return lines
