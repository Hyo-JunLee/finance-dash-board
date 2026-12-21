"""한투 미국 주간거래(야간 세션) 1분봉: 페이지 넘김·표 변환."""
from data import kis


def _bar(kymd, khms, last):
    return {"kymd": kymd, "khms": khms, "xymd": kymd, "xhms": khms, "open": last, "high": last, "low": last,
            "last": last, "evol": "10"}


def test_day_bars_pages_with_next_and_keyb():
    pages = [[_bar("20261221", "175900", "144"), _bar("20261221", "160000", "143")],
             [_bar("20261221", "160000", "143"), _bar("20261221", "100000", "140")]]
    asked = []

    def get(p):
        asked.append((p["NEXT"], p["KEYB"]))
        rows = pages[len(asked) - 1]
        return {"output1": {"next": "1" if len(asked) < 2 else "0"}, "output2": rows}
    rows = kis._day_bars("BAQ", "NVDA", prev_day=False, get=get)
    assert len(rows) == 4 and asked == [("", ""), ("1", "20261221160000")]
    df = kis.bars_frame(rows)
    assert list(df.index.strftime("%H:%M")) == ["10:00", "16:00", "17:59"]  # 겹친 봉 하나로, 시간순
    assert df["Close"].iloc[-1] == 144


def test_bars_frame_keeps_latest_session_only():
    df = kis.bars_frame([_bar("20261218", "170000", "1"), _bar("20261221", "100500", "2")])
    assert len(df) == 1 and df["Close"].iloc[0] == 2
