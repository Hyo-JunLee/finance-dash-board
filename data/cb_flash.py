"""🏦 해외·국내 중앙은행 금리 결정 속보: ECB·BOE·BOJ·한은 결정을 원 발표처에서 직접 받아 바로 텔레그램(개인 + 내 채널)으로 보낸다.

- ECB: 보도자료 'Monetary policy decisions' (14:15 프랑크푸르트) — RSS·결정 목록에서 ecb.mpYYMMDD 주소를 찾아 읽음
  "The interest rates on the deposit facility, the main refinancing operations and the marginal lending facility
   will remain unchanged at 2.50%, 2.65% and 2.90% respectively." / "... will be increased to 2.25%, 2.40% and 2.65% ..."
- BOE: 통화정책 요약 페이지 bankofengland.co.uk/monetary-policy-summary-and-minutes/YYYY/<month>-YYYY (12:00 런던)
  발표 전엔 같은 주소에 '(to be published at 12pm)' 자리 페이지가 있음. 발표 후 제목 "Bank rate maintained at 3.75% - …"
  · "Bank rate increased to 4% - …" + 본문 "Published on 05 November 2026" "voted by a majority of 8–1" (2026-09·11월로 확인)
- BOJ: 발표문 PDF boj.or.jp/en/mopo/mpmdeci/mpr_YYYY/kYYMMDDa.pdf (회의가 끝나는 대로, 보통 11:30~13:30 도쿄)
  "The Bank will encourage the uncollateralized overnight call rate to remain at around 1.25 percent."
  PDF 글자는 macOS PDFKit(scripts/pdf_text.swift)로 읽음 (2026-10·09월 발표문으로 확인)
- 한은: 보도자료 '통화정책방향(YYYY.M.D)' (10:00 무렵 서울)
  "한국은행 기준금리를 현재의 3.00% 수준에서 3.25%로 상향 조정하여 …" / "현재의 3.00% 수준에서 유지하여 …"
- 예상·이전은 Nasdaq 일정에서 (늦거나 비어도 속보는 그대로 나감)
- 회의일: data/central_banks(ECB·BOJ)·data/kr_calendar(한은)가 디스크에 저장해 둔 일정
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

# 은행 → (시간대, 조회 시작, 끝, 한글 이름, 기준 발표 시각(지연 기록용, 없으면 None))
WINDOWS = {
    "ECB": ("Europe/Berlin", "14:14", "15:45", "ECB", "14:15"),
    "BOE": ("Europe/London", "11:59", "13:30", "BOE", "12:00"),
    "BOJ": ("Asia/Tokyo", "11:00", "16:00", "BOJ", None),
    "BOK": ("Asia/Seoul", "09:50", "11:30", "한은", "10:00"),
}


# ── 회의일 ───────────────────────────────────────────
def meeting_days() -> dict[str, set[date]]:
    """{'ECB'·'BOE'·'BOJ'·'BOK': {결정일(현지)}} — 각 모듈이 디스크에 저장한 일정 (네트워크 없음)."""
    out = {"ECB": set(), "BOE": set(), "BOJ": set(), "BOK": set()}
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


def parse_boj(text: str) -> dict | None:
    """BOJ 발표문 글자 → {'rate': 무담보 콜금리 목표}. 반대 의견 주석('would encourage')은 건너뜀."""
    m = _BOJ.search(re.sub(r"\s+", " ", text))
    return {"rate": float(m.group(1))} if m else None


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


FETCH = {"ECB": fetch_ecb, "BOE": fetch_boe, "BOJ": fetch_boj, "BOK": fetch_bok}


# ── Nasdaq 예상·이전 (있으면) ───────────────────────────
NASDAQ_ROW = {"ECB": ("Euro Zone", "deposit facility rate"), "BOE": ("United Kingdom", "boe interest rate decision"),
              "BOJ": ("Japan", "boj interest rate decision"),
              "BOK": ("Korea", "interest rate decision")}  # 나라 이름은 부분 일치 (한국 표기 미확인)


def nasdaq_row(bank: str, day: date, now: datetime) -> dict:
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
        return {}
    country, name = NASDAQ_ROW[bank]
    for x in rows:
        if country in (x.get("country") or "") and (x.get("eventName") or "").strip().lower() == name:
            return {"consensus": parse_value(x.get("consensus")), "previous": parse_value(x.get("previous"))}
    return {}


# ── 메시지 ───────────────────────────────────────────
def line(bank: str, got: dict, nas: dict) -> str:
    """'• ECB 예금금리 2.75% (25bp 인상) (예상 2.75%) = 부합 [ECB]'."""
    rate = got["rate"]
    prev = got.get("prev", nas.get("previous"))
    if prev is not None:
        bp = round((rate - prev) * 100)
        move = f" ({abs(bp)}bp {'인상' if bp > 0 else '인하'})" if bp else " (동결)"
    elif "dir" in got:
        move = {0: " (동결)", 1: " (인상)", -1: " (인하)"}[got["dir"]]
    else:
        move = ""
    c = nas.get("consensus")
    cons = f" (예상 {c:.2f}%)" if c is not None else ""
    verdict = "" if c is None else " ▲상회" if rate > c + 1e-9 else " ▼하회" if rate < c - 1e-9 else " = 부합"
    label = {"ECB": "ECB 예금금리", "BOE": "BOE 기준금리", "BOJ": "BOJ 정책금리", "BOK": "한은 기준금리"}[bank]
    out = f"• {label} {rate:.2f}%{move}{cons}{verdict} [{WINDOWS[bank][3]}]"
    if got.get("vote"):
        out += f"\n  표결 {got['vote']}"
    if bank == "ECB":
        out += f"\n  재융자(MRO) {got['mro']:.2f}% · 한계대출 {got['mlf']:.2f}%"
    return out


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
        body = f"<b>🏦 금리 결정 속보 · {now:%m/%d %H:%M} KST</b>\n" + html.escape(line(bank, got, nas))
        if send:
            send(body + (f"\n\n📊 {html.escape(url)}" if url else ""))
        if channel:
            channel(body)
        entry = state.setdefault(key, {})
        entry.update(sent=True, got_at=now.isoformat(timespec="seconds"), value=got)
        ref = WINDOWS[bank][4]
        if ref:
            tz = ZoneInfo(WINDOWS[bank][0])
            t0 = datetime.combine(day, datetime.strptime(ref, "%H:%M").time(), tz)
            entry["got_after_sec"] = round((now - t0).total_seconds())
        msgs.append(body)
        if log:
            log.info(f"금리 결정 속보: {key} {got}")
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    return msgs
