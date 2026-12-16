"""소매판매(전월비·전년비·근원·컨트롤 그룹)를 Census 공식 자료에서 발표 직후 직접 받는다.

- 주 소스: 발표 정각에 함께 올라오는 엑셀 표 (census.gov/retail/marts/www/marts_current.xlsx, 2026-12-16 08:30:01 ET 갱신 확인)
  · Table 2 (계절조정 % 변화): 전체 전월비·전년비, 자동차 제외(Nasdaq 'Core Retail Sales'),
    자동차·휘발유 제외('Retail Sales Ex Gas/Autos')
  · 컨트롤 그룹('Retail Control')은 표에 없어 Table 1 계절조정 금액으로 계산:
    전체 − 자동차·부품(441) − 주유소(447) − 건축자재(444) − 음식점(722), 이번 달 ÷ 지난달
- 예비 소스: 키 없이 열리는 소매판매 페이지(census.gov/retail/sales.html) 첫 문장 (전월비·전년비만)
  예: "… for November 2026, … were $748.7 billion, virtually unchanged (±0.4 percent)* from the previous month,
       but up 6.2 percent (±0.7 percent) from November 2025."
- 기준월 확인: 표·문장의 월이 발표월 − 1일 때만 사용 (갱신 전 지난달 값을 붙이지 않음)
- 발표 후 WINDOW 동안, 빈 행이 있을 때만 1분 간격 조회. 받은 값은 .cache/census_actuals.json에 영구 저장
  · 읽기에 실패하면 그때 문장·오류를 last_error에 남김 (⚡속보 미수신 경고에서 보여 줌)
"""
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

import config

PAGE = "https://www.census.gov/retail/sales.html"
XLSX = "https://www.census.gov/retail/marts/www/marts_current.xlsx"
STORE = config.CACHE_DIR / "census_actuals.json"
WINDOW = timedelta(minutes=40)
NY = ZoneInfo("America/New_York")
_H = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/129.0 Safari/537.36"}
_MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                       "September", "October", "November", "December"], 1)}
# 보합도 '(±0.4 percent)*'가 붙음 (2026-12-16 "virtually unchanged (±0.4 percent)* from …, but up 6.2 percent")
_MOVE = r"(?:(up|down) ([\d.]+) percent[^)]*\)\*?|((?:virtually )?unchanged)(?: \([^)]*\)\*?)?)"


def parse(page: str) -> dict | None:
    """→ {"ref": "2026-10", "m/m": "0.2%", "y/y": "6.8%"} (못 읽으면 None)."""
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))
    m = re.search(r"retail and food services sales for (\w+) (\d{4}),.{0,300}?were \$[\d.,]+ billion, "
                  + _MOVE + r" from the previous month, (?:and|but) " + _MOVE + r" from", text)
    if not m or m.group(1) not in _MONTHS:
        return None

    def pct(sign, num, flat):
        if flat:
            return "0.0%"
        v = float(num) * (-1 if sign == "down" else 1)
        return f"{v + 0.0:.1f}%"
    return {"ref": f"{int(m.group(2))}-{_MONTHS[m.group(1)]:02d}",
            "m/m": pct(m.group(3), m.group(4), m.group(5)), "y/y": pct(m.group(6), m.group(7), m.group(8))}


# Nasdaq 지표 이름 → 값 종류
KINDS = {"retail sales": ("m/m", "y/y"), "core retail sales": ("core",), "retail control": ("control",),
         "retail sales ex gas/autos": ("ex_auto_gas",)}
_ABBR = {m[:3]: i for m, i in _MONTHS.items()}


def _label(v) -> str:
    return re.sub(r"[.…\s]+", " ", str(v or "")).strip().lower()


def _pct(v: float) -> str:
    return f"{round(v, 1) + 0.0:.1f}%"


