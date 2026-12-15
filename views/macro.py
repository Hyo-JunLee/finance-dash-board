from datetime import datetime

import numpy as np
import pandas as pd
import streamlit as st

from data import macro as m
import config
from data.econ_calendar import get_macro_releases, refresh_bucket
from data.surprise import get_surprises
from ui import (DOWN_COLOR, RELEASE_CSS, UP_COLOR, calendar_html, how_to_read, bar_chart, curve_chart, fedwatch_html, kpi, line_chart, regime_chart, release_board,
                render_release_insights, show_chart)

PERIODS = {"1년": 1, "3년": 3, "5년": 5, "10년": 10}

head_l, head_r = st.columns([3, 1], vertical_alignment="bottom")
head_l.title("매크로 (미국)")
head_l.caption(f"조회 시각 {datetime.now():%Y-%m-%d %H:%M}")
how_to_read(
    "**출처**: 경제지표 = FRED (발표 당일 반영, 15분 캐시) · 금리·기대인플레 = 재무부 종가 + CNBC 실시간 · 변동성·달러 = Yahoo",
    "**경기 국면**: 규칙 기반 판단 (AI 아님) · 매달 갱신 (CFNAI는 약 3주 늦게, PCE는 다음 달 말 발표)",
    "**상회 빨강 / 하회 파랑**은 방향만 뜻하며 좋고 나쁨이 아님 (예: 실업률·물가 상회는 보통 부정적)",
    where=head_l)
years = PERIODS[head_r.segmented_control("차트 기간", list(PERIODS), default="3년") or "3년"]
cutoff = pd.Timestamp.now() - pd.DateOffset(years=years)


def clip(s: pd.Series) -> pd.Series:
    return s[s.index >= cutoff]


def _rel(group: str):
    """탭 발표 현황 (df, {지표명: 행}). 실패하면 (None, {}) — 카드는 배지 없이, 보드는 안내만."""
    with st.spinner("발표 일정·컨센서스 불러오는 중... (첫 로딩은 10초 정도)"):
        try:
            df = get_macro_releases(group, refresh_bucket())
        except Exception:
            return None, {}
    return df, {r["지표"]: r for r in df.to_dict("records")}


def _releases(group: str, note: str, df) -> None:
    """탭별 발표 현황 보드: 지표마다 전월비·전년비, 예상 대비, 발표 시각, 다음 발표 D-day."""
    st.markdown("**📋 발표 현황** · " + ("최신값 · 반영일 · 다음 발표일" if group == "금융 여건"
                                          else "전월비·전년비 · 컨센서스 대비 · 다음 발표일"))
    if df is None:
        st.warning("발표 현황을 불러오지 못했습니다 (FRED·Nasdaq 응답 없음). 잠시 뒤 새로고침하세요.")
        return
    # 전월비와 전년비의 기준 기간이 다르면 이유를 적는다 (예: 1년 전 값이 셧다운으로 미발표 → 공식 전년비 없음)
    base = df["지표"].str.replace(r" (전월비|전년비)$", "", regex=True)
    lagged = [b for b, g in df.groupby(base, sort=False) if g["기준"].nunique() > 1 and len(g) == 2]
    if lagged:
        note += (f" · {', '.join(lagged)}: 전년비가 전월비보다 기준 기간이 이름 — 1년 전 값이 없으면(예: 2025년 10월 CPI 셧다운 미발표) "
                 "그 달 공식 전년비가 발표되지 않음")
    release_board(df, note=note)


with st.spinner("FRED 지표 불러오는 중... (첫 로딩은 최대 30초)"):
    m.warmup()

def _regime() -> None:
    """맨 위 매크로 국면: 성장(CFNAI 3개월 평균) × 물가(근원 PCE 3개월 연율 − 2%) 사분면과 최근 12개월 궤적."""
    from data.macro_regime import QUADRANTS, quadrant, regime_history
    try:
        h = regime_history(12)
    except Exception as e:
        st.caption(f"국면 판단 데이터를 불러오지 못했습니다: {str(e)[:80]}")
        return
    g, i = h["성장"].iloc[-1], h["물가"].iloc[-1]
    name, desc = quadrant(g, i)
    edge = abs(g) < 0.1  # 성장 축이 0 근처면 한 달 사이에 국면 이름이 쉽게 뒤집힘
    with st.container(border=True):
        l, r = st.columns([3, 2], gap="large")
        with l:
            show_chart(regime_chart(h))
        with r:
            st.markdown(f"**🧭 매크로 국면 · {h.index[-1]:%Y년 %m월}**")
            st.markdown(f"### {name}" + (" (경계 근처)" if edge else ""))
            st.markdown(desc)
            prev = h.iloc[-4] if len(h) >= 4 else h.iloc[0]
            st.markdown(f"- 성장: 시카고 연은 활동지수 3개월 평균 **{g:+.2f}** (3개월 전 {prev['성장']:+.2f}, 0 = 추세 성장)\n"
                        f"- 물가: 근원 PCE 3개월 연율 **{i + 2:.1f}%** (목표 대비 {i:+.1f}%p, 3개월 전 {prev['물가'] + 2:.1f}%)\n"
                        f"- 최근 12개월: " + " · ".join(f"{k} {v}개월" for k, v in h["국면"].value_counts().items()))
            if edge:
                st.caption("성장 축이 0(추세 성장) 바로 옆이라 다음 달 지표에 따라 국면 이름이 바뀌기 쉬움")


def _path_change(today) -> None:
    """📈 시장 금리 경로의 변화: 오늘·1주 전·1개월 전 경로 비교 + 고정 회의 3개의 일별 이력."""
    from data.fedwatch import path_compare
    try:
        pc = path_compare(today)
    except Exception as e:
        st.caption(f"금리 경로 이력을 불러오지 못했습니다: {str(e)[:80]}")
        return
    snap, daily, asof = pc["snap"], pc["daily"], pc["asof"]
    if snap.empty:
        return
    st.markdown("**📈 시장이 반영한 금리 경로의 변화** · 지표·발언 뒤 기대가 어느 쪽으로 움직였나")
    notes = []
    for label in ("1주 전", "1개월 전"):
        both = snap[["오늘", label]].dropna()
        if both.empty:
            continue
        # 약 6개월 뒤 회의 기준 (맨 끝 월물은 거래가 적어 잡음이 큼)
        far = min(both.index, key=lambda d: abs((d - today).days - 180))
        d = (both.at[far, "오늘"] - both.at[far, label]) * 100
        near = (both.iloc[0]["오늘"] - both.iloc[0][label]) * 100
        tone = "상향 (매파적 재평가)" if d >= 3 else "하향 (비둘기파적 재평가)" if d <= -3 else "거의 그대로"
        notes.append(f"{label} 대비: {far:%y/%m} 회의 후 금리 기대 **{d:+.0f}bp** → 경로 {tone} · 다음 회의 {near:+.0f}bp")
    if notes:
        st.markdown("  \n".join(notes))
    l, r = st.columns(2, gap="large")
    lab = [f"{d:%y/%m}" for d in snap.index]
    with l:
        cols = {f"{k} ({asof[k]:%m/%d})" if asof.get(k) else k: pd.Series(snap[k].values, index=lab) for k in snap}
        show_chart(line_chart(cols, "회의별 '회의 후 시장 금리' — 오늘 vs 1주·1개월 전", unit="%"))
    with r:
        recent = daily[daily.index >= pd.Timestamp(today) - pd.DateOffset(months=3)]
        show_chart(line_chart({f"{d:%y/%m/%d} 회의 후": recent[d].dropna() for d in recent.columns},
                              "고정 회의별 기대 금리 추이 (최근 3개월)", unit="%"))
    how_to_read(
        "각 날짜의 30일 연방기금금리 선물 종가로 그날의 경로를 다시 계산 (위 확률표와 같은 방식, 지연 시세)",
        "선이 위로 가면 시장이 금리를 더 높게(인하 기대 축소·인상 기대 확대) 보게 됐다는 뜻")


