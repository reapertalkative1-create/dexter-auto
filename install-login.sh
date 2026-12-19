#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -c 'import tkinter' || { echo 'Install python3-tk first'; exit 1; }
python3 -I login/launcher.py --install
