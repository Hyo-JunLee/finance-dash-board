"""지역 연은 총재 연설: 각 연은 사이트 연설 목록에서 새 글을 찾아 연준 발언 판정(data/fed_comms.py)에 넘긴다.

- 대상 (2026-12-03 접속 확인, 원고가 공개되는 곳만):
  뉴욕(윌리엄스) · 리치먼드(바킨) · 댈러스(로건) · 샌프란시스코(데일리) · 클리블랜드(해맥) · 보스턴(콜린스, 원고 PDF)
- 제외: 시카고(연설 페이지에 원고 없음, 질의응답 위주), 필라델피아·애틀랜타·미니애폴리스(목록을 스크립트로 그림),
  세인트루이스·캔자스시티(자동 접속 시간 초과)
- 총재 연설만: 은행별 총재 경로·접두어로 거름 → 총재가 바뀌면 PRESIDENT 경로를 고쳐야 함
- 처음 실행 때는 지금 목록에 있는 글을 '이미 본 것'으로만 저장 (옛 연설이 한꺼번에 AI 판정·알림으로 가지 않게)
- 원고는 보통 연설 시각에 맞춰 올라옴 (예: 보스턴 PDF 'EMBARGOED UNTIL 9:10 A.M. … OR UPON DELIVERY').
  alerts.py가 10분마다 점검 → 원고 게시 후 최대 10분 + AI 판정 시간. 원고 없는 패널·인터뷰는 잡히지 않음
"""
import html
import json
import re
import zlib
from datetime import date, datetime, timedelta
from urllib.parse import urljoin

import requests

import config

SEEN = config.CACHE_DIR / "fed_regional_seen.json"
DAYS = 10  # 이보다 오래된 글은 새 글로 보지 않음
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}
# 은행 → (연설 목록, 총재 링크 정규식(날짜 그룹), 총재 성, 한글 은행명)
BANKS = {
    "ny": ("https://www.newyorkfed.org/newsevents/speeches",
           r"/newsevents/speeches/\d{4}/wil(\d{2})(\d{2})(\d{2})\b", "Williams", "뉴욕"),
    "richmond": ("https://www.richmondfed.org/press_room/speeches",
                 r"/press_room/speeches/thomas_i_barkin/\d{4}/barkin_speech_(\d{4})(\d{2})(\d{2})\b", "Barkin", "리치먼드"),
    "dallas": ("https://www.dallasfed.org/news/speeches/logan",
               r"/news/speeches/logan/\d{4}/lkl(\d{2})(\d{2})(\d{2})\b", "Logan", "댈러스"),
    "sf": ("https://www.frbsf.org/news-and-media/speeches/mary-c-daly/",
           r"/speeches/mary-c-daly/(\d{4})/(\d{2})/[\w-]+/?", "Daly", "샌프란시스코"),
    "cleveland": ("https://www.clevelandfed.org/collections/speeches",
                  r"/collections/speeches/\d{4}/sp-(\d{4})(\d{2})(\d{2})-[\w-]+", "Hammack", "클리블랜드"),
    "boston": ("https://www.bostonfed.org/news-and-events/speeches.aspx",
               r"/news-and-events/speeches/(\d{4})/[\w-]+\.aspx", "Collins", "보스턴"),
}


def _get(url: str, binary: bool = False):
    r = requests.get(url, headers=_H, timeout=25)
    r.raise_for_status()
    return r.content if binary else r.content.decode("utf-8", "ignore")


def _text(fragment: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment))).strip()


def _when(groups: tuple[str, ...]) -> date | None:
    """링크 속 날짜 → date. (yy,mm,dd) · (yyyy,mm,dd) · (yyyy,mm) · (yyyy) 모두 받음 (일 모르면 1일)."""
    g = [int(x) for x in groups if x]
    if not g:
        return None
    y = g[0] + 2000 if g[0] < 100 else g[0]
    try:
        return date(y, g[1] if len(g) > 1 else 1, g[2] if len(g) > 2 else 1)
    except ValueError:
        return None