@st.cache_data(ttl=3600, show_spinner=False)
def _fed_events(today) -> list[dict]:
    from data.fed_comms import upcoming_events
    return upcoming_events(10, today)


def _fed_comms(today) -> None:
    """🗣️ 연준 커뮤니케이션: FOMC 성명서 비교 + 연준 인사 발언 (AI 요약은 alerts.py가 미리 만들어 둔 것)."""
    import plotly.graph_objects as go
    from data import fed_comms as fc
    from data.macro_regime import fomc_meetings
    from ui import SERIES_COLORS, _base_layout, fomc_summary_html, speech_cards_html
    st.markdown("**🗣️ 연준 커뮤니케이션** · 성명서에서 무엇이 바뀌었나, 연준 인사들은 어느 쪽으로 기울었나")
    meetings = fomc_meetings()
    t_stmt, t_speech = st.tabs(["📜 FOMC 성명서·기자회견", "🎙️ 연준 인사 발언"])
    with t_stmt:
        released = fc.released_meetings(meetings)[-8:]
        if not released:
            st.caption("성명서를 찾지 못했습니다.")
        else:
            pick = st.selectbox("회의", list(reversed(released)), format_func=lambda d: f"{d:%Y-%m-%d} 결정",
                                key="fomc_pick", label_visibility="collapsed")
            view = fc.build_statement_view(pick, meetings)
            if view:
                st.html(fomc_summary_html(view))
                st.caption(f"출처: [연준 보도자료]({fc.statement_url(pick)}) · 단어 단위 비교는 코드 (AI 아님)")
            else:
                st.caption("성명서 원문을 불러오지 못했습니다.")
            from data import fomc_presconf as fp
            from ui import presconf_html
            st.markdown("**🎙️ 의장 기자회견**")
            st.html(presconf_html(pick, fc._load(fp.STORE, {}).get(pick.isoformat()), fp.pdf_url(pick)))
    with t_speech:
        bo = fc.blackout(meetings, today)
        if bo:
            start, end, dec = bo
            if start <= today <= end:
                st.info(f"🤫 지금은 블랙아웃 기간 ({start:%m/%d}~{end:%m/%d}, {dec:%m/%d} FOMC) — 연준 인사들이 통화정책 관련 "
                        "공개 발언을 하지 않는 기간이라 발언 공백은 정상임")
            else:
                st.caption(f"다음 블랙아웃: {start:%m/%d}~{end:%m/%d} ({dec:%m/%d} FOMC)")
        try:
            ev = _fed_events(today)
        except Exception:
            ev = []
        if ev:
            lines = []
            for x in ev[:6]:
                d = x["time"] or x["date"]
                when = f"{d:%m/%d}({'월화수목금토일'[d.weekday()]})" + (f" {x['time']:%H:%M}" if x["time"] else "")
                lines.append(f"- {when} · **{x['speaker']}** · {x['kind']} — {x['topic']}")
            st.markdown("**예정된 연설·증언 (한국 시각)**\n" + "\n".join(lines))
        speeches = sorted(fc.load_speeches(), key=lambda s: s["time"], reverse=True)
        scored = [s for s in speeches if s["policy_relevant"] and not s.get("stance_unverified")]
        if scored:
            fig = go.Figure()
            people = list(dict.fromkeys(s.get("speaker_ko") or s["speaker"] for s in reversed(scored)))
            palette = SERIES_COLORS + ["#c678dd", "#e5c07b", "#56b6c2", "#be5046", "#98c379", "#d19a66", "#61afef"]
            for name, color in zip(people, palette * 2):
                pts = [s for s in scored if (s.get("speaker_ko") or s["speaker"]) == name]
                fig.add_scatter(x=[pd.Timestamp(s["time"]) for s in pts], y=[s["stance"] for s in pts], name=name,
                                mode="markers", marker=dict(size=11, color=color, line=dict(width=1, color="#111")),
                                text=[s["headline"] for s in pts], hovertemplate="%{text}<extra>" + name + "</extra>")
            fig = _base_layout(fig, "연준 인사별 정책 성향 (AI 판정, +2 강한 매파 ~ −2 강한 비둘기파)", "", 260, legend=True)
            fig.update_yaxes(range=[-2.5, 2.5], tickvals=[-2, -1, 0, 1, 2],
                             ticktext=["강한 비둘기", "비둘기", "중립", "매파", "강한 매파"])
            show_chart(fig)
        if speeches:
            st.html(speech_cards_html(speeches[:8]))
            how_to_read(
                "**출처**: 연준 이사회 연설·증언 RSS (이사 = 모두 FOMC 상시 투표권자) + 지역 연은 6곳 총재 연설 원고 "
                "(뉴욕·리치먼드·댈러스·샌프란시스코·클리블랜드·보스턴)",
                "AI가 원문을 읽고 판정 · 근거 인용문이 원문에 그대로 있는지 코드로 확인 (확인 안 되면 점수 보류)",
                "10분마다 새 연설 점검 · 원고 없는 패널·인터뷰는 아래 '뉴스로 본 발언'에서")
        else:
            st.caption("아직 분석된 연설이 없습니다 (alerts.py가 10분마다 새 연설을 분석).")
        st.markdown("**📰 뉴스로 본 발언** · 원고 없는 질의응답·인터뷰·패널 포함, 최근 3일")
        try:
            groups = _fed_remarks()
        except Exception:
            groups = None
        if groups:
            from ui import remarks_html
            st.html(remarks_html(groups))
            how_to_read(
                "**출처**: 구글 뉴스 검색 (연준 이사·지역 연은 총재 이름 + Fed) · 기사 제목·매체·시각만 보여 줌",
                "AI 성향 판정 없음: 제목은 기자의 요약이라 원문 근거를 확인할 수 없음 · 금리·물가 등 정책 단어가 든 제목만",
                "날짜는 미국 현지 기준 · 애틀랜타 연은 총재는 아직 대상 아님 · 30분마다 갱신")
        elif groups is None:
            st.caption("뉴스를 불러오지 못했습니다.")
        else:
            st.caption("최근 3일 동안 통화정책 관련 발언 기사가 없습니다.")


