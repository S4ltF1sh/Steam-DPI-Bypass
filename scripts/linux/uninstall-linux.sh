#!/usr/bin/env bash
set -euo pipefail

UNIT_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/steam-dpi-bypass.service"

if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
  systemctl --user disable --now steam-dpi-bypass.service 2>/dev/null || true
fi

rm -f "$UNIT_FILE"

if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
  systemctl --user daemon-reload
fi

pkill -f "dpi_proxy\.(py|main\.kts)" 2>/dev/null || true
echo "[OK] Uninstalled Linux service steam-dpi-bypass.service."
