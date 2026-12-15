"""🏦 통화정책 결정 속보: 연준·ECB·BOE·BOJ·한은 금리 결정을 원 발표처에서 직접 받아 바로 텔레그램(개인 + 내 채널)으로 보낸다.

- 연준: FOMC 성명서 (14:00 ET) — data/fed_comms.statement, 목표 범위는 data/fed_rate.target_range
  표결 'by a 10–2 vote' + 반대 문단 "Voting against … were Lisa D. Cook and Beth M. Hammack, who preferred to raise … by 1/4 percentage point"

- ECB: 보도자료 'Monetary policy decisions' (14:15 프랑크푸르트) — RSS·결정 목록에서 ecb.mpYYMMDD 주소를 찾아 읽음
  "The interest rates on the deposit facility, the main refinancing operations and the marginal lending facility
   will remain unchanged at 2.50%, 2.65% and 2.90% respectively." / "... will be increased to 2.25%, 2.40% and 2.65% ..."
- BOE: 통화정책 요약 페이지 bankofengland.co.uk/monetary-policy-summary-and-minutes/YYYY/<month>-YYYY (12:00 런던)
  발표 전엔 같은 주소에 '(to be published at 12pm)' 자리 페이지가 있음. 발표 후 제목 "Bank rate maintained at 3.75% - …"
  · "Bank rate increased to 4% - …" + 본문 "Published on 05 November 2026" "voted by a majority of 8–1" (2026-09·11월로 확인)
- BOJ: 발표문 PDF boj.or.jp/en/mopo/mpmdeci/mpr_YYYY/kYYMMDDa.pdf (회의가 끝나는 대로, 보통 11:30~13:30 도쿄)
  "The Bank will encourage the uncollateralized overnight call rate to remain at around 1.25 percent."
  표결 "decided, by a 7-2 majority vote," 또는 "(an 8-1 majority vote)" · 반대 "Voting against the action: TAKATA Hajime."
  (2026-09·10월 발표문으로 확인)
  PDF 글자는 macOS PDFKit(scripts/pdf_text.swift)로 읽음 (2026-10·09월 발표문으로 확인)
- 한은: 보도자료 '통화정책방향(YYYY.M.D)' (10:00 무렵 서울)
  "한국은행 기준금리를 현재의 3.00% 수준에서 3.25%로 상향 조정하여 …" / "현재의 3.00% 수준에서 유지하여 …"
- 예상·이전은 Nasdaq 일정에서 (늦거나 비어도 속보는 그대로 나감). 이전이 없으면 지난번 보낸 결정값(state['last'])과 비교
- 회의일: data/central_banks(ECB·BOE·BOJ)·data/kr_calendar(한은)·data/macro_regime(FOMC)가 디스크에 저장해 둔 일정
- 제목 시각 = 정해진 발표 시각 (늦게 받으면 '(+N분)'), BOJ처럼 발표 시각이 없으면 받은 시각
- 결정일 각 지역 시각 창(WINDOWS) 안에서만 1분마다 조회 (flash.py). 한 번 보낸 결정은 다시 안 보냄
  받은 시각(got_at)을 .cache/cb_flash_state.json에 기록 → 발표 후 몇 분 만에 받았는지 확인용
"""
import html
import json
import re
import subprocess
import tempfile
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

KST = ZoneInfo("Asia/Seoul")
NY = ZoneInfo("America/New_York")
STATE = config.CACHE_DIR / "cb_flash_state.json"
NASDAQ_DIR = config.CACHE_DIR / "nasdaq_cb"
SWIFT = config.BASE_DIR / "scripts" / "pdf_text.swift"
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}

# 은행 → (시간대, 조회 시작, 끝, 짧은 이름, 기준 발표 시각(제목·지연 기록용, 없으면 None))
WINDOWS = {
    "FOMC": ("America/New_York", "13:59", "15:30", "연준", "14:00"),
    "ECB": ("Europe/Berlin", "14:14", "15:45", "ECB", "14:15"),
    "BOE": ("Europe/London", "11:59", "13:30", "BOE", "12:00"),
    "BOJ": ("Asia/Tokyo", "11:00", "16:00", "BOJ", None),
    "BOK": ("Asia/Seoul", "09:50", "11:30", "한은", "10:00"),
}
LABEL = {"FOMC": "연준(FOMC) 기준금리", "ECB": "유럽중앙은행(ECB) 예금금리", "BOE": "영란은행(BOE) 기준금리",
         "BOJ": "일본은행(BOJ) 정책금리", "BOK": "한국은행 기준금리"}