@st.cache_data(ttl=1800, show_spinner=False)
def _fed_remarks() -> list[dict]:
    from data import fed_remarks
    return fed_remarks.recent()


CITI_PERIODS = {"6개월": 6, "1년": 12, "2년": 24}


def _citi_surprise() -> None:
    """씨티식 서프라이즈 지수: 지표별로 표준화한 서프라이즈의 3개월 지수가중 평균 (data/surprise.py)."""
    from data.rates import NOMINAL, get_treasury_curve
    from data.surprise import HALF_LIFE_DAYS, WINDOW_DAYS, citi_series, contributions
    from ui import dual_axis_chart
    c1, c2 = st.columns([3, 2], vertical_alignment="bottom")
    c1.markdown("##### 📈 서프라이즈 지수 (씨티 방식) — 최근 발표가 예상보다 얼마나 좋았나·높았나")
    months = CITI_PERIODS[c2.segmented_control("기간", list(CITI_PERIODS), default="1년", key="citi_period") or "1년"]
    with st.spinner("2년치 발표치 불러오는 중... (처음 한 번만 수 분, 이후엔 새 날짜만)"):
        z, idx = citi_series(110)
    if z.empty or idx.empty:
        st.info("서프라이즈 데이터를 불러오지 못했습니다.")
        return
    start = pd.Timestamp.now().normalize() - pd.DateOffset(months=months)
    idx = idx[idx.index >= start]
    if idx.empty:
        st.info("지수를 계산할 발표가 부족합니다.")
        return
    last = idx.ffill().iloc[-1]
    month_ago = idx[idx.index <= idx.index[-1] - pd.Timedelta(days=30)].ffill()
    prev = month_ago.iloc[-1] if len(month_ago) else last
    cols = st.columns(4)
    for col, g, good in ((cols[0], "성장", "경기에 좋게"), (cols[1], "물가", "높게")):
        v = last.get(g)
        if v is None or v != v:
            continue
        col.metric(f"{g} 서프라이즈 지수", f"{v:+.0f}", f"1개월 전 대비 {v - prev.get(g, v):+.0f}", delta_color="off",
                   delta_arrow="off", border=True,
                   help=f"+면 최근 {WINDOW_DAYS}일 발표가 예상보다 {good} 나왔다는 뜻. 100 = 평균 1 표준편차만큼 서프라이즈")
    curve = get_treasury_curve((start - pd.DateOffset(months=4)).date(), NOMINAL)
    y2 = curve["2 Yr"].dropna()
    y2_3m = ((y2 - y2.shift(63)) * 100).dropna()
    y2_3m = y2_3m[y2_3m.index >= start]
    g = idx["성장"].dropna() if "성장" in idx else pd.Series(dtype=float)
    both = pd.concat([g, y2_3m], axis=1, join="inner").dropna()
    corr = both.corr().iloc[0, 1] if len(both) > 20 else float("nan")
    cols[2].metric("2년물 3개월 변화", f"{y2_3m.iloc[-1]:+.0f}bp" if len(y2_3m) else "-", border=True,
                   help="재무부 종가 기준 63영업일 변화")
    cols[3].metric("성장 지수 ↔ 2년물 3개월 변화 상관", f"{corr:+.2f}" if corr == corr else "-", border=True,
                   help="선택한 기간의 일별 상관. +일수록 '지표가 예상보다 좋으면 2년물이 오르는' 관계가 뚜렷함")

    def _read(v, up, down):
        if v != v:
            return "-"
        if abs(v) < 15:
            return "예상과 비슷하게 나오는 중(±15 이내)"
        return ("크게 " if abs(v) >= 50 else "") + (up if v > 0 else down)
    st.markdown(f"**지금 읽기**: 성장 지표는 {_read(last.get('성장', float('nan')), '예상보다 좋게 나오는 중', '예상보다 나쁘게 나오는 중')}, "
                f"물가 지표는 {_read(last.get('물가', float('nan')), '예상보다 높게 나오는 중', '예상보다 낮게 나오는 중')}.")
    l, r = st.columns(2, gap="large")
    with l:
        show_chart(line_chart({k: idx[k].dropna() for k in ("성장", "물가") if k in idx},
                              "성장·물가 서프라이즈 지수", hline=0, decimals=0, height=300))
    with r:
        show_chart(dual_axis_chart({"성장 서프라이즈 지수 (왼쪽)": g}, {"2년물 3개월 변화 (오른쪽, bp)": y2_3m},
                                   "성장 서프라이즈 vs 2년물 금리", right_unit="bp", height=300))
    with st.expander("🔍 지금 지수에 크게 기여한 발표"):
        asof = idx.index[-1]
        a, b2 = st.columns(2, gap="large")
        for col, grp in ((a, "성장"), (b2, "물가")):
            con = contributions(z, asof, grp)
            if con.empty:
                continue
            with col:
                st.markdown(f"**{grp}**")
                st.dataframe(con[["발표(KST)", "지표", "실제", "예상", "z", "기여"]].style.format({"z": "{:+.1f}", "기여": "{:+.0f}"}),
                             hide_index=True, width="stretch",
                             column_config={"발표(KST)": st.column_config.DatetimeColumn(format="MM/DD")})
    how_to_read(
        f"**계산**: 발표마다 (실제 − 예상)을 그 지표의 과거 서프라이즈 표준편차로 나눠 z로 만들고(±3에서 자름), "
        f"최근 {WINDOW_DAYS}일 z를 반감기 {HALF_LIFE_DAYS}일로 가중 평균 × 100",
        "실업률·실업수당 청구는 높을수록 경기에 나빠 부호를 뒤집음 · 성장 = 고용·주택·성장·소비·심리·제조업, 물가 = 물가 지표",
        "씨티 지수의 지표 가중치(시장 영향도)는 비공개라 모든 지표를 같은 무게로 둠 · 출처: Nasdaq 경제 캘린더")


st.html(RELEASE_CSS)  # 카드 배지·발표 현황 보드 공용 스타일
def _safe(fn, what: str) -> None:
    """차트 하나가 실패해도 탭 나머지는 그대로."""
    try:
        fn()
    except Exception as e:
        st.caption(f"{what}을(를) 불러오지 못했습니다: {str(e)[:80]}")


def _wages() -> None:
    """👷 임금 상승률: 평균 시간당 임금(월간) · 고용비용지수 임금(분기, 구성 변화 영향 적음)."""
    def draw():
        ahe, eci = m.fred("CES0500000003", "yoy"), m.fred("ECIWAG", "yoy")
        show_chart(line_chart({"평균 시간당 임금": clip(ahe), "고용비용지수(ECI) 임금": clip(eci)},
                              "임금 상승률 (전년비)", unit="%", decimals=1, hline=3.5,
                              hline_label="약 3.5% = 물가 2%와 맞는 수준(생산성 1.5% 가정)"))
    _safe(draw, "임금 상승률")


