"""Tests for the ESG MCP server — validates tool presence and behavior."""

import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest


SERVER_FILE = Path(__file__).parent.parent / "src" / "esg_server.py"
SRC_DIR = str(SERVER_FILE.parent)
PROJECT_DATA = SERVER_FILE.parent.parent / "data"


def _env() -> dict:
    return {**os.environ, "PYTHONPATH": SRC_DIR}


def _result(run) -> dict:
    """Extract structured_content.result from a fastmcp call stdout."""
    return json.loads(run.stdout)["structured_content"]["result"]


def _clean_data():
    """Remove all JSONL files from project data dir to reset state."""
    if PROJECT_DATA.exists():
        shutil.rmtree(PROJECT_DATA)
    PROJECT_DATA.mkdir()


@pytest.fixture(autouse=True)
def clean_before_test():
    _clean_data()


def test_server_file_exists_and_imports():
    """The MCP server module loads without ImportError."""
    assert SERVER_FILE.exists(), f"{SERVER_FILE} not found"
    result = subprocess.run(
        [sys.executable, "-c",
         "import importlib; importlib.import_module('esg_server')"],
        cwd=SERVER_FILE.parent, capture_output=True, text=True,
        env=_env(),
    )
    assert result.returncode == 0, f"Import failed: {result.stderr}"


def test_server_has_required_tools():
    """The server exposes the expected set of tools."""
    result = subprocess.run(
        ["fastmcp", "list", str(SERVER_FILE), "--json"],
        capture_output=True, text=True, env=_env(),
    )
    assert result.returncode == 0, f"fastmcp list failed: {result.stderr}"
    data = json.loads(result.stdout)
    tool_names = {t["name"] for t in data["tools"]}
    expected = {"graph_create", "graph_ensure", "graph_emit", "graph_events",
                "graph_fork", "graph_diff"}
    missing = expected - tool_names
    assert not missing, f"Missing tools: {missing}"


def test_graph_create_and_emit_end_to_end():
    """Create a graph, emit an event, and read it back via fastmcp call."""
    spec = str(SERVER_FILE)
    env = _env()
    gname = f"e2e-{uuid.uuid4().hex[:6]}"

    r = subprocess.run(
        ["fastmcp", "call", spec, "graph_create", f"name={gname}", "--json"],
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


def test_graph_ensure_is_idempotent():
    """graph_ensure returns same graph_id on repeated calls."""
    spec = str(SERVER_FILE)
    env = _env()
    gname = f"ensure-{uuid.uuid4().hex[:6]}"

    r1 = subprocess.run(
        ["fastmcp", "call", spec, "graph_ensure", f"name={gname}", "--json"],
        capture_output=True, text=True, env=env,
    )
    assert r1.returncode == 0, f"graph_ensure failed: {r1.stderr}"
    gid1 = _result(r1)

    r2 = subprocess.run(
        ["fastmcp", "call", spec, "graph_ensure", f"name={gname}", "--json"],
        capture_output=True, text=True, env=env,
    )
    assert r2.returncode == 0, f"second graph_ensure failed: {r2.stderr}"
    gid2 = _result(r2)

    assert gid1 == gid2, "graph_ensure should return same id on second call"
