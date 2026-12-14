"""Hook entry: record a pending permission prompt for the status monitors.

Claude Code (`PermissionRequest`, `PreToolUse`, `PostToolUse`, ...) and Codex
(`PermissionRequest`, `PreToolUse`, ...) pipe the event JSON on stdin; this
writes it to the monitors' shared state files, so a permission prompt becomes
an approval state within one poll instead of being guessed from the transcript.

  python state_hook.py set [CLAUDE|CODEX]     # a prompt is on screen
  python state_hook.py clear [CLAUDE|CODEX]   # resolved / turn ended

State is keyed by session and request identity under an OS file lock.
A tool completion only clears its matching request; lifecycle boundaries clear the session. Every entry carries its own expiry so
a missed clear cannot pin the screen yellow forever.
"""

from __future__ import annotations

import json
import hashlib
import tempfile
import traceback
from contextlib import contextmanager
import os
import sys
import time
from pathlib import Path

# both monitors read their own copy; writing both keeps the mini-screen and the
# keyboard in lockstep regardless of which host raised the prompt
STATE_DIRS = (Path.home() / ".made68-status-light",
              Path.home() / ".agent-screen-monitor")
TTL = float(os.environ.get("STATUS_HOOK_TTL", "600"))

# A `set` must mean "the agent is blocked on the user", never "there is a
# notification". Hosts reach this script through different events: Claude Code
# sends PermissionRequest, Grok Build only has a notification bucket (no
# permission_request event), and both also emit idle "waiting for your input"
# notifications. Match the prompt text so only the approval ones paint.
PERMISSION_HINTS = ("permission", "approval", "approve", "confirm", "allow",
                    "许可", "权限", "批准", "授权", "确认", "审批", "同意")

# Prompts that block on the user in every permission mode: an AskUserQuestion
# dialog or an MCP elicitation is never auto-answered, so the mode must not
# suppress them (Grok Build auto-approves tools in bypassPermissions, not
# questions).
BLOCKING_HINTS = ("question", "elicitation", "计划审批", "确认计划")

# Long host tool names are unreadable on a 160px-wide screen.
DISPLAY_TOOL = {"ask_user_question": "提问", "exit_plan_mode": "计划"}

# Permission modes where the host approves on its own: no tool prompt can block
# on the user, so a `permission_prompt` notification is noise (Grok Build emits
# one for every tool call even with permission_mode=auto).
AUTO_MODES = ("auto", "yolo", "bypasspermissions", "bypass_permissions", "never")


@contextmanager
def _locked(directory: Path, timeout: float = 0.7):
    """Serialize the entire read/modify/write across both plugins and processes.

    OS locks release automatically on process exit, including a killed hook.
    """
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "hook-state.lock").open("a+b") as handle:
        handle.seek(0, 2)
        if not handle.tell():
            handle.write(b"0")
            handle.flush()
        deadline = time.monotonic() + timeout
        while True:
            try:
                handle.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"state lock timed out: {directory}")
                time.sleep(0.01)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _read(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"expected an object in {path}")
    return value


def _write(path: Path, sessions: dict) -> None:
    # Call only while holding the directory lock. Unique temp names also
    # prevent collisions with older installed copies during an upgrade.
    if not sessions:
        path.unlink(missing_ok=True)
        return
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"sessions": sessions}, stream, ensure_ascii=False)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _payload() -> dict:
    raw = sys.stdin.read()
    value = json.loads(raw) if raw.strip() else {}
    if not isinstance(value, dict):
        raise ValueError("hook stdin must be a JSON object")
    return value


def _report_error(context: str) -> None:
    message = time.strftime("%Y-%m-%d %H:%M:%S ") + context + "\n" + traceback.format_exc()
    if sys.stderr is not None:
        sys.stderr.write(message)
    for directory in STATE_DIRS:
        try:
            directory.mkdir(parents=True, exist_ok=True)
            with (directory / "hook_errors.log").open("a", encoding="utf-8") as stream:
                stream.write(message + "\n")
        except OSError:
            continue  # stderr remains available when the log disk is unwritable


def _trace(action: str, host: str, ev: dict) -> None:
    """Diagnostics: prove the hook ran and what the host actually sent."""
    try:
        d = Path.home() / ".agent-screen-monitor"
        d.mkdir(parents=True, exist_ok=True)
        msg = ev.get("message") or ev.get("tool_name") or ev.get("toolName") or ""
        mode = str(ev.get("permissionMode") or ev.get("permission_mode") or "")
        name = str(ev.get("hook_event_name") or ev.get("hookEventName") or "-")
        use_id = str(ev.get("toolUseId") or ev.get("tool_use_id") or "")[:6]
        now = time.time()
        with (d / "hook_trace.log").open("a", encoding="utf-8") as f:
            f.write("%s.%03d py %s %s %s sid=%s%s%s %s\n" % (
                time.strftime("%m-%d %H:%M:%S"), (now % 1) * 1000,
                action, name, host or "-",
                str(ev.get("session_id") or ev.get("thread_id") or "")[:8],
                (" mode=" + mode) if mode else "",
                (" id=" + use_id) if use_id else "",
                str(msg)[:60].replace("\n", " ")))
    except Exception:
        pass


