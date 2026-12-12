"""뉴스로 본 연준 인사 발언: 원고가 없는 질의응답·인터뷰·패널 발언을 뉴스 제목으로 모은다.

- 왜: 연설 원고 수집(data/fed_comms.py · data/fed_regional.py)은 원고가 게시된 연설만 잡음.
  시카고(굴스비)는 연설 페이지에 원고 없이 'Q&A 진행' 안내만 있고, 애틀랜타는 목록을 스크립트로 그려 못 읽음
  (2026-12-12 확인). 바킨 12/11 발언처럼 원고 없는 질의응답도 빠짐 → 뉴스 제목으로 보완.
- 출처: 구글 뉴스 검색 RSS (연준 인사 성 + 'Fed', 최근 3일). 제목·매체·시각만 쓰고 AI 성향 판정은 하지 않음
  (제목은 기자의 요약이라 원문 근거 확인이 안 됨).
- 걸러내기: 통화정책·경제 단어가 제목에 있을 때만 (소송·인사 문제 등 제외).
  흔한 성(Cook·Williams·Collins·Barr·Daly·Logan)은 제목에 'Fed'가 있어야 그 사람으로 봄 (예: 애플 팀 쿡).
- 애틀랜타 연은 총재는 이름을 확인하지 못해 아직 대상에 없음.
"""
import html
import re
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

KST = ZoneInfo("Asia/Seoul")
ET = ZoneInfo("America/New_York")
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}

# 성 → (한글 이름, 직책). 지역 연은은 '○○ 연은 총재'
PEOPLE = {
    "Warsh": ("워시", "의장"), "Jefferson": ("제퍼슨", "부의장"), "Bowman": ("보먼", "감독 담당 부의장"),
    "Waller": ("월러", "이사"), "Barr": ("바", "이사"), "Cook": ("쿡", "이사"), "Miran": ("미란", "이사"),
    "Williams": ("윌리엄스", "뉴욕 연은 총재"), "Barkin": ("바킨", "리치먼드 연은 총재"),
    "Logan": ("로건", "댈러스 연은 총재"), "Daly": ("데일리", "샌프란시스코 연은 총재"),
    "Hammack": ("해맥", "클리블랜드 연은 총재"), "Collins": ("콜린스", "보스턴 연은 총재"),
    "Goolsbee": ("굴스비", "시카고 연은 총재"), "Paulson": ("폴슨", "필라델피아 연은 총재"),
    "Kashkari": ("카시카리", "미니애폴리스 연은 총재"), "Musalem": ("무살렘", "세인트루이스 연은 총재"),
    "Schmid": ("슈미드", "캔자스시티 연은 총재"),
}
COMMON = {"Cook", "Williams", "Collins", "Barr", "Daly", "Logan"}  # 제목에 Fed가 있어야 인정
_FED = re.compile(r"\bFed\b|\bFederal Reserve\b|\bFOMC\b")
_POLICY = re.compile(r"\brates?\b|\bhikes?\b|\bcuts?\b|inflation|\bprices?\b|polic|econom|labor|\bjobs?\b|employ|"
                     r"\bwages?\b|tariff|yield|balance sheet|hawk|dov(e|ish)|outlook|growth|recession|tighten|"
                     r"\beas(e|ing)\b|neutral|credibility|\bFOMC\b", re.I)
_SUFFIX = re.compile(r"\s+-\s+([^-]{2,60})$")  # 구글 뉴스 제목 끝의 ' - 매체'


def feed_url(days: int = 3) -> str:
    q = "Fed (" + " OR ".join(PEOPLE) + f") when:{days}d"
    return "https://news.google.com/rss/search?q=" + quote(q) + "&hl=en-US&gl=US&ceid=US:en"


def parse_feed(xml: str) -> list[dict]:
    """RSS → [{title, source, link, time(KST naive)}]."""
    out = []
    for it in re.findall(r"<item>(.*?)</item>", xml, re.S):
        def tag(k):
            m = re.search(rf"<{k}[^>]*>(.*?)</{k}>", it, re.S)
            return html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", m.group(1)).strip()) if m else ""
        title, source = tag("title"), tag("source")
        m = _SUFFIX.search(title)
        if m:
            source = source or m.group(1).strip()
            title = title[:m.start()].strip()
        try:
            when = parsedate_to_datetime(tag("pubDate")).astimezone(KST).replace(tzinfo=None)
        except (TypeError, ValueError):
            continue
        out.append({"title": title, "source": source, "link": tag("link"), "time": when})
    return out


def speakers(title: str) -> list[str]:
    """제목에 나온 연준 인사 성 (등장 순서). 흔한 성은 'Fed'가 같이 있어야."""
    fed = bool(_FED.search(title))
    found = []
    for m in re.finditer(r"\b([A-Z][a-z]+)(?:['’]s)?\b", title):
        name = m.group(1)
        if name in PEOPLE and name not in found and (fed or name not in COMMON):
            found.append(name)
    return found


def is_policy(title: str) -> bool:
    return bool(_POLICY.search(title))


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", t.lower().replace("’", "'"))[:70]


def group(items: list[dict], now: datetime | None = None, days: int = 3, per: int = 4) -> list[dict]:
    """사람·날짜별로 묶음. 날짜는 미국 동부 기준(발언이 나온 현지 날짜: 한국 새벽 기사도 전날 발언). 최근 것부터.
    [{speaker, name_ko, role, day, last, count, heads:[...]}]"""
    now = now or datetime.now()
    cut = now - timedelta(days=days)
    groups: dict[tuple, dict] = {}
    for it in sorted(items, key=lambda x: x["time"], reverse=True):
        if it["time"] < cut or it["time"] > now + timedelta(hours=1) or not is_policy(it["title"]):
            continue
        for sp in speakers(it["title"]):
            day = it["time"].replace(tzinfo=KST).astimezone(ET).date()
            key = (sp, day)
            g = groups.setdefault(key, {"speaker": sp, "name_ko": PEOPLE[sp][0], "role": PEOPLE[sp][1],
                                        "day": day, "last": it["time"], "heads": [], "_seen": set(),
                                        "count": 0})
            n = _norm(it["title"])
            if n in g["_seen"]:
                continue
            g["_seen"].add(n)
            g["count"] += 1
            if len(g["heads"]) < per:
                g["heads"].append(it)
    out = sorted(groups.values(), key=lambda g: g["last"], reverse=True)
    for g in out:
        g.pop("_seen")
    return out


def fetch(days: int = 3) -> list[dict]:
    r = requests.get(feed_url(days), headers=_H, timeout=20)
    r.raise_for_status()
    return parse_feed(r.text)


def recent(days: int = 3, now: datetime | None = None) -> list[dict]:
    return group(fetch(days), now=now, days=days)
