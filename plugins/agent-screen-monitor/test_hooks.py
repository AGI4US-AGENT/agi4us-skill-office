"""Regression tests: no hardware, live state, pip, or monitor processes touched."""
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent

def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

class HookTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.hook = load(ROOT / "hooks/state_hook.py")
        self.hook.STATE_DIRS = (self.directory,)
        self.hook._trace = lambda *args: None

    def event(self, name, ident=None, command="A", session="s"):
        event = dict(session_id=session, turn_id="turn", hook_event_name=name,
                     tool_name="Bash", tool_input={"command": command})
        if ident:
            event["tool_use_id"] = ident
        return event

    def update(self, action, event):
        self.hook._update(self.directory, action, "CODEX", event)

    def pending(self):
        return self.hook._read(self.directory / "pending.json").get("sessions", {})

    def test_parallel_tools_and_missing_permission_id(self):
        self.update("set", self.event("PermissionRequest", command="A"))
        self.update("set", self.event("PermissionRequest", "b", "B"))
        self.update("clear", self.event("PostToolUse", "unrelated", "C"))
        self.assertEqual(len(self.pending()), 2)
        self.update("clear", self.event("PreToolUse", "a", "A"))
        self.assertEqual(len(self.pending()), 1)
        self.update("clear", self.event("PostToolUse", "b", "B"))
        self.assertEqual(self.pending(), {})

    def test_boundaries_only_clear_own_session(self):
        for event in ("Interrupt", "Stop", "SessionEnd", "UserPromptSubmit"):
            self.update("set", self.event("PermissionRequest", "a"))
            self.update("set", self.event("PermissionRequest", "b", session="other"))
            self.update("clear", self.event(event))
            self.assertEqual(len(self.pending()), 1)
            self.assertEqual(next(iter(self.pending().values()))["session_id"], "other")

    def test_unidentifiable_tool_does_not_clear(self):
        self.update("set", dict(session_id="s", hook_event_name="PermissionRequest"))
        self.update("clear", self.event("PostToolUse", "a"))
        self.assertEqual(len(self.pending()), 1)

    def test_concurrent_processes_do_not_lose_requests(self):
        worker = """import runpy,sys,json
from pathlib import Path
m=runpy.run_path(sys.argv[1])
m['_update'].__globals__['_trace'] = lambda *args: None
m['_update'](Path(sys.argv[2]),'set','CODEX',json.loads(sys.argv[3]))
"""
        children = [subprocess.Popen([sys.executable, "-c", worker,
                    str(ROOT / "hooks/state_hook.py"), str(self.directory),
                    json.dumps(self.event("PermissionRequest", str(i), str(i)))],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE) for i in range(24)]
        results = [(child, child.communicate(timeout=15)) for child in children]
        for child, (stdout, stderr) in results:
            self.assertEqual(child.returncode, 0, stderr.decode(errors="replace"))
        self.assertEqual(len(self.pending()), 24)
        self.assertEqual(list(self.directory.glob("*.tmp")), [])

    def test_write_failure_is_reported_and_other_destination_still_updates(self):
        blocked = self.directory / "blocked"
        blocked.write_text("not a directory")
        self.hook.STATE_DIRS = (blocked, self.directory)
        event = self.event("PermissionRequest", "a")
        with patch.object(sys, "argv", ["state_hook.py", "set"]), \
             patch.object(sys, "stdin", io.StringIO(json.dumps(event))), \
             patch.object(sys, "stderr", io.StringIO()) as stderr:
            self.assertEqual(self.hook.main(), 1)
            self.assertIn("state update failed", stderr.getvalue())
        self.assertTrue((self.directory / "hook_errors.log").exists())
        self.assertEqual(len(self.pending()), 1)

    def test_corrupt_state_not_silently_overwritten(self):
        path = self.directory / "pending.json"
        path.write_text("broken")
        with self.assertRaises(ValueError):
            self.update("set", self.event("PermissionRequest", "a"))
        self.assertEqual(path.read_text(), "broken")

    def test_launch_failure_is_logged_and_raised(self):
        launch = load(ROOT / "scripts/launch.py")
        launch.LOG_DIR = self.directory
        with patch.object(launch.subprocess, "Popen", side_effect=OSError("spawn denied")), \
             patch.object(sys, "stderr", io.StringIO()):
            with self.assertRaises(OSError):
                launch._spawn_detached("fake")
        self.assertIn("spawn denied", (self.directory / "launch.log").read_text())

    def test_consumers_do_not_write_pending(self):
        import ast
        tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
        reader = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "read_pending")
        self.assertFalse(any(isinstance(n, ast.Attribute) and n.attr in ("write_text", "unlink", "replace")
                             for n in ast.walk(reader)))

    def test_shutdown_timeouts(self):
        hooks = json.loads((ROOT / "hooks/hooks.json").read_text())["hooks"]
        for event in ("Interrupt", "SessionEnd"):
            self.assertLessEqual(hooks[event][0]["hooks"][0]["timeout"], 3)

if __name__ == "__main__":
    unittest.main()
