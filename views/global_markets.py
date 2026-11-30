from datetime import datetime

import pandas as pd
import streamlit as st

from data import global_markets as gm
from data.earnings import KST_HINT, upcoming
from data.hyperliquid import is_weekend
from data.intraday import session_bounds, us_intraday
from data.market import SUMMARY_ITEMS, card_context, fmt_asof, get_snapshot
from ui import (CONTEXT_CSS, DOWN_COLOR, UP_COLOR, Z_ALERT, expiry_line, index_card, line_chart, render_hl_section,
                render_us_brief,
                returns_bar, show_chart, term_structure_chart, treemap)

RET_COLS = list(gm.PERIODS)
COLOR_RANGE = {"1일": 3, "1주": 6, "1개월": 10, "YTD": 30, "1년": 40}  # 히트맵 색 포화 기준(±%)
CHART_PERIODS = {"3개월": pd.DateOffset(months=3), "6개월": pd.DateOffset(months=6),
                 "YTD": "YTD", "1년": pd.DateOffset(years=1), "2년": pd.DateOffset(years=2)}

st.title("미국 증시")
st.caption(f"조회 시각 {datetime.now():%Y-%m-%d %H:%M} · Yahoo Finance (수정주가, 5분 캐시) · 상승 빨강 / 하락 파랑")
render_us_brief()  # 맨 위 원문 박스 (국내 증시의 마감 시황 박스와 같은 자리)
render_hl_section(expanded=is_weekend())  # 주말엔 펼쳐서, 평일엔 접어서


def _ret_color(v) -> str:
    if pd.isna(v) or v == 0:
        return ""
    return f"color: {UP_COLOR if v > 0 else DOWN_COLOR}"


def _since(df: pd.DataFrame, period) -> pd.DataFrame:
    if df.empty:
        return df
    last = df.index[-1]
    start = pd.Timestamp(year=last.year, month=1, day=1) if period == "YTD" else last - period
    return df[df.index >= start]


with st.spinner("시세 불러오는 중..."):
    idx_closes = gm.get_closes(tuple(gm.INDICES))

# ── 주요 지수 카드 (오늘의 시황 카드와 같은 모양) ──────────────
INDEX_CHART_DAYS = {"1일": 1, "1주": 7, "1개월": 30, "3개월": 90, "6개월": 180, "1년": 365}  # 1일·1주는 장중 분봉
live_closes, status = gm.apply_market_status(idx_closes)
i1, i2 = st.columns([3, 2], vertical_alignment="bottom")
i1.subheader("📈 주요 지수")
idx_period = i2.segmented_control("차트 기간", list(INDEX_CHART_DAYS), default="1일", key="idx_card_period") or "1일"
st.html(CONTEXT_CSS)
_intra = {}
if idx_period in ("1일", "1주"):  # 지수 4개 + 선물 2개 장중 분봉을 한 번에
    try:
        _intra = us_intraday(tuple(gm.INDICES) + ("ES=F", "NQ=F"), idx_period)
    except Exception:
        _intra = {}


def _intraday(ticker: str):
    """차트 기간이 1일·1주면 장중 시계열 (못 받으면 빈 Series → '장중 데이터 없음'), 아니면 None(일봉)."""
    if idx_period not in ("1일", "1주"):
        return None
    return _intra.get(ticker, pd.Series(dtype=float))


def _session(ticker: str, market: str):
    """차트 기간 1일이면 그 세션의 장 시작·마감 (한국 시각) → 가로축 고정."""
    return session_bounds(_intra.get(ticker), market) if idx_period == "1일" else None


for col, t in zip(st.columns(len(gm.INDICES)), gm.INDICES):
    s = live_closes[t].dropna() if t in live_closes else pd.Series(dtype=float)
    name = gm.INDICES[t][0]
    with col:
        if len(s) < 2 or t not in status.index:
            st.metric(name, "N/A", help="데이터 수집 실패", border=True)
            continue
        last, prev = float(s.iloc[-1]), float(s.iloc[-2])
        live = status.loc[t, "상태"].startswith("🟢")
        snap = {"kind": "index", "last": last, "chg": last - prev, "pct": (last / prev - 1) * 100, "series": s,
                "asof": status.loc[t, "기준 시각"], "asof_kind": "live" if live else "close", "key": t,
                **card_context(s, "index", last - prev)}
        index_card(f"idx_{t.strip('^')}", f"{'🟢 ' if live else ''}{name} · {fmt_asof(snap)}", snap,
                   INDEX_CHART_DAYS[idx_period], spark=_intraday(t), session=_session(t, "us"))
