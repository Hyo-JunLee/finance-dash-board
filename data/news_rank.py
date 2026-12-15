"""뉴스 탭 중요도 정렬·잡기사 거르기 (규칙 기반, AI 없음).

- 잡기사: 개별 종목 칼럼·추천·급등 이유·나라별 지수 마감·개인 재무 상담 같은 제목 패턴 (주로 Nasdaq(Motley Fool)·
  Investing.com·MarketWatch), 국내는 [포토]·[표]·시세표·주요뉴스 모음·인사·부고
- 중요도 점수 (같은 사건 묶음 단위, 높을수록 위)
  · 같은 사건을 다룬 매체 수: 매체 하나 늘 때마다 +1.5 (최대 +6)
  · 매체: 로이터·블룸버그·WSJ·FT·연합인포맥스·중앙은행 +2, CNBC·연합뉴스·한국경제·MarketWatch·이데일리 +1
  · 주제: 금리·채권·중앙은행·물가·지표 +2, 환율·원자재·무역·관세·지정학 +1, 증시·반도체·AI +0.5 (묶음 주제 중 가장 큰 값)
  · 오늘의 이슈(AI 요약) 대표 기사가 든 묶음 +3
  · 시간: 1시간 지날 때마다 −0.25 (24시간 전 기사 −6)
"""
import re

import pandas as pd

JUNK = re.compile(
    r"(?i:^why (is|are|did|does|has|have) .*\b(stocks?|shares)\b"
    r"|should you (buy|sell)|is it (time|too late) to buy|\b(stocks?|shares) to (buy|own|watch|hold)\b"
    r"|better (ai |growth |dividend )?stock|\bbest .*\bstocks?\b|\bmillionaire\b|\bbuy the dip\b"
    r"|^stock movers|^\d+ (stocks?|reasons|things)\b|here'?s why|what (investors|you) need to know"
    r"|(higher|lower|mixed|flat) at close of trade|\bmotley fool\b|\bmy top\b|\bno-brainer\b|\bforever\b"
    r"|key takeaways for long-term investors|^prediction:|here'?s how much|could pay you|here'?s what (i|they)\b"
    r"|\bstock picks?\b|\bpicks climbing\b|check out this|^should you\b|what'?s going on\?"
    # MarketWatch 개인 재무 상담 칼럼 ('My wife wants…', '‘I’m so stressed’: …')
    r"|^[‘'\"]?i[’']m |^my (late |wife|husband|mother|father|sister|brother|parents|son|daughter|mom|dad))"
    # 국내: 사진·표·시세표·주요뉴스 모음·게시판·인사·부고 (내용은 다른 기사에 있음)
    r"|^\[(포토|사진|표|그래픽|게시판|인사|부고|부음|오늘의 일정|주요 일정)\]|이시각 주요뉴스|^외국환시세|^\[표\]")
TIER1 = {"Reuters", "Bloomberg", "WSJ", "FT", "연합인포맥스", "Fed", "ECB", "한국은행"}
TIER2 = {"CNBC", "연합뉴스", "한국경제", "MarketWatch", "이데일리"}
TOPIC_W = {"금리·채권": 2, "중앙은행": 2, "물가·지표": 2, "환율": 1, "원자재": 1, "무역·관세": 1, "지정학": 1,
           "증시": 0.5, "반도체·AI": 0.5}


def is_junk(title: str) -> bool:
    return bool(JUNK.search(title or ""))


def _key(title: str) -> str:
    return re.sub(r"\W", "", title or "").lower()


def scores(df: pd.DataFrame, issue_titles: list[str] = (), now: pd.Timestamp | None = None) -> pd.Series:
    """annotate된 뉴스(group·group_sources·group_topics 열) → 기사별 중요도 (같은 묶음은 매체 가산이 같음)."""
    if df.empty:
        return pd.Series(dtype=float)
    now = now or pd.Timestamp.now()
    keys = {_key(t) for t in issue_titles}
    hot = set(df.loc[df["title"].map(_key).isin(keys), "group"]) if keys else set()
    src = df["group_sources"].map(lambda s: min(1.5 * (len(s) - 1), 6))
    tier = df["group_sources"].map(lambda s: 2 if TIER1 & set(s) else 1 if TIER2 & set(s) else 0)
    topic = df["group_topics"].map(lambda ts: max((TOPIC_W.get(t, 0) for t in ts), default=0))
    issue = df["group"].isin(hot) * 3
    age = ((now - df["time"]).dt.total_seconds() / 3600).fillna(48).clip(lower=0)
    return src + tier + topic + issue - 0.25 * age
