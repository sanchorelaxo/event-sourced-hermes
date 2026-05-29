"""Event-log store — JSONL-backed persistence with fork/diff/replay."""

import json
import os
import uuid


class Store:
    """Append-only event-log store. One JSONL file per graph."""

    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)
        self._names: dict[str, str] = {}
        self._load_names()

    def _load_names(self):
        """Rebuild name→graph_id index by scanning all JSONL files."""
        for fname in os.listdir(self.data_dir):
            if not fname.endswith(".jsonl"):
                continue
            path = os.path.join(self.data_dir, fname)
            gid = fname[:-6]  # strip .jsonl
            try:
                events = self._read_all(path)
                for event in events:
                    if event.get("type") == "graph.created":
                        name = event.get("payload", {}).get("name")
                        if name:
                            self._names[name] = gid
                        break  # only need first graph.created
            except (json.JSONDecodeError, OSError):
                continue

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

    def graph_ensure(self, name: str) -> str:
        """Return graph_id for name, creating the graph if it doesn't exist."""
        if name in self._names:
            return self._names[name]
        return self.graph_create(name)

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
        INTERNAL = {"graph.created"}
        return [e for e in self._read_all(path)
                if not skip_internal or e.get("type") not in INTERNAL]

    def graph_fork(self, gid: str, at_event_idx: int, name: str) -> str:
        """Fork a graph at a given event index. Returns fork graph_id."""
        path = self._path(gid)
        if not os.path.exists(path):
            raise LookupError(f"Graph '{gid}' not found")
        events = self._read_all(path)
        fgid = self.graph_create(name)
        fpath = self._path(fgid)
        with open(fpath, "w") as f:
            for i, event in enumerate(events):
                if i <= at_event_idx:
                    json.dump(event, f)
                    f.write("\n")
        return fgid

    def graph_diff(self, gid_a: str, gid_b: str) -> dict:
        """Compare two graphs. Returns common prefix and per-branch divergences."""
        path_a, path_b = self._path(gid_a), self._path(gid_b)
        for p, g in [(path_a, gid_a), (path_b, gid_b)]:
            if not os.path.exists(p):
                raise LookupError(f"Graph '{g}' not found")
        events_a = self._read_all(path_a)
        events_b = self._read_all(path_b)
        common = 0
        for ea, eb in zip(events_a, events_b):
            if json.dumps(ea, sort_keys=True) == json.dumps(eb, sort_keys=True):
                common += 1
            else:
                break
        return {
            "common_prefix_len": common,
            "diverged_at": common,
            "a_only": events_a[common:],
            "b_only": events_b[common:],
        }

    def _read_all(self, path: str) -> list[dict]:
        events = []
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line:
                    events.append(json.loads(line))
        return events
