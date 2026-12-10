#!/usr/bin/env python3
"""把 storage_state JSON 转成 cfox 可执行的 load_state.js。

仓库里不放任何真实 Cookie；登录态由本地扫码产生，再用这个脚本转成
`cfox run-code --filename=<load_state.js>` 能吃的注入脚本。

usage: make_load_state.py [state.json] [out.js]
"""
import json
import os
import sys
from pathlib import Path

BASE = Path(
    os.environ.get("XHS_STATE_DIR")
    or Path(os.environ.get("CFOX_ROOT") or Path.cwd()) / ".cfox"
)
STATE_JSON = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE / "xhs_state.json"
OUT_JS = Path(sys.argv[2]) if len(sys.argv) > 2 else BASE / "load_state.js"

COOKIE_FIELDS = ("name", "value", "domain", "path", "expires",
                 "httpOnly", "secure", "sameSite")

TEMPLATE = """async page => {
  await page.context().addCookies(__COOKIES__);
  return await page.evaluate(items => {
    for (const [k, v] of Object.entries(items)) localStorage.setItem(k, v);
    return Object.keys(items);
  }, __ITEMS__);
}
"""


def main():
    if not STATE_JSON.exists():
        raise SystemExit(
            f"找不到 {STATE_JSON}，先用 xhs_login.py 扫码登录生成 storage_state"
        )
    state = json.loads(STATE_JSON.read_text())
    cookies = [
        {k: c[k] for k in COOKIE_FIELDS if k in c}
        for c in state.get("cookies", [])
    ]
    items = {}
    for origin in state.get("origins", []):
        for kv in origin.get("localStorage", []):
            items[kv["name"]] = kv["value"]

    body = (
        TEMPLATE.replace("__COOKIES__", json.dumps(cookies, ensure_ascii=False))
        .replace("__ITEMS__", json.dumps(items, ensure_ascii=False))
    )
    OUT_JS.write_text(body)
    print(f"wrote {OUT_JS}: {len(cookies)} cookies, {len(items)} localStorage keys")


if __name__ == "__main__":
    main()
