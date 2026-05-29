# Hermes Event-Sourced Substrate — Implementation Plan

**Goal:** Add event-sourced fork/diff/replay/audit/coordination to Hermes
without modifying any core code. Use skills, tools, MCP servers, plugins, and cron.

**Architecture:** activegraph runs as an MCP server. Hermes tools + skills wrap it.
LLM turns become events. Behaviors (deterministic, LLM, tool-using) subscribe and
react. The LLM loop becomes one behavior among many, not the sole controller.

**Tech Stack:** Python 3.12+, activegraph, FastMCP, SQLite (session DB),
Hermes tools registry + skill system + plugin system + cron scheduler.

---

## Layers (bottom-up)

```
  SKILLS: fork-diff, replay, audit, coordination (instructions for hermes)
  TOOL:  esg_log — bridge hermes turn events into the event log
  PLUGIN: esg_session_hooks — auto-log every turn lifecycle event
  MCP:   activegraph-server — wraps activegraph library, persists logs
  CRON:  behaviors/* — reactive subscriptions to event patterns
```

Each layer is decoupled. Skills can work with or without the plugin.
The MCP server is the durable substrate. Cron provides reactive dispatch.

---

## Capability → Mechanism mapping

| Capability | Primary mechanism | Existing hermes primitive |
|---|---|---|
| Fork at any decision point | skill (fork-diff) + MCP server | /branch already exists, no event log |
| Model comparisons without parallel sessions | delegate_task with different models, same event prefix | delegate_task exists, no shared log |
| Audit as first-class property | MCP server (append-only log) + skill (audit) | session_search, memory exist |
| Multi-agent coordination without polling | cron behaviors subscribing to event patterns | cron, kanban exist |
| Recovery from crashes | replay from event log + LLM response cache | /rollback, session resume exist |

---

## Phase 1: activegraph MCP server (foundation)

### Task 1.1: Scaffold MCP server project

Files:
- Create: `~/Documents/git/activegraph-server/pyproject.toml`
- Create: `~/Documents/git/activegraph-server/src/server.py`

Dependencies: `activegraph`, `fastmcp`, `pydantic`

The server exposes these tools:
```
graph_create(name: str) -> graph_id
graph_emit(graph_id: str, event_type: str, payload: dict) -> event_id
graph_events(graph_id: str, skip_internal: bool = True) -> list[dict]
graph_fork(graph_id: str, at_event_idx: int, name: str) -> forked_graph_id
graph_diff(a: str, b: str) -> dict  # diff two graphs
```

Persistence: JSONL files at `~/.hermes/esg/graphs/<graph_id>.jsonl`.
One event per line, append-only.

### Task 1.2: Add fork/diff/replay operations

The fork operation:
1. Copy events 0..N from parent into a new graph
2. Return new graph_id
3. Subsequent emits append to the fork, not the parent

The diff operation:
1. Compare two graphs event-by-event
2. Return the first diverging index + the divergent events for each

### Task 1.3: Test with the experiment scenario

Run the ticket-triage experiment through the MCP server:
- Create graph, emit events, fork, diff, replay
- Verify identical output to the standalone experiment

### Task 1.4: Register as Hermes MCP server

```bash
hermes mcp add activegraph --command \
  "uv run --directory ~/Documents/git/activegraph-server python src/server.py"
hermes mcp test activegraph
```

---

## Phase 2: Hermes tool (bridge)

### Task 2.1: Create esg_log tool

File: `~/.hermes/skills/esg/esg_log.py` (tool script)
Not a core tool — a script loaded by the skill.

```python
# Called by the esg_session plugin on each hermes turn
# or manually via skill invocation
#
# Logs a turn as: {"role": "user"|"assistant"|"tool",
#                    "content": "...",
#                    "model": "deepseek-v4",
#                    "tools_used": ["web_search", "terminal"],
#                    "timestamp": ...,
#                    "session_id": "..."}
```

Wraps the MCP server's `graph_emit` to append turn events.

### Task 2.2: Skill for manual logging

