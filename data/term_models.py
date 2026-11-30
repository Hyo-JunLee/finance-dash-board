"""텀 프리미엄 모형 3종 — 국채 금리 = 기대 단기금리 경로 + 텀 프리미엄 (+ 모형 오차).

- ACM: 뉴욕 연은 Adrian-Crump-Moench (일별, 며칠 늦게 공개)
- KW: 연준 이사회 Kim-Wright 3요인 모형 (feds200533.csv, 주 1회 갱신)
- SF연은: 샌프란시스코 연은 Christensen-Rudebusch 모형 (일별, 며칠 늦게 공개)
D'Amico-Kim-Wei(DKW)는 공개 다운로드가 없어 제외.

모든 모형 값은 무이표채 기준 추정치라 재무부 이표채 종가(실제 금리)와 몇 bp 차이가 난다 → '모형 오차'로 따로 보여준다.
"""
import io
import time

import pandas as pd
import requests
import streamlit as st

import config
from data.rates import NOMINAL, get_treasury_curve

_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
ACM_URL = "https://www.newyorkfed.org/medialibrary/media/research/data_indicators/ACMTermPremium.xls"
KW_URL = "https://www.federalreserve.gov/data/yield-curve-tables/feds200533.csv"
SF_URL = "https://www.frbsf.org/wp-content/uploads/FRBSF_Term_Model_Data.xlsx"
REFRESH = 12 * 3600

MODELS = {
    "ACM": "뉴욕 연은 ACM · 일별, 며칠 늦게 공개",
    "KW": "연준 Kim-Wright · 주 1회 갱신",
    "SF연은": "샌프란시스코 연은 Christensen-Rudebusch · 일별, 며칠 늦게 공개",
}
TENORS = {"2년": (2, "2 Yr"), "10년": (10, "10 Yr")}
COLS = ["추정 금리", "기대 단기금리 경로", "텀 프리미엄"]


def _disk(name: str, fetch) -> pd.DataFrame:
    """12시간 디스크 캐시. 받기에 실패하면 지난 파일을 쓴다."""
    path = config.CACHE_DIR / f"term_{name}.pkl"
    if path.exists() and time.time() - path.stat().st_mtime < REFRESH:
        return pd.read_pickle(path)
    try:
        df = fetch()
    except Exception:
        if path.exists():
            return pd.read_pickle(path)
        raise
    df.to_pickle(path)
    return df


def _get(url: str) -> bytes:
    r = requests.get(url, headers=_H, timeout=60)
    r.raise_for_status()
    return r.content


def _acm() -> pd.DataFrame:
    raw = pd.read_excel(io.BytesIO(_get(ACM_URL)), sheet_name="ACM Daily")
    raw.index = pd.to_datetime(raw.pop("DATE"), format="%d-%b-%Y")
    return raw.sort_index()


def parse_kw(text: str) -> pd.DataFrame:
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Date,"))
    df = pd.read_csv(io.StringIO("\n".join(lines[start:])), index_col=0, parse_dates=True, na_values=["NA", "ND", ""])
    return df.sort_index()


def _kw() -> pd.DataFrame:
    return parse_kw(_get(KW_URL).decode("utf-8-sig"))


def _sf() -> pd.DataFrame:
    book = pd.read_excel(io.BytesIO(_get(SF_URL)),
                         sheet_name=["Fit Treasury Yields", "Fit Term Premium", "Fit Avg Expected Rate"])
    out = []
    for df in book.values():
        df = df.set_index(pd.to_datetime(df.pop("DATE")))
        out.append(df * 100)  # 소수 → %
    return pd.concat(out, axis=1).sort_index()


@st.cache_data(ttl=3600, show_spinner=False)
def raw(model: str) -> pd.DataFrame:
    return _disk({"ACM": "acm", "KW": "kw", "SF연은": "sf"}[model], {"ACM": _acm, "KW": _kw, "SF연은": _sf}[model])


def components(df: pd.DataFrame, model: str, years: int) -> pd.DataFrame:
    """원자료 → [추정 금리, 기대 단기금리 경로, 텀 프리미엄] (%)."""
    if model == "ACM":
        y, tp, path = df[f"ACMY{years:02d}"], df[f"ACMTP{years:02d}"], df[f"ACMRNY{years:02d}"]
    elif model == "KW":
        y, tp = df[f"THREEFY{years:02d}00.B"], df[f"THREEFYTP{years:02d}00.B"]
        path = y - tp  # KW는 기대경로를 따로 주지 않음 → 적합 금리 − 텀 프리미엄
    else:
        y, tp, path = df[f"FYIELD{years:02d}YR"], df[f"FTERMP{years:02d}YR"], df[f"FEXPTR{years:02d}YR"]
    return pd.DataFrame({"추정 금리": y, "기대 단기금리 경로": path, "텀 프리미엄": tp}).dropna()


