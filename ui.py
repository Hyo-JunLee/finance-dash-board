"""여러 화면에서 공유하는 UI 조각."""
import html
import re

import pandas as pd
import streamlit as st

_NEWS_CSS = """
<style>
.news-item { padding: 0.55rem 0; border-bottom: 1px solid rgba(128,128,128,0.18); }
.news-item a { text-decoration: none; font-weight: 600; line-height: 1.4; }
.news-item a:hover { text-decoration: underline; }
.news-meta { font-size: 0.78rem; opacity: 0.65; margin-top: 0.15rem; }
.news-sum { font-size: 0.85rem; opacity: 0.8; margin-top: 0.2rem; }
.news-tag { display: inline-block; padding: 0 0.4rem; margin-right: 0.35rem; border-radius: 0.3rem;
            background: rgba(76,154,255,0.18); font-size: 0.72rem; }
.news-item mark { background: rgba(255,200,0,0.35); color: inherit; padding: 0 1px; }
.news-topic { display: inline-block; padding: 0 0.4rem; margin-left: 0.35rem; border-radius: 999px;
              border: 1px solid rgba(255,255,255,0.18); font-size: 0.68rem; opacity: 0.8; }
.news-more { margin-top: 0.25rem; font-size: 0.8rem; }
.news-more summary { cursor: pointer; opacity: 0.7; }
.news-more ul { margin: 0.25rem 0 0 1rem; padding: 0; }
.news-more li { margin: 0.15rem 0; }
.news-more a { font-weight: 400 !important; }
.news-meta-i { font-size: 0.72rem; opacity: 0.55; }
</style>
"""


def relative_time(ts: pd.Timestamp | None, now: pd.Timestamp) -> str:
    if ts is None or pd.isna(ts):
        return ""
    sec = (now - ts).total_seconds()
    if sec < 60:
        return "방금"
    if sec < 3600:
        return f"{int(sec // 60)}분 전"
    if sec < 86400:
        return f"{int(sec // 3600)}시간 전"
    return f"{ts:%m/%d %H:%M}"


def _highlight(text: str, query: str) -> str:
    text = html.escape(text)
    if not query:
        return text
    pattern = re.compile(re.escape(html.escape(query)), re.IGNORECASE)
    return pattern.sub(lambda m: f"<mark>{m.group(0)}</mark>", text)


def render_news(df: pd.DataFrame, query: str = "", show_summary: bool = True, others: dict | None = None) -> None:
    """뉴스 목록: 제목(링크)·출처·시각·주제 칩·요약. others={묶음 번호: 같은 사건의 다른 기사 df}면 '외 N건' 펼치기."""
    if df.empty:
        st.caption("표시할 뉴스가 없습니다.")
        return
    now = pd.Timestamp.now()
    e = html.escape
    items = []
    for row in df.itertuples():
        summary = (
            f'<div class="news-sum">{_highlight(row.summary, query)}</div>'
            if show_summary and row.summary else ""
        )
        topics = getattr(row, "group_topics", None) or getattr(row, "topics", None) or []
        chips = "".join(f'<span class="news-topic">{e(t)}</span>' for t in topics[:3])
        more = ""
        rest = (others or {}).get(getattr(row, "group", None))
        if rest is not None and len(rest):
            srcs = list(dict.fromkeys(rest["source"]))
            links = "".join(f'<li><a href="{e(r.link, quote=True)}" target="_blank">{e(r.source)} · {_highlight(r.title, query)}</a>'
                            f' <span class="news-meta-i">{relative_time(r.time, now)}</span></li>' for r in rest.itertuples())
            more = (f'<details class="news-more"><summary>같은 사건 외 {len(rest)}건 · {e(", ".join(srcs[:4]))}'
                    f'{" 등" if len(srcs) > 4 else ""}</summary><ul>{links}</ul></details>')
        items.append(
            f'<div class="news-item">'
            f'<a href="{e(row.link, quote=True)}" target="_blank">{_highlight(row.title, query)}</a>'
            f'<div class="news-meta"><span class="news-tag">{e(row.source)}</span>'
            f'{relative_time(row.time, now)}{chips}</div>{summary}{more}</div>'
        )
    st.markdown(_NEWS_CSS + "".join(items), unsafe_allow_html=True)


# ── 차트 ─────────────────────────────────────────────
# 다크 테마 기준 범주형 팔레트(고정 순서). 색 수보다 시리즈가 많으면 zip에서 뒤 시리즈가 빠지므로 넉넉히 둔다
# (2026-12-14: 지수 비교 4개 중 러셀 2000이 안 그려졌음)
SERIES_COLORS = ["#3987e5", "#d95926", "#199e70", "#c9a227", "#9b6bd6", "#8a8f98"]
# 상승·하락(양수·음수) 색은 국내 관례(상승 빨강, 하락 파랑)로 통일. 화면 CSS는 app.py가 :root 변수(--up 등)로 넣는다
UP_COLOR, DOWN_COLOR = "#e66767", "#3987e5"
UP_SOFT, DOWN_SOFT = "#ef8b8b", "#8fbaf0"                          # 옅은 배경 위 글자색
UP_BG, DOWN_BG = "rgba(230,103,103,.16)", "rgba(57,135,229,.18)"     # 알약·배지 배경
UP_AREA, DOWN_AREA = "rgba(230,103,103,0.15)", "rgba(57,135,229,0.15)"  # 차트 영역 채움
NEUTRAL_COLOR = "#8a8f98"
# 휴대폰(폭 640px 이하): Streamlit은 가로 칸을 전부 한 줄에 하나씩 세워 페이지가 매우 길어진다 (2026-12-14 점검: 데일리 브리핑 폰 23화면)
# - 차트 없이 숫자 카드(st.metric)만 있는 줄 → 한 줄에 2개
# - 데일리 브리핑 지수 카드(st-key-card_*) → 미니 차트·차트 기간 선택을 숨겨 아시아 세션 카드처럼 간결하게
MOBILE_CSS = """<style>@media (max-width: 640px) {
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"]):not(:has([data-testid="stPlotlyChart"])) {
    flex-flow: row wrap !important; gap: .6rem !important; }
  [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"]):not(:has([data-testid="stPlotlyChart"]))
    > [data-testid="stColumn"] { flex: 1 1 calc(50% - .3rem) !important; width: calc(50% - .3rem) !important;
    min-width: calc(50% - .3rem) !important; }
  [class*="st-key-card_"] [data-testid="stElementContainer"]:has([data-testid="stPlotlyChart"]),
  [class*="st-key-ov_period_"] { display: none !important; }  /* 차트를 감싼 칸째 숨겨야 빈 높이가 안 남음 */
  /* 차트와 숫자 카드가 섞인 줄(st.container(key="m2_…")로 감쌈): 차트 칸은 한 줄 통째, 숫자 칸은 2개씩 */
  [class*="st-key-m2_"] [data-testid="stHorizontalBlock"] { flex-flow: row wrap !important; gap: .6rem !important; }
  [class*="st-key-m2_"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:not(:has([data-testid="stPlotlyChart"])) {
    flex: 1 1 calc(50% - .3rem) !important; width: calc(50% - .3rem) !important; min-width: calc(50% - .3rem) !important; }
  [class*="st-key-m2_"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"]:has([data-testid="stPlotlyChart"]) {
    flex: 1 1 100% !important; width: 100% !important; min-width: 100% !important; }
  /* 한 칸 안에 위아래로 쌓인 숫자 카드(st.container(key="m2v_…")): 2개씩 가로로 */
  [class*="st-key-m2v_"] { flex-flow: row wrap !important; gap: .6rem !important; }
  [class*="st-key-m2v_"] > [data-testid="stElementContainer"] { flex: 1 1 calc(50% - .3rem) !important;
    width: calc(50% - .3rem) !important; min-width: calc(50% - .3rem) !important; }
  /* 경제 캘린더 필터 버튼(st.pills): 기본은 가로 스크롤 한 줄 → 줄바꿈 */
  [class*="st-key-wc_"] [data-testid="stButtonGroup"] > div { flex-wrap: wrap !important; }
}</style>"""  # 방향이 없는 값(비중 등) — 파랑은 하락으로 읽히므로 쓰지 않음
COLOR_VARS_CSS = (f"<style>:root {{ --up:{UP_COLOR}; --down:{DOWN_COLOR}; --up-soft:{UP_SOFT}; --down-soft:{DOWN_SOFT}; "
                  f"--up-bg:{UP_BG}; --down-bg:{DOWN_BG}; }}</style>")
_GRID = "rgba(255,255,255,0.08)"
_MUTED = "rgba(255,255,255,0.55)"


def _base_layout(fig, title: str | None, unit: str, height: int, legend: bool):
    # 제목은 맨 위, 범례는 그 아래 한 줄 (긴 범례가 제목과 겹치지 않게)
    top = (32 if title else 8) + (24 if legend else 0)
    fig.update_layout(
        title=dict(text=title, font=dict(size=14), x=0, xanchor="left", y=1, yanchor="top",
                   yref="container", pad=dict(t=8)) if title else None,
        height=height,
        margin=dict(l=8, r=8, t=top, b=8),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color=_MUTED, size=12),
        hovermode="x unified",
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, font=dict(size=11)),
    )
    fig.update_xaxes(showgrid=False, linecolor=_GRID, ticks="")
    fig.update_yaxes(gridcolor=_GRID, zeroline=False, ticksuffix=unit, ticks="")
    return fig


def line_chart(series: dict, title: str | None = None, unit: str = "", height: int = 280,
               hline: float | None = None, hline_label: str = "", decimals: int = 2):
    """여러 시리즈(동일 단위)를 한 축에 그린다. series: {이름: pd.Series}."""
    import plotly.graph_objects as go

    fig = go.Figure()
    for (name, s), color in zip(series.items(), SERIES_COLORS):
        fig.add_scatter(
            x=s.index, y=s.values, name=name, mode="lines",
            line=dict(color=color, width=2),
            hovertemplate=f"%{{y:,.{decimals}f}}{unit}",
        )
    if hline is not None:
        fig.add_hline(y=hline, line=dict(color=_MUTED, width=1, dash="dash"),
                      annotation_text=hline_label, annotation_position="top left",
                      annotation_font=dict(size=11, color=_MUTED))
    return _base_layout(fig, title, unit, height, legend=len(series) > 1)


def bar_chart(s, title: str | None = None, unit: str = "", height: int = 280, decimals: int = 0):
    """증감 막대: 양수 빨강, 음수 파랑 (주가와 같은 국내 관례)."""
    import plotly.graph_objects as go

    fig = go.Figure(go.Bar(
        x=s.index, y=s.values,
        marker=dict(color=[UP_COLOR if v >= 0 else DOWN_COLOR for v in s.values], line=dict(width=0)),
        hovertemplate=f"%{{y:,.{decimals}f}}{unit}<extra></extra>",
    ))
    fig.update_layout(bargap=0.25)
    return _base_layout(fig, title, unit, height, legend=False)


def corridor_chart(df, title: str | None = None, height: int = 340):
    """단기자금 금리 회랑: 기준금리 범위(음영) + IORB·역레포 금리(점선) + EFFR·SOFR·TGCR·SOFR 99%(실선)."""
    import plotly.graph_objects as go

    fig = go.Figure()
    fig.add_scatter(x=df.index, y=df["하단"], mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip")
    fig.add_scatter(x=df.index, y=df["상단"], mode="lines", line=dict(width=0), fill="tonexty",
                    fillcolor="rgba(150,150,150,0.15)", name="기준금리 범위", hoverinfo="skip")
    styles = {"IORB": dict(color=_MUTED, width=1.5, dash="dash"), "역레포 금리": dict(color=_MUTED, width=1.2, dash="dot"),
              "EFFR": dict(color=SERIES_COLORS[0], width=2), "SOFR": dict(color=SERIES_COLORS[1], width=2),
              "TGCR": dict(color=SERIES_COLORS[2], width=1.3), "SOFR 99%": dict(color=SERIES_COLORS[3], width=1.2)}
    for name, line in styles.items():
        if name in df:
            s = df[name].dropna()
            fig.add_scatter(x=s.index, y=s.values, name=name, mode="lines", line=line, hovertemplate="%{y:.2f}%")
    fig = _base_layout(fig, title, "%", height, legend=True)
    return fig.update_layout(legend=dict(orientation="h", yanchor="top", y=-0.2, xanchor="left", x=0),
                             margin=dict(t=32 if title else 8, b=72), hovermode="x unified")


def curve_chart(df, title: str | None = None, height: int = 300):
    """수익률 곡선: 행=만기(범주), 열=시점."""
    import plotly.graph_objects as go

    fig = go.Figure()
    for col, color, dash in zip(df.columns, SERIES_COLORS, ["solid", "dot", "dash", "dashdot", "longdash", "longdashdot"]):
        fig.add_scatter(
            x=df.index, y=df[col], name=col, mode="lines+markers",
            line=dict(color=color, width=2, dash=dash), marker=dict(size=8),
            hovertemplate="%{y:.2f}%",
        )
    fig = _base_layout(fig, title, "%", height, legend=True)
    # 범례는 차트 아래로: 시점이 4개면 폰에서 두 줄로 접히며 위쪽 제목을 덮음 (2026-12-15)
    return fig.update_layout(legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="left", x=0),
                             margin=dict(t=32 if title else 8, b=56))


def show_chart(fig) -> None:
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def treemap_click(fig, key: str) -> str | None:
    """트리맵을 그리고, 방금 누른 종목(잎) 칸의 id(종목 이름)를 돌려줌 — 아니면 None (섹터·전체 칸은 확대만).
    Plotly는 누른 칸으로 확대해 버리므로, 종목 칸을 누르면 uirevision을 올려 전체 화면으로 되돌림.
    Streamlit은 그림이 바뀌면 새 위젯으로 보고 선택을 비움 → 클릭은 그리기 전에 지난 선택값에서 읽음
    (덕분에 같은 칸을 다시 눌러도 새 클릭으로 잡히고, 닫은 차트가 저절로 되살아나지 않음)."""
    tr = fig.data[0]
    leaves = set(tr.ids) - set(tr.parents)
    prev = st.session_state.get(key)
    pts = list(prev.selection.points) if prev and getattr(prev, "selection", None) else []
    last = (pts[0].get("id") or pts[0].get("label")) if pts else None
    hit = last if last in leaves else None
    rev_key = f"_{key}_rev"
    if hit:
        st.session_state[rev_key] = st.session_state.get(rev_key, 0) + 1
    fig.update_layout(uirevision=st.session_state.get(rev_key, 0))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False},
                    on_select="rerun", selection_mode="points", key=key)
    return hit


