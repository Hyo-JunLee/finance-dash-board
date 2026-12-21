"""대시보드 전역 설정: API 키, 캐시 TTL, 추적 지표 목록."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).parent
CACHE_DIR = BASE_DIR / ".cache"
CACHE_DIR.mkdir(exist_ok=True)

load_dotenv(BASE_DIR / ".env")


def _setting(name: str, default: str = "") -> str:
    """로컬은 .env, 웹 배포(Streamlit Community Cloud)는 Secrets에서 읽는다."""
    if os.getenv(name):
        return os.environ[name]
    try:
        import streamlit as st
        return str(st.secrets.get(name, default))
    except Exception:  # secrets.toml이 없으면 예외
        return default


FRED_API_KEY = _setting("FRED_API_KEY")
ECOS_API_KEY = _setting("ECOS_API_KEY")       # 한국은행 ECOS Open API: 한국 지표 실제치 (data/ecos.py)
BEA_API_KEY = _setting("BEA_API_KEY")  # PCE 물가·GDP를 BEA에서 직접 (data/bea.py, 없으면 Nasdaq)
KIS_APP_KEY = _setting("KIS_APP_KEY")        # 한국투자증권 Open API: 코스피200 야간선물 (data/kis.py, 없으면 카드 생략)
KIS_APP_SECRET = _setting("KIS_APP_SECRET")
KIS_BASE_URL = _setting("KIS_BASE_URL", "https://openapi.koreainvestment.com:9443")  # 모의투자 키면 openapivts…:29443
BLS_API_KEY = _setting("BLS_API_KEY")  # 선택: 있으면 BLS API v2(하루 500회), 없으면 v1(하루 25회)
KRX_API_KEY = _setting("KRX_API_KEY")
# 휴대폰 알림 (텔레그램 봇, 선택): 이례적 변동 알림 alerts.py
TELEGRAM_BOT_TOKEN = _setting("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = _setting("TELEGRAM_CHAT_ID")
TELEGRAM_CHANNEL_ID = _setting("TELEGRAM_CHANNEL_ID")  # 연준 요약을 함께 올릴 내 채널 (@이름 또는 -100…, 봇이 관리자여야 함)
DASHBOARD_URL = _setting("DASHBOARD_URL")  # 알림에 붙일 대시보드 주소 (선택)
# 공개 배포용: 개인 화면(내 포트폴리오)과 맥 전용 화면(데이터 상태)을 숨기고, 텔레그램 원문 전문 대신 앞부분만 보여준다
PUBLIC_MODE = _setting("PUBLIC_MODE", "0") == "1"

# 캐시 유지 시간(초)
# 매크로: FRED는 공식 발표 당일 반영되므로 발표 직후 빠르게 보이도록 15분
TTL_PRICE = 60 * 5
TTL_MACRO = 60 * 15
TTL_NEWS = 60 * 10


# 10년물 교차 판정(채권 화면) 기본 임계값 (bp). 화면의 '판정 설정'에서 바꿀 수 있음
ATTR_NOISE_BP = 3.0          # 이보다 작은 성분 변화는 '유의미한 변화 아님'
ATTR_TP_MODEL_GAP_BP = 5.0   # ACM vs Kim-Wright 텀프리미엄 변화 차이가 이보다 크면 해석 신뢰도 경고
# 유동성 왜곡 경고 (TIPS 유동성 프리미엄): 선택 기간 중 하나라도 넘으면 경고
# 과거 사례: 2020-03 MOVE +95%·HY +500bp 이상, 2023-03 MOVE +37%·170, 2025-04 MOVE +33%·HY +90bp
ATTR_HY_WIDEN_BP = 75.0      # HY OAS 확대폭
ATTR_HY_LEVEL = 6.0          # HY OAS 수준 (%)
ATTR_MOVE_RISE_PCT = 30.0    # MOVE 상승률 (%)
ATTR_MOVE_LEVEL = 150.0      # MOVE 수준

# 수급·포지션 (채권 › 곡선 분해): 스트레스 지표 |z| ≥ 임계값이 '높음 개수' 이상이면 높음, 1개 이상이면 주의
FLOW_Z_THRESHOLD = 2.0
FLOW_STRESS_COUNT = 2
FLOW_Z_WINDOW_DAYS = 252     # 롤링 z 창 (영업일, 주간 데이터는 /5 → 52주)
FLOW_CORR_WINDOW = 60        # 주식·채권 롤링 상관 (영업일)
# CFTC 국채 선물 계약 코드 → (이름, 계약당 DV01 근사 $/bp). 10년물 환산에 쓴다.
# CTD(인도 최저가 채권)별 DV01은 무료로 구할 수 없어 금리 4~5% 기준 고정 근사치
TSY_FUTURES = {
    "042601": ("2년", 38), "044601": ("5년", 43), "043602": ("10년", 63),
    "043607": ("울트라10년", 88), "020601": ("본드", 120), "020604": ("울트라본드", 195),
}

# 리서치 코멘트 요약 대상 (텔레그램 공개 채널, 웹 미리보기 t.me/s/<채널>) — {채널 username: 표시 이름}
# 2026-11-18 선별: 한두 줄 단신(삼성 매크로), 전달 글만 있는 채널(하나 매크로), 영어·이미지 위주(Macro Trader),
# 하루 30개 넘는 실시간 단신(카이에)은 요약을 흐려서 제외
TELEGRAM_CHANNELS = {
    "yieldnspread": "YIELD & SPREAD",
    "miraebond": "미래에셋 채권",
    "deandatbond": "하나 해외채권",
    "lssec_macro": "LS 매크로",
    "kisthemacro": "한투 매크로",
    "lim_econ": "한화 경제",
}
# 바이사이드 관점 요약 대상 — 사건 설명보다 '무엇이 반영됐고 무엇이 중요한가'를 다루는 채널 (로컬 전용)
BUYSIDE_CHANNELS = {
    "harveyspecterMike": "Harvey's Macro Story",
    "cahier_de_market": "카이에 de market",
    "kkkontemp": "KK Kontemporaries",
    "MacroAllocation": "Macro Trader",
    "The_MariTimes": "Polaristimes",
}
# 미국 기업 뉴스 요약 대상 (아침 회차에만) — 하나 채널은 '[하나 글로벌 기업분석 데일리 뉴스]' 글만 쓴다
# (같은 채널의 중국기업분석 Spot News·해외주식분석 리포트 링크는 제외)
COMPANY_NEWS_CHANNELS = {
    "Samsung_Global_AI_SW": "삼성 글로벌 AI/SW",
    "hanaglobalbottomup": "하나 글로벌 기업분석",
}
TTL_TELEGRAM = 60 * 10
# 화면용 최신 AI 요약 (summarize.py가 하루 2회 08:30·16:00 갱신)
SUMMARY_FILE = CACHE_DIR / "telegram_summary.json"
NEWS_SUMMARY_FILE = CACHE_DIR / "news_summary.json"
BUYSIDE_SUMMARY_FILE = CACHE_DIR / "buyside_summary.json"
WATCHLIST_FILE = CACHE_DIR / "watchlist.json"  # 미국 시세표 관심 종목 (화면에서 추가·삭제)
OVERNIGHT_FILE = CACHE_DIR / "overnight_summary.json"  # 밤사이 미국장 정리 (00:00·06:30), 아침 시황 카드에 표시
COMPANY_NEWS_FILE = CACHE_DIR / "company_news.json"  # 미국 기업 뉴스 요약, 아침 08:30 회차에서만 갱신
BOND_VIEW_FILE = CACHE_DIR / "bond_view.json"      # 10년물 AI 판단, 아침 08:30 실행에서만 갱신
