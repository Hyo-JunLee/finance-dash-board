"""AI 요약 따라잡기: 회차 계산과 미완료 작업 판단."""
import os
from datetime import datetime

import summarize as sm


def test_due_slot():
    assert sm.due_slot(datetime(2026, 11, 25, 20, 11)) == datetime(2026, 11, 25, 16, 0)
    assert sm.due_slot(datetime(2026, 11, 25, 9, 0)) == datetime(2026, 11, 25, 8, 30)
    assert sm.due_slot(datetime(2026, 11, 25, 7, 0)) == datetime(2026, 11, 24, 16, 0)


def test_bond_view_not_in_daily_slots():  # 주간 정기·이벤트 때만 (data/bond_view_schedule.py)
    assert sm.summarize_bond_view not in sm.slot_jobs(datetime(2026, 11, 25, 8, 30))
    assert sm.summarize_bond_view not in sm.slot_jobs(datetime(2026, 11, 25, 16, 0))


def test_pending_jobs_by_file_time(tmp_path, monkeypatch):
    slot = datetime(2026, 11, 25, 16, 0)
    files = {}
    for name, when in (("summarize_telegram", datetime(2026, 11, 25, 20, 15)),   # 회차 후 갱신 → 완료
                       ("summarize_news", datetime(2026, 11, 25, 8, 41))):      # 아침 것 그대로 → 미완료
        f = tmp_path / f"{name}.json"
        f.write_text("{}")
        os.utime(f, (when.timestamp(), when.timestamp()))
        files[name] = f
    files["summarize_buyside"] = tmp_path / "missing.json"                       # 파일 없음 → 미완료
    monkeypatch.setattr(sm, "JOB_FILES", files)
    jobs = [sm.summarize_telegram, sm.summarize_news, sm.summarize_buyside]
    assert sm.pending_jobs(slot, jobs) == [sm.summarize_news, sm.summarize_buyside]


def test_company_news_morning_only():
    assert sm.summarize_company_news in sm.slot_jobs(datetime(2026, 12, 1, 8, 30))
    assert sm.summarize_company_news not in sm.slot_jobs(datetime(2026, 12, 1, 16, 0))


def test_company_news_post_filter():
    posts = [
        {"handle": "hanaglobalbottomup", "text": "[하나 글로벌 기업분석 데일리 뉴스]\n12/1 하나증권\nNvidia ..."},
        {"handle": "hanaglobalbottomup", "text": "하나증권 중국기업분석\n\n[중국 Spot News]\n▶북방화창"},
        {"handle": "hanaglobalbottomup", "text": "◈하나증권 해외주식분석◈\n\n★ 리포트\n▶ 자료: https://..."},
        {"handle": "Samsung_Global_AI_SW", "text": "엔비디아, 수출통제 준수 프로그램 강화"},
        {"handle": "Samsung_Global_AI_SW", "text": ""},
    ]
    kept = sm.company_news_posts(posts)
    assert [p["text"].split("\n")[0] for p in kept] == ["[하나 글로벌 기업분석 데일리 뉴스]", "엔비디아, 수출통제 준수 프로그램 강화"]


def test_clean_tickers():
    assert sm.clean_tickers([" nvda", "BRK.B", "NVDA", "오픈AI", "9988.HK", "A", "B", "C"]) == ["NVDA", "BRK-B", "A", "B"]


def test_run_claude_rejects_placeholder(monkeypatch):
    # 2026-12-03: 형식만 맞춘 'placeholder' 결과가 직전 바이사이드 요약을 덮어씀 → 실패로 처리해야 함
    import json
    import subprocess

    import pytest

    import summarize

    def fake_run(out):
        return lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=json.dumps(out), stderr="")
    monkeypatch.setattr(summarize.subprocess, "run", fake_run({"structured_output": {"headline": "placeholder", "views": []}}))
    with pytest.raises(RuntimeError):
        summarize.run_claude("s", {}, "t", "i")
    ok = {"structured_output": {"headline": "연준 긴축이 텀 프리미엄을 키우는 국면", "views": []}}
    monkeypatch.setattr(summarize.subprocess, "run", fake_run(ok))
    assert summarize.run_claude("s", {}, "t", "i")[0]["headline"].startswith("연준")


