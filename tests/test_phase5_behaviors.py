"""Phase 5: Reactive behaviors via cron — TDD tests.

Covers:
- Pattern matching against event types and payloads
- Cursor-based incremental polling (skip already-seen events)
- Dispatcher: poll store, dispatch to matching subscribers
- Three example behaviors:
  - file-changed-validator: on file.modified, run project tests
  - model-response-auditor: on llm.response, check for PII leakage
  - error-escalator: on tool.error, capture alert data
"""

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

# Allow importing esg_store and esg_behaviors from src/
SRC_DIR = str(Path(__file__).parent.parent / "src")
sys.path.insert(0, SRC_DIR)

# ── Helpers ────────────────────────────────────────────────────────────


@pytest.fixture
def tmp_store():
    """Yield a Store backed by a temp directory."""
    # Import inline so the test file can be collected before the source exists.
    from esg_store import Store

    with tempfile.TemporaryDirectory() as td:
        yield Store(data_dir=td)


def _emit_events(store, gid, events):
    """Emit a list of {type, payload} dicts into a graph."""
    for i, ev in enumerate(events):
        store.graph_emit(gid, ev["type"], ev.get("payload", {}))


# ── Pattern matching ───────────────────────────────────────────────────


class TestPatternMatcher:
    """Tests for the event-pattern matching engine."""

    def test_matches_by_event_type(self):
        """A pattern with only 'type' matches any event of that type."""
        from esg_behaviors import match_event

        event = {"id": "e1", "type": "file.modified", "payload": {"path": "/tmp/x"}}
        pattern = {"type": "file.modified"}

        assert match_event(event, pattern) is True

    def test_does_not_match_different_type(self):
        """A type-only pattern must not match a different event type."""
        from esg_behaviors import match_event

        event = {"id": "e1", "type": "tool.error", "payload": {}}
        pattern = {"type": "file.modified"}

        assert match_event(event, pattern) is False

    def test_matches_by_payload_key_value(self):
        """A pattern can require specific payload key-value pairs."""
        from esg_behaviors import match_event

        event = {
            "id": "e1",
            "type": "llm.response",
            "payload": {"model": "claude", "tokens": 150},
        }
        pattern = {"type": "llm.response", "payload.contains": {"model": "claude"}}

        assert match_event(event, pattern) is True

    def test_payload_match_fails_on_missing_key(self):
        """Payload key must exist for the match to succeed."""
        from esg_behaviors import match_event

        event = {
            "id": "e1",
            "type": "llm.response",
            "payload": {"tokens": 150},
        }
        pattern = {"type": "llm.response", "payload.contains": {"model": "claude"}}

        assert match_event(event, pattern) is False

    def test_payload_match_fails_on_wrong_value(self):
        """Payload value must match exactly."""
        from esg_behaviors import match_event

        event = {
            "id": "e1",
            "type": "llm.response",
            "payload": {"model": "gpt-4"},
        }
        pattern = {"type": "llm.response", "payload.contains": {"model": "claude"}}

        assert match_event(event, pattern) is False

    def test_multiple_patterns_match_any(self):
        """A subscriber with multiple patterns matches if ANY pattern matches."""
        from esg_behaviors import match_any_pattern

        event = {"id": "e1", "type": "tool.error", "payload": {}}
        patterns = [
            {"type": "file.modified"},
            {"type": "tool.error"},
            {"type": "llm.response"},
        ]

        assert match_any_pattern(event, patterns) is True

    def test_multiple_patterns_none_match(self):
        """No patterns match → False."""
        from esg_behaviors import match_any_pattern

        event = {"id": "e1", "type": "user.message", "payload": {}}
        patterns = [
            {"type": "file.modified"},
            {"type": "tool.error"},
        ]

        assert match_any_pattern(event, patterns) is False


# ── Cursor tracking ────────────────────────────────────────────────────


class TestCursorTracker:
    """Tests for incremental cursor (last-seen-index) tracking."""

    def test_returns_zero_for_unknown_subscriber(self):
        """A subscriber without a saved cursor starts at 0."""
        from esg_behaviors import CursorTracker

        with tempfile.TemporaryDirectory() as td:
            ct = CursorTracker(cursor_dir=td)
            assert ct.get("graph-1", "validator") == 0

    def test_save_and_load_cursor(self):
        """Saving a cursor persists it; loading it returns the saved value."""
        from esg_behaviors import CursorTracker

        with tempfile.TemporaryDirectory() as td:
            ct = CursorTracker(cursor_dir=td)
            ct.save("graph-1", "validator", cursor=5)
            assert ct.get("graph-1", "validator") == 5

    def test_cursors_are_scoped_per_graph_and_subscriber(self):
        """Different (graph_id, subscriber_id) pairs are independent."""
        from esg_behaviors import CursorTracker

        with tempfile.TemporaryDirectory() as td:
            ct = CursorTracker(cursor_dir=td)
            ct.save("g1", "validator", cursor=3)
            ct.save("g2", "validator", cursor=7)
            ct.save("g1", "auditor", cursor=10)

            assert ct.get("g1", "validator") == 3
            assert ct.get("g2", "validator") == 7
            assert ct.get("g1", "auditor") == 10

    def test_different_tracker_instances_share_backing_file(self):
        """Two CursorTracker instances pointing at the same dir see each other."""
        from esg_behaviors import CursorTracker

        with tempfile.TemporaryDirectory() as td:
            ct1 = CursorTracker(cursor_dir=td)
            ct1.save("g1", "auditor", cursor=42)

            ct2 = CursorTracker(cursor_dir=td)
            assert ct2.get("g1", "auditor") == 42