File: `~/.hermes/skills/esg/SKILL.md` (or install via `hermes skills install`)
Teaches hermes when and how to call the esg_log tool.
Covers: setup, configuration, manual vs automatic logging, viewing the log.

---

## Phase 3: ESB session plugin (auto-logging)

### Task 3.1: Create plugin

File: `~/.hermes/plugins/esg_session/plugin.py` (or project dir)

Hooks into session lifecycle events:
- `on_user_message` — log user input as an event
- `on_assistant_response` — log assistant output + model info
- `on_tool_call` — log tool invocation + result

Config key: `esg.enabled: true/false`, `esg.graph_name: "default"`

The plugin calls the esg_log tool script (or directly hits the MCP server).

Opt-in: users enable via `hermes plugins install esg_session`.

**Decision:** Make it a plugin (not a core tool) so it's fully opt-in
and doesn't touch the core tool registry.

---

## Phase 4: Skills for operations

### Task 4.1: fork-diff skill

File: `~/.hermes/skills/esg/fork-diff/SKILL.md`

Instructions for:
- Forking at a decision point: identify the event index, create fork, replay with alt behaviors
- Diffing two runs: compare event sequences, highlight divergences
- Use case: "I don't like where this session is going, fork from turn 12 with different reasoning"
- Use case: A/B test the same prompt with two different models

### Task 4.2: replay skill

File: `~/.hermes/skills/esg/replay/SKILL.md`

Instructions for:
- Replaying a session from its event log
- Deterministic replay for deterministic behaviors
- LLM replay with response caching
- Crash recovery: resume from last known-good event

### Task 4.3: audit skill

File: `~/.hermes/skills/esg/audit/SKILL.md`

Instructions for:
- Compliance audit: "show me every decision point in session X"
- Chain-of-responsibility: trace a decision through all downstream effects
- Cost analysis: sum tokens/tools across a forked exploration

### Task 4.4: coordination skill

File: `~/.hermes/skills/esg/coordination/SKILL.md`

Instructions for:
- Setting up cron jobs that subscribe to event patterns
- Agent A emits `file.modified`, Agent B's cron fires validation
- Multi-agent workflows without polling

---

## Phase 5: Reactive behaviors via cron

### Task 5.1: Behavior cron template

A cron job that polls the MCP server for new events matching a pattern:
```
cronjob action='create' schedule='every 30s' \
  prompt='Check activegraph for new file.modified events. If found, run validation.' \
  skills='["esg/coordination"]'
```

### Task 5.2: Example behaviors

- `file-changed-validator`: on `file.modified`, run project tests
- `model-response-auditor`: on `llm.response`, check for PII leakage
- `error-escalator`: on `tool.error`, create a paging alert

---

## Phase 6: Model comparison (stretch)

### Task 6.1: Model A/B harness

```python
# Fork the same session at turn T, dispatch two subagents with different models
# delegate_task(goal="Replay events 0..T-1, then continue with model X", context=...)
# delegate_task(goal="Replay events 0..T-1, then continue with model Y", context=...)
# Diff the two resulting graphs
```

This is entirely driven by skills + delegate_task — no new code needed.
The MCP server provides the fork/diff, delegate_task provides parallel execution.

---

## Integration points (no core changes)

| What | Hermes mechanism | Where |
|---|---|---|
| Event log storage | MCP server | `~/Documents/git/activegraph-server/` |
| Bridge to hermes | Tool script | `~/.hermes/skills/esg/esg_log.py` |
| Auto-logging | Plugin | `~/.hermes/plugins/esg_session/` |
| Fork/diff/replay/audit | Skills | `~/.hermes/skills/esg/*/` |
| Reactive behaviors | Cron jobs | `cronjob action='create'` |
| Model A/B | delegate_task + skill | no code needed |

The hybrid model: the event log is the durable substrate (MCP server).
The LLM loop is a behavior (plugin auto-logs turns as they happen).
Skills teach hermes how to use fork/diff/replay/audit/coordination.
Cron provides reactive dispatch. All of this is additive — core code untouched.
