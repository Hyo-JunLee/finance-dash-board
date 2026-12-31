"""📜 FOMC 의사록: 피드에서 찾기 → 요약 → 전송 (늦게 깨도 7일 안이면 보냄, 옛 의사록은 안 보냄)."""
from datetime import datetime, timezone

from data import fomc_minutes as fm

FEED_XML = """<rss><channel>
<item><title>Minutes of the Federal Open Market Committee, December 8-9, 2026</title>
<link><![CDATA[https://www.federalreserve.gov/newsevents/pressreleases/monetary20261230a.htm]]></link>
<pubDate><![CDATA[Wed, 30 Dec 2026 19:00:00 GMT]]></pubDate></item>
<item><title>Federal Reserve issues FOMC statement</title>
<link><![CDATA[https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm]]></link>
<pubDate><![CDATA[Wed, 9 Dec 2026 19:00:00 GMT]]></pubDate></item>
<item><title>Minutes of the Federal Open Market Committee, October 27-28, 2026</title>
<link><![CDATA[https://www.federalreserve.gov/newsevents/pressreleases/monetary20261118a.htm]]></link>
<pubDate><![CDATA[Wed, 18 Nov 2026 19:00:00 GMT]]></pubDate></item>
</channel></rss>"""
RELEASE = '<a href="/monetarypolicy/fomcminutes20261209.htm">HTML</a>'
PAGE = ('<div id="article"><p>Participants observed that inflation remained elevated.</p>'
        '<p>Several participants noted upside risks.</p><p>Attendance Kevin Warsh, Chairman</p>'
        '<p>Someone, Economist</p></div><div id="lastUpdate"></div>')


def _get(url):
    return {fm.FEED: FEED_XML}.get(url) or (RELEASE if "pressreleases" in url else PAGE)


def test_parse_and_label():
    items = fm.parse_feed(FEED_XML)
    assert [fm.meeting_label(x["title"]) for x in items] == ["12/8~9 회의", "10/27~28 회의"]
    assert fm.minutes_url(RELEASE).endswith("fomcminutes20261209.htm")
    assert fm.body(PAGE).splitlines() == ["Participants observed that inflation remained elevated.",
                                          "Several participants noted upside risks."]
    assert fm.meeting_label("Minutes of the Federal Open Market Committee, April 30-May 1, 2024") == "4/30~5/1 회의"


def test_check_sends_recent_only_once(monkeypatch, tmp_path):
    monkeypatch.setattr(fm, "STORE", tmp_path / "m.json")
    seen = []
    ai = {"headline": "몇몇 위원 추가 인상 언급", "tone": "다소 매파적", "policy": "p", "points": ["a & b"],
          "quotes": [], "implication": "i"}
    monkeypatch.setattr(fm, "summarize", lambda label, text: (seen.append((label, text)), ai)[1])
    sent, ch = [], []
    now = datetime(2026, 12, 31, 7, 0, tzinfo=timezone.utc)  # 공개 12시간 뒤 (맥이 늦게 깸)
    rec = fm.check(send=sent.append, channel=ch.append, now=now, get=_get)
    assert rec and seen == [("12/8~9 회의", "Participants observed that inflation remained elevated.\n"
                                             "Several participants noted upside risks.")]
    assert sent[0].startswith("<b>FOMC 의사록 (12/8~9 회의) · 다소 매파적</b>\n\n<b>몇몇 위원 추가 인상 언급</b>")
    assert "<b>■ 핵심</b>\n- a &amp; b" in sent[0] and "📜" not in sent[0]
    assert ch[0].endswith("fomcminutes20261209.htm")
    assert fm.check(send=sent.append, channel=ch.append, now=now, get=_get) is None   # 다시 안 보냄
    assert len(sent) == 1 and len(seen) == 1                                           # 10월 것은 7일 지나 무시
