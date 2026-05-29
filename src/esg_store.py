"""Event-log store — JSONL-backed persistence with fork/diff/replay."""

import json
import os
import uuid


class Store:
    """Append-only event-log store. One JSONL file per graph."""

    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self._names: dict[str, str] = {}  # name -> graph_id

    def graph_create(self, name: str) -> str:
        """Create a new named graph. Returns graph_id."""
        if name in self._names:
            raise ValueError(f"Graph '{name}' already exists")
        gid = str(uuid.uuid4())[:8]
        path = os.path.join(self.data_dir, f"{gid}.jsonl")
        eid = str(uuid.uuid4())[:8]
        with open(path, "w") as f:
            json.dump({"id": eid, "type": "graph.created", "payload": {"name": name}}, f)
            f.write("\n")
        self._names[name] = gid
        return gid

    def graph_exists(self, gid: str) -> bool:
        """Check whether a graph exists."""
        return os.path.exists(self._path(gid))

    def _path(self, gid: str) -> str:
        return os.path.join(self.data_dir, f"{gid}.jsonl")

    def graph_emit(self, gid: str, event_type: str, payload: dict) -> str:
        """Append an event to a graph. Returns event_id."""
        path = self._path(gid)
        if not os.path.exists(path):
            raise LookupError(f"Graph '{gid}' not found")
        eid = str(uuid.uuid4())[:8]
        event = {"id": eid, "type": event_type, "payload": payload}
        with open(path, "a") as f:
            json.dump(event, f)
            f.write("\n")
        return eid

    def graph_events(self, gid: str, skip_internal: bool = True) -> list[dict]:
        """Read all events from a graph. Skips internal events by default."""
        path = self._path(gid)
        if not os.path.exists(path):
            raise LookupError(f"Graph '{gid}' not found")
        events = []
        INTERNAL = {"graph.created"}
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line:
                    event = json.loads(line)
                    if skip_internal and event.get("type") in INTERNAL:
                        continue
                    events.append(event)
        return events

    def graph_fork(self, gid: str, at_event_idx: int, name: str) -> str:
        """Fork a graph at a given event index. Returns fork graph_id."""
        path = self._path(gid)
        if not os.path.exists(path):
            raise LookupError(f"Graph '{gid}' not found")
        events = []
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line:
                    events.append(json.loads(line))
        fgid = self.graph_create(name)
        fpath = self._path(fgid)
        with open(fpath, "w") as f:
            for i, event in enumerate(events):
                if i <= at_event_idx:
                    json.dump(event, f)
                    f.write("\n")
        return fgid
