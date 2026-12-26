from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

import config
from data.consensus import parse_value
from data.econ_calendar import (actuals_bucket, ff_fetched_at, get_recent_indicators, get_week_actuals, get_week_calendar,
                                 refresh_bucket)
from data.hyperliquid import is_weekend
from data.intraday import session_bounds, us_open_mark
from data.market import ALL_ITEMS, fmt_asof, get_snapshot
from data.news import get_news, load_news_summary
from data.telegram import load_summary, recent_posts
from ui import (CONTEXT_CSS, how_to_read, period_change, DOWN_COLOR, UP_COLOR, Z_ALERT, context_html, mini_chart, session_chart, render_brief_cards, render_issues,
                release_board, render_hl_section, render_news, render_post_list, render_release_insights, render_summary, render_views, show_chart)

PERIODS = {"1일": 1, "1주": 7, "1개월": 30, "3개월": 90, "6개월": 180, "1년": 365}  # 1일·1주는 장중 분봉
# 카드별 장중 데이터 (출처, 심볼, 1일 가로축 세션). 국고 3년은 CNBC 5분봉
INTRADAY = {
    "kospi": ("naver", "KOSPI", "kr"), "kosdaq": ("naver", "KOSDAQ", "kr"),
    "spx": ("yahoo", "^GSPC", "us"), "ndx": ("yahoo", "^IXIC", "us"), "vix": ("yahoo", "^VIX", "vix"),
    "es": ("yahoo", "ES=F", "fut"), "nq": ("yahoo", "NQ=F", "fut"), "wti": ("yahoo", "CL=F", "fut"),
    "gold": ("yahoo", "GC=F", "fut"), "copper": ("yahoo", "HG=F", "fut"), "dxy": ("yahoo", "DX-Y.NYB", "fut"), "usdkrw": ("yahoo", "KRW=X", "fut"),
    "usdjpy": ("yahoo", "JPY=X", "fut"), "usdeur": ("yahoo", "EUR=X", "fut"),
    "btc": ("yahoo", "BTC-USD", "24h"),
    "us2y": ("cnbc", "US2Y", "fut"), "us10y": ("cnbc", "US10Y", "fut"), "us2s10s": ("cnbc", "US10Y-US2Y", "fut"),
    "kr3y": ("cnbc", "KR3YT=RR", "kr"), "k200n": ("kis", "night", "krnight"),
}


def _fmt_value(snap: dict, key: str) -> str:
    v = snap["last"]
    match snap["kind"]:
        case "fx":
            return {"usdjpy": f"{v:,.2f}엔", "usdeur": f"{v:.4f}유로"}.get(key, f"{v:,.1f}원")
        case "rate":
            return f"{v:.2f}%"
        case "spread":
            return f"{v:+.2f}%p"
        case "usd":
            return f"${v:,.0f}" if key == "btc" else f"${v:,.3f}" if abs(v) < 10 else f"${v:,.2f}"
        case _:
            return f"{v:,.2f}"


def _fmt_delta(snap: dict) -> str:
    if snap["kind"] in ("rate", "spread"):
        bp = round(snap["chg"] * 100, 1) + 0.0  # 금리는 0.1bp 단위로 본다
        return f"{bp:+.1f}bp" if bp else "0.0bp"
    small = abs(snap["last"]) < 10
    d = 4 if small and snap["kind"] == "fx" else 3 if small else 2  # 달러/유로 넷째 자리, 구리($5.523) 셋째 자리
    return f"{snap['chg']:+,.{d}f} ({snap['pct']:+.2f}%)"



def _color(chg: float) -> str:
    # 국내 관례: 상승 빨강, 하락 파랑
    return "red" if chg > 0 else "blue" if chg < 0 else "gray"


def _is_flat(snap: dict) -> bool:
    return snap["kind"] in ("rate", "spread") and round(snap["chg"] * 100, 1) == 0


