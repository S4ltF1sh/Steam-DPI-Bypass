#!/usr/bin/env bash
set -euo pipefail

PORT=8899
ENGINE="python"
ALL_TRAFFIC=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port) PORT="${2:?}"; shift 2 ;;
    --engine) ENGINE="${2:?}"; shift 2 ;;
    --all-traffic) ALL_TRAFFIC=1; shift ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
DOMAINS_FILE="$ROOT_DIR/domains.txt"
PLIST_DIR="$HOME/Library/LaunchAgents"
PLIST_FILE="$PLIST_DIR/com.local.steam-dpi-bypass.plist"
PAC_URL="http://127.0.0.1:$PORT/proxy.pac"

mkdir -p "$PLIST_DIR"

ARGS_XML=""
if [[ "$ENGINE" == "python" ]]; then
  PY_BIN="$(command -v python3 || true)"
  [[ -z "$PY_BIN" ]] && { echo "[ERR] python3 not found." >&2; exit 1; }
  ARGS_XML="    <string>$PY_BIN</string>
    <string>$ROOT_DIR/python/dpi_proxy.py</string>
    <string>--port</string>
    <string>$PORT</string>
    <string>--domains</string>
    <string>$DOMAINS_FILE</string>"
elif [[ "$ENGINE" == "kotlin" ]]; then
  # kotlin-main-kts caches compiled scripts and does not notice changes in
  # @file:Import-ed files: clear it so an updated checkout is recompiled.
  rm -rf "$HOME/Library/Caches/main.kts.compiled.cache" "${TMPDIR:-/tmp}/main.kts.compiled.cache"
  KT_BIN="$(command -v kotlin || command -v kotlinc || true)"
  [[ -z "$KT_BIN" ]] && { echo "[ERR] kotlin / kotlinc not found." >&2; exit 1; }
  if [[ "$(basename "$KT_BIN")" == "kotlinc" ]]; then
    ARGS_XML="    <string>$KT_BIN</string>
    <string>-script</string>
    <string>$ROOT_DIR/kotlin/dpi_proxy.main.kts</string>
    <string>--</string>
    <string>--port</string>
    <string>$PORT</string>
    <string>--domains</string>
    <string>$DOMAINS_FILE</string>"
  else
    ARGS_XML="    <string>$KT_BIN</string>
    <string>$ROOT_DIR/kotlin/dpi_proxy.main.kts</string>
    <string>--port</string>
    <string>$PORT</string>
    <string>--domains</string>
    <string>$DOMAINS_FILE</string>"
  fi
else
  echo "[ERR] --engine must be 'python' or 'kotlin'." >&2
  exit 1
fi

# launchd starts agents with a minimal PATH; keep the current one so `java`
# (Homebrew, SDKMAN, ...) is found by the Kotlin engine.
ENV_XML="    <key>PATH</key>
    <string>$PATH</string>"
if [[ -n "${JAVA_HOME:-}" ]]; then
  ENV_XML="$ENV_XML
    <key>JAVA_HOME</key>
    <string>$JAVA_HOME</string>"
fi

if [[ "$ALL_TRAFFIC" -eq 1 ]]; then
  ARGS_XML="$ARGS_XML
    <string>--pac-all</string>"
fi

cat > "$PLIST_FILE" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.local.steam-dpi-bypass</string>
  <key>WorkingDirectory</key>
  <string>$ROOT_DIR</string>
  <key>ProgramArguments</key>
  <array>
$ARGS_XML
  </array>
  <key>EnvironmentVariables</key>
  <dict>
$ENV_XML
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>/tmp/steam-dpi-bypass.log</string>
  <key>StandardErrorPath</key>
  <string>/tmp/steam-dpi-bypass.err.log</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)" "$PLIST_FILE" 2>/dev/null || launchctl unload "$PLIST_FILE" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST_FILE" 2>/dev/null || launchctl load -w "$PLIST_FILE"
echo "[OK] Installed & started macOS LaunchAgent: com.local.steam-dpi-bypass ($ENGINE)."

if command -v networksetup >/dev/null 2>&1; then
  while IFS= read -r svc; do
    [[ -z "$svc" || "$svc" == An\ asterisk* ]] && continue
    svc="${svc#\*}"
    networksetup -setautoproxyurl "$svc" "$PAC_URL" 2>/dev/null || true
    networksetup -setautoproxystate "$svc" on 2>/dev/null || true
  done < <(networksetup -listallnetworkservices)
  echo "[OK] Enabled macOS Auto Proxy PAC: $PAC_URL"
fi
