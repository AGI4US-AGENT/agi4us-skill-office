"""Shared watcher infrastructure: state model, tail reader, usage bookkeeping."""

from __future__ import annotations

import ctypes
import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# states: running / waiting / idle / offline
STATE_ORDER = {"waiting": 3, "running": 2, "idle": 1, "offline": 0}


@dataclass
class AgentState:
    tool: str
    state: str = "offline"
    detail: str = ""              # short text (CN/ASCII) shown on the row
    model: str = ""
    tokens_today: int = 0         # output (completion+reasoning) tokens today
    turns_today: int = 0
    last_age: float = 1e9         # seconds since last event
    ctx_tokens: int = 0           # current context size, if known
    sub_active: int = 0           # number of active sessions/instances
    sess_tokens: int = 0          # running session's cumulative input+output tokens
    sess_turns: int = 0           # turns in the running session
    rate_pct: int | None = None   # Codex's OpenAI rate-limit remaining %

    def merge(self, other: "AgentState") -> None:
        """Fold a per-session state into an aggregate tool state."""
        self.tokens_today += other.tokens_today
        self.turns_today += other.turns_today
        self.sub_active += 1 if other.state != "offline" else 0
        if STATE_ORDER.get(other.state, 0) > STATE_ORDER.get(self.state, 0):
            self.state = other.state
            self.detail = other.detail
            self.model = other.model
            self.ctx_tokens = other.ctx_tokens
            self.rate_pct = other.rate_pct
            self.last_age = other.last_age
        elif self.state == other.state and other.last_age < self.last_age:
            self.detail = other.detail or self.detail
            self.rate_pct = other.rate_pct or self.rate_pct
            self.last_age = other.last_age


def fmt_tokens(n: int) -> str:
    if n >= 1_000_000:
        s = f"{n / 1_000_000:.2f}M"
    elif n >= 10_000:
        s = f"{n / 1000:.0f}k"
    elif n >= 1000:
        s = f"{n / 1000:.1f}k"
    else:
        s = str(n)
    return s


def pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if h:
                k32.CloseHandle(h)
                return True
            return False
        except Exception:
            return False
    try:
        if Path(f"/proc/{int(pid)}/stat").exists():
            text = Path(f"/proc/{int(pid)}/stat").read_text()
            close = text.rfind(")")
            fields = text[close + 2:].split()
            return bool(fields) and fields[0] != "Z"
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError):
        return False


def day_of(ts: str | float | None) -> str:
    """Local date key for an ISO timestamp or epoch float."""
    try:
        if ts is None:
            d = datetime.now()
        elif isinstance(ts, str):
            d = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
        else:
            d = datetime.fromtimestamp(ts)
        return d.strftime("%Y-%m-%d")
    except Exception:
        return datetime.now().strftime("%Y-%m-%d")


class Usage:
    """Day-keyed output-token/turn totals."""

    def __init__(self) -> None:
        self.tokens: dict[str, int] = {}
        self.turns: dict[str, int] = {}

    def add(self, ts, out_tokens: int = 0, turns: int = 0) -> None:
        k = day_of(ts)
        self.tokens[k] = self.tokens.get(k, 0) + max(0, out_tokens)
        self.turns[k] = self.turns.get(k, 0) + max(0, turns)

    def today(self, now: datetime | None = None) -> tuple[int, int]:
        k = (now or datetime.now()).strftime("%Y-%m-%d")
        return self.tokens.get(k, 0), self.turns.get(k, 0)


class Tail:
    """Incremental line reader for an append-only file (survives truncation)."""

    def __init__(self, path: str, pos: int = 0, seen_mtime: float = 0.0):
        self.path = path
        self.pos = pos
        self._buf = b""
        self.mtime: float = 0
        self.seen_mtime: float = seen_mtime

    def poll(self) -> list[str]:
        """Return newly appended complete lines (utf-8)."""
        try:
            st = os.stat(self.path)
        except OSError:
            self.pos = 0
            self._buf = b""
            return []
        self.mtime = st.st_mtime
        if st.st_size < self.pos:  # truncated / rotated
            self.pos = 0
        if st.st_size == self.pos and not self._buf:
            if st.st_mtime == self.seen_mtime:
                return []
            # same size but mtime moved: rewritten in place -> re-read
            self.pos = 0
        self.seen_mtime = st.st_mtime
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return []
        self.pos += len(data)
        self._buf += data
        lines = self._buf.split(b"\n")
        self._buf = lines.pop()  # last piece may be partial
        out = []
        for raw in lines:
            s = raw.strip()
            if s:
                out.append(s.decode("utf-8", errors="replace"))
        return out

    def poll_json(self) -> list[dict]:
        objs = []
        for ln in self.poll():
            try:
                o = json.loads(ln)
                if isinstance(o, dict):
                    objs.append(o)
            except Exception:
                continue
        return objs


def tail_jsonl_line(path: str, max_bytes: int = 512 * 1024) -> list[str]:
    """One-shot read of the tail of a JSONL file (for first-sight sampling)."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                f.readline()  # skip partial line
            return [ln.decode("utf-8", errors="replace").strip()
                    for ln in f if ln.strip()]
    except OSError:
        return []


class UsageStore:
    """Persists per-tool day totals and per-file read offsets across monitor
    restarts, so replaying a session file does not double-count usage.
    JSON shape: {"usage": {tool: {day: [tokens, turns]}},
                 "pos": {path: [pos, seen_mtime]},
                 "aux": {tool: {...}}}
    """

    def __init__(self, path):
        self.path = Path(path)
        self.data: dict = {}
        try:
            o = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(o, dict):
                self.data = o
        except Exception:
            self.data = {}
        self._sig: tuple | None = None

    def usage_for(self, tool: str) -> Usage:
        u = Usage()
        for day, v in (self.data.get("usage", {}).get(tool) or {}).items():
            try:
                tk, tn = v
            except Exception:
                continue
            u.tokens[day] = tk
            u.turns[day] = tn
        return u

    def pos_for(self, path: str) -> tuple[int, float]:
        v = (self.data.get("pos", {}) or {}).get(path)
        try:
            return int(v[0]), float(v[1])
        except Exception:
            return 0, 0.0

    def aux_for(self, tool: str) -> dict:
        a = self.data.get("aux", {}).get(tool)
        return a if isinstance(a, dict) else {}

    def save_tool(self, tool: str, usage: Usage, positions: dict,
                  aux: dict | None = None) -> None:
        """Persist one tool's day totals, tail positions and opaque aux state.
        positions: {path: (pos, seen_mtime)} — the full set of tracked files;
        stale entries are dropped. Writes only when something changed."""
        usage_map = {d: [usage.tokens.get(d, 0), usage.turns.get(d, 0)]
                     for d in usage.tokens}
        pos_map = {p: [pos, mt] for p, (pos, mt) in positions.items()}
        sig = (tool, json.dumps(usage_map, sort_keys=True),
               json.dumps(pos_map, sort_keys=True),
               json.dumps(aux or {}, sort_keys=True))
        if sig == self._sig:
            return
        self._sig = sig
        self.data.setdefault("usage", {})[tool] = usage_map
        pos = self.data.setdefault("pos", {})
        pos.update(pos_map)
        for k in list(pos.keys()):  # drop files no longer tracked
            if k not in pos_map:
                del pos[k]
        if aux is not None:
            self.data.setdefault("aux", {})[tool] = aux
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data), encoding="utf-8")
            os.replace(tmp, self.path)
        except Exception:
            pass