LATE = timedelta(minutes=3)  # 정해진 발표 시각보다 이만큼 늦게 받으면 제목에 '(+N분)'


# ── 회의일 ───────────────────────────────────────────
def meeting_days() -> dict[str, set[date]]:
    """{'FOMC'·'ECB'·'BOE'·'BOJ'·'BOK': {결정일(현지)}} — 각 모듈이 디스크에 저장한 일정 (네트워크 없음)."""
    out = {"FOMC": set(), "ECB": set(), "BOE": set(), "BOJ": set(), "BOK": set()}
    try:
        out["FOMC"] = {date.fromisoformat(d) for d in json.loads((config.CACHE_DIR / "fomc_meetings.json").read_text())}
    except Exception:
        pass
    try:
        saved = json.loads((config.CACHE_DIR / "cb_meetings.json").read_text())
        for k in ("ECB", "BOE", "BOJ"):
            out[k] = {date.fromisoformat(d) for d in saved.get(k, [])}
    except Exception:
        pass
    try:
        out["BOK"] = {date.fromisoformat(d) for d in json.loads((config.CACHE_DIR / "bok_meetings.json").read_text())}
    except Exception:
        pass
    return out


def due(now: datetime, days: dict[str, set[date]] | None = None) -> list[tuple[str, date]]:
    """지금 조회해야 할 (은행, 현지 결정일) 목록."""
    days = meeting_days() if days is None else days
    out = []
    for bank, (tz, start, end, *_) in WINDOWS.items():
        local = now.astimezone(ZoneInfo(tz))
        if local.date() in days.get(bank, ()) and start <= f"{local:%H:%M}" < end:
            out.append((bank, local.date()))
    return out


def in_window(now: datetime) -> bool:
    return bool(due(now))


# ── 파서 ─────────────────────────────────────────────
def _text(page: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(page)))


_ECB = re.compile(r"interest rates on the deposit facility, the main refinancing operations and the marginal lending "
                  r"facility will (remain unchanged at|be (increased|raised|decreased|reduced|lowered|cut) to) "
                  r"(-?[\d.]+) ?%, (-?[\d.]+) ?% and (-?[\d.]+) ?%")


def parse_ecb(page: str) -> dict | None:
    """ECB 보도자료 → {'rate': 예금금리, 'mro', 'mlf', 'dir': 0/+1/-1}."""
    m = _ECB.search(_text(page))
    if not m:
        return None
    d = 0 if m.group(1).startswith("remain") else 1 if m.group(2) in ("increased", "raised") else -1
    return {"rate": float(m.group(3)), "mro": float(m.group(4)), "mlf": float(m.group(5)), "dir": d}


_BOE = re.compile(r"Bank rate (maintained|increased|raised|reduced|cut|lowered|decreased) (?:at|to) (-?[\d.]+) ?%", re.I)
_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"]


def parse_boe(page: str, day: date | None = None) -> dict | None:
    """BOE 통화정책 요약 페이지 → {'rate', 'dir', 'vote': '8–1'|'만장일치'|None}. day가 주어지면 게시일이 같을 때만."""
    title = re.search(r"<title>(.*?)</title>", page, re.S)
    m = _BOE.match(html.unescape(title.group(1)).strip()) if title else None  # 발표 전 자리 페이지 제목은 'Monetary Policy Summary … (to be published at 12pm)'
    if not m:
        return None
    t = _text(page)
    if day and f"Published on {day.day:02d} {_MONTHS[day.month - 1]} {day.year}" not in t \
            and f"Published on {day.day} {_MONTHS[day.month - 1]} {day.year}" not in t:
        return None
    verb = m.group(1).lower()
    d = 0 if verb == "maintained" else 1 if verb in ("increased", "raised") else -1
    v = re.search(r"voted (?:by a majority of (\d+\s*[–-]\s*\d+(?:\s*[–-]\s*\d+)?)|(unanimously))", t)
    vote = (v.group(1).replace(" ", "") if v.group(1) else "만장일치") if v else None
    return {"rate": float(m.group(2)), "dir": d, "vote": vote}


_BOJ = re.compile(r"The Bank will encourage the uncollateralized overnight call rate to remain at around (-?[\d.]+) ?percent")


_BOJ_VOTE = re.compile(r"(\d+)\s*-\s*(\d+) majority vote|unanimous vote")


