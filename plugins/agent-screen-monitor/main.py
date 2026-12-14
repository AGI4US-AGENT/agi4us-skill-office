"""Agent task/usage monitor for the MSU2_MINI programmable USB screen.

Watches Grok Build (agi4us), Claude Code and Codex CLI session logs and
mirrors a 160x80 status dashboard to the screen over the vendor serial
protocol. Without a device, --preview mirrors to a tkinter window.
Subscription usage comes from the AGI4US server (`/api/v1/credits/me`).

Usage:
  python main.py                    # auto-scan device, live monitor
  python main.py --preview          # tkinter preview (4x zoom), no device
  python main.py --once             # render one frame, push, exit
  python main.py --port COM4        # explicit serial port (COM4 / /dev/ttyACM0)
  python main.py --selftest         # device drawing self-test
  python main.py --install-startup  # auto-start on login (VBS / XDG desktop)
  python main.py --remove-startup   # undo --install-startup
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import sys
import time
from pathlib import Path

import msu2link
from billing import Billing
from msu2link import MSU2, LinkError, image_to_rgb565
from ui import W, H, render
from watchers import create_watchers
from lifecycle import Guard, acquire_singleton
from album import maintenance_request, acknowledge_maintenance
from watchers.base import AgentState, pid_alive

POLL_SECS = 1.0
RECONNECT_SECS = 5.0
HOME = Path.home() / ".agent-screen-monitor"
LOCK_FILE = HOME / "monitor.lock"
LOG_FILE = HOME / "monitor.log"
STATE_FILE = HOME / "override.json"    # manual --set-state
PENDING_FILE = HOME / "pending.json"   # written by hooks/state_hook.py
def _startup_file() -> Path:
    """Login autostart entry for the current platform."""
    if os.name == "nt":
        return (Path(os.environ.get("APPDATA", "")) /
                "Microsoft/Windows/Start Menu/Programs/Startup/agent-screen-monitor.vbs")
    config = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return config / "autostart/agent-screen-monitor.desktop"


def _desktop_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') \
        .replace("`", "\\`").replace("$", "\\$") + '"'


def _log(msg: str) -> None:
    """print() raises under pythonw (no stdout) — mirror to a log file so a
    background instance stays diagnosable."""
    if sys.stdout is not None:
        print(msg)
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 512 * 1024:
            LOG_FILE.write_text("", encoding="utf-8")
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except OSError:
        pass


# ---- forced state (hook / manual override) ---------------------------------

STATE_ORDER = {"waiting": 3, "running": 2, "idle": 1, "offline": 0}


def _read_json(path: Path) -> dict:
    try:
        o = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(o, dict):
            return o
    except (OSError, ValueError):
        pass
    return {}


def read_pending() -> AgentState | None:
    """Hook-written permission prompts. Returns the most significant live one
    (waiting beats anything else); entries expire on their own, so a missed
    clear cannot leave the screen yellow forever."""
    sessions = _read_json(PENDING_FILE).get("sessions")
    if not isinstance(sessions, dict):
        return None
    now = time.time()
    live = {k: v for k, v in sessions.items()
            if isinstance(v, dict) and (v.get("expire_at") or 0) > now}
    # Read-only: expiry pruning belongs to the locked hook writer.
    if not live:
        return None
    best = max(live.values(),
               key=lambda v: STATE_ORDER.get(v.get("state") or "", 0))
    return AgentState(tool=best.get("host") or "AGENT",
                      state=best.get("state") or "waiting",
                      detail=(best.get("tool") or "")[:14])


AGI_SESSIONS = Path.home() / ".agi4us" / "sessions"
PLAN_WAIT_SECS = 30 * 60


def read_plan_approval() -> AgentState | None:
    """agi4us parks a plan-approval dialog through the client's ext method and
    emits no hook event for it, so the session's plan_mode.json is the only
    signal. A fresh file with the flag set means the dialog is on screen."""
    now = time.time()
    try:
        files = sorted(AGI_SESSIONS.glob("*/*/plan_mode.json"))
    except OSError:
        return None
    for p in files:
        try:
            if now - p.stat().st_mtime > PLAN_WAIT_SECS:
                continue
            o = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(o, dict) and o.get("awaiting_plan_approval"):
            return AgentState(tool="AGI4US", state="waiting", detail="计划")
    return None


def forced_state() -> AgentState | None:
    """State to show instead of the watchers: a manual --set-state first (it
    is explicit and short-lived), then a live permission prompt, then a
    plan-approval dialog."""
    o = _read_json(STATE_FILE)
    if o and (o.get("expire_at") or 0) > time.time():
        return AgentState(tool=o.get("host") or "AGENT",
                          state=o.get("state") or "waiting",
                          detail=o.get("detail") or "")
    return read_pending() or read_plan_approval()


def write_state(state: str, detail: str, ttl: float) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    o = {"state": state, "detail": detail,
         "expire_at": time.time() + max(0.5, ttl)}
    STATE_FILE.write_text(json.dumps(o), encoding="utf-8")
    _log(f"override -> {state} ttl={ttl:g}s detail={detail!r}")


# ---- single instance ------------------------------------------------------

def acquire_lock() -> bool:
    return acquire_singleton(HOME)


def install_startup() -> None:
    target = _startup_file()
    main_py = Path(__file__).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        interpreter = Path(sys.executable).with_name("pythonw.exe")
        if not interpreter.exists():
            interpreter = Path(sys.executable)
        # UTF-16 with BOM: WScript parses Unicode VBS correctly (the project
        # path contains CJK characters that ANSI codepages may mangle)
        target.write_text(
            f'CreateObject("WScript.Shell").Run """{interpreter}"" ""{main_py}""", 0, False\n',
            encoding="utf-16")
    else:
        # XDG autostart; quoting follows the Desktop Entry Exec rules.
        target.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Agent Screen Monitor\n"
            f"Exec={_desktop_quote(sys.executable)} {_desktop_quote(str(main_py))}\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n",
            encoding="utf-8")
    _log(f"installed: {target}")


def remove_startup() -> None:
    target = _startup_file()
    if target.exists():
        target.unlink()
        _log(f"removed: {target}")
    else:
        _log("not installed")


# ---- run modes ---------------------------------------------------------------

def run_preview(watchers) -> None:
    """Mirror the dashboard to a 4x-zoom tkinter window (no device)."""
    import tkinter as tk

    from PIL import ImageTk

    bill = Billing()
    root = tk.Tk()
    root.title("agent-screen-monitor preview")
    root.resizable(False, False)
    label = tk.Label(root, bg="black")
    label.pack(padx=8, pady=8)
    box = {"photo": None, "tick": 0}

    def tick_frame():
        bill.poll()
        states = [w.poll() for w in watchers]
        img = render(states, bill.status(), tick=box["tick"],
                     now=time.strftime("%H:%M"), override=forced_state())
        box["tick"] += 1
        photo = ImageTk.PhotoImage(img.resize((W * 4, H * 4), Image.NEAREST))
        box["photo"] = photo
        label.configure(image=photo)
        root.after(int(POLL_SECS * 1000), tick_frame)

    tick_frame()
    root.mainloop()


def run_device(watchers, port: str | None) -> None:
    """Live loop: poll watchers, push changed 8px bands of the frame.

    Transient errors (watcher file locks, USB glitches, device re-enumeration)
    are logged and retried; the loop never dies on them. Reconnect attempts
    back off exponentially when the device stays unreachable.
    """
    bill = Billing()
    dev: MSU2 | None = None
    last_frame: bytes | None = None
    tick = 0
    next_try = 0.0
    backoff = RECONNECT_SECS
    last_full_refresh = 0.0
    guard = Guard(HOME, Path(__file__).resolve().parent, _log)
    while guard.alive():
        try:
            maintenance = maintenance_request(HOME)
        except Exception as exc:
            _log(f"maintenance check failed: {exc}")
            maintenance = None
        if maintenance:
            if dev is not None:
                dev.close()
                dev = None
            last_frame = None
            acknowledge_maintenance(HOME, maintenance)
            time.sleep(0.2)
            continue
        data = None
        try:
            bill.poll()
            states = [w.poll() for w in watchers]
            img = render(states, bill.status(), tick=tick,
                         now=time.strftime("%H:%M"), override=forced_state())
            tick += 1
            data = image_to_rgb565(img)
        except Exception as e:  # keep the loop alive on transient failures
            _log(f"render error: {e}")
        if data is not None:
            if dev is None and time.time() >= next_try:
                try:
                    new = MSU2(port) if port else MSU2.find()
                    if new is None:
                        raise LinkError("no MSN device found")
                    dev = new
                    last_frame = None  # force a full push after (re)connect
                    backoff = RECONNECT_SECS
                    _log(f"connected to {dev.port}")
                except LinkError as e:
                    dev = None
                    next_try = time.time() + backoff
                    backoff = min(backoff * 2, 60.0)
                    _log(f"device not found: {e}")
            if dev is not None:
                try:
                    if time.monotonic() - last_full_refresh >= 10:
                        last_frame = None
                    full_refresh = last_frame is None
                    pushed = _push_diff(dev, data, last_frame)
                    if full_refresh:
                        last_full_refresh = time.monotonic()
                    last_frame = data
                    if not pushed:
                        # the device's command context decays after a few
                        # seconds without transactions — echoes then stop and
                        # the firmware wedges; touch it on every idle poll
                        dev.keepalive()
                except LinkError as e:
                    _log(f"push failed: {e}")
                    dev.close()
                    dev = None
                    last_frame = None
                    next_try = time.time() + backoff
                    backoff = min(backoff * 2, 60.0)
        time.sleep(POLL_SECS)

    if dev is not None:
        try:
            dev.fill_rect(0, 0, W, H, 0)  # no stale approval after the host exits
        except LinkError as exc:
            _log(f"shutdown clear failed: {exc}")
        finally:
            dev.close()


BAND_H = 8  # push granularity: 160x8 band = 2560 B


def _push_diff(dev: MSU2, data: bytes, last_frame: bytes | None) -> int:
    """Full push on first frame; afterwards only the 8px bands that changed
    (the running-dot blink then re-sends ~2.5 KB instead of ~26 KB).
    Returns the number of bands actually pushed (0 when nothing changed)."""
    if last_frame is None or len(last_frame) != len(data):
        dev.push_frame(0, 0, W, H, data)
        return 1
    row_bytes = W * 2
    pushed = 0
    for y0 in range(0, H, BAND_H):
        s = y0 * row_bytes
        n = row_bytes * BAND_H
        if data[s:s + n] != last_frame[s:s + n]:
            dev.push_frame(0, y0, W, BAND_H, data[s:s + n])
            pushed += 1
    return pushed


def main() -> None:
    ap = argparse.ArgumentParser(
        description="MSU2_MINI agent task/usage monitor")
    ap.add_argument("--preview", action="store_true",
                    help="tkinter preview window (no device needed)")
    ap.add_argument("--port", default=None,
                    help="serial port, e.g. COM4 or /dev/ttyACM0 (auto-scan by default)")
    ap.add_argument("--once", action="store_true",
                    help="render one frame, push it, exit")
    ap.add_argument("--selftest", action="store_true",
                    help="run the device drawing self-test")
    ap.add_argument("--install-startup", action="store_true",
                    help="install login auto-start, then exit")
    ap.add_argument("--remove-startup", action="store_true",
                    help="remove login auto-start, then exit")
    ap.add_argument("--set-state", metavar="STATE", dest="set_state",
                    help="force a state for the running dashboard "
                         "(hook entry): waiting|running|idle|offline")
    ap.add_argument("--detail", default="", help="detail text for --set-state")
    ap.add_argument("--ttl", type=float, default=60.0,
                    help="--set-state lifetime seconds (default 60)")
    ap.add_argument("--clear-state", action="store_true", dest="clear_state",
                    help="drop a forced state")
    args = ap.parse_args()

    if args.clear_state:
        STATE_FILE.unlink(missing_ok=True)
        _log("override cleared")
        return
    if args.set_state:
        if args.set_state not in STATE_ORDER:
            _log(f"unknown state: {args.set_state}")
            return
        write_state(args.set_state, args.detail, args.ttl)
        return

    if args.install_startup:
        install_startup()
        return
    if args.remove_startup:
        remove_startup()
        return
    if args.selftest:
        import selftest
        selftest.main()
        return
    if not acquire_lock():
        _log("another monitor instance is already running")
        return

    # one log line per commit/push so a device wedge can be correlated
    # with the traffic that preceded it
    msu2link.debug_log = _log

    watchers = create_watchers()
    if args.preview:
        run_preview(watchers)
        return
    if args.once:
        bill = Billing()
        bill.poll()
        states = [w.poll() for w in watchers]
        img = render(states, bill.status(), now=time.strftime("%H:%M"),
                     override=forced_state())
        dev = MSU2(args.port) if args.port else MSU2.find()
        if dev is None:
            _log("no MSN device found")
            return
        dev.push_frame(0, 0, W, H, image_to_rgb565(img))
        dev.close()
        _log("frame pushed")
        return
    try:
        run_device(watchers, args.port)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
