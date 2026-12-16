"""연준 인사 발언 텔레그램: ■ 제목 + '- 요점' 목록."""
from data import fed_comms as fc


def test_speech_title_regional_and_board():
    s = {"speaker": "Goolsbee", "speaker_ko": "시카고 연은 굴스비 총재", "venue": "시카고 연은", "bank": "chi", "kind": "연설"}
    assert fc.speech_title(s) == "굴스비 시카고 연은 총재 연설"
    assert fc.speech_title({"speaker": "Waller", "speaker_ko": "월러 이사", "venue": "Speech At …", "kind": "연설"}) == "월러 이사 연설"


def test_speech_telegram_points_and_fallback():
    s = {"speaker": "Goolsbee", "speaker_ko": "시카고 연은 굴스비 총재", "venue": "시카고 연은", "bank": "chi", "kind": "연설",
         "headline": "h", "policy_relevant": True, "stance": 1, "summary": ["요약임."], "points": ['성장은 견고하지만 "문제는 인플레이션"이라고 함', "R&D 투자가 늘었다고 봄"]}
    t = fc.speech_telegram(s)
    assert t == ('<b>■ 굴스비 시카고 연은 총재 연설 · 다소 매파 (+1)</b>\n\n- 성장은 견고하지만 "문제는 인플레이션"이라고 함\n'
                 "- R&amp;D 투자가 늘었다고 봄")
    assert fc.speech_telegram({**s, "points": []}).endswith("\n- 요약임.")
    assert "· 판정 보류</b>" in fc.speech_telegram({**s, "stance_unverified": True})
