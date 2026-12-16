"""CPI·PPI·고용·JOLTS 발표의 세부 항목을 BLS 공식 API에서 받아 발표 해석(data/release_insight.py) 자료로 만든다.

- 세부 항목은 헤드라인과 같은 시각(08:30 ET)에 BLS 데이터베이스에 함께 올라옴 → 해석(발표 30분 뒤) 때 받음
- 시리즈 ID는 BLS catalog로 이름 확인 (2026-12-04). 모두 계절조정(SA)
- 기준월 확인: BLS 최신 월이 '발표월 − 1'일 때만 사용 (아직 갱신 전이면 빈 목록 → 옛 달을 이번 발표로 착각하지 않음)
- 고용 수정치: 발표 전날 기준 FRED 빈티지(PAYEMS)와 BLS 현재 값의 전월 대비 증감 차이 (직전 두 달)
"""
from datetime import datetime, timedelta

CPI = [  # (이름, 시리즈) → 전월비 %
    ("식품", "CUSR0000SAF1"), ("에너지", "CUSR0000SA0E"), ("근원 상품", "CUSR0000SACL1E"),
    ("근원 서비스", "CUSR0000SASLE"), ("주거비", "CUSR0000SAH1"), ("자가주거비(OER)", "CUSR0000SEHC"),
    ("임대료", "CUSR0000SEHA"), ("주거 제외 서비스(슈퍼코어)", "CUSR0000SASL2RS"), ("신차", "CUSR0000SETA01"),
    ("중고차", "CUSR0000SETA02"), ("의류", "CUSR0000SAA"), ("의료 서비스", "CUSR0000SAM2"),
    ("운송 서비스", "CUSR0000SAS4"), ("항공료", "CUSR0000SETG01"),
]
PPI = [  # 최종수요 세부 → 전월비 %
    ("최종수요 상품", "WPSFD41"), ("식품", "WPSFD411"), ("에너지", "WPSFD412"), ("식품·에너지 제외 상품", "WPSFD413"),
    ("최종수요 서비스", "WPSFD42"), ("유통 마진(무역 서비스)", "WPSFD423"), ("운송·창고 서비스", "WPSFD422"),
    ("무역·운송 제외 서비스", "WPSFD421"), ("식품·에너지·무역 제외(초근원)", "WPSFD49116"),
]
JOBS = [  # 업종별 → 전월 대비 증감 (천 명)
    ("민간", "CES0500000001"), ("정부", "CES9000000001"), ("제조업", "CES3000000001"), ("건설", "CES2000000001"),
    ("소매", "CES4200000001"), ("운송·창고", "CES4300000001"), ("정보", "CES5000000001"), ("금융", "CES5500000001"),
    ("전문·사업 서비스", "CES6000000001"), ("임시직", "CES6056132001"), ("헬스케어", "CES6562000001"),
    ("레저·접객", "CES7000000001"),
]
HOUSEHOLD = [  # 수준 (이전 → 이번)
    ("경제활동참가율", "LNS11300000", "%"), ("핵심연령(25~54세) 고용률", "LNS12300060", "%"),
    ("U-6 실업률", "LNS13327709", "%"), ("주당 근로시간", "CES0500000002", "시간"),
]
PAYROLL = "CES0000000001"  # 비농업 고용 수준 (수정치 계산용)
JOLTS = [  # (이름, 수준 시리즈(천 명), 비율 시리즈(%)) — 2026-12-16 BLS API로 확인, 계절조정
    ("구인", "JTS000000000000000JOL", "JTS000000000000000JOR"), ("채용", "JTS000000000000000HIL", "JTS000000000000000HIR"),
    ("자발적 퇴직", "JTS000000000000000QUL", "JTS000000000000000QUR"),
    ("해고", "JTS000000000000000LDL", "JTS000000000000000LDR"), ("민간 구인", "JTS100000000000000JOL", None),
]
UNEMPLOYED = "LNS13000000"  # 실업자 수 (천 명) → 실업자 1명당 구인
KINDS = {"cpi": "cpi", "core cpi": "cpi", "ppi": "ppi", "core ppi": "ppi",
         "nonfarm payrolls": "jobs", "unemployment rate": "jobs", "jolts job openings": "jolts"}


def _shift(ym: tuple[int, int], k: int) -> tuple[int, int]:
    i = ym[0] * 12 + ym[1] - 1 + k
    return i // 12, i % 12 + 1


def _mom(v: dict, ym) -> float | None:
    a, b = v.get(ym), v.get(_shift(ym, -1))
    return round((a / b - 1) * 100, 1) + 0.0 if a is not None and b else None  # -0.0 → 0.0


def _pct_line(name: str, v: dict, ref) -> str | None:
    now, prev = _mom(v, ref), _mom(v, _shift(ref, -1))
    if now is None:
        return None
    return f"- {name}: {now:+.1f}%" + (f" (전월 {prev:+.1f}%)" if prev is not None else "")


def _diff_line(name: str, v: dict, ref) -> str | None:
    if ref not in v or _shift(ref, -1) not in v:
        return None
    now = v[ref] - v[_shift(ref, -1)]
    p2 = _shift(ref, -2)
    prev = v[_shift(ref, -1)] - v[p2] if p2 in v else None
    return f"- {name}: {now:+.0f}K" + (f" (전월 {prev:+.0f}K)" if prev is not None else "")


