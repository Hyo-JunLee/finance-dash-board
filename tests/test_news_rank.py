"""뉴스 탭 잡기사 거르기·중요도 점수."""
import pandas as pd

from data import news_rank as nr


def test_is_junk():
    junk = ["Why is Eastman Kodak stock surging today?", "Stock Movers: Novartis, RWS, Acerinox",
            "Anthropic vs. Nvidia: Which Is the Better AI Stock to Own for the Next 5 Years?",
            "Indonesia stocks lower at close of trade; IDX Composite Index down 0.97%",
            "Youdao: 3 Key Takeaways for Long-Term Investors", "Prediction: SoundHound AI Will Be Worth This Much by 2027",
            "‘I’m so stressed’: My wife wants to buy a $450,000 home", "[포토]코스피, 5000선 턱걸이",
            "[표] 투자자별 매매동향(15일)", "외국환시세(12월15일·15:30 기준가)", "[인사] 우리은행",
            "한은 물가 분석부터 국민연금 리밸런싱 이슈까지 이시각 주요뉴스"]
    keep = ["Treasury yields steady as traders brace for wholesale inflation data",
            "Energy Shock, Fed’s Hawkish Policy Shift Fuel Dollar Strength",
            "Oracle stock jumps as Q2 earnings and revenue beat estimates",
            "Trump touts $500 billion India trade deal as 'one of the biggest ever.' Here are 3 big takeaways",
            "[외환] 원/달러 환율 22.1원 오른 1,344.4원(15:30 기준가)", "코픽스 2년11개월만에 최고 3.74%…3개월 연속 상승(종합)"]
    assert all(nr.is_junk(t) for t in junk), [t for t in junk if not nr.is_junk(t)]
    assert not any(nr.is_junk(t) for t in keep), [t for t in keep if nr.is_junk(t)]


def test_scores_prefer_coverage_tier_topic_issue_and_recency():
    now = pd.Timestamp("2026-12-15 18:00")
    df = pd.DataFrame([
        {"title": "Fed hike bets rise", "time": now, "group": 1, "group_sources": ["Reuters", "WSJ", "CNBC"],
         "group_topics": ["중앙은행"]},
        {"title": "Some company news", "time": now, "group": 2, "group_sources": ["Nasdaq"], "group_topics": ["증시"]},
        {"title": "Old Fed story", "time": now - pd.Timedelta(hours=20), "group": 3, "group_sources": ["Reuters"],
         "group_topics": ["중앙은행"]},
        {"title": "Issue headline", "time": now, "group": 4, "group_sources": ["Nasdaq"], "group_topics": ["증시"]},
    ])
    s = nr.scores(df, ["Issue headline"], now)
    assert s[0] == 3 + 2 + 2                     # 매체 3곳(+3) · 1등급(+2) · 중앙은행(+2)
    assert s[1] == 0.5 and s[2] == 4 - 5         # 20시간 전 → −5
    assert s[3] == 0.5 + 3                       # 오늘의 이슈 대표 기사
    assert list(s.sort_values(ascending=False).index) == [0, 3, 1, 2]
