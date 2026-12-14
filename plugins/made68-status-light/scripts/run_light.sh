#!/bin/sh
# POSIX counterpart of run_light.cmd: run the monitor in the foreground.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if command -v python3 >/dev/null 2>&1; then PY=python3; else PY=python; fi
exec "$PY" "$ROOT/main.py" "$@"
