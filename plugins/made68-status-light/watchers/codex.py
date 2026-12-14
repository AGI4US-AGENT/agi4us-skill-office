"""Codex CLI watcher.

Source (read-only): $CODEX_HOME/sessions/YYYY/MM/DD/rollout-*.jsonl
Each line: {"timestamp": iso, "type": "session_meta"|"turn_context"|"event_msg"|
            "response_item"|"compacted", "payload": {...}}
event_msg payload types of interest:
  token_count (info.total_token_usage cumulative / info.last_token_usage delta),
  task_started / task_complete / agent_message / turn_aborted,
  exec_command_begin / exec_command_end,
  exec_approval_request / apply_patch_approval_request (waiting for the user).
This machine's ~/.codex currently has no sessions; the watcher reports offline
until rollout files appear (unit-tested with fixtures).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from .base import AgentState, Tail, Usage
from . import interactions

ACTIVE_SECS = 10
WAIT_SECS = 120
AWAIT_EXPIRE_SECS = 30 * 60  # approval requests older than this stop counting as waiting
FRESH_MTIME = 48 * 3600

GLOB_PATTERNS = ("*/*/*/rollout-*.jsonl", "*/rollout-*.jsonl", "rollout-*.jsonl")


class CodexWatcher:
    tool = "CODEX"

    def __init__(self, home: Path | None = None, store=None):
        env_home = os.environ.get("CODEX_HOME")
        base = home or Path(env_home or (Path.home() / ".codex"))
        self.root = base / "sessions"
        self.store = store
        self.tails: dict[str, Tail] = {}
        self.usage = store.usage_for("CODEX") if store else Usage()
        self.info: dict[str, dict] = {}   # path -> session state
        aux = store.aux_for("CODEX") if store else {}
        self.info = aux.get("interaction_state") or {}
        if "base" in aux or "sess" in aux:
            self._totals: dict[str, dict] = aux.get("base") or {}
            self.sess: dict[str, list[int]] = {}  # path -> [input+output, turns]
            for k, v in (aux.get("sess") or {}).items():
                try:
                    self.sess[k] = [int(v[0]), int(v[1])]
                except Exception:
                    continue
        else:
            # old aux format: the token_count baseline map itself
            self._totals = aux
            self.sess = {}

    def poll(self) -> AgentState:
        agg = AgentState(self.tool)
        now = time.time()
        seen = set()
        for p in self._fresh_files(now):
            key = str(p)
            seen.add(key)
            t = self.tails.get(key)
            if t is None:
                pos, seen_mt = ((self.store.pos_for(key)) if self.store else (0, 0.0))
                t = self.tails[key] = Tail(key, pos=pos, seen_mtime=seen_mt)
            self._consume(key, t)

        for key in list(self.tails.keys()):
            if key not in seen:
                del self.tails[key]
                self._totals.pop(key, None)
                self.sess.pop(key, None)

        if self.store is not None:
            # keep aux baselines only for tracked sessions
            self._totals = {k: v for k, v in self._totals.items() if k in self.tails}
            self.store.save_tool(self.tool, self.usage,
                                 {p: (t.pos, t.seen_mtime) for p, t in self.tails.items()},
                                 aux={"base": self._totals, "sess": self.sess,
                                      "interaction_state": {k: v for k, v in self.info.items()
                                                            if interactions.live(v, now)}})

        # pick the most recently active session
        best_key, best = None, None
        for key, info in self.info.items():
            priority = (bool(interactions.live(info, now) or
                             (info.get("awaiting") and now - info.get("mtime", 0) < AWAIT_EXPIRE_SECS)),
                        info.get("mtime", 0))
            best_priority = ((bool(interactions.live(best, now) or
                                  (best.get("awaiting") and now - best.get("mtime", 0) < AWAIT_EXPIRE_SECS)),
                              best.get("mtime", 0)) if best is not None else None)
            if best is None or priority > best_priority:
                best_key, best = key, info
        if best is None or now - best.get("mtime", 0) > 24 * 3600:
            tk, tn = self.usage.today()
            agg.tokens_today, agg.turns_today = tk, tn
            return agg

        age = now - best.get("mtime", 0)
        interaction = interactions.live(best, now)
        awaiting = (interaction["label"] if interaction else None) or best.get("awaiting")
        running_tool = best.get("running_tool")
        if awaiting and age < AWAIT_EXPIRE_SECS:
            st = "waiting"
        elif age < ACTIVE_SECS:
            st = "running"
        elif age < 24 * 3600:
            st = "idle"
        else:
            st = "offline"
        a = AgentState(self.tool, state=st, model=best.get("model", ""))
        a.last_age = age
        if st == "waiting":
            a.detail = "等:" + awaiting[:8]
        elif st == "running":
            a.detail = ("执行 " + running_tool[:8]) if running_tool else "工作中"
        elif st == "idle":
            a.detail = "空闲"
        a.sess_tokens, a.sess_turns = self.sess.get(best_key, (0, 0))
        tk, tn = self.usage.today()
        a.tokens_today, a.turns_today = tk, tn
        return a

    # ---- internals -------------------------------------------------------

    def _fresh_files(self, now: float) -> list[Path]:
        if not self.root.exists():
            return []
        files: list[Path] = []
        for pat in GLOB_PATTERNS:
            try:
                files = list(self.root.glob(pat))
            except OSError:
                files = []
            if files:
                break
        out = []
        for p in files:
            try:
                mt = p.stat().st_mtime
            except OSError:
                continue
            if now - mt <= FRESH_MTIME:
                out.append(p)
        return out

    def _consume(self, key: str, t: Tail) -> None:
        info = self.info.setdefault(key, {"mtime": 0, "awaiting": None,
                                          "running_tool": None, "model": ""})
        last_ts = None
        for o in t.poll_json():
            ts = o.get("timestamp")
            last_ts = ts or last_ts
            typ = o.get("type")
            payload = o.get("payload") or {}
            if not isinstance(payload, dict):
                payload = {}
            if typ == "turn_context":
                if payload.get("model"):
                    info["model"] = payload["model"]
            elif typ == "event_msg":
                self._event(info, key, payload, ts)
            elif typ == "response_item":
                interactions.observe(info, payload, _epoch(ts) if ts else time.time())
                self._item(info, payload)
        # activity = newest of the tail stat mtime and the last event timestamp.
        # Codex keeps the rollout handle open, so its stat mtime can lag the
        # appended events by many seconds; the previous value is kept so a live
        # turn cannot drop back to idle between writes.
        info["mtime"] = max(info.get("mtime", 0), t.mtime,
                            _epoch(last_ts) if last_ts else 0)

    def _event(self, info: dict, key: str, p: dict, ts) -> None:
        et = p.get("type")
        interactions.boundary(info, et)
        if et == "token_count":
            inf = p.get("info") or {}
            # total_token_usage is cumulative per session -> the session total
            tot = inf.get("total_token_usage")
            if isinstance(tot, dict):
                self.sess[key] = [max(0, (tot.get("input_tokens") or 0)
                                      + (tot.get("output_tokens") or 0)),
                                  self.sess.get(key, [0, 0])[1]]
            last = inf.get("last_token_usage")
            if isinstance(last, dict):
                out = (last.get("output_tokens") or 0) + \
                      (last.get("reasoning_output_tokens") or 0)
                if out:
                    self.usage.add(ts, out)
                return
            tot = inf.get("total_token_usage")
            if isinstance(tot, dict):
                prev = self._totals.get(key, {})
                out = ((tot.get("output_tokens") or 0) -
                       (prev.get("output_tokens") or 0))
                out += ((tot.get("reasoning_output_tokens") or 0) -
                        (prev.get("reasoning_output_tokens") or 0))
                self._totals[key] = dict(tot)
                if out > 0:
                    self.usage.add(ts, out)
        elif et == "task_started":
            info["running_tool"] = None
            info["awaiting"] = None
        elif et in ("exec_approval_request", "apply_patch_approval_request"):
            name = "patch" if et.startswith("apply_patch") else \
                _cmd_name(p.get("command")) or "cmd"
            info["awaiting"] = name
        elif et == "exec_command_begin":
            info["running_tool"] = _cmd_name(p.get("command")) or "sh"
            info["awaiting"] = None
        elif et == "mcp_tool_call_begin":
            info["running_tool"] = (p.get("invocation") or {}).get("tool", "mcp")
            info["awaiting"] = None
        elif et in ("exec_command_end", "mcp_tool_call_end"):
            info["running_tool"] = None
        elif et in ("task_complete", "turn_aborted", "error", "stream_error"):
            info["running_tool"] = None
            info["awaiting"] = None
            if et == "task_complete":
                self.usage.add(ts, 0, turns=1)
                self.sess.setdefault(key, [0, 0])[1] += 1

    def _item(self, info: dict, p: dict) -> None:
        it = p.get("type")
        if it == "function_call":
            if not info.get("running_tool"):
                info["running_tool"] = (p.get("name") or "?")[:12]
        elif it == "function_call_output":
            # the call finished: without this the detail sticks on "执行 x" and
            # the tool guard keeps reporting running long after the turn ended
            info["running_tool"] = None
        elif it == "local_shell_call":
            if not info.get("running_tool"):
                act = p.get("action") or {}
                info["running_tool"] = _cmd_name(act.get("command")) or "sh"


def _cmd_name(cmd) -> str | None:
    """First token basename of a command list, e.g. ['bash','-lc','x'] -> bash."""
    if isinstance(cmd, list) and cmd:
        first = str(cmd[0])
        # '-lc "long command"' style: take the first word of the string
        word = first.split()[0] if first.split() else first
        return Path(word).name[:12]
    return None


def _epoch(ts) -> float:
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0
