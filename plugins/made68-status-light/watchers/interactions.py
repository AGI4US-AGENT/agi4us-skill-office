"""Read-only fallback for explicit Codex permission and user-input calls.

This consumes rollout records, not arbitrary assistant prose. It supplements
hooks for host interaction paths that do not emit PermissionRequest.
"""
import json
import re
import time

TTL = 30 * 60
KINDS = {"request_permissions": "审批", "request_user_input": "输入",
         "request_user_input_async": "输入", "ask_user_question": "输入"}
# Remove quoted literals, template literals and comments before recognizing a
# code-mode call. A quoted example must never become a waiting notification.
LITERALS = re.compile(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*[\s\S]*?\*/")
CALL = re.compile(r"\btools\s*\.\s*(request_permissions|request_user_input|ask_user_question)\s*\(")


def live(info, now=None):
    now = time.time() if now is None else now
    requests = info.setdefault("interactions", {})
    for cid, entry in list(requests.items()):
        if entry.get("expires", 0) <= now:
            del requests[cid]
    return next(iter(requests.values()), None)


def observe(info, payload, timestamp=None):
    requests = info.setdefault("interactions", {})
    typ = payload.get("type")
    cid = payload.get("call_id") or payload.get("id")
    if typ in ("function_call", "custom_tool_call"):
        name = str(payload.get("name") or "").split(".")[-1]
        kind = name if name in KINDS else None
        if name == "exec" and typ == "custom_tool_call":
            code = LITERALS.sub(" ", str(payload.get("input") or ""))
            match = CALL.search(code)
            kind = match.group(1) if match else None
        if cid and kind:
            now = time.time() if timestamp is None else timestamp
            questions = None
            if kind == "request_user_input_async":
                try:
                    args = payload.get("arguments") or {}
                    args = json.loads(args) if isinstance(args, str) else args
                    questions = list(range(len(args.get("questions") or [None])))
                except (ValueError, AttributeError, TypeError):
                    questions = [0]
            requests[cid] = {"kind": kind, "label": KINDS[kind],
                             "expires": now + TTL, "questions": questions}
    elif typ in ("function_call_output", "custom_tool_call_output"):
        entry = requests.get(cid)
        if entry and entry["kind"] != "request_user_input_async":
            requests.pop(cid, None)
        elif entry:
            # An async question's accepted response is not the user's answer.
            output = payload.get("output")
            try:
                output = json.loads(output) if isinstance(output, str) else output
                if isinstance(output, dict) and output.get("accepted") is False:
                    requests.pop(cid, None)
            except (ValueError, TypeError):
                pass
    elif typ == "message" and payload.get("role") == "user":
        for content in payload.get("content") or []:
            text = content.get("text", "") if isinstance(content, dict) else ""
            prefix, suffix = "<send_user_message_question_reply>", "</send_user_message_question_reply>"
            text = text.strip()
            if not (text.startswith(prefix) and text.endswith(suffix)):
                # A normal user follow-up answers/supersedes old async questions.
                # App context snapshots are not user answers.
                if text and not text.startswith(("<external_", "<environment_context>", "<turn_aborted>")):
                    for pending_id, entry in list(requests.items()):
                        if entry.get("kind") == "request_user_input_async":
                            del requests[pending_id]
                continue
            try:
                replies = json.loads(text[len(prefix):-len(suffix)])
                for reply in replies:
                    ident = json.loads(reply.get("questionItemId") or "null")
                    if not isinstance(ident, list) or len(ident) != 3:
                        continue
                    tool, call, index = ident
                    entry = requests.get(call)
                    if entry and entry["kind"] == tool == "request_user_input_async":
                        remaining = entry.get("questions") or []
                        entry["questions"] = [i for i in remaining if i != index]
                        if not entry["questions"]:
                            del requests[call]
            except (ValueError, TypeError, AttributeError):
                continue


def boundary(info, event):
    if event in ("turn_aborted", "error", "stream_error"):
        info["interactions"] = {}
    elif event in ("task_started", "task_complete"):
        # Async UI questions remain pending across turns until answered.
        info["interactions"] = {cid: entry for cid, entry in info.get("interactions", {}).items()
                                if entry.get("kind") == "request_user_input_async"}