def _ism() -> None:
    """🏭 ISM 제조업·서비스업 PMI (Nasdaq 캘린더 발표치, 최근 약 2년 — FRED에서 ISM이 빠져 대신)."""
    def draw():
        man, svc = m.nasdaq_actuals("ISM 제조업 PMI"), m.nasdaq_actuals("ISM 서비스업 PMI")
        if man.empty and svc.empty:
            raise RuntimeError("발표치 없음")
        show_chart(line_chart({"제조업": man, "서비스업": svc}, "ISM PMI (최근 약 2년, 발표일 기준)", decimals=1,
                              hline=50, hline_label="50 = 확장·위축 경계"))
    _safe(draw, "ISM PMI")


def _sloos() -> None:
    """🌡️ 은행 대출태도 (연준 SLOOS, 분기): 기준을 강화한 은행 비율 − 완화한 은행 비율."""
    def draw():
        show_chart(line_chart({"기업대출 (대·중견)": clip(m.fred("DRTSCILM")), "기업대출 (소기업)": clip(m.fred("DRTSCIS")),
                               "신용카드": clip(m.fred("DRTSCLCC"))},
                              "은행 대출태도 (기준 강화 − 완화, %p · 분기)", unit="%p", decimals=1, hline=0,
                              hline_label="0 위 = 대출 조이는 은행이 더 많음"))
    _safe(draw, "은행 대출태도")


def _fx_commodities() -> None:
    """💱 달러·원자재를 그 가격을 움직이는 거시 변수와 겹쳐 본다 (가격 카드는 데일리 브리핑)."""
    from ui import dual_axis_chart
    st.caption("가격 자체는 데일리 브리핑의 환율·원자재 카드 · 여기선 왜 움직였는지 보는 짝을 겹쳐 그림 (점선 = 오른쪽 축)")
    vals = {}

    def load():
        y2, y10 = m.yields("2Y"), m.yields("10Y")
        y2d = y2.groupby(y2.index.normalize()).last()
        y10d = y10.groupby(y10.index.normalize()).last()
        vals.update(dxy=m.yahoo("DX-Y.NYB"), gold=m.yahoo("GC=F"), copper=m.yahoo("HG=F"), wti=m.yahoo("CL=F"),
                    real=m.fred("DFII10"), bei=m.breakeven_10y(), y10=y10d)
        for key, sym in (("de", "DE2Y-DE"), ("jp", "JP2Y-JP")):
            try:
                f = m.cnbc_history(sym)
                vals[key] = (y2d.reindex(f.index, method="ffill") - f).dropna()
            except Exception:
                vals[key] = pd.Series(dtype=float)
        cg = (vals["copper"] / vals["gold"].reindex(vals["copper"].index, method="ffill") * 1000).dropna()
        vals["cg"] = cg
    try:
        load()
    except Exception as e:
        st.caption(f"달러·원자재 데이터를 불러오지 못했습니다: {str(e)[:80]}")
        return
    v = vals
    c = st.columns(6)
    with c[0]:
        kpi("달러인덱스", v["dxy"])
    with c[1]:
        kpi("미−독 2년 금리차", v["de"], unit="%p", delta_unit="bp", delta_scale=100, delta_decimals=0,
            help="미국 2년물 − 독일 2년물 (CNBC) · 달러/유로를 움직이는 정책 금리 기대 차이")
    with c[2]:
        kpi("10년 실질금리", v["real"], unit="%", delta_unit="bp", delta_scale=100, delta_decimals=0,
            help="물가연동채(TIPS) 10년물 · 금을 들고 있을 때 포기하는 실질 수익")
    with c[3]:
        kpi("금 ($/oz)", v["gold"], decimals=0)
    with c[4]:
        kpi("구리/금 비율 (×1000)", v["cg"], decimals=3, help="구리($/lb) ÷ 금($/oz) × 1000 · 오르면 성장 기대")
    with c[5]:
        kpi("WTI ($/bbl)", v["wti"])
    l, r = st.columns(2)
    with l:
        right = {k: clip(s) for k, s in (("미−독 2년 금리차", v["de"]), ("미−일 2년 금리차", v["jp"])) if len(s)}
        show_chart(dual_axis_chart({"달러인덱스 (왼쪽)": clip(v["dxy"])}, right, "달러인덱스 vs 미국−독일·일본 2년물 금리차",
                                   left_fmt=".1f", right_fmt=".2f", right_unit="%p", zero_line=False))
    with r:
        show_chart(dual_axis_chart({"금 (왼쪽, $)": clip(v["gold"])}, {"10년 실질금리 (오른쪽, 뒤집음)": clip(v["real"])},
                                   "금 vs 10년 실질금리 (오른쪽 축 뒤집음: 실질금리 하락 = 위)",
                                   left_fmt=",.0f", right_fmt=".2f", right_unit="%", right_reverse=True, zero_line=False))
    l, r = st.columns(2)
    with l:
        show_chart(dual_axis_chart({"구리/금 비율 (왼쪽, ×1000)": clip(v["cg"])}, {"미 10년물 (오른쪽)": clip(v["y10"])},
                                   "구리/금 비율 vs 미 10년물 (성장 기대)", left_fmt=".3f", right_fmt=".2f",
                                   right_unit="%", zero_line=False))
    with r:
        show_chart(dual_axis_chart({"WTI (왼쪽, $)": clip(v["wti"])}, {"10년 기대인플레 (오른쪽)": clip(v["bei"])},
                                   "WTI vs 10년 기대인플레(BEI)", left_fmt=".1f", right_fmt=".2f", right_unit="%",
                                   zero_line=False))
    how_to_read(
        "**달러 vs 금리차**: 같이 움직이면 금리 기대가 달러를 끄는 것, 금리차와 따로 달러만 오르면 위험 회피 수요",
        "**금 vs 실질금리**: 보통 반대로 움직임 (축을 뒤집어 같은 방향으로 보이게 함) · 둘이 벌어지면 중앙은행 매입·지정학 수요",
        "**구리/금**: 경기 민감 금속 ÷ 안전자산 → 10년물과 함께 오르면 성장 기대로 금리가 오르는 것",
        "**WTI vs BEI**: 유가가 기대인플레를 끌어올리면 연준이 물가 기대를 걱정할 근거",
        "출처: 달러인덱스·금·구리·WTI = Yahoo 선물 종가 · 독일·일본 2년물 = CNBC (최근 2년 일별, 그 전 주별) · "
        "실질금리 = FRED DFII10 · 미 국채 = 재무부 + CNBC")


def _michigan() -> None:
    """🔥 미시간대 기대인플레 1년·5년 (Nasdaq 발표치, 속보·확정 모두, 최근 약 2년)."""
    def draw():
        one, five = m.nasdaq_actuals("미시간대 1년 기대인플레"), m.nasdaq_actuals("미시간대 5년 기대인플레")
        if one.empty and five.empty:
            raise RuntimeError("발표치 없음")
        show_chart(line_chart({"1년 후": one, "5년 후 (장기)": five}, "미시간대 소비자 기대인플레 (최근 약 2년)",
                              unit="%", decimals=1, hline=2, hline_label="연준 목표 2%"))
    _safe(draw, "미시간대 기대인플레")


