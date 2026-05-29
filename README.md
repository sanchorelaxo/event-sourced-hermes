# Event-Sourced Hermes

Event-sourced fork/diff/replay/audit/coordination for Hermes Agent — all additive, zero core code changes.

Every Hermes session becomes an append-only event log. Fork at any decision point, diff branches, replay from the log, audit every turn, and build reactive multi-agent workflows via cron.

```
   SKILLS: fork-diff, replay, audit, coordination, model-comparison
   TOOL:   esg_log — CLI bridge from Hermes turns to event log
   PLUGIN: esg_session — auto-log every turn lifecycle event
   MCP:    esg_server — FastMCP server wrapping the ESG store
   CRON:   behaviors/* — reactive subscribers to event patterns
```

## Architecture

```
┌─────────────────────────────────────────────────┐
│                   Hermes Agent                   │
│  ┌──────────┐  ┌──────────┐  ┌───────────────┐ │
│  │  Skills  │  │  Plugin  │  │  Cron (behav) │ │
│  │ fork-diff│  │ esg_     │  │ error_escala- │ │
│  │ replay   │  │ session  │  │ tor, model_   │ │
│  │ audit    │  │ (auto-   │  │ response_     │ │
│  │ coordina-│  │  logger) │  │ auditor, file_│ │
│  │ tion     │  │          │  │ changed_valid │ │
│  └────┬─────┘  └────┬─────┘  └───────┬───────┘ │
│       │             │                │          │
│       ▼             ▼                ▼          │
│  ┌──────────────────────────────────────────┐   │
│  │        ESG MCP Server (FastMCP)           │   │
│  │  graph_create  graph_emit  graph_fork    │   │
│  │  graph_ensure  graph_events  graph_diff  │   │
│  └────────────────────┬─────────────────────┘   │
│                       │                         │
│                       ▼                         │
│  ┌──────────────────────────────────────────┐   │
│  │     esg_store.Store (JSONL append-only)   │   │
│  │         ~/.hermes/esg/graphs/*.jsonl       │   │
│  └──────────────────────────────────────────┘   │
└─────────────────────────────────────────────────┘
```

## Installation

### 1. Clone the repo

```bash
git clone https://github.com/your-org/event-sourced-hermes.git
cd event-sourced-hermes
```

### 2. Run the install script

```bash
./install.sh
```

That's it. The script is idempotent — safe to re-run.

```bash
./install.sh --no-test   # skip the test suite
```

What it does:

| Step | Action |
|------|--------|
| Deps | `pip install fastmcp pytest pyyaml` |
| MCP server | `hermes mcp add esg` pointing at `src/esg_server.py` |
| Plugin | Copies `plugins/esg_session/` to `~/.hermes/plugins/esg_session/` |
| Config | Adds `esg:` block to `~/.hermes/config.yaml` (if missing) |
| Skills | Verifies all six skills are present in `~/.hermes/skills/esg/` |
| Tests | Runs the full suite (74 tests) |

After install, **restart Hermes Agent** to pick up the plugin. Auto-logging is enabled by default — every turn is recorded to `data/` as JSONL.

### Manual install (if you prefer)

See `install.sh` for the exact commands. A quick summary:

- **Deps:** `pip install fastmcp` (MCP server only; the store has zero deps)
- **MCP:** `hermes mcp add esg --command "python3 $(pwd)/src/esg_server.py"`
- **Plugin:** `cp -r plugins/esg_session ~/.hermes/plugins/esg_session/`
- **Config:** add `esg: {enabled: true, graph_name: "default"}` to `~/.hermes/config.yaml`
- **Tests:** `python -m pytest tests/ -v`

## How It Works

### The Event Store (`src/esg_store.py`)

The foundation. A zero-dependency, JSONL-backed append-only event store. One file per graph.

```python
from esg_store import Store

store = Store(data_dir="~/esg-data")

# Create a named graph
gid = store.graph_create("my-session")
# → "a3f2b1c0"

# Append events (append-only, never modifies)
store.graph_emit(gid, "turn.user", {"content": "fix the auth bug"})
store.graph_emit(gid, "turn.assistant", {"content": "done", "model": "deepseek-v4"})

# Read all events (internal events filtered by default)
events = store.graph_events(gid)
# → [{"id": "...", "type": "turn.user", "payload": {"content": "fix..."}}, ...]

# Fork at event index 2 — copies events 0..2 into a new graph
fork_id = store.graph_fork(gid, at_event_idx=2, name="alternative-approach")

# Diff two branches
diff = store.graph_diff(gid, fork_id)
# → {"common_prefix_len": 3, "diverged_at": 3, "a_only": [...], "b_only": [...]}
```

