#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
blood --version | grep -F 'blood 0.0.23 '
python3 -m pip install --target .deps -r requirements.txt
make verify
printf 'Add %s to PATH or use %s/codepeek\n' "$PWD" "$PWD"