# ── Dispatcher ─────────────────────────────────────────────────────────


class TestDispatcher:
    """Tests for the BehaviorDispatcher that polls and dispatches."""

    def test_poll_returns_no_matches_when_no_events(self, tmp_store):
        """Polling an empty graph yields no dispatched results."""
        from esg_behaviors import BehaviorDispatcher, CursorTracker

        gid = tmp_store.graph_create("empty-graph")

        with tempfile.TemporaryDirectory() as td:
            ct = CursorTracker(cursor_dir=td)
            dispatcher = BehaviorDispatcher(store=tmp_store, cursors=ct)

            results = dispatcher.poll(
                graph_id=gid,
                subscriber_id="test-sub",
                patterns=[{"type": "any.event"}],
            )
            assert results == []

    def test_poll_dispatches_matching_events(self, tmp_store):
        """Matching events are returned; non-matching events are skipped."""
        from esg_behaviors import BehaviorDispatcher, CursorTracker

        gid = tmp_store.graph_create("mixed-events")
        _emit_events(
            tmp_store,
            gid,
            [
                {"type": "user.message", "payload": {"text": "hello"}},
                {"type": "file.modified", "payload": {"path": "/tmp/x"}},
                {"type": "tool.error", "payload": {"msg": "boom"}},
                {"type": "file.modified", "payload": {"path": "/tmp/y"}},
            ],
        )

        with tempfile.TemporaryDirectory() as td:
            ct = CursorTracker(cursor_dir=td)
            dispatcher = BehaviorDispatcher(store=tmp_store, cursors=ct)

            results = dispatcher.poll(
                graph_id=gid,
                subscriber_id="file-watcher",
                patterns=[{"type": "file.modified"}],
            )
            assert len(results) == 2
            assert results[0]["payload"]["path"] == "/tmp/x"
            assert results[1]["payload"]["path"] == "/tmp/y"

    def test_poll_advances_cursor_and_skips_seen_events(self, tmp_store):
        """After polling, cursor advances; next poll skips already-seen events."""
        from esg_behaviors import BehaviorDispatcher, CursorTracker

        gid = tmp_store.graph_create("incremental")
        _emit_events(
            tmp_store,
            gid,
            [
                {"type": "file.modified", "payload": {"path": "/tmp/a"}},
                {"type": "file.modified", "payload": {"path": "/tmp/b"}},
            ],
        )

        with tempfile.TemporaryDirectory() as td:
            ct = CursorTracker(cursor_dir=td)
            dispatcher = BehaviorDispatcher(store=tmp_store, cursors=ct)

            # First poll — both events
            results1 = dispatcher.poll(
                graph_id=gid,
                subscriber_id="watcher",
                patterns=[{"type": "file.modified"}],
            )
            assert len(results1) == 2

            # Second poll — cursor advanced, no new events
            results2 = dispatcher.poll(
                graph_id=gid,
                subscriber_id="watcher",
                patterns=[{"type": "file.modified"}],
            )
            assert len(results2) == 0

            # Emit new event, poll again — only the new one
            _emit_events(
                tmp_store,
                gid,
                [{"type": "file.modified", "payload": {"path": "/tmp/c"}}],
            )
            results3 = dispatcher.poll(
                graph_id=gid,
                subscriber_id="watcher",
                patterns=[{"type": "file.modified"}],
            )
            assert len(results3) == 1
            assert results3[0]["payload"]["path"] == "/tmp/c"

    def test_poll_multiple_subscribers_independent_cursors(self, tmp_store):
        """Two subscribers watching the same graph have independent cursors."""
        from esg_behaviors import BehaviorDispatcher, CursorTracker

        gid = tmp_store.graph_create("multi-sub")
        _emit_events(
            tmp_store,
            gid,
            [
                {"type": "file.modified", "payload": {"path": "/tmp/x"}},
                {"type": "tool.error", "payload": {"msg": "fail"}},
                {"type": "file.modified", "payload": {"path": "/tmp/y"}},
            ],
        )

        with tempfile.TemporaryDirectory() as td:
            ct = CursorTracker(cursor_dir=td)
            dispatcher = BehaviorDispatcher(store=tmp_store, cursors=ct)

            # File watcher sees 2 file.modified events
            file_results = dispatcher.poll(
                graph_id=gid,
                subscriber_id="file-watcher",
                patterns=[{"type": "file.modified"}],
            )
            assert len(file_results) == 2

            # Error watcher sees 1 tool.error event
            error_results = dispatcher.poll(
                graph_id=gid,
                subscriber_id="error-watcher",
                patterns=[{"type": "tool.error"}],
            )
            assert len(error_results) == 1
            assert error_results[0]["payload"]["msg"] == "fail"


