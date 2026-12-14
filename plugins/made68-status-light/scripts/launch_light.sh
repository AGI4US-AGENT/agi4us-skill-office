#!/bin/sh
# POSIX counterpart of launch_light.cmd: hook entry, spawns the monitor detached.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if command -v python3 >/dev/null 2>&1; then PY=python3; else PY=python; fi
exec "$PY" "$ROOT/scripts/launch.py" "$@"
