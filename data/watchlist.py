"""미국 증시 '주요 종목 시세'에 더할 관심 종목 (사용자가 화면에서 추가·삭제).

맥·휴대폰 어디서 열어도 같은 목록이 보이도록 서버의 .cache/watchlist.json에 저장한다 (git 제외).
형식: {티커: {"name": 표시 이름, "sector": 섹터}} — 추가한 순서 유지.
"""
import json
import re

import yfinance as yf

import config

_SUFFIX_RE = re.compile(r",?\s+(Inc|Corp|Corporation|Co|Ltd|plc|N\.V|S\.A|Holdings|Group)\.?$", re.I)
TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-\^=]{0,9}$")
_SECTOR_KR = {
    "Technology": "기술", "Communication Services": "커뮤니케이션", "Consumer Cyclical": "경기소비재",
    "Financial Services": "금융", "Healthcare": "헬스케어", "Consumer Defensive": "필수소비재",
    "Energy": "에너지", "Industrials": "산업재", "Basic Materials": "소재", "Utilities": "유틸리티",
    "Real Estate": "부동산",
}


def normalize(ticker: str) -> str:
    """'brk.b ' → 'BRK-B' (Yahoo 표기)."""
    return ticker.strip().upper().replace(".", "-")


def short_name(name: str) -> str:
    """'IonQ, Inc.' → 'IonQ' (법인 꼬리 제거, 여러 번)."""
    prev = None
    while prev != name:
        prev, name = name, _SUFFIX_RE.sub("", name).strip()
    return name or prev


def load() -> dict[str, dict]:
    try:
        data = json.loads(config.WATCHLIST_FILE.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(data: dict[str, dict]) -> None:
    config.WATCHLIST_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1))


def _lookup(ticker: str) -> dict | None:
    """Yahoo에 실제 시세가 있으면 {"name", "sector"}, 없으면 None."""
    t = yf.Ticker(ticker)
    try:
        if t.history(period="5d").empty:
            return None
    except Exception:
        return None
    try:
        info = t.info or {}
    except Exception:
        info = {}
    name = short_name(info.get("shortName") or info.get("longName") or ticker)
    if info.get("quoteType") == "ETF":
        sector = "ETF"
    else:
        sector = _SECTOR_KR.get(info.get("sector"), info.get("sector") or "기타")
    return {"name": name, "sector": sector}


def add(raw: str, lookup=_lookup) -> tuple[bool, str]:
    """(성공 여부, 안내 문구)."""
    ticker = normalize(raw)
    if not TICKER_RE.match(ticker):
        return False, f"'{raw.strip()}'은(는) 티커 형식이 아닙니다 (예: IONQ, BRK.B)"
    data = load()
    if ticker in data:
        return False, f"{ticker}는 이미 관심 종목입니다"
    meta = lookup(ticker)
    if meta is None:
        return False, f"{ticker}: Yahoo에서 시세를 찾지 못했습니다"
    data[ticker] = meta
    _save(data)
    return True, f"{ticker} ({meta['name']}) 추가"


def remove(ticker: str) -> None:
    data = load()
    if data.pop(ticker, None) is not None:
        _save(data)
