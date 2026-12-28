#!/bin/bash
# Python environment for the federates, the experiment API and the tools.
# Usage: 50-python.sh <requirements.txt>
source "$(dirname "$0")/common.sh"
req=${1:?requirements.txt}
log "Python environment in $PREFIX/venv"
if ! "$PREFIX/venv/bin/python" -m pip --version >/dev/null 2>&1; then
  python3 -m venv --clear "$PREFIX/venv"
  "$PREFIX/venv/bin/pip" install --no-cache-dir --upgrade pip >/dev/null
fi
"$PREFIX/venv/bin/pip" install --no-cache-dir -r "$req"
