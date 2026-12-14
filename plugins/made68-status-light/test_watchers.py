"""Fixture-based unit tests for the three watchers + base infrastructure.

Run:  python test_watchers.py
Builds temp fake homes (agi4us / claude / codex), drives the watchers with
crafted JSONL, and asserts states, transitions, and usage accounting.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from watchers.base import AgentState, Tail, Usage, UsageStore, fmt_tokens
from watchers.grokbuild import GrokBuildWatcher
from watchers.claudecode import ClaudeCodeWatcher
from watchers.codex import CodexWatcher

PASS = 0


def ok(cond, label):
    global PASS
    assert cond, f"FAIL: {label}"
    PASS += 1
    print(f"  ok  {label}")


def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def append(path: Path, lines: list[str]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def test_tail_and_usage():
    print("== base: Tail / Usage / merge / fmt_tokens")
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "log.jsonl"
        append(p, ['{"a":1}', '{"a":2}'])
        t = Tail(str(p))
        assert [o["a"] for o in t.poll_json()] == [1, 2]
        append(p, ['{"a":3}'])
        assert [o["a"] for o in t.poll_json()] == [3]
        ok(True, "Tail incremental poll")
        # partial line stays buffered
        with open(p, "a", encoding="utf-8") as f:
            f.write('{"a":4')
        assert t.poll_json() == []
        append(p, ["}"])
        assert [o["a"] for o in t.poll_json()] == [4]
        ok(True, "Tail partial-line buffering")
        # truncation resets
        p.write_text('{"a":9}\n', encoding="utf-8")
        assert [o["a"] for o in t.poll_json()] == [9]
        ok(True, "Tail truncation reset")

    u = Usage()
    now = time.time()
    u.add(now, 100, turns=2)
    u.add(now - 86400 * 3, 50, turns=1)  # another day
    tk, tn = u.today()
    ok((tk, tn) == (100, 2), f"Usage day keying ({tk},{tn})")

    a = AgentState("X")
    a.merge(AgentState("X", state="running", detail="r", last_age=1))
    a.merge(AgentState("X", state="waiting", detail="w", last_age=2))
    ok(a.state == "waiting" and a.detail == "w", "merge: waiting > running")
    a.merge(AgentState("X", state="idle", detail="i", last_age=0.5))
    ok(a.state == "waiting", "merge: keeps higher state")
    ok(fmt_tokens(1_230_000) == "1.23M" and fmt_tokens(12_345) == "12k"
       and fmt_tokens(1_234) == "1.2k", f"fmt_tokens {fmt_tokens(1_230_000)}/{fmt_tokens(12_345)}/{fmt_tokens(1_234)}")


def test_grokbuild():
    print("== grokbuild: states + usage")
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        cwd = "C:\\proj"
        quoted = "C%3A%5Cproj"
        sdir = home / "sessions" / quoted / "s1"
        sdir.mkdir(parents=True)
        now = time.time()

        (home / "active_sessions.json").write_text(json.dumps(
            [{"session_id": "s1", "pid": os.getpid(), "cwd": cwd}]), encoding="utf-8")
        (sdir / "summary.json").write_text(json.dumps({"current_model_id": "grok-5"}),
                                           encoding="utf-8")

        w = GrokBuildWatcher(home=home)

        # running: fresh phase_transition
        append(home / "logs" / "unified.jsonl", [
            json.dumps({"ts": iso(now - 2), "sid": "s1",
                        "msg": "turn.phase_transition", "ctx": {"to": "tool_running"}})])
        st = w.poll()
        ok(st.state == "running" and st.detail == "执行工具" and st.model == "grok-5",
           f"running: {st.state}/{st.detail}/{st.model}")

        # tool detail from updates.jsonl tool_call
        append(sdir / "updates.jsonl", [json.dumps({
            "timestamp": now - 1, "method": "session/update",
            "params": {"sessionId": "s1", "update": {
                "sessionUpdate": "tool_call", "toolCallId": "t1",
                "title": "run_terminal_command", "status": None}}})])
        st = w.poll()
        ok(st.state == "running" and "run_term" in st.detail,
           f"tool detail: {st.detail}")

        # waiting: plan approval
        (sdir / "plan_mode.json").write_text(
            json.dumps({"state": "Active", "awaiting_plan_approval": True}), encoding="utf-8")
        st = w.poll()
        ok(st.state == "waiting" and st.detail == "等计划确认",
           f"waiting(plan): {st.state}/{st.detail}")

        # usage: inference_done with completion+reasoning tokens
        append(home / "logs" / "unified.jsonl", [
            json.dumps({"ts": iso(now), "sid": "s1",
                        "msg": "shell.turn.inference_done",
                        "ctx": {"completion_tokens": 900, "reasoning_tokens": 100}})])
        st = w.poll()
        ok(st.tokens_today == 1000 and st.turns_today == 1,
           f"usage: {st.tokens_today} tok / {st.turns_today} turns")
        ok(st.sess_tokens == 900 and st.sess_turns == 1,
           f"session usage: {st.sess_tokens} tok / {st.sess_turns} turns")

        # session totals count input+output per turn
        append(home / "logs" / "unified.jsonl", [
            json.dumps({"ts": iso(now), "sid": "s1",
                        "msg": "shell.turn.inference_done",
                        "ctx": {"prompt_tokens": 5000, "completion_tokens": 900,
                                "reasoning_tokens": 100}})])
        st = w.poll()
        ok(st.tokens_today == 2000 and st.turns_today == 2,
           f"usage day: {st.tokens_today} tok / {st.turns_today} turns")
        ok(st.sess_tokens == 6800 and st.sess_turns == 2,
           f"session usage: {st.sess_tokens} tok / {st.sess_turns} turns")

        # idle: alive + no fresh events
        (sdir / "plan_mode.json").write_text(
            json.dumps({"state": "Inactive", "awaiting_plan_approval": False}), encoding="utf-8")
        w.phase.clear(); w.last_ts.clear(); w.tool_now.clear()
        w.updates.clear()
        st = w.poll()
        ok(st.state in ("idle", "running"), f"idle-or-running after clear: {st.state}")

        # offline: dead pid + stale events (grace period requires age > 15s)
        append(sdir / "updates.jsonl", [json.dumps({
            "timestamp": now - 60, "method": "session/update",
            "params": {"sessionId": "s1", "update": {
                "sessionUpdate": "tool_call_update", "toolCallId": "t1",
                "title": "run_terminal_command", "status": "completed"}}})])
        (home / "active_sessions.json").write_text(json.dumps(
            [{"session_id": "s1", "pid": 999999999, "cwd": cwd}]), encoding="utf-8")
        st = w.poll()
        ok(st.state == "offline", f"offline(dead pid): {st.state}")

        # multiple sessions: usage counted once
        s2 = home / "sessions" / quoted / "s2"
        s2.mkdir(parents=True)
        (home / "active_sessions.json").write_text(json.dumps(
            [{"session_id": "s1", "pid": os.getpid(), "cwd": cwd},
             {"session_id": "s2", "pid": os.getpid(), "cwd": cwd}]), encoding="utf-8")
        st = w.poll()
        ok(st.tokens_today == 2000 and st.sub_active == 2,
           f"multi-session usage once ({st.tokens_today}, active={st.sub_active})")

        # session switch: counters follow the newest active session
        append(home / "logs" / "unified.jsonl", [
            json.dumps({"ts": iso(now + 5), "sid": "s2",
                        "msg": "shell.turn.inference_done",
                        "ctx": {"prompt_tokens": 1000, "completion_tokens": 200}})])
        st = w.poll()
        ok(st.sess_tokens == 1200 and st.sess_turns == 1,
           f"session switch: {st.sess_tokens} tok / {st.sess_turns} turns")

        # aux persistence: session counters survive a restart
        state = home / "state.json"
        GrokBuildWatcher(home=home, store=UsageStore(state)).poll()
        st4 = GrokBuildWatcher(home=home, store=UsageStore(state)).poll()
        ok(st4.sess_tokens == 1200 and st4.sess_turns == 1,
           f"restart keeps session counters ({st4.sess_tokens}/{st4.sess_turns})")


def test_claude():
    print("== claudecode: running/waiting + usage")
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "projects"
        proj = root / "C--proj"
        proj.mkdir(parents=True)
        now = time.time()

        def sess_lines(tool_pending: bool):
            ts = iso(now - 2)
            lines = [json.dumps({"type": "user", "timestamp": ts,
                                 "message": {"content": [{"type": "text", "text": "hi"}]}}),
                     json.dumps({"type": "assistant", "timestamp": ts,
                                 "message": {"model": "claude-x",
                                             "usage": {"output_tokens": 500,
                                                       "cache_creation_input_tokens": 200},
                                             "content": ([{"type": "tool_use", "name": "Bash",
                                                           "input": {}}] if tool_pending
                                                         else [{"type": "text", "text": "done"}])}})]
            if not tool_pending:
                lines.append(json.dumps({"type": "user", "timestamp": ts,
                                         "message": {"content": [{"type": "tool_result",
                                                                  "content": "ok"}]}}))
            return lines

        f = proj / "s1.jsonl"
        append(f, sess_lines(tool_pending=True))
        w = ClaudeCodeWatcher(root=root)
        st = w.poll()
        ok(st.state == "running" and "Bash" in st.detail
           and st.tokens_today == 700 and st.model == "claude-x",
           f"running: {st.state}/{st.detail}/{st.tokens_today}tok")
        ok(st.sess_tokens == 700 and st.sess_turns == 1,
           f"session usage: {st.sess_tokens} tok / {st.sess_turns} turns")

        # waiting: pending tool with stale events (rewritten with old timestamps,
        # the way a transcript looks after Claude sat waiting for 5 minutes)
        old_lines = [ln.replace(iso(now - 2), iso(now - 300)) for ln in sess_lines(tool_pending=True)]
        f.write_text("\n".join(old_lines) + "\n", encoding="utf-8")
        age_back = now - 300
        os.utime(f, (age_back, age_back))
        st = w.poll()
        ok(st.state == "waiting" and st.detail.startswith("等:"),
           f"waiting: {st.state}/{st.detail}")

        # tool_result arrives -> finished; recent again -> running "工作中"
        append(f, [json.dumps({"type": "user", "timestamp": iso(now - 1),
                               "message": {"content": [{"type": "tool_result", "content": "ok"}]}})])
        st = w.poll()
        ok(st.state == "running", f"running after result: {st.state}/{st.detail}")

        # old (20h) & no pending -> idle (events and mtime both stale, as a
        # transcript looks the morning after)
        old = now - 3600 * 20
        old_ts = iso(old)
        idle_lines = [json.dumps({"type": "user", "timestamp": old_ts,
                                  "message": {"content": [{"type": "text", "text": "hi"}]}}),
                      json.dumps({"type": "assistant", "timestamp": old_ts,
                                  "message": {"model": "claude-x",
                                              "usage": {"output_tokens": 10},
                                              "content": [{"type": "text", "text": "done"}]}})]
        f.write_text("\n".join(idle_lines) + "\n", encoding="utf-8")
        os.utime(f, (old, old))
        f2 = proj / "s2.jsonl"
        f2.write_text("\n".join(idle_lines) + "\n", encoding="utf-8")
        os.utime(f2, (old, old))
        w2 = ClaudeCodeWatcher(root=root)
        st = w2.poll()
        ok(st.state == "idle", f"idle(old): {st.state}")


def test_codex():
    print("== codex: running/waiting + usage deltas")
    with tempfile.TemporaryDirectory() as td:
        home = Path(td)
        day = datetime.fromtimestamp(time.time()).strftime("%Y/%m/%d")
        f = home / "sessions" / day / "rollout-2026-t1.jsonl"
        now = time.time()

        append(f, [
            json.dumps({"timestamp": iso(now - 30), "type": "session_meta",
                        "payload": {"id": "t1", "cwd": "C:\\proj"}}),
            json.dumps({"timestamp": iso(now - 30), "type": "turn_context",
                        "payload": {"cwd": "C:\\proj", "model": "gpt-5.3-codex",
                                    "approval_policy": "on-request"}}),
            # cumulative 100/20 then delta +200/+50 via last_token_usage
            json.dumps({"timestamp": iso(now - 20), "type": "event_msg",
                        "payload": {"type": "token_count", "info": {
                            "total_token_usage": {"input_tokens": 900,
                                                  "output_tokens": 100,
                                                  "reasoning_output_tokens": 20}}}}),
            json.dumps({"timestamp": iso(now - 20), "type": "event_msg",
                        "payload": {"type": "token_count", "info": {
                            "total_token_usage": {"input_tokens": 1800,
                                                  "output_tokens": 300,
                                                  "reasoning_output_tokens": 70},
                            "last_token_usage": {"output_tokens": 200,
                                                 "reasoning_output_tokens": 50}}}}),
            json.dumps({"timestamp": iso(now - 3), "type": "event_msg",
                        "payload": {"type": "task_started"}}),
            json.dumps({"timestamp": iso(now - 2), "type": "event_msg",
                        "payload": {"type": "exec_command_begin",
                                    "command": ["bash", "-lc", "pytest -q"], "cwd": "C:\\proj"}}),
        ])
        w = CodexWatcher(home=home)
        st = w.poll()
        ok(st.state == "running" and "bash" in st.detail and st.model == "gpt-5.3-codex",
           f"running: {st.state}/{st.detail}/{st.model}")
        # usage: first-sight full replay counts all deltas, attributed per event
        # day: (100+20) + (200+50) = 370 — all events are today
        ok(st.tokens_today == 370, f"usage delta: {st.tokens_today}")
        # session total reads the cumulative total_token_usage directly
        ok(st.sess_tokens == 2100 and st.sess_turns == 0,
           f"session usage: {st.sess_tokens} tok / {st.sess_turns} turns")

        # waiting: approval request
        append(f, [json.dumps({"timestamp": iso(now - 1), "type": "event_msg",
                               "payload": {"type": "exec_approval_request",
                                           "call_id": "c1",
                                           "command": ["bash", "-lc", "rm -rf"]}})])
        st = w.poll()
        ok(st.state == "waiting" and "bash" in st.detail,
           f"waiting: {st.state}/{st.detail}")

        # task_complete clears + counts a turn
        append(f, [json.dumps({"timestamp": iso(now - 1), "type": "event_msg",
                               "payload": {"type": "task_complete",
                                           "last_agent_message": "done"}})])
        st = w.poll()
        ok(st.state == "running" and st.turns_today == 1,
           f"complete: {st.state}/{st.turns_today} turn")
        ok(st.sess_tokens == 2100 and st.sess_turns == 1,
           f"complete session: {st.sess_tokens} tok / {st.sess_turns} turns")

        # stale & offline
        old = now - 86400 * 2
        os.utime(f, (old, old))
        w2 = CodexWatcher(home=home)
        st = w2.poll()
        ok(st.state == "offline", f"offline: {st.state}")


def test_store_restart():
    print("== store: restart without double-counting")
    with tempfile.TemporaryDirectory() as td:
        state = Path(td) / "usage_state.json"
        home = Path(td) / "codex"
        day = datetime.fromtimestamp(time.time()).strftime("%Y/%m/%d")
        f = home / "sessions" / day / "rollout-r1.jsonl"
        now = time.time()
        append(f, [
            json.dumps({"timestamp": iso(now - 30), "type": "session_meta",
                        "payload": {"id": "r1", "cwd": "C:\\proj"}}),
            json.dumps({"timestamp": iso(now - 30), "type": "event_msg",
                        "payload": {"type": "token_count", "info": {
                            "total_token_usage": {"input_tokens": 900,
                                                  "output_tokens": 100,
                                                  "reasoning_output_tokens": 20}}}}),
            json.dumps({"timestamp": iso(now - 2), "type": "event_msg",
                        "payload": {"type": "exec_command_begin",
                                    "command": ["bash", "-lc", "pytest"], "cwd": "C:\\proj"}}),
        ])
        store = UsageStore(state)
        w = CodexWatcher(home=home, store=store)
        st = w.poll()
        ok(st.tokens_today == 120, f"first run counts 120 ({st.tokens_today})")
        ok(state.exists(), "state file written")

        # monitor restarts: same cumulative file replayed -> must NOT double-count
        w2 = CodexWatcher(home=home, store=UsageStore(state))
        st2 = w2.poll()
        ok(st2.tokens_today == 120, f"restart keeps 120 ({st2.tokens_today})")

        # new live delta arrives -> counted once on top
        append(f, [json.dumps({"timestamp": iso(now), "type": "event_msg",
                               "payload": {"type": "token_count", "info": {
                                   "total_token_usage": {"input_tokens": 1800,
                                                         "output_tokens": 300,
                                                         "reasoning_output_tokens": 70},
                                   "last_token_usage": {"output_tokens": 200,
                                                        "reasoning_output_tokens": 50}}}})])
        w3 = CodexWatcher(home=home, store=UsageStore(state))
        st3 = w3.poll()
        ok(st3.tokens_today == 370, f"live delta counted once ({st3.tokens_today})")


def main():
    test_tail_and_usage()
    test_grokbuild()
    test_claude()
    test_codex()
    test_store_restart()
    print(f"\nALL {PASS} CHECKS PASSED")


if __name__ == "__main__":
    main()