def parse_boj(text: str) -> dict | None:
    """BOJ 발표문 글자 → {'rate': 무담보 콜금리 목표, 'vote': '8–1'|'만장일치', 'dissent': 'Takata'}.
    반대 의견 주석('would encourage')은 건너뜀. 표결은 금리 문장 바로 앞의 표결 표기."""
    t = re.sub(r"\s+", " ", text)
    m = _BOJ.search(t)
    if not m:
        return None
    out = {"rate": float(m.group(1))}
    votes = list(_BOJ_VOTE.finditer(t[:m.start()]))
    if votes:
        v = votes[-1]
        out["vote"] = f"{v.group(1)}–{v.group(2)}" if v.group(1) else "만장일치"
    a = re.search(r"Voting against the action: (.*?)\.", t)
    if a and out.get("vote") != "만장일치":
        names = re.findall(r"\b([A-Z]{2,})\b", a.group(1))
        if names:
            out["dissent"] = "·".join(n.title() for n in names)
    return out


def fomc_vote(st: dict) -> tuple[str | None, str | None]:
    """성명서 → ('10–2'|'만장일치', 'Cook·Hammack 25bp 인상 주장'). 반대 문단마다 '; '로 이음."""
    m = re.search(r"(\d+)\s*\S\s*(\d+)", st.get("tally") or "")
    vote = f"{m.group(1)}–{m.group(2)}" if m else "만장일치" if "unanimous" in (st.get("tally") or "") else None
    if m and m.group(2) == "0":
        vote = "만장일치"
    parts = []
    for p in st.get("vote") or []:
        if not p.startswith("Voting against"):
            continue
        seg = re.split(r" were | was ", p, maxsplit=1)[-1]
        for chunk in re.split(r";\s*(?:and\s+)?", seg):  # 반대 이유가 다르면 ';'로 나뉨
            who = chunk.split(", who ", 1)[0].rstrip(".")  # 'Lisa D. Cook and Beth M. Hammack' (가운데 이름 점 때문에 '.'로 자르지 않음)
            names = [n.strip().split()[-1] for n in re.split(r",\s*(?:and\s+)?|\s+and\s+", who) if n.strip()]
            pref = re.search(r"preferred to (raise|lower|reduce|cut|maintain)", chunk)
            what = ""
            if pref:
                if pref.group(1) == "maintain":
                    what = " 동결 주장"
                else:
                    from data.fed_rate import _num
                    amt = re.search(r"by (\d+(?:-\d/\d)?|\d/\d) percentage point", chunk[pref.end():])
                    bp = f"{round(_num(amt.group(1)) * 100)}bp " if amt else ""
                    what = f" {bp}{'인상' if pref.group(1) == 'raise' else '인하'} 주장"
            if names:
                parts.append("·".join(names) + what)
    return vote, "; ".join(parts) or None


_BOK = re.compile(r"한국은행 기준금리를\s*(.*?)\s*하기로\s*하였다")


def parse_bok(page: str) -> dict | None:
    """한은 통화정책방향 → {'rate': 새 기준금리, 'prev': 직전, 'dir'}."""
    m = _BOK.search(_text(page))
    if not m:
        return None
    nums = [float(x) for x in re.findall(r"(\d+\.\d+)\s*%", m.group(1))]
    if not nums:
        return None
    rate, prev = nums[-1], nums[0]
    return {"rate": rate, "prev": prev, "dir": (rate > prev) - (rate < prev)}


# ── 원 발표처 조회 ─────────────────────────────────────
def _get(url: str, **kw) -> requests.Response:
    return requests.get(url, headers=_H, timeout=20, **kw)


def fetch_ecb(day: date) -> dict | None:
    tag = f"ecb.mp{day:%y%m%d}"
    links = []
    for url in ("https://www.ecb.europa.eu/rss/press.html",
                f"https://www.ecb.europa.eu/press/govcdec/mopo/{day.year}/html/index_include.en.html"):
        try:
            r = _get(url)
            if r.ok:
                links += re.findall(rf"[\w/.:~-]*{tag}[\w~-]*\.en\.html", r.text)
        except Exception:
            pass
    for link in dict.fromkeys(links):  # 순서 유지 중복 제거
        url = link if link.startswith("http") else "https://www.ecb.europa.eu" + ("" if link.startswith("/") else "/") + link
        r = _get(url)
        if r.ok and (got := parse_ecb(r.text)):
            return got
    return None


def fetch_boe(day: date) -> dict | None:
    r = _get(f"https://www.bankofengland.co.uk/monetary-policy-summary-and-minutes/{day.year}/"
             f"{_MONTHS[day.month - 1].lower()}-{day.year}")
    return parse_boe(r.text, day) if r.ok else None


def pdf_text(data: bytes) -> str:
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(data)
        f.flush()
        out = subprocess.run(["/usr/bin/swift", str(SWIFT), f.name], capture_output=True, timeout=120)
    return out.stdout.decode("utf-8", "ignore")


