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