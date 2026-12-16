"""⚡ 발표 속보 (data/release_flash.py) + 🔎 즉시 해석 (data/release_insight.quick_check) — launchd로 1분마다 실행 (scripts/install_flash.sh).

발표 시간대(미 동부 평일 08:10~12:30)도, 🏦 연준·ECB·BOE·BOJ·한은 결정 창(data/cb_flash.py)도 아니면 바로 끝낸다. 텔레그램 설정이 없으면 보내지 않는다.
  python flash.py           # 점검 후 보냄
  python flash.py --dry     # 보내지 않고 출력만 (상태 저장 안 함)
"""
import sys
from datetime import datetime
from zoneinfo import ZoneInfo


def main() -> int:
    from data import cb_flash
    from data.release_flash import in_window
    dry = "--dry" in sys.argv
    now = datetime.now(ZoneInfo("America/New_York"))
    us, cb = in_window(now), cb_flash.in_window(now)
    if not dry and not (us or cb):
        return 0
    import alerts  # 텔레그램 전송·로그 설정 재사용
    import config
    from data import release_flash
    if dry:
        release_flash.STATE = config.CACHE_DIR / "release_flash_dry.json"
        cb_flash.STATE = config.CACHE_DIR / "cb_flash_dry.json"
        release_flash.check(send=print)
        cb_flash.check(send=print)
        release_flash.STATE.unlink(missing_ok=True)
        cb_flash.STATE.unlink(missing_ok=True)
        return 0
    if not (config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID):
        return 0
    channel = alerts.send_channel if config.TELEGRAM_CHANNEL_ID else None
    rc = 0
    from data import release_insight

    def quick(send, channel, url, log):  # ⚡속보 바로 뒤 🔎 즉시 해석 (CPI·PPI·고용·PCE·소매판매·JOLTS·ISM, 숫자만으로 의미·연준)
        release_insight.quick_check(send=send, channel=channel, log=log)
    for run, ok, name in ((release_flash.check, us, "발표 속보"), (quick, us, "발표 즉시 해석"),
                          (cb_flash.check, cb, "통화정책 결정 속보")):
        if not ok:
            continue
        try:
            run(send=alerts.send, channel=channel, url=alerts.DASHBOARD_URL, log=alerts.log)
        except Exception as e:
            alerts.log.exception(f"{name} 실패: {e}")
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
