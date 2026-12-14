"""MADE68 PRO+ keyboard-light agent status monitor.

Watches Grok Build (agi4us), Claude Code and Codex session logs and mirrors
agent state to the keyboard RGB lighting over raw HID:
  idle -> dim purple static, running -> breathing cyan,
  waiting -> blinking yellow, done (running/waiting -> idle) -> green flash.

Colors, effects and the lit zone are configurable in
~/.made68-status-light/config.json (created from default_config.json on
first run). Hooks can set a state directly, with optional color and zone
overrides, without touching this process:
  python main.py --set-state waiting --color ff8800 --zone sides --ttl 60

Usage:
  python main.py                     # monitor loop (single instance)
  python main.py --once              # render one state, push, exit
  python main.py --test              # cycle configured state colors, exit
  python main.py --preview waiting   # hold one state 5s, exit
  python main.py --set-state <name> [--color X] [--zone X] [--ttl S]
  python main.py --clear-state       # drop a pending --set-state override
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import sys
import time
from pathlib import Path

from made68hid import (LAMP_COUNT, Made68, BLACK, effect_factor, find_raw_path,
                       parse_color, parse_zone)
from watchers import create_watchers
from lifecycle import Guard, acquire_singleton

HOME = Path.home() / ".made68-status-light"
LOCK_FILE = HOME / "monitor.lock"
STATE_FILE = HOME / "override.json"
PENDING_FILE = HOME / "pending.json"
LOG_FILE = HOME / "light.log"
CONFIG_FILE = HOME / "config.json"
DEFAULT_CONFIG = Path(__file__).resolve().parent / "default_config.json"

# watcher states, ordered by precedence
STATE_ORDER = {"waiting": 3, "running": 2, "idle": 1, "offline": 0}


def _log(msg: str) -> None:
    """Mirror progress to a ring file: pythonw has no stdout to diagnose."""
    try:
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        try:
            sys.stdout.write(line + "\n")
            sys.stdout.flush()
        except Exception:
            pass
        try:
            if LOG_FILE.exists() and LOG_FILE.stat().st_size > 512 * 1024:
                LOG_FILE.write_text("", encoding="utf-8")
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
    except Exception:
        pass


# ---- config ---------------------------------------------------------------

def load_config(path: str | None = None) -> dict:
    cfg_path = Path(path) if path else CONFIG_FILE
    try:
        o = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(o, dict):
            return o
    except Exception:
        pass
    try:
        o = json.loads(DEFAULT_CONFIG.read_text(encoding="utf-8"))
        if not path:  # first run: materialize the user-editable copy
            try:
                HOME.mkdir(parents=True, exist_ok=True)
                cfg_path.write_text(
                    json.dumps(o, indent=2, ensure_ascii=False), encoding="utf-8")
                _log(f"default config written to {cfg_path}")
            except OSError:
                pass
        return o
    except Exception:
        return {}


def state_style(cfg: dict, state: str) -> tuple[tuple[int, int, int] | None, str, str]:
    """(rgb, effect, zone) for a state; per-state keys override globals.
    A state with "color": null is hands-off: the monitor stops pushing and
    the keyboard reverts to its stored (Hive) lighting in ~2-3s."""
    s = (cfg.get("states") or {}).get(state) or {}
    raw = s.get("color")
    rgb = None if raw is None else parse_color(raw)
    effect = s.get("effect", "static")
    zone = s.get("zone") or cfg.get("zone", "all")
    return rgb, effect, zone


# ---- override state (hook entry) ------------------------------------------

def write_override(state: str, color: str | None, zone: str | None,
                   ttl: float) -> None:
    o: dict = {"state": state, "expire_at": time.time() + max(0.5, ttl)}
    if color:
        o["color"] = parse_color(color)
    if zone:
        o["zone"] = zone
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps(o), encoding="utf-8")
        _log(f"override -> {state} ttl={ttl:g}s color={color} zone={zone}")
    except OSError as exc:
        _log(f"override write failed: {exc}")


def read_override(cfg: dict) -> tuple[str, tuple | None, str | None] | None:
    try:
        o = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if o.get("expire_at", 0) <= time.time():
            STATE_FILE.unlink(missing_ok=True)
            return None
        state = o.get("state", "")
        if not state:
            return None
        color = o.get("color")
        try:
            color = parse_color(color) if color is not None else None
        except ValueError:
            color = None
        return state, color, o.get("zone")
    except (OSError, ValueError):
        return None


def read_pending() -> str | None:
    """Hook-written permission prompts: the state to show while any session is
    blocked on the user, or None. Session-keyed so a clear from one session
    never drops another's; entries expire on their own so a missed clear (host
    killed mid-prompt) cannot pin the keyboard yellow forever."""
    try:
        o = json.loads(PENDING_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    sessions = o.get("sessions") if isinstance(o, dict) else None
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
    return best.get("state") or "waiting"


# ---- single instance -------------------------------------------------------

def acquire_lock() -> bool:
    return acquire_singleton(HOME)


# ---- monitor loop ----------------------------------------------------------

def render_frame(cfg: dict, state: str,
                 t: float) -> list[tuple[int, int, int]] | None:
    """Full-frame colors for a state, or None for a hands-off state."""
    rgb, effect, zone = state_style(cfg, state)
    if rgb is None:
        return None
    f = effect_factor(effect, t) * float(cfg.get("brightness", 1.0) or 1.0)
    base = parse_color(cfg.get("base_color", "#000000"))
    colors = [base] * LAMP_COUNT
    for i in parse_zone(zone):
        colors[i] = tuple(max(0, min(255, int(c * f))) for c in rgb)
    return colors


def aggregate(watchers, cfg: dict) -> str:
    best_rank, best = -1, "offline"
    enabled = cfg.get("tools") or {}
    for w in watchers:
        if enabled and enabled.get(w.tool) is False:
            continue
        try:
            st = w.poll()
        except Exception as exc:
            _log(f"{w.tool} poll failed: {exc!r}")
            continue
        r = STATE_ORDER.get(st.state, 0)
        if r > best_rank:
            best_rank, best = r, st.state
    return best


def monitor(cfg: dict, once: bool = False) -> None:
    guard = Guard(HOME, Path(__file__).resolve().parent, _log)
    dev = Made68()
    watchers = create_watchers()
    refresh_hz = max(0.5, float(cfg.get("refresh_hz", 5.0) or 5.0))
    poll_secs = max(0.5, float(cfg.get("poll_secs", 2.0) or 2.0))
    poll_every = max(1, round(refresh_hz * poll_secs))
    state, prev_state = "offline", None
    logged_state = None
    done_until = 0.0
    done_cfg = (cfg.get("states") or {}).get("done") or {}
    done_ttl = float(done_cfg.get("ttl", 3) or 0)
    override_color: tuple | None = None
    override_zone: str | None = None
    pushing = False
    frame = 0
    _log(f"monitor start: refresh={refresh_hz}Hz poll={poll_secs}s zone={cfg.get('zone')}")

    while guard.alive():
        t0 = time.perf_counter()
        if frame % poll_every == 0:
            cur = aggregate(watchers, cfg)
            # running/waiting -> idle marks a finished turn: green flash
            if (prev_state in ("running", "waiting")
                    and cur in ("idle", "offline") and done_ttl > 0):
                done_until = time.time() + done_ttl
            prev_state = cur
            state = cur
            ov = read_override(cfg)
            override_color = override_zone = None
            if ov:
                state = ov[0]
                override_color = ov[1]
                override_zone = ov[2]
            else:
                # a live permission prompt outranks the transcript heuristic:
                # during that wait the transcript is silent, so the watchers
                # would otherwise report idle (or a stale running)
                pend = read_pending()
                if pend:
                    state = pend
            # the pushed state, not the poll's raw one: logs what the lights show
            if state != logged_state:
                _log(f"state {logged_state} -> {state}")
                logged_state = state

        if override_color is not None or override_zone is not None:
            rgb, effect, zone = state_style(cfg, state)
            if override_color is not None:
                rgb = override_color
            if override_zone is not None:
                zone = override_zone
            if rgb is not None:
                f = effect_factor(effect, time.time())
                base = parse_color(cfg.get("base_color", "#000000"))
                colors = [base] * LAMP_COUNT
                for i in parse_zone(zone):
                    colors[i] = tuple(max(0, min(255, int(c * f))) for c in rgb)
        elif state == "done" and time.time() < done_until:
            colors = render_frame(cfg, "done", time.time())
        else:
            colors = render_frame(cfg, state if state != "done" else "idle",
                                  time.time())

        if colors is None:
            # hands-off: stop pushing so the keyboard reverts to its stored
            # (Hive) lighting; re-send the frame entry on the next lit push
            if pushing:
                dev.restart_frame()
                pushing = False
        else:
            pushing = True
            try:
                dev.push(colors)
            except (OSError, RuntimeError) as exc:
                _log(f"push failed ({frame}): {exc!r}")
                time.sleep(1.0)

        frame += 1
        if once:
            break
        time.sleep(max(0.0, 1.0 / refresh_hz - (time.perf_counter() - t0)))


    if dev is not None:
        dev.close()


# ---- misc commands ---------------------------------------------------------

def preview(cfg: dict, state: str, secs: float = 5.0) -> None:
    dev = Made68()
    deadline = time.perf_counter() + secs
    while time.perf_counter() < deadline:
        try:
            dev.push(render_frame(cfg, state, time.time()))
        except (OSError, RuntimeError) as exc:
            _log(f"preview push failed: {exc!r}")
            time.sleep(1.0)
        time.sleep(0.2)
    dev.close()


def test(cfg: dict) -> None:
    """Cycle each configured state color for 3s so the user can verify."""
    dev = Made68()
    states = [s for s in ("idle", "running", "waiting", "done")
              if (cfg.get("states") or {}).get(s)]
    _log(f"test: cycling {states}")
    for s in states:
        t0 = time.perf_counter()
        _log(f"test: {s}")
        while time.perf_counter() - t0 < 3.0:
            try:
                dev.push(render_frame(cfg, s, time.time()))
            except (OSError, RuntimeError) as exc:
                _log(f"test push failed: {exc!r}")
                time.sleep(1.0)
            time.sleep(0.2)
    dev.close()
    _log("test done - keyboard reverts to Hive lighting in 2-3s")


def main() -> None:
    ap = argparse.ArgumentParser(description="MADE68 keyboard-light agent status monitor")
    ap.add_argument("--config", help="config path (default ~/.made68-status-light/config.json)")
    ap.add_argument("--once", action="store_true", help="render one state, push, exit")
    ap.add_argument("--test", action="store_true", help="cycle configured state colors, exit")
    ap.add_argument("--preview", metavar="STATE", help="hold one state 5s, exit")
    ap.add_argument("--set-state", metavar="STATE", dest="set_state",
                    help="write an override state for the running monitor (hook entry)")
    ap.add_argument("--color", help="override color with --set-state: #rrggbb or R,G,B")
    ap.add_argument("--zone", help="override zone with --set-state: all|keys|sides|front|left|right|ranges")
    ap.add_argument("--ttl", type=float, default=60.0, help="override lifetime seconds (default 60)")
    ap.add_argument("--clear-state", action="store_true", dest="clear_state",
                    help="drop a pending override state")
    args = ap.parse_args()

    cfg = load_config(args.config)

    if args.clear_state:
        try:
            STATE_FILE.unlink(missing_ok=True)
            _log("override cleared")
        except OSError:
            pass
        return
    if args.set_state:
        valid = set(cfg.get("states") or {}) | {"done"}
        if args.set_state not in valid:
            _log(f"unknown state: {args.set_state}")
            sys.exit(2)
        write_override(args.set_state, args.color, args.zone, args.ttl)
        return
    if args.test:
        test(cfg)
        return
    if args.preview:
        preview(cfg, args.preview)
        return

    if not acquire_lock():
        _log("another monitor instance is running; exit")
        return
    try:
        monitor(cfg, once=args.once)
    finally:
        pass


if __name__ == "__main__":
    main()
