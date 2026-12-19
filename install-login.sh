#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -c 'import tkinter' || { echo 'Install python3-tk first'; exit 1; }
V="$HOME/.local/share/DexterLogin/venv"
python3 -m venv "$V"
"$V/bin/python" -m pip install -r login/requirements.txt
"$V/bin/python" -I login/launcher.py --install