def parse_xlsx(data: bytes) -> dict | None:
    """marts_current.xlsx → {"ref", "m/m", "y/y", "core", "ex_auto_gas", "control"} (못 읽은 항목은 빠짐, 기준월 못 읽으면 None)."""
    import io

    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    t2 = [list(r) for r in wb["Table 2."].iter_rows(values_only=True)]
    ref = None
    for r in t2[:15]:
        for c in r:
            m = re.match(r"(\w{3})\w*\.? (\d{4}) Advance", str(c or ""))
            if m and m.group(1) in _ABBR:
                ref = f"{m.group(2)}-{_ABBR[m.group(1)]:02d}"
    if not ref:
        return None
    out = {"ref": ref}
    for r in t2:
        lab = _label(r[1] if len(r) > 1 else "")
        nums = [c for c in r[2:4] if isinstance(c, (int, float))]
        if len(nums) < 2:
            continue
        if lab == "total" and "m/m" not in out:
            out["m/m"], out["y/y"] = _pct(nums[0]), _pct(nums[1])
        elif lab.startswith("total (excl motor vehicle & parts)") and "core" not in out:
            out["core"] = _pct(nums[0])
        elif lab.startswith("gasoline stations)") and "ex_auto_gas" not in out:
            out["ex_auto_gas"] = _pct(nums[0])
    try:  # 컨트롤 그룹: Table 1 계절조정 금액 (이번 달 · 지난달 열)
        t1 = [list(r) for r in wb["Table 1."].iter_rows(values_only=True)]
        col = next(i for r in t1[:10] for i, c in enumerate(r) if str(c or "").startswith("Adjusted"))
        amt, total, prev_code = {}, None, None
        for r in t1:
            code, lab = str(r[0] or "").strip(), _label(r[1])
            vals = r[col:col + 2]
            ok = all(isinstance(v, (int, float)) for v in vals)
            if lab == "total" and ok and total is None:
                total = vals
            if code in ("441", "444", "447", "722"):
                prev_code = code
                if ok:
                    amt[code], prev_code = vals, None
            elif prev_code and not code and ok:  # 건축자재처럼 이름이 두 줄이면 값은 다음 줄
                amt[prev_code], prev_code = vals, None
        if total and len(amt) == 4:
            cur, last = (total[k] - sum(v[k] for v in amt.values()) for k in (0, 1))
            out["control"] = _pct((cur / last - 1) * 100)
    except (StopIteration, KeyError, ZeroDivisionError):
        pass
    return out


def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except Exception:
        return {}


def _get(url: str) -> bytes:
    return requests.get(url, headers=_H, timeout=20).content


def fill_nasdaq_rows(release_day: date, rows: list[dict], now: datetime, fetch=None, fetch_xlsx=None) -> list[dict]:
    """Nasdaq 소매판매 행(전체 전월비·전년비, 근원, 컨트롤, 자동차·휘발유 제외) 중 빈 것을 Census 값으로 채운다 ("source": "Census").
    fetch/fetch_xlsx: 테스트용 (페이지 HTML 문자열 / 엑셀 bytes를 돌려주는 함수, None을 돌려주면 그 소스는 없음)."""
    from data.consensus import parse_value
    todo = []
    for x in rows:
        gmt = (x.get("gmt") or "").strip()
        name = (x.get("eventName") or "").strip().lower()
        if name not in KINDS or ":" not in gmt or parse_value(x.get("actual")) is not None:
            continue
        h, mi = map(int, gmt.split(":"))
        todo.append((x, KINDS[name], datetime(release_day.year, release_day.month, release_day.day, h, mi, tzinfo=NY)))
    if not todo:
        return rows
    ref = (release_day.year, release_day.month - 1) if release_day.month > 1 else (release_day.year - 1, 12)
    key = f"{ref[0]}-{ref[1]:02d}"
    store = _load()
    vals = store.setdefault("values", {})
    have = vals.get(key, {})
    missing = any(k not in have for _, kinds, _ in todo for k in kinds)
    t = todo[0][2]
    if missing and t <= now <= t + WINDOW and time.time() - store.get("last_query", 0) >= 60:
        store["last_query"] = time.time()
        got, errors = {}, []
        try:  # 1) 엑셀 표 (근원·컨트롤까지)
            data = fetch_xlsx() if fetch_xlsx else None if fetch else _get(XLSX)
            x = parse_xlsx(data) if data else None
            if x and x["ref"] == key:
                got = {k: v for k, v in x.items() if k != "ref"}
            elif data:
                errors.append(f"엑셀 기준월 {x and x['ref']} (기대 {key})")
        except Exception as e:
            errors.append(f"엑셀: {str(e)[:120]}")
        if "m/m" not in got:  # 2) 페이지 첫 문장 (전체 전월비·전년비만)
            try:
                page = fetch() if fetch else _get(PAGE).decode("utf-8", "ignore")
                p = parse(page) if page else None
                if p and p["ref"] == key:
                    got.update({"m/m": p["m/m"], "y/y": p["y/y"]})
                elif page:
                    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))
                    i = text.find("Advance estimates")
                    errors.append(f"문장 못 읽음: {text[i:i + 300] if i >= 0 else '(Advance estimates 문장 없음)'}")
            except Exception as e:
                errors.append(f"페이지: {str(e)[:120]}")
        if got:
            if not have:
                store.setdefault("got_after_sec", {})[key] = round((now - t).total_seconds())
            vals[key] = have = {**have, **got}
        if errors:
            store["last_error"] = " / ".join(errors)[:600]
        STORE.write_text(json.dumps(store, ensure_ascii=False))
    if not have:
        return rows
    for x, kinds, _ in todo:
        kinds = [k for k in kinds if k in have]
        if not kinds:
            continue
        if len(kinds) > 1:  # 전체: 전월비(0.2)·전년비(6.8) 중 이전치와 가까운 쪽
            ref_v = parse_value(x.get("previous"))
            ref_v = parse_value(x.get("consensus")) if ref_v is None else ref_v
            if ref_v is None:
                continue
            kinds.sort(key=lambda k: abs(parse_value(have[k]) - ref_v))
        x["actual"], x["source"] = have[kinds[0]], "Census"
    return rows


