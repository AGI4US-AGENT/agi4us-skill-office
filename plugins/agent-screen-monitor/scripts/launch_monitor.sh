#!/bin/sh
# POSIX counterpart of launch_monitor.cmd: hook entry, detached monitor.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if command -v python3 >/dev/null 2>&1; then PY=python3; else PY=python; fi
exec "$PY" "$ROOT/scripts/launch.py" "$@"