def us_stock_chart(state: str = "chart_stock", key: str = "", avg_cost: dict | None = None) -> None:
    """고른 미국 종목 캔들 차트 (Yahoo, 1분 캐시 — 1분마다 갱신). state = 고른 (티커, 이름)이 담긴 세션 키,
    key = 위젯 키 꼬리표, avg_cost = {티커: 평균단가} (있으면 점선으로 표시)."""
    from data import global_markets as gm, kis
    from data.intraday import STOCK_SPANS, stock_ohlc
    pick = st.session_state.get(state)
    if not pick:
        return
    ticker, name = pick
    with st.container(border=True):
        h1, h2, h3 = st.columns([3, 4, 1], vertical_alignment="center")
        h1.markdown(f"**📈 {name}** · {ticker}")
        night = kis.available()  # 야간(주간거래) = 한투 분봉 — Yahoo엔 없음
        spans = ["1일", *(["야간"] if night else []), *[k for k in STOCK_SPANS if k != "1일"]]
        default = "야간" if night and gm.market_session(pd.Timestamp.now(tz=gm.NY)) == "야간" else "1일"
        span = h2.segmented_control("기간", spans, default=default, key=f"stock_span{key}",
                                    label_visibility="collapsed") or default
        if h3.button("닫기", key=f"stock_close{key}", on_click=lambda: st.session_state.update({state: None})):
            return
        try:
            df = kis.day_session_ohlc(ticker) if span == "야간" else stock_ohlc(ticker, span)
        except Exception as e:
            st.warning(f"차트를 불러오지 못했습니다: {e}")
            return
        if df.empty:
            st.info("야간(주간거래) 대상 종목이 아니거나 아직 거래가 없습니다." if span == "야간" else "차트 데이터가 없습니다.")
            return
        intraday = span == "야간" or STOCK_SPANS[span][1].endswith("m")
        last, first = df["Close"].iloc[-1], df["Open"].iloc[0]
        st.caption(f"마지막 {df.index[-1]:%m/%d %H:%M}{' KST' if intraday else ''} · \\${last:,.2f} "
                   f"(기간 시작 대비 {(last / first - 1) * 100:+.2f}%) · 고가 \\${df['High'].max():,.2f} · 저가 \\${df['Low'].min():,.2f}")
        fig = candle_chart(df, intraday=intraday)
        cost = (avg_cost or {}).get(ticker)
        lo, hi = df["Low"].min(), df["High"].max()
        if cost and not lo * 0.9 <= cost <= hi * 1.1:  # 가격대와 멀면 선 대신 글로 (y축이 늘어나 캔들이 납작해지지 않게)
            st.caption(f"평균단가 \\${cost:,.2f} — 이 기간 가격대보다 {'위' if cost > hi else '아래'} "
                       f"(현재가 대비 {(cost / last - 1) * 100:+.1f}%)")
        elif cost:
            fig.add_hline(y=cost, row=1, col=1, line=dict(color="#f0b429", width=1, dash="dot"),
                          annotation_text=f"평균단가 ${cost:,.2f}", annotation_position="top left",
                          annotation_font=dict(color="#f0b429", size=11))
        show_chart(fig)
        st.caption("Yahoo · 1일 1분봉·5일 5분봉(프리·애프터마켓 포함), 1개월 30분봉, 6개월·1년 일봉, 5년 주봉 · "
                   "야간 = 한국투자증권 미국 주간거래 1분봉(한국 10:00\~18:00 · 서머타임 09:00\~17:00, 거래가 얇아 봉이 듬성듬성) · "
                   "끌어서 이동, 두 번 눌러 원래 크기")


def kpi(label: str, s, unit: str = "", decimals: int = 2, delta_unit: str | None = None,
        delta_scale: float = 1, delta_decimals: int | None = None, freq: str = "D",
        help: str | None = None, release: dict | None = None) -> None:
    """최신값 + 직전 대비 변화 + 기준 시점. 매크로 지표는 좋고 나쁨이 방향마다 달라 색은 중립.
    release(발표 현황 한 줄)를 주면 카드 안에 발표 시각·다음 발표 D-day·예상 대비 배지를 붙이고,
    예상보다 높으면 빨강 / 낮으면 파랑 테두리."""
    if release is not None and s is not None and len(s) >= 2:
        key = "kpi_" + re.sub(r"\W", "_", label)
        with st.container(border=True, key=key):
            _kpi_metric(label, s, unit, decimals, delta_unit, delta_scale, delta_decimals, freq, help, border=False)
            st.html(release_badge_html(release))
        tone = release_tone(release)
        if tone:
            st.html(f"<style>.st-key-{key} {{ border-color:{UP_COLOR if tone == 'up' else DOWN_COLOR} !important; }}</style>")
        return
    _kpi_metric(label, s, unit, decimals, delta_unit, delta_scale, delta_decimals, freq, help, border=True)


def _kpi_metric(label, s, unit, decimals, delta_unit, delta_scale, delta_decimals, freq, help, border) -> None:
    if s is None or len(s) < 2:
        st.metric(label, "N/A", border=True)
        return
    last, prev, ts = s.iloc[-1], s.iloc[-2], s.index[-1]
    dd = decimals if delta_decimals is None else delta_decimals
    d = round((last - prev) * delta_scale, dd) + 0.0  # -0 표시 방지
    du = unit if delta_unit is None else delta_unit
    if (ts.hour, ts.minute) != (0, 0):
        asof = f"{ts:%m/%d %H:%M} 실시간"
    elif freq == "M":
        asof = f"{ts:%Y-%m}"
    elif freq == "Q":
        asof = f"{ts.year} Q{ts.quarter}"
    else:
        asof = f"{ts:%Y-%m-%d}"
    st.metric(
        label, f"{last:,.{decimals}f}{unit}",
        f"{d:+,.{dd}f}{du}",
        delta_color="off", delta_arrow="off" if d == 0 else "auto",
        delta_description=asof, border=border, help=help,
    )


# 발산형(히트맵): 파랑 ↔ 중립 회색 ↔ 빨강
DIVERGING_SCALE = [[0, "#256abf"], [0.5, "#383835"], [1, "#d03b3b"]]


def returns_bar(s, title: str | None = None, height: int = 360, unit: str = "%", sort: bool = True,
                decimals: int = 2):
    """수익률(%)·변화(bp) 가로 막대. sort=True면 큰 값이 위로. 값 라벨은 막대 끝에."""
    import plotly.graph_objects as go

    s = s.dropna()
    s = s.sort_values() if sort else s.iloc[::-1]  # 가로 막대는 아래부터 그려지므로 순서 유지 시 뒤집음
    fig = go.Figure(go.Bar(
        x=s.values, y=s.index, orientation="h",
        marker=dict(color=[UP_COLOR if v >= 0 else DOWN_COLOR for v in s.values], line=dict(width=0)),
        text=[f"{v:+.{decimals}f}{unit}" for v in s.values], textposition="outside", cliponaxis=False,
        textfont=dict(size=11, color="rgba(255,255,255,0.8)"),
        hovertemplate=f"%{{y}}: %{{x:+.{decimals}f}}{unit}<extra></extra>",
    ))
    fig.update_layout(bargap=0.3, hovermode="closest")
    fig = _base_layout(fig, title, unit, height, legend=False)
    lo, hi = min(0, s.min()), max(0, s.max())
    pad = (hi - lo) * 0.22 or 0.5  # 막대 끝 라벨이 축 글자·가장자리와 겹치지 않도록
    fig.update_xaxes(showgrid=True, gridcolor=_GRID, zeroline=True, zerolinecolor=_MUTED, ticksuffix=unit,
                     range=[lo - (pad if lo < 0 else 0), hi + pad])
    fig.update_yaxes(showgrid=False, ticksuffix="")
    fig.update_layout(hovermode="closest", margin=dict(r=48))
    return fig


# ── 금리 분해 (채권 > 곡선 분해) ─────────────────────
DECOMP_COLORS = {"실제 금리": "rgba(255,255,255,0.92)", "추정 금리": "rgba(255,255,255,0.55)",
                 "기대 단기금리 경로": "#3987e5", "텀 프리미엄": "#d95926", "모형 오차": "#8a8f98"}


def _vline(fig, x, text, **kw):
    fig.add_vline(x=x, line=dict(color=_MUTED, width=1, dash="dot"), **kw)
    fig.add_annotation(x=x, y=1, yref="paper", text=text, showarrow=False, xanchor="right", yanchor="top",
                       font=dict(size=10, color=_MUTED), **kw)


def decomp_cum_chart(cum, title: str, model_end=None, height: int = 340):
    """기준일 = 0 누적 변화(bp): 두 요인은 색 영역, 실제·추정 금리는 선."""
    import plotly.graph_objects as go
    fig = go.Figure()
    for c in ("기대 단기금리 경로", "텀 프리미엄"):
        if c in cum:
            s = cum[c].dropna()
            fig.add_scatter(x=s.index, y=s.values, name=c, mode="lines", fill="tozeroy",
                            line=dict(color=DECOMP_COLORS[c], width=1.5),
                            fillcolor=DECOMP_COLORS[c].replace("#3987e5", "rgba(57,135,229,0.22)")
                            .replace("#d95926", "rgba(217,89,38,0.22)"),
                            hovertemplate="%{y:+.1f}bp")
    for c, dash, w in (("추정 금리", "dash", 1.5), ("실제 금리", "solid", 2.5)):
        if c in cum:
            s = cum[c].dropna()
            fig.add_scatter(x=s.index, y=s.values, name=c + (" (모형)" if c == "추정 금리" else " (재무부 종가)"),
                            mode="lines", line=dict(color=DECOMP_COLORS[c], width=w, dash=dash),
                            hovertemplate="%{y:+.1f}bp")
    fig.add_hline(y=0, line=dict(color=_MUTED, width=1))
    if model_end is not None and "실제 금리" in cum and cum["실제 금리"].dropna().index[-1] > model_end:
        _vline(fig, model_end, f"모형 공개 ~{model_end:%m/%d}")
    fig = _base_layout(fig, title, "bp", height, legend=True)
    fig.update_yaxes(ticksuffix="bp")
    return fig


def decomp_level_chart(df, title: str, model_end=None, height: int = 420):
    """위: 실제·추정 금리와 기대 단기금리 경로(%) · 아래: 텀 프리미엄(%) — 둘의 합이 추정 금리."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.65, 0.35], vertical_spacing=0.06)
    for c, dash, w in (("실제 금리", "solid", 2.5), ("추정 금리", "dash", 1.5), ("기대 단기금리 경로", "solid", 2)):
        s = df[c].dropna()
        fig.add_scatter(x=s.index, y=s.values, name=c, mode="lines", row=1, col=1,
                        line=dict(color=DECOMP_COLORS[c], width=w, dash=dash), hovertemplate="%{y:.2f}%")
    s = df["텀 프리미엄"].dropna()
    fig.add_scatter(x=s.index, y=s.values, name="텀 프리미엄", mode="lines", row=2, col=1, fill="tozeroy",
                    line=dict(color=DECOMP_COLORS["텀 프리미엄"], width=1.5), fillcolor="rgba(217,89,38,0.22)",
                    hovertemplate="%{y:.2f}%")
    fig.add_hline(y=0, line=dict(color=_MUTED, width=1), row=2, col=1)
    fig = _base_layout(fig, title, "%", height, legend=True)
    fig.update_yaxes(ticksuffix="%", showgrid=True, gridcolor=_GRID)
    fig.update_xaxes(showgrid=False)
    fig.add_annotation(x=0, xref="paper", y=0.35, yref="paper", text="텀 프리미엄", showarrow=False,
                       xanchor="left", yanchor="bottom", font=dict(size=11, color=DECOMP_COLORS["텀 프리미엄"]))
    return fig


def decomp_waterfall(ch: dict, title: str, height: int = 340):
    """실제 금리 변화 = 기대 단기금리 경로 + 텀 프리미엄 + 모형 오차 (bp). 막대 색은 누적 차트의 요인 색과 같게."""
    import plotly.graph_objects as go
    a, p, t = ch["실제 금리"], ch["기대 단기금리 경로"], ch["텀 프리미엄"]
    vals = {"기대경로": p, "텀 프리미엄": t, "모형 오차": a - p - t, "= 실제 변화": a}
    colors = [DECOMP_COLORS["기대 단기금리 경로"], DECOMP_COLORS["텀 프리미엄"], DECOMP_COLORS["모형 오차"],
              "rgba(255,255,255,0.85)"]
    fig = go.Figure(go.Bar(
        x=list(vals), y=list(vals.values()), marker=dict(color=colors, line=dict(width=0)),
        text=[f"{v:+.0f}bp" for v in vals.values()], textposition="outside", cliponaxis=False,
        textfont=dict(size=12, color="rgba(255,255,255,0.85)"),
        hovertemplate="%{x}: %{y:+.1f}bp<extra></extra>",
    ))
    fig.update_layout(bargap=0.35)
    fig = _base_layout(fig, title, "bp", height, legend=False)
    lo, hi = min(0, *vals.values()), max(0, *vals.values())
    pad = (hi - lo) * 0.18 or 2
    fig.update_layout(hovermode="closest")
    fig.update_yaxes(ticksuffix="bp", zeroline=True, zerolinecolor=_MUTED, range=[lo - pad, hi + pad])
    return fig


def event_chart(summ, current=None, current_label: str = "", title: str | None = None, unit: str = "bp",
                height: int = 300):
    """FOMC 이벤트 스터디: 과거 평균 경로(선) + 25~75% 구간(음영) + 이번 회의(주황). x = 결정일 기준 영업일."""
    import plotly.graph_objects as go
    x = list(summ.index)
    fig = go.Figure()
    fig.add_scatter(x=x, y=summ["상위75%"], mode="lines", line=dict(width=0), showlegend=False, hoverinfo="skip")
    fig.add_scatter(x=x, y=summ["하위25%"], mode="lines", line=dict(width=0), fill="tonexty",
                    fillcolor="rgba(57,135,229,0.18)", name="과거 25~75%", hoverinfo="skip")
    fig.add_scatter(x=x, y=summ["평균"], mode="lines", name=f"과거 평균 ({int(summ['회의 수'].max())}회)",
                    line=dict(color="#3987e5", width=2), hovertemplate="t%{x:+d}: %{y:+.1f}" + unit)
    if current is not None and current.notna().any():
        c = current.dropna()
        fig.add_scatter(x=list(c.index), y=c.values, mode="lines+markers", name=current_label,
                        line=dict(color="#f0a35a", width=2.5), marker=dict(size=5),
                        hovertemplate="t%{x:+d}: %{y:+.1f}" + unit)
    fig.add_vline(x=0, line=dict(color=_MUTED, width=1, dash="dot"))
    fig.add_hline(y=0, line=dict(color=_MUTED, width=1))
    fig = _base_layout(fig, title, unit, height, legend=True)
    fig.update_layout(hovermode="x unified")
    fig.update_xaxes(tickvals=[-10, -5, 0, 5, 10], ticktext=["t−10", "t−5", "결정일", "t+5", "t+10"], range=[-10.5, 10.5])
    fig.update_yaxes(ticksuffix=unit, showgrid=True, gridcolor=_GRID)
    return fig


def dual_axis_chart(left: dict, right: dict, title: str | None = None, left_unit: str = "", right_unit: str = "",
                    height: int = 300, left_fmt: str = "+.0f", right_fmt: str = "+.0f", right_reverse: bool = False,
                    zero_line: bool = True):
    """왼쪽 축 시리즈들(실선) + 오른쪽 축 시리즈들(점선). {이름: Series}.
    left_fmt·right_fmt: 마우스 값·눈금 형식 · right_reverse: 오른쪽 축 위아래 뒤집기 (반대로 움직이는 관계를 겹쳐 볼 때)."""
    import plotly.graph_objects as go
    fig = go.Figure()
    for (name, s), color in zip(left.items(), SERIES_COLORS):
        fig.add_scatter(x=s.index, y=s.values, name=name, mode="lines", line=dict(color=color, width=2),
                        hovertemplate=f"%{{y:{left_fmt}}}{left_unit}")
    for (name, s), color in zip(right.items(), ["rgba(255,255,255,0.75)", "#f0a35a"]):
        fig.add_scatter(x=s.index, y=s.values, name=name, mode="lines", yaxis="y2",
                        line=dict(color=color, width=1.5, dash="dot"), hovertemplate=f"%{{y:{right_fmt}}}{right_unit}")
    if zero_line:
        fig.add_hline(y=0, line=dict(color=_MUTED, width=1))
    fig = _base_layout(fig, title, left_unit, height, legend=True)
    fig.update_yaxes(showgrid=True, gridcolor=_GRID)
    fig.update_layout(yaxis2=dict(overlaying="y", side="right", showgrid=False, ticksuffix=right_unit,
                                  tickformat=right_fmt.lstrip("+"), zeroline=False, color=_MUTED,
                                  autorange="reversed" if right_reverse else True))
    return fig


def _money(v: float, krw: bool) -> str:
    """시총·가격 표기: 원화 = 조·억원, 달러 = $T·$B."""
    if krw:
        return f"{v / 1e12:,.1f}조원" if v >= 1e12 else f"{v / 1e8:,.0f}억원"
    return f"${v / 1e12:,.2f}T" if v >= 1e12 else f"${v / 1e9:,.1f}B"


def treemap(df, color_range: float, height: int = 620, root: str = "S&P 500 대형주",
            price_col: str | None = None, price_label: str = "현재가", krw: bool = False):
    """섹터 > 종목 트리맵. 크기=시가총액, 색=수익률(%). 섹터·전체 수익률은 시총 가중 평균.
    price_col이 있으면 종목에 마우스를 올렸을 때 가격도 (price_label: '현재가' 또는 '종가'). krw = 원화 표기."""
    import plotly.graph_objects as go

    sectors = df.groupby("섹터").apply(
        lambda g: pd.Series({"시가총액": g["시가총액"].sum(),
                             "수익률": (g["수익률"] * g["시가총액"]).sum() / g["시가총액"].sum()}),
        include_groups=False,
    )
    total_ret = (df["수익률"] * df["시가총액"]).sum() / df["시가총액"].sum()
    ids = [root] + list(sectors.index) + list(df["종목"])
    parents = [""] + [root] * len(sectors) + list(df["섹터"])
    values = [df["시가총액"].sum()] + list(sectors["시가총액"]) + list(df["시가총액"])
    rets = [total_ret] + list(sectors["수익률"]) + list(df["수익률"])

    # 글씨 크기: 칸 면적(시총 비중)의 제곱근에 비례 → 큰 종목은 크게, 작은 칸은 Plotly가 알아서 줄임
    share = pd.Series(values[1 + len(sectors):], dtype=float) / values[0]
    stock_px = (11 + 56 * share ** 0.5).clip(11, 24).round().astype(int)
    sizes = [14] + [15] * len(sectors) + list(stock_px)
    # textfont.size를 배열로 주면 Plotly가 트리맵을 그리지 못해서 칸마다 HTML span으로 크기 지정
    text = [f"<span style='font-size:{z}px'><b>{i}</b></span><br>"
            f"<span style='font-size:{max(10, round(z * 0.78))}px'>{r:+.2f}%</span>"
            for z, i, r in zip(sizes, ids, rets)]

    n_head = 1 + len(sectors)
    prices = [""] * n_head + ([f"{price_label} " + (f"{p:,.0f}원" if krw else f"${p:,.2f}") + "<br>"
                               if p == p else "" for p in df[price_col]] if price_col else [""] * len(df))
    caps = [_money(v, krw) for v in values]
    fig = go.Figure(go.Treemap(
        ids=ids, labels=ids, parents=parents, values=values, branchvalues="total",
        customdata=list(zip(rets, text, prices, caps)),
        marker=dict(colors=rets, colorscale=DIVERGING_SCALE, cmid=0, cmin=-color_range, cmax=color_range,
                    line=dict(width=2, color="#0e1117"),  # 타일 사이 2px 간격
                    colorbar=dict(ticksuffix="%", thickness=10, len=0.6)),
        texttemplate="%{customdata[1]}",
        hovertemplate="<b>%{label}</b><br>%{customdata[2]}수익률 %{customdata[0]:+.2f}%<br>시총 %{customdata[3]}<extra></extra>",
        textfont=dict(color="white", size=16), pathbar=dict(visible=False),
    ))
    fig.update_layout(height=height, margin=dict(l=0, r=0, t=8, b=0), paper_bgcolor="rgba(0,0,0,0)",
                      font=dict(color=_MUTED))
    return fig


# ── 리서치 코멘트 요약 (텔레그램) ─────────────────────
_SUMMARY_CSS = """
<style>
.sm-head { font-size:1.02rem; font-weight:600; line-height:1.55; padding:.7rem .9rem; margin-bottom:.6rem;
           border-left:3px solid #3987e5; background:rgba(57,135,229,.08); border-radius:.3rem; }
.sm-grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(340px, 1fr)); gap:.7rem; }
.sm-card { display:flex; flex-direction:column; gap:.45rem; padding:.85rem 1rem; border-radius:.6rem;
           border:1px solid rgba(255,255,255,.12); background:rgba(255,255,255,.03); }
