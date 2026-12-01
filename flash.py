"""⚡ 발표 속보 (data/release_flash.py) — launchd로 1분마다 실행 (scripts/install_flash.sh).

발표 시간대(미 동부 평일 08:25~12:30)가 아니면 바로 끝낸다. 텔레그램 설정이 없으면 보내지 않는다.
  python flash.py           # 점검 후 보냄
  python flash.py --dry     # 보내지 않고 출력만 (상태 저장 안 함)
"""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo


def main() -> int:
    from data.release_flash import in_window
    dry = "--dry" in sys.argv
    if not dry and not in_window(datetime.now(ZoneInfo("America/New_York"))):
        return 0
    import alerts  # 텔레그램 전송·로그 설정 재사용
    import config
    from data import release_flash
    if dry:
        release_flash.STATE = config.CACHE_DIR / "release_flash_dry.json"
        for m in release_flash.check(send=print):
            pass
        release_flash.STATE.unlink(missing_ok=True)
        return 0
    if not (config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID):
        return 0
    try:
        release_flash.check(send=alerts.send, channel=alerts.send_channel if config.TELEGRAM_CHANNEL_ID else None,
                            url=alerts.DASHBOARD_URL, log=alerts.log)
    except Exception as e:
        alerts.log.exception(f"발표 속보 실패: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
