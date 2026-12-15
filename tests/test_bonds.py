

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