def fetch_boj(day: date) -> dict | None:
    base = "https://www.boj.or.jp/en/mopo/mpmdeci"
    r = _get(f"{base}/mpr_{day.year}/k{day:%y%m%d}a.pdf")
    if r.ok and r.content[:4] == b"%PDF":
        return parse_boj(pdf_text(r.content))
    r = _get(f"{base}/state_{day.year}/k{day:%y%m%d}a.htm")  # 2026-01·03월처럼 HTML로 올라오는 때
    return parse_boj(_text(r.text)) if r.ok else None


def fetch_bok(day: date) -> dict | None:
    r = _get("https://www.bok.or.kr/portal/singl/newsData/listCont.do",
             params={"menuNo": "201263", "pageIndex": 1, "searchCnd": 1, "searchKwd": "통화정책방향"})
    r.raise_for_status()
    title = f"통화정책방향({day.year}.{day.month}.{day.day})"
    for row in re.findall(r'<li class="bbsRowCls".*?</li>', r.text, re.S):
        if title in _text(row).replace(" ", ""):
            m = re.search(r'href="(/portal/bbs/P0000559/view\.do[^"]+)"', row)
            if m:
                v = _get("https://www.bok.or.kr" + html.unescape(m.group(1)))
                return parse_bok(v.text) if v.ok else None
    return None


def fetch_fomc(day: date) -> dict | None:
    from data.fed_comms import statement
    from data.fed_rate import target_range
    st = statement(day)  # 아직 안 올라왔으면(404) None
    rng = target_range(st["paras"]) if st else None
    if not rng:
        return None
    vote, dissent = fomc_vote(st)
    return {"rate": rng[1], "lo": rng[0], "vote": vote, "dissent": dissent}


FETCH = {"FOMC": fetch_fomc, "ECB": fetch_ecb, "BOE": fetch_boe, "BOJ": fetch_boj, "BOK": fetch_bok}


# ── Nasdaq 예상·이전 (있으면) ───────────────────────────
NASDAQ_ROW = {"FOMC": ("United States", "fed interest rate decision"), "ECB": ("Euro Zone", "deposit facility rate"), "BOE": ("United Kingdom", "boe interest rate decision"),
              "BOJ": ("Japan", "boj interest rate decision"),
              "BOK": ("Korea", "interest rate decision")}  # 나라 이름은 부분 일치 (한국 표기 미확인)


def nasdaq_row(bank: str, day: date, now: datetime, fetch_us=None) -> dict:
    """Nasdaq 일정의 그 결정 행 {'consensus', 'previous'} (미 동부 날짜로 조회, 1시간 캐시). 실패하면 {}."""
    from data.consensus import API, _HEADERS, parse_value
    tz = ZoneInfo(WINDOWS[bank][0])
    et_day = datetime(day.year, day.month, day.day, 12, tzinfo=tz).astimezone(NY).date()
    NASDAQ_DIR.mkdir(exist_ok=True)
    path = NASDAQ_DIR / f"{et_day.isoformat()}.json"
    try:
        if path.exists() and now.timestamp() - path.stat().st_mtime < 3600:
            rows = json.loads(path.read_text())
        else:
            r = requests.get(API, params={"date": (et_day + timedelta(days=1)).isoformat()}, headers=_HEADERS, timeout=15)
            r.raise_for_status()
            rows = [{k: x.get(k) for k in ("country", "eventName", "consensus", "previous")}
                    for x in (r.json().get("data") or {}).get("rows") or []
                    if any(c in (x.get("country") or "") for c, _ in NASDAQ_ROW.values())]
            if rows:  # Nasdaq이 가끔 빈 응답 → 저장하지 않고 다음에 다시
                path.write_text(json.dumps(rows, ensure_ascii=False))
    except Exception:
        rows = []
    country, name = NASDAQ_ROW[bank]
    for x in rows:
        if country in (x.get("country") or "") and (x.get("eventName") or "").strip().lower() == name:
            return {"consensus": parse_value(x.get("consensus")), "previous": parse_value(x.get("previous"))}
    if bank == "FOMC":  # Nasdaq이 빈 응답이면 대시보드가 저장해 둔 미국 일정(consensus.fetch_day, .cache/nasdaq)에서
        try:
            from data.consensus import fetch_day
            for x in (fetch_us or fetch_day)(et_day):
                if (x.get("eventName") or "").strip().lower() == name:
                    return {"consensus": parse_value(x.get("consensus")), "previous": parse_value(x.get("previous"))}
        except Exception:
            pass
    return {}


