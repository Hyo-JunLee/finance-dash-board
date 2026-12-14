"""Macro Desk 진입점. 실행: streamlit run app.py"""
import streamlit as st

import config
from ui import COLOR_VARS_CSS, MOBILE_CSS

st.set_page_config(page_title="Macro Desk", page_icon="📈", layout="wide")
# 카드 숫자가 좁은 화면에서 '5,064…'처럼 잘리지 않게 화면 폭에 맞춰 줄어들게
# 상단 메뉴 아래 기본 여백(약 6rem)을 줄여 첫 화면에 더 많이 보이게
st.html("<style>[data-testid='stMetricValue'] { font-size: clamp(1.35rem, 2.1vw, 2.25rem); }"
        "[data-testid='stMainBlockContainer'] { padding-top: 3.8rem; }"
        # 상단 바의 '실행 중'(자전거 아이콘)·Stop 표시 숨김: 1분 자동 갱신마다 떠서 새로고침 버튼·이름과 겹침
        "[data-testid='stStatusWidget'] { display: none; }</style>")

pages = [
    st.Page("views/overview.py", title="데일리 브리핑", icon="🏠", default=True),
    st.Page("views/portfolio.py", title="내 포트폴리오", icon="💼"),
    st.Page("views/korea.py", title="국내 증시", icon="🇰🇷"),
    st.Page("views/global_markets.py", title="미국 증시", icon="🇺🇸"),
    st.Page("views/asia.py", title="아시아 세션", icon="🌏"),
    st.Page("views/macro.py", title="매크로", icon="🏦"),
    st.Page("views/bonds.py", title="채권", icon="📐"),
    st.Page("views/news.py", title="뉴스", icon="📰"),
    st.Page("views/status.py", title="데이터 상태", icon="🩺"),
]
if config.PUBLIC_MODE:  # 공개 배포: 개인 포트폴리오·맥 전용 상태 화면 제외
    pages = [p for p in pages if p.title not in ("내 포트폴리오", "데이터 상태")]

# 메뉴는 상단 가로 바로 (사이드바를 없애 본문 폭 확보). 새로고침 버튼은 상단 바 오른쪽에 고정
st.html(COLOR_VARS_CSS)  # 상승·하락 색 CSS 변수 (ui.py 상수 하나에서 관리)
st.html(MOBILE_CSS)  # 휴대폰 폭에서 숫자 카드 2개씩 · 데일리 브리핑 카드 차트 숨김
page = st.navigation(pages, position="top")
if not config.PUBLIC_MODE:  # 공유용 화면에선 숨김 (여럿이 누르면 전체 캐시가 비워져 외부 요청이 몰림)
    st.html("<style>.st-key-refresh { position: fixed; top: .55rem; right: 3.6rem; z-index: 999991; width: auto; }"
            ".st-key-refresh button { padding: .1rem .6rem; min-height: 2rem; }</style>")
    with st.container(key="refresh"):
        if st.button("🔄 새로고침", help="캐시를 비우고 모든 데이터를 다시 불러옵니다"):
            st.cache_data.clear()
            st.rerun()

# 상단 바 오른쪽에 프로그램 이름 (새로고침 버튼 왼쪽 · 공유용은 버튼이 없어 그 자리). 좁은 화면에선 메뉴와 겹쳐 숨김
_brand_right = "3.8rem" if config.PUBLIC_MODE else "11.2rem"
st.html(f"<style>.md-brand {{ position:fixed; top:.95rem; right:{_brand_right}; z-index:999991; font-weight:700; "
        "font-size:1rem; letter-spacing:.04em; color:rgba(255,255,255,.85); pointer-events:none; }"
        ".md-brand span { color:#9b7be0; }"
        "@media (max-width: 1100px) { .md-brand { display:none; } }</style>"
        "<div class='md-brand'><span>◆</span> Macro Desk</div>")
page.run()