@st.cache_data(ttl=3600, show_spinner=False)
def actual(tenor: str, years_back: int = 10) -> pd.Series:
    """재무부 이표채 종가 (%)."""
    start = pd.Timestamp.today().normalize() - pd.DateOffset(years=years_back)
    return get_treasury_curve(start.date(), NOMINAL)[TENORS[tenor][1]].dropna()


def frame(model: str, tenor: str) -> pd.DataFrame:
    """실제 금리 + 모형 분해 + 모형 오차(실제 − 추정). 행은 실제 금리 날짜 기준(모형은 공개된 날까지)."""
    comp = components(raw(model), model, TENORS[tenor][0])
    act = actual(tenor)
    df = comp.join(act.rename("실제 금리"), how="outer")
    df = df[df.index >= act.index[0]]
    df["모형 오차"] = df["실제 금리"] - df["추정 금리"]
    return df[["실제 금리"] + COLS + ["모형 오차"]]


def cumulative(df: pd.DataFrame, start: pd.Timestamp) -> pd.DataFrame:
    """기준일(start 이전 마지막 관측) = 0 으로 둔 누적 변화 (bp). 열마다 기준일이 다를 수 있다(공개 지연)."""
    out = {}
    for c in df.columns:
        s = df[c].dropna()
        base = s[s.index <= start]
        if base.empty or s.empty:
            continue
        out[c] = (s[s.index >= base.index[-1]] - base.iloc[-1]) * 100
    return pd.DataFrame(out)


def change(df: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> dict:
    """start → end (각각 그 이전 마지막 관측) 열별 변화 (bp)."""
    out = {}
    for c in df.columns:
        s = df[c].dropna()
        a, b = s[s.index <= start], s[s.index <= end]
        out[c] = (b.iloc[-1] - a.iloc[-1]) * 100 if len(a) and len(b) else None
    return out


def model_end(df: pd.DataFrame) -> pd.Timestamp:
    return df["추정 금리"].dropna().index[-1]


def window_start(end: pd.Timestamp, off) -> pd.Timestamp:
    """기간 시작일: off가 'YTD'면 전년 말, 아니면 end − off."""
    return pd.Timestamp(year=end.year, month=1, day=1) - pd.Timedelta(days=1) if off == "YTD" else end - off


def compare(tenor: str, off) -> list[dict]:
    """같은 길이 기간의 모형 3종 비교. 공개 지연이 모형마다 달라(KW는 주 1회) 각 모형의 공개 마지막 날을 끝으로 잡는다."""
    rows = []
    for m in MODELS:
        try:
            df = frame(m, tenor)
            end = model_end(df)
            start = window_start(end, off)
            ch = change(df[COLS + ["실제 금리"]], start, end)
            rows.append({"모형": m, "시작일": start, "기준일": end, **ch})
        except Exception as e:
            rows.append({"모형": m, "오류": str(e)[:60]})
    return rows


def describe(ch: dict, tenor: str) -> str:
    """'10년물 +18bp = 기대경로 +12 · 텀 프리미엄 +6 · 모형 오차 0' + 어느 쪽이 주도했는지."""
    a, p, t = ch.get("실제 금리"), ch.get("기대 단기금리 경로"), ch.get("텀 프리미엄")
    if a is None or p is None or t is None:
        return ""
    err = a - p - t
    if abs(p) < 3 and abs(t) < 3:
        lead_txt = "두 요인 모두 3bp 미만으로 뚜렷한 주도 요인 없음"
    elif abs(p) >= abs(t):
        lead_txt = "기대 단기금리 경로(연준 정책 기대)가 주도"
    else:
        lead_txt = "텀 프리미엄(장기채 보유 위험 보상)이 주도"
    return (f"{tenor}물 {a:+.0f}bp = 기대경로 {p:+.0f} · 텀 프리미엄 {t:+.0f} · 모형 오차 {err:+.0f} → {lead_txt}")


def models_text(windows: dict) -> str:
    """AI 판단 입력용: 기간·만기별 모형 3종의 기대경로·텀 프리미엄 변화 (각 모형 공개 마지막 날까지)."""
    lines = []
    for w, off in windows.items():
        for tenor in TENORS:
            for x in compare(tenor, off):
                if "오류" in x or x.get("텀 프리미엄") is None:
                    continue
                lines.append(f"- {w} · {tenor}물 · {x['모형']}({x['시작일']:%m/%d}~{x['기준일']:%m/%d}): "
                             + describe({k: x.get(k) for k in ("실제 금리", "기대 단기금리 경로", "텀 프리미엄")}, tenor))
    return "\n".join(lines)
