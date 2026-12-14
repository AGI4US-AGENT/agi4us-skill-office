"""SessionStart hook entry: spawn the monitor detached from the host app.

Runs under whichever Python the host can find (`python launch.py` from a
hooks.json command). Commands work whether the host shells out through
cmd.exe, Git Bash or a POSIX shell.

On Windows the spawn goes through WMI so the monitor leaves the host's Job
Object; elsewhere it uses a new session (setsid). Registered host process
identities control its lifetime; it exits when the last host closes.
Dependency setup and the monitor itself run in the detached `--run` instance,
so the hook returns at once; main.py enforces the single-instance lock.
"""

from __future__ import annotations

import json
import importlib.util
import os
import subprocess
import sys
import traceback
from pathlib import Path

DEPS = ("serial", "PIL")
NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "main.py"
SELF = Path(__file__).resolve()
sys.path.insert(0, str(ROOT))
import lifecycle
LOG_DIR = Path.home() / ".agent-screen-monitor"


def _error(context: str) -> None:
    message = context + "\n" + traceback.format_exc()
    if sys.stderr is not None:
        sys.stderr.write(message)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with (LOG_DIR / "launch.log").open("a", encoding="utf-8") as log:
        log.write(message + "\n")


def _interpreter(want_windowless: bool) -> Path:
    exe = Path(sys.executable)
    if want_windowless and os.name == "nt":
        pyw = exe.with_name("pythonw.exe")
        if pyw.exists():
            return pyw
    return exe


def _ensure_deps() -> None:
    missing = [d for d in DEPS if importlib.util.find_spec(d) is None]
    if not missing:
        return
    packages = {"serial": "pyserial", "PIL": "Pillow", "hid": "hidapi"}
    command = [sys.executable, "-m", "pip", "install", "--quiet",
               "--disable-pip-version-check",
               *[packages.get(d, d) for d in missing]]
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with (LOG_DIR / "launch.log").open("a", encoding="utf-8") as log:
            kwargs = {}
            if os.name == "nt":
                kwargs["creationflags"] = NO_WINDOW
            subprocess.run(command, timeout=300, check=True,
                           stdout=log, stderr=log, **kwargs)
    except Exception:
        if os.name != "nt":
            _error("monitor startup failed: install the dependencies with "
                   "your package manager (Debian/Ubuntu: sudo apt install "
                   "python3-pil python3-serial) or run scripts/setup_linux.sh")
        else:
            _error("monitor startup failed")
        raise


def _run() -> None:
    """Detached instance: prepare deps, then hand off to main.py."""
    os.environ["STATUS_MONITOR_MANAGED"] = "1"
    _ensure_deps()
    if not MAIN.exists():
        raise FileNotFoundError(MAIN)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with (LOG_DIR / "monitor_process.log").open("a", encoding="utf-8") as log:
            kwargs = {}
            if os.name != "nt":
                kwargs["start_new_session"] = True
            child = subprocess.Popen([str(sys.executable), str(MAIN)], cwd=str(ROOT),
                                     close_fds=True, stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=log, **kwargs)
            log.write(f"monitor process spawned pid={child.pid}; hardware readiness is recorded by monitor.log\n")
    except Exception:
        _error("monitor startup failed")
        raise


def _spawn_wmi(cmdline: str) -> bool:
    if os.name != "nt":
        return False
    ps = ("$s=([wmiclass]'Win32_ProcessStartup').CreateInstance(); $s.ShowWindow=0; "
          "$r=([wmiclass]'Win32_Process').Create($env:ASMON_CMD,$null,$s); "
          "exit $r.ReturnValue")
    try:
        env = dict(os.environ, ASMON_CMD=cmdline)
        r = subprocess.run(["powershell", "-NoProfile", "-WindowStyle", "Hidden",
                            "-Command", ps], env=env, timeout=2,
                           creationflags=NO_WINDOW,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r.returncode == 0
    except Exception:
        return False


def _spawn_detached(command: list[str] | str) -> None:
    """Start the monitor outside the host's process group/session."""
    try:
        if os.name == "nt":
            subprocess.Popen(command if isinstance(command, str)
                             else subprocess.list2cmdline(command),
                             creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
                             close_fds=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            argv = command if isinstance(command, list) else [command]
            subprocess.Popen(argv, start_new_session=True, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    except Exception:
        _error("monitor startup failed")
        raise


def main(argv: list[str]) -> None:
    if "--run" in argv:
        _run()
        return
    if not MAIN.exists():
        raise FileNotFoundError(MAIN)
    raw = sys.stdin.read() if sys.stdin is not None else ""
    event = json.loads(raw) if raw.strip() else {}
    backend = lifecycle.native_processes()
    owner = lifecycle.register_owner(LOG_DIR, backend, event)
    # Serialize startup/upgrade across concurrent SessionStart invocations.
    sys.path.insert(0, str(ROOT / "hooks"))
    from state_hook import _locked
    with _locked(LOG_DIR / "startup", timeout=5):
        already_running = lifecycle.prepare_monitor(ROOT, LOG_DIR, backend, (Path.home() / 'made68-status-light',))
        with (LOG_DIR / "launch.log").open("a", encoding="utf-8") as stream:
            stream.write(f"registered host {owner['host']} pid={owner['pid']}\n")
        if already_running:
            return
        command = [str(_interpreter(True)), str(SELF), "--run"]
        if not _spawn_wmi(subprocess.list2cmdline(command)):
            _spawn_detached(command)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception:
        _error("launcher failed")
        sys.exit(1)
    sys.exit(0)
