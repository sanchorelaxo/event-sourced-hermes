"""Event-sourced behavior dispatcher — reactive cron job substrate.

Provides:
- match_event / match_any_pattern: filter events by type + payload
- CursorTracker: persist last-seen event index per (graph_id, subscriber_id)
- BehaviorDispatcher: poll store, advance cursors, dispatch to handlers
- make_cron_spec: produce Hermes cronjob specs for behavior scripts
"""

import json
import os


# ── Pattern matching ───────────────────────────────────────────────────


def match_event(event: dict, pattern: dict) -> bool:
    """Check whether a single event matches a pattern.

    Pattern keys:
      - type  (required): event type to match
      - payload.contains (optional): dict of payload key→value pairs
    """
    if event.get("type") != pattern.get("type"):
        return False

    pc = pattern.get("payload.contains")
    if pc:
        payload = event.get("payload", {})
        for key, val in pc.items():
            if payload.get(key) != val:
                return False

    return True


def match_any_pattern(event: dict, patterns: list[dict]) -> bool:
    """Return True if the event matches at least one pattern in the list."""
    return any(match_event(event, p) for p in patterns)


# ── Cursor tracking ────────────────────────────────────────────────────


class CursorTracker:
    """Persist last-seen event index per (graph_id, subscriber_id).

    Backed by a single JSON file in cursor_dir.
    """

    def __init__(self, cursor_dir: str):
        self._path = os.path.join(cursor_dir, "cursors.json")
        os.makedirs(cursor_dir, exist_ok=True)
        if not os.path.exists(self._path):
            with open(self._path, "w") as f:
                json.dump({}, f)

    def _read(self) -> dict:
        with open(self._path) as f:
            return json.load(f)

    def _write(self, data: dict):
        with open(self._path, "w") as f:
            json.dump(data, f, indent=2)

    def _key(self, graph_id: str, subscriber_id: str) -> str:
        return f"{graph_id}::{subscriber_id}"

    def get(self, graph_id: str, subscriber_id: str) -> int:
        """Return the last-seen event index (0-based) or 0 if never seen."""
        data = self._read()
        return data.get(self._key(graph_id, subscriber_id), 0)

    def save(self, graph_id: str, subscriber_id: str, cursor: int):
        """Persist the cursor for this (graph_id, subscriber_id)."""
        data = self._read()
        data[self._key(graph_id, subscriber_id)] = cursor
        self._write(data)


# ── Dispatcher ─────────────────────────────────────────────────────────


class BehaviorDispatcher:
    """Poll an event store and dispatch matching events to handlers."""

    def __init__(self, store, cursors: CursorTracker):
        self.store = store
        self.cursors = cursors

    def poll(
        self,
        graph_id: str,
        subscriber_id: str,
        patterns: list[dict],
    ) -> list[dict]:
        """Read new events since the last cursor, return those matching patterns.

        Side effect: advances the cursor to beyond the last event read.
        """
        all_events = self.store.graph_events(graph_id, skip_internal=True)
        cursor = self.cursors.get(graph_id, subscriber_id)

        new_events = all_events[cursor:]
        matching = [e for e in new_events if match_any_pattern(e, patterns)]

        # Advance cursor past all events we just read
        self.cursors.save(graph_id, subscriber_id, cursor + len(new_events))

        return matching

    def poll_and_dispatch(
        self,
        graph_id: str,
        subscriber_id: str,
        patterns: list[dict],
        handler,
    ) -> int:
        """Poll for matching events and call handler(event) for each.

        Returns the number of events dispatched.
        """
        events = self.poll(graph_id, subscriber_id, patterns)
        for event in events:
            handler(event)
        return len(events)


# ── Cron spec template ─────────────────────────────────────────────────


def make_cron_spec(
    name: str,
    graph_name: str,
    subscriber_id: str,
    pattern_types: list[str],
    schedule: str,
    handler_module: str,
) -> dict:
    """Produce a dict suitable for Hermes cronjob action='create'.

    The generated job runs the behavior dispatcher script as a terminal
    command, polling the ESG store for matching events.
    """
    patterns_json = json.dumps([{"type": t} for t in pattern_types])

    prompt = (
        f"Poll the ESG store graph '{graph_name}' for new events matching "
        f"patterns: {patterns_json}. Use the behavior dispatcher from "
        f"{handler_module} with subscriber_id='{subscriber_id}'. "
        f"For each matching event, invoke the handler."
    )

    return {
        "name": name,
        "schedule": schedule,
        "prompt": prompt,
        "skills": ["esg/coordination"],
    }