st.markdown("**미국 지수 선물** · 거의 24시간 거래 (한국 낮 시간에 보는 오늘 밤 미국장 분위기)")
for col, key in zip(st.columns(len(gm.INDICES)), ("es", "nq")):
    snap = get_snapshot(key)
    with col:
        if snap is None:
            st.metric(SUMMARY_ITEMS[key][0], "N/A", help="데이터 수집 실패", border=True)
            continue
        live = snap["asof_kind"] == "live"
        index_card(f"fut_{key}", f"{'🟢 ' if live else ''}{snap['label']} · {fmt_asof(snap)}", snap,
                   INDEX_CHART_DAYS[idx_period], spark=_intraday(SUMMARY_ITEMS[key][2]),
                   session=_session(SUMMARY_ITEMS[key][2], "fut"))
st.caption("기준 시각은 한국 시간 · 🟢 장중은 최신 체결 시각(Yahoo, 최대 15분 지연), '종가'는 뉴욕 정규장 마감 · "
           "선물 '마지막 체결'은 거래가 멈춘 시각(주말·휴장·일일 정산 시간) · "
           f"막대 = 1년 최저\\~최고 중 현재 위치 · ⚡ = 평소 하루 변동의 {Z_ALERT:.0f}배 이상")

# ── S&P 500 히트맵 ───────────────────────────────────
h1, h2 = st.columns([3, 2], vertical_alignment="bottom")
h1.subheader("🗺️ S&P 500 대형주 히트맵")
period = h2.segmented_control("수익률 기간", RET_COLS, default="1일", key="heat_period") or "1일"

with st.spinner("히트맵 불러오는 중... (첫 로딩 시 시가총액 계산에 10초 정도)"):
    heat = gm.heatmap_data(period)
if heat.empty:
    st.warning("히트맵 데이터를 불러오지 못했습니다.")
else:
    st.plotly_chart(treemap(heat, COLOR_RANGE[period]), width="stretch", config={"displayModeBar": False})
    st.caption(f"{len(heat)}개 종목 · 크기 = 시가총액(발행주식수 × 현재가) · 섹터 타일 수익률은 시총 가중 평균")

# ── 시장 폭: 대형주 중 이동평균 위 종목 비율 ─────────────────────
breadth = gm.breadth_history(gm.get_closes(tuple(gm.STOCK_SECTOR), "2y"))
if len(breadth) > 6:
    st.subheader(f"📏 시장 폭 (히트맵 대형주 {len(gm.STOCK_SECTOR)}개)")
    b1, b2, b3 = st.columns([1, 1, 3], vertical_alignment="center")
    for col, name in zip((b1, b2), breadth.columns):
        now_v, wk = breadth[name].iloc[-1], breadth[name].iloc[-6]
        d = round(now_v - wk)
        col.metric(name, f"{now_v:.0f}%", f"{d:+d}%p (1주)" if d else "1주 전과 같음", border=True,
                   delta_color="red" if d > 0 else "blue" if d < 0 else "gray", delta_arrow="auto" if d else "off",
                   help=f"대형주 중 종가가 {name.split('일')[0]}일 이동평균보다 높은 종목 비율 · 기준일 {breadth.index[-1]:%m/%d}")
    with b3:
        spx = live_closes["^GSPC"].dropna() if "^GSPC" in live_closes else pd.Series(dtype=float)
        idx_y = spx[spx.index >= breadth.index[-1] - pd.Timedelta(days=365)]
        msg = ""
        if len(idx_y) > 20:
            near_high = idx_y.iloc[-1] >= idx_y.max() * 0.97
            if near_high and breadth["50일선 위"].iloc[-1] < 50:
                msg = "⚠️ **좁은 장**: S&P 500은 1년 고점 근처인데 대형주 절반 이상이 50일선 아래 — 소수 종목이 지수를 끌어올리는 중"
            elif breadth["50일선 위"].iloc[-1] >= 80:
                msg = "📈 **넓은 상승**: 대형주 대부분이 50일선 위 — 고르게 오르는 장 (과열 여부도 함께 확인)"
            elif breadth["50일선 위"].iloc[-1] <= 20:
                msg = "📉 **광범위한 약세**: 대형주 대부분이 50일선 아래 — 반등 시 폭이 넓어지는지 확인"
        st.markdown(msg or "50일선 위 비율이 50% 안팎이면 상승·하락 종목이 비슷한 중립 구간")
    year = breadth[breadth.index >= breadth.index[-1] - pd.Timedelta(days=365)]
    show_chart(line_chart({c: year[c] for c in year.columns}, "이동평균 위 종목 비율 (최근 1년)", unit="%",
                          hline=50, hline_label="50%", decimals=0, height=240))
    st.caption("지수는 시가총액 가중이라 대형 몇 종목이 끌어올릴 수 있음 · 이 비율은 종목 수 기준이라 '얼마나 많은 종목이 함께 오르는지'를 봄 · "
               "지수 상승 중 비율이 떨어지면 상승이 좁아지는 신호")