.sm-top { display:flex; gap:.5rem; align-items:center; }
.sm-view { font-size:.72rem; font-weight:600; padding:.08rem .45rem; border-radius:.3rem; white-space:nowrap; }
.sm-up { background:var(--up-bg); color:var(--up-soft); }
.sm-down { background:var(--down-bg); color:var(--down-soft); }
.sm-mixed { background:rgba(255,255,255,.08); color:rgba(255,255,255,.7); }
.sm-title { font-weight:700; font-size:.95rem; line-height:1.35; }
.sm-body { font-size:.86rem; line-height:1.6; opacity:.9; }
.sm-src { display:flex; flex-wrap:wrap; gap:.3rem; margin-top:auto; }
.sm-src a { font-size:.74rem; text-decoration:none; padding:.08rem .45rem; border-radius:.3rem;
            border:1px solid rgba(255,255,255,.15); color:rgba(255,255,255,.75); white-space:nowrap; }
.sm-src a:hover { border-color:#3987e5; color:#8fbaf0; }
.sm-watch { font-size:.86rem; line-height:1.6; margin-top:.7rem; }
.sm-watch li { margin-left:1rem; }
</style>
"""
_VIEW_CLASS = {"금리 상승 요인": "sm-up", "금리 하락 요인": "sm-down"}


def render_summary(summary: dict) -> None:
    """한 줄 요약 → 논점 카드(금리 방향·출처 링크) → 앞으로 볼 일정. st.html이라 본문이 마크다운으로 바뀌지 않음."""
    e = html.escape
    cards = []
    for t in summary.get("themes", []):
        view = t.get("rates_view", "해당 없음")
        # 같은 채널이 같은 분에 올린 글이 여러 개면 칩은 하나만 (첫 글로 연결)
        chips = {}
        for x in t["sources"]:
            chips.setdefault(f'{x["channel"]} {x["time"][11:16]}', x["link"])
        srcs = "".join(f'<a href="{e(link, quote=True)}" target="_blank">{e(label)} ↗</a>'
                       for label, link in chips.items())
        cards.append(
            f'<div class="sm-card"><div class="sm-top"><span class="sm-view {_VIEW_CLASS.get(view, "sm-mixed")}">'
            f'{e(view)}</span><span class="sm-title">{e(t["title"])}</span></div>'
            f'<div class="sm-body">{e(t["summary"])}</div><div class="sm-src">{srcs}</div></div>')
    watch = "".join(f"<li>{e(w)}</li>" for w in summary.get("watch", []))
    st.html(
        _SUMMARY_CSS
        + (f'<div class="sm-head">{e(summary["headline"])}</div>' if summary.get("headline") else "")
        + f'<div class="sm-grid">{"".join(cards)}</div>'
        + (f'<div class="sm-watch"><b>📅 앞으로 볼 것</b><ul>{watch}</ul></div>' if watch else "")
    )


_VIEWS_CSS = """
<style>
.bv-card { display:flex; flex-direction:column; gap:.5rem; padding:.9rem 1rem; border-radius:.6rem;
           border:1px solid rgba(255,255,255,.12); background:rgba(255,255,255,.03); }
.bv-tags { display:flex; flex-wrap:wrap; gap:.3rem; }
.bv-tag { font-size:.7rem; padding:.05rem .4rem; border-radius:.3rem; background:rgba(255,255,255,.08);
          color:rgba(255,255,255,.7); white-space:nowrap; }
.bv-hz { background:rgba(57,135,229,.18); color:#8fbaf0; font-weight:600; }
.bv-sec { font-size:.84rem; line-height:1.55; }
.bv-sec b { font-size:.74rem; letter-spacing:.02em; opacity:.6; display:block; margin-bottom:.1rem; }
.bv-sec ul { margin:0; padding-left:1rem; }
.bv-vs { border-left:3px solid #d95926; padding:.15rem 0 .15rem .55rem; background:rgba(217,89,38,.07); }
.bv-sig { display:grid; grid-template-columns:1fr 1fr; gap:.6rem; }
.bv-ok b { color:#4cc79a; opacity:1; } .bv-no b { color:#ef8b8b; opacity:1; }
.bv-inf { font-size:.68rem; opacity:.55; font-weight:400; }
</style>
"""


def render_views(payload: dict) -> None:
    """바이사이드 관점 카드: 논지 → 시장 반영과의 차이 → 근거 → 확인/반증 신호 → 출처."""
    e = html.escape
    ul = lambda xs: "<ul>" + "".join(f"<li>{e(x)}</li>" for x in xs) + "</ul>"
    cards = []
    for v in payload.get("views", []):
        tags = f'<span class="bv-tag bv-hz">{e(v["horizon"])}</span>' + "".join(
            f'<span class="bv-tag">{e(a)}</span>' for a in v.get("assets", []))
        vs = (f'<div class="bv-sec bv-vs"><b>시장 반영 vs 이 관점</b>{e(v["vs_market"])}</div>'
              if v.get("vs_market") else "")
        ev = f'<div class="bv-sec"><b>근거</b>{ul(v["evidence"])}</div>' if v.get("evidence") else ""
        inf = '<span class="bv-inf"> · AI 추론</span>' if v.get("signals_inferred") else ""
        sig = (f'<div class="bv-sig"><div class="bv-sec bv-ok"><b>✓ 맞다면 보일 신호{inf}</b>{ul(v["confirm"])}</div>'
               f'<div class="bv-sec bv-no"><b>✗ 틀렸다면 보일 신호{inf}</b>{ul(v["refute"])}</div></div>')
        chips = {}
        for x in v["sources"]:
            chips.setdefault(f'{x["channel"]} {x["time"][5:10].replace("-", "/")} {x["time"][11:16]}', x["link"])
        srcs = "".join(f'<a href="{e(link, quote=True)}" target="_blank">{e(label)} ↗</a>'
                       for label, link in chips.items())
        cards.append(f'<div class="bv-card"><div class="bv-tags">{tags}</div>'
                     f'<div class="sm-title">{e(v["title"])}</div><div class="sm-body">{e(v["thesis"])}</div>'
                     f'{vs}{ev}{sig}<div class="sm-src">{srcs}</div></div>')
    st.html(_SUMMARY_CSS + _VIEWS_CSS
            + (f'<div class="sm-head">{e(payload["headline"])}</div>' if payload.get("headline") else "")
            + f'<div class="sm-grid">{"".join(cards)}</div>')


def _ago(ts: pd.Timestamp, now: pd.Timestamp) -> str:
    sec = (now - ts).total_seconds()
    if sec < 3600:
        return f"{max(int(sec // 60), 0)}분 전"
    if sec < 86400:
        return f"{int(sec // 3600)}시간 전"
    return f"{int(sec // 86400)}일 전"


def render_post_list(posts: list[dict]) -> None:
    """원문 확인용: 채널·시각·첫 줄·링크만 한 줄씩."""
    now = pd.Timestamp.now()
    rows = []
    for p in posts:
        first = (p["text"].strip().splitlines() or ["(이미지만 있는 글)"])[0][:90]
        rows.append(f'<div class="news-item"><a href="{html.escape(p["link"], quote=True)}" target="_blank">'
                    f'{html.escape(first)}</a><div class="news-meta"><span class="news-tag">'
                    f'{html.escape(p["channel"])}</span>{p["time"]:%m/%d %H:%M} · {_ago(p["time"], now)}</div></div>')
    st.html(_NEWS_CSS + "".join(rows))



# ── 오늘의 이슈 (뉴스 헤드라인 AI 묶음) ──────────────
_ISSUE_CSS = """
<style>
.is-cols { display:grid; grid-template-columns:repeat(auto-fit, minmax(380px, 1fr)); gap:1.2rem; }
.is-col h4 { margin:0 0 .4rem 0; font-size:.95rem; }
.is-item { padding:.6rem 0; border-bottom:1px solid rgba(255,255,255,.08); }
.is-top { display:flex; align-items:center; gap:.45rem; }
.is-title { font-weight:700; font-size:.93rem; }
.is-tag { font-size:.7rem; padding:.05rem .4rem; border-radius:.3rem; background:rgba(255,255,255,.08);
          color:rgba(255,255,255,.7); white-space:nowrap; }
.is-bar { display:flex; align-items:center; gap:.4rem; margin:.3rem 0 .2rem; font-size:.74rem; opacity:.75; }
.is-bar span.b { height:6px; border-radius:3px; background:#3987e5; display:inline-block; }
.is-sum { font-size:.85rem; line-height:1.5; opacity:.9; }
.is-arts { margin-top:.25rem; font-size:.76rem; line-height:1.6; }
.is-arts a { text-decoration:none; color:rgba(255,255,255,.65); display:block; white-space:nowrap;
             overflow:hidden; text-overflow:ellipsis; }
.is-arts a:hover { color:#8fbaf0; }
</style>
"""


def render_issues(payload: dict, per_region: int = 5) -> None:
    """해외·국내 두 열. 이슈마다 분야 태그, 기사 수 막대(화제성), 한 줄 요약, 대표 기사 링크 3개.
    대표 기사에서 [포토]·[표]·종목 추천 같은 잡기사(data/news_rank.is_junk)는 빼고 다음 기사로 채움 (전부 잡기사면 그대로)."""
    from data.news_rank import is_junk
    e = html.escape
    issues = payload.get("issues", [])
    top = max((i["count"] for i in issues), default=1)
    cols = []
    for region, flag in (("해외", "🌎"), ("국내", "🇰🇷")):
        rows = []
        for it in [i for i in issues if i["region"] == region][:per_region]:
            picked = [a for a in it["articles"] if not is_junk(a["title"])][:3] or it["articles"][:3]
            arts = "".join(f'<a href="{e(a["link"], quote=True)}" target="_blank">↗ {e(a["source"])} · {e(a["title"])}</a>'
                           for a in picked)
            rows.append(
                f'<div class="is-item"><div class="is-top"><span class="is-title">{e(it["title"])}</span>'
                f'<span class="is-tag">{e(it["category"])}</span></div>'
                f'<div class="is-bar"><span class="b" style="width:{max(it["count"] / top * 160, 6):.0f}px"></span>'
                f'기사 {it["count"]}건</div><div class="is-sum">{e(it["summary"])}</div>'
                f'<div class="is-arts">{arts}</div></div>')
        cols.append(f'<div class="is-col"><h4>{flag} {region}</h4>{"".join(rows) or "<i>해당 이슈 없음</i>"}</div>')
    st.html(_ISSUE_CSS + f'<div class="is-cols">{"".join(cols)}</div>')


# ── 데일리 브리핑 카드용 미니 차트 (x축 날짜 표시) ───────
def _range_labels(fig, lo: float, hi: float, unit: str = "") -> int:
    """차트 오른쪽 바깥에 기간 최고·최저값만 작게 (세로 축 대신). 필요한 오른쪽 여백(px)을 돌려준다.
    자릿수는 최고−최저 폭에 맞춰 (지수 0자리, 환율 1자리, 금리 3자리 정도)."""
    import math
    span = hi - lo
    dec = 2 if span <= 0 else max(0, min(4, math.ceil(-math.log10(span)) + 1))
    texts = [f"{v:,.{dec}f}{unit}" for v in (hi, lo)]
    for v, t in zip((hi, lo), texts):
        fig.add_annotation(x=1, xref="paper", y=v, yref="y", xanchor="left", yanchor="middle", xshift=3,
                           showarrow=False, text=t, font=dict(size=9, color=_MUTED))
    return 6 + 6 * max(len(t) for t in texts)


def session_chart(s, up: bool, start, end, base: float | None = None, height: int = 96, unit: str = "",
                  marks: list | None = None):
    """1일 장중 차트: 가로축 = 장 시작~마감 고정, 지금까지만 선, 현재 위치 세로 점선, 전일 종가 가로 점선.
    marks: [(시각, 라벨)] 세로 실선 + 아래 라벨 (예: 미국 지수 선물의 정규장 개장)."""
    import plotly.graph_objects as go

    color = UP_COLOR if up else DOWN_COLOR
    fill = UP_AREA if up else DOWN_AREA
    vals = list(s.values) + ([base] if base is not None else [])
    lo, hi = float(min(vals)), float(max(vals))
    pad = (hi - lo) * 0.1 or abs(hi) * 0.01 or 1
    fig = go.Figure(go.Scatter(
        x=s.index, y=s.values, mode="lines", line=dict(color=color, width=1.6), fill="tozeroy", fillcolor=fill,
        hovertemplate="%{x|%H:%M}<br>%{y:,.2f}<extra></extra>"))
    if base is not None:
        fig.add_hline(y=base, line=dict(color=_MUTED, width=1, dash="dot"))
    now = pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None)
    last = s.index[-1]
    live = start <= now <= end and now - last <= pd.Timedelta(minutes=30)
    if live:  # 진행 중: 현재 위치 표시 + 남은 시간 비율
        fig.add_vline(x=last, line=dict(color="rgba(255,255,255,0.55)", width=1, dash="dot"))
        done = (last - start) / (end - start) * 100
        fig.add_annotation(x=last, y=1, yref="paper", yanchor="bottom", showarrow=False,
                           text=f"지금 {last:%H:%M} · {done:.0f}%", font=dict(size=9, color="rgba(255,255,255,0.75)"),
                           xanchor="right" if done > 70 else "left")
    for x, text in marks or ():
        fig.add_vline(x=x, line=dict(color="rgba(240,163,90,0.6)", width=1))
        fig.add_annotation(x=x, y=0, yref="paper", yanchor="top", xanchor="center", showarrow=False,
                           text=text, font=dict(size=9, color="#f0a35a"), yshift=-2)
    mid = start + (end - start) / 2
    # 양 끝 눈금은 그림 영역 밖으로 나가 잘리므로, 시각 라벨을 안쪽 정렬 주석으로 직접 단다 (시작 · 가운데 · 마감)
    for x, anchor, text in ((0, "left", f"{start:%H:%M} 시작"), (0.5, "center", f"{mid:%H:%M}"),
                            (1, "right", f"{end:%H:%M} 마감")):
        fig.add_annotation(x=x, xref="paper", y=0, yref="paper", yanchor="top", xanchor=anchor, showarrow=False,
                           text=text, font=dict(size=10, color=_MUTED), yshift=-2)
    lo_s, hi_s = float(s.min()), float(s.max())  # 라벨은 선의 실제 최고·최저 (전일 종가 제외)
    fig.update_layout(height=height, margin=dict(l=0, r=_range_labels(fig, lo_s, hi_s, unit), t=12 if live else 2, b=16),
                      showlegend=False, hovermode="x", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    fig.update_yaxes(visible=False, range=[lo - pad, hi + pad])
    fig.update_xaxes(showgrid=False, ticks="", showticklabels=False, linecolor=_GRID, range=[start, end])
    return fig


def mini_chart(s, up: bool, days: int, height: int = 96, unit: str = ""):
    """카드 아래 작은 영역 차트. y축 대신 오른쪽에 기간 최고·최저값, x축에 날짜 눈금 3~4개, 마우스를 올리면 날짜·값."""
    import plotly.graph_objects as go

    color = UP_COLOR if up else DOWN_COLOR
    fill = UP_AREA if up else DOWN_AREA
    intraday = days <= 7
    # 장중(1일·1주): 밤·주말처럼 거래 없는 시간이 긴 직선으로 이어지지 않게 순번 축에 그리고 눈금만 시각/날짜로
    x = list(range(len(s))) if intraday else s.index
    fig = go.Figure(go.Scatter(
        x=x, y=s.values, mode="lines", line=dict(color=color, width=1.6), fill="tozeroy", fillcolor=fill,
        customdata=[f"{t:%m/%d %H:%M}" for t in s.index],
        hovertemplate="%{customdata}<br>%{y:,.2f}<extra></extra>",
    ))
    lo, hi = float(s.min()), float(s.max())
    pad = (hi - lo) * 0.08 or abs(hi) * 0.01 or 1
    fig.update_layout(height=height, margin=dict(l=0, r=_range_labels(fig, lo, hi, unit), t=2, b=0), showlegend=False,
                      hovermode="x", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
    fig.update_yaxes(visible=False, range=[lo - pad, hi + pad])
    axis = dict(showgrid=False, ticks="", tickfont=dict(size=10, color=_MUTED), linecolor=_GRID)
    if intraday:
        if days <= 1:  # 시각 눈금 4개
            pos = [round(i * (len(s) - 1) / 4) for i in range(1, 4)]
            labels = [f"{s.index[i]:%H:%M}" for i in pos]
        else:  # 거래일(45분 넘게 끊긴 곳에서 새 세션)마다 첫 지점에 날짜 — 미국장은 한국 시간으로 자정을 넘겨도 한 세션
            gaps = pd.Series(s.index).diff() > pd.Timedelta(minutes=45)
            pos = [i for i in range(len(s)) if i == 0 or gaps.iloc[i]]
            labels = [f"{s.index[i]:%-m/%-d}" for i in pos]
            if len(pos) > 1:
                pos, labels = pos[1:], labels[1:]  # 맨 왼쪽 끝 눈금은 잘려서 생략
        fig.update_xaxes(**axis, tickmode="array", tickvals=pos, ticktext=labels, tickangle=0, range=[0, len(s) - 1])
    else:
        fig.update_xaxes(**axis, nticks=4, tickformat="%-m/%-d" if days <= 95 else "%y.%-m")
    return fig


def brief_chip(text: str) -> str:
    """시황 원문 숫자 줄('KOSPI 5,241.55pt -5.01%') → 칩. 마지막 +/− 값은 상승 빨강·하락 파랑."""
    import html
    head, _, last = text.strip().rpartition(" ")
    if head and last[:1] in "+-" and any(ch.isdigit() for ch in last):
        color = UP_COLOR if last[0] == "+" else DOWN_COLOR
        body = f'{html.escape(head)} <b style="color:{color}">{html.escape(last)}</b>'
    else:
        body = html.escape(text)
    return (f'<span style="display:inline-block;margin:0 .3rem .3rem 0;padding:.12rem .5rem;border-radius:.4rem;'
            f'background:rgba(255,255,255,.06);font-size:.82rem;white-space:nowrap">{body}</span>')


def render_brief_cards(cards: dict, kinds: tuple) -> None:
    """한화 ★ 시황 원문 카드 (종류별 한 칸): 숫자 줄 → 해설 → 원문 링크. 공개 배포에선 해설을 싣지 않는다 (저작권)."""
    import config

    def esc(text: str) -> str:
        return text.replace("$", "\\$").replace("~", "\\~")  # 달러·물결이 수식·취소선으로 바뀌지 않게

    for col, k in zip(st.columns(len(kinds), gap="small"), kinds):
        with col:
            c = cards.get(k)
            if c is None:
                st.markdown(f"**{k}**")
                st.caption("아직 게시 전")
                continue
            st.markdown(f"**{k}**")
            st.html("".join(brief_chip(n) for n in c["numbers"]))
            if not config.PUBLIC_MODE:
                st.markdown(f"<small>{esc(c['comment'])}</small>", unsafe_allow_html=True)
            st.caption(f"[원문 · {c['time']:%H:%M}]({c['link']})")



# ── 시세 카드 맥락 (1년 범위 막대·기간 변화·이례적 변동) — 데일리 브리핑·미국 증시 공용 ──
Z_ALERT = 2.0  # 오늘 변화가 1년 일간 변동(표준편차)의 이 배수를 넘으면 '이례적'
CONTEXT_CSS = """<style>
.cx { font-size:.74rem; line-height:1.35; margin-top:-.35rem; }
.cx-row { display:flex; justify-content:space-between; opacity:.65; }
.cx-pos { font-weight:700; opacity:1; }
.cx-track { position:relative; height:4px; border-radius:2px; margin:.2rem 0 .35rem;
            background:linear-gradient(90deg, rgba(57,135,229,.55), rgba(255,255,255,.15), rgba(230,103,103,.55)); }
.cx-dot { position:absolute; top:-3px; width:8px; height:10px; border-radius:2px; background:#fff; }
.cx-per { opacity:.85; display:flex; justify-content:space-between; gap:.3rem; white-space:nowrap; font-size:.7rem; }
.cx-alert { margin-top:.3rem; color:#f0a35a; font-weight:700; }
</style>"""


def short_value(v: float, kind: str) -> str:
    if kind in ("rate", "spread"):
        return f"{v:.2f}"
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.2f}"


def context_html(snap: dict) -> str:
    lo, hi, pos = snap["range"]
    unit = "bp" if snap["kind"] in ("rate", "spread") else "%"
    def item(name, v):
        color = UP_COLOR if v > 0 else DOWN_COLOR if v < 0 else "inherit"
        shown = f"{v:+.0f}{unit}" if unit == "bp" else f"{v:+.1f}{unit}"
        return f'<span>{name} <b style="color:{color}">{shown}</b></span>'
    per = "".join(item(name, v) for name, v in snap["periods"].items() if v == v)
    z = snap["z"]
    badge = ""
    if z == z and abs(z) >= Z_ALERT:
        badge = (f'<div class="cx-alert">⚡ 이례적 {"상승" if z > 0 else "하락"} · 평소 하루 변동의 {abs(z):.1f}배</div>')
    return (
        f'<div class="cx"><div class="cx-row"><span>1년 저 {short_value(lo, snap["kind"])}</span>'
        f'<span class="cx-pos">{pos:.0f}%</span><span>고 {short_value(hi, snap["kind"])}</span></div>'
        f'<div class="cx-track"><div class="cx-dot" style="left:calc({pos:.1f}% - 4px)"></div></div>'
        f'<div class="cx-per">{per}</div>{badge}</div>'
    )


PERIOD_LABELS = {1: "1일", 7: "1주", 30: "1개월", 90: "3개월", 180: "6개월", 365: "1년"}


def period_change(snap: dict, days: int) -> tuple[float, float, str]:
    """카드 배지용 (변화량, 변화율 %, 꼬리표): 고른 차트 기간 기준. 1일이면 전일 대비 그대로, 꼬리표 없음.
    N일 전 종가와 비교 (카드 아래 1주·1개월 숫자와 같은 방식). 이력이 모자라면 전일 대비로."""
    chg, pct = snap["chg"], snap.get("pct", float("nan"))
    if days <= 1:
        return chg, pct, ""
    s = snap["series"].dropna()
    base = s[s.index <= s.index[-1] - pd.Timedelta(days=days)]
    if base.empty:
        return chg, pct, ""
    b, last = float(base.iloc[-1]), float(snap["last"])
    return last - b, (last / b - 1) * 100 if b else float("nan"), f" · {PERIOD_LABELS.get(days, f'{days}일')}"


def index_card(card_key: str, title: str, snap: dict, days: int, spark: pd.Series | None = None,
               session: tuple | None = None, marks: list | None = None) -> None:
    """지수 카드 (국내·미국 증시 공용): 현재값·전일 대비, 1년 범위 막대, 1주·1개월·YTD·1년 변화, 미니 차트.
    snap: last·chg·pct·series + card_context 결과(range·z·periods). 오늘 변화가 이례적이면 테두리를 주황색으로.
    spark: 차트 기간 1일·1주일 때 장중 시계열 (없으면 일봉에서 days일). 1일 차트 색은 전일 종가 대비 방향.
    session: 1일일 때 (장 시작, 장 마감) 한국 시각 → 가로축 고정·현재 위치 표시."""
    s = snap["series"]
    base = s[s.index <= s.index[-1] - pd.Timedelta(days=365)]
    periods = dict(snap["periods"])
    if len(base):
        periods["1년"] = (float(s.iloc[-1]) / float(base.iloc[-1]) - 1) * 100
    chg = snap["chg"]  # 1일 차트 기준선용 (전일 대비)
    c, p, tag = period_change(snap, days)  # 배지는 고른 차트 기간 기준
    with st.container(border=True, key=card_key):
        rate = snap.get("kind") == "rate"  # 금리 카드: 값은 %, 변화는 bp
        st.metric(title, f"{snap['last']:.2f}%" if rate else f"{snap['last']:,.2f}",
                  (f"{c * 100:+.1f}bp" if rate else f"{c:+,.2f} ({p:+.2f}%)") + tag,
                  delta_color="red" if c > 0 else "blue" if c < 0 else "gray",
                  help="변화 배지 = 고른 차트 기간 동안의 변화 (1일 = 전일 대비) · 1년 범위 막대: 최근 1년 최저\\~최고 중 현재 위치 · "
                       "기간 변화는 % · 미니 차트 색은 선택한 기간 동안의 방향 · ⚡·주황 테두리는 하루 변화 기준")
        st.html(context_html({**snap, "periods": periods}))
        intraday = spark is not None
        if not intraday:
            spark = s[s.index >= pd.Timestamp.now() - pd.Timedelta(days=days)]
        if len(spark) > 1:
            up = chg >= 0 if intraday and days <= 1 else spark.iloc[-1] >= spark.iloc[0]
            if intraday and days <= 1 and session:  # 1일: 장 시작~마감 고정 축 + 현재 위치 + 전일 종가 선
                show_chart(session_chart(spark, up, *session, base=snap["last"] - chg, unit="%" if rate else "",
                                         marks=marks))
            else:
                show_chart(mini_chart(spark, up, days, unit="%" if rate else ""))
        elif intraday:
            st.caption("장중 데이터 없음")
    if snap["z"] == snap["z"] and abs(snap["z"]) >= Z_ALERT:
        st.html(f"<style>.st-key-{card_key} {{ border-color:#f0a35a !important; }}</style>")


INVESTOR_COLORS = {"외국인": "#d95926", "기관": "#199e70", "개인": "rgba(160,160,160,0.75)"}


def investor_chart(df, title: str | None = None, height: int = 260):
    """투자자별 일별 순매수(억원) 묶음 막대. df: 행=날짜, 열=외국인·기관·개인."""
    import plotly.graph_objects as go

    fig = go.Figure()
    x = [f"{d:%m/%d}" for d in df.index]  # 휴장일 빈칸 없이
    for name in ("외국인", "기관", "개인"):
        if name in df:
            fig.add_bar(x=x, y=df[name], name=name, marker=dict(color=INVESTOR_COLORS[name], line=dict(width=0)),
                        hovertemplate=f"{name} %{{y:+,.0f}}억<extra></extra>")
    fig.update_layout(barmode="group", bargap=0.25, bargroupgap=0.05)
    fig = _base_layout(fig, title, "", height, legend=True)
    fig.update_xaxes(nticks=8)
    fig.update_yaxes(zeroline=True, zerolinecolor=_MUTED, tickformat=",.0f")
    return fig


# ── 경제지표 발표 현황 보드 (표 대신 카드형 행) ─────────────────────────
_WEEK = "월화수목금토일"
RELEASE_CSS = """<style>
.rb { container-type:inline-size; font-size:.84rem; }
.rb-head, .rb-row { display:grid; grid-template-columns: 1.15fr 2.6fr 1fr 1fr; gap:.4rem 1rem; align-items:center; }
.rb-head { font-size:.72rem; opacity:.55; padding:0 .8rem .35rem; }
.rb-row { padding:.6rem .8rem; margin-bottom:.4rem; border-radius:.55rem; background:rgba(255,255,255,.035);
          border:1px solid rgba(255,255,255,.07); border-left:3px solid rgba(255,255,255,.18); }
.rb-row.up { border-left-color:var(--up); } .rb-row.down { border-left-color:var(--down); }
.rb-name { font-weight:700; font-size:.92rem; line-height:1.25; }
.rb-sub { font-size:.72rem; opacity:.55; margin-top:.1rem; }
.rb-ms { display:flex; flex-wrap:wrap; gap:.35rem 1.4rem; }
.rb-m { display:flex; align-items:baseline; flex-wrap:wrap; gap:.15rem .45rem; }
.rb-lab { font-size:.7rem; opacity:.6; min-width:2.6rem; }
.rb-val { font-weight:700; font-size:1.05rem; font-variant-numeric:tabular-nums; }
.rb-ctx { font-size:.72rem; opacity:.6; font-variant-numeric:tabular-nums; }
.rb-pill { font-size:.7rem; font-weight:700; padding:.05rem .45rem; border-radius:999px; white-space:nowrap;
           background:rgba(255,255,255,.08); color:rgba(255,255,255,.75); }
.rb-pill.up { background:var(--up-bg); color:var(--up-soft); } .rb-pill.down { background:var(--down-bg); color:var(--down-soft); }
.rb-pill.soon { background:rgba(240,163,90,.18); color:#f0a35a; } .rb-pill.new { background:rgba(25,158,112,.2); color:#4fd1a1; }
.rb-when { font-variant-numeric:tabular-nums; line-height:1.35; }
.rb-when .rb-sub { margin-top:0; }
.rb.dense .rb-head, .rb.dense .rb-row { grid-template-columns: 1.05fr 1.9fr 1.05fr; gap:.3rem .8rem; }
.rb.dense .rb-row { padding:.45rem .7rem; margin-bottom:.3rem; }
.rb.dense .rb-name { font-size:.86rem; } .rb.dense .rb-val { font-size:.98rem; }
.rb.dense .rb-when { font-size:.78rem; }
@container (max-width: 720px) {
  .rb:not(.dense) .rb-head { display:none; }
  .rb:not(.dense) .rb-row { grid-template-columns: 1fr 1fr; }
  .rb:not(.dense) .rb-row .rb-name-cell, .rb:not(.dense) .rb-row .rb-ms { grid-column: 1 / -1; }
}
@container (max-width: 430px) {
  .rb.dense .rb-head { display:none; }
  .rb.dense .rb-row { grid-template-columns: 1fr 1fr; }
  .rb.dense .rb-row .rb-ms { grid-column: 1 / -1; grid-row: 2; }
}
</style>"""


FLASH_PILL = ('<span class="rb-pill soon" title="FRED 반영 전 Nasdaq 발표치 (FRED에 올라오면 자동으로 바뀜)">'
              '⚡속보</span>')


def _esc(x) -> str:
    return html.escape(str(x))


def _dday(d, today) -> tuple[str, str]:
    if d is None or pd.isna(d):  # 대개 FRED에 다음 해 발표 일정이 아직 안 올라온 경우 (2026-12: CPI·고용)
        return '<span title="발표 기관 일정·FRED에 다음 발표일이 아직 없음">일정 미등록</span>', ""
    d = pd.Timestamp(d).date()
    n = (d - today).days
    tag = "오늘" if n == 0 else f"D-{n}" if n > 0 else f"D+{-n}"
    return f"{d:%m/%d}({_WEEK[d.weekday()]})", f'<span class="rb-pill{" soon" if 0 <= n <= 3 else ""}">{tag}</span>'


def _released(t, notime: bool, today) -> tuple[str, str]:
    if t is None or pd.isna(t):
        return "-", ""
    t = pd.Timestamp(t)
    when = f"{t:%m/%d}({_WEEK[t.weekday()]})" + ("" if notime else f" {t:%H:%M}")
    new = '<span class="rb-pill new">🆕 최근</span>' if 0 <= (today - t.date()).days <= 3 else ""
    return when, new


def _tone(v: float, has_cons: bool) -> str:
    return "" if not has_cons or abs(v) < 1e-9 else "up" if v > 0 else "down"


def release_badge_html(row: dict, today=None) -> str:
    """카드용 한 줄: 발표 시각 · 다음 발표 D-day · 예상 대비 배지."""
    today = today or pd.Timestamp.now().date()
    when, new = _released(row.get("발표"), row.get("_notime", True), today)
    nxt, dd = _dday(row.get("_next"), today)
    has = row.get("예상", "-") != "-"
    tone = _tone(row.get("_surprise", 0.0), has)
    cons = (f'<span class="rb-ctx">예상 {_esc(row["예상"])}</span> '
            f'<span class="rb-pill {tone}">{_esc(row["서프라이즈"])}</span>') if has else ""
    if row.get("_flash"):
        cons = (f'{FLASH_PILL}<span class="rb-ctx">속보 {_esc(row["최신"])} ({_esc(row["기준"])}분)</span> ' + cons)
    return (f'<div class="rb" style="margin-top:-.4rem"><div class="rb-ms" style="gap:.25rem .6rem">'
            f'{cons}</div><div class="rb-sub" style="margin-top:.3rem">📅 {when} 발표 {new} · 다음 {nxt} {dd}</div></div>')


def release_tone(row: dict | None) -> str:
    if not row:
        return ""
    return _tone(row.get("_surprise", 0.0), row.get("예상", "-") != "-")


def release_board(df, note: str = "", today=None, dense: bool = False) -> None:
    """발표 현황 보드: 지표 한 줄에 전월비·전년비(같은 지표)를 함께, 값·예상·이전·상회/하회 배지, 발표 시각·다음 발표 D-day.
    df: data.econ_calendar._table 결과 (지표명 끝이 ' 전월비'/' 전년비'면 한 줄로 묶음)."""
    today = today or pd.Timestamp.now().date()
    df = df.reset_index(drop=True)
    base = df["지표"].str.replace(r" (전월비|전년비)$", "", regex=True)
    rows = []
    for name in dict.fromkeys(base):  # 원래 순서 유지
        g = df[base == name]
        first = g.iloc[0]
        measures, tones = [], []
        for _, r in g.iterrows():
            lab = r["지표"][len(name):].strip()
            has = r["예상"] != "-"
            tone = _tone(r["_surprise"], has)
            tones.append(tone)
            cons = (f'<span class="rb-ctx">예상 {_esc(r["예상"])}</span>'
                    f'<span class="rb-pill {tone}">{_esc(r["서프라이즈"])}</span>') if has else ""
            measures.append(
                f'<div class="rb-m">{f"<span class=rb-lab>{_esc(lab)}</span>" if lab else ""}<span class="rb-val">{_esc(r["최신"])}</span>'
                f'{FLASH_PILL if r.get("_flash") else ""}'
                f'{cons}<span class="rb-ctx">이전 {_esc(r["이전"])}</span></div>')
        row_tone = next((t for t in tones if t), "")
        # 발표 시각: 묶음 중 가장 최근
        latest = g.loc[pd.to_datetime(g["발표"]).fillna(pd.Timestamp(0)).idxmax()]
        when, new = _released(latest["발표"], bool(latest.get("_notime", True)), today)
        nxt, dd = _dday(first.get("_next"), today)
        period = " · ".join(dict.fromkeys(g["기준"]))
        # 데일리 브리핑(dense): 지표 이름 밑에 기준 기간과 발표 시각을 함께
        nw = '<span style="white-space:nowrap">{}</span>'  # 묶음 단위로만 줄바꿈 ('발/표'처럼 쪼개지지 않게)
        sub = nw.format(f"{_esc(period)} 기준") + (" · " + nw.format(f"{when} 발표") if dense and when != "-" else "")
        name_cell = (f'<div class="rb-name-cell"><div class="rb-name">{_esc(name)}</div>'
                     f'<div class="rb-sub">{sub}</div></div>')
        if dense:  # 좁은 칸: 발표 시각은 이름 밑에 있으니 여기엔 최근 배지와 다음 발표만
            when_cells = (f'<div class="rb-when">{new}<div class="rb-sub">다음 {nxt} {dd}</div></div>')
        else:
            when_cells = (f'<div class="rb-when">{when} {new}<div class="rb-sub">발표 (KST)</div></div>'
                          f'<div class="rb-when">{nxt} {dd}<div class="rb-sub">다음 발표</div></div>')
        rows.append(f'<div class="rb-row {row_tone}">{name_cell}<div class="rb-ms">{"".join(measures)}</div>{when_cells}</div>')
    head = ('<div class="rb-head"><div>지표</div><div>결과 · 예상 대비</div>'
            + ('<div>다음 발표</div>' if dense else '<div>발표</div><div>다음</div>') + '</div>')
    st.html(RELEASE_CSS + f'<div class="rb{" dense" if dense else ""}">{head}{"".join(rows)}</div>')
    warns = df.loc[df["_warn"] != "", ["지표", "_warn"]]
    st.caption(
        "최신: FRED (ISM은 FRED에 없어 Nasdaq 캘린더·ISM 보도자료) · 예상(컨센서스): Nasdaq 경제 캘린더 · 상회/하회는 같은 출처(Nasdaq)의 실제치와 예상치로 판정 "
        "(빨강 = 예상보다 높음, 파랑 = 낮음, 좋고 나쁨 판단 아님) · 🆕 = 최근 3일 안 발표 · 주황 D-day = 3일 안 발표 예정 · "
        "⚡속보 = FRED 반영 전 Nasdaq 발표치(보통 발표 후 5분 안, FRED에 올라오면 자동 교체)"
        + (f" · {note}" if note else "")
        + "".join(f"  \n⚠ {n}: {m}" for n, m in zip(warns["지표"], warns["_warn"]))
    )


# ── 🧠 최근 발표 해석 (data/release_insight.py 결과) ───────────────────
INSIGHT_CSS = """<style>
.ri { border:1px solid rgba(255,255,255,.1); border-left:3px solid #9b7be0; border-radius:.6rem; padding:.75rem .9rem;
      background:rgba(155,123,224,.06); font-size:.86rem; line-height:1.5; }
.ri-top { font-size:.74rem; opacity:.65; margin-bottom:.15rem; }
.ri-head { font-weight:700; font-size:1rem; margin-bottom:.45rem; }
.ri-nums { font-size:.84rem; font-weight:600; line-height:1.55; margin:.1rem 0 .35rem; }
.ri-nums .up { color:var(--up); } .ri-nums .dn { color:var(--down); } .ri-nums .src { font-weight:400; opacity:.6; }
.ri-row { display:grid; grid-template-columns: 5.6rem 1fr; gap:.6rem; padding:.18rem 0; }
.ri-lab { font-size:.72rem; font-weight:700; opacity:.8; padding-top:.12rem; }
.ri-close { margin-top:.3rem; padding-top:.45rem; border-top:1px dashed rgba(255,255,255,.12); }
.ri-age { font-size:.68rem; font-weight:700; padding:.02rem .4rem; border-radius:999px; background:rgba(155,123,224,.2);
          color:#c2a9f5; margin-left:.2rem; }
@media (max-width: 640px) { .ri-row { grid-template-columns: 1fr; gap:.05rem; } }
</style>"""
_EVENT_KO = {"cpi": "CPI", "core cpi": "근원 CPI", "pce price index": "PCE", "core pce price index": "근원 PCE",
             "nonfarm payrolls": "고용보고서", "unemployment rate": "실업률", "gdp": "GDP", "retail sales": "소매판매",
             "ppi": "PPI", "core ppi": "근원 PPI", "jolts job openings": "JOLTS", "ism manufacturing pmi": "ISM 제조업",
             "ism non-manufacturing pmi": "ISM 서비스업"}


def insight_age(ins: dict, now=None) -> int:
    """발표 후 지난 날 수 (한국 날짜 기준)."""
    from datetime import datetime as _dt
    from zoneinfo import ZoneInfo
    t = _dt.strptime(ins["slot"], "%Y-%m-%d %H:%M ET").replace(tzinfo=ZoneInfo("America/New_York"))
    now = now or pd.Timestamp.now(tz="Asia/Seoul")
    return (now.date() - t.astimezone(ZoneInfo("Asia/Seoul")).date()).days


def _age_label(n: int) -> str:
    return "오늘" if n <= 0 else "어제" if n == 1 else f"{n}일 전"


def _num_line(x: str) -> str:
    """발표 숫자 줄: ▲상회 빨강 · ▼하회 파랑 · [출처] 흐리게."""
    import re as _re
    t = _esc(x).replace("▲상회", '<span class="up">▲상회</span>').replace("▼하회", '<span class="dn">▼하회</span>')
    return _re.sub(r"\[([^\]]+)\]$", r'<span class="src">[\1]</span>', t)


def _insight_html(ins: dict, top: bool = True) -> str:
    from data.release_insight import SECTIONS
    keys = list(dict.fromkeys(_EVENT_KO[e.lower()] for e in ins.get("events", []) if e.lower() in _EVENT_KO))
    rows = "".join(f'<div class="ri-row"><div class="ri-lab">{lab}</div><div>{_esc(ins.get(k, ""))}</div></div>'
                   for k, lab in SECTIONS if ins.get(k))
    if ins.get("stage") == "quick":
        rows += '<div class="ri-row"><div class="ri-lab">시장 반응·다음</div><div style="opacity:.6">발표 30분 뒤 덧붙음</div></div>'
    if ins.get("close"):
        rows += (f'<div class="ri-row ri-close"><div class="ri-lab">🔔 장 마감 반응</div>'
                 f'<div>{_esc(ins["close"]["text"])}</div></div>')
    nums = "".join(f"<div>{_num_line(x)}</div>" for x in ins.get("numbers") or [])
    nums = f'<div class="ri-nums">{nums}</div>' if nums else ""
    age = f'<span class="ri-age">{_age_label(insight_age(ins))}</span>'
    head = (f'<div class="ri-top">🧠 최근 발표 해석 · {_esc(ins["when_kst"])} (KST) 발표 {age} · {_esc(" · ".join(keys))}</div>'
            if top else f'<div class="ri-top">{_esc(ins["when_kst"])} (KST) {age} · {_esc(" · ".join(keys))}</div>')
    return f'<div class="ri">{head}{nums}<div class="ri-head">{_esc(ins.get("headline", ""))}</div>{rows}</div>'


INSIGHT_FRESH_DAYS = 7  # 이보다 오래된 해석은 맨 위 카드로 보이지 않고 '지난 발표 해석'에만


def render_release_insights(items: list[dict], previous: int = 5) -> None:
    """가장 최근 해석 카드(7일 이내) + 지난 해석 접어 두기. items: 최신순."""
    if not items:
        return
    fresh = insight_age(items[0]) < INSIGHT_FRESH_DAYS
    if fresh:
        st.html(INSIGHT_CSS + _insight_html(items[0]))
    rest = items[1:1 + previous] if fresh else items[:previous]
    if rest:
        with st.expander(f"지난 발표 해석 {len(rest)}개" + ("" if fresh else " (최근 7일 안 중요 지표 발표 없음)")):
            st.html(INSIGHT_CSS + "".join(_insight_html(x, top=False) + "<div style='height:.5rem'></div>" for x in rest))
    st.caption("AI(Claude) 해석 — 숫자는 코드가 계산해 넘긴 값만 쓰도록 대조 검증 · CPI·PPI·고용·PCE·소매판매·JOLTS·ISM은 발표 직후 숫자로 "
               "의미·연준을 먼저, 시장 반응은 30분 뒤 · 그 밖 지표는 발표 30분 뒤 반응까지 한 번에 해석, "
               "장 마감(한국 다음 날 아침) 반응을 한 줄 덧붙임 · 투자 판단의 근거가 아닌 참고용")


def rate_card(card_key: str, title: str, snap: dict, days: int = 90, spark: pd.Series | None = None,
              session: tuple | None = None, base: float | None = None) -> None:
    """금리 카드 (채권 화면 요약 줄): 수준·전일 대비 bp, 1년 범위 막대·기간 변화(bp), 미니 차트.
    snap: last·chg·series·kind(rate|spread) + card_context 결과.
    spark: 차트 기간 1일·1주의 장중 시계열 (없으면 일봉 최근 days일), session: 1일의 (시작, 끝) → 가로축 고정,
    base: 1일 차트의 기준선 (기본 = 전일 종가)."""
    s, chg = snap["series"], snap["chg"]
    c, _, tag = period_change(snap, days)  # 배지는 고른 차트 기간 기준 (1일 = 전일 대비)
    bp = round(c * 100, 1) + 0.0
    value = f"{snap['last']:+.2f}%p" if snap["kind"] == "spread" else f"{snap['last']:.2f}%"
    with st.container(border=True, key=card_key):
        st.metric(title, value, (f"{bp:+.1f}bp" if bp else "0.0bp") + tag,
                  delta_color="red" if bp > 0 else "blue" if bp < 0 else "gray", delta_arrow="auto" if bp else "off",
                  help="변화 배지 = 고른 차트 기간 동안의 변화 (1일 = 전일 대비) · 1년 범위 막대: 최근 1년 최저~최고 중 현재 위치 · "
                       "기간 변화는 bp · 미니 차트는 선택한 차트 기간")
        st.html(context_html(snap))
        intraday = spark is not None
        if not intraday:
            spark = s[s.index >= pd.Timestamp.now() - pd.Timedelta(days=days)]
        if len(spark) > 1:
            if intraday and session:  # 1일: 세션 고정 축 + 전일 종가 점선
                ref = snap["last"] - chg if base is None else base
                show_chart(session_chart(spark, spark.iloc[-1] >= ref, *session, base=ref, height=80,
                                         unit="%p" if snap["kind"] == "spread" else "%"))
            else:
                show_chart(mini_chart(spark, spark.iloc[-1] >= spark.iloc[0], days, height=80,
                                      unit="%p" if snap["kind"] == "spread" else "%"))
        elif intraday:
            st.caption("장중 데이터 없음")
    if snap["z"] == snap["z"] and abs(snap["z"]) >= Z_ALERT:
        st.html(f"<style>.st-key-{card_key} {{ border-color:#f0a35a !important; }}</style>")


# ── 화면 맨 위 원문 박스: 미국 증시(주식) · 채권(미 국채·국고채) ─────────────
def _brief_esc(text: str) -> str:
    return text.replace("$", "\\$").replace("~", "\\~")


def _stale_note(day, today, when: str) -> str:
    return "" if day == today else f" :gray[(직전 거래일 · 오늘 것은 보통 {when} 게시)]"


def render_us_brief() -> None:
    """미국 증시 맨 위: 평일 한화 ★ 주식 아침 시황(전날 미국장), 토·일 직전 미국 거래일 AI 마감 정리 (+ @ehdwl 원문 접어서)."""
    import config
    from datetime import datetime
    from data.morning_brief import (last_us_session, load_brief, load_closing_overnight, load_latest_morning, plan,
                                    saved_note)
    now = datetime.now()
    kind, day = plan(now)
    with st.container(border=True):
        if kind == "hanwha":
            m = load_latest_morning(now.date())
            card = m["cards"].get("주식")
            if not card:
                st.markdown("**🌙 미국장 마감 시황**")
                st.caption("최근 5일 안에 한화 주식 아침 시황 원문이 없습니다"
                           + (f" · :orange[채널 읽기 실패: {m['error'][:80]}]" if m.get("error") else ""))
                return
            st.markdown(f"**🌙 미국장 마감 시황** · {m['day']:%m/%d} 아침"
                        + _stale_note(m["day"], now.date(), "08:05\\~08:50") + " · 한화투자증권 리서치 (원문)" + saved_note(m))
            render_brief_cards({"주식": card}, ("주식",))
            return
        us = last_us_session(now.date())
        closing = load_closing_overnight(now.date())
        if not closing:
            st.markdown(f"**🌙 주말 미국장 정리** · {us:%m/%d}({_WEEK[us.weekday()]}) 미국장")
            st.caption("AI 마감 정리 준비 중 (토요일 06:30 회차) · 아래 지수 카드 참고")
        else:
            st.markdown(f"**🌙 주말 미국장 정리** · {us:%m/%d}({_WEEK[us.weekday()]}) 미국장 · AI 마감 정리 "
                        f"({closing['generated_at'][5:16].replace('-', '/')} 작성)")
            render_overnight_body(closing, watch=False)
        brief = load_brief("ficc", day)
        eq = (brief.get("ficc") or {}).get("equity")
        if eq:  # @ehdwl 원문(한국 증시 관련 수치·월요일 전망)은 접어서
            f = brief["ficc"]
            with st.expander(f"@ehdwl 원문 · {eq['title'][:40]}"):
                if not config.PUBLIC_MODE:
                    for para in [eq["numbers"], *eq["rest"]]:
                        st.markdown(f"<small>{_brief_esc(para)}</small>", unsafe_allow_html=True)
                st.caption(f"[원문 · {f['time']:%m/%d %H:%M}]({f['link']})" + saved_note(brief))


def render_overnight_body(d: dict, watch: bool = True, topics: tuple[str, ...] | None = None) -> None:
    """밤사이·마감 정리(AI) 본문: 헤드라인 + 주제별 줄(매체별 첫 기사 링크) + (watch면) 오늘 볼 것 + 출처 안내.
    topics: 주제 이름에 이 말이 들어간 줄만 (헤드라인 생략). 맞는 줄이 없으면 전체."""
    lines = d["lines"]
    if topics:
        picked = [ln for ln in lines if any(t in ln["topic"] for t in topics)]
        lines = picked or lines
    if not topics or lines is d["lines"]:
        st.markdown(f"**{_brief_esc(d['headline'])}**")
    for ln in lines:
        first = {}
        for x in ln["sources"]:  # 같은 매체는 첫 기사 하나만
            first.setdefault(x["source"], x["link"])
        src = " ".join(f"[{name}]({link})" for name, link in first.items())
        st.markdown(f"- **{ln['topic']}** · {_brief_esc(ln['text'])}" + (f" <small>{src}</small>" if src else ""),
                    unsafe_allow_html=True)
    if watch and d.get("watch"):
        st.markdown(f"- **오늘 볼 것** · {_brief_esc(d['watch'])}")
    st.caption(f"해외 기사 {d.get('article_count', 0)}건·채널 글 {d.get('post_count', 0)}건·시장 숫자로 AI가 정리 (원문 아님) · "
               "00:00 장 초반 · 06:30 마감 후 갱신")


def render_bond_briefs() -> None:
    """채권 맨 위: 미 국채(한화 ★ 채권 아침 시황, 토·일은 AI 마감 정리의 금리·연준 줄 + FICC 접어서) | 국고채(한화 ★ 채권 마감 시황)."""
    import config
    from datetime import datetime
    from data.morning_brief import (last_us_session, load_brief, load_closing, load_closing_overnight, load_latest_morning,
                                    plan, saved_note)
    now = datetime.now()
    kind, day = plan(now)
    with st.container(border=True):
        left, right = st.columns(2, gap="large")
        with left:
            if kind == "hanwha":
                m = load_latest_morning(now.date())
                card = m["cards"].get("채권")
                if card:
                    st.markdown(f"**🌙 미 국채 · 아침 시황** · {m['day']:%m/%d}"
                                + _stale_note(m["day"], now.date(), "08:05\\~08:50") + " · 한화 (원문)" + saved_note(m))
                    render_brief_cards({"채권": card}, ("채권",))
                else:
                    st.markdown("**🌙 미 국채 · 아침 시황**")
                    st.caption("최근 5일 안에 한화 채권 아침 시황 원문이 없습니다")
            else:  # 주말: 직전 미국 거래일 AI 마감 정리의 금리·연준 줄 + @ehdwl FICC 국채금리 문단은 접어서
                us = last_us_session(now.date())
                closing = load_closing_overnight(now.date())
                st.markdown(f"**🌙 미 국채 · 주말 정리** · {us:%m/%d}({_WEEK[us.weekday()]}) 미국장"
                            + (f" · AI 마감 정리 ({closing['generated_at'][5:16].replace('-', '/')} 작성)" if closing else ""))
                if closing:
                    render_overnight_body(closing, watch=False, topics=("금리", "연준"))
                else:
                    st.caption("AI 마감 정리 준비 중 (토요일 06:30 회차)")
                brief = load_brief("ficc", day)
                f = brief.get("ficc")
                rates = [p for p in (f or {}).get("first", []) if p.startswith("국채금리")]
                if rates:
                    with st.expander("@ehdwl FICC 원문 · 국채금리"):
                        if not config.PUBLIC_MODE:
                            st.markdown(f"<small>{_brief_esc(rates[0])}</small>", unsafe_allow_html=True)
                        st.caption(f"[원문 · {f['time']:%m/%d %H:%M}]({f['link']})" + saved_note(brief))
        with right:
            c = load_closing(now.date())
            card = c["cards"].get("채권")
            if card:
                st.markdown(f"**🔔 국고채 · 마감 시황** · {c['day']:%m/%d}"
                            + _stale_note(c["day"], now.date(), "15:45\\~17:10") + " · 한화 (원문)" + saved_note(c))
                render_brief_cards({"채권": card}, ("채권",))
            else:
                st.markdown("**🔔 국고채 · 마감 시황**")
                st.caption("최근 5일 안에 한화 채권 마감 시황 원문이 없습니다")


# ── 🎲 선물·옵션 (국내·미국 증시) ─────────────────────────
def term_structure_chart(curves: dict, height: int = 220):
    """VIX 기간구조: {라벨: Series(index=만기 이름, 값)} 여러 개 (오늘·1주 전·1개월 전)."""
    import plotly.graph_objects as go
    fig = go.Figure()
    styles = [dict(width=2.4), dict(width=1.4, dash="dot"), dict(width=1.2, dash="dash")]
    for (label, s), color, style in zip(curves.items(), ["#f0a35a", SERIES_COLORS[0], "rgba(255,255,255,0.45)"], styles):
        fig.add_scatter(x=list(s.index), y=list(s.values), name=label, mode="lines+markers",
                        line=dict(color=color, **style), marker=dict(size=6), hovertemplate="%{x} %{y:.2f}<extra>" + label + "</extra>")
    fig = _base_layout(fig, "VIX 기간구조 (9일 → 6개월)", "", height, legend=True)
    fig.update_layout(hovermode="closest")
    return fig


def expiry_line(today=None, markets=("국내", "미국"), n: int = 4) -> str:
    """다가오는 옵션 만기일 한 줄 (D-day, 7일 안이면 강조)."""
    from datetime import date as _date
    from data.derivatives import expiries
    today = today or _date.today()
    parts = []
    for e in [x for x in expiries(today) if x["시장"] in markets][:n]:
        d = (e["날짜"] - today).days
        tag = "**오늘**" if d == 0 else f"**D-{d}**" if d <= 7 else f"D-{d}"
        mkt = f"{e['시장']} " if len(markets) > 1 else ""  # 시장이 하나면 제목에 있으니 생략
        parts.append(f"{e['날짜']:%m/%d}({'월화수목금토일'[e['날짜'].weekday()]}) {mkt}{e['이름']} {tag}")
    return " · ".join(parts)


# ── 🌐 24시간 시세 (하이퍼리퀴드 XYZ) ─────────────────────────
def render_hl_section(expanded: bool) -> None:
    """주말·휴장 때 보는 24시간 시세. expanded면 펼친 박스(주말), 아니면 접힌 expander(평일)."""
    from data.hyperliquid import REF_LABEL, THIN_USD, snapshot
    title = "🌐 24시간 시세 · 하이퍼리퀴드 — 직전 정규장 마감 대비 (월요일 갭 가늠)"
    box = st.container(border=True) if expanded else st.expander(title + " · 평일엔 미국장 밖·휴장 때 참고")
    with box:
        if expanded:
            st.markdown(f"**{title}**")
        try:
            df = snapshot()
        except Exception as e:
            st.caption(f"하이퍼리퀴드 시세를 불러오지 못했습니다: {str(e)[:80]}")
            return
        for group in ("지수", "종목", "원자재"):
            sub = df[df["묶음"] == group]
            if sub.empty:
                continue
            st.caption(f"**{group}**")
            for col, r in zip(st.columns(max(len(sub), 4) if group != "종목" else 6), sub.to_dict("records")):
                with col, st.container(border=True):
                    pct = r["등락률"]
                    ref = f"{r['기준가']:,.2f}" if r["기준가"] else "-"
                    st.metric(r["이름"], f"{r['현재가']:,.2f}", f"{pct:+.2f}%" if pct is not None else None,
                              delta_color="red" if (pct or 0) > 0 else "blue" if (pct or 0) < 0 else "gray",
                              help=f"기준: {REF_LABEL[r['기준']]} {r['기준 시각']:%m/%d %H:%M} (KST) 가격 {ref} · "
                                   f"하이퍼리퀴드 XYZ:{r['coin']} 무기한 선물")
                    s = r["차트"]
                    if len(s) > 1:
                        span1d = s.index[-1] - s.index[0] <= pd.Timedelta(hours=26)
                        show_chart(mini_chart(s, s.iloc[-1] >= s.iloc[0], 1 if span1d else 7, height=70))
                    thin = r["거래대금"] < THIN_USD
                    st.caption(f"{r['기준 시각']:%m/%d %H:%M} 대비 · 24h ${r['거래대금'] / 1e6:,.0f}M"
                               + (" · :orange[거래 적음]" if thin else ""))
        st.caption("실제 지수·주식이 아니라 하이퍼리퀴드 XYZ의 암호화폐 담보 무기한 선물 가격(펀딩비 등으로 실제와 차이 가능) · "
                   "기준 = 직전 거래일 정규장 마감(미국 16:00 ET · 한국·일본 15:30 · 원자재 17:00 ET, 미국·한국 휴장일 건너뜀 · 미국 조기 폐장일은 13시대) · "
                   "차트 = 기준 시각 이후 15분봉 · 거래 적은 종목은 가격이 튈 수 있음")


# ── 매크로 국면 사분면 ───────────────────────────────────
def regime_chart(hist, height: int = 330):
    """성장(가로) × 물가(세로) 사분면에 최근 12개월 궤적. 마지막 점 = 현재."""
    import plotly.graph_objects as go
    xs, ys = hist["성장"].tolist(), hist["물가"].tolist()
    lim_x = max(0.4, max(abs(v) for v in xs) * 1.3)
    lim_y = max(2.0, max(abs(v) for v in ys) * 1.25)
    fig = go.Figure()
    for x0, x1, y0, y1, color, label, ax, ay in (
            (0, lim_x, -lim_y, 0, "rgba(25,158,112,0.10)", "골디락스", 1, -1),
            (0, lim_x, 0, lim_y, "rgba(240,163,90,0.10)", "리플레이션·과열", 1, 1),
            (-lim_x, 0, 0, lim_y, "rgba(230,103,103,0.12)", "스태그플레이션", -1, 1),
            (-lim_x, 0, -lim_y, 0, "rgba(57,135,229,0.10)", "디플레이션·둔화", -1, -1)):
        fig.add_shape(type="rect", x0=x0, x1=x1, y0=y0, y1=y1, fillcolor=color, line=dict(width=0), layer="below")
        fig.add_annotation(x=ax * lim_x * 0.96, y=ay * lim_y * 0.93, text=label, showarrow=False,
                           xanchor="right" if ax > 0 else "left", font=dict(size=11, color="rgba(255,255,255,0.55)"))
    labels = [f"{t:%y.%m}" for t in hist.index]
    fig.add_scatter(x=xs, y=ys, mode="lines+markers", line=dict(color="rgba(255,255,255,0.35)", width=1.2),
                    marker=dict(size=[5] * (len(xs) - 1) + [13], color=list(range(len(xs))), colorscale="Blues",
                                line=dict(width=[0] * (len(xs) - 1) + [2], color="white")),
                    text=labels, hovertemplate="%{text}<br>성장 %{x:+.2f} · 물가 목표 대비 %{y:+.2f}%p<extra></extra>")
    fig.add_annotation(x=xs[-1], y=ys[-1], text=f"지금 ({labels[-1]})", showarrow=True, arrowhead=0, ax=30, ay=-24,
                       font=dict(size=11, color="white"))
    fig = _base_layout(fig, None, "", height, legend=False)
    fig.update_xaxes(title="성장: 시카고 연은 활동지수 3개월 평균 (0 = 추세)", range=[-lim_x, lim_x], zeroline=True,
                     zerolinecolor="rgba(255,255,255,0.4)", title_font=dict(size=11))
    fig.update_yaxes(title="물가: 근원 PCE 3개월 연율 − 2%", range=[-lim_y, lim_y], zeroline=True,
                     zerolinecolor="rgba(255,255,255,0.4)", ticksuffix="%p", title_font=dict(size=11))
    fig.update_layout(hovermode="closest")
    return fig


# ── FOMC 확률 (FedWatch 방식) ────────────────────────────
FEDWATCH_CSS = """<style>
.fw { font-size:.84rem; }
.fw-row { display:grid; grid-template-columns: 7.5rem 1fr 7.5rem 5rem; gap:.8rem; align-items:center; padding:.42rem 0;
          border-bottom:1px solid rgba(255,255,255,.07); }
.fw-head { font-size:.72rem; opacity:.55; border-bottom:none; padding-bottom:0; }
.fw-bar { display:flex; height:18px; border-radius:4px; overflow:hidden; background:rgba(255,255,255,.05); }
.fw-bar span { display:flex; align-items:center; justify-content:center; font-size:.7rem; font-weight:700; color:#fff;
               white-space:nowrap; overflow:hidden; }
.fw-cut { background:var(--down); } .fw-hold { background:rgba(255,255,255,.22); } .fw-hike { background:var(--up); }
.fw-num { font-variant-numeric:tabular-nums; text-align:right; }
.fw-sub { font-size:.7rem; opacity:.55; }
@media (max-width: 640px) { .fw-row { grid-template-columns: 6rem 1fr; } .fw-row .fw-num { text-align:left; } }
</style>"""


def fedwatch_html(rows: list[dict], today, current_upper: float) -> str:
    """회의별 인하·동결·인상 확률 막대 + 회의 후 시장 금리 + 현재 대비 누적 변화."""
    e = html.escape
    out = ['<div class="fw"><div class="fw-row fw-head"><div>FOMC (결정일)</div><div>인하 · 동결 · 인상 확률</div>'
           '<div class="fw-num">회의 후 시장 금리</div><div class="fw-num">누적</div></div>']
    for r in rows:
        d = r["날짜"]
        segs = "".join(f'<span class="{cls}" style="width:{p * 100:.1f}%">{f"{lab} {p:.0%}" if p >= 0.12 else ""}</span>'
                       for cls, lab, p in (("fw-cut", "인하", r["인하"]), ("fw-hold", "동결", r["동결"]),
                                           ("fw-hike", "인상", r["인상"])) if p > 0.001)
        likely = max(r["분포"].items(), key=lambda kv: kv[1])
        dd = (d - today).days
        out.append(
            f'<div class="fw-row"><div>{d:%y/%m/%d}({"월화수목금토일"[d.weekday()]})<div class="fw-sub">D-{dd} · '
            f'유력 {e(f"{likely[0]:+d}bp" if likely[0] else "동결")}</div></div>'
            f'<div class="fw-bar">{segs}</div>'
            f'<div class="fw-num">{r["후"]:.2f}%<div class="fw-sub">회의 {r["변화bp"]:+.0f}bp</div></div>'
            f'<div class="fw-num">{r["누적bp"]:+.0f}bp</div></div>')
    return FEDWATCH_CSS + "".join(out) + "</div>"


# ── 🌍 주요국 국채 금리판 · 🌐 주요 중앙은행 ─────────────────────
GRID_CSS = """<style>
.gy { font-size:.86rem; overflow-x:auto; }
.gy table { width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums; }
.gy th { font-size:.72rem; font-weight:500; opacity:.55; text-align:right; padding:.25rem .5rem; }
.gy th:first-child, .gy td:first-child { text-align:left; }
.gy td { text-align:right; padding:.42rem .5rem; border-top:1px solid rgba(255,255,255,.07); white-space:nowrap; }
.gy .lv { font-weight:600; } .gy .ch { font-size:.76rem; margin-left:.35rem; }
.gy .sub { font-size:.7rem; opacity:.5; }
</style>"""


def _bp_html(v, up_is_red: bool = True) -> str:
    if v is None or pd.isna(v):
        return '<span class="ch sub">-</span>'
    color = (UP_COLOR if v > 0 else DOWN_COLOR) if round(v) != 0 else "inherit"
    return f'<span class="ch" style="color:{color}">{v:+.0f}bp</span>'


def global_yield_html(tbl: pd.DataFrame, window: str) -> str:
    """나라별 2·10·30년 금리 + 선택 기간 변화(bp) + 2s10s + 최근 시각."""
    from data.global_rates import COUNTRIES, FLAGS, TENORS
    head = "".join(f"<th>{t}</th>" for t in TENORS)
    rows = []
    for c in COUNTRIES:
        sub = tbl[tbl["나라"] == c].set_index("만기")
        if sub.empty:
            continue
        cells = []
        for t in TENORS:
            if t in sub.index:
                cells.append(f'<td><span class="lv">{sub.at[t, "금리"]:.2f}%</span>{_bp_html(sub.at[t, window])}</td>')
            else:
                cells.append('<td class="sub">-</td>')
        s210 = (sub.at["10Y", "금리"] - sub.at["2Y", "금리"]) * 100 if {"2Y", "10Y"} <= set(sub.index) else None
        t = sub["시각"].dropna().max()
        rows.append(f'<tr><td>{FLAGS[c]} {c}</td>{"".join(cells)}'
                    f'<td>{f"{s210:+.0f}bp" if s210 is not None else "-"}</td>'
                    f'<td class="sub">{f"{t:%m/%d %H:%M}" if pd.notna(t) else "-"}</td></tr>')
    return (GRID_CSS + f'<div class="gy"><table><tr><th>나라</th>{head}<th>10Y−2Y</th><th>시각(KST)</th></tr>'
            + "".join(rows) + "</table></div>")


def central_bank_html(rates: list[dict], meetings: dict, today) -> str:
    """중앙은행별 정책금리 · 직전 변경 · 다음 회의 D-day."""
    from data.central_banks import next_meeting
    flags = {"연준": "🇺🇸", "ECB": "🇪🇺", "BOE": "🇬🇧", "BOJ": "🇯🇵", "한은": "🇰🇷"}
    rows = []
    for r in rates:
        name = r["은행"]
        if r["변경일"] is not None and r["변경폭"]:
            step = r["변경폭"] * 100
            color = UP_COLOR if step > 0 else DOWN_COLOR
            last = (f'<span style="color:{color}">{"인상" if step > 0 else "인하"} {abs(step):.0f}bp</span>'
                    f' <span class="sub">{r["변경일"]:%y/%m/%d}</span>')
        else:
            last = '<span class="sub">-</span>'
        nxt = next_meeting(meetings.get(name, []), today)
        if nxt:
            d = (nxt - today).days
            nxt_s = (f'{nxt:%y/%m/%d}({"월화수목금토일"[nxt.weekday()]}) '
                     f'<b>{"오늘" if d == 0 else f"D-{d}"}</b>' if d <= 7 else
                     f'{nxt:%y/%m/%d}({"월화수목금토일"[nxt.weekday()]}) D-{d}')
        else:
            nxt_s = '<span class="sub">일정 미발표</span>'
        rows.append(f'<tr><td>{flags.get(name, "")} {name}</td><td><span class="lv">{r["금리"]}</span>'
                    f'<div class="sub">{html.escape(r["출처"])}</div></td><td>{last}</td><td>{nxt_s}</td></tr>')
    return (GRID_CSS + '<div class="gy"><table><tr><th>중앙은행</th><th>정책금리</th><th>직전 변경</th><th>다음 결정</th></tr>'
            + "".join(rows) + "</table></div>")


# ── 🗣️ 연준 커뮤니케이션 (FOMC 성명서 비교 · 연준 인사 발언) ─────────────
FED_CSS = """<style>
.fc-box { border:1px solid rgba(255,255,255,.1); border-radius:10px; padding:.9rem 1rem; margin:.3rem 0 .6rem; }
.fc-head { font-weight:700; font-size:.98rem; margin-bottom:.45rem; }
.fc-tone { display:inline-block; font-size:.72rem; font-weight:700; padding:.08rem .5rem; border-radius:999px; margin-right:.4rem;
           vertical-align:middle; color:#fff; }
.fc-pt { margin:.35rem 0; font-size:.88rem; line-height:1.55; }
.fc-ev { font-size:.74rem; opacity:.55; font-style:italic; margin-left:1.1rem; }
.fc-sub { font-size:.74rem; opacity:.55; }
.fc-diff { font-size:.86rem; line-height:1.7; }
.fc-diff p { margin:.2rem 0 .7rem; }
.fc-diff del { color:#e66767; text-decoration:line-through; background:rgba(230,103,103,.10); }
.fc-diff ins { color:#3ecf8e; text-decoration:none; background:rgba(62,207,142,.12); font-weight:600; }
.fc-chip { display:inline-block; font-size:.72rem; padding:.05rem .45rem; border-radius:6px; margin:.1rem .25rem .1rem 0;
           background:rgba(255,255,255,.06); }
.fc-card { border-top:1px solid rgba(255,255,255,.08); padding:.7rem 0; }
.fc-card details summary { cursor:pointer; font-size:.76rem; opacity:.65; margin-top:.3rem; }
.fc-q { font-size:.78rem; margin:.3rem 0 .3rem .6rem; }
.fc-q .en { opacity:.6; font-style:italic; }
</style>"""
TONE_COLOR = {"매파적": "#c94a4a", "다소 매파적": "#e08a5a", "중립": "rgba(255,255,255,.28)",
              "다소 비둘기파적": "#5a9be0", "비둘기파적": "#2f6fc4"}
STANCE_COLOR = {2: "#c94a4a", 1: "#e08a5a", 0: "rgba(255,255,255,.28)", -1: "#5a9be0", -2: "#2f6fc4"}


def fomc_summary_html(view: dict) -> str:
    e = html.escape
    ai = view.get("ai")
    out = [FED_CSS]
    if ai:
        from data.fed_comms import _change_en
        dec = f'<div class="fc-pt">🔹 <b>결정</b>: {e(ai["decision"])}</div>' if ai.get("decision") else ""
        pts = "".join(f'<div class="fc-pt">• {e(p["what"])} {e(p["meaning"])}'
                      f'<div class="fc-ev">{e(_change_en(p))}</div></div>' for p in ai["points"])
        dis = f'<div class="fc-pt">🗳️ <b>반대표</b>: {e(ai["dissent"])}</div>' if ai.get("dissent") else ""
        dis += f'<div class="fc-pt">📈 <b>함의</b>: {e(ai["implication"])}</div>' if ai.get("implication") else ""
        dis += f'<div class="fc-pt">👀 <b>다음 확인</b>: {e(ai["watch"])}</div>' if ai.get("watch") else ""
        made = pd.Timestamp(ai["generated_at"])
        dropped = f" · 확인 안 된 {ai['dropped_points']}줄 제외" if ai.get("dropped_points") else ""
        out.append(f'<div class="fc-box"><div class="fc-head"><span class="fc-tone" style="background:'
                   f'{TONE_COLOR.get(ai["tone"], "#666")}">{e(ai["tone"])}</span>{e(ai["headline"])}</div>{dec}{pts}{dis}'
                   f'<div class="fc-sub">AI 요약 · {made:%m/%d %H:%M} · 바뀐 영어 표현(이탤릭)이 각 성명서 원문에 그대로 있는지 코드로 확인함'
                   f'{dropped}</div></div>')
    if view.get("diff"):
        prev = view["prev"]["date"]
        out.append(f'<div class="fc-sub">직전 성명서({prev}) 대비 · <span style="color:#e66767">취소선 = 삭제</span> · '
                   f'<span style="color:#3ecf8e">초록 = 추가</span></div><div class="fc-diff">{view["diff"]}</div>')
    vote = view["cur"].get("vote") or []
    if vote:
        out.append('<div class="fc-sub">표결</div>' + "".join(f'<div class="fc-pt">{e(v)}</div>' for v in vote))
    return "".join(out)


def minutes_html(rec: dict | None) -> str:
    """📜 FOMC 의사록 요약 카드 (data/fomc_minutes.py가 저장한 것). 아직 없으면 안내 한 줄."""
    e = html.escape
    ai = (rec or {}).get("ai")
    if not ai:
        return (FED_CSS + '<div class="fc-sub">의사록은 회의 3주 뒤 14:00 ET(한국 새벽 3~4시)에 공개 · '
                '공개되면 AI 요약이 여기와 텔레그램으로 옴</div>')
    body = f'<div class="fc-pt">🔹 <b>금리 논의</b>: {e(ai["policy"])}</div>' if ai.get("policy") else ""
    body += "".join(f'<div class="fc-pt">• {e(x)}</div>' for x in ai["points"])
    body += "".join(f'<div class="fc-q">{e(q["ko"])}<div class="en">“{e(q["en"])}”</div></div>' for q in ai["quotes"])
    if ai.get("implication"):
        body += f'<div class="fc-pt">📈 <b>함의</b>: {e(ai["implication"])}</div>'
    head = (f'<div class="fc-head"><span class="fc-tone" style="background:{TONE_COLOR.get(ai["tone"], "#666")}">'
            f'{e(ai["tone"])}</span>의사록 · {e(ai["headline"])}</div>')
    return (FED_CSS + f'<div class="fc-box">{head}{body}<div class="fc-sub">AI 요약 · {e(rec.get("published", ""))} 공개 · '
            f'인용·숫자는 의사록 원문과 코드로 대조 · <a href="{e(rec["url"])}" target="_blank">원문</a></div></div>')


def presconf_html(d, rec: dict | None, url: str) -> str:
    """🎙️ FOMC 기자회견 요약 (data/fomc_presconf.py가 저장한 것): 개회 발언 카드 + 질의응답 카드."""
    e = html.escape
    out = [FED_CSS]
    rec = rec or {}
    status = {"PRELIMINARY": "예비본 (개회 발언만)", "FINAL": "최종본 (질의응답 포함)"}.get(rec.get("status"), "")

    def head(ai, title):
        return (f'<div class="fc-head"><span class="fc-tone" style="background:{TONE_COLOR.get(ai["tone"], "#666")}">'
                f'{e(ai["tone"])}</span>{e(title)} · {e(ai["headline"])}</div>')

    op = rec.get("opening")
    if op and op.get("headline"):
        body = "".join(f'<div class="fc-pt">• {e(x)}</div>' for x in op["points"])
        if op.get("projections"):
            body += f'<div class="fc-pt">📊 <b>점도표·전망</b>: {e(op["projections"])}</div>'
        if op.get("implication"):
            body += f'<div class="fc-pt">📈 <b>함의</b>: {e(op["implication"])}</div>'
        body += "".join(f'<div class="fc-q">{e(q["ko"])}<div class="en">“{e(q["en"])}”</div></div>' for q in op["quotes"])
        out.append(f'<div class="fc-box">{head(op, "개회 발언")}{body}'
                   f'<div class="fc-sub">AI 요약 · 성명서와 겹치는 내용은 뺌 · 인용·숫자는 녹취록 원문과 코드로 대조</div></div>')
    qa = rec.get("qa")
    if qa and qa.get("headline"):
        body = ""
        for x in qa["qas"]:
            who = f' <span style="opacity:.6">({e(x["asker"])})</span>' if x["asker"] else ""
            quote = f'<div class="fc-ev">“{e(x["quote_en"])}”</div>' if x["quote_en"] else ""
            body += (f'<div class="fc-pt">❓ <b>{e(x["topic"])}</b>{who}<br>Q. {e(x["question"])}<br>'
                     f'A. {e(x["answer"])}{quote}</div>')
        if qa.get("surprise"):
            body += f'<div class="fc-pt">⚡ <b>새 신호</b>: {e(qa["surprise"])}</div>'
        if qa.get("implication"):
            body += f'<div class="fc-pt">📈 <b>함의</b>: {e(qa["implication"])}</div>'
        out.append(f'<div class="fc-box">{head(qa, "질의응답")}{body}'
                   f'<div class="fc-sub">AI 요약 · 시장 관련 문답만 · 인용은 의장 답변 원문과 코드로 대조</div></div>')
    elif op:
        out.append('<div class="fc-sub">질의응답: 녹취록 최종본 대기 중 (올라오면 10분 안에 요약)</div>')
    if not (op or qa):
        out.append('<div class="fc-sub">기자회견 요약 없음 (녹취록이 아직 안 올라왔거나 요약 전)</div>')
    out.append(f'<div class="fc-sub">출처: <a href="{e(url)}" target="_blank">연준 기자회견 녹취록 PDF</a>'
               + (f" · {status}" if status else "") + "</div>")
    return "".join(out)


REMARKS_CSS = """<style>
.fr-grid { display:grid; grid-template-columns:repeat(auto-fill, minmax(330px, 1fr)); gap:.6rem; }
.fr-card { padding:.7rem .9rem; border-radius:.55rem; border:1px solid rgba(255,255,255,.1); background:rgba(255,255,255,.03); }
.fr-top { display:flex; justify-content:space-between; gap:.5rem; align-items:baseline; margin-bottom:.35rem; }
.fr-who { font-weight:700; font-size:.92rem; } .fr-role { font-size:.74rem; opacity:.6; margin-left:.3rem; }
.fr-day { font-size:.74rem; opacity:.6; white-space:nowrap; }
.fr-h { font-size:.82rem; line-height:1.4; padding:.18rem 0; border-top:1px solid rgba(255,255,255,.05); }
.fr-h a { color:inherit; text-decoration:none; } .fr-h a:hover { text-decoration:underline; }
.fr-src { font-size:.7rem; opacity:.55; margin-left:.35rem; white-space:nowrap; }
.fr-more { font-size:.72rem; opacity:.5; margin-top:.2rem; }
</style>"""


def remarks_html(groups: list[dict], limit: int = 8) -> str:
    """뉴스로 본 연준 인사 발언 카드 (data/fed_remarks.py). 사람·날짜(미국 기준)별 기사 제목 몇 개."""
    e = html.escape
    out = [REMARKS_CSS, '<div class="fr-grid">']
    for g in groups[:limit]:
        heads = "".join(
            f'<div class="fr-h"><a href="{e(h["link"])}" target="_blank">{e(h["title"])}</a>'
            f'<span class="fr-src">{e(h["source"])} · {h["time"]:%m/%d %H:%M}</span></div>' for h in g["heads"])
        more = f'<div class="fr-more">관련 기사 {g["count"]}건 중 {len(g["heads"])}건</div>' if g["count"] > len(g["heads"]) else ""
        out.append(f'<div class="fr-card"><div class="fr-top"><span><span class="fr-who">{e(g["name_ko"])}</span>'
                   f'<span class="fr-role">{e(g["role"])}</span></span>'
                   f'<span class="fr-day">미국 {g["day"]:%m/%d}({"월화수목금토일"[g["day"].weekday()]})</span></div>'
                   f'{heads}{more}</div>')
    out.append("</div>")
    return "".join(out)


def speech_cards_html(items: list[dict]) -> str:
    from data.fed_comms import STANCE_LABEL, TOPIC_TONE
    e = html.escape
    out = [FED_CSS]
    for s in items:
        t = pd.Timestamp(s["time"])
        if s["policy_relevant"] and not s.get("stance_unverified"):
            badge = (f'<span class="fc-tone" style="background:{STANCE_COLOR[s["stance"]]}">'
                     f'{STANCE_LABEL[s["stance"]]} ({s["stance"]:+d})</span>')
        elif s["policy_relevant"]:
            badge = '<span class="fc-tone" style="background:#555">판정 보류 (근거 미확인)</span>'
        else:
            badge = '<span class="fc-tone" style="background:#444">통화정책 내용 적음</span>'
        topics = "".join(f'<span class="fc-chip" title="{e(tp["view"])}">{e(tp["topic"])} '
                         f'{TOPIC_TONE[max(-1, min(1, tp["stance"]))]}</span>' for tp in s["topics"])
        summ = "".join(f'<div class="fc-pt">• {e(x)}</div>' for x in s["summary"])
        if s.get("implication"):
            summ += f'<div class="fc-pt">📈 <b>함의</b>: {e(s["implication"])}</div>'
        views = "".join(f'<div class="fc-pt"><b>{e(tp["topic"])}</b> · {e(tp["view"])}</div>' for tp in s["topics"])
        quotes = "".join(f'<div class="fc-q">{e(q["ko"])}<div class="en">“{e(q["en"])}”</div></div>' for q in s["quotes"])
        detail = (f'<details><summary>주제별 견해 · 원문 인용</summary>{views}{quotes}</details>' if views or quotes else "")
        out.append(f'<div class="fc-card"><div class="fc-sub">{t:%m/%d}({"월화수목금토일"[t.weekday()]}) {t:%H:%M} · {e(s.get("speaker_ko") or s["speaker"])} · {e(s["kind"])} · '
                   f'<a href="{e(s["link"])}" target="_blank">원문</a></div>'
                   f'<div class="fc-head">{badge}{e(s["headline"])}</div>{topics}{summ}{detail}</div>')
    return "".join(out)


# ── 읽는 법: 범례·출처·갱신 주기·주의 문구를 화면에서 걷어 작은 버튼 안으로 ─────────
def how_to_read(*lines: str, where=None, label: str = "ⓘ 읽는 법") -> None:
    """화면에는 기준 시각·상태만 남기고 반복되는 설명은 여기로. lines: 한 줄씩 (markdown, 물결은 \\~로)."""
    with (where or st).popover(label):
        st.markdown("\n".join(f"- {x}" for x in lines if x))


# ── 🗓️ 경제 캘린더 달력 (매크로 화면) ─────────────────────
_WC_CSS = """<style>
.wc-grid { display:grid; grid-template-columns:repeat(5, minmax(0, 1fr)); gap:.5rem; align-items:start; }
.wc-day { border:1px solid rgba(128,128,128,.28); border-radius:.5rem; padding:.45rem .5rem .3rem; min-height:4rem; }
.wc-day.today { border:2px solid #3987e5; }
.wc-head { font-weight:700; font-size:.9rem; margin-bottom:.3rem; display:flex; justify-content:space-between; }
.wc-head .badge { font-size:.7rem; font-weight:600; color:#3987e5; }
.wc-ev { padding:.28rem 0; border-top:1px solid rgba(128,128,128,.14); font-size:.8rem; line-height:1.3; }
.wc-ev:first-of-type { border-top:none; }
.wc-ev.past .wc-l1 { opacity:.55; }
.wc-t { font-variant-numeric:tabular-nums; opacity:.75; margin-right:.2rem; }
.wc-name { font-weight:500; }
.wc-ev.hi .wc-name { font-weight:700; }
.wc-ev.lo .wc-name { font-weight:400; opacity:.75; }
.wc-l2 { font-size:.74rem; opacity:.8; margin-top:.08rem; font-variant-numeric:tabular-nums; }
.wc-l2 .act { font-weight:700; opacity:1; }
.wc-empty { font-size:.78rem; opacity:.5; padding:.2rem 0; }
@media (max-width: 900px) { .wc-grid { grid-template-columns:repeat(2, minmax(0, 1fr)); } }
@media (max-width: 640px) { .wc-grid { grid-template-columns:1fr; } .wc-ev { font-size:.85rem; } }
</style>"""


def calendar_html(view: pd.DataFrame, now: pd.Timestamp) -> str:
    """달력 HTML: 월~금 다섯 칸(한국 날짜), 토요일 일정은 금요일 칸에·일요일 일정은 월요일 칸에 '토'·'일'을 붙여 넣음.
    view 열: 일시(KST)(Timestamp), 나라('🇺🇸 미국'), 중요도('🔴 높음'), 지표, 실제, 예상, 이전 (값 없으면 None/'-')."""
    import html as _h
    from data.consensus import parse_value
    if view.empty:
        return ""
    times = view["일시(KST)"]
    from datetime import timedelta as _td
    first = min(times).date()
    mon = first - _td(days=first.weekday()) if first.weekday() < 5 else first + _td(days=7 - first.weekday())
    days = [mon + _td(days=k) for k in range(5)]
    cells = {d: [] for d in days}
    blank = lambda v: v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() in ("", "-")
    for _, r in view.sort_values("일시(KST)").iterrows():
        t = r["일시(KST)"]
        d, tag = t.date(), ""
        if d.weekday() == 5:
            d, tag = d - _td(days=1), "토 "
        elif d.weekday() == 6:
            d, tag = d + _td(days=1), "일 "
        if d not in cells:
            continue
        a, c, p = (None if blank(r.get(k)) else str(r[k]) for k in ("실제", "예상", "이전"))
        parts = []
        if a:
            av, cv = parse_value(a), parse_value(c)
            color = UP_COLOR if av is not None and cv is not None and av > cv else \
                DOWN_COLOR if av is not None and cv is not None and av < cv else "inherit"
            parts.append(f'<span class="act" style="color:{color}">{_h.escape(a)}</span>')
        if c:
            parts.append(f"예 {_h.escape(c)}")
        if p:
            parts.append(f"전 {_h.escape(p)}")
        flag, imp = str(r["나라"]).split()[0], str(r["중요도"])
        lvl = " hi" if "높음" in imp else " lo" if "낮음" in imp else ""  # 중요도는 이모티콘 대신 글자 굵기로
        past = t <= now
        cells[d].append(
            f'<div class="wc-ev{lvl}{" past" if past else ""}"><div class="wc-l1">{"✅ " if past else ""}'
            f'<span class="wc-t">{tag}{t:%H:%M}</span>{flag} <span class="wc-name">{_h.escape(str(r["지표"]))}</span></div>'
            + (f'<div class="wc-l2">{" · ".join(parts)}</div>' if parts else "") + "</div>")
    today = now.date()
    out = []
    for d in days:
        is_today = d == today
        head = (f'<div class="wc-head"><span>{d:%m/%d}({"월화수목금토일"[d.weekday()]})</span>'
                + ('<span class="badge">오늘</span>' if is_today else "") + "</div>")
        body = "".join(cells[d]) or '<div class="wc-empty">일정 없음</div>'
        out.append(f'<div class="wc-day{" today" if is_today else ""}">{head}{body}</div>')
    return _WC_CSS + '<div class="wc-grid">' + "".join(out) + "</div>"


def candle_chart(df, title: str | None = None, intraday: bool = True, height: int = 420, decimals: int = 2):
    """캔들 + 거래량 (오르면 빨강·내리면 파랑). 분봉은 장 사이 빈 시간(밤·주말)을 접어 붙임."""
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.76, 0.24], vertical_spacing=0.03)
    fig.add_candlestick(x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"], name="",
                        increasing=dict(line=dict(color=UP_COLOR), fillcolor=UP_COLOR),
                        decreasing=dict(line=dict(color=DOWN_COLOR), fillcolor=DOWN_COLOR), row=1, col=1)
    colors = [UP_COLOR if c >= o else DOWN_COLOR for o, c in zip(df["Open"], df["Close"])]
    fig.add_bar(x=df.index, y=df["Volume"], marker_color=colors, opacity=0.55, name="거래량",
                hovertemplate="%{y:,.0f}<extra>거래량</extra>", row=2, col=1)
    if len(df) > 1:
        step = df.index.to_series().diff().median()
        big = 3 * step if intraday else pd.Timedelta(days=3) * (step / pd.Timedelta(days=1))  # 일봉: 주말 넘는 휴일
        gaps = [(a + step, b) for a, b in zip(df.index[:-1], df.index[1:]) if b - a > big]
        breaks = [dict(bounds=[a, b]) for a, b in gaps] + ([] if intraday else [dict(bounds=["sat", "mon"])])
        fig.update_xaxes(rangebreaks=breaks)
    fig.update_layout(height=height, margin=dict(l=8, r=56, t=36 if title else 8, b=8), showlegend=False,
                      title=dict(text=title, font=dict(size=14)) if title else None,
                      xaxis_rangeslider_visible=False, hovermode="x unified", dragmode="pan")
    fig.update_yaxes(side="right", row=1, col=1, tickformat=f",.{decimals}f")
    fig.update_yaxes(side="right", row=2, col=1, tickformat="~s")
    fig.update_xaxes(tickformat="%m/%d %H:%M" if intraday else "%y/%m/%d")
    return fig
