#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ -n "${DISPLAY:-}" && "${1:-}" != "--monitor" ]]; then
    exec bash install-login.sh
fi
# Preserve the read-only monitor on a headless VPS.
exec python3 monitor/invite_cli.py
