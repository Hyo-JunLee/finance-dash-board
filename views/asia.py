"""🌏 아시아 세션: 아시아 지수와 아시아 시간에 함께 움직이는 변수(나스닥 선물·금·엔·원·미 10년물)를 같은 시간축에서."""
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from data import asia
from data.market import ALL_ITEMS, fmt_asof, get_snapshot
from ui import CONTEXT_CSS, DOWN_COLOR, UP_COLOR, Z_ALERT, context_html, period_change, show_chart

st.title("아시아 세션")

PERIODS = {"1일": 1, "1주": 7, "1개월": 30, "3개월": 90, "6개월": 180, "1년": 365}
_MUTED, _GRID = "rgba(255,255,255,0.55)", "rgba(255,255,255,0.08)"

h1, h2 = st.columns([3, 2], vertical_alignment="bottom")
h1.caption("위에서부터 KOSPI·KOSDAQ → 니케이·대만·항셍 → 나스닥100 선물·금·달러/엔·원/달러·미 10년물 · "
           "모든 차트가 같은 시간축 (마우스를 올리면 그 시각의 값이 한꺼번에) · 1분 자동 갱신")
period = h2.segmented_control("차트 기간", list(PERIODS), default="1일", key="asia_period") or "1일"
st.html(CONTEXT_CSS)


def _value(snap: dict, chg: float, pct: float) -> tuple[str, str]:
    """카드 현재값·변화 문구 (금리는 % / bp). chg·pct = 고른 차트 기간 동안의 변화."""
    if snap["kind"] == "rate":
        return f"{snap['last']:.3f}%", f"{chg * 100:+.1f}bp"
    return f"{snap['last']:,.2f}", f"{chg:+,.2f} ({pct:+.2f}%)"


def _card(key: str, snap: dict | None) -> None:
    if snap is None:
        st.metric(ALL_ITEMS[key][0], "N/A", help="데이터 수집 실패", border=True)
        return
    live = snap["asof_kind"] == "live"
    title = f"{'🟢 ' if live else ''}{snap['label']} · {fmt_asof(snap)}"
    if key in asia.DELAYED:
        title += f" · {asia.DELAYED[key]}"
    c, p, tag = period_change(snap, PERIODS[period])  # 배지는 고른 차트 기간 기준 (1일 = 전일 대비)
    v, d = _value(snap, c, p)
    with st.container(border=True, key=f"asia_{key}"):
        st.metric(title, v, d + tag, delta_color="red" if c > 0 else "blue" if c < 0 else "gray")
        st.html(context_html(snap))
    if snap["z"] == snap["z"] and abs(snap["z"]) >= Z_ALERT:
        st.html(f"<style>.st-key-asia_{key} {{ border-color:#f0a35a !important; }}</style>")


def _hours(fig: go.Figure, key: str, day0: pd.Timestamp, y0: float, y1: float) -> None:
    """1일 차트: 그 시장 줄 안에만 개장·마감 세로선과 점심 휴장 음영 (asia.HOURS, 한국 시각)."""
    hrs = asia.HOURS.get(key)
    if not hrs:
        return
    at = lambda hm: day0.normalize() + pd.Timedelta(hours=int(hm[:2]), minutes=int(hm[3:]))  # noqa: E731
    if hrs.get("lunch"):
        a, b = hrs["lunch"]
        fig.add_shape(type="rect", xref="x", yref="paper", x0=at(a), x1=at(b), y0=y0, y1=y1, layer="below",
                      fillcolor="rgba(255,255,255,0.05)", line=dict(width=0))
        fig.add_annotation(xref="x", yref="paper", x=at(a) + (at(b) - at(a)) / 2, y=y0, yanchor="bottom",
                           showarrow=False, text="점심 휴장", font=dict(size=9, color=_MUTED))
    for kind, label in (("open", "개장"), ("close", "마감")):
        hm = hrs.get(kind)
        if not hm:
            continue
        x = at(hm)
        fig.add_shape(type="line", xref="x", yref="paper", x0=x, x1=x, y0=y0, y1=y1,
                      line=dict(color="rgba(240,163,90,0.55)", width=1))
        fig.add_annotation(xref="x", yref="paper", x=x, y=y0, yanchor="bottom", showarrow=False,
                           xanchor="left" if kind == "open" else "right", xshift=2 if kind == "open" else -2,
                           text=f"{hm} {label}", font=dict(size=9, color="#f0a35a"))