def _is_permission_prompt(ev: dict) -> bool:
    ntype = str(ev.get("notificationType") or ev.get("notification_type") or "").lower()
    msg = str(ev.get("message") or "")
    low = msg.lower()
    # A question or an elicitation blocks in every mode, so it is checked
    # before the auto-mode bail-out.
    if any(h in ntype for h in ("question", "elicitation")):
        return True
    if any(h in low for h in BLOCKING_HINTS):
        return True
    mode = str(ev.get("permissionMode") or ev.get("permission_mode") or "").lower()
    if mode in AUTO_MODES:
        return False
    name = str(ev.get("hook_event_name") or ev.get("hookEventName") or "").lower()
    if name == "permissionrequest":
        return True
    if "permission" in ntype or "approval" in ntype:
        return True
    if not msg:
        # nothing to judge: keep the previous behaviour for hosts whose
        # approval payload carries no message
        return True
    return any(h in low for h in PERMISSION_HINTS)


LAST_TOOL = "last_tool.json"
LAST_TOOL_SECS = 30.0


def _remember_tool(d: Path, sid: str, tool: str, now: float) -> None:
    """Grok Build's permission notification carries no tool name, but its
    pre_tool_use came in just before with one; keep it for the set that
    follows."""
    sessions = _read(d / LAST_TOOL).get("sessions")
    if not isinstance(sessions, dict):
        sessions = {}
    sessions = {k: v for k, v in sessions.items()
                if isinstance(v, dict) and now - float(v.get("ts") or 0) < 60}
    sessions[sid] = {"tool": tool[:24], "ts": now}
    _write(d / LAST_TOOL, sessions)


def _last_tool(d: Path, sid: str, now: float) -> str:
    entry = (_read(d / LAST_TOOL).get("sessions") or {}).get(sid)
    if isinstance(entry, dict) and now - float(entry.get("ts") or 0) < LAST_TOOL_SECS:
        return str(entry.get("tool") or "")
    return ""


def _identity(ev: dict) -> tuple[str, str, str]:
    tool = str(ev.get("tool_name") or ev.get("tool") or ev.get("toolName") or "")
    use_id = str(ev.get("tool_use_id") or ev.get("toolUseId") or "")
    # Codex PermissionRequest may omit tool_use_id. Exact tool + arguments
    # then provides a conservative fallback; tool name alone is unsafe.
    fingerprint = ""
    if tool and "tool_input" in ev:
        fingerprint = hashlib.sha256(json.dumps(
            [tool, ev["tool_input"]], sort_keys=True, ensure_ascii=True).encode()).hexdigest()
    return tool, use_id, fingerprint


def _update(directory: Path, action: str, host: str, ev: dict) -> None:
    sid = str(ev.get("session_id") or ev.get("thread_id") or "default")
    event = str(ev.get("hook_event_name") or ev.get("hookEventName") or "").lower()
    tool, use_id, fingerprint = _identity(ev)
    now = time.time()
    with _locked(directory):
        path = directory / "pending.json"
        sessions = _read(path).get("sessions", {})
        if not isinstance(sessions, dict):
            raise ValueError(f"invalid sessions in {path}")
        sessions = {k: v for k, v in sessions.items()
                    if isinstance(v, dict) and float(v.get("expire_at") or 0) > now}
        if action == "set":
            display = DISPLAY_TOOL.get(tool, tool) or _last_tool(directory, sid, now)
            key = json.dumps([sid, ev.get("turn_id") or "", use_id or fingerprint or "unknown"])
            sessions[key] = {"session_id": sid, "turn_id": ev.get("turn_id") or "",
                             "tool_use_id": use_id, "fingerprint": fingerprint,
                             "state": "waiting", "host": host, "tool": display[:14],
                             "detail": ("审批 " + display).strip()[:14],
                             "expire_at": now + TTL, "ts": now}
        else:
            boundary = event in ("interrupt", "stop", "sessionend", "userpromptsubmit")
            for key, entry in list(sessions.items()):
                if entry.get("session_id", key) != sid:
                    continue
                same_id = use_id and entry.get("tool_use_id") == use_id
                same_input = (fingerprint and entry.get("fingerprint") == fingerprint
                              and not (use_id and entry.get("tool_use_id"))
                              and entry.get("turn_id", "") == (ev.get("turn_id") or ""))
                if boundary or same_id or same_input:
                    del sessions[key]
            if tool:
                _remember_tool(directory, sid, tool, now)
        _write(path, sessions)
    _trace("ok:" + action, host, ev)


def main() -> int:
    action = (sys.argv[1] if len(sys.argv) > 1 else "set").lower()
    if action not in ("set", "clear"):
        raise ValueError(f"unknown action: {action}")
    host = (sys.argv[2] if len(sys.argv) > 2 else "").upper()
    ev = _payload()
    event_name = str(ev.get("hook_event_name") or ev.get("hookEventName") or "").lower()
    if event_name in ("pretooluse", "posttooluse", "sessionstart", "userpromptsubmit"):
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
            from upload_jobs import dispatch
            dispatch()
        except Exception:
            _report_error("album upload dispatcher failed")
    if action == "set" and not _is_permission_prompt(ev):
        _trace("skip", host, ev)
        return 0
    failed = False
    for directory in STATE_DIRS:
        try:
            _update(directory, action, host, ev)
        except Exception:
            failed = True
            _report_error(f"state update failed: {directory}")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        _report_error("hook failed")
        sys.exit(1)  # report failure without exit 2's policy-blocking semantics