def revision_lines(old: dict, new: dict, ref) -> list[str]:
    """직전 두 달 비농업 고용 수정치. old·new: {(연, 월): 수준(천 명)}."""
    out, total = [], 0.0
    for m in (_shift(ref, -2), _shift(ref, -1)):
        p = _shift(m, -1)
        if not all(k in d for d in (old, new) for k in (m, p)):
            return []
        a, b = old[m] - old[p], new[m] - new[p]
        total += b - a
        out.append(f"- {m[1]}월: {a:+.0f}K → {b:+.0f}K ({b - a:+.0f}K)")
    return out + [f"- 직전 두 달 합계 수정: {total:+.0f}K"]


def _old_payroll(release_day) -> dict:
    """발표 전날 기준 FRED 빈티지의 비농업 고용 수준 {(연, 월): 천 명}."""
    from data.fred import _get
    asof = (release_day - timedelta(days=1)).isoformat()
    start = (release_day - timedelta(days=150)).replace(day=1).isoformat()
    obs = _get("series/observations", series_id="PAYEMS", observation_start=start,
               realtime_start=asof, realtime_end=asof)["observations"]
    return {(int(o["date"][:4]), int(o["date"][5:7])): float(o["value"]) for o in obs if o["value"] != "."}


def detail_lines(t: datetime, events: list[str], fetch=None, old_payroll=None) -> list[str]:
    """발표 묶음(Nasdaq 지표명 목록)에 맞는 세부 항목 줄. 해당 없음·아직 미갱신이면 빈 목록.
    t: 발표 시각(미 동부). fetch·old_payroll은 테스트용 대체."""
    kinds = {KINDS[e.strip().lower()] for e in events if e.strip().lower() in KINDS}
    if not kinds:
        return []
    if fetch is None:
        from data.bls import fetch
    lines = jolts_lines(t, fetch) if "jolts" in kinds else []
    kinds.discard("jolts")
    if not kinds:
        return lines
    ref = _shift((t.year, t.month), -1)
    series = {"cpi": [s for _, s in CPI], "ppi": [s for _, s in PPI],
              "jobs": [s for _, s in JOBS] + [s for _, s, _ in HOUSEHOLD] + [PAYROLL]}
    ids = sorted({s for k in kinds for s in series[k]})
    data = fetch(ids, t.year)  # 작년 1월부터 → 1·2월 발표도 전년 말 값까지 있음
    probe = data.get(ids[0], {})
    if not probe or max(probe) != ref:  # 아직 이번 달 값이 안 올라옴
        return lines
    if "cpi" in kinds:
        rows = [_pct_line(n, data.get(s, {}), ref) for n, s in CPI]
        lines += [f"CPI 세부 ({ref[1]}월, 전월비, 계절조정):"] + [r for r in rows if r]
    if "ppi" in kinds:
        rows = [_pct_line(n, data.get(s, {}), ref) for n, s in PPI]
        lines += [f"PPI 최종수요 세부 ({ref[1]}월, 전월비, 계절조정):"] + [r for r in rows if r]
    if "jobs" in kinds:
        rows = [_diff_line(n, data.get(s, {}), ref) for n, s in JOBS]
        lines += [f"업종별 고용 ({ref[1]}월, 전월 대비 증감):"] + [r for r in rows if r]
        hh = []
        for n, s, unit in HOUSEHOLD:
            v = data.get(s, {})
            if ref in v and _shift(ref, -1) in v:
                hh.append(f"- {n}: {v[_shift(ref, -1)]:g}{unit} → {v[ref]:g}{unit}")
        if hh:
            lines += ["가계조사·근로시간 (전월 → 이번):"] + hh
        try:
            old = old_payroll if old_payroll is not None else _old_payroll(t.date())
            rev = revision_lines(old, data.get(PAYROLL, {}), ref)
        except Exception:
            rev = []
        if rev:
            lines += ["비농업 고용 수정치 (직전 발표 때 값 → 이번 수정값):"] + rev
    return lines


def jolts_lines(t: datetime, fetch) -> list[str]:
    """JOLTS(발표월 − 2개월 자료): 구인·채용·퇴직·해고 수준과 비율, 실업자 1명당 구인. 아직 미갱신이면 빈 목록."""
    ref = _shift((t.year, t.month), -2)
    ids = sorted({s for _, a, b in JOLTS for s in (a, b) if s} | {UNEMPLOYED})
    data = fetch(ids, t.year - (1 if t.month <= 2 else 0))
    probe = data.get(JOLTS[0][1], {})
    if not probe or max(probe) != ref:
        return []
    p = _shift(ref, -1)
    out = [f"JOLTS 세부 ({ref[1]}월, 계절조정 · 지난달 → 이번 달):"]
    for name, lvl, rate in JOLTS:
        v, r = data.get(lvl, {}), data.get(rate, {}) if rate else {}
        if ref not in v or p not in v:
            continue
        line = f"- {name}: {v[p]:,.0f}K → {v[ref]:,.0f}K"
        if ref in r and p in r:
            line += f" (비율 {r[p]:.1f}% → {r[ref]:.1f}%)"
        out.append(line)
    u, o = data.get(UNEMPLOYED, {}), data.get(JOLTS[0][1], {})
    if all(m in u and m in o for m in (ref, p)):
        out.append(f"- 실업자 1명당 구인: {o[p] / u[p]:.2f} → {o[ref] / u[ref]:.2f}")
    return out if len(out) > 1 else []