def _world_calendar() -> None:
    """이번 주 전 세계 경제지표·중앙은행 일정 (data/world_calendar.py)."""
    from data.consensus import parse_value
    from data.econ_calendar import actuals_bucket, ff_fetched_at, get_week_actuals
    from data.world_calendar import COUNTRY, get_world_actuals, get_world_calendar
    try:
        cal = get_world_calendar()
    except Exception as e:
        st.warning(f"일정을 불러오지 못했습니다: {e}")
        return
    if cal.empty:
        st.info("표시할 일정이 없습니다.")
        return
    c1, c2 = st.columns([2, 5])
    with c1:
        impacts = st.pills("중요도", ["High", "Medium", "Low"], default=["High", "Medium"], selection_mode="multi",
                           format_func={"High": "🔴 높음", "Medium": "🟠 중간", "Low": "🟡 낮음"}.get, key="wc_impact")
    present = [c for c in COUNTRY if c in set(cal["_cur"])]
    with c2:
        countries = st.pills("나라", present, default=present, selection_mode="multi", format_func=COUNTRY.get,
                             key="wc_country")
    view = cal[cal["_impact"].isin(list(impacts or []) + ["Holiday"]) & cal["_cur"].isin(countries or [])].copy()
    if view.empty:
        st.info("고른 조건에 맞는 일정이 없습니다.")
        return
    actuals = {}
    for fn in (get_week_actuals, get_world_actuals):
        try:
            actuals.update(fn(actuals_bucket()))
        except Exception:
            pass
    now = pd.Timestamp.now(tz="Asia/Seoul")
    mode = st.segmented_control("보기", ["달력", "표"], default="달력", key="wc_mode", label_visibility="collapsed") or "달력"
    if mode == "달력":
        cal_view = view.assign(실제=view["_key"].map(actuals))
        st.html(calendar_html(cal_view, now))
    view.insert(0, "", view["일시(KST)"].map(lambda t: "✅" if t <= now else ""))
    view.insert(view.columns.get_loc("예상"), "실제", view["_key"].map(actuals))
    view[["실제", "예상", "이전"]] = view[["실제", "예상", "이전"]].fillna("-")
    view["중요도"] = view["중요도"].str.split().str[0]
    view["일시(KST)"] = view["일시(KST)"].map(lambda t: f"{t:%m/%d}({'월화수목금토일'[t.weekday()]}) {t:%H:%M}")
    view = view.drop(columns=["_cur", "_impact", "_key"]).reset_index(drop=True)

    def _actual_style(df: pd.DataFrame) -> pd.DataFrame:
        styles = pd.DataFrame("", index=df.index, columns=df.columns)
        for i in df.index:
            a, f = parse_value(df.at[i, "실제"]), parse_value(df.at[i, "예상"])
            if a is not None:
                color = UP_COLOR if f is not None and a > f else DOWN_COLOR if f is not None and a < f else "inherit"
                styles.at[i, "실제"] = f"color: {color}; font-weight: 600"
        return styles

    if mode == "표":
        _calendar_table(view, _actual_style)
    fetched = ff_fetched_at()
    st.caption(f"{len(view)}개 일정 · 일정 수신 {fetched:%m/%d %H:%M} · 이번 주만" if fetched else f"{len(view)}개 일정 · 이번 주만")
    _calendar_help()


def _calendar_table(view: pd.DataFrame, style) -> None:
    st.dataframe(
        view.style.apply(style, axis=None), hide_index=True, width="stretch",
        height=38 + 35 * min(len(view), 20),
        column_config={
            "": st.column_config.TextColumn(width=28, help="✅ 발표 완료"),
            "일시(KST)": st.column_config.TextColumn(width=108),
            "나라": st.column_config.TextColumn(width=90),
            "중요도": st.column_config.TextColumn("", width=30, help="🔴 높음 · 🟠 중간 · 🟡 낮음 · ⚪ 휴일"),
            "지표": st.column_config.TextColumn(width=240),
            "실제": st.column_config.TextColumn(width=64, help="예상보다 높으면 빨강, 낮으면 파랑 (좋고 나쁨 판단 아님)"),
            "예상": st.column_config.TextColumn(width=58),
            "이전": st.column_config.TextColumn(width=58),
        },
    )


def _calendar_help() -> None:
    how_to_read(
        "달력: 한국 날짜 월~금 · 토요일 새벽(미국 금요일) 일정은 금요일 칸에 '토', 일요일 일정은 월요일 칸에 '일'을 붙여 표시 · "
        "지표명 굵기 = 중요도 (굵게 높음 · 보통 중간 · 흐리게 낮음) · ✅ 발표 완료 · 실제가 예상보다 높으면 빨강, 낮으면 파랑 · 예 = 예상, 전 = 이전 · 정렬이 필요하면 '표'",
        "일정·중요도·예상·이전: ForexFactory 이번 주 일정 (무료 파일엔 다음 주가 없음) · 중요도 = 발표 때 그 통화가 얼마나 움직일지에 대한 ForexFactory 평가",
        "🇰🇷 국내는 ForexFactory에 없어 따로 붙임: Nasdaq 전 세계 일정의 한국 항목(실제치 포함, 중요도는 직접 지정 — CPI·GDP·수출 🔴, "
        "실업률·경상수지·산업생산·수입·무역수지 🟠, 그 밖 🟡) + 금통위 🔴 10:00 · 캐나다·뉴질랜드·스위스는 뺌",
        "실제: 미국은 데일리 브리핑 일정표와 같음 (BLS·BEA 직접 + Nasdaq), 그 밖은 Nasdaq 전 세계 일정에서 같은 나라·같은 시각 항목을 "
        "이전치·예상치·이름으로 맞춤 → 못 맞춘 일정은 '-' (중국 일부·발언·회의 등)",
        "미국 외 지표명은 자주 나오는 것만 한글로, 나머지는 원문 · 데일리 브리핑엔 미국 일정만",
    )


