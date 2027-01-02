"""🗓️ 이번 주 일정 — 매주 일요일 20:00 KST 텔레그램 (alerts.py가 10분마다 check() 호출, 주 1회).

- 미국 경제지표: ForexFactory 이번 주 일정(data/econ_calendar.py) 중 USD · 중요도 높음🔴·중간🟠, 미 동부 월~금
  · ForexFactory가 아직 새 주로 안 넘어왔으면(다음 월요일 일정이 없음) Nasdaq 일정(data/consensus.fetch_day)으로 대신
    — 중요도가 없어 속보 대상 지표(release_flash.NAME_KO)만
  · ForexFactory의 연준 인사 발언·국채 입찰 줄은 빼고 아래 공식 출처로 (재무장관·대통령 발언은 남김)
- 🗣️ 연준 인사 발언: 연준 공식 일정 (fed_comms.upcoming_events)
- 🏦 국채 입찰: 재무부 예정 입찰 (bonds.auctions, Note·Bond만) — 마감 13:00 ET
- 🌐 해외 중앙은행: ECB·BOE·BOJ 금리 결정 (회의일은 data/cb_flash.meeting_days, 예상·이전은 Nasdaq)
- 🇰🇷 국내: 금통위·수출입동향 (kr_calendar.upcoming) + Nasdaq 한국 지표 중 높음·중간 (world_calendar.kr_nasdaq_rows)
  · 같은 날 Nasdaq에 수출 항목이 있으면 수출입동향 줄은 뺌
- 👀 다음 주: 주요 지표 이름만 한 줄 (Nasdaq 일정 + 발표 기관 공식 일정 data/release_schedule — ForexFactory엔 다음 주 일정이 없음)
- ForexFactory 새 주 전환 시각 관찰: 주말(토·일 KST)마다 일정의 첫 날짜가 바뀐 시각을 .cache/ff_rollover.json에 기록
"""
import html
import json
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd

import config

KST, NY = ZoneInfo("Asia/Seoul"), ZoneInfo("America/New_York")
STATE = config.CACHE_DIR / "week_ahead_state.json"
ROLLOVER = config.CACHE_DIR / "ff_rollover.json"
SEND_AT = (6, time(20, 0))       # 일요일(weekday 6) 20:00 KST
GIVE_UP = timedelta(hours=24)    # 맥이 잠들어 있었으면 월요일 20:00까지는 따라잡아 보냄
IMPACTS = {"High": "🔴", "Medium": "🟠"}
WD = "월화수목금토일"
PEOPLE_KO = {"Bessent": "베센트", "Trump": "트럼프", "Vance": "밴스", "Lutnick": "러트닉", "Greer": "그리어"}


def target_week(now: datetime) -> tuple[date, date]:
    """보낼 주의 월요일·금요일 (미 동부 날짜). 일요일 KST 저녁 → 다음 날 월요일부터."""
    d = now.astimezone(KST).date()
    mon = d + timedelta(days=(7 - d.weekday()) % 7 or 7) if d.weekday() >= 5 else d - timedelta(days=d.weekday())
    return mon, mon + timedelta(days=4)


def _kst(t: datetime) -> datetime:
    return t.astimezone(KST).replace(tzinfo=None)


def ff_rows(events: list[dict], mon: date, fri: date) -> list[dict] | None:
    """ForexFactory → [{t(KST), name, mark, cons, prev}]. 그 주 월요일 일정이 없으면(아직 지난주) None."""
    from data.econ_calendar import title_ko
    usd = [e for e in events if e.get("country") == "USD"]
    days = {pd.Timestamp(e["date"]).tz_convert(NY).date() for e in usd}
    if not any(mon <= d <= fri for d in days):
        return None
    out = []
    for e in usd:
        t = pd.Timestamp(e["date"]).tz_convert(NY)
        title = e.get("title", "")
        if not (mon <= t.date() <= fri) or e.get("impact") not in IMPACTS:
            continue
        if title.startswith("FOMC Member") or title.startswith("Fed Chair") or "Auction" in title:
            continue  # 연준 공식 일정·재무부 입찰로 따로
        name = title_ko(title)
        for en, ko in PEOPLE_KO.items():
            name = name.replace(en, ko)
        out.append({"t": _kst(t.to_pydatetime()), "name": name, "mark": IMPACTS[e["impact"]],
                    "cons": (e.get("forecast") or "").strip(), "prev": (e.get("previous") or "").strip()})
    return out


def nasdaq_rows(mon: date, fri: date, fetch=None) -> list[dict]:
    """대체: Nasdaq 일정 중 속보 대상 지표만 (중요도 표시 없음)."""
    from data.consensus import fetch_day
    from data.release_flash import NAME_KO, _labels
    fetch = fetch or fetch_day
    out = []
    for k in range(5):
        d = mon + timedelta(days=k)
        try:
            rows = [r for r in fetch(d) if r["eventName"].strip().lower() in NAME_KO and ":" in (r.get("gmt") or "")]
        except Exception:
            continue
        labels = _labels(rows)
        for r in rows:
            h, m = map(int, r["gmt"].strip().split(":"))
            out.append({"t": _kst(datetime(d.year, d.month, d.day, h, m, tzinfo=NY)), "name": labels[id(r)], "mark": "",
                        "cons": (r.get("consensus") or "").strip(),
                        "prev": (r.get("previous") or "").replace("&nbsp;", "").strip()})
    return out


def fed_rows(mon: date, fri: date, events: list[dict]) -> list[dict]:
    from data.fed_comms import NAME_KO
    out = []
    for e in events:
        if not (mon <= e["date"] <= fri):
            continue
        surname = e["speaker"].split()[-1] if e["speaker"] else ""
        who = NAME_KO.get(surname) or e["speaker"]
        kind = "증언" if "Testimony" in e["kind"] else "발언"
        out.append({"t": e["time"] or datetime.combine(e["date"], time(0)), "name": f"{who} {kind}",
                    "topic": e.get("topic", ""), "timed": e["time"] is not None})
    return out


def auction_rows(mon: date, fri: date, df: pd.DataFrame) -> list[dict]:
    out = []
    for _, r in df[df["낙찰금리(%)"].isna()].iterrows():
        d = r["입찰일"].date()
        if mon <= d <= fri:
            amt = f" ${r['발행액($bn)']:.0f}bn" if pd.notna(r["발행액($bn)"]) else ""
            reopen = " (재발행)" if r["재개행"] else ""
            out.append({"t": _kst(datetime(d.year, d.month, d.day, 13, 0, tzinfo=NY)),
                        "name": f"{r['만기'].replace('-Year', '년물')} 입찰{reopen}{amt}"})
    return out


# 해외 중앙은행 결정 시각 (현지) — BOJ는 회의가 끝나는 대로라 시각 없음
CB_ROWS = [("BOE", "Europe/London", time(12, 0), "BOE 기준금리"), ("ECB", "Europe/Berlin", time(14, 15), "ECB 예금금리"),
           ("BOJ", "Asia/Tokyo", None, "BOJ 정책금리")]


def cb_rows(mon: date, fri: date, days: dict[str, set[date]], nasdaq=None) -> list[dict]:
    """ECB·BOE·BOJ 결정 [{t(KST), name, timed, cons, prev}] — 한국 날짜 월~토 (금요일 밤 미국 시각 일정까지)."""
    out = []
    for bank, tz, at, name in CB_ROWS:
        for d in days.get(bank, ()):
            t = datetime.combine(d, at or time(12, 0), ZoneInfo(tz)).astimezone(KST).replace(tzinfo=None)
            if not (mon <= t.date() <= fri + timedelta(days=1)):
                continue
            nas = {}
            if nasdaq:
                try:
                    nas = nasdaq(bank, d) or {}
                except Exception:
                    nas = {}
            fmt = lambda v: f"{v:.2f}%" if v is not None else ""
            out.append({"t": t, "name": name, "timed": at is not None,
                        "cons": fmt(nas.get("consensus")), "prev": fmt(nas.get("previous"))})
    return sorted(out, key=lambda x: x["t"])


def kr_rows(mon: date, fri: date, events: list[dict]) -> list[dict]:
    end = fri + timedelta(days=1)  # 국내는 한국 날짜 월~토 (토요일 1일 수출입동향 포함)
    return [{"d": e["날짜"], "name": e["일정"], "note": e["비고"]} for e in events if mon <= e["날짜"] <= end]


def kr_data_rows(mon: date, fri: date, rows: list[dict]) -> list[dict]:
    """world_calendar.kr_nasdaq_rows → [{t(KST), name, cons, prev}] — 한국 날짜 월~토, 중요도 높음·중간."""
    out = []
    for r in rows:
        t = r["일시(KST)"]
        t = (t.tz_convert(KST) if getattr(t, "tzinfo", None) else t).to_pydatetime().replace(tzinfo=None)
        if mon <= t.date() <= fri + timedelta(days=1) and r["_impact"] in IMPACTS:
            out.append({"t": t, "name": r["지표"], "cons": r.get("예상") or "", "prev": r.get("이전") or ""})
    return sorted(out, key=lambda x: x["t"])


SHORT = {"cpi": "CPI", "core cpi": "CPI", "ppi": "PPI", "core ppi": "PPI", "pce price index": "PCE",
         "core pce price index": "PCE", "nonfarm payrolls": "고용보고서", "unemployment rate": "고용보고서",
         "gdp": "GDP", "retail sales": "소매판매", "jolts job openings": "JOLTS", "ism manufacturing pmi": "ISM 제조업",
         "ism non-manufacturing pmi": "ISM 서비스업", "ism services pmi": "ISM 서비스업",
         "adp nonfarm employment change": "ADP", "michigan consumer sentiment": "미시간대",
         "fed interest rate decision": "FOMC"}


