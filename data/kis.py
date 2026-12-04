"""한국투자증권 Open API: 코스피200 야간선물 (KRX 야간 파생상품시장, 평일 18:00 ~ 다음 날 06:00 KST).

- 네이버·CNBC·KRX Open API에는 야간 시세가 없어 증권사 API 사용 (2026-12-04 확인)
- 시세: 선물옵션 현재가(FHMIF10000000), 시장 구분 'CM' = 야간, 종목 '101000' = 근월물 연결
  · 전일 대비는 기준가(직전 주간 종가) 대비
- 분봉: 선물옵션 분봉(FHKIF03020200). 자정 이후 봉도 세션 시작일 날짜로 오고 시각이 24:00~30:00으로 표기됨
  · 한 번에 최대 102개 → 5분봉은 두 번이면 한 세션(12시간)
- 접근 토큰: 하루 유효·1분에 한 번만 발급 → 디스크에 저장해 프로세스(대시보드 두 개·알림)끼리 같이 씀
- 주간장 마감(15:45) ~ 야간 개장(18:00)에는 한투가 야간 데이터를 비움(현재가 = 주간 종가, 고가·저가 0, 분봉 없음)
  → 정상 응답을 받을 때마다 디스크에 저장하고, 비는 시간엔 저장해 둔 직전 야간 세션을 씀 (night_session)
"""
import fcntl
import json
import os
import time
from datetime import datetime, timedelta

import pandas as pd
import requests
import streamlit as st

import config

TOKEN_FILE = config.CACHE_DIR / "kis_token.json"
LAST_FILE = config.CACHE_DIR / "kis_night_last.json"   # 직전 야간 세션 (시세·5분봉)
FUT = "101000"           # 코스피200 선물 근월물
NIGHT = "CM"             # 시장 구분: 야간
PAGE = 102               # 분봉 한 번 응답 최대 개수


def available() -> bool:
    return bool(config.KIS_APP_KEY and config.KIS_APP_SECRET)