# ── 헤더 ─────────────────────────────────────────────
head_l, head_r = st.columns([6, 1], vertical_alignment="bottom")
head_l.title("데일리 브리핑")
head_l.caption(f"조회 시각 {datetime.now():%Y-%m-%d %H:%M} (KST)")
how_to_read(
    "**카드 시각**: 한국 시각. 시각만 = 실시간, '종가' = 공식 마감 · 🟢 = 최근 30분 안 체결",
    "**막대** = 최근 1년 최저\\~최고 중 현재 위치",
    "**차트 색** = 선택한 기간 동안의 방향 (상승 빨강 / 하락 파랑) · 기간은 자산군 줄마다 오른쪽에서 따로 고름",
    f"**⚡·주황 테두리** = 오늘 변화가 평소 하루 변동의 {Z_ALERT:.0f}배 이상",
    "**🧭 오늘 무엇이 바뀌었나**: 규칙으로 모은 요약 (AI 아님). 시세는 평소 하루 변동 대비 배수, "
    "새 소식은 지난 24시간, 일정은 앞으로 24시간",
    "**지표 일정**: 일정·예상·이전 = ForexFactory · 실제치 = BLS·BEA·Census·ISM·ADP 직접(발표 1\\~2분 뒤), "
    "그 외 Nasdaq 캘린더 · 1분 자동 갱신 · 🇰🇷 한국은 Nasdaq 한국 일정(중요도 직접 지정)과 금통위 · "
    "그 밖 나라는 중앙은행 금리 결정만 (전체 일정은 매크로 > 경제 캘린더)",
    "**이슈·리서치 요약**: AI(Claude)가 묶어 요약 — 리서치는 하루 2회(08:30·16:00), 오늘의 이슈는 12:00·22:00에도 (새 기사 30건 이상일 때만) · 이슈 막대 = 관련 기사 수 · "
    "틀리거나 빠진 내용이 있을 수 있어 숫자·판단은 원문 링크로 확인 · 의견은 각 채널 작성자의 것이며 투자 권유가 아님",
    "" if config.PUBLIC_MODE else "**바이사이드 관점**: 사후 설명·단순 전달은 빼고 논지·시장 반영과의 차이·확인/반증 신호만 · "
    "'AI 추론' 표시 = 글이 직접 말한 것이 아니라 논지에서 끌어낸 신호",
    where=head_r)

# ── 아침 시황 (원문 카드, AI 없음): 월~금 한화 · 토 @ehdwl FICC · 일 토요일 것 ──────
def _esc(text: str) -> str:
    return text.replace("$", "\\$").replace("~", "\\~")  # 달러·물결이 수식·취소선으로 바뀌지 않게


def _overnight(expanded: bool) -> None:
    """밤사이 정리 (AI, 00:00 개장 직후 · 06:30 마감 후). 원문이 없으면 펼쳐서, 있으면 접힌 칸으로."""
    from data.morning_brief import load_overnight
    d = load_overnight()
    if not d:
        return
    title = d.get("title") or "밤사이 정리"
    with st.expander(f"{title} · {d['generated_at'][11:16]} 작성 · AI 요약", expanded=expanded):
        st.markdown(f"**{_esc(d['headline'])}**")
        for ln in d["lines"]:
            first = {}
            for x in ln["sources"]:  # 같은 매체는 첫 기사 하나만
                first.setdefault(x["source"], x["link"])
            src = " ".join(f"[{name}]({link})" for name, link in first.items())
            st.markdown(f"- **{ln['topic']}** · {_esc(ln['text'])}" + (f" <small>{src}</small>" if src else ""),
                        unsafe_allow_html=True)
        if d.get("watch"):
            st.markdown(f"- **오늘 볼 것** · {_esc(d['watch'])}")
        st.caption(f"해외 기사 {d.get('article_count', 0)}건·채널 글 {d.get('post_count', 0)}건·시장 숫자로 AI가 정리 (원문 아님) · "
                   "00:00 장 초반 · 06:30 마감 후 갱신")


def _kr_holiday(d) -> bool:
    try:
        from data.health import kr_holiday
        return kr_holiday(d)
    except Exception:
        return False


