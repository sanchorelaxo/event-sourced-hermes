#!/usr/bin/env python3
"""esg_log — bridge Hermes turn events into the event-sourced graph log.

Usage:
    esg_log ensure-graph <name>         → print graph_id (create if not exists)
    esg_log log <graph_id> <role> ...   → append a turn event

Examples:
    esg_log ensure-graph default-session
    esg_log log abc12345 user --content "what is the weather?"
    esg_log log abc12345 assistant --content "sunny, 22C" \\
        --model deepseek-v4 --tools web_search,terminal --session sess-1
    esg_log log abc12345 tool --content '{"result":"done"}' --tools web_search
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# Source directory for Store import
SRC = Path(os.environ.get(
    "ESG_SRC",
    Path(__file__).resolve().parent.parent / "src",
))
sys.path.insert(0, str(SRC))

from esg_store import Store

DATA_DIR = os.environ.get(
    "ESG_DATA_DIR",
    str(Path(__file__).resolve().parent.parent / "data"),
)


def main():
    parser = argparse.ArgumentParser(description="Bridge Hermes turns into ESG events")
    sub = parser.add_subparsers(dest="command", required=True)

    # ensure-graph <name>
    eg = sub.add_parser("ensure-graph", help="Get or create a named graph")
    eg.add_argument("name", help="Graph name")

    # log <graph_id> <role> [options]
    lg = sub.add_parser("log", help="Log a turn event")
    lg.add_argument("graph_id", help="Graph to log into")
    lg.add_argument("role", choices=["user", "assistant", "tool"])
    lg.add_argument("--content", default="", help="Message content text")
    lg.add_argument("--model", help="Model name (for assistant turns)")
    lg.add_argument("--tools", help="Comma-separated tool names")
    lg.add_argument("--session", help="Session identifier")

    args = parser.parse_args()
    store = Store(data_dir=DATA_DIR)

    if args.command == "ensure-graph":
        gid = store.graph_ensure(args.name)
        print(gid)

    elif args.command == "log":
        payload = {
            "role": args.role,
            "content": args.content,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        if args.model:
            payload["model"] = args.model
        if args.tools:
            payload["tools_used"] = [t.strip() for t in args.tools.split(",")]
        if args.session:
            payload["session_id"] = args.session

        eid = store.graph_emit(args.graph_id, f"turn.{args.role}", payload)
        print(eid)


if __name__ == "__main__":
    main()
