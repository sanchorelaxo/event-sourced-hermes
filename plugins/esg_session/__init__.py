"""esg_session plugin — auto-log Hermes session lifecycle events.

Hooks into the session lifecycle to persist every user message,
assistant response, and tool call as events in an event-sourced
graph (activegraph-compatible JSONL store).  Enables downstream
fork/diff/replay/audit without any core code changes.

Config (in ~/.hermes/config.yaml):
    esg:
      enabled: true          # toggle logging on/off (default: true)
      graph_name: "default"  # the named graph to log into

The plugin calls esg_store.Store directly (no shell-out) for
minimum overhead per turn.
"""

from __future__ import annotations

import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Store discovery ────────────────────────────────────────────────────
_ESG_STORE = None


def _get_store():
    global _ESG_STORE
    if _ESG_STORE is not None:
        return _ESG_STORE
    project_src = Path(__file__).resolve().parents[2] / "src"
    if str(project_src) not in sys.path:
        sys.path.insert(0, str(project_src))
    from esg_store import Store  # noqa: E402
    data_dir = os.environ.get(
        "ESG_DATA_DIR",
        str(project_src.parent / "data"),
    )
    _ESG_STORE = Store(data_dir=data_dir)
    return _ESG_STORE


def _resolve_store(ctx):
    """Return a Store, preferring one attached to the plugin context if present.

    Tests can attach a store via ctx.store so the plugin writes to the
    same temporary directory used by the test fixture.  If no store is
    attached the default singleton is used.
    """
    if hasattr(ctx, "store") and ctx.store is not None:
        return ctx.store
    return _get_store()


# ── Config helpers ─────────────────────────────────────────────────────


def _is_enabled(ctx) -> bool:
    try:
        val = ctx.cfg.get("esg", {}).get("enabled", True)
        return bool(val)
    except (AttributeError, KeyError):
        return True


def _graph_name(ctx) -> str:
    try:
        return ctx.cfg.get("esg", {}).get("graph_name", "default")
    except (AttributeError, KeyError):
        return "default"


def _emit(ctx, event_type, payload):
    """Resolve store, ensure graph, and emit a single event."""
    store = _resolve_store(ctx)
    gid = store.graph_ensure(_graph_name(ctx))
    store.graph_emit(gid, event_type, payload)


# ── Hook callbacks ─────────────────────────────────────────────────────


def _on_session_start(session_id, model, platform, **kwargs):
    ctx = _on_session_start._ctx
    if not _is_enabled(ctx):
        return
    try:
        _resolve_store(ctx).graph_ensure(_graph_name(ctx))
    except Exception:
        logger.exception("esg_session: on_session_start failed")


def _on_session_end(session_id, completed, interrupted, model,
                    platform, **kwargs):
    ctx = _on_session_end._ctx
    if not _is_enabled(ctx):
        return
    try:
        _emit(ctx, "session.ended", {
            "session_id": session_id,
            "completed": completed,
            "interrupted": interrupted,
            "model": model,
            "platform": platform,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
    except Exception:
        logger.exception("esg_session: on_session_end failed")


def _pre_llm_call(session_id, user_message, conversation_history,
                  is_first_turn, model, platform, **kwargs):
    ctx = _pre_llm_call._ctx
    if not _is_enabled(ctx):
        return
    try:
        _emit(ctx, "turn.user", {
            "session_id": session_id,
            "content": user_message,
            "is_first_turn": is_first_turn,
            "model": model,
            "platform": platform,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
    except Exception:
        logger.exception("esg_session: pre_llm_call failed")


def _post_llm_call(session_id, user_message, assistant_response,
                   conversation_history, model, platform, **kwargs):
    ctx = _post_llm_call._ctx
    if not _is_enabled(ctx):
        return
    try:
        _emit(ctx, "turn.assistant", {
            "session_id": session_id,
            "content": assistant_response,
            "model": model,
            "platform": platform,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
    except Exception:
        logger.exception("esg_session: post_llm_call failed")


def _post_tool_call(tool_name, args, result, task_id,
                    session_id, tool_call_id, duration_ms, **kwargs):
    ctx = _post_tool_call._ctx
    if not _is_enabled(ctx):
        return
    try:
        _emit(ctx, "turn.tool", {
            "session_id": session_id,
            "tool_name": tool_name,
            "duration_ms": duration_ms,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
    except Exception:
        logger.exception("esg_session: post_tool_call failed")


# ── Registration ───────────────────────────────────────────────────────


def register(ctx):
    """Register all hook callbacks with the Hermes plugin context."""
    for cb in [
        _on_session_start, _on_session_end,
        _pre_llm_call, _post_llm_call, _post_tool_call,
    ]:
        cb._ctx = ctx

    ctx.register_hook("on_session_start", _on_session_start)
    ctx.register_hook("on_session_end", _on_session_end)
    ctx.register_hook("pre_llm_call", _pre_llm_call)
    ctx.register_hook("post_llm_call", _post_llm_call)
    ctx.register_hook("post_tool_call", _post_tool_call)

    logger.info("esg_session plugin registered (graph=%s, enabled=%s)",
                _graph_name(ctx), _is_enabled(ctx))