# ── 🎲 변동성·포지션: VIX 기간구조·SKEW·VVIX·CFTC S&P 선물 포지션·옵션 만기 ─────────
def _derivatives_us() -> None:
    from data import derivatives as dv
    st.subheader("🎲 변동성·포지션")
    try:
        vol = dv.vol_indices()
    except Exception as e:
        st.caption(f"변동성 지수를 불러오지 못했습니다: {str(e)[:80]}")
        vol = None
    if vol is not None:
        last = vol.ffill().iloc[-1]
        ago = lambda days: vol[vol.index <= vol.index[-1] - pd.Timedelta(days=days)].ffill().iloc[-1]
        term = lambda row: pd.Series([row[t] for t in dv.VIX_TERM], index=list(dv.VIX_TERM.values()))
        c0, c1, c2, c3 = st.columns([2.2, 1, 1, 1], gap="medium")
        with c0:
            show_chart(term_structure_chart({"오늘": term(last), "1주 전": term(ago(7)), "1개월 전": term(ago(30))}))
        ratio, ratio_w = last["^VIX"] / last["^VIX3M"], ago(7)["^VIX"] / ago(7)["^VIX3M"]
        c1.metric("VIX / VIX3M", f"{ratio:.2f}", f"1주 전 {ratio_w:.2f}", delta_color="off", delta_arrow="off",
                  border=True, help=dv.term_state(ratio) + " · 1 이상 = 백워데이션")
        c1.caption(dv.term_state(ratio).split(" — ")[0] + (" ⚠️" if ratio >= 1 else ""))
        for col, t, desc in ((c2, "^SKEW", "S&P 500 급락(꼬리위험)에 대비한 옵션 수요. 100 = 정규분포, 높을수록 급락 헤지 수요 큼"),
                             (c3, "^VVIX", "VIX 옵션의 내재변동성 = 변동성의 변동성. 높으면 VIX가 크게 튈 수 있다는 기대")):
            s1 = vol[t].dropna()
            pct = (s1 < s1.iloc[-1]).mean() * 100
            col.metric(dv.TAIL[t], f"{s1.iloc[-1]:.1f}", f"1년 중 상위 {100 - pct:.0f}%", delta_color="off",
                       delta_arrow="off", border=True, help=desc + f" · 기준 {s1.index[-1]:%m/%d}")
    try:
        pos = dv.cftc_spx()
        l, r = st.columns([2.2, 3], gap="medium")
        with l:
            last_pos, prev_pos = pos.iloc[-1], pos.iloc[-2]
            for name, desc in (("자산운용사", "연기금·뮤추얼펀드 등 실수요 장기 투자자. 보통 순매수(롱)"),
                               ("레버리지 펀드", "헤지펀드·CTA 등 단기 투기·차익거래. 보통 순매도(숏), 급변하면 포지션 정리 신호")):
                st.metric(f"S&P 500 선물 · {name} 순포지션", f"{last_pos[name] / 1e4:+,.1f}만 계약",
                          f"주간 {(last_pos[name] - prev_pos[name]) / 1e4:+,.1f}만", delta_color="off", delta_arrow="off",
                          border=True, help=desc + " · CFTC TFF, E-mini·Micro 등 통합")
            st.caption(f"{pos.index[-1]:%m/%d}(화) 기준 · {pos.index[-1] + pd.Timedelta(days=3):%m/%d}(금) 발표 · 주간")
        with r:
            show_chart(line_chart({c: pos[c] / 1e4 for c in pos.columns}, "S&P 500 선물 순포지션 (만 계약, 3년)",
                                  hline=0, decimals=1, height=260))
    except Exception as e:
        st.caption(f"CFTC 포지션을 불러오지 못했습니다: {str(e)[:80]}")
    st.markdown("**📅 옵션 만기** · " + expiry_line(markets=("미국", "국내")),
                help="미국 월물 옵션 = 매월 셋째 금요일, 3·6·9·12월은 지수 선물·옵션·개별 주식 선물·옵션이 함께 끝나는 "
                     "쿼드러플 위칭 · 국내 = 매월 둘째 목요일, 분기월은 선물·옵션 동시만기 (휴일 순연은 반영 안 함)")
    st.caption("VIX·SKEW·VVIX: Cboe 지수(Yahoo, 일봉) · 기간구조가 오른쪽 아래로 기울면(9일 > 3개월) 단기 공포가 큰 상태")


