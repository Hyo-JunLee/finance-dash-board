

def test_curve_compare():
    import pandas as pd
    from data import bonds as bb
    curves = pd.DataFrame({"최근 (26/12/15)": [4.30, 4.10, 4.20], "1주 전 (26/12/08)": [4.30, 4.00, 4.15],
                           "1년 전 (25/12/15)": [4.40, 4.30, 4.10]}, index=["3M", "2Y", "10Y"])
    t = bb.curve_compare(curves)
    assert t["비교"].tolist() == ["1주 전 (12/08)", "1년 전 (12/15)"]
    w = t.iloc[0]
    assert round(w["2년(bp)"]) == 10 and round(w["10년(bp)"]) == 5 and round(w["10Y−2Y(bp)"]) == -5
    assert round(w["10Y−3M(bp)"]) == 5 and w["판정"] == "베어 플래트닝"
    y = t.iloc[1]
    assert round(y["10Y−2Y(bp)"]) == 30 and round(y["10Y−3M(bp)"]) == 20 and y["판정"] == "불 스티프닝"


def test_funding_spreads():
    import pandas as pd
    from data.bonds import funding_spreads
    idx = pd.date_range("2026-10-01", "2026-12-15", freq="D")
    df = pd.DataFrame({"IORB": 3.90, "SOFR": 3.91, "EFFR": 3.89, "TGCR": 3.90, "SOFR 99%": 3.95}, index=idx)
    df.loc["2026-12-15", ["IORB", "SOFR"]] = [4.15, 4.20]
    sp = funding_spreads(df).set_index("스프레드")
    assert round(sp.loc["SOFR − IORB", "최근"]) == 5 and round(sp.loc["SOFR − IORB", "1주 전"]) == 1
    assert round(sp.loc["EFFR − IORB", "1개월 전"]) == -1 and round(sp.loc["SOFR 99% − IORB", "1년 최고"]) == 5
