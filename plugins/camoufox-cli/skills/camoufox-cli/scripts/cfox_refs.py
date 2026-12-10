#!/usr/bin/env python3
"""cfox ref alias layer.

Parses playwright-cli aria snapshots into ref -> (role, name, nth), so a
stale ref can be re-resolved semantically with internal:role selectors.
"""
import json
import re
import sys
import time
from pathlib import Path

LINE_RE = re.compile(r'^\s*-\s+([A-Za-z][A-Za-z0-9]*)(?:\s+("(?:[^"\\]|\\.)*"))?\s*(.*)$')
# playwright-cli emits plain refs (e13) locally, and frame-prefixed ones
# (f1e13, f2e22) when attached to a remote server.
REF_RE = re.compile(r'\[ref=((?:f\d+)?e\d+)\]')


def parse(text):
    refs = {}
    alias = {}
    seen = {}
    url = None
    title = None
    m = re.search(r'^- Page URL:\s*(.+)$', text, re.M)
    if m:
        url = m.group(1).strip()
    m = re.search(r'^- Page Title:\s*(.+)$', text, re.M)
    if m:
        title = m.group(1).strip()

    for line in text.splitlines():
        s = line.strip()
        if s.startswith("```") or s.startswith("###"):
            continue
        mm = LINE_RE.match(line)
        if not mm:
            continue
        role = mm.group(1)
        name_json = mm.group(2)
        rest = mm.group(3) or ""
        r = REF_RE.search(rest)
        if not r:
            continue
        ref = r.group(1)
        short = re.sub(r'^f\d+', '', ref)
        if short != ref:
            if short not in alias:
                alias[short] = ref
            elif alias[short] != ref:
                alias[short] = None  # ambiguous across frames
        if name_json:
            try:
                name = json.loads(name_json)
            except Exception:
                name = name_json.strip('"')
        else:
            name = ""
        key = (role, name)
        nth = seen.get(key, 0)
        seen[key] = nth + 1
        refs[ref] = {"role": role, "name": name, "nth": nth}

    return {"url": url, "title": title, "ts": int(time.time()),
            "refs": refs, "alias": alias}


def _lookup(state, ref):
    ref = ref.lstrip("@")
    entry = (state.get("refs") or {}).get(ref)
    if entry is None:
        real = (state.get("alias") or {}).get(ref)
        if real:
            entry = state["refs"].get(real)
    return entry


def resolve(state, ref):
    entry = _lookup(state, ref)
    if not entry:
        return None
    role = entry["role"]
    name = entry.get("name") or ""
    nth = entry.get("nth", 0)
    if name:
        sel = "internal:role=%s[name=%si]" % (role, json.dumps(name, ensure_ascii=False))
    else:
        sel = "internal:role=%s" % role
    if nth:
        sel += " >> nth=%d" % nth
    return sel


def main():
    if len(sys.argv) < 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    mode, state_path = sys.argv[1], Path(sys.argv[2])

    if mode == "parse":
        data = parse(sys.stdin.read())
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        print("cfox: 记录 %d 个 ref 别名 -> %s" % (len(data["refs"]), state_path),
              file=sys.stderr)
        return 0

    if mode == "resolve":
        if not state_path.exists():
            return 1
        sel = resolve(json.loads(state_path.read_text()), sys.argv[3])
        if not sel:
            return 1
        print(sel)
        return 0

    if mode == "alias":
        if not state_path.exists():
            return 1
        d = json.loads(state_path.read_text())
        real = (d.get("alias") or {}).get(sys.argv[3].lstrip("@"))
        if not real:
            return 1
        print(real)
        return 0

    if mode == "show":
        if not state_path.exists():
            print("no refs cached")
            return 1
        d = json.loads(state_path.read_text())
        print("url: %s" % d.get("url"))
        for ref, e in d["refs"].items():
            print("%-5s %-12s %r  nth=%d" % (ref, e["role"], e["name"], e["nth"]))
        return 0

    print("unknown mode: %s" % mode, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
