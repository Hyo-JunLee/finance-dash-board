from datetime import datetime

from data import fed_remarks as fr

XML = """<rss><channel>
<item><title>Fed's Goolsbee: Inflation at best stalled out - FXStreet</title><link>https://x/1</link>
<pubDate>Fri, 11 Dec 2026 14:59:00 GMT</pubDate><source url="https://fxstreet.com">FXStreet</source></item>
<item><title>Goolsbee warns inflation may prompt Fed to get aggressive - Bond Buyer</title><link>https://x/2</link>
<pubDate>Fri, 11 Dec 2026 21:15:00 GMT</pubDate></item>
<item><title>Fed's Cook says White House hearing is an 'ambush' - PBS</title><link>https://x/3</link>
<pubDate>Fri, 11 Dec 2026 19:00:00 GMT</pubDate></item>
<item><title>Tim Cook says Apple prices will rise - CNBC</title><link>https://x/4</link>
<pubDate>Fri, 11 Dec 2026 19:00:00 GMT</pubDate></item>
<item><title>Fed's Goolsbee worries inflation is 'getting worse'; Waller presses case for more hikes - CNBC</title>
<link>https://x/5</link><pubDate>Fri, 11 Dec 2026 16:11:00 GMT</pubDate></item>
</channel></rss>"""


def test_parse_feed_splits_source_and_converts_to_kst():
    items = fr.parse_feed(XML)
    assert items[0]["title"] == "Fed's Goolsbee: Inflation at best stalled out"
    assert items[0]["source"] == "FXStreet"
    assert items[1]["source"] == "Bond Buyer"
    assert items[0]["time"] == datetime(2026, 12, 11, 23, 59)


def test_speakers_needs_fed_for_common_names():
    assert fr.speakers("Tim Cook says Apple prices will rise") == []
    assert fr.speakers("Cook: Fed still needs two or three hikes") == ["Cook"]
    assert fr.speakers("Goolsbee warns inflation rising") == ["Goolsbee"]
    assert fr.speakers("Fed's Goolsbee worries; Waller presses case") == ["Goolsbee", "Waller"]


def test_group_filters_non_policy_and_uses_us_date():
    groups = fr.group(fr.parse_feed(XML), now=datetime(2026, 12, 12, 12, 0))
    who = {(g["speaker"], str(g["day"])) for g in groups}
    # 한국 시각 12/12 06:15 기사(미국 12/11)와 12/11 23:59 기사가 같은 미국 12/11로 묶임
    assert ("Goolsbee", "2026-12-11") in who and ("Waller", "2026-12-11") in who
    assert not any(g["speaker"] == "Cook" for g in groups)  # 소송 기사·애플 쿡 제외
    goolsbee = next(g for g in groups if g["speaker"] == "Goolsbee")
    assert goolsbee["count"] == 3
