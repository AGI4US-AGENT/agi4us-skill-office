"""Claude Code watcher.

Source (read-only): ~/.claude/projects/<munged-cwd>/<session-uuid>.jsonl
Each line: {"type": "user"|"assistant"|..., "timestamp": iso,
            "message": {"model", "usage": {...}, "content": [...]}, ...}
Format is officially internal but stable in practice (same source ccusage uses).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .base import AgentState, Tail, Usage

ACTIVE_SECS = 10
WAIT_SECS = 30  # fallback only: the PermissionRequest hook is the real signal
AWAIT_EXPIRE_SECS = 30 * 60  # a dangling tool_use this old is a dead session
FRESH_MTIME = 48 * 3600  # only tail files touched within 48h


class ClaudeCodeWatcher:
    tool = "CLAUDE"

    def __init__(self, root: Path | None = None, store=None):
        self.root = root or (Path.home() / ".claude" / "projects")
        self.store = store
        self.tails: dict[str, Tail] = {}
        self.usage = store.usage_for("CLAUDE") if store else Usage()
        self.sess: dict[str, list[int]] = {}  # file -> [input+output tokens, turns]
        aux = store.aux_for("CLAUDE") if store else {}
        for k, v in (aux.get("sess") or {}).items():
            try:
                self.sess[k] = [int(v[0]), int(v[1])]
            except Exception:
                continue
        self.info: dict[str, dict] = {}  # path -> {ts, tool, model, done}

    def poll(self) -> AgentState:
        agg = AgentState(self.tool)
        now = time.time()
        seen = set()
        try:
            files = list(self.root.glob("*/*.jsonl"))
        except OSError:
            files = []
        for p in files:
            try:
                mt = p.stat().st_mtime
            except OSError:
                continue
            if now - mt > FRESH_MTIME:
                continue
            key = str(p)
            seen.add(key)
            t = self.tails.get(key)
            if t is None:
                pos, seen_mt = ((self.store.pos_for(key)) if self.store else (0, 0.0))
                t = self.tails[key] = Tail(key, pos=pos, seen_mtime=seen_mt)
            self._consume(key, t)

        # drop stale tails
        for key in list(self.tails.keys()):
            if key not in seen:
                del self.tails[key]
                self.sess.pop(key, None)

        if self.store is not None:
            self.store.save_tool(self.tool, self.usage,
                                 {p: (t.pos, t.seen_mtime) for p, t in self.tails.items()},
                                 aux={"sess": self.sess})

        # pick the most recently active session
        best_key, best = None, None
        for key, info in self.info.items():
            if best is None or info.get("mtime", 0) > best.get("mtime", 0):
                best_key, best = key, info
        if best is None or now - best.get("mtime", 0) > 24 * 3600:
            tk, tn = self.usage.today()
            agg.tokens_today, agg.turns_today = tk, tn
            return agg

        age = now - best.get("mtime", 0)
        pending = best.get("pending_tool")
        if age < ACTIVE_SECS:
            st = "running"
        elif pending and WAIT_SECS <= age < AWAIT_EXPIRE_SECS:
            st = "waiting"
        elif age < 24 * 3600:
            st = "idle"
        else:
            st = "offline"
        a = AgentState(self.tool, state=st, model=best.get("model", ""))
        a.last_age = age
        if st == "waiting":
            a.detail = "等:" + pending[:8]
        elif st == "running":
            a.detail = ("执行 " + pending[:8]) if pending else "工作中"
        elif st == "idle":
            a.detail = "空闲"
        a.sess_tokens, a.sess_turns = self.sess.get(best_key, (0, 0))
        tk, tn = self.usage.today()
        a.tokens_today, a.turns_today = tk, tn
        return a

    # ---- internals -------------------------------------------------------

    def _consume(self, key: str, t: Tail) -> None:
        info = self.info.setdefault(key, {"mtime": 0, "pending_tool": None, "model": ""})
        s = self.sess.setdefault(key, [0, 0])
        last_ts = None
        for o in t.poll_json():
            typ = o.get("type")
            ts = o.get("timestamp")
            last_ts = ts or last_ts
            if typ == "assistant":
                msg = o.get("message") or {}
                u = msg.get("usage") or {}
                out = (u.get("output_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
                total = ((u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
                         + (u.get("cache_read_input_tokens") or 0) + (u.get("output_tokens") or 0))
                # count a turn at the last assistant chunk of a message stream is
                # hard from transcripts; approximate turns by messages with output
                if msg.get("model"):
                    info["model"] = msg["model"]
                if out:
                    self.usage.add(ts, out)
                if total:
                    s[0] += max(0, total)
                content = msg.get("content")
                if isinstance(content, list):
                    for blk in content:
                        if isinstance(blk, dict) and blk.get("type") == "tool_use":
                            info["pending_tool"] = (blk.get("name") or "?")[:12]
            elif typ == "user":
                content = (o.get("message") or {}).get("content")
                # a real user prompt (string or text blocks) counts a turn;
                # tool_result-only lines are tool completions
                if isinstance(content, str) and content.strip():
                    s[1] += 1
                elif isinstance(content, list) and any(
                        isinstance(b, dict) and b.get("type") == "text"
                        for b in content):
                    s[1] += 1
                # tool_result arrives on user lines -> tool finished
                if isinstance(content, list):
                    for blk in content:
                        if isinstance(blk, dict) and blk.get("type") == "tool_result":
                            info["pending_tool"] = None
            elif typ == "progress" and isinstance(o.get("toolUseID"), str):
                pass
        # activity = newest of the tail stat mtime and the last event timestamp
        info["mtime"] = max(t.mtime, _epoch(last_ts) if last_ts else 0)


def _epoch(ts) -> float:
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0