# ── 발표 즉시 해석용 세부 항목 (data/release_insight.detail_reaction) ──────────
SECTORS = {"441": "자동차·부품", "442": "가구", "443": "전자·가전", "444": "건축자재", "445": "식음료품점",
           "446": "건강·개인용품", "447": "주유소", "448": "의류", "451": "스포츠·취미·서적", "452": "종합소매",
           "453": "기타 소매", "454": "무점포(온라인)", "722": "음식점·주점"}


def sector_lines(data: bytes) -> list[str]:
    """엑셀 Table 2 → 업종별 '- 이름: 이번 달 (지난달)' 전월비 줄 (계절조정)."""
    import io

    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    out, pending = [], None
    for r in wb["Table 2."].iter_rows(values_only=True):
        code = str(r[0] or "").strip()
        nums = [c for c in (r[2], r[4]) if isinstance(c, (int, float))] if len(r) > 4 else []
        if code in SECTORS:
            pending = code
        if pending and len(nums) == 2 and (code == pending or not code):  # 이름이 두 줄이면 값은 다음 줄
            out.append(f"- {SECTORS[pending]}: {nums[0] + 0.0:+.1f}% ({nums[1] + 0.0:+.1f}%)")
            pending = None
    return out


def detail_lines(t: datetime, events: list[str], fetch_xlsx=None) -> list[str]:
    """소매판매 발표 → 근원·컨트롤 그룹 + 업종별 전월비 줄. 이번 달 표가 아직이면 빈 목록."""
    if not any(e.strip().lower() in KINDS for e in events):
        return []
    data = fetch_xlsx() if fetch_xlsx else _get(XLSX)
    x = parse_xlsx(data)
    ref = (t.year, t.month - 1) if t.month > 1 else (t.year - 1, 12)
    if not x or x["ref"] != f"{ref[0]}-{ref[1]:02d}":
        return []
    names = [("m/m", "전체"), ("core", "자동차 제외(근원)"), ("ex_auto_gas", "자동차·휘발유 제외"),
             ("control", "컨트롤 그룹(GDP 소비 계산에 쓰임)")]
    lines = [f"소매판매 세부 ({ref[1]}월, 전월비, 계절조정):"] + [f"- {ko}: {x[k]}" for k, ko in names if k in x]
    return lines + ["업종별 전월비 (이번 달 (지난달 수정치)):"] + sector_lines(data)
