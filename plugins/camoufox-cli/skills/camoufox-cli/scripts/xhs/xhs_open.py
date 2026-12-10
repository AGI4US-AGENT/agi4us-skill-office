#!/usr/bin/env python3
"""Open Xiaohongshu with the saved login state, outside cfox.

usage: xhs_open.py [url] [--shot out.png]

Injects .cfox/xhs_state.json (cookies + localStorage) through add_cookies, so
it does not hit the camoufox `state-load` / new_context(storage_state) schema
bug. Prints whether the session is recognised as logged in.
"""
import json
import os
import sys
from pathlib import Path

from camoufox.sync_api import Camoufox

STATE = Path(
    os.environ.get("XHS_STATE_DIR")
    or Path(os.environ.get("CFOX_ROOT") or Path.cwd()) / ".cfox"
)
STATE_JSON = STATE / "xhs_state.json"

CHECK = """() => {
  const a = document.querySelector('.side-bar a[href*="/user/profile/"]');
  const side = ((document.querySelector('.side-bar') || {}).innerText || '');
  return {
    url: location.href,
    loggedIn: !!a,
    profile: a ? a.getAttribute('href') : null,
    sideHasLogin: side.indexOf('登录') >= 0,
    notes: document.querySelectorAll('.note-item').length
  };
}"""


def main():
    args = [a for a in sys.argv[1:]]
    shot = None
    if "--shot" in args:
        i = args.index("--shot")
        shot = args[i + 1]
        del args[i:i + 2]
    url = args[0] if args else "https://www.xiaohongshu.com/explore"
    state = json.loads(STATE_JSON.read_text())
    with Camoufox(headless=True, geoip=True, humanize=True, os=["windows"],
                  canvas_noise=False, i_know_what_im_doing=True) as b:
        ctx = b.new_context()
        ctx.add_cookies(state["cookies"])
        page = ctx.new_page()
        page.goto("https://www.xiaohongshu.com/explore", wait_until="domcontentloaded")
        page.evaluate(
            "items => { for (const [k, v] of Object.entries(items))"
            " localStorage.setItem(k, v); }",
            {kv["name"]: kv["value"]
             for o in state.get("origins", [])
             for kv in o.get("localStorage", [])},
        )
        if url != "https://www.xiaohongshu.com/explore":
            page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(5000)
        print(json.dumps(page.evaluate(CHECK), ensure_ascii=False))
        if shot:
            page.screenshot(path=shot)
            print("shot:", shot)
        ctx.storage_state(path=str(STATE / "xhs_state_live.json"))


if __name__ == "__main__":
    main()
