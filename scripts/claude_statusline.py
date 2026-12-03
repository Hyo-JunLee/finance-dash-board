"""Claude Code 상태줄 스크립트: stdin JSON의 rate_limits를 대시보드 캐시로 저장하고 짧은 상태줄 텍스트 출력.

- ~/.claude/settings.json 의 statusLine.command 로 실행됨 (Claude Code를 쓰는 동안에만 갱신)
- 저장 항목: rate_limits 원본 + 저장 시각 + 최상위 키 목록(필드 이름 확인용). 대화 내용·경로는 저장하지 않음
- 실패해도 상태줄을 깨지 않게 모든 예외를 삼킴
"""
import json
import sys
import time
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / ".cache" / "claude_usage.json"


def _pct(v):
    """rate_limits 항목 하나에서 사용률(%)을 찾음 (필드 이름이 확정되지 않아 여러 이름을 시도)."""
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict):
        for k in ("used_percentage", "utilization", "percent_used", "used_percent", "percentage", "percent"):
            if isinstance(v.get(k), (int, float)):
                x = float(v[k])
                return x * 100 if x <= 1 and k == "utilization" else x
    return None


def main() -> None:
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except Exception:
        data = {}
    rl = data.get("rate_limits")
    if rl is not None:
        try:
            OUT.parent.mkdir(exist_ok=True)
            tmp = OUT.with_suffix(".tmp")
            tmp.write_text(json.dumps({"saved_at": time.time(), "rate_limits": rl,
                                       "keys": sorted(data)}, ensure_ascii=False))
            tmp.replace(OUT)
        except Exception:
            pass
    parts = []
    if isinstance(rl, dict):
        for key, label in (("five_hour", "세션"), ("seven_day", "주간")):
            p = _pct(rl.get(key))
            if p is not None:
                parts.append(f"{label} {p:.0f}%")
    model = (data.get("model") or {}).get("display_name") if isinstance(data.get("model"), dict) else None
    print(" · ".join([x for x in [model] if x] + parts) or "Claude")


if __name__ == "__main__":
    main()
