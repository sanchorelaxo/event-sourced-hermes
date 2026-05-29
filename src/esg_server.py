"""ESG MCP Server — exposes event-sourced graph storage as MCP tools."""

import json
import os
from pathlib import Path

from fastmcp import FastMCP

from esg_store import Store

DATA_DIR = Path(os.environ.get("ESG_DATA_DIR", Path(__file__).parent.parent / "data"))
store = Store(data_dir=str(DATA_DIR))

mcp = FastMCP("Event-Sourced Graph Store")


@mcp.tool
def graph_create(name: str) -> str:
    """Create a new named event graph. Returns the graph_id."""
    return store.graph_create(name)


@mcp.tool
def graph_ensure(name: str) -> str:
    """Get or create a named graph. Idempotent — safe for session-logging."""
    return store.graph_ensure(name)


@mcp.tool
def graph_emit(graph_id: str, event_type: str, payload_json: str = "{}") -> str:
    """Append an event to a graph. payload_json is a JSON string for the payload."""
    payload = json.loads(payload_json)
    return store.graph_emit(graph_id, event_type, payload)


@mcp.tool
def graph_events(graph_id: str, skip_internal: bool = True) -> list[dict]:
    """Read events from a graph. Skips internal events by default."""
    return store.graph_events(graph_id, skip_internal=skip_internal)


@mcp.tool
def graph_fork(graph_id: str, at_event_idx: int, name: str) -> str:
    """Fork a graph at a given event index. Returns forked graph_id."""
    return store.graph_fork(graph_id, at_event_idx, name)


@mcp.tool
def graph_diff(graph_id_a: str, graph_id_b: str) -> dict:
    """Compare two graphs. Returns common_prefix_len, diverged_at, a_only, b_only."""
    return store.graph_diff(graph_id_a, graph_id_b)
