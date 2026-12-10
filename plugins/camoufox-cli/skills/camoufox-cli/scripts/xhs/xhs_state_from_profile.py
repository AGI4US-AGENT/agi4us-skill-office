#!/usr/bin/env python3
"""Rebuild a Playwright storage_state JSON from a copied Camoufox profile.

The QR login helper sometimes never writes .cfox/xhs_state.json (its success
signal can miss), but Firefox keeps every cookie in <profile>/cookies.sqlite.
Those rows are plaintext for this build, so we can recover the session.
"""
import json
import os
import sqlite3
import sys
from pathlib import Path

BASE = Path(
    os.environ.get("XHS_STATE_DIR")
    or Path(os.environ.get("CFOX_ROOT") or Path.cwd()) / ".cfox"
)
DB = Path(sys.argv[1]) if len(sys.argv) > 1 else BASE / "prof" / "cookies.sqlite"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else BASE / "xhs_state.json"


def main():
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    cookies = []
    for r in conn.execute(
        "select name,value,host,path,expiry,isSecure,isHttpOnly "
        "from moz_cookies where host like '%xiaohongshu%'"
    ):
        cookies.append({
            "name": r["name"],
            "value": r["value"],
            "domain": r["host"],
            "path": r["path"] or "/",
            "expires": (r["expiry"] / 1000.0) if r["expiry"] else -1,
            "httpOnly": bool(r["isHttpOnly"]),
            "secure": bool(r["isSecure"]),
            "sameSite": "Lax",
        })
    state = {"cookies": cookies, "origins": []}
    OUT.write_text(json.dumps(state, ensure_ascii=False, indent=1))
    print("wrote %s with %d cookies" % (OUT, len(cookies)))
    print("names:", ",".join(c["name"] for c in cookies))
    core = {c["name"]: c["value"] for c in cookies
            if c["name"] in ("web_session", "id_token", "a1", "webId", "gid")}
    for k, v in core.items():
        print("%-12s %s" % (k, v[:16] + "..."))


if __name__ == "__main__":
    main()
