#!/bin/zsh
# Run Sidequest's daily agent flow every morning at 07:00 (macOS launchd).
# It spends model quota every day (whatever provider ~/.sidequest/config.json names), so it is opt-in.
#   ./scripts/install-schedule.sh          install + load
#   ./scripts/install-schedule.sh remove   unload + delete
set -euo pipefail
LABEL=com.sidequest.daily
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
BACKEND="$(cd "$(dirname "$0")/../backend" && pwd)"
UV="$(command -v uv)"

if [[ "${1:-}" == "remove" ]]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"; echo "removed $LABEL"; exit 0
fi

mkdir -p "$HOME/.sidequest/logs"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>$UV</string><string>--directory</string><string>$BACKEND</string>
    <string>run</string><string>sidequest</string><string>daily</string>
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$HOME/.local/bin:$(dirname "$UV"):/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string>
  </dict>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>7</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>$HOME/.sidequest/logs/daily.log</string>
  <key>StandardErrorPath</key><string>$HOME/.sidequest/logs/daily.err</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $LABEL: runs daily at 07:00, logs in ~/.sidequest/logs/"
