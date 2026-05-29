"""Tests for the esg_log CLI tool — bridges Hermes turns to event-sourced graphs."""

import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest


TOOL_SCRIPT = Path(__file__).parent.parent / "tools" / "esg_log.py"
PROJECT_SRC = str(TOOL_SCRIPT.parent.parent / "src")


def _tool(*args, data_dir: str | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": PROJECT_SRC}
    if data_dir:
        env["ESG_DATA_DIR"] = data_dir
    return subprocess.run(
        [sys.executable, str(TOOL_SCRIPT), *args],
        capture_output=True, text=True, env=env,
    )


def _events(data_dir: str, gid: str) -> list[dict]:
    path = Path(data_dir) / f"{gid}.jsonl"
    if not path.exists():
        return []
    events = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                events.append(json.loads(line))
    return events


@pytest.fixture
def tmpdata():
    """Temporary data directory, cleaned after test."""
    d = Path(os.environ.get("ESG_TEST_DIR", "/tmp")) / f"esg-test-{uuid.uuid4().hex[:8]}"
    d.mkdir()
    yield str(d)
    shutil.rmtree(d, ignore_errors=True)


# ── ensure-graph ────────────────────────────────────────────────────────

def test_ensure_graph_creates_and_returns_id(tmpdata):
    """ensure-graph creates a graph and prints its ID."""
    result = _tool("ensure-graph", "my-session", data_dir=tmpdata)
    assert result.returncode == 0, result.stderr
    gid = result.stdout.strip()
    assert len(gid) == 8
    assert (Path(tmpdata) / f"{gid}.jsonl").exists()


def test_ensure_graph_is_idempotent(tmpdata):
    """Calling ensure-graph twice returns the same ID."""
    gid1 = _tool("ensure-graph", "persistent", data_dir=tmpdata).stdout.strip()
    gid2 = _tool("ensure-graph", "persistent", data_dir=tmpdata).stdout.strip()
    assert gid1 == gid2


# ── log ─────────────────────────────────────────────────────────────────

def test_log_user_turn(tmpdata):
    """Log a user turn event with content."""
    gid = _tool("ensure-graph", "chat-log", data_dir=tmpdata).stdout.strip()
    r = _tool("log", gid, "user", "--content", "what is the weather?", data_dir=tmpdata)
    assert r.returncode == 0, r.stderr

    evts = _events(tmpdata, gid)
    user_evts = [e for e in evts if e["type"] == "turn.user"]
    assert len(user_evts) == 1
    assert user_evts[0]["payload"]["role"] == "user"
    assert "what is the weather" in user_evts[0]["payload"]["content"]


def test_log_assistant_turn_with_model(tmpdata):
    """Log an assistant turn with model name and tools used."""
    gid = _tool("ensure-graph", "chat-log", data_dir=tmpdata).stdout.strip()
    r = _tool("log", gid, "assistant", "--content", "sunny, 22C",
              "--model", "deepseek-v4", "--tools", "web_search,terminal",
              "--session", "abc123", data_dir=tmpdata)
    assert r.returncode == 0, r.stderr

    evts = _events(tmpdata, gid)
    asst = [e for e in evts if e["type"] == "turn.assistant"]
    assert len(asst) == 1
    p = asst[0]["payload"]
    assert p["role"] == "assistant"
    assert p["model"] == "deepseek-v4"
    assert p["tools_used"] == ["web_search", "terminal"]
    assert p["session_id"] == "abc123"


def test_log_tool_turn(tmpdata):
    """Log a tool invocation turn."""
    gid = _tool("ensure-graph", "chat-log", data_dir=tmpdata).stdout.strip()
    r = _tool("log", gid, "tool", "--content", '{"tool":"web_search","result":"found"}',
              "--tools", "web_search", data_dir=tmpdata)
    assert r.returncode == 0, r.stderr

    evts = _events(tmpdata, gid)
    tool_evts = [e for e in evts if e["type"] == "turn.tool"]
    assert len(tool_evts) == 1
    assert tool_evts[0]["payload"]["role"] == "tool"


def test_log_unknown_graph_exits_with_error(tmpdata):
    """Logging to a nonexistent graph exits non-zero."""
    r = _tool("log", "deadbeef", "user", "--content", "hello", data_dir=tmpdata)
    assert r.returncode != 0