def test_run_claude_retries_once_on_bad_json(monkeypatch, tmp_path):
    # 2026-12-05: 10년물 판단이 'Retry with valid JSON'으로 exit 1 → 곧바로 한 번 더, 실패 전문은 파일에
    import json
    import subprocess

    import pytest

    import summarize
    monkeypatch.setattr(summarize, "ERROR_LOG", tmp_path / "claude_errors.log")
    bad = subprocess.CompletedProcess([], 1, stdout='{"errors":["... Retry with valid JSON."]}', stderr="")
    good = subprocess.CompletedProcess([], 0, stdout=json.dumps({"structured_output": {"headline": "연준 긴축이 텀 프리미엄을 키움"}}), stderr="")
    calls = []

    def seq(results):
        def run(*a, **k):
            calls.append(1)
            return results[len(calls) - 1]
        return run
    monkeypatch.setattr(summarize.subprocess, "run", seq([bad, good]))
    assert summarize.run_claude("s", {}, "t", "i")[0]["headline"].startswith("연준")
    assert len(calls) == 2 and "Retry with valid JSON" in (tmp_path / "claude_errors.log").read_text()
    calls.clear()  # 두 번 다 깨지면 실패 (세 번째는 안 함)
    monkeypatch.setattr(summarize.subprocess, "run", seq([bad, bad, good]))
    with pytest.raises(RuntimeError):
        summarize.run_claude("s", {}, "t", "i")
    assert len(calls) == 2
    calls.clear()  # JSON 문제가 아닌 실패는 다시 하지 않음
    other = subprocess.CompletedProcess([], 1, stdout="", stderr="rate limit")
    monkeypatch.setattr(summarize.subprocess, "run", seq([other, good]))
    with pytest.raises(RuntimeError):
        summarize.run_claude("s", {}, "t", "i")
    assert len(calls) == 1


def test_news_extra_slots(tmp_path, monkeypatch):
    allslots = sm.SLOTS + sm.NEWS_SLOTS
    assert sm.due_slot(datetime(2026, 12, 15, 12, 5), allslots) == datetime(2026, 12, 15, 12, 0)
    assert sm.due_slot(datetime(2026, 12, 16, 7, 0), allslots) == datetime(2026, 12, 15, 22, 0)
    assert sm.due_slot(datetime(2026, 12, 15, 12, 5)) == datetime(2026, 12, 15, 8, 30)   # 전체 회차는 그대로
    f = tmp_path / "news.json"
    f.write_text("{}")
    t = datetime(2026, 12, 15, 8, 31).timestamp()
    os.utime(f, (t, t))
    monkeypatch.setattr(sm, "JOB_FILES", {"summarize_news_extra": f})
    monkeypatch.setattr(sm, "NEWS_SKIP_STATE", tmp_path / "skip.json")
    slot = datetime(2026, 12, 15, 12, 0)
    assert sm.pending_jobs(slot, [sm.summarize_news_extra]) == [sm.summarize_news_extra]
    (tmp_path / "skip.json").write_text('{"slot": "2026-12-15T12:00"}')                # 새 기사 적어 건너뜀
    assert sm.pending_jobs(slot, [sm.summarize_news_extra]) == []


def test_new_since_last(tmp_path, monkeypatch):
    import pandas as pd
    f = tmp_path / "n.json"
    f.write_text('{"generated_at": "2026-12-15 08:30"}')
    monkeypatch.setattr(sm.config, "NEWS_SUMMARY_FILE", f)
    news = pd.DataFrame({"time": pd.to_datetime(["2026-12-15 08:00", "2026-12-15 09:00", "2026-12-15 11:00"])})
    assert sm.new_since_last(news) == 2
    monkeypatch.setattr(sm.config, "NEWS_SUMMARY_FILE", tmp_path / "none.json")
    assert sm.new_since_last(news) is None