def parse_list(bank: str, page: str) -> list[dict]:
    """연설 목록 HTML → [{bank, speaker, title, link, day}] (총재 것만, 링크 중복 제거)."""
    url, pat, surname, _ = BANKS[bank]
    out, seen = [], set()
    for href, inner in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', page, re.S):
        m = re.search(pat, href)
        title = _text(inner)
        if not m or len(title) < 8:
            continue
        link = urljoin(url, href.split("#")[0])
        if link in seen:
            continue
        seen.add(link)
        title = re.sub(rf"^{surname}:\s*", "", title)  # 뉴욕: 'Williams: 제목'
        out.append({"bank": bank, "speaker": surname, "title": title, "link": link, "day": _when(m.groups()),
                    "prec": len([g for g in m.groups() if g])})  # 3 = 연·월·일, 2 = 연·월(샌프란시스코), 1 = 연(보스턴)
    return out


def pdf_text(data: bytes) -> str:
    """PDF 본문 글자 (압축 스트림의 문자열만, 라이브러리 없이). 연설 원고처럼 단순한 PDF용."""
    out = []
    for m in re.finditer(rb"stream\r?\n", data):
        end = data.find(b"endstream", m.end())
        try:
            d = zlib.decompress(data[m.end():end].rstrip(b"\r\n"))
        except Exception:
            continue
        if b"TJ" in d or b"Tj" in d:
            out.append(b"".join(re.findall(rb"\(((?:[^()\\]|\\.)*)\)", d)))
    t = b" ".join(out).decode("latin-1")
    t = re.sub(r"\\(\d{3})", lambda x: chr(int(x.group(1), 8)), t).replace("\\(", "(").replace("\\)", ")")
    return re.sub(r"[ \t]+", " ", t).strip()


def speech_text(item: dict, limit: int = 30000) -> str:
    """연설 원고 본문. 보스턴은 페이지의 원고 PDF, 나머지는 페이지 문단 (첫 긴 문단부터). 짧으면 빈 문자열."""
    page = _get(item["link"])
    pdf = re.search(r'href="([^"]+?-text\.pdf)"', page) or re.search(r'href="([^"]+?\.pdf)"', page)
    if item["bank"] == "boston":  # 원고는 PDF, 총재 원고만 (경로에 /collins/) — 직원 연설은 빈 문자열
        if not pdf or "/collins/" not in pdf.group(1).lower():
            return ""
        text = pdf_text(_get(urljoin(item["link"], pdf.group(1)), binary=True))
    else:
        paras = [p for p in (_text(x) for x in re.findall(r"<p[^>]*>(.*?)</p>", page, re.S)) if len(p) > 40]
        # 첫 '문장으로 된' 긴 문단부터 (사이트 메뉴가 긴 한 문단으로 잡히는 경우 제외: 마침표 문장 2개 이상)
        start = next((i for i, p in enumerate(paras) if len(p) > 200 and len(re.findall(r"[a-z]\. [A-Z]", p)) >= 2), 0)
        text = "\n\n".join(paras[start:])
    return text[:limit] if len(text) >= 1500 else ""  # 원고 없는 행사 안내는 판정하지 않음


def mark_seen(link: str) -> None:
    """원고가 없는 글 등 다시 볼 필요 없는 링크를 본 것으로."""
    seen = _load_seen() or set()
    SEEN.write_text(json.dumps(sorted(seen | {link})))


def _load_seen() -> set[str] | None:
    try:
        return set(json.loads(SEEN.read_text()))
    except Exception:
        return None


def recent(today: date | None = None, fetch=None) -> list[dict]:
    """새 총재 연설 (fed_comms.recent_speeches 형식). 처음 실행이면 지금 목록을 본 것으로만 저장하고 빈 목록."""
    today = today or date.today()
    items = []
    for bank, (url, *_rest) in BANKS.items():
        try:
            items += parse_list(bank, fetch(url) if fetch else _get(url))
        except Exception:
            continue
    seen = _load_seen()
    if seen is None:
        SEEN.write_text(json.dumps(sorted(i["link"] for i in items)))
        return []
    out = []
    for i in items:
        d, start = i["day"], today - timedelta(days=DAYS)
        if i["link"] in seen or not d:
            continue
        key = {3: lambda x: (x.year, x.month, x.day), 2: lambda x: (x.year, x.month), 1: lambda x: (x.year,)}[min(i["prec"], 3)]
        if not (key(start) <= key(d) <= key(today)):  # 최근 DAYS일 안 (아는 정밀도까지만 비교), 미래(예정 행사) 제외
            continue
        name = BANKS[i["bank"]][3]
        out.append({"speaker": i["speaker"], "title": i["title"], "link": i["link"], "kind": "연설",
                    "venue": f"{name} 연은", "bank": i["bank"],
                    "time": datetime.now().replace(second=0, microsecond=0).isoformat(timespec="minutes")})
    return out