@st.fragment(run_every="60s")  # 1분마다 다시 그림: 발표 시간대엔 2분 캐시라 ⚡속보가 바로 반영, 그 밖엔 캐시 그대로라 가벼움
def _body() -> None:
    from data.release_insight import load as load_insights
    render_release_insights(load_insights())
    _regime()
    tabs = st.tabs(["🗓️ 경제 캘린더", "🏛️ 통화정책", "🔥 물가", "👷 고용", "🏭 성장·소비", "🌡️ 금융 여건", "💱 달러·원자재", "🎯 서프라이즈"])

    with tabs[0]:
        _world_calendar()

    # ── 통화정책 (수익률 곡선·장단기 금리차는 채권 화면) ───────────────
    with tabs[1]:
        from data.macro_regime import fomc_meetings, next_fomc
        from data.fed_rate import with_statement
        upper, lower, y2 = m.fred("DFEDTARU"), m.fred("DFEDTARL"), m.yields("2Y")
        try:
            meetings_all = fomc_meetings()
        except Exception:
            meetings_all = []
        upper, lower, rate_src = with_statement(upper, lower, meetings_all)  # 현재 범위는 성명서 우선 (FRED는 하루 늦음)
        mid = (upper + lower) / 2
        y2d = y2.groupby(y2.index.normalize()).last()
        gap = ((y2d - mid.reindex(y2d.index, method="ffill")) * 100).dropna()
        today = datetime.now().date()
        nxt = next_fomc(today)
        c = st.columns(4)
        with c[0]:
            st.metric("기준금리 (목표 범위)", f"{lower.iloc[-1]:.2f}~{upper.iloc[-1]:.2f}%",
                      f"직전 변경 {upper[upper.diff() != 0].index[-1]:%Y-%m-%d}", delta_color="off", delta_arrow="off",
                      border=True, help="연방기금금리 목표 범위 · 현재 값은 가장 최근 FOMC 성명서(결정 직후 반영), "
                                       "과거 흐름은 FRED DFEDTARL·DFEDTARU (하루 한 번 갱신) · "
                                       f"지금 값 출처: {rate_src}")
        from data.fedwatch import fedwatch
        fw, fw_err = [], ""
        try:
            fw = fedwatch(today)
        except Exception as e:
            fw_err = str(e)
        with c[1]:
            if nxt:
                d = (nxt - today).days
                first = fw[0] if fw and fw[0]["날짜"] == nxt else None
                prob = (f" · 인상 {first['인상']:.0%}" if first and first["인상"] >= max(first["동결"], first["인하"])
                        else f" · 인하 {first['인하']:.0%}" if first and first["인하"] > first["동결"]
                        else f" · 동결 {first['동결']:.0%}" if first else "")
                st.metric("다음 FOMC 결정", f"{nxt:%m/%d}({'월화수목금토일'[nxt.weekday()]})",
                          ("오늘" if d == 0 else f"D-{d}") + prob, delta_color="off", delta_arrow="off", border=True,
                          help="연준 공식 일정 · 결정은 회의 마지막 날 미 동부 14:00 (한국 다음 날 새벽 3~4시) · "
                               "확률은 아래 FedWatch 방식 계산")
            else:
                st.metric("다음 FOMC 결정", "-", border=True)
        with c[2]:
            g = gap.iloc[-1]
            cuts = -g / 25
            st.metric("2년물 − 기준금리 중간값 (장기 참고)", f"{g:+.0f}bp",
                      f"인하 약 {cuts:.1f}회 반영" if g < 0 else f"인상 약 {-cuts:.1f}회 반영", delta_color="off",
                      delta_arrow="off", border=True,
                      help="2년물이 기준금리보다 낮으면 시장이 앞으로 2년간 인하를 기대한다는 뜻 (25bp = 1회로 단순 환산, "
                           "기간 프리미엄이 섞인 대리 지표 · 정확한 확률은 CME FedWatch)")
        with c[3]:
            kpi("2년물", y2, unit="%", delta_unit="bp", delta_scale=100, delta_decimals=0)
        st.markdown("**📊 FOMC 회의별 금리 변경 확률** · CME FedWatch 방식 (30일 연방기금금리 선물로 직접 계산)")
        if fw:
            st.html(fedwatch_html(fw, today, upper.iloc[-1]))
            how_to_read(
                "**시장 금리** = 100 − 월물 선물 가격 (Yahoo, 지연) · 회의 전후 금리를 그 달 평균에서 풀고, 변화를 25bp 단위 확률로 나눔",
                "이번 달에 회의가 있으면 회의 전 금리 = 지금 실효금리(EFFR, FRED 하루 늦게) · **누적** = 지금 실효금리 대비",
                "CME 내부 데이터와 소수점 차이가 날 수 있고, 먼 월물은 거래가 적어 덜 정확")
        else:
            st.caption(f"연방기금금리 선물을 불러오지 못했습니다: {fw_err[:80] or '데이터 없음'}")
        _path_change(today)
        l, r = st.columns(2)
        with l:
            show_chart(line_chart({"기준금리 상단": clip(upper), "기준금리 하단": clip(lower), "2년물": clip(y2)},
                                  "기준금리와 2년물", unit="%"))
        with r:
            show_chart(line_chart({"2년물 − 기준금리": clip(gap)}, "시장이 반영한 정책 경로 (2년물 − 기준금리 중간값)",
                                  unit="bp", hline=0, hline_label="0 아래 = 인하 기대", decimals=0))
        meetings = [d for d in fomc_meetings() if d >= today][:8]
        if meetings:
            st.caption("**FOMC 일정 (결정일)** · " + " · ".join(f"{d:%y/%m/%d}" for d in meetings)
                       + " · 출처: federalreserve.gov · 수익률 곡선·장단기 금리차·연준 유동성(대차대조표)은 채권 화면")
        st.markdown("**🌐 주요 중앙은행** · 정책금리와 다음 결정일")
        from data.central_banks import meetings as cb_meetings, policy_rates
        from ui import central_bank_html
        try:
            st.html(central_bank_html(policy_rates(), cb_meetings(), today))
            how_to_read(
                "**출처**: FRED(연준·ECB 예금금리) · 영란은행 통계 · 일본은행 통계(무담보 콜금리 → 0.25%p 단위로 정책 목표 추정) · 한국은행",
                "일정은 각 중앙은행 공식 페이지 (결정 발표일, 현지 날짜) · 주요국 국채 금리는 채권 화면 🌍 탭")
        except Exception as e:
            st.caption(f"중앙은행 정보를 불러오지 못했습니다: {str(e)[:80]}")
        _fed_comms(today)

    # ── 물가 ─────────────────────────────────────────────
    with tabs[2]:
        rel_df, rel = _rel("물가")
        cpi, core, pce = m.fred("CPIAUCNS", "yoy"), m.fred("CPILFENS", "yoy"), m.fred("PCEPILFE", "yoy")
        bei, fwd = m.breakeven_10y(), m.fred("T5YIFR")
        pct_kw = dict(unit="%", delta_unit="%p", freq="M")
        c = st.columns(4)
        with c[0]:
            kpi("CPI (전년비)", cpi, **pct_kw, release=rel.get("CPI 전년비"))
        with c[1]:
            kpi("근원 CPI (전년비)", core, **pct_kw, release=rel.get("근원 CPI 전년비"))
        with c[2]:
            kpi("근원 PCE (전년비)", pce, **pct_kw, help="연준이 목표로 삼는 물가 지표", release=rel.get("근원 PCE 전년비"))
        with c[3]:
            kpi("10년 기대인플레(BEI)", bei, unit="%", delta_unit="bp", delta_scale=100, delta_decimals=0,
                help="명목 10년물 − 물가연동채(TIPS) 10년물")
        _releases("물가", "전월비는 계절조정 지수, CPI 전년비는 BLS 공식과 같은 원계열 기준", rel_df)

        l, r = st.columns(2)
        with l:
            show_chart(line_chart(
                {"CPI": clip(cpi), "근원 CPI": clip(core), "근원 PCE": clip(pce)},
                "물가 상승률 (전년비)", unit="%", hline=2, hline_label="연준 목표 2%",
            ))
        with r:
            show_chart(line_chart(
                {"10년 BEI": clip(bei), "5년 후 5년 기대인플레": clip(fwd)},
                "시장 기대인플레이션", unit="%", hline=2, hline_label="2%",
            ))
        l, r = st.columns(2)
        with l:  # 연준이 실제로 보는 모멘텀: 최근 3·6개월 연율 (전년비는 1년 전 기저효과가 섞여 느림)
            show_chart(line_chart(
                {"근원 PCE 3개월 연율": clip(m.fred("PCEPILFE", "ann3")), "근원 PCE 6개월 연율": clip(m.fred("PCEPILFE", "ann6")),
                 "근원 CPI 3개월 연율": clip(m.fred("CPILFESL", "ann3"))},
                "물가 모멘텀 (최근 3·6개월 연율)", unit="%", hline=2, hline_label="연준 목표 2%"))
        with r:  # 어디서 끈적한가: 근원 상품 · 주거 · 주거 제외 서비스
            show_chart(line_chart(
                {"근원 상품": clip(m.fred("CUSR0000SACL1E", "yoy")), "주거": clip(m.fred("CUSR0000SAH1", "yoy")),
                 "주거 제외 서비스": clip(m.fred("CUSR0000SASL2RS", "yoy"))},
                "근원 CPI 구성 (전년비)", unit="%", hline=0))
        _michigan()
        how_to_read(
            "**3개월 연율** = 최근 3개월 상승률을 1년치로 환산 (연준이 '최근 추세'로 보는 숫자)",
            "**주거 제외 서비스** = CPI 서비스 중 주거비(임대료) 제외, 흔히 '슈퍼코어'에 가까운 개념")

    # ── 고용 ─────────────────────────────────────────────
    with tabs[3]:
        rel_df, rel = _rel("고용")
        nfp, ur = m.fred("PAYEMS", "diff"), m.fred("UNRATE")
        claims, claims4 = m.fred("ICSA") / 1000, m.fred("IC4WSA") / 1000
        jolts = m.fred("JTSJOL") / 1000
        c = st.columns(4)
        with c[0]:
            kpi("비농업 고용 증감", nfp, unit="K", decimals=0, freq="M", help="전월 대비 일자리 증감(천 명)",
                release=rel.get("비농업 고용 증감"))
        with c[1]:
            kpi("실업률", ur, unit="%", delta_unit="%p", decimals=1, freq="M", release=rel.get("실업률"))
        with c[2]:
            kpi("신규 실업수당 청구", claims, unit="K", decimals=0, help="주간, 천 건", release=rel.get("신규 실업수당 청구"))
        with c[3]:
            kpi("JOLTS 구인건수", jolts, unit="M", decimals=2, freq="M", release=rel.get("JOLTS 구인건수"))
        _releases("고용", "신규·계속 실업수당 청구는 주간(기준 = 해당 주 마지막 날) · 시간당 임금은 민간 전체", rel_df)

        l, r = st.columns(2)
        with l:
            show_chart(bar_chart(clip(nfp), "비농업 고용 증감 (천 명)", unit="K"))
        with r:
            show_chart(line_chart({"실업률": clip(ur)}, "실업률", unit="%", decimals=1))
        l, r = st.columns(2)
        with l:
            show_chart(line_chart(
                {"신규 청구": clip(claims), "4주 평균": clip(claims4)},
                "신규 실업수당 청구 (천 건)", unit="K", decimals=0,
            ))
        with r:
            show_chart(line_chart({"구인건수": clip(jolts)}, "JOLTS 구인건수 (백만 건)", unit="M"))
        l, r = st.columns(2)
        with l:
            sahm = m.fred("SAHMREALTIME")
            show_chart(line_chart({"삼 법칙 지표": clip(sahm)}, f"삼 법칙 (경기침체 신호, 최근 {sahm.iloc[-1]:.2f})",
                                  unit="%p", hline=0.5, hline_label="0.5 이상 = 침체 신호", decimals=2))
        with r:
            show_chart(line_chart({"자발적 이직률": clip(m.fred("JTSQUR"))}, "JOLTS 자발적 이직률 (노동시장 열기)",
                                  unit="%", decimals=1))
        _wages()
        how_to_read(
            "**삼 법칙** = 실업률 3개월 평균이 직전 12개월 최저보다 몇 %p 올랐나 (0.5 이상이면 과거 침체와 거의 겹침)",
            "**자발적 이직률**이 높을수록 일자리를 쉽게 옮긴다는 뜻 = 임금 상승 압력")

    # ── 성장·소비 ────────────────────────────────────────
    with tabs[4]:
        rel_df, rel = _rel("성장·소비")
        gdp = m.fred("A191RL1Q225SBEA")
        retail_mom, retail_yoy = m.fred("RSAFS", "mom"), m.fred("RSAFS", "yoy")
        ip = m.fred("INDPRO", "yoy")
        houst = m.fred("HOUST") / 1000
        c = st.columns(4)
        with c[0]:
            kpi("실질 GDP (전기비 연율)", gdp, unit="%", delta_unit="%p", decimals=1, freq="Q",
                release=rel.get("실질 GDP (전기비 연율)"))
        with c[1]:
            kpi("소매판매 (전월비)", retail_mom, unit="%", delta_unit="%p", freq="M", release=rel.get("소매판매 전월비"))
        with c[2]:
            kpi("산업생산 (전년비)", ip, unit="%", delta_unit="%p", freq="M", release=rel.get("산업생산 전년비"))
        with c[3]:
            kpi("주택착공 (연율)", houst, unit="M", decimals=2, freq="M", help="계절조정 연율, 백만 호",
                release=rel.get("주택착공 (연율)"))
        _releases("성장·소비", "GDP는 속보→잠정→확정으로 수정되며 발표는 가장 최근 수정일 · 주택착공·건축허가는 계절조정 연율", rel_df)

        l, r = st.columns(2)
        with l:
            show_chart(bar_chart(clip(gdp), "실질 GDP 성장률 (전기비 연율)", unit="%", decimals=1))
        with r:
            show_chart(line_chart(
                {"소매판매": clip(retail_yoy), "산업생산": clip(ip)},
                "소매판매·산업생산 (전년비)", unit="%", hline=0,
            ))
        l, r = st.columns(2)
        with l:
            now_q = m.fred("GDPNOW")
            q = now_q.index[-1]
            st.metric(f"GDPNow · {q.year}년 {q.quarter}분기 성장률 추정", f"{now_q.iloc[-1]:.1f}%",
                      f"직전 분기 확정치 {gdp.iloc[-1]:.1f}%", delta_color="off", delta_arrow="off", border=True,
                      help="애틀랜타 연은 GDPNow: 분기 GDP 발표 전, 나온 지표로 이번 분기 성장률(전기비 연율)을 실시간 추정 · FRED")
            show_chart(line_chart({"주택착공": clip(houst)}, "주택착공 (연율, 백만 호)", unit="M", height=220))
        with r:
            show_chart(line_chart({"CFNAI 3개월 평균": clip(m.fred("CFNAIMA3"))}, "시카고 연은 활동지수 (0 = 추세 성장)",
                                  hline=0, hline_label="−0.7 아래 = 침체 위험", decimals=2, height=330))
        _ism()

    # ── 금융 여건 ────────────────────────────────────────
    with tabs[5]:
        rel_df, rel = _rel("금융 여건")
        hy, ig, nfci = m.fred("BAMLH0A0HYM2"), m.fred("BAMLC0A0CM"), m.fred("NFCI")
        vix, move, dxy = m.yahoo("^VIX"), m.yahoo("^MOVE"), m.yahoo("DX-Y.NYB")
        spread_kw = dict(unit="%p", delta_unit="bp", delta_scale=100, delta_decimals=0)
        c = st.columns(6)
        with c[0]:
            kpi("하이일드 스프레드", hy, **spread_kw, release=rel.get("하이일드 스프레드"))
        with c[1]:
            kpi("투자등급 스프레드", ig, **spread_kw, release=rel.get("투자등급 스프레드"))
        with c[2]:
            kpi("VIX", vix)
        with c[3]:
            kpi("MOVE", move, help="미 국채 변동성 지수")
        with c[4]:
            kpi("달러 인덱스", dxy)
        with c[5]:
            kpi("금융여건지수(NFCI)", nfci, decimals=3, help="0보다 크면 평균보다 긴축적", release=rel.get("금융여건지수 NFCI"))
        _releases("금융 여건", "시장·주간 지표라 컨센서스가 없음 · 기준 = 데이터 날짜, 발표 = FRED 반영일, 이전 = 직전 관측값", rel_df)

        l, r = st.columns(2)
        with l:
            show_chart(line_chart({"하이일드": clip(hy), "투자등급": clip(ig)}, "회사채 신용 스프레드", unit="%p"))
        with r:
            show_chart(line_chart({"VIX": clip(vix)}, "VIX (주식 변동성)"))
        _sloos()
        st.caption("신용 스프레드·NFCI는 무료 실시간 소스가 없어 FRED(1일\\~1주 지연) 사용")

    # ── 달러·원자재 (가격은 데일리 브리핑 카드, 여기선 거시 변수와 겹쳐 보기) ──────
    with tabs[6]:
        _fx_commodities()

    # ── 서프라이즈 ───────────────────────────────────────
    with tabs[7]:
        _citi_surprise()
        st.divider()
        st.markdown("##### 발표별 서프라이즈 (최근 12주)")
        c1, c2 = st.columns([1, 3], vertical_alignment="bottom")
        weeks = {"4주": 4, "8주": 8, "12주": 12}[c1.segmented_control("기간", ["4주", "8주", "12주"], default="8주",
                                                                    key="sup_weeks") or "8주"]
        with st.spinner("발표치 불러오는 중... (처음엔 12주치 약 30초, 이후엔 새 날짜만)"):
            sup_all = get_surprises(12)
        cats = ["고용", "물가", "성장·소비", "심리·제조업", "주택"]
        picked = c2.pills("분야", cats, default=cats, selection_mode="multi", key="sup_cats") or cats
        if sup_all.empty:
            st.info("서프라이즈 데이터를 불러오지 못했습니다.")
        else:
            since = pd.Timestamp.now() - pd.DateOffset(weeks=weeks)
            sup = sup_all[(sup_all["발표(KST)"] >= since) & sup_all["분야"].isin(picked)]
            d = sup["_diff"]
            beat, miss, inline = (d > 0).sum(), (d < 0).sum(), (d == 0).sum()
            c = st.columns(4)
            c[0].metric("발표", f"{len(sup)}건", border=True)
            c[1].metric("예상 상회", f"{beat}건", f"{beat / max(len(sup), 1) * 100:.0f}%", delta_color="off",
                        delta_arrow="off", border=True)
            c[2].metric("예상 하회", f"{miss}건", f"{miss / max(len(sup), 1) * 100:.0f}%", delta_color="off",
                        delta_arrow="off", border=True)
            c[3].metric("부합", f"{inline}건", border=True)

            # 주간 서프라이즈 균형: (상회 − 하회) 건수. 지표 단위가 달라 크기 대신 방향만 센다
            weekly = (sup.assign(w=sup["발표(KST)"].dt.to_period("W-FRI").dt.start_time,
                                 s=np.sign(sup["_diff"])).groupby("w")["s"].sum())
            l, r = st.columns(2)
            with l:
                show_chart(bar_chart(weekly, "주간 서프라이즈 균형 (상회 − 하회 건수)", height=240))
            with r:  # 성장·물가 따로 누적: '성장은 예상보다 강하고 물가도 예상보다 높다' 같은 흐름
                from data.macro_regime import surprise_index
                idx = surprise_index(sup)
                if not idx.empty:
                    show_chart(line_chart({c: idx[c] for c in ("성장", "물가") if c in idx},
                                          "누적 서프라이즈 (상회 +1 · 하회 −1)", hline=0, decimals=0, height=240))
            how_to_read(
                "**누적 서프라이즈**: 성장 = 고용·주택·성장·소비·심리·제조업 지표, 물가 = 물가 지표",
                "선이 오르면 예상보다 높게 나오는 발표가 이어진다는 뜻 (씨티 서프라이즈 지수의 단순판)")

            def _sup_style(df: pd.DataFrame) -> pd.DataFrame:
                styles = pd.DataFrame("", index=df.index, columns=df.columns)
                for i, v in sup["_diff"].items():
                    if v:
                        color = UP_COLOR if v > 0 else DOWN_COLOR
                        styles.at[i, "서프라이즈"] = f"color: {color}; font-weight: 600"
                return styles

            table = sup[["발표(KST)", "분야", "지표", "실제", "예상", "이전", "서프라이즈"]].copy()
            table["발표(KST)"] = table["발표(KST)"].map(lambda t: f"{t:%m/%d}({'월화수목금토일'[t.weekday()]}) {t:%H:%M}")
            st.dataframe(table.style.apply(_sup_style, axis=None), hide_index=True, width="stretch",
                         height=min(38 + 35 * len(table), 600),
                         column_config={"발표(KST)": st.column_config.TextColumn()})
        how_to_read(
            "**출처**: Nasdaq 경제 캘린더 (실제·예상·이전 모두 같은 출처)",
            "상회 빨강 / 하회 파랑은 방향만 뜻하며 좋고 나쁨을 판단하지 않음 (예: 실업률·물가 상회는 보통 부정적)",
            "주간 균형은 지표 단위가 달라 건수로만 계산")


_body()