def _morning_brief() -> None:
    from data.morning_brief import HANWHA_KINDS, last_us_session, load_brief, numbers_line, plan, saved_note
    kind, day = plan(datetime.now())
    brief = load_brief(kind, day)
    with st.container(border=True):
        if kind == "hanwha":
            cards = brief.get("cards") or {}
            st.markdown(f"**☀️ 아침 시황** · {day:%m/%d} · 한화투자증권 리서치 (원문)" + saved_note(brief))
            if not cards:
                st.markdown(_esc(numbers_line()))
                now = datetime.now()
                closed = now.hour >= 10 and _kr_holiday(now.date())  # 개장 뒤라야 네이버 일봉으로 판단 가능
                st.caption(("오늘은 국내 휴장일이라 한화 아침 시황이 없음" if closed else
                            "한화 아침 시황 원문 대기 중 (보통 08:05\\~08:50 게시, 공휴일엔 없음)") + " · 위 숫자는 대시보드 데이터"
                           + (f" · :orange[채널 읽기 실패: {brief['error'][:80]}]" if brief.get("error") else ""))
                _overnight(expanded=True)
                return
            render_brief_cards(cards, HANWHA_KINDS)
            _overnight(expanded=False)
        else:
            f = brief.get("ficc")
            us = last_us_session(datetime.now().date())
            st.markdown(f"**☀️ 주말 시황** · {us:%m/%d}({'월화수목금토일'[us.weekday()]}) 미국장 마감  \n{_esc(numbers_line())}")
            if not f:
                st.caption("@ehdwl FICC 원문 대기 중 (보통 토요일 06:30경 게시) · 위 숫자는 대시보드 데이터"
                           + (f" · :orange[채널 읽기 실패: {brief['error'][:80]}]" if brief.get("error") else ""))
                _overnight(expanded=True)
                return
            st.markdown(f"**FICC: {_esc(f['title'])}**")
            if not config.PUBLIC_MODE:
                for para in f["first"]:
                    st.markdown(f"<small>{_esc(para)}</small>", unsafe_allow_html=True)
                if f["rest"]:
                    with st.expander("유가·금·원자재·농산물 더 보기"):
                        for para in f["rest"]:
                            st.markdown(f"<small>{_esc(para)}</small>", unsafe_allow_html=True)
            st.caption(f"[원문 · {f['time']:%m/%d %H:%M}]({f['link']}) · 숫자 줄은 대시보드 데이터" + saved_note(brief))
            _overnight(expanded=False)


_morning_brief()
if is_weekend():  # 주말: 아침 시황 아래에 24시간 시세 (하이퍼리퀴드)
    render_hl_section(expanded=True)

# ── 요약 카드 (자산군별) ─────────────────────────────
CARD_ROWS = [
    ("주식", ["kospi", "kosdaq", "spx", "ndx"]),
    ("지수 선물·변동성 (미국 선물은 거의 24시간 · 코스피200 야간선물 18:00~06:00 → 밤사이 다음 장 분위기)", ["es", "nq", "k200n", "vix"]),
    ("금리", ["us2y", "us10y", "us2s10s", "kr3y"]),
    ("환율 (모두 1달러 기준 → 오르면 달러 강세 · 원/달러만 내리면 원화 고유 강세)", ["usdkrw", "dxy", "usdjpy", "usdeur"]),
    ("원자재·크립토 (구리 = 경기·제조업 수요 지표, 달러/파운드)", ["wti", "gold", "copper", "btc"]),
]

with st.spinner("시세 불러오는 중..."):
    snaps = {k: get_snapshot(k) for _, keys in CARD_ROWS for k in keys}


def _load_intraday(label: str, keys: tuple[str, ...]) -> dict:
    """차트 기간 1일·1주: keys 카드의 장중 시계열 {key: Series} (못 받은 카드는 빠짐 → 일봉으로 대신)."""
    from data.intraday import cnbc_intraday, kr_intraday, us_intraday
    out = {}
    try:
        yh = us_intraday(tuple(sym for k, (src, sym, _) in INTRADAY.items() if src == "yahoo" and k in keys), label)
    except Exception:
        yh = {}
    rates = {}
    for key, (src, sym, _) in INTRADAY.items():
        if key not in keys and not (key in ("us2y", "us10y") and "us2s10s" in keys):  # 10Y−2Y는 두 금리로 계산
            continue
        try:
            if src == "yahoo" and sym in yh:
                out[key] = yh[sym]
            elif src == "naver":
                out[key] = kr_intraday(sym, label)
            elif src == "kis" and label == "1일":  # 야간선물: 가장 최근 야간 세션 5분봉 (1주는 일봉으로 대신)
                from data.kis import night_session
                out[key] = night_session()[1]
            elif src == "cnbc" and "-" not in sym:
                out[key] = rates[sym] = cnbc_intraday(sym, label)
        except Exception:
            continue
    if "us2s10s" in keys and "US10Y" in rates and "US2Y" in rates:  # 10Y−2Y (종목마다 분봉 시각이 어긋나 직전 값끼리 맞춤)
        from data.intraday import spread
        sp = spread(rates["US10Y"], rates["US2Y"])
        if len(sp) > 1:
            out["us2s10s"] = sp
    return out



