"""Tests for esg_session plugin — auto-logs Hermes session lifecycle events."""

import importlib
import json
import os
import tempfile
import pytest

# Allow importing esg_store from the project src
import sys
from pathlib import Path
SRC_DIR = str(Path(__file__).parent.parent / "src")
sys.path.insert(0, SRC_DIR)

from esg_store import Store


# ── helpers ───────────────────────────────────────────────────────────

def _load_plugin_module():
    """Import the esg_session plugin module by path."""
    plugin_dir = Path(__file__).parent.parent / "plugins" / "esg_session"
    sys.path.insert(0, str(plugin_dir.parent.parent))
    spec = importlib.util.spec_from_file_location(
        "esg_session",
        str(plugin_dir / "__init__.py"),
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeCtx:
    """Minimal PluginContext mock — wraps a Store and simulates config calls."""

    def __init__(self, store, enabled=True, graph_name="esg-session-test"):
        self.store = store
        self._enabled = enabled
        self._graph_name = graph_name
        self._hooks = {}

    def register_hook(self, hook_name, callback):
        self._hooks.setdefault(hook_name, []).append(callback)

    def invoke_hook(self, hook_name, **kwargs):
        for cb in self._hooks.get(hook_name, []):
            cb(**kwargs)


@pytest.fixture
def fake_ctx():
    """PluginContext-like fixture backed by a temp Store."""
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(data_dir=tmp)
        yield _FakeCtx(store)


# ── module loading ────────────────────────────────────────────────────

def test_plugin_module_loads_and_has_register():
    """The plugin __init__.py exports a register(ctx) callable."""
    mod = _load_plugin_module()
    assert hasattr(mod, "register"), "Plugin must export register(ctx)"
    assert callable(mod.register)


# ── register + hook registration ──────────────────────────────────────

def test_register_hooks_for_all_session_events():
    """register() subscribes to pre_llm_call, post_llm_call, post_tool_call,
    on_session_start, and on_session_end."""
    mod = _load_plugin_module()

    # Collect hook names during register
    registered = []

    class HookTrackingCtx:
        def register_hook(self, hook_name, _callback):
            registered.append(hook_name)

    mod.register(HookTrackingCtx())

    assert "pre_llm_call" in registered
    assert "post_llm_call" in registered
    assert "post_tool_call" in registered
    assert "on_session_start" in registered
    assert "on_session_end" in registered


# ── event logging behaviour ───────────────────────────────────────────

class _RealPluginCtx:
    """Context that bridges the plugin's actual register() to a real Store,
    with real hook invocations matching what the Hermes core sends."""

    def __init__(self, store, graph_name="esg-session-test"):
        self.store = store
        self.graph_name = graph_name
        self._hooks = {}
        # Simulate the real Hermes plugin config dict that the hooks read
        self.cfg = {"esg": {"enabled": True, "graph_name": graph_name}}

    def register_hook(self, hook_name, callback):
        self._hooks.setdefault(hook_name, []).append(callback)

    def fire(self, hook_name, **kwargs):
        for cb in self._hooks.get(hook_name, []):
            cb(**kwargs)

    @property
    def _graph_id(self):
        return self.store.graph_ensure(self.graph_name)


@pytest.fixture
def plugin_ctx():
    """A fixture that registers the real plugin against a temp Store."""
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(data_dir=tmp)
        ctx = _RealPluginCtx(store)
        mod = _load_plugin_module()
        mod.register(ctx)
        yield ctx


def test_on_session_start_ensures_graph(plugin_ctx):
    """on_session_start creates (or ensures) the event graph."""
    plugin_ctx.fire("on_session_start",
                    session_id="sess-1",
                    model="deepseek-v4",
                    platform="cli")

    gid = plugin_ctx.store.graph_ensure(plugin_ctx.graph_name)
    events = plugin_ctx.store.graph_events(gid, skip_internal=False)
    assert len(events) == 1  # graph.created only
    assert events[0]["type"] == "graph.created"


def test_pre_llm_call_logs_user_message(plugin_ctx):
    """pre_llm_call logs the user's message as a turn.user event."""
    plugin_ctx.fire("on_session_start", session_id="sess-1",
                    model="deepseek-v4", platform="cli")
    plugin_ctx.fire("pre_llm_call",
                    session_id="sess-1",
                    user_message="What is 2+2?",
                    conversation_history=[],
                    is_first_turn=True,
                    model="deepseek-v4",
                    platform="cli")

    gid = plugin_ctx._graph_id
    events = plugin_ctx.store.graph_events(gid, skip_internal=True)
    user_events = [e for e in events if e["type"] == "turn.user"]
    assert len(user_events) == 1
    p = user_events[0]["payload"]
    assert p["content"] == "What is 2+2?"
    assert p["session_id"] == "sess-1"


def test_post_llm_call_logs_assistant_response(plugin_ctx):
    """post_llm_call logs the assistant's response as a turn.assistant event."""
    plugin_ctx.fire("on_session_start", session_id="sess-1",
                    model="deepseek-v4", platform="cli")
    plugin_ctx.fire("post_llm_call",
                    session_id="sess-1",
                    user_message="What is 2+2?",
                    assistant_response="4",
                    conversation_history=[],
                    model="deepseek-v4",
                    platform="cli")

    gid = plugin_ctx._graph_id
    events = plugin_ctx.store.graph_events(gid, skip_internal=True)
    asst = [e for e in events if e["type"] == "turn.assistant"]
    assert len(asst) == 1
    p = asst[0]["payload"]
    assert p["content"] == "4"
    assert p["model"] == "deepseek-v4"


def test_post_tool_call_logs_tool_invocation(plugin_ctx):
    """post_tool_call logs a tool invocation as a turn.tool event."""
    plugin_ctx.fire("on_session_start", session_id="sess-1",
                    model="deepseek-v4", platform="cli")
    plugin_ctx.fire("post_tool_call",
                    tool_name="web_search",
                    args={"query": "weather"},
                    result='{"data": "sunny"}',
                    task_id="task-1",
                    session_id="sess-1",
                    tool_call_id="call-1",
                    duration_ms=150)

    gid = plugin_ctx._graph_id
    events = plugin_ctx.store.graph_events(gid, skip_internal=True)
    tool_events = [e for e in events if e["type"] == "turn.tool"]
    assert len(tool_events) == 1
    p = tool_events[0]["payload"]
    assert p["tool_name"] == "web_search"
    assert p["duration_ms"] == 150
    assert p["session_id"] == "sess-1"


def test_multiple_turns_record_in_order(plugin_ctx):
    """A full session cycle records events in correct sequence."""
    ctx = plugin_ctx
    ctx.fire("on_session_start", session_id="sess-1",
             model="deepseek-v4", platform="cli")

    # Turn 1
    ctx.fire("pre_llm_call", session_id="sess-1", user_message="hi",
             conversation_history=[], is_first_turn=True,
             model="deepseek-v4", platform="cli")
    ctx.fire("post_tool_call", tool_name="web_search", args={},
             result='{}', task_id="t1", session_id="sess-1",
             tool_call_id="c1", duration_ms=50)
    ctx.fire("post_llm_call", session_id="sess-1", user_message="hi",
             assistant_response="hello!", conversation_history=[],
             model="deepseek-v4", platform="cli")

    # Turn 2
    ctx.fire("pre_llm_call", session_id="sess-1", user_message="again",
             conversation_history=[], is_first_turn=False,
             model="deepseek-v4", platform="cli")
    ctx.fire("post_llm_call", session_id="sess-1", user_message="again",
             assistant_response="ok!", conversation_history=[],
             model="deepseek-v4", platform="cli")

    gid = ctx._graph_id
    events = ctx.store.graph_events(gid, skip_internal=True)
    types = [e["type"] for e in events]
    assert types == [
        "turn.user", "turn.tool", "turn.assistant",   # turn 1
        "turn.user", "turn.assistant",                 # turn 2
    ]


def test_session_end_logs_event(plugin_ctx):
    """on_session_end records a session.completed event."""
    plugin_ctx.fire("on_session_start", session_id="sess-1",
                    model="deepseek-v4", platform="cli")
    plugin_ctx.fire("on_session_end",
                    session_id="sess-1",
                    completed=True,
                    interrupted=False,
                    model="deepseek-v4",
                    platform="cli")

    gid = plugin_ctx._graph_id
    events = plugin_ctx.store.graph_events(gid, skip_internal=True)
    end_events = [e for e in events if e["type"] == "session.ended"]
    assert len(end_events) == 1
    p = end_events[0]["payload"]
    assert p["completed"] is True
    assert p["interrupted"] is False