_derivatives_us()
st.divider()

# ── 주요 종목 시세표 (investing.com 스타일) ──────────────
SEMIS = ["NVDA", "AVGO", "AMD", "QCOM", "TXN", "AMAT", "MU", "TSM", "SOXL", "SOXS"]


@st.fragment(run_every="60s")  # 이 표만 1분마다 다시 그림 (페이지 전체는 그대로)
def _quote_section() -> None:
    q1, q2 = st.columns([3, 2], vertical_alignment="bottom")
    q1.subheader("📋 주요 종목 시세")
    search = q2.text_input("종목 검색", placeholder="이름 또는 티커 (예: 엔비디아, NVDA)", label_visibility="collapsed")
    group = st.pills("구분", ["전체", "반도체", *gm.HEATMAP_STOCKS], default="전체", key="quote_group",
                     label_visibility="collapsed") or "전체"
    with st.spinner("시세 불러오는 중..."):
        quotes = gm.quote_table()
    if quotes.empty:
        st.warning("종목 시세를 불러오지 못했습니다.")
    else:
        q = quotes
        if group == "반도체":
            q = q[q["티커"].isin(SEMIS)]
        elif group != "전체":
            q = q[q["섹터"] == group]
        if search:
            q = q[q["종목"].str.contains(search, case=False) | q["티커"].str.contains(search, case=False)]
        q = q.sort_values("시가총액($bn)", ascending=False, na_position="last")
        # 프리마켓·애프터마켓 중엔 시간외 등락률·가격을 종목 바로 옆으로 (휴대폰에서 가로 스크롤 없이 보이게)
        extended = gm.market_session(pd.Timestamp.now(tz=gm.NY)) in ("프리마켓", "애프터마켓")
        order = (["종목", "시간외 등락률", "시간외 가격", "등락률", "현재가", "시간외 시각", "시간외 구분", "전일 대비",
                  "티커", "섹터", "시가총액($bn)", "상태", "기준 시각"] if extended else None)
        st.dataframe(
            q.style.map(_ret_color, subset=["전일 대비", "등락률", "시간외 등락률"])
            .format({"현재가": "${:,.2f}", "전일 대비": "{:+,.2f}", "등락률": "{:+.2f}%", "시가총액($bn)": "{:,.0f}",
                     "시간외 가격": "${:,.2f}", "시간외 등락률": "{:+.2f}%",
                     "기준 시각": "{:%m/%d %H:%M}", "시간외 시각": "{:%m/%d %H:%M}"}, na_rep="-"),
            hide_index=True, width="stretch", height=min(38 + 35 * len(q), 38 + 35 * 15), column_order=order,
            column_config={"종목": st.column_config.TextColumn(pinned=True)},
        )
        live = (quotes["상태"] != "마감").sum()
        st.caption(f"{len(q)}개 종목 · 전 거래일 정규장 종가 대비 · 기준 시각은 한국 시간 "
                   f"(장중 {live}개는 Yahoo 1분봉 최신값, 최대 15분 지연 / 마감은 뉴욕 16:00 종가) · "
                   "열 제목을 누르면 정렬 · TSMC는 뉴욕 상장 ADR(TSM) · 1분마다 자동 갱신")
        st.caption(r"시간외: 애프터마켓(뉴욕 16:00\~20:00, 한국 06:00\~10:00 · 서머타임 05:00\~09:00)은 그날 정규장 종가 대비, "
                   r"프리마켓(뉴욕 04:00\~09:30)은 전 거래일 정규장 종가 대비 · Yahoo 5분봉 마지막 값 · "
                   "시간외에는 거래가 뜸한 종목이 많아 마지막 체결이 수십 분 전일 수 있음(시간외 시각 확인) · "
                   "가격이 튈 수 있음 · 정규장 중에는 비어 있음")


_quote_section()

st.divider()

# ── 실적 발표 일정 (대형주) ─────────────────────────────
st.subheader("📅 대형주 실적 발표")
us_today = pd.Timestamp.now(tz="America/New_York").date()
with st.spinner("실적 일정 불러오는 중..."):
    try:
        earn = upcoming(us_today)
    except Exception:
        earn = pd.DataFrame()
if earn.empty:
    st.caption("최근·이번 주 대형주 실적 일정을 불러오지 못했습니다 (Nasdaq 응답 없음).")