def _today_brief() -> None:
    """🧭 오늘 무엇이 바뀌었나 (규칙 기반, data/today_brief.py)."""
    from data import fed_comms
    from data.bond_view_schedule import KST
    from data.macro_regime import fomc_meetings
    from data.release_insight import load as load_insights
    from data.today_brief import build
    now = datetime.now(KST).replace(tzinfo=None)
    try:
        cal = get_week_calendar()
    except Exception:
        cal = None
    try:
        fomc_days = fomc_meetings()
    except Exception:
        fomc_days = []
    lines = build(now, snaps, Z_ALERT, load_insights(), fed_comms.load_speeches(), fed_comms._load(fed_comms.DIFF_STORE, {}),
                  load_summary(config.BOND_VIEW_FILE), cal, fomc_days)
    if not lines:
        return
    with st.container(border=True):
        st.markdown("**🧭 오늘 무엇이 바뀌었나**  \n" + "  \n".join(_esc(x) for x in lines))


_today_brief()

st.html(CONTEXT_CSS)


@st.fragment(run_every="60s")  # 지수 카드·그래프만 1분마다 다시 그림 (숫자는 1분, 분봉은 2분 캐시)
def _cards() -> None:
    snaps = {k: get_snapshot(k) for _, keys in CARD_ROWS for k in keys}
    alert_css = []
    for i, (group, keys) in enumerate(CARD_ROWS):
        cap, sel = st.columns([5, 2], vertical_alignment="bottom")
        cap.caption(f"**{group}**")
        period = sel.segmented_control("차트 기간", list(PERIODS), default="1일", key=f"ov_period_{i}",
                                       label_visibility="collapsed") or "1일"  # 자산군마다 따로 (이 줄만 다시 그림)
        intraday = _load_intraday(period, tuple(keys)) if period in ("1일", "1주") else {}
        for col, key in zip(st.columns(len(keys)), keys):  # 3장짜리 줄도 빈칸 없이 꽉 채움
            snap = snaps[key]
            with col, st.container(border=True, key=f"card_{key}"):
                if snap is not None:  # 배지는 고른 차트 기간 기준 (1일 = 전일 대비), ⚡ 배수는 하루 기준 그대로
                    c, p, tag = period_change(snap, PERIODS[period])
                    shown = {**snap, "chg": c, "pct": p}
                if snap is None:
                    st.metric(ALL_ITEMS[key][0], "N/A", help="데이터 수집 실패")
                    continue
                st.metric(
                    # 기준 시각은 제목 줄에 (변화량 줄에 두면 좁은 화면에서 '11/…'처럼 잘림)
                    f"{'🟢 ' if snap.get('asof_kind') == 'live' else ''}{snap['label']} · {fmt_asof(snap)}",
                    _fmt_value(snap, key),
                    _fmt_delta(shown) + tag,
                    delta_color="gray" if _is_flat(shown) else _color(shown["chg"]),
                    delta_arrow="off" if _is_flat(shown) else "auto",
                    help="🟢 = 장중(최근 30분 안 체결) · 변화 배지 = 고른 차트 기간 동안의 변화 (1일 = 전일 대비) · "
                         "1년 범위 막대: 최근 1년 최저\\~최고 중 현재 위치 · 기간 변화는 금리면 bp, 나머지는 % · "
                         "미니 차트 색은 선택한 차트 기간 동안의 방향",
                )
                st.html(context_html(snap))
                unit = {"rate": "%", "spread": "%p"}.get(snap["kind"], "")  # 차트 오른쪽 최고·최저 라벨 단위
                intr = intraday.get(key)
                if intr is not None and len(intr) > 1:  # 1일·1주: 장중
                    if period == "1일":
                        bounds = session_bounds(intr, INTRADAY[key][2])
                        show_chart(session_chart(intr, snap["chg"] >= 0, *bounds, base=snap["last"] - snap["chg"], unit=unit,
                                                 marks=us_open_mark(bounds) if key in ("es", "nq") else None))
                    else:
                        show_chart(mini_chart(intr, intr.iloc[-1] >= intr.iloc[0], PERIODS[period], unit=unit))
                else:
                    days = PERIODS[period] if PERIODS[period] > 7 else 30  # 장중 데이터를 못 받은 카드는 일봉 1개월
                    spark = snap["series"][snap["series"].index >= pd.Timestamp(datetime.now() - timedelta(days=days))]
                    if len(spark) > 1:
                        show_chart(mini_chart(spark, spark.iloc[-1] >= spark.iloc[0], days, unit=unit))
                        if PERIODS[period] <= 7:
                            st.caption("장중 데이터 없음 · 일봉 1개월")
                if snap["z"] == snap["z"] and abs(snap["z"]) >= Z_ALERT:
                    alert_css.append(f".st-key-card_{key} {{ border-color:#f0a35a !important; }}")
    if alert_css:
        st.html(f"<style>{' '.join(alert_css)}</style>")