def _stacked(series: dict[str, pd.Series], snaps: dict, x0, x1, intraday: bool) -> go.Figure:
    """세로로 쌓은 차트 (가로축 하나 공유 → 마우스를 올린 시각에 모든 줄의 값이 함께 표시)."""
    keys = asia.ORDER  # 데이터가 없어도 줄은 남김 (항셍 개장 전 등 → 줄 위치가 바뀌지 않게)
    n, gap = len(keys), 0.012
    h = (1 - gap * (n - 1)) / n
    fig = go.Figure()
    now = pd.Timestamp.now(tz="Asia/Seoul").tz_localize(None)
    for i, key in enumerate(keys):
        s, snap = series.get(key, pd.Series(dtype=float)), snaps.get(key)  # NaN = 휴장 구간 끊김 표시
        top = 1 - i * (h + gap)
        ax = "" if i == 0 else str(i + 1)
        if s.notna().sum() == 0:
            fig.update_layout({f"yaxis{ax}": dict(domain=[top - h, top], visible=False)})
            fig.add_scatter(x=[x0], y=[0], xaxis="x", yaxis=f"y{ax}", mode="markers", marker=dict(opacity=0),
                            hoverinfo="skip")
            fig.add_annotation(xref="paper", yref="paper", x=0, y=top, xanchor="left", yanchor="top",
                               showarrow=False, font=dict(size=11, color=_MUTED),
                               text=f"<b>{ALL_ITEMS[key][0]}</b> 이 구간 데이터 없음")
            if period == "1일":
                _hours(fig, key, x0, top - h, top)
            continue
        rate = ALL_ITEMS[key][3] == "rate"
        # 기준: 1일 = 전일 종가(카드와 같은 값), 그 외 = 구간 첫 값
        base = (snap["last"] - snap["chg"]) if (snap and period == "1일") else float(s.dropna().iloc[0])
        chg = (s - base) * 100 if rate else (s / base - 1) * 100
        up = float(s.dropna().iloc[-1]) >= base
        fmt = ".3f" if rate else ",.2f"
        unit = "bp" if rate else "%"
        fig.add_scatter(
            x=s.index, y=s.values, xaxis="x", yaxis=f"y{ax}", mode="lines", connectgaps=False,
            name=ALL_ITEMS[key][0], line=dict(color=UP_COLOR if up else DOWN_COLOR, width=1.5),
            customdata=chg.values,
            hovertemplate=f"%{{y:{fmt}}} (%{{customdata:+.{1 if rate else 2}f}}{unit})<extra>{ALL_ITEMS[key][0]}</extra>")
        fig.update_layout({f"yaxis{ax}": dict(domain=[top - h, top], gridcolor=_GRID, zeroline=False, ticks="",
                                              tickfont=dict(size=9, color=_MUTED), nticks=3, side="right",
                                              tickformat=".2f" if rate else ",.0f" if base > 1000 else ",.2f")})
        if period == "1일" and snap:  # 전일 종가 점선
            fig.add_shape(type="line", xref="x", yref=f"y{ax}", x0=x0, x1=x1, y0=base, y1=base,
                          line=dict(color=_MUTED, width=1, dash="dot"))
        if period == "1일":
            _hours(fig, key, x0, top - h, top)
        last = float(s.dropna().iloc[-1])
        pct = chg.dropna().iloc[-1]
        color = UP_COLOR if pct > 0 else DOWN_COLOR if pct < 0 else _MUTED
        fig.add_annotation(xref="paper", yref="paper", x=0, y=top, xanchor="left", yanchor="top", showarrow=False,
                           align="left", bgcolor="rgba(14,17,23,0.6)",
                           text=f"<b>{ALL_ITEMS[key][0]}</b> {last:{fmt}} "
                                f"<span style='color:{color}'>{pct:+.{1 if rate else 2}f}{unit}</span>",
                           font=dict(size=11, color="rgba(255,255,255,0.85)"))
    if intraday and period == "1일" and x0 <= now <= x1:  # 지금 위치
        fig.add_shape(type="line", xref="x", yref="paper", x0=now, x1=now, y0=0, y1=1,
                      line=dict(color="rgba(255,255,255,0.45)", width=1, dash="dot"))
    fig.update_layout(
        height=105 * n + 40, margin=dict(l=4, r=4, t=8, b=28), showlegend=False,
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified", hoversubplots="axis", font=dict(color=_MUTED, size=11),
        xaxis=dict(range=[x0, x1], showgrid=True, gridcolor=_GRID, ticks="", anchor=f"y{'' if n == 1 else n}",
                   showspikes=True, spikemode="across", spikethickness=1, spikedash="dot", spikecolor=_MUTED,
                   tickformat="%H:%M" if period == "1일" else "%m/%d",
                   dtick=3600000 if period == "1일" else None),
    )
    if period == "1주":  # 거래일 한낮(13시)에 날짜·요일 눈금 (주말 접기는 plotly에서 끊긴 구간이 이어져 쓰지 않음)
        days = [d for d in pd.date_range(x0.normalize(), x1.normalize()) if d.weekday() < 5]
        fig.update_xaxes(tickvals=[d + pd.Timedelta(hours=13) for d in days],
                         ticktext=[f"{d:%m/%d}({'월화수목금'[d.weekday()]})" for d in days])
    return fig


