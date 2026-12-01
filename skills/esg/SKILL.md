---
name: esg
description: "Event-Sourced Graph — log every turn as immutable events. Enables fork exploration, diff comparison, and replay audit."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [event-sourcing, logging, fork, diff, audit, traceability]
    related_skills: [event-sourced-graphs]
---

# Event-Sourced Graph Logging (esg)

## Overview

Every interaction with Hermes is logged as append-only events in a named graph. This
enables:

- **Fork & explore** — branch at any point to try alternative approaches, then diff
- **Replay & audit** — review exact event history, trace decisions to their origin
- **Immutable log** — append-only JSONL, no event is ever deleted or modified

The `graph_ensure` / `graph_emit` MCP tools provide the core operations; the
`esg_log` CLI script bridges Hermes turn events into graph events.

## When to Use

**At the start of every session:** ensure-graph the session name so the graph exists.

**After every user message:** log a `turn.user` event with the user's message.

**After every assistant response (final reply):** log a `turn.assistant` event with
the response text, model used, and tools consumed.

**After every tool call:** log a `turn.tool` event with the tool name and result.

**When forking exploration:** use the MCP `graph_fork` tool to branch the current
session graph, then log new events into the fork.

**When auditing a session:** use `graph_events` to replay and `graph_diff` to
compare branches.

## Tool Script

The `esg_log.py` script (symlinked in this skill directory) provides two subcommands:

```
python3 ~/.hermes/skills/esg/esg_log.py ensure-graph <name>
python3 ~/.hermes/skills/esg/esg_log.py log <graph_id> <role> [options]
```

### ensure-graph

Creates the graph if it doesn't exist; returns the existing graph_id if it does.
**Idempotent** — safe to call at the start of every turn.

```bash
GRAPH_ID=$(python3 ~/.hermes/skills/esg/esg_log.py ensure-graph $(date +%Y-%m-%d)-session)
# use $GRAPH_ID for all subsequent log calls
```

### log

Appends a turn event to the graph.

```
python3 ~/.hermes/skills/esg/esg_log.py log <graph_id> user --content "message text"
python3 ~/.hermes/skills/esg/esg_log.py log <graph_id> assistant --content "reply" \
    --model deepseek-v4 --tools web_search,terminal --session sess-abc
python3 ~/.hermes/skills/esg/esg_log.py log <graph_id> tool --content '{"result":"ok"}' \
    --tools web_search
```

**Role choices:** `user`, `assistant`, `tool`

**Options:**
- `--content` — message text (default: "")
- `--model` — model name (for assistant turns)
- `--tools` — comma-separated tool names used
- `--session` — session identifier

## Event Types

Events are appended with type prefix `turn.`:

| Type | Payload fields |
|------|---------------|
| `turn.user` | `role`, `content`, `timestamp` |
| `turn.assistant` | `role`, `content`, `timestamp`, `model?`, `tools_used?`, `session_id?` |
| `turn.tool` | `role`, `content`, `timestamp`, `tools_used?`, `session_id?` |

Internal events (prefixed `graph.`) are filtered by default when reading.

## Session Pattern

A typical session log:

```bash
# 1. Ensure graph exists (once per session-concept)
GID=$(python3 ~/.hermes/skills/esg/esg_log.py ensure-graph "bugfix-2026-05-29")

# 2. Log each turn
python3 ~/.hermes/skills/esg/esg_log.py log $GID user --content "fix the auth bug"
python3 ~/.hermes/skills/esg/esg_log.py log $GID assistant --content "analyzing..." --model deepseek-v4
python3 ~/.hermes/skills/esg/esg_log.py log $GID tool --content '{"tool":"file_read","ok":true}' --tools file_read
python3 ~/.hermes/skills/esg/esg_log.py log $GID assistant --content "done: PR #42" --model deepseek-v4 --tools file_read,patch
```

## Forking for Exploration

When you need to try an alternative approach without losing the current path:

```
# Fork the session graph at event index 5
NEW_GID=$(fastmcp call esg graph_fork graph_id=$GID at_event_idx=5 name="alt-approach")
# Now log alternative events into NEW_GID
python3 ~/.hermes/skills/esg/esg_log.py log $NEW_GID assistant --content "alternative fix..."
```

Then diff the two branches:
```
fastmcp call esg graph_diff graph_id_a=$GID graph_id_b=$NEW_GID
```

## Replay / Audit

Read the full session log (excluding internal events):
```
fastmcp call esg graph_events graph_id=$GID skip_internal=true
```

Or include internal events to see the `graph.created` marker:
```
fastmcp call esg graph_events graph_id=$GID skip_internal=false
```

## Data Directory

Events are stored in the project data directory by default. Override with
`ESG_DATA_DIR` environment variable if calling the tool directly (not through
FastMCP, which doesn't propagate env vars).

## Integration

This skill is designed to be used alongside:

- `event-sourced-graphs` — experimental modeling with forks and diffs
- Any debugging workflow — fork to try a fix, diff to see what changed
- Multi-session coordination — each session writes to its own graph, diffs reveal divergence

## References

- `references/fastmcp-env-workaround.md` — why FastMCP `call` doesn't propagate env vars and the test fixture pattern used to work around it