_cards()
st.divider()

@st.fragment(run_every="60s")  # 발표 직후 실제치가 새로고침 없이 들어오게
def _week_calendar(impacts: list[str]) -> None:
    from data.world_calendar import brief_rows, get_world_actuals, get_world_calendar
    try:
        cal = get_week_calendar()
    except Exception as e:
        st.warning(f"일정을 불러오지 못했습니다: {e}")
        cal = pd.DataFrame()
    try:  # 한국 일정 + 해외 중앙은행 금리 결정
        extra = brief_rows(get_world_calendar())
    except Exception:
        extra = pd.DataFrame()
    if not extra.empty:
        cal = pd.concat([cal, extra], ignore_index=True).sort_values("일시(KST)", kind="stable").reset_index(drop=True)
    if cal.empty:
        st.info("표시할 일정이 없습니다.")
    else:
        now = pd.Timestamp.now(tz="Asia/Seoul")
        view = cal[cal["_impact"].isin(impacts + ["Holiday"])].copy()
        view.insert(0, "", view["일시(KST)"].map(lambda t: "✅" if t <= now else ""))
        actuals = {}
        for fn in (get_week_actuals, get_world_actuals):
            try:
                actuals.update(fn(actuals_bucket()))
            except Exception:
                pass
        view.insert(view.columns.get_loc("예상"), "실제", view["_key"].map(actuals))
        view[["실제", "예상", "이전"]] = view[["실제", "예상", "이전"]].fillna("-")
        view["중요도"] = view["중요도"].str.split().str[0]  # 아이콘만 표시
        view["일시(KST)"] = view["일시(KST)"].map(lambda t: f"{t:%m/%d}({'월화수목금토일'[t.weekday()]}) {t:%H:%M}")
        view = view.drop(columns=["_impact", "_key"]).reset_index(drop=True)

        def _actual_style(df: pd.DataFrame) -> pd.DataFrame:
            # 실제가 예상보다 높으면 빨강, 낮으면 파랑 (좋고 나쁨 판단 아님)
            styles = pd.DataFrame("", index=df.index, columns=df.columns)
            for i in df.index:
                a, f = parse_value(df.at[i, "실제"]), parse_value(df.at[i, "예상"])
                if a is not None:
                    color = UP_COLOR if f is not None and a > f else DOWN_COLOR if f is not None and a < f else "inherit"
                    styles.at[i, "실제"] = f"color: {color}; font-weight: 600"
            return styles

        st.dataframe(
            view.style.apply(_actual_style, axis=None),
            hide_index=True,
            width="stretch",
            height=38 + 35 * min(len(view), 14),  # 줄 수에 맞춤 (14줄 넘으면 스크롤)
            column_config={
                "": st.column_config.TextColumn(width=28, help="✅ 발표 완료"),
                "일시(KST)": st.column_config.TextColumn(width=108),
                "지표": st.column_config.TextColumn(width=210, help="국기 없음 = 미국 · 🇰🇷 한국 · 그 밖 나라는 중앙은행 금리 결정만"),
                "중요도": st.column_config.TextColumn("", width=30, help="🔴 높음 · 🟠 중간 · 🟡 낮음 · ⚪ 휴일"),
                "실제": st.column_config.TextColumn(width=58, help="발표 결과 (BLS 지표는 BLS 직접, 그 외 Nasdaq 캘린더). 예상보다 높으면 빨강, 낮으면 파랑"),
                "예상": st.column_config.TextColumn(width=52),
                "이전": st.column_config.TextColumn(width=52),
            },
        )
        fetched = ff_fetched_at()
        st.caption(
            f"일정 수신 {fetched:%m/%d %H:%M} · 출처·갱신은 맨 위 ⓘ 읽는 법" if fetched else "출처: ForexFactory"
        )