# ── Example behaviors ──────────────────────────────────────────────────


class TestFileChangedValidator:
    """file-changed-validator: on file.modified, run project tests."""

    def test_handler_called_for_file_modified_events(self, tmp_store):
        """When a file.modified event is dispatched, the handler is invoked."""
        from esg_behaviors import BehaviorDispatcher, CursorTracker

        gid = tmp_store.graph_create("file-changes")
        _emit_events(
            tmp_store,
            gid,
            [
                {"type": "user.message", "payload": {"text": "ignore me"}},
                {"type": "file.modified", "payload": {"path": "/project/src/main.py"}},
            ],
        )

        handled_events = []

        def run_tests(event):
            """Simulated test runner — records the event as 'handled'."""
            handled_events.append({"path": event["payload"]["path"], "tests_ran": True})

        with tempfile.TemporaryDirectory() as td:
            ct = CursorTracker(cursor_dir=td)
            dispatcher = BehaviorDispatcher(store=tmp_store, cursors=ct)

            dispatcher.poll_and_dispatch(
                graph_id=gid,
                subscriber_id="file-validator",
                patterns=[{"type": "file.modified"}],
                handler=run_tests,
            )

        assert len(handled_events) == 1
        assert handled_events[0]["path"] == "/project/src/main.py"
        assert handled_events[0]["tests_ran"] is True

    def test_no_events_no_handler_calls(self, tmp_store):
        """Empty graph means no handler invocations."""
        from esg_behaviors import BehaviorDispatcher, CursorTracker

        gid = tmp_store.graph_create("empty")
        handled = []

        def handler(event):
            handled.append(event)

        with tempfile.TemporaryDirectory() as td:
            ct = CursorTracker(cursor_dir=td)
            dispatcher = BehaviorDispatcher(store=tmp_store, cursors=ct)

            dispatcher.poll_and_dispatch(
                graph_id=gid,
                subscriber_id="validator",
                patterns=[{"type": "file.modified"}],
                handler=handler,
            )

        assert handled == []


class TestModelResponseAuditor:
    """model-response-auditor: on llm.response, check for PII leakage."""

    def test_flags_response_containing_email_patterns(self):
        """Responses containing email-like patterns are flagged."""
        from behaviors.model_response_auditor import audit_response

        event = {
            "id": "e1",
            "type": "llm.response",
            "payload": {
                "model": "claude",
                "content": "Contact user@example.com for support.",
            },
        }
        result = audit_response(event)
        assert result["flagged"] is True
        assert "PII" in result["reason"]

    def test_does_not_flag_clean_response(self):
        """Clean responses with no PII patterns are not flagged."""
        from behaviors.model_response_auditor import audit_response

        event = {
            "id": "e1",
            "type": "llm.response",
            "payload": {
                "model": "claude",
                "content": "The weather today is sunny with a high of 72F.",
            },
        }
        result = audit_response(event)
        assert result["flagged"] is False


class TestErrorEscalator:
    """error-escalator: on tool.error, capture alert data."""

    def test_extracts_alert_from_tool_error_event(self):
        """A tool.error event yields an alert with tool name and error message."""
        from behaviors.error_escalator import create_alert

        event = {
            "id": "e1",
            "type": "tool.error",
            "payload": {
                "tool": "terminal",
                "error": "command not found: frobnicate",
                "exit_code": 127,
            },
        }
        alert = create_alert(event)
        assert alert["severity"] == "high"
        assert alert["tool"] == "terminal"
        assert "frobnicate" in alert["message"]

    def test_unknown_tool_errors_get_default_severity(self):
        """Tool errors without explicit classification get medium severity."""
        from behaviors.error_escalator import create_alert

        event = {
            "id": "e1",
            "type": "tool.error",
            "payload": {
                "tool": "unknown_tool",
                "error": "something went wrong",
            },
        }
        alert = create_alert(event)
        assert alert["severity"] == "medium"


# ── Cron template ──────────────────────────────────────────────────────


class TestCronTemplate:
    """Behavior cron template produces valid Hermes cronjob specifications."""

    def test_template_produces_valid_cron_spec(self):
        """The template function returns a dict suitable for cronjob action='create'."""
        from esg_behaviors import make_cron_spec

        spec = make_cron_spec(
            name="file-validator",
            graph_name="my-session",
            subscriber_id="file-validator",
            pattern_types=["file.modified"],
            schedule="every 30s",
            handler_module="behaviors.file_changed_validator",
        )

        assert spec["name"] == "file-validator"
        assert spec["schedule"] == "every 30s"
        assert "my-session" in spec["prompt"]
        assert "file.modified" in spec["prompt"]
        assert "file_changed_validator" in spec["prompt"]