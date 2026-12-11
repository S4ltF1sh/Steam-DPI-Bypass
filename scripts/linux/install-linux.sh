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
EXTRA_ARGS=""
[[ "$ALL_TRAFFIC" -eq 1 ]] && EXTRA_ARGS=" --pac-all"

if [[ "$ENGINE" == "python" ]]; then
  PY_BIN="$(command -v python3 || true)"
  [[ -z "$PY_BIN" ]] && { echo "[ERR] python3 not found." >&2; exit 1; }
  EXEC_START="\"$PY_BIN\" \"$ROOT_DIR/python/dpi_proxy.py\" --port $PORT --domains \"$DOMAINS_FILE\"$EXTRA_ARGS"
elif [[ "$ENGINE" == "kotlin" ]]; then
  # kotlin-main-kts caches compiled scripts and does not notice changes in
  # @file:Import-ed files: clear it so an updated checkout is recompiled.
  rm -rf "${XDG_CACHE_HOME:-$HOME/.cache}/main.kts.compiled.cache" "${TMPDIR:-/tmp}/main.kts.compiled.cache"
  KT_BIN="$(command -v kotlin || command -v kotlinc || true)"
  [[ -z "$KT_BIN" ]] && { echo "[ERR] kotlin / kotlinc not found." >&2; exit 1; }
  if [[ "$(basename "$KT_BIN")" == "kotlinc" ]]; then
    EXEC_START="\"$KT_BIN\" -script \"$ROOT_DIR/kotlin/dpi_proxy.main.kts\" -- --port $PORT --domains \"$DOMAINS_FILE\"$EXTRA_ARGS"
  else
    EXEC_START="\"$KT_BIN\" \"$ROOT_DIR/kotlin/dpi_proxy.main.kts\" --port $PORT --domains \"$DOMAINS_FILE\"$EXTRA_ARGS"
  fi
else
  echo "[ERR] --engine must be 'python' or 'kotlin'." >&2
  exit 1
fi

# systemd starts user services with a minimal PATH; keep the current one so
# `java` (SDKMAN, custom JDKs, ...) is found by the Kotlin engine.
ENV_LINES="Environment=\"PATH=$PATH\""
if [[ -n "${JAVA_HOME:-}" ]]; then
  ENV_LINES="$ENV_LINES
Environment=\"JAVA_HOME=$JAVA_HOME\""
fi

UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_FILE="$UNIT_DIR/steam-dpi-bypass.service"
mkdir -p "$UNIT_DIR"

cat > "$UNIT_FILE" <<EOF
[Unit]
Description=Steam DPI Bypass Local Proxy ($ENGINE)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=$ROOT_DIR
$ENV_LINES
ExecStart=$EXEC_START
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
EOF

if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
  systemctl --user daemon-reload
  systemctl --user enable --now steam-dpi-bypass.service
  echo "[OK] Installed & started systemd user service: steam-dpi-bypass.service"
else
  echo "[OK] Created unit file: $UNIT_FILE"
  echo "[INFO] systemd user session is not active (e.g. WSL2 without systemd)."
  echo "       Enable systemd in /etc/wsl.conf or run manually: $EXEC_START &"
fi

echo "[INFO] PAC URL: http://127.0.0.1:$PORT/proxy.pac"
echo "       For CLI apps, add to ~/.bashrc: export http_proxy=http://127.0.0.1:$PORT https_proxy=http://127.0.0.1:$PORT"
