"""Grok Build (agi4us) watcher.

Sources (all read-only):
  ~/.agi4us/active_sessions.json                     live sessions {session_id, pid, cwd}
  ~/.agi4us/logs/unified.jsonl                       turn.phase_transition + shell.turn.inference_done
  ~/.agi4us/sessions/<quoted-cwd>/<sid>/updates.jsonl  tool_call / tool_call_update / awaiting approval
  ~/.agi4us/sessions/<quoted-cwd>/<sid>/plan_mode.json awaiting_plan_approval
  ~/.agi4us/sessions/<quoted-cwd>/<sid>/summary.json   model id
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse
from pathlib import Path

from .base import AgentState, STATE_ORDER, Tail, Usage, pid_alive

PHASE_CN = {
    "thinking": "思考中",
    "responding": "回复中",
    "writing_tool_call": "准备工具",
    "tool_running": "执行工具",
    "waiting_model": "等待模型",
    "waiting_task_output": "等任务输出",
    "retrying": "重试中",
    "idle": "空闲",
}

ACTIVE_SECS = 15
IDLE_SECS = 120


class GrokBuildWatcher:
    tool = "AGI4US"

    def __init__(self, home: Path | None = None, store=None):
        self.home = home or (Path.home() / ".agi4us")
        self.store = store
        self.log_tail: Tail | None = None
        self.updates: dict[str, Tail] = {}
        self.usage = store.usage_for(self.tool) if store else Usage()
        aux = store.aux_for(self.tool) if store else {}
        self.sess: dict[str, list[int]] = {}  # sid -> [input+output tokens, turns]
        for sid, v in (aux.get("sess") or {}).items():
            try:
                self.sess[sid] = [int(v[0]), int(v[1])]
            except Exception:
                continue
        self._cur: str | None = aux.get("cur")  # session shown on the screen
        self.phase: dict[str, str] = {}
        self.last_ts: dict[str, float] = {}
        self.tool_now: dict[str, tuple[str, str]] = {}  # sid -> (tool title, status)
        self.plan_wait: dict[str, bool] = {}
        self.model: dict[str, str] = {}
        self._summary_mtime: dict[str, float] = {}

    # ---- helpers ---------------------------------------------------------

    def _session_dir(self, sid: str, cwd: str) -> Path:
        quoted = urllib.parse.quote(cwd, safe="")
        return self.home / "sessions" / quoted / sid

    def _read_active_sessions(self) -> list[dict]:
        p = self.home / "active_sessions.json"
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _stored_pos(self, path: str) -> tuple[int, float]:
        if self.store is not None:
            return self.store.pos_for(path)
        return 0, 0.0

    # ---- main ------------------------------------------------------------

    def poll(self) -> AgentState:
        log = self.home / "logs" / "unified.jsonl"
        if self.log_tail is None or self.log_tail.path != str(log):
            pos, seen = self._stored_pos(str(log))
            self.log_tail = Tail(str(log), pos=pos, seen_mtime=seen)
        for o in self.log_tail.poll_json():
            sid = o.get("sid")
            msg = o.get("msg")
            ts = o.get("ts")
            if not sid:
                continue
            if msg == "turn.phase_transition":
                to = (o.get("ctx") or {}).get("to")
                if to:
                    self.phase[sid] = to
                self.last_ts[sid] = _epoch(ts)
            elif msg == "shell.turn.inference_done":
                c = o.get("ctx") or {}
                out = (c.get("completion_tokens") or 0) + (c.get("reasoning_tokens") or 0)
                self.usage.add(ts, out, turns=1)
                s = self.sess.setdefault(sid, [0, 0])
                s[0] += (c.get("prompt_tokens") or 0) + (c.get("completion_tokens") or 0)
                s[1] += 1
                self.last_ts[sid] = _epoch(ts)

        sessions = self._read_active_sessions()
        now = time.time()
        agg = AgentState(self.tool)
        best_rank, best_age, best_sid = -1, 1e9, None
        for s in sessions:
            sid = s.get("session_id")
            if not sid:
                continue
            cwd = s.get("cwd", "")
            sdir = self._session_dir(sid, cwd)

            # session-scoped tails: updates.jsonl + plan_mode + summary
            up = sdir / "updates.jsonl"
            t = self.updates.get(sid)
            if t is None or t.path != str(up):
                pos, seen = self._stored_pos(str(up))
                t = self.updates[sid] = Tail(str(up), pos=pos, seen_mtime=seen)
            waiting_flag = False
            for o in t.poll_json():
                u = o.get("params", {}).get("update", {}) if "params" in o else o.get("update", {})
                kind = u.get("sessionUpdate")
                if kind == "tool_call":
                    title = u.get("title") or ""
                    st = u.get("status") or "in_progress"
                    self.tool_now[sid] = (title, st)
                    self.last_ts[sid] = _epoch_ts(o.get("timestamp"))
                elif kind == "tool_call_update":
                    st = u.get("status")
                    if st in ("completed", "failed"):
                        self.tool_now.pop(sid, None)
                    else:
                        self.tool_now[sid] = (u.get("title") or "", st or "in_progress")
                    waiting_flag = waiting_flag or st == "pending"
                    self.last_ts[sid] = _epoch_ts(o.get("timestamp"))
            pm = sdir / "plan_mode.json"
            try:
                pmo = json.loads(pm.read_text(encoding="utf-8"))
                self.plan_wait[sid] = bool(pmo.get("awaiting_plan_approval"))
            except Exception:
                self.plan_wait[sid] = False
            sm = sdir / "summary.json"
            try:
                mt = sm.stat().st_mtime
                if mt != self._summary_mtime.get(sid):
                    self._summary_mtime[sid] = mt
                    self.model[sid] = json.loads(sm.read_text(encoding="utf-8")).get("current_model_id", "")
            except Exception:
                pass

            # state inputs computed after this poll's events are consumed
            alive = pid_alive(s.get("pid"))
            last = self.last_ts.get(sid, 0)
            age = now - last if last else 1e9

            if not alive and age > ACTIVE_SECS:
                st = "offline"
            elif waiting_flag or self.plan_wait.get(sid):
                st = "waiting"
            elif age < ACTIVE_SECS:
                st = "running"
            elif alive:
                st = "idle" if age > IDLE_SECS else "running"
            else:
                st = "offline"

            a = AgentState(self.tool, state=st)
            a.last_age = age
            a.model = self.model.get(sid, "")
            phase = self.phase.get(sid, "")
            tool_title, tool_status = self.tool_now.get(sid, ("", ""))
            if st == "waiting":
                a.detail = "等计划确认" if self.plan_wait.get(sid) else "等:" + _clip(tool_title or "?", 8)
            elif tool_title and tool_status in ("in_progress", "pending", None, ""):
                a.detail = _clip(tool_title, 12)
            elif phase:
                a.detail = PHASE_CN.get(phase, phase[:10])
            r = STATE_ORDER.get(st, 0)
            if r > best_rank or (r == best_rank and age < best_age):
                best_rank, best_age, best_sid = r, age, sid
            agg.merge(a)

        tk, tn = self.usage.today()
        agg.tokens_today, agg.turns_today = tk, tn
        # follow the shown session only when it has fresh activity (after a
        # restart last_ts is empty and best_sid would be an arbitrary session)
        if best_sid is not None and self.last_ts.get(best_sid):
            self._cur = best_sid
        if self._cur is not None:
            agg.sess_tokens, agg.sess_turns = self.sess.get(self._cur, (0, 0))
        # keep only recent sessions in the counter map
        keep = sorted(self.sess, key=lambda s: self.last_ts.get(s, 0.0), reverse=True)[:8]
        if self._cur is not None and self._cur not in keep:
            keep.insert(0, self._cur)
        self.sess = {s: self.sess[s] for s in keep if s in self.sess}
        if self.store is not None:
            positions = {}
            if self.log_tail is not None:
                positions[self.log_tail.path] = (self.log_tail.pos, self.log_tail.seen_mtime)
            for t in self.updates.values():
                positions[t.path] = (t.pos, t.seen_mtime)
            self.store.save_tool(self.tool, self.usage, positions,
                                 aux={"sess": self.sess, "cur": self._cur})
        return agg


def _epoch(ts) -> float:
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def _epoch_ts(sec: float | int | None) -> float:
    try:
        return float(sec)
    except (TypeError, ValueError):
        return 0.0


def _clip(s: str, n: int) -> str:
    s = (s or "").replace("\n", " ").strip()
    return s[:n] + "…" if len(s) > n else s
