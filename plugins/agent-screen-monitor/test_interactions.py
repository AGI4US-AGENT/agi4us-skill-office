"""Regression tests for real Codex interaction records (no hardware)."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from watchers import interactions as it
from watchers.codex import CodexWatcher

class InteractionTests(unittest.TestCase):
    def setUp(self):
        self.info = {}
    def call(self, cid, name, code=None):
        p = dict(type="custom_tool_call" if code else "function_call", call_id=cid, name=name)
        if code:
            p["input"] = code
        it.observe(self.info, p)
    def output(self, cid):
        it.observe(self.info, dict(type="function_call_output", call_id=cid, output='{"accepted":true}'))
    def test_code_mode_permission_and_exact_completion(self):
        self.call("approval", "exec", "text(await tools.request_permissions({permissions:{}}));")
        self.call("other", "exec", "await tools.exec_command({cmd:'echo hi'})")
        self.output("other")
        self.assertEqual(it.live(self.info)["label"], "审批")
        self.output("approval")
        self.assertIsNone(it.live(self.info))
    def test_direct_input_and_permission(self):
        for name in ("request_permissions", "request_user_input", "ask_user_question"):
            self.call(name, name)
            self.assertIsNotNone(it.live(self.info))
            self.output(name)
            self.assertIsNone(it.live(self.info))
    def test_examples_and_comments_are_ignored(self):
        for code in ('const x="tools.request_permissions({})"',
                     "// tools.request_permissions({})", "/* tools.request_user_input({}) */",
                     "const x=`tools.request_permissions({})`", "const x='tools.request_user_input({})'"):
            self.call("ignored", "exec", code)
            self.assertIsNone(it.live(self.info), code)
    def test_async_questions_keep_waiting_until_all_answers(self):
        it.observe(self.info, dict(type="function_call",call_id="q",name="request_user_input_async",
                                  arguments=json.dumps({"questions":[{},{}]})))
        self.output("q")
        it.boundary(self.info,"task_complete")
        it.boundary(self.info,"task_started")
        self.assertIsNotNone(it.live(self.info))
        for index in (0,1):
            reply=[dict(questionItemId=json.dumps(["request_user_input_async","q",index]),answer="yes")]
            it.observe(self.info, dict(type="message",role="user",content=[dict(text=
                "<send_user_message_question_reply>"+json.dumps(reply)+"</send_user_message_question_reply>")]))
            self.assertEqual(it.live(self.info) is None, index==1)
    def test_unrelated_reply_does_not_clear(self):
        self.call("q", "request_user_input_async")
        self.output("other")
        self.assertIsNotNone(it.live(self.info))
        it.observe(self.info, dict(type="message",role="assistant",content=[dict(text="answer")]))
        self.assertIsNotNone(it.live(self.info))
    def test_plain_user_reply_resolves_old_async_question(self):
        self.call("q", "request_user_input_async")
        it.observe(self.info, dict(type="message",role="user",content=[dict(text="已经完成了")]))
        self.assertIsNone(it.live(self.info))
    def test_app_context_is_not_an_answer(self):
        self.call("q", "request_user_input_async")
        it.observe(self.info, dict(type="message",role="user",content=[dict(text='<external_codex_apps_open_page>{"page_id":null}</external_codex_apps_open_page>')]))
        self.assertIsNotNone(it.live(self.info))
    def test_abort_and_expiry(self):
        for event in ("turn_aborted","error","stream_error"):
            self.call("q","request_user_input_async")
            it.boundary(self.info,event)
            self.assertIsNone(it.live(self.info))
        self.call("a","request_permissions")
        self.assertIsNone(it.live(self.info,time.time()+it.TTL+1))
    def test_rollout_waiting_outranks_other_active_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp); root=home/"sessions"; root.mkdir()
            def write(name, payloads):
                (root/name).write_text("".join(json.dumps(dict(type="response_item",payload=p))+"\n" for p in payloads))
            write("rollout-a.jsonl",[dict(type="custom_tool_call",name="exec",call_id="a",
                  input="await tools.request_permissions({permissions:{}})")])
            write("rollout-b.jsonl",[dict(type="function_call",name="exec_command",call_id="b")])
            watcher=CodexWatcher(home=home)
            state=watcher.poll()
            self.assertEqual(state.state,"waiting")
            self.assertIn("审批",state.detail)
    def test_checkpoint_restores_pending_question(self):
        class Store:
            aux={}
            def aux_for(self, tool): return self.aux
            def usage_for(self, tool):
                from watchers.base import Usage
                return Usage()
            def pos_for(self, path): return (0,0)
            def save_tool(self, *args, aux): self.aux=aux
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp); root=home/"sessions";root.mkdir()
            (root/"rollout-q.jsonl").write_text(json.dumps(dict(type="response_item",payload=dict(
                type="function_call",call_id="q",name="request_user_input_async")))+"\n")
            store=Store();watcher=CodexWatcher(home=home,store=store)
            self.assertEqual(watcher.poll().state,"waiting")
            restored=CodexWatcher(home=home,store=store)
            self.assertTrue(restored.info)
            self.assertIsNotNone(it.live(next(iter(restored.info.values()))))

if __name__ == "__main__": unittest.main()
