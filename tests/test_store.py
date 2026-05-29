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