### The MCP Server (`src/esg_server.py`)

A FastMCP server that exposes the Store as Hermes tools. Once registered with `hermes mcp add esg`, all six tools are available:

```
mcp_esg_graph_create(name="my-session")
mcp_esg_graph_ensure(name="my-session")
mcp_esg_graph_emit(graph_id="...", event_type="turn.user", payload_json='{"content":"hello"}')
mcp_esg_graph_events(graph_id="...", skip_internal=True)
mcp_esg_graph_fork(graph_id="...", at_event_idx=5, name="fork-name")
mcp_esg_graph_diff(graph_id_a="...", graph_id_b="...")
```

### The CLI Tool (`tools/esg_log.py`)

A standalone bridge for manual or scripted logging. Two subcommands:

```bash
# Ensure a graph exists (idempotent)
python3 tools/esg_log.py ensure-graph my-session
# → abc12345

# Log a turn event
python3 tools/esg_log.py log abc12345 user --content "what is the weather?"
python3 tools/esg_log.py log abc12345 assistant --content "sunny, 22C" \
    --model deepseek-v4 --tools web_search --session sess-1
python3 tools/esg_log.py log abc12345 tool --content '{"result":"ok"}' --tools web_search
```

### The Plugin (`plugins/esg_session/`)

Auto-logs every turn automatically. No manual tool calls needed — just install and enable.

Hooks registered:
- `on_session_start` — ensures the graph exists
- `pre_llm_call` — logs `turn.user` with the user's message
- `post_llm_call` — logs `turn.assistant` with response + model
- `post_tool_call` — logs `turn.tool` with tool name + duration
- `on_session_end` — logs `session.ended` with completion status

Config in `~/.hermes/config.yaml`:
```yaml
esg:
  enabled: true        # toggle on/off
  graph_name: "default"  # named graph to log into
```

### Behaviors (`behaviors/` + `src/esg_behaviors.py`)

Reactive subscribers that poll the event store on a cron schedule and fire when matching events appear. Uses cursor tracking so each subscriber only processes new events.

**BehaviorDispatcher** (`src/esg_behaviors.py`):
- `match_event(event, pattern)` — filter by event type + payload keys
- `CursorTracker` — persist last-seen event index per subscriber
- `BehaviorDispatcher.poll(graph_id, subscriber_id, patterns)` — get only new matching events
- `make_cron_spec(...)` — produce Hermes cronjob specs for behavior scripts

**Built-in behaviors:**

| Behavior | Trigger | Action |
|----------|---------|--------|
| `error_escalator` | `tool.error` | Classifies severity (high/medium/low), creates structured alert |
| `model_response_auditor` | `llm.response` | Scans for PII (email, credit card, SSN, phone) |
| `file_changed_validator` | `file.modified` | Runs `pytest` on the project |

## Usage Examples

### Example 1: Log a session

```bash
# Create graph
GID=$(python3 tools/esg_log.py ensure-graph "debug-auth-$(date +%Y-%m-%d)")

# Log turns
python3 tools/esg_log.py log $GID user --content "auth module broken after deploy"
python3 tools/esg_log.py log $GID assistant --content "checking..." --model deepseek-v4
python3 tools/esg_log.py log $GID tool --content '{"tool":"read_file","path":"auth.py"}' --tools read_file
python3 tools/esg_log.py log $GID assistant --content "bug: missing import on line 42. Fixed." --model deepseek-v4 --tools read_file,patch
```

### Example 2: Fork and explore alternatives

```bash
# During a session, fork at event index 12 (the decision point)
FORK_ID=$(fastmcp call esg graph_fork graph_id=abc12345 at_event_idx=12 name="alt-fix")

# Log alternative approach into the fork
python3 tools/esg_log.py log $FORK_ID assistant --content "alternative: rewrite auth module" --model claude-sonnet-4

# Diff the two branches
fastmcp call esg graph_diff graph_id_a=abc12345 graph_id_b=$FORK_ID
```

### Example 3: A/B test two models

Uses `delegate_task` + the fork/diff substrate. No new code.

```bash
# Fork at turn 5, dispatch two subagents with different models
# Subagent A: continue with deepseek-v4
# Subagent B: continue with claude-sonnet-4
# Then diff the resulting graphs to compare output

fastmcp call esg graph_fork graph_id=$GID at_event_idx=5 name="deepseek-branch"
fastmcp call esg graph_fork graph_id=$GID at_event_idx=5 name="claude-branch"
```

The `esg-model-comparison` skill (at `~/.hermes/skills/esg/model-comparison/SKILL.md`) provides full instructions for running model A/B comparisons via fork + delegate_task.

### Example 4: Set up a reactive behavior

```bash
# Create a cron job that watches for file.modified events and runs tests
cronjob action='create' \
  name='file-change-validator' \
  schedule='every 30s' \
  prompt='Poll esg_store for new file.modified events in the default graph. If found, run pytest.' \
  skills='["esg-coordination"]'
```

### Example 5: Audit a session

```bash
# Read the full event log
fastmcp call esg graph_events graph_id=$GID skip_internal=false

# Trace every decision point in the session
fastmcp call esg graph_events graph_id=$GID skip_internal=true | \
  jq '.[] | select(.type == "turn.assistant") | .payload.content'

# Calculate tool usage per turn
fastmcp call esg graph_events graph_id=$GID | \
  jq '[.[] | select(.type == "turn.tool")] | length'
```

## Project Structure

```
event-sourced-hermes/
├── README.md                        # This file
├── install.sh                       # One-command setup (deps, MCP, plugin, config, tests)
├── event-sourced-hermes-plan.md     # Full implementation plan (6 phases)
├── src/
│   ├── esg_store.py                 # JSONL event store (no deps)
│   ├── esg_server.py                # FastMCP server
│   └── esg_behaviors.py             # Reactive behavior dispatcher
├── tools/
│   └── esg_log.py                   # CLI bridge for manual logging
├── plugins/
│   └── esg_session/
│       ├── __init__.py              # Plugin: auto-log lifecycle hooks
│       └── plugin.yaml              # Plugin manifest
├── behaviors/
│   ├── error_escalator.py           # On tool.error → create alert
│   ├── model_response_auditor.py    # On llm.response → scan for PII
│   └── file_changed_validator.py    # On file.modified → run tests
├── tests/
│   ├── test_esg_log.py              # CLI tool tests
│   ├── test_server.py               # MCP server tests (FastMCP)
│   ├── test_plugin.py               # Plugin lifecycle hook tests
│   ├── test_phase4_skills.py        # Skill metadata validation
│   ├── test_phase5_behaviors.py     # Behavior dispatcher tests
│   └── test_phase6_model_comparison.py  # Model A/B fork/diff tests
└── data/
    └── *.jsonl                      # Event log files (gitignored)
```

## Reference: activegraph

The architecture originally targeted [activegraph](https://github.com/datashaman/activegraph) (a Python library for event-sourced graph processing) as the underlying MCP server substrate. The plan called for a separate `activegraph-server` project (at `~/Documents/git/activegraph-server/`) wrapping activegraph as a FastMCP server.

In the current implementation, the event store is self-contained (`esg_store.Store`) and the MCP server (`esg_server.py`) wraps it directly — no external activegraph dependency. This keeps the dependency footprint minimal (just `fastmcp` for the server, zero deps for everything else). The JSONL format and fork/diff operations are fully compatible with activegraph's event model should you choose to bring it in later.

If you want to use activegraph as the backing store:

1. Clone `activegraph-server` (planned, not yet created) from the plan at [event-sourced-hermes-plan.md](event-sourced-hermes-plan.md#phase-1-activegraph-mcp-server-foundation)
2. Replace `esg_store.Store` with activegraph's `Graph` in `esg_server.py`
3. All skills, behaviors, and the plugin interface remain unchanged — they talk to the MCP server, not the store directly

## Design Principles

- **No core code changes.** Everything (skills, tools, plugins, MCP, cron) is additive. Hermes core is untouched.
- **Hybrid model.** The event log is the durable substrate. The LLM loop is one behavior among many.
- **Decoupled layers.** Skills work with or without the plugin. Behaviors work with or without the MCP server. Each layer can be adopted independently.
- **Append-only.** Events are never deleted or modified. Every decision is traceable, every fork preserves the parent.
- **Cursor-based dispatch.** Behaviors track their own read position per graph — no central broker, no polling overhead for already-processed events.
- **Zero deps for core.** `esg_store.py` uses only Python stdlib. You can use the store directly without installing anything.

## Requirements

- Python 3.12+
- fastmcp (for the MCP server only)
- pytest, pyyaml (for tests only)

## License

MIT
