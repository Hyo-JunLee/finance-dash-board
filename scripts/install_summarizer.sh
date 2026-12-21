#!/bin/zsh
# AI 요약(summarize.py: 뉴스 이슈 + 텔레그램 리서치 + 바이사이드 관점 + 미국 기업 뉴스(08:30만), 10년물 판단은 alerts.py가 주간·이벤트 때만)을 launchd에 등록: 매일 08:30 · 16:00
# 오늘의 이슈만 12:00 · 22:00 한 번 더 (새 기사 30건 이상일 때만, summarize.NEWS_SLOTS)
# 밤사이 정리(미국장)는 화~토 00:00 · 06:30 (summarize.OVERNIGHT_SLOTS, 3시간 안에만 따라잡기)
# 정시 실행이 실패·누락돼도 10분마다 따라잡기 점검으로 그 회차를 다시 돌린다(summarize.py --catchup). 해제: zsh scripts/install_summarizer.sh uninstall
set -e
LABEL="com.kevinlee.market-dashboard-summarizer"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PROJECT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="$HOME/.pyenv/versions/3.11.0/bin/python3"

if [[ "$1" == "uninstall" ]]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  echo "해제 완료: $LABEL"
  exit 0
fi

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$PYTHON</string>
        <string>$PROJECT/summarize.py</string>
        <string>--catchup</string>
    </array>
    <key>WorkingDirectory</key><string>$PROJECT</string>
    <key>EnvironmentVariables</key>
    <dict>
        <!-- claude CLI(/opt/homebrew/bin)와 그 실행에 필요한 node를 찾을 수 있게 -->
        <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    </dict>
    <key>StartCalendarInterval</key>
    <array>
        <dict><key>Hour</key><integer>8</integer><key>Minute</key><integer>30</integer></dict>
        <dict><key>Hour</key><integer>16</integer><key>Minute</key><integer>0</integer></dict>
        <dict><key>Hour</key><integer>12</integer><key>Minute</key><integer>0</integer></dict>
        <dict><key>Hour</key><integer>22</integer><key>Minute</key><integer>0</integer></dict>
        <dict><key>Hour</key><integer>0</integer><key>Minute</key><integer>0</integer></dict>
        <dict><key>Hour</key><integer>6</integer><key>Minute</key><integer>30</integer></dict>
    </array>
    <!-- 10분마다 따라잡기 점검: 정시에 맥이 꺼져 있었거나 인터넷 없이 깨어나 실패했으면 그 회차를 다시 돌린다
         (이미 성공한 회차면 아무것도 하지 않음) -->
    <key>StartInterval</key><integer>600</integer>
    <key>StandardOutPath</key><string>$PROJECT/collected/summarize.log</string>
    <key>StandardErrorPath</key><string>$PROJECT/collected/summarize.log</string>
</dict>
</plist>
PLIST

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "등록 완료: $LABEL (매일 08:30·16:00, 이슈만 12:00·22:00, 밤사이 정리 00:00·06:30 + 10분마다 따라잡기, 로그: collected/summarize.log)"