# ── 미국 경제지표 ────────────────────────────────────
cal_col, recent_col = st.columns([5, 6], gap="large")

with cal_col:
    st.subheader("🗓️ 이번 주 주요 경제지표 일정")
    impacts = st.pills(
        "중요도", ["High", "Medium", "Low"], default=["High", "Medium"],
        selection_mode="multi", format_func={"High": "🔴 높음", "Medium": "🟠 중간", "Low": "🟡 낮음"}.get,
        label_visibility="collapsed",
    )
    _week_calendar(impacts)
    # 국내 주요 일정 (금통위·수출입동향)
    from data.kr_calendar import bok_meetings, upcoming as kr_upcoming
    _today = datetime.now().date()
    _kr = kr_upcoming(_today, bok_meetings(_today.year))
    if _kr:
        def _dday(d):
            n = (d - _today).days
            return "**오늘**" if n == 0 else f"D-{n}"
        st.markdown("**🇰🇷 국내 주요 일정** · " + " · ".join(
            f"{e['날짜']:%m/%d}({'월화수목금토일'[e['날짜'].weekday()]}) {e['일정']} {_dday(e['날짜'])}" for e in _kr[:4]),
            help="금통위: 한국은행 공식 일정 · 수출입동향: 통상 매월 1일 09:00 (산업통상자원부)")
    # 미국 주식 옵션 만기 (셋째 금요일 · 분기월 쿼드러플 위칭)
    from ui import expiry_line
    st.markdown("**🇺🇸 미국 옵션 만기** · " + expiry_line(_today, markets=("미국",), n=2),
                help="매월 셋째 금요일 (휴장이면 전날) · 3·6·9·12월은 주가지수 선물·옵션, 개별 주식 선물·옵션이 함께 만기되는 "
                     "쿼드러플 위칭 — 만기 전후 거래량·변동성이 커지기 쉬움. 규칙 계산")

@st.fragment(run_every="60s")  # 발표 30분 뒤 올라오는 해석을 새로고침 없이 반영 (파일 읽기만)
def _release_insights() -> None:
    from data.release_insight import load as load_insights
    render_release_insights(load_insights(), previous=3)


@st.fragment(run_every="60s")  # 1분마다: 발표 시간대엔 2분 캐시라 ⚡속보가 바로 반영, 그 밖엔 캐시 그대로
def _recent_board() -> None:
    with st.spinner("FRED 지표 불러오는 중..."):
        try:
            recent = get_recent_indicators(refresh_bucket())
        except Exception as e:
            st.warning(f"FRED 지표를 불러오지 못했습니다: {str(e)[:80]}")
            return
    recent = recent.sort_values("발표", ascending=False, na_position="last")  # 최근 발표순
    release_board(recent, dense=True)


with cal_col:  # 🧠 발표 해석은 일정 아래(왼쪽)에 — 오른쪽 발표 표만 길어 왼쪽에 큰 빈칸이 생기던 것 (2026-12-14)
    st.markdown("")
    _release_insights()

with recent_col:
    st.subheader("📊 최근 발표된 주요 지표")
    _recent_board()