# ── 메시지 ───────────────────────────────────────────
def line(bank: str, got: dict, nas: dict, last: float | None = None) -> str:
    """'• 유럽중앙은행(ECB) 예금금리 2.75% (25bp 인상) (예상 2.75%) = 부합' + 표결·반대 줄 (+ ECB는 재융자·한계대출 줄).
    연준은 범위 '4.00% ~ 4.25%' (변화·예상 비교는 상단 기준, Nasdaq 예상은 상단만 옴)."""
    rate = got["rate"]
    prev = next((v for v in (got.get("prev"), nas.get("previous"), last) if v is not None), None)
    if prev is not None:
        bp = round((rate - prev) * 100)
        move = f" ({abs(bp)}bp {'인상' if bp > 0 else '인하'})" if bp else " (동결)"
    elif "dir" in got:
        move = {0: " (동결)", 1: " (인상)", -1: " (인하)"}[got["dir"]]
    else:
        move = ""
    c = nas.get("consensus")
    if bank == "FOMC":
        shown = f"{got.get('lo', rate - 0.25):.2f}% ~ {rate:.2f}%"
        cons = f" (예상 {c - 0.25:.2f}% ~ {c:.2f}%)" if c is not None else ""
    else:
        shown = f"{rate:.2f}%"
        cons = f" (예상 {c:.2f}%)" if c is not None else ""
    verdict = "" if c is None else " ▲상회" if rate > c + 1e-9 else " ▼하회" if rate < c - 1e-9 else " = 부합"
    out = f"• {LABEL[bank]} {shown}{move}{cons}{verdict}"
    if got.get("vote"):
        out += f"\n  표결 {got['vote']}" + (f" · 반대 {got['dissent']}" if got.get("dissent") else "")
    if bank == "ECB":
        out += f"\n  재융자(MRO) {got['mro']:.2f}% · 한계대출 {got['mlf']:.2f}%"
    return out


def header(bank: str, day: date, now: datetime) -> str:
    """'<b>🏦 통화정책 결정 · 12/17 22:15 KST</b>' — 정해진 발표 시각 기준, 3분 넘게 늦게 받았으면 '(+N분)'."""
    ref = WINDOWS[bank][4]
    if not ref:
        return f"<b>🏦 통화정책 결정 · {now.astimezone(KST):%m/%d %H:%M} KST</b>"
    t0 = datetime.combine(day, datetime.strptime(ref, "%H:%M").time(), ZoneInfo(WINDOWS[bank][0]))
    lag = now - t0
    late = f" (+{int(lag.total_seconds() // 60)}분)" if lag >= LATE else ""
    return f"<b>🏦 통화정책 결정 · {t0.astimezone(KST):%m/%d %H:%M} KST{late}</b>"


def check(now: datetime | None = None, send=None, channel=None, url: str = "", log=None,
          fetch=None, days=None, nasdaq=None) -> list[str]:
    """지금 결정 창이 열린 은행을 조회해 새로 나온 결정을 보내고 보낸 메시지 목록을 돌려준다."""
    now = (now or datetime.now(KST)).astimezone(KST)
    try:
        state = json.loads(STATE.read_text())
    except Exception:
        state = {}
    msgs, todo = [], due(now, days)
    if not todo:
        return []
    for bank, day in todo:
        key = f"{bank}|{day.isoformat()}"
        if state.get(key, {}).get("sent"):
            continue
        try:
            got = (fetch or FETCH)[bank](day)
        except Exception as e:
            state.setdefault(key, {})["last_error"] = str(e)[:200]
            got = None
        if not got:
            state.setdefault(key, {})["not_yet"] = f"{now:%H:%M:%S}"
            continue
        nas = nasdaq(bank, day) if nasdaq else nasdaq_row(bank, day, now)
        body = header(bank, day, now) + "\n" + html.escape(line(bank, got, nas, state.get("last", {}).get(bank)))
        if send:
            send(body + (f"\n\n📊 {html.escape(url)}" if url else ""))
        if channel:
            channel(body)
        entry = state.setdefault(key, {})
        entry.update(sent=True, got_at=now.isoformat(timespec="seconds"), value=got)
        state.setdefault("last", {})[bank] = got["rate"]  # 다음 결정의 '이전' 대체값
        ref = WINDOWS[bank][4]
        if ref:
            tz = ZoneInfo(WINDOWS[bank][0])
            t0 = datetime.combine(day, datetime.strptime(ref, "%H:%M").time(), tz)
            entry["got_after_sec"] = round((now - t0).total_seconds())
        msgs.append(body)
        if log:
            log.info(f"통화정책 결정 속보: {key} {got}")
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    return msgs
