#!/bin/bash
# 把已保存的登录态注入共享的 cfox 会话，并回读登录判定。
# usage: xhs_use.sh [url]
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${CFOX_ROOT:-$PWD}"
STATE="${XHS_STATE_DIR:-$ROOT/.cfox}"
PY="${CFOX_PYTHON:-$ROOT/.venv/bin/python}"
CFOX="$HERE/../cfox"
URL="${1:-https://www.xiaohongshu.com/explore}"

export CFOX_ROOT="$ROOT"
mkdir -p "$STATE"

"$PY" "$HERE/make_load_state.py" "$STATE/xhs_state.json" "$STATE/load_state.js" || exit 1

"$CFOX" up
"$CFOX" goto "$URL" >/dev/null 2>&1
"$CFOX" run-code --filename="$STATE/load_state.js" >/dev/null 2>&1
"$CFOX" reload >/dev/null 2>&1
sleep 3

"$CFOX" eval "[...document.querySelectorAll('a')].some(a=>(a.getAttribute('href')||'').includes('/user/profile/'))" \
  > "$STATE/use.out" 2>&1
sed -n '2p' "$STATE/use.out"
