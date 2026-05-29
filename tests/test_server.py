"""Tests for the ESG MCP server — validates tool presence and behavior."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


SERVER_FILE = Path(__file__).parent.parent / "src" / "esg_server.py"
SRC_DIR = str(SERVER_FILE.parent)


def _env(data_dir: str) -> dict:
    return {**os.environ, "PYTHONPATH": SRC_DIR, "ESG_DATA_DIR": data_dir}


def _result(run) -> dict:
    """Extract structured_content.result from a fastmcp call stdout."""
    return json.loads(run.stdout)["structured_content"]["result"]


def test_server_file_exists_and_imports():
    """The MCP server module loads without ImportError."""
    assert SERVER_FILE.exists(), f"{SERVER_FILE} not found"
    result = subprocess.run(
        [sys.executable, "-c",
         "import importlib; importlib.import_module('esg_server')"],
        cwd=SERVER_FILE.parent, capture_output=True, text=True,
        env=_env(tempfile.mkdtemp()),
    )
    assert result.returncode == 0, f"Import failed: {result.stderr}"


def test_server_has_required_tools():
    """The server exposes the expected set of tools."""
    result = subprocess.run(
        ["fastmcp", "list", str(SERVER_FILE), "--json"],
        capture_output=True, text=True, env=_env(tempfile.mkdtemp()),
    )
    assert result.returncode == 0, f"fastmcp list failed: {result.stderr}"
    data = json.loads(result.stdout)
    tool_names = {t["name"] for t in data["tools"]}
    expected = {"graph_create", "graph_emit", "graph_events",
                "graph_fork", "graph_diff"}
    missing = expected - tool_names
    assert not missing, f"Missing tools: {missing}"


def test_graph_create_and_emit_end_to_end():
    """Create a graph, emit an event, and read it back via fastmcp call."""
    spec = str(SERVER_FILE)
    env = _env(tempfile.mkdtemp())

    r = subprocess.run(
        ["fastmcp", "call", spec, "graph_create", "name=main", "--json"],
        capture_output=True, text=True, env=env,
    )
    assert r.returncode == 0, f"graph_create failed: {r.stderr}"
    gid = _result(r)

    r2 = subprocess.run(
        ["fastmcp", "call", spec, "graph_emit",
         f"graph_id={gid}", "event_type=user.message",
         'payload_json={"text":"hello"}', "--json"],
        capture_output=True, text=True, env=env,
    )
    assert r2.returncode == 0, f"graph_emit failed: {r2.stderr}"

    r3 = subprocess.run(
        ["fastmcp", "call", spec, "graph_events",
         f"graph_id={gid}", "skip_internal=true", "--json"],
        capture_output=True, text=True, env=env,
    )
    assert r3.returncode == 0, f"graph_events failed: {r3.stderr}"
    events = _result(r3)
    assert len(events) == 1
    assert events[0]["type"] == "user.message"
    assert events[0]["payload"]["text"] == "hello"
