"""주요 중앙은행 정책금리와 다음 회의 (매크로 화면 통화정책 탭 '🌐 주요 중앙은행').

정책금리
- 연준: 목표 범위 (FRED DFEDTARL·DFEDTARU)
- ECB: 예금금리 (FRED ECBDFR)
- BOE: Bank Rate (영란은행 통계 IADB, IUDBEDR)
- BOJ: 무담보 콜금리 일별 (일본은행 통계 API, STRDCLUCON) → 정책 목표는 0.25%p 단위로 반올림해 추정
- 한은: 기준금리 변경 이력 페이지
회의 일정(결정일): 각 중앙은행 공식 페이지에서 파싱, 디스크에 누적 저장 (페이지가 실패해도 지난 값 사용)
"""
import json
import re
from datetime import date, datetime

import pandas as pd
import requests
import streamlit as st

import config

_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
DISK = config.CACHE_DIR / "cb_meetings.json"
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                      "September", "October", "November", "December"], 1)}
_ABBR = {m[:3]: i for m, i in MONTHS.items()}


def _get(url: str, **kw) -> requests.Response:
    r = requests.get(url, headers=_H, timeout=20, **kw)
    r.raise_for_status()
    return r


# ── 회의 일정 파서 ─────────────────────────────────────
def parse_ecb(html: str) -> list[date]:
    """ECB 회의 달력: 'dd/mm/yyyy' + 'monetary policy meeting ... (Day 2)' = 결정일."""
    out = set()
    for d, body in re.findall(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", html, re.S):
        text = re.sub(r"<.*?>", " ", body).lower()
        m = re.search(r"(\d{2})/(\d{2})/(\d{4})", d)
        if m and "monetary policy meeting" in text and "non-monetary" not in text and "day 1" not in text:
            out.add(date(int(m.group(3)), int(m.group(2)), int(m.group(1))))
    return sorted(out)


def parse_boe(html: str) -> list[date]:
    """영란은행 MPC 발표일: '<h2>2026 confirmed dates</h2>' 아래 표의 'Thursday 5 February'."""
    out = set()
    html = html.replace("&nbsp;", " ")
    parts = re.split(r"<h2[^>]*>\s*(\d{4})[^<]*</h2>", html)
    for year, body in zip(parts[1::2], parts[2::2]):
        for d, mon in re.findall(r"<td>\s*\w+day\s+(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s*</td>", body):
            out.add(date(int(year), MONTHS[mon], int(d)))
    return sorted(out)


def parse_boj(html: str) -> list[date]:
    """일본은행 MPM: 연도 표의 첫 칸 'Jan. 22 (Thurs.), 23 (Fri.)' → 마지막 날 = 결정일."""
    out = set()
    parts = re.split(r'<h2 id="p(\d{4})">', html)
    for year, body in zip(parts[1::2], parts[2::2]):
        body = body.split("</table>")[0]
        for row in re.findall(r"<tr>\s*<td>(.*?)</td>", body, re.S):
            cell = re.sub(r"<.*?>", " ", row)
            month, last = None, None
            for mon, d in re.findall(r"(?:([A-Z][a-z]{2,4})\.?\s+)?(\d{1,2})\s*\(", cell):
                if mon:
                    month = _ABBR.get(mon[:3])
                if month:
                    last = (month, int(d))
            if last:
                out.add(date(int(year), *last))
    return sorted(out)


SOURCES = {
    "ECB": ("https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html", parse_ecb),
    "BOE": ("https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates", parse_boe),
    "BOJ": ("https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm", parse_boj),
}


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def meetings() -> dict[str, list[date]]:
    """{'연준'·'ECB'·'BOE'·'BOJ'·'한은': [결정일]} — 공식 페이지, 실패하면 디스크에 저장된 것."""
    try:
        saved = {k: {date.fromisoformat(d) for d in v} for k, v in json.loads(DISK.read_text()).items()}
    except Exception:
        saved = {}
    for name, (url, parse) in SOURCES.items():
        try:
            got = parse(_get(url).text)
            if got:
                saved[name] = saved.get(name, set()) | set(got)
        except Exception:
            pass
    DISK.write_text(json.dumps({k: sorted(d.isoformat() for d in v) for k, v in saved.items()}))
    out = {k: sorted(v) for k, v in saved.items()}
    try:
        from data.macro_regime import fomc_meetings
        out["연준"] = fomc_meetings()
    except Exception:
        pass
    try:
        from data.kr_calendar import bok_meetings
        out["한은"] = bok_meetings(date.today().year)
    except Exception:
        pass
    return out


# ── 정책금리 ──────────────────────────────────────────
def last_change(s: pd.Series) -> tuple[float, pd.Timestamp | None, float | None]:
    """(현재 값, 마지막 변경일, 변경 폭 %p)."""
    s = s.dropna()
    ch = s[s.diff().fillna(0) != 0]
    if ch.empty:
        return float(s.iloc[-1]), None, None
    i = s.index.get_loc(ch.index[-1])
    return float(s.iloc[-1]), ch.index[-1], float(s.iloc[i] - s.iloc[i - 1])


def boe_rate() -> pd.Series:
    r = _get("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp",
             params={"csv.x": "yes", "Datefrom": "01/Jan/2023", "Dateto": "now", "SeriesCodes": "IUDBEDR",
                     "CSVF": "TN", "UsingCodes": "Y", "VPD": "Y", "VFD": "N"})
    rows = [ln.split(",") for ln in r.text.strip().splitlines()[1:]]
    return pd.Series({pd.Timestamp(d): float(v) for d, v in rows if v}).sort_index()


def boj_call() -> pd.Series:
    j = _get("https://www.stat-search.boj.or.jp/api/v1/getDataCode",
             params={"format": "json", "lang": "en", "db": "FM01", "code": "STRDCLUCON",
                     "startDate": f"{date.today().year - 3}01"}).json()
    v = j["RESULTSET"][0]["VALUES"]
    s = pd.Series(v["VALUES"], index=pd.to_datetime([str(d) for d in v["SURVEY_DATES"]]), dtype=float)
    return s.dropna().sort_index()


def boj_target(call: pd.Series) -> pd.Series:
    """콜금리 → 정책 목표 추정 (0.25%p 단위 반올림, 0.1% 미만은 0.1% 이하 구간으로)."""
    return (call / 0.25).round() * 0.25


def bok_rate() -> pd.Series:
    t = _get("https://www.bok.or.kr/portal/singl/baseRate/list.do", params={"dataSeCd": "01", "menuNo": "200643"}).text
    text = re.sub(r"\s+", " ", re.sub(r"<.*?>", " ", t))
    pts = {pd.Timestamp(int(y), int(m), int(d)): float(v)
           for y, m, d, v in re.findall(r"(\d{4}) (\d{2})월 (\d{2})일 (\d+\.\d+)", text)}
    s = pd.Series(pts).sort_index()
    if s.empty:
        raise RuntimeError("한은 기준금리 파싱 실패")
    return s


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def policy_rates() -> list[dict]:
    """[{은행, 금리 표시, 값, 변경일, 변경폭, 출처, 다음 회의}] — 하나가 실패해도 나머지는 표시."""
    from data.fred import fetch_series
    out = []

    def add(name, fn, label, src):
        try:
            s = fn()
            v, when, step = last_change(s)
            out.append({"은행": name, "금리": label(v), "값": v, "변경일": when, "변경폭": step, "출처": src,
                        "기준일": s.dropna().index[-1]})
        except Exception as e:
            out.append({"은행": name, "금리": "-", "값": None, "변경일": None, "변경폭": None, "출처": src,
                        "오류": str(e)[:60]})
    from data.fed_rate import fred_with_statement
    add("연준", lambda: fred_with_statement()[0], lambda v: f"{v - 0.25:.2f}~{v:.2f}%",
        "목표 범위 (성명서·FRED)")
    add("ECB", lambda: fetch_series("ECBDFR"), lambda v: f"{v:.2f}%", "예금금리 (FRED)")
    add("BOE", boe_rate, lambda v: f"{v:.2f}%", "Bank Rate (영란은행)")
    add("BOJ", lambda: boj_target(boj_call()), lambda v: f"{v:.2f}%", "콜금리로 추정 (일본은행)")
    add("한은", bok_rate, lambda v: f"{v:.2f}%", "기준금리 (한국은행)")
    return out


def next_meeting(days: list[date], today: date) -> date | None:
    nxt = [d for d in days if d >= today]
    return nxt[0] if nxt else None
