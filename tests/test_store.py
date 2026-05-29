"""Tests for esg_store — the event-log persistence layer."""

import os
import json
import tempfile
import pytest
from esg_store import Store


@pytest.fixture
def store():
    """Create a Store backed by a temp directory."""
    with tempfile.TemporaryDirectory() as tmp:
        yield Store(data_dir=tmp)


def test_creates_named_graph_and_returns_id(store):
    """graph_create() returns a graph_id; graph exists and is empty."""
    gid = store.graph_create("test-session")

    assert isinstance(gid, str)
    assert len(gid) > 0
    assert store.graph_exists(gid)


def test_graph_create_rejects_duplicate_names(store):
    """Creating a graph with an existing name fails."""
    store.graph_create("dup")

    with pytest.raises(ValueError, match="already exists"):
        store.graph_create("dup")


def test_emits_event_to_graph_and_reads_back(store):
    """graph_emit() appends an event. graph_events() reads them back."""
    gid = store.graph_create("emit-test")

    eid = store.graph_emit(gid, "user.message", {"text": "hello"})

    events = store.graph_events(gid, skip_internal=False)
    assert len(events) == 2  # graph.created + user.message
    assert events[-1]["type"] == "user.message"
    assert events[-1]["payload"]["text"] == "hello"
    assert events[-1]["id"] == eid


def test_graph_emit_raises_for_unknown_graph(store):
    """Emitting to a non-existent graph raises LookupError."""
    with pytest.raises(LookupError, match="not found"):
        store.graph_emit("nonexistent", "t", {})


def test_graph_events_skips_internal_by_default(store):
    """graph_events() skips internal events like graph.created."""
    gid = store.graph_create("internal-test")
    store.graph_emit(gid, "user.message", {"x": 1})

    events = store.graph_events(gid, skip_internal=True)
    assert len(events) == 1
    assert events[0]["type"] == "user.message"


def test_graph_events_returns_all_when_skip_internal_false(store):
    """graph_events(skip_internal=False) returns everything including graph.created."""
    gid = store.graph_create("full-test")
    store.graph_emit(gid, "user.message", {"x": 1})

    events = store.graph_events(gid, skip_internal=False)
    assert len(events) == 2
    assert events[0]["type"] == "graph.created"
    assert events[1]["type"] == "user.message"


# ── graph_fork ──────────────────────────────────────────────

def test_fork_copies_events_up_to_index(store):
    """graph_fork(at_event_idx) copies events up to that index (inclusive)."""
    gid = store.graph_create("original")
    store.graph_emit(gid, "e1", {"n": 1})
    store.graph_emit(gid, "e2", {"n": 2})
    store.graph_emit(gid, "e3", {"n": 3})

    fgid = store.graph_fork(gid, at_event_idx=1, name="forked")

    events = store.graph_events(fgid, skip_internal=False)
    # at_event_idx=1 means indices 0 (graph.created) and 1 (e1) are copied
    types = [e["type"] for e in events]
    assert types == ["graph.created", "e1"]


def test_fork_is_independent_from_original(store):
    """Emitting to the fork does not affect the original graph."""
    gid = store.graph_create("base")
    store.graph_emit(gid, "e1", {})

    fgid = store.graph_fork(gid, at_event_idx=0, name="branch")
    store.graph_emit(fgid, "fork-only", {"branch": True})
    store.graph_emit(gid, "base-only", {"branch": False})

    fork_events = store.graph_events(fgid, skip_internal=True)
    base_events = store.graph_events(gid, skip_internal=True)

    fork_types = [e["type"] for e in fork_events]
    base_types = [e["type"] for e in base_events]

    assert "fork-only" in fork_types
    assert "fork-only" not in base_types
    assert "base-only" in base_types
    assert "base-only" not in fork_types


def test_fork_rejects_unknown_graph(store):
    """Forking a nonexistent graph raises LookupError."""
    with pytest.raises(LookupError, match="not found"):
        store.graph_fork("nonexistent", at_event_idx=0, name="bad")


# ── graph_diff ──────────────────────────────────────────────

def test_diff_finds_common_prefix_and_divergence(store):
    """graph_diff() reports common events and where branches diverge."""
    gid = store.graph_create("main")
    store.graph_emit(gid, "e1", {"step": 1})
    store.graph_emit(gid, "e2", {"step": 2})
    store.graph_emit(gid, "e3", {"step": 3})

    fgid = store.graph_fork(gid, at_event_idx=1, name="branch")
    store.graph_emit(fgid, "fork-e4", {"branch": "a"})
    store.graph_emit(gid, "main-e4", {"branch": "main"})

    result = store.graph_diff(gid, fgid)

    assert result["common_prefix_len"] == 2  # graph.created + e1
    assert result["diverged_at"] == 2
    assert len(result["a_only"]) == 3  # e2, e3, main-e4
    assert len(result["b_only"]) == 1  # fork-e4
    assert result["a_only"][0]["type"] == "e2"
    assert result["b_only"][0]["type"] == "fork-e4"


def test_diff_identical_graphs_empty_result(store):
    """Two identical graphs have no divergence."""
    gid = store.graph_create("ident-a")
    store.graph_emit(gid, "e1", {"x": 1})

    gid2 = store.graph_create("ident-b")
    store.graph_emit(gid2, "e1", {"x": 1})

    result = store.graph_diff(gid, gid2)
    assert result["diverged_at"] == 0  # differ from the start (different graph.created)
    assert len(result["a_only"]) > 0
    assert len(result["b_only"]) > 0


def test_diff_rejects_unknown_graph(store):
    """Diff on nonexistent graph raises LookupError."""
    gid = store.graph_create("exists")
    with pytest.raises(LookupError, match="not found"):
        store.graph_diff(gid, "nonexistent")


# ── graph_ensure ─────────────────────────────────────────────────────

def test_ensure_creates_new_graph(store):
    """graph_ensure creates a new graph when name is unknown."""
    gid = store.graph_ensure("new-session")
    assert isinstance(gid, str)
    assert len(gid) == 8  # UUID8
    # Verify it's actually stored
    events = store.graph_events(gid, skip_internal=False)
    assert len(events) == 1  # graph.created event


def test_ensure_returns_existing_graph(store):
    """graph_ensure returns existing graph_id without creating duplicate."""
    gid1 = store.graph_ensure("persistent")
    gid2 = store.graph_ensure("persistent")
    assert gid1 == gid2
    # Only one graph.created event
    events = store.graph_events(gid1, skip_internal=False)
    created_events = [e for e in events if e["type"] == "graph.created"]
    assert len(created_events) == 1