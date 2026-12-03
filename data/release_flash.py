"""⚡ 발표 속보: 중요 지표 실제치가 나오면 AI 없이 숫자만 바로 텔레그램(개인 + 내 채널)으로 보낸다.

- 대상: 🧠 발표 해석과 같은 중요 지표(data/release_insight.TRIGGERS) — CPI·PCE·고용·실업률·GDP·소매판매·PPI·JOLTS·ISM
  + 시간당 임금(전월비·전년비) · ADP 민간 고용 · S&P 서비스업 PMI
- 실제치: Nasdaq 캘린더 + 원 발표처 직접(BLS·BEA·Census·ISM·ADP, data/consensus.fetch_day)
- 같은 행은 한 번만 (.cache/release_flash_state.json). 같은 시각 지표가 따로 나오면(ISM만 늦게 등) 나온 것부터 보냄
- 발표 후 STALE(60분)이 지난 행은 보내지 않음 (맥이 잠들었다 깬 뒤 옛 속보가 몰려가지 않게)
- 30분 뒤 🧠 발표 해석은 그대로 따로 나감
실행: flash.py (launchd 1분 간격, 발표 시간대에만 실제 점검)
"""
import html
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import config

NY = ZoneInfo("America/New_York")
KST = ZoneInfo("Asia/Seoul")
STATE = config.CACHE_DIR / "release_flash_state.json"
STALE = timedelta(minutes=60)
NAME_KO = {
    "cpi": "CPI", "core cpi": "근원 CPI", "pce price index": "PCE 물가", "core pce price index": "근원 PCE 물가",
    "nonfarm payrolls": "비농업 고용", "unemployment rate": "실업률", "gdp": "GDP", "retail sales": "소매판매",
    "ppi": "PPI", "core ppi": "근원 PPI", "jolts job openings": "JOLTS 구인건수",
    "ism manufacturing pmi": "ISM 제조업 PMI", "ism non-manufacturing pmi": "ISM 서비스업 PMI",
    "ism services pmi": "ISM 서비스업 PMI",
    "average hourly earnings": "시간당 임금 (전월비)", "average hourly earnings (yoy)": "시간당 임금 (전년비)",
    "adp nonfarm employment change": "ADP 민간 고용", "s&p global services pmi": "S&P 서비스업 PMI",
}
# 🧠 해석 대상(TRIGGERS) 외에 속보에만 더하는 지표: 고용 보고서의 임금, ADP 민간 고용(08:15 ET), S&P 서비스업 PMI(09:45 ET)
EXTRA = {"average hourly earnings", "average hourly earnings (yoy)", "adp nonfarm employment change",
         "s&p global services pmi"}
# 전월비·전년비가 같은 이름으로 두 줄 오는 지표 → 이전치 절댓값이 작은 쪽이 전월비
DUAL = {"cpi", "core cpi", "ppi", "core ppi", "pce price index", "core pce price index", "retail sales"}


def in_window(now: datetime) -> bool:
    """미 동부 평일 08:10~12:30 (ADP 8:15 · 8:30 · S&P PMI 9:45 · 10:00 발표 + 늦게 올라오는 값 여유)."""
    t = now.astimezone(NY)
    return t.weekday() < 5 and "08:10" <= f"{t:%H:%M}" < "12:30"


def _blank(v) -> bool:
    return (v or "").replace("&nbsp;", "").strip() == ""


def _labels(group: list[dict]) -> dict[int, str]:
    """행 id → 표시 이름 (전월비/전년비 구분 포함)."""
    from data.consensus import parse_value
    out, by_name = {}, {}
    for r in group:
        by_name.setdefault(r["eventName"].strip().lower(), []).append(r)
    for name, rs in by_name.items():
        ko = NAME_KO.get(name, rs[0]["eventName"].strip())
        if name in DUAL and len(rs) == 2:
            rs = sorted(rs, key=lambda r: abs(parse_value(r.get("previous")) or 0))
            out[id(rs[0])], out[id(rs[1])] = f"{ko} (전월비)", f"{ko} (전년비)"
        else:
            for r in rs:
                out[id(r)] = ko
    return out


def line(label: str, r: dict) -> str:
    from data.consensus import parse_value
    a, c = parse_value(r.get("actual")), parse_value(r.get("consensus"))
    cons, prev = (r.get("consensus") or "").strip(), (r.get("previous") or "").replace("&nbsp;", "").strip()
    meta = " · ".join(x for x in (f"예상 {cons}" if cons else "", f"이전 {prev}" if prev else "") if x)
    verdict = "" if a is None or c is None else " ▲상회" if a > c + 1e-9 else " ▼하회" if a < c - 1e-9 else " = 부합"
    src = f" [{r['source']}]" if r.get("source") else ""
    return f"• {label} {r['actual'].strip()}" + (f" ({meta})" if meta else "") + verdict + src


def check(now: datetime | None = None, send=None, channel=None, url: str = "", log=None) -> list[str]:
    """새로 나온 중요 지표 속보를 보내고 보낸 메시지 목록을 돌려준다."""
    from data.consensus import fetch_day
    from data.release_insight import TRIGGERS
    now = (now or datetime.now(NY)).astimezone(NY)
    try:
        sent = set(json.loads(STATE.read_text()))
    except Exception:
        sent = set()
    rows = fetch_day(now.date())
    by_time: dict[str, list[dict]] = {}
    for r in rows:
        gmt = (r.get("gmt") or "").strip()
        if ":" in gmt and r["eventName"].strip().lower() in TRIGGERS | EXTRA:
            by_time.setdefault(gmt, []).append(r)
    msgs, new = [], []
    for gmt, group in sorted(by_time.items()):
        h, m = map(int, gmt.split(":"))
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if not (t <= now <= t + STALE):
            continue
        order = list(NAME_KO)  # 표시 순서: 헤드라인 지표 먼저 (Nasdaq은 알파벳순)
        group = sorted(group, key=lambda r: order.index(r["eventName"].strip().lower())
                       if r["eventName"].strip().lower() in order else len(order))
        labels = _labels(group)
        lines = []
        for r in group:
            key = f"{t:%Y-%m-%d %H:%M}|{labels[id(r)]}"
            if _blank(r.get("actual")) or key in sent:
                continue
            lines.append(line(labels[id(r)], r))
            new.append(key)
        if lines:
            msgs.append(f"<b>⚡ 발표 속보 · {t.astimezone(KST):%m/%d %H:%M} KST</b>\n"  # 첫 줄 굵게 (HTML)
                        + "\n".join(html.escape(x) for x in lines))
    if not msgs:
        return []
    body = "\n\n".join(msgs)
    if send:
        send(body + (f"\n\n📊 {html.escape(url)}" if url else ""))
    if channel:
        channel(body)
    STATE.write_text(json.dumps(sorted(sent | set(new))[-300:], ensure_ascii=False))
    if log:
        log.info(f"발표 속보 {len(new)}건: {', '.join(new)}")
    return msgs