st.divider()

# ── 오늘의 이슈 (뉴스 헤드라인 → AI 이슈 묶음, 08:30·12:00·16:00·22:00) ──────
st.subheader("🗞️ 오늘의 이슈")
news_sum = load_news_summary()
if news_sum and news_sum.get("issues"):
    made = pd.Timestamp(news_sum["generated_at"])
    st.caption(f"{made:%m/%d %H:%M} 기준 · 최근 {news_sum['window_hours']}시간 기사 {news_sum['article_count']}건 · AI 요약")
    if (pd.Timestamp.now() - made).total_seconds() > 15 * 3600:
        st.warning("이슈 요약이 오래됐습니다. 맥이 꺼져 있었거나 요약 실행이 실패했을 수 있습니다 (데이터 상태 화면 참고).")
    render_issues(news_sum)
else:  # 요약이 아직 없으면 최신 헤드라인 목록으로 대신
    news = get_news()
    kr_col, gl_col = st.columns(2, gap="large")
    for col, cat, label in ((kr_col, "국내", "🇰🇷 국내"), (gl_col, "해외", "🌎 해외")):
        with col:
            st.markdown(f"**{label}**")
            render_news(news[news["category"] == cat].head(8) if not news.empty else news, show_summary=False)
st.page_link("views/news.py", label="뉴스 전체 보기 →")

# ── 리서치 코멘트 요약 (채권·매크로 텔레그램 6개 채널 → AI 요약, 하루 2회) ──────
with st.expander("📮 리서치 코멘트 요약", expanded=True):
    summary = load_summary()
    if summary is None:
        st.info("아직 요약이 없습니다. 하루 2회(08:30·16:00) 자동으로 만들어집니다.")
    else:
        made = pd.Timestamp(summary["generated_at"])
        age_h = (pd.Timestamp.now() - made).total_seconds() / 3600
        channels = " · ".join(f"{k} {v}" for k, v in summary.get("channels", {}).items())
        st.caption(f"{made:%m/%d %H:%M} 기준 · 최근 {summary.get('window_hours', 24)}시간 글 "
                   f"{summary.get('post_count', 0)}개 ({channels}) · AI 요약")
        if age_h > 15:
            st.warning(f"요약이 {age_h:.0f}시간 전 것입니다. 맥이 꺼져 있었거나 요약 실행이 실패했을 수 있습니다 (데이터 상태 화면 참고).")
        render_summary(summary)
    with st.popover("원문 최근 글 보기"):
        with st.spinner("불러오는 중..."):
            posts = recent_posts(24)
        if posts:
            render_post_list(posts)
        else:
            st.caption("최근 24시간 동안 글이 없거나 불러오지 못했습니다.")

# ── 바이사이드 관점 (개인 공부용 채널 → '무엇이 반영됐고 무엇을 볼 것인가', 로컬 전용) ──────
if not config.PUBLIC_MODE:
    with st.expander("🧭 바이사이드 관점", expanded=True):
        views = load_summary(config.BUYSIDE_SUMMARY_FILE)
        if views is None:
            st.info("아직 정리된 관점이 없습니다. 하루 2회(08:30·16:00) 자동으로 만들어집니다.")
        else:
            made = pd.Timestamp(views["generated_at"])
            channels = " · ".join(f"{k} {v}" for k, v in views.get("channels", {}).items())
            st.caption(f"{made:%m/%d %H:%M} 기준 · 최근 {views.get('window_hours', 24)}시간 글 "
                       f"{views.get('post_count', 0)}개 ({channels}) · AI 정리")
            if (pd.Timestamp.now() - made).total_seconds() > 15 * 3600:
                st.warning("관점 정리가 오래됐습니다. 맥이 꺼져 있었거나 요약 실행이 실패했을 수 있습니다.")
            render_views(views)
        with st.popover("원문 최근 글 보기"):
            with st.spinner("불러오는 중..."):
                bs_posts = recent_posts(24, config.BUYSIDE_CHANNELS)
            if bs_posts:
                render_post_list(bs_posts)
            else:
                st.caption("최근 24시간 동안 글이 없거나 불러오지 못했습니다.")
