#!/bin/sh
set -eu
cd "$(dirname "$0")"
V="$HOME/.local/share/DexterLogin/venv"
python3 -m venv "$V"
"$V/bin/python" -m pip install -r login/requirements.txt
exec "$V/bin/python" -I login/control/launcher.py