def _token() -> str:
    """디스크에 저장된 토큰을 쓰고, 만료 10분 전이면 새로 발급 (파일 잠금으로 동시 발급 방지)."""
    lock = open(config.CACHE_DIR / "kis_token.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        try:
            saved = json.loads(TOKEN_FILE.read_text())
            if datetime.fromisoformat(saved["expires"]) > datetime.now() + timedelta(minutes=10):
                return saved["token"]
        except Exception:
            pass
        r = requests.post(f"{config.KIS_BASE_URL}/oauth2/tokenP", timeout=10,
                          json={"grant_type": "client_credentials", "appkey": config.KIS_APP_KEY,
                                "appsecret": config.KIS_APP_SECRET})
        d = r.json()
        if "access_token" not in d:
            raise RuntimeError(f"한투 토큰 발급 실패: {d.get('error_description') or d.get('msg1') or r.status_code}")
        expires = d.get("access_token_token_expired") or (datetime.now() + timedelta(hours=23)).strftime("%Y-%m-%d %H:%M:%S")
        TOKEN_FILE.write_text(json.dumps({"token": d["access_token"], "expires": expires.replace(" ", "T")}))
        os.chmod(TOKEN_FILE, 0o600)
        return d["access_token"]
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def _get(path: str, tr_id: str, params: dict) -> dict:
    headers = {"authorization": f"Bearer {_token()}", "appkey": config.KIS_APP_KEY,
               "appsecret": config.KIS_APP_SECRET, "tr_id": tr_id, "custtype": "P"}
    j = requests.get(f"{config.KIS_BASE_URL}/uapi/domestic-futureoption/v1/quotations/{path}",
                     headers=headers, params=params, timeout=10).json()
    if j.get("rt_cd") != "0":
        raise RuntimeError(f"한투 {tr_id}: {j.get('msg1')}")
    return j


def _f(v) -> float:
    return float(str(v).replace(",", ""))


@st.cache_data(ttl=60, show_spinner=False)
def night_quote() -> dict:
    """야간선물 현재가(장 마감 후엔 직전 야간 세션 마지막 값)와 기준가(직전 주간 종가) 대비."""
    o = _get("inquire-price", "FHMIF10000000", {"FID_COND_MRKT_DIV_CODE": NIGHT, "FID_INPUT_ISCD": FUT})["output1"]
    return {"price": _f(o["futs_prpr"]), "chg": _f(o["futs_prdy_vrss"]), "pct": _f(o["futs_prdy_ctrt"]),
            "base": _f(o["futs_sdpr"]), "high": _f(o["futs_hgpr"]), "low": _f(o["futs_lwpr"]),
            "volume": _f(o["acml_vol"]), "name": o.get("hts_kor_isnm", "")}


def _bars(day: str, hour: str, cls: str) -> list[dict]:
    return _get("inquire-time-fuopchartprice", "FHKIF03020200", {
        "FID_COND_MRKT_DIV_CODE": NIGHT, "FID_INPUT_ISCD": FUT, "FID_HOUR_CLS_CODE": cls, "FID_PW_DATA_INCU_YN": "Y",
        "FID_FAKE_TICK_INCU_YN": "N", "FID_INPUT_DATE_1": day, "FID_INPUT_HOUR_1": hour}).get("output2") or []


def _ts(day: str, hour: str) -> pd.Timestamp:
    """세션 시작일 + 'HHMMSS'(24시 이후는 다음 날) → 한국 시각."""
    return pd.Timestamp(day) + pd.Timedelta(hours=int(hour[:2]), minutes=int(hour[2:4]), seconds=int(hour[4:]))


def latest_session_start(now: datetime | None = None) -> datetime:
    """가장 최근(진행 중 포함) 야간 세션의 시작일 후보: 18시 이후면 오늘, 아니면 어제."""
    now = now or datetime.now()
    return (now if now.hour >= 18 else now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


@st.cache_data(ttl=120, show_spinner=False)
def night_intraday(cls: str = "300") -> pd.Series:
    """가장 최근 야간 세션 분봉 종가 (한국 시각 인덱스). cls: 봉 간격(초) — 300 = 5분봉.
    휴장일(주말·공휴일)은 비어 있으니 하루씩 거슬러 올라가 찾는다."""
    day = latest_session_start()
    for _ in range(6):
        d = f"{day:%Y%m%d}"
        rows, hour = [], "300000"
        for _page in range(4):
            page = _bars(d, hour, cls)
            rows += page
            if len(page) < PAGE or page[-1]["stck_cntg_hour"] <= "180000":
                break
            hour = page[-1]["stck_cntg_hour"]
            time.sleep(0.5)  # 모의투자 키 초당 호출 제한
        rows = [r for r in rows if r["stck_bsop_date"] == d]
        if rows:
            s = pd.Series({_ts(d, r["stck_cntg_hour"]): _f(r["futs_prpr"]) for r in rows}).sort_index()
            return s[~s.index.duplicated()]
        day -= timedelta(days=1)
    return pd.Series(dtype=float)


def _save_last(q: dict, bars: pd.Series) -> None:
    LAST_FILE.write_text(json.dumps({"quote": q, "bars": {t.isoformat(): v for t, v in bars.items()}}))


def _load_last() -> tuple[dict, pd.Series] | None:
    try:
        d = json.loads(LAST_FILE.read_text())
    except Exception:
        return None
    bars = pd.Series(d["bars"], dtype=float)
    bars.index = pd.to_datetime(bars.index)
    return d["quote"], bars.sort_index()


def night_session() -> tuple[dict, pd.Series]:
    """(시세, 5분봉) — 진행 중이거나 가장 최근에 끝난 야간 세션. 한투가 데이터를 비우는 시간(15:45~18:00)엔
    저장해 둔 직전 세션. 둘 다 없으면 RuntimeError."""
    try:
        q, bars = night_quote(), night_intraday()
        if q["high"] > 0 and not bars.empty:  # 고가 0 = 세션 데이터 초기화 상태
            _save_last(q, bars)
            return q, bars
    except Exception:
        pass
    last = _load_last()
    if last is None or last[1].empty:
        raise RuntimeError("야간선물 데이터 없음 (주간 마감~야간 개장 사이이고 저장된 직전 세션도 없음)")
    return last