def test_overnight_slot_weekdays_and_window():
    """밤사이 정리: 화~토 00:00·06:30 (미국 월~금 장), 회차 3시간 안에만."""
    from datetime import datetime
    import summarize as S
    assert S.overnight_slot(datetime(2026, 12, 22, 0, 5)) == datetime(2026, 12, 22, 0, 0)    # 화 00:05
    assert S.overnight_slot(datetime(2026, 12, 22, 6, 40)) == datetime(2026, 12, 22, 6, 30)  # 화 06:40
    assert S.overnight_slot(datetime(2026, 12, 22, 9, 40)) is None                           # 3시간 지남
    assert S.overnight_slot(datetime(2026, 12, 21, 0, 5)) is None                            # 월 = 미국 일요일 밤
    assert S.overnight_slot(datetime(2026, 12, 19, 6, 35)) == datetime(2026, 12, 19, 6, 30)  # 토 = 미국 금요일 장
    assert S.overnight_slot(datetime(2026, 12, 26, 0, 5)) is None                            # 미국 12/25 성탄절 휴장
    assert S.overnight_slot(datetime(2026, 12, 26, 6, 35)) is None
    assert S.overnight_slot(datetime(2026, 12, 25, 6, 35)) == datetime(2026, 12, 25, 6, 30)  # 12/24 조기 폐장일은 보냄
    assert S.overnight_slot(datetime(2026, 12, 27, 0, 10)) is None                           # 일


def test_load_overnight_age(tmp_path, monkeypatch):
    import json
    from datetime import datetime
    import config
    from data import morning_brief as mb
    f = tmp_path / "o.json"
    f.write_text(json.dumps({"generated_at": "2026-12-22 06:30", "headline": "h", "lines": []}))
    monkeypatch.setattr(config, "OVERNIGHT_FILE", f)
    assert mb.load_overnight(datetime(2026, 12, 22, 8, 0))["headline"] == "h"
    assert mb.load_overnight(datetime(2026, 12, 22, 19, 0)) is None  # 12시간 넘게 지남


def test_overnight_title_uses_us_trading_date():
    import pandas as pd
    import summarize as S
    ny = pd.Timestamp("2026-12-21 10:05", tz="America/New_York")  # 한국 12/22(화) 00:05
    assert S.overnight_title(ny, "정규장") == "12/21(월) 미 증시 장 초반 정리"
    assert S.overnight_title(pd.Timestamp("2026-12-21 16:30", tz="America/New_York"), "애프터마켓") == "12/21(월) 미 증시 마감 정리"


def _overnight_sample():
    return {"title": "12/21(월) 미 증시 장 초반 정리", "headline": "기술주 상승 & 반도체 하락",
            "lines": [{"topic": "미국 증시", "text": "S&P 500 +0.57%로 오름.",
                       "sources": [{"source": "Reuters"}, {"source": "Bloomberg"}]},
                      {"topic": "원자재", "text": "WTI +1.35%.", "sources": []}],
            "watch": "12/23 00:00 소비자신뢰"}


def test_overnight_message_format():
    import summarize as S
    bot = S.overnight_message(_overnight_sample(), sources=True)
    ch = S.overnight_message(_overnight_sample(), sources=False)
    assert bot.startswith("<b>12/21(월) 미 증시 장 초반 정리</b>\n\n<b>기술주 상승 &amp; 반도체 하락</b>")
    assert "<b>■ 미국 증시</b>\nS&amp;P 500 +0.57%로 오름. (Reuters, Bloomberg)" in bot
    assert "(Reuters" not in ch and "<b>■ 원자재</b>\nWTI +1.35%." in ch
    assert "<b>■ 오늘 볼 것</b>" in ch
    for t in (bot, ch):  # 🌙·작성 시각·AI 꼬리말·대시보드 주소 없음
        assert "🌙" not in t and "작성" not in t and "AI" not in t and "http" not in t


def test_source_rank_prefers_major():
    import summarize as S
    names = ["Latest news from Azerbaijan", "WSJ", "GuruFocus", "Reuters"]
    assert sorted(names, key=S.source_rank)[:2] == ["Reuters", "WSJ"]
