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
        if os.path.exists(path):
            raise ValueError(f"Graph '{name}' already exists")
        with open(path, "w") as f:
            json.dump({"event": "graph.created", "name": name, "graph_id": gid}, f)
            f.write("\n")
        self._names[name] = gid
        return gid

    def graph_exists(self, gid: str) -> bool:
        """Check whether a graph exists."""
        return os.path.exists(os.path.join(self.data_dir, f"{gid}.jsonl"))
