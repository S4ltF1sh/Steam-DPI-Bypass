#!/usr/bin/env bash
set -euo pipefail

PLIST_FILE="$HOME/Library/LaunchAgents/com.local.steam-dpi-bypass.plist"

if [[ -f "$PLIST_FILE" ]]; then
  launchctl bootout "gui/$(id -u)" "$PLIST_FILE" 2>/dev/null || launchctl unload "$PLIST_FILE" 2>/dev/null || true
  rm -f "$PLIST_FILE"
  echo "[OK] Removed macOS LaunchAgent: com.local.steam-dpi-bypass."
fi

if command -v networksetup >/dev/null 2>&1; then
  while IFS= read -r svc; do
    [[ -z "$svc" || "$svc" == An\ asterisk* ]] && continue
    svc="${svc#\*}"
    networksetup -setautoproxystate "$svc" off 2>/dev/null || true
  done < <(networksetup -listallnetworkservices)
  echo "[OK] Disabled macOS Auto Proxy PAC."
fi