@st.fragment(run_every="60s")  # 카드·차트를 1분마다 다시 그림
def _board() -> None:
    snaps = {k: get_snapshot(k) for k in asia.ORDER}
    for row in (asia.ORDER[:5], asia.ORDER[5:]):
        for col, key in zip(st.columns(5), row):
            with col:
                _card(key, snaps[key])

    if period in ("1일", "1주"):
        series = asia.pin_close(asia.intraday(period), snaps)  # 니케이·가권: 동시호가 공식 종가를 마감 시각에
        x0, x1 = asia.window(period)
        intraday = True
    else:
        days = PERIODS[period]
        series = {k: asia.daily(s["series"], days) for k, s in snaps.items() if s is not None}
        x1 = pd.Timestamp.now().normalize()
        x0, intraday = x1 - pd.Timedelta(days=days), False
    if not series:
        st.caption("시계열 데이터를 받지 못했습니다")
        return
    missing = [ALL_ITEMS[k][0] for k in asia.ORDER if k not in series]
    if period == "1일":
        st.caption(f"**{x0:%m/%d}({'월화수목금토일'[x0.weekday()]}) 아시아 세션** · 한국 시각 09:00\\~17:10 · "
                   "주황 세로선 = 각 시장 개장·마감 (한국 시각), 옅은 칸 = 점심 휴장 · "
                   "괄호 = 전일 종가 대비 (금리는 bp) · 점선 = 전일 종가"
                   + (f" · 아직 데이터 없음: {', '.join(missing)}" if missing else ""))
    else:
        st.caption(f"{x0:%m/%d}\\~{x1:%m/%d} · 괄호 = 구간 첫 값 대비 (금리는 bp)"
                   + (" · 1주는 밤사이 24시간 상품의 움직임 포함" if period == "1주" else "")
                   + (f" · 데이터 없음: {', '.join(missing)}" if missing else ""))
    show_chart(_stacked(series, snaps, x0, x1, intraday))
    st.caption("출처: KOSPI·KOSDAQ 네이버 실시간 · 니케이·대만·항셍·환율 Yahoo (아시아 지수는 15\\~20분 지연) · "
               f"나스닥 선물·금·미 10년물 CNBC · 막대 = 1년 최저\\~최고 중 현재 위치 · ⚡ = 평소 하루 변동의 {Z_ALERT:.0f}배 이상 · "
               "상승 빨강 / 하락 파랑")


_board()
