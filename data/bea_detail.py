"""PCE 발표(개인소득·지출)의 세부 항목을 BEA 공식 API에서 받아 발표 해석(data/release_insight.py) 자료로 만든다.

- 표 2.8.7: PCE 물가 항목별 전월비 (BEA 공표값 그대로) · 표 2.6: 소득·지출·저축률 · 표 2.8.6: 실질 소비(수준 → 전월비 계산)
- 갱신 확인: 표의 'LastRevised'가 발표일과 같을 때만 사용 (아니면 그 표는 건너뜀 → 지난달 값이 섞이지 않게)
- 행 번호·이름은 2026-12-04 BEA 응답으로 확인
"""
from datetime import datetime

PRICES = [  # 표 2.8.7 (행, 이름)
    ("28", "슈퍼코어(에너지·주거 제외 서비스)"), ("26", "식품·에너지·주거 제외"), ("2", "상품"), ("3", "내구재"),
    ("8", "비내구재"), ("13", "서비스"), ("29", "주거"), ("16", "의료"), ("17", "운송 서비스"),
    ("20", "금융 서비스·보험"), ("19", "외식·숙박"), ("27", "에너지"), ("9", "식품(가정용)"),
]
INCOME_LEVEL = [("1", "개인소득"), ("29", "명목 소비지출")]          # 표 2.6 수준 → 전월비 계산
INCOME_PCT = [("41", "명목 가처분소득"), ("43", "실질 가처분소득")]   # 표 2.6 전월비 (BEA 공표값)
SAVING = "35"                                                        # 표 2.6 저축률 (%)
REAL = [("1", "실질 소비지출"), ("2", "실질 상품 소비"), ("13", "실질 서비스 소비")]  # 표 2.8.6 수준
KINDS = {"pce price index", "core pce price index", "personal income", "personal spending"}


def _ym(y: int, m: int) -> str:
    return f"{y}M{m:02d}"


def _prev(y: int, m: int, k: int = 1) -> tuple[int, int]:
    i = y * 12 + m - 1 - k
    return i // 12, i % 12 + 1


def _pct(a: float, b: float) -> float:
    """전월비 %, 소수 1자리 반올림 (-0.0 → 0.0)."""
    return round((a / b - 1) * 100, 1) + 0.0


def _get_years(fetch, table: str, years: set[int]) -> dict:
    """여러 해를 합친 {"revised", "data"} (revised는 가장 최근 해 기준)."""
    out = {"revised": None, "data": {}}
    for y in sorted(years):
        t = fetch(table, "M", y)
        out["revised"] = t["revised"]
        for line, vals in t["data"].items():
            out["data"].setdefault(line, {}).update(vals)
    return out


def detail_lines(t: datetime, events: list[str], fetch=None) -> list[str]:
    """PCE 발표 묶음이면 세부 항목 줄, 아니면 빈 목록. t: 발표 시각(미 동부). fetch(table, freq, year)는 테스트용."""
    if not any(e.strip().lower() in KINDS for e in events):
        return []
    if fetch is None:
        import config
        from data.bea import _get
        key = getattr(config, "BEA_API_KEY", None)
        if not key:
            return []
        fetch = lambda table, freq, year: _get(table, freq, year, key)  # noqa: E731
    ref = _prev(t.year, t.month)                       # 기준월 = 발표월 − 1
    p1, p2 = _prev(*ref), _prev(*ref, 2)
    years = {ref[0], p2[0]}                            # 1·2월 기준이면 작년 표도
    day = t.date()
    lines = []
    try:
        tb = _get_years(fetch, "T20807", years)
    except Exception:
        tb = None
    if tb and tb["revised"] == day:
        rows = []
        for line, name in PRICES:
            v = tb["data"].get(line, {})
            if _ym(*ref) in v:
                prev = v.get(_ym(*p1))
                rows.append(f"- {name}: {v[_ym(*ref)]:+.1f}%" + (f" (전월 {prev:+.1f}%)" if prev is not None else ""))
        if rows:
            lines += [f"PCE 물가 세부 ({ref[1]}월, 전월비):"] + rows
    try:
        inc = _get_years(fetch, "T20600", years)
    except Exception:
        inc = None
    rows = []
    if inc and inc["revised"] == day:
        d = inc["data"]
        for line, name in INCOME_LEVEL:
            v = d.get(line, {})
            a, b, c = v.get(_ym(*ref)), v.get(_ym(*p1)), v.get(_ym(*p2))
            if a and b:
                rows.append(f"- {name}: {_pct(a, b):+.1f}%" + (f" (전월 {_pct(b, c):+.1f}%)" if c else ""))
        for line, name in INCOME_PCT:
            v = d.get(line, {})
            if _ym(*ref) in v:
                prev = v.get(_ym(*p1))
                rows.append(f"- {name}: {v[_ym(*ref)]:+.1f}%" + (f" (전월 {prev:+.1f}%)" if prev is not None else ""))
        s = d.get(SAVING, {})
        if _ym(*ref) in s and _ym(*p1) in s:
            rows.append(f"- 저축률: {s[_ym(*p1)]:.1f}% → {s[_ym(*ref)]:.1f}%")
    try:
        real = _get_years(fetch, "T20806", years)
    except Exception:
        real = None
    if real and real["revised"] == day:
        for line, name in REAL:
            v = real["data"].get(line, {})
            a, b, c = v.get(_ym(*ref)), v.get(_ym(*p1)), v.get(_ym(*p2))
            if a and b:
                rows.append(f"- {name}: {_pct(a, b):+.1f}%" + (f" (전월 {_pct(b, c):+.1f}%)" if c else ""))
    if rows:
        lines += [f"소득·지출 ({ref[1]}월, 전월비):"] + rows
    return lines
