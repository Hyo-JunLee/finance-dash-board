"""Claude 사용량 (개인 화면 전용): scripts/claude_statusline.py가 저장한 rate_limits를 읽어 짧은 문구로.

- 값은 Claude Code를 쓰는 동안에만 갱신됨 → 저장 시각을 함께 보여 줌
- 필드 이름이 문서로 확정되지 않아 여러 이름을 시도 (사용률·초기화 시각)
"""
import json
import time
from datetime import datetime

import config

FILE = config.CACHE_DIR / "claude_usage.json"
WINDOWS = (("five_hour", "세션"), ("seven_day", "주간"))


def _pct(v) -> float | None:
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict):
        for k in ("used_percentage", "utilization", "percent_used", "used_percent", "percentage", "percent"):
            if isinstance(v.get(k), (int, float)):
                x = float(v[k])
                return x * 100 if k == "utilization" and x <= 1 else x
    return None


def _reset(v) -> datetime | None:
    if not isinstance(v, dict):
        return None
    for k in ("resets_at", "reset_at", "resets", "reset_time"):
        x = v.get(k)
        try:
            if isinstance(x, (int, float)):
                return datetime.fromtimestamp(x / 1000 if x > 1e11 else x)
            if isinstance(x, str) and x:
                return datetime.fromisoformat(x.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
        except Exception:
            return None
    return None


def _ago(sec: float) -> str:
    if sec < 90:
        return "방금"
    if sec < 3600:
        return f"{sec / 60:.0f}분 전"
    if sec < 86400:
        return f"{sec / 3600:.0f}시간 전"
    return f"{sec / 86400:.0f}일 전"


def summary(now: float | None = None) -> tuple[str, str] | None:
    """(짧은 문구, 마우스 올렸을 때 설명). 저장된 값이 없거나 사용률을 못 읽으면 None."""
    try:
        d = json.loads(FILE.read_text())
    except Exception:
        return None
    rl = d.get("rate_limits") or {}
    now = now or time.time()
    parts, tips = [], []
    for key, label in WINDOWS:
        p = _pct(rl.get(key))
        if p is None:
            continue
        r = _reset(rl.get(key))
        if r and r.timestamp() <= now:  # 저장 뒤 초기화 시각이 지남 → 옛 사용률 대신 초기화됨 표시
            parts.append(f"{label} 초기화됨")
            continue
        # 세션(5시간)은 초기화 시각을 화면에 바로 표시, 주간은 마우스 올렸을 때만
        parts.append(f"{label} {p:.0f}%" + (f" ({r:%H:%M} 초기화)" if r and key == "five_hour" else ""))
        tips.append(f"{label} {p:.0f}%" + (f" · 초기화 {r:%m/%d %H:%M}" if r else ""))
    if not parts:
        return None
    ago = _ago(now - d.get("saved_at", now))
    return " · ".join(parts) + f" ({ago})", "Claude 사용량 — " + " / ".join(tips) + f" · {ago} 저장 (Claude Code 사용 중에만 갱신)"
