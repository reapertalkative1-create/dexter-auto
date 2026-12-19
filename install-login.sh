#!/bin/sh
set -eu
cd "$(dirname "$0")"
test -f login/DEXTER-SESSION.html || node scripts/local-manager.mjs
python3 -c 'import tkinter' || { echo 'Install python3-tk first'; exit 1; }
V="$HOME/.local/share/DexterLogin/venv"
python3 -m venv "$V"
"$V/bin/python" -m pip install -r login/requirements.txt
"$V/bin/python" -I login/launcher.py --install
"$V/bin/python" -I "$HOME/.local/share/DexterLogin/launcher.py"
