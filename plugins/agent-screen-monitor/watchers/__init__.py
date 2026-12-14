"""Watcher package: per-CLI agent state + usage readers."""

from .base import AgentState, Usage, fmt_tokens
from .claudecode import ClaudeCodeWatcher
from .codex import CodexWatcher
from .grokbuild import GrokBuildWatcher


def create_watchers() -> list:
    return [GrokBuildWatcher(), ClaudeCodeWatcher(), CodexWatcher()]


__all__ = [
    "AgentState",
    "Usage",
    "fmt_tokens",
    "GrokBuildWatcher",
    "ClaudeCodeWatcher",
    "CodexWatcher",
    "create_watchers",
]
