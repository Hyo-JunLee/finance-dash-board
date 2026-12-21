

def test_sub_industry_covers_quote_universe():
    """시세표 기본 종목은 모두 세부 업종이 있고, 매핑에 목록 밖 티커가 없어야 함."""
    from data import global_markets as gm
    universe = set(gm.STOCK_SECTOR) | set(gm.EXTRA_QUOTES)
    assert universe == set(gm.SUB_INDUSTRY)
    assert sum(map(len, gm.SUB_INDUSTRIES.values())) == len(gm.SUB_INDUSTRY)  # 한 종목이 두 업종에 중복되지 않음