else:
    def _surprise_color(v) -> str:
        if pd.isna(v) or v == 0:
            return ""
        return f"color: {UP_COLOR if v > 0 else DOWN_COLOR}"

    earn = earn.assign(날짜=earn["날짜"].map(lambda d: f"{d:%m/%d} ({'월화수목금토일'[d.weekday()]})"),
                       **{c: pd.to_numeric(earn[c], errors="coerce") for c in ("예상 EPS", "실제 EPS", "서프라이즈(%)", "시총($bn)")})
    done = earn[earn["실제 EPS"].notna()]
    todo = earn[earn["실제 EPS"].isna()].assign(**{"한국 시간": lambda d: d["시점"].map(KST_HINT).fillna("-")})
    fmt = {"시총($bn)": "{:,.0f}", "예상 EPS": "{:.2f}", "실제 EPS": "{:.2f}",
           "서프라이즈(%)": "{:+.1f}%"}
    l, r = st.columns([3, 2], gap="large")
    with l:
        st.markdown(f"**예정** (미국 날짜 · {us_today:%m/%d} 이후)")
        if todo.empty:
            st.caption("예정된 대형주 실적이 없습니다.")
        else:
            cols = ["날짜", "시점", "한국 시간", "종목", "티커", "예상 EPS", "시총($bn)"]
            st.dataframe(todo[cols].style.format(fmt, na_rep="-"), hide_index=True, width="stretch",
                         height=38 + 35 * len(todo))
    with r:
        st.markdown("**최근 발표**")
        if done.empty:
            st.caption("최근 며칠 안에 발표한 대형주가 없습니다.")
        else:
            cols = ["날짜", "종목", "예상 EPS", "실제 EPS", "서프라이즈(%)"]
            st.dataframe(done[cols].style.map(_surprise_color, subset=["서프라이즈(%)"]).format(fmt, na_rep="-"),
                         hide_index=True, width="stretch", height=38 + 35 * len(done))
    st.caption("Nasdaq 실적 캘린더 · 히트맵 대형주 + TSMC + 시가총액 1,000억 달러 이상 · 장 전 = 미국 개장 전 발표, "
               "장 후 = 마감 후 발표 (한국 시간은 대략) · 서프라이즈 = 실제 EPS가 예상보다 몇 % 높았는지")

st.divider()

# ── 섹터·스타일·지수 비교 ────────────────────────────
s1, s2 = st.columns([3, 2], vertical_alignment="bottom")
s1.subheader("🧭 섹터·스타일")
chart_period = s2.segmented_control("차트 기간", list(CHART_PERIODS), default="1년", key="idx_period") or "1년"

left, right = st.columns(2, gap="large")
with left:
    try:
        sec_ret = gm.returns_table(gm.get_closes(tuple(gm.SECTOR_ETFS)))[period]
        sec_ret.index = [f"{gm.SECTOR_ETFS[t]} ({t})" for t in sec_ret.index]
        show_chart(returns_bar(sec_ret, f"섹터 ETF 수익률 ({period}, 히트맵 기간을 따름)", height=400))
    except Exception as e:
        st.warning(f"섹터 ETF 시세를 불러오지 못했습니다: {str(e)[:80]}")

with right:
    style_tickers = tuple(sorted({t for pair in gm.STYLE_PAIRS.values() for t in pair}))
    style = _since(gm.get_closes(style_tickers).ffill(), CHART_PERIODS[chart_period])
    ratios = {}
    for label, (num, den) in gm.STYLE_PAIRS.items():
        if num not in style or den not in style:  # Yahoo가 일괄 조회에서 종목을 비워 보낼 때
            continue
        r = (style[num] / style[den]).dropna()
        if len(r):
            ratios[label] = r / r.iloc[0] * 100
    if not ratios:
        st.warning("스타일 ETF 시세를 불러오지 못했습니다 (잠시 후 새로고침)")
    else:
        show_chart(line_chart(ratios, f"스타일 상대강도 (시작 = 100, {chart_period})", hline=100, decimals=1,
                              height=400))
    st.caption("100보다 위로 오르면 앞쪽(분자)이 상대적으로 강세")

names = {v[0]: k for k, v in gm.INDICES.items()}
picked = st.multiselect("비교할 지수", list(names), default=list(names))
if picked:
    sub = _since(idx_closes[[names[n] for n in picked]].ffill(), CHART_PERIODS[chart_period]).dropna()
    norm = sub / sub.iloc[0] * 100
    show_chart(line_chart({n: norm[names[n]] for n in picked}, f"지수 비교 (시작 = 100, {chart_period})",
                          hline=100, decimals=1))
