#!/bin/bash
# Usage: package.sh ZIP LIBRARY PYTHON...
# Builds a release zip that runs on each given Python, then tests it with each one in an empty folder.
set -euo pipefail
cd "$(dirname "$0")/.."
zip=$PWD/$1 library=$2
shift 2
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/stage/codepeek/.deps"

# tree-sitter and google-re2 need one build per Python version. The version is in the name of the
# compiled file, so the builds share a folder. --no-compile keeps local paths in .pyc files out.
for python; do
  "$python" -m pip install --quiet --no-compile --only-binary :all: --target "$work/deps" -r requirements.txt
  cp -R "$work/deps/." "$work/stage/codepeek/.deps"
  rm -r "$work/deps"
done
cp $(git ls-files LICENSE THIRD_PARTY_NOTICES.md codepeek ':(glob)*.py') "$library" "$work/stage/codepeek"
rm -f "$zip"
(cd "$work/stage" && "$1" -m zipfile -c "$zip" codepeek)

for python; do
  "$python" --version
  user=$(mktemp -d "$work/user.XXXXXX")
  # Unpack the way the README tells users to.
  if [ "$library" = peek.dll ]; then
    powershell -NoProfile -Command "Expand-Archive '$(cygpath -w "$zip")' '$(cygpath -w "$user")'"
  else
    unzip -q "$zip" -d "$user"
  fi
  git archive HEAD fixtures/example | tar -x -C "$user"
  cd "$user/fixtures/example"
  test -x "$user/codepeek/codepeek"
  test -f "$user/codepeek/LICENSE"
  test -f "$user/codepeek/THIRD_PARTY_NOTICES.md"
  "$python" -I "$user/codepeek/codepeek" doctor
  "$python" -I "$user/codepeek/codepeek" index .
  "$python" -I "$user/codepeek/codepeek" definition login | grep '^src/auth.py:3:'
  cd "$OLDPWD"
done