def next_week_line(mon: date, fetch=None, bok: list[date] = (), cb: dict[str, set[date]] | None = None,
                   official=None) -> str | None:
    """다음 주 주요 지표 한 줄: '12/22(화) GDP·PCE · 12/24(목) 고용보고서' (발표 시각 KST 날짜 기준).
    Nasdaq 일정 + 발표 기관 공식 일정(release_schedule — Nasdaq 차단 중에도 CPI·PPI·고용·PCE·GDP·소매판매는 나옴)."""
    from data.consensus import fetch_day
    from data.release_schedule import events
    fetch = fetch or fetch_day
    official = official or events
    by_day: dict[date, list[str]] = {}
    for k in range(5):
        d = mon + timedelta(days=k)
        try:
            rows = fetch(d)
        except Exception:
            continue
        for r in rows:
            name, gmt = r["eventName"].strip().lower(), (r.get("gmt") or "").strip()
            if name in SHORT and ":" in gmt:
                h, m = map(int, gmt.split(":"))
                kd = _kst(datetime(d.year, d.month, d.day, h, m, tzinfo=NY)).date()
                if SHORT[name] not in by_day.setdefault(kd, []):
                    by_day[kd].append(SHORT[name])
    try:
        for e in official(mon, mon + timedelta(days=4)):
            h, m = map(int, e["et"].split(":"))
            kd = _kst(datetime(e["date"].year, e["date"].month, e["date"].day, h, m, tzinfo=NY)).date()
            if e["short"] not in by_day.setdefault(kd, []):
                by_day[kd].append(e["short"])
    except Exception:
        pass
    for d in bok:
        if mon <= d <= mon + timedelta(days=5):
            by_day.setdefault(d, []).append("금통위")
    for x in cb_rows(mon, mon + timedelta(days=4), cb or {}):
        by_day.setdefault(x["t"].date(), []).append(x["name"].split()[0])
    if not by_day:
        return None
    return " · ".join(f"{_day_head(d)} {'·'.join(v)}" for d, v in sorted(by_day.items()))


def _day_head(d: date) -> str:
    return f"{d:%m/%d}({WD[d.weekday()]})"


def build(mon: date, fri: date, econ: list[dict], fed: list[dict], auctions: list[dict], kr: list[dict],
          fallback: bool = False, next_week: str | None = None, cb: list[dict] = (), krd: list[dict] = ()) -> str:
    lines = [f"<b>🗓️ 이번 주 일정 · {mon:%m/%d}~{fri:%m/%d}</b>",
             "한국시간 · (예상 / 이전)"]  # 중요도(높음·중간)는 거르는 데만 쓰고 표시는 안 함
    if econ:
        lines += ["", "📊 미국 경제지표"]
        for d in sorted({x["t"].date() for x in econ}):
            lines.append(_day_head(d))
            for x in sorted((x for x in econ if x["t"].date() == d),
                            key=lambda x: (x["t"], not x["name"].startswith("기준금리"), x["name"])):
                vals = " / ".join(v or "-" for v in (x["cons"], x["prev"]))
                vals = f" ({vals})" if (x["cons"] or x["prev"]) else ""
                lines.append(f" {x['t']:%H:%M} {x['name']}{vals}")
    else:
        lines += ["", "📊 미국 경제지표: 일정 없음"]
    if fed:
        lines += ["", "🗣️ 연준 인사"]
        for x in sorted(fed, key=lambda x: x["t"]):
            when = f"{_day_head(x['t'].date())} {x['t']:%H:%M}" if x["timed"] else f"{_day_head(x['t'].date())} (시각 미정)"
            lines.append(f" {when} {x['name']}" + (f" · {x['topic'][:40]}{'…' if len(x['topic']) > 40 else ''}" if x["topic"] else ""))
    if auctions:
        lines += ["", "🏦 미 국채 입찰 (마감)"]
        lines += [f" {_day_head(x['t'].date())} {x['t']:%H:%M} {x['name']}" for x in sorted(auctions, key=lambda x: x["t"])]
    if cb:
        lines += ["", "🌐 해외 중앙은행"]
        for x in cb:
            when = f"{x['t']:%H:%M}" if x["timed"] else "낮 (시각 미정)"
            vals = f" ({x['cons'] or '-'} / {x['prev'] or '-'})" if (x["cons"] or x["prev"]) else ""
            lines.append(f" {_day_head(x['t'].date())} {when} {x['name']}{vals}")
    if kr or krd:
        lines += ["", "🇰🇷 국내"]
        items = [(datetime.combine(x["d"], time(0)), f" {_day_head(x['d'])} {x['name']} · {x['note']}") for x in kr]
        for x in krd:
            vals = f" ({x['cons'] or '-'} / {x['prev'] or '-'})" if (x["cons"] or x["prev"]) else ""
            items.append((x["t"], f" {_day_head(x['t'].date())} {x['t']:%H:%M} {x['name']}{vals}"))
        lines += [line for _, line in sorted(items, key=lambda i: i[0])]
    if next_week:
        lines += ["", f"👀 다음 주: {next_week}"]
    first, rest = lines[0], "\n".join(lines[1:])
    return first + "\n" + html.escape(rest)


def compose(now: datetime) -> tuple[str, dict]:
    """메시지와 출처 메타 {"source": "ForexFactory"|"Nasdaq", ...}."""
    mon, fri = target_week(now)
    from data.econ_calendar import _load_ff_events
    try:
        econ = ff_rows(_load_ff_events(), mon, fri)
    except Exception:
        econ = None
    meta = {"source": "ForexFactory" if econ is not None else "Nasdaq", "week": mon.isoformat()}
    if econ is None:
        econ = nasdaq_rows(mon, fri)
    try:
        from data.fed_comms import upcoming_events
        fed = fed_rows(mon, fri, upcoming_events(days=14, today=mon - timedelta(days=1)))
    except Exception:
        fed = []
    try:
        from data.bonds import auctions
        auc = auction_rows(mon, fri, auctions(1))
    except Exception:
        auc = []
    try:
        from data.kr_calendar import bok_meetings, upcoming
        kr = kr_rows(mon, fri, upcoming(mon, bok_meetings(mon.year), days=7))
    except Exception:
        kr = []
    try:
        from data.world_calendar import kr_nasdaq_rows
        krd = kr_data_rows(mon, fri, kr_nasdaq_rows(mon))
    except Exception:
        krd = []
    export_days = {x["t"].date() for x in krd if x["name"].startswith("수출")}
    kr = [x for x in kr if not (x["name"].startswith("수출입동향") and x["d"] in export_days)]
    try:
        from data import cb_flash
        days = cb_flash.meeting_days()
        cb = cb_rows(mon, fri, days, nasdaq=lambda b, d: cb_flash.nasdaq_row(b, d, now))
    except Exception:
        days, cb = {}, []
    try:
        from data.kr_calendar import bok_meetings
        nxt = next_week_line(mon + timedelta(days=7), bok=bok_meetings(mon.year), cb=days)
    except Exception:
        nxt = None
    return build(mon, fri, econ, fed, auc, kr, fallback=meta["source"] == "Nasdaq", next_week=nxt, cb=cb, krd=krd), meta


def watch_rollover(now: datetime | None = None) -> None:
    """주말마다 ForexFactory 일정의 첫 날짜가 바뀐 시각(KST)을 기록 → 새 주 전환 시각 파악용."""
    now = (now or datetime.now(KST)).astimezone(KST)
    if now.weekday() < 5:
        return
    from data.econ_calendar import _load_ff_events  # 1시간 파일 캐시 → 실제 요청은 시간당 최대 1번
    first = min(e["date"] for e in _load_ff_events())[:10]
    try:
        log = json.loads(ROLLOVER.read_text())
    except Exception:
        log = {}
    if first not in log:
        log[first] = f"{now:%Y-%m-%d %H:%M} KST 처음 확인 (그 전 확인: {log.get('_last_check', '없음')})"
    log["_last_check"] = f"{now:%Y-%m-%d %H:%M}"
    ROLLOVER.write_text(json.dumps(log, ensure_ascii=False, indent=1))


def check(send=None, channel=None, log=None, now: datetime | None = None) -> str | None:
    now = (now or datetime.now(KST)).astimezone(KST)
    try:
        watch_rollover(now)
    except Exception:
        pass
    sun = now.date() - timedelta(days=(now.weekday() - 6) % 7)  # 가장 최근 일요일(오늘 포함)
    due = datetime.combine(sun, SEND_AT[1], tzinfo=KST)
    if not (due <= now <= due + GIVE_UP):
        return None
    mon, _ = target_week(due)
    try:
        state = json.loads(STATE.read_text())
    except Exception:
        state = {}
    if state.get("sent") == mon.isoformat():
        return None
    text, meta = compose(due)
    if send:
        send(text)
    if channel:
        channel(text)
    STATE.write_text(json.dumps({"sent": mon.isoformat(), **meta, "at": f"{now:%Y-%m-%d %H:%M}"}, ensure_ascii=False))
    if log:
        log.info(f"[주간 일정] {mon} 주 전송 · 출처 {meta['source']}")
    return text
