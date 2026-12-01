---
name: esg-coordination
description: "Coordinate reactive multi-agent workflows via event-sourced graph subscriptions — cron jobs that watch for event patterns and trigger follow-up actions."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [esg, coordination, cron, reactive, multi-agent, pubsub]
    related_skills: [esg, audit]
---

# Coordination

## Overview

Event-sourced graphs enable reactive coordination without polling. Agent A emits an event into the graph; a cron job subscribed to that pattern picks it up and triggers Agent B's workflow.

This replaces:
- Polling loops ("check every 30s if file changed")
- Manual handoffs ("tell me when you're done and I'll start")
- Stale status checks ("is the build done yet?")

With:
- Event-driven dispatch (cron watches for `file.modified` → fires validator)
- Immutable state (the graph IS the coordination state)
- Audit trail (every handoff is a logged event)

## Prerequisites

- ESG store with graphs to watch
- Hermes cron scheduler
- Skills: `esg` (for event logging), optionally `audit` (for monitoring)

## Reactive Cron Jobs

### The Pattern

A cron job that polls a graph for new events and reacts:

```
cronjob action='create' \
  schedule='every 30s' \
  prompt='Check graph {graph_id} for new turn.tool events where tool_name="patch".
           If found since last check, run project tests.
           Log test results as a new event in the same graph.' \
  skills='["esg/coordination"]'
```

### Cron Job Template

```python
def create_event_watcher(
    graph_id: str,
    event_pattern: str,  # e.g. "turn.tool", "turn.assistant"
    match_filter: dict | None = None,
    action: str = "log",
    interval: str = "30s",
):
    """
    Create a cron job that watches for matching events.
    
    Args:
        graph_id: The graph to watch
        event_pattern: Event type prefix to match
        match_filter: Optional payload field filters (e.g. {"tool_name": "patch"})
        action: What to do when matched — "log", "notify", "run_tests", "validate"
        interval: Cron schedule interval
    """
    # Build the cron prompt
    prompt = f"""
    Check graph {graph_id} for new {event_pattern} events.
    """
    if match_filter:
        conditions = [f'payload.{k} == "{v}"' for k, v in match_filter.items()]
        prompt += f"\nOnly react when: {' AND '.join(conditions)}."
    
    prompt += f"""
    Track the last-seen event index (store it as a state file).
    For each new matching event, perform action: {action}.
    Log the action result as a new event in graph {graph_id}.
    """
    
    # This would be a cronjob action='create' call
    print(f"Would create cron job: schedule={interval}")
    print(f"Prompt: {prompt[:200]}...")
    return prompt
```

## Event Pattern Subscription

### Defining Event Patterns

Events in the ESG store follow a type convention:

| Pattern | Meaning | Example Payload |
|---------|---------|----------------|
| `turn.user` | User sent a message | `{"content": "fix the bug"}` |
| `turn.assistant` | Assistant responded | `{"content": "...", "model": "deepseek-v4"}` |
| `turn.tool` | A tool was invoked | `{"tool_name": "patch", "content": "..."}` |
| `session.ended` | Session ended | `{"reason": "user_stop"}` |
| Custom: `file.modified` | A file was changed | `{"path": "/src/auth.py", "by": "patch"}` |
| Custom: `test.completed` | Tests finished | `{"passed": 32, "failed": 0, "duration_ms": 1500}` |

### Subscription Function

```python
def watch_for_events(
    store, graph_id: str,
    event_type: str,
    last_seen_idx: int,
    match_payload: dict | None = None
) -> tuple[list[dict], int]:
    """
    Watch a graph for new events of a specific type.
    Returns (matching_events, new_last_seen_idx).
    """
    all_events = store.graph_events(graph_id, skip_internal=True)
    
    if last_seen_idx >= len(all_events):
        return [], last_seen_idx  # no new events
    
    new_events = all_events[last_seen_idx:]
    matches = []
    
    for e in new_events:
        if e["type"] != event_type:
            continue
        if match_payload:
            payload = e.get("payload", {})
            if not all(payload.get(k) == v for k, v in match_payload.items()):
                continue
        matches.append(e)
    
    return matches, len(all_events)


# Usage in a cron job:
# state_file = "/tmp/esg-watcher-state.json"
# state = json.load(open(state_file)) if exists(state_file) else {"last_idx": 0}
# matches, new_idx = watch_for_events(store, graph_id, "turn.tool", state["last_idx"], {"tool_name": "patch"})
# for match in matches:
#     print(f"Detected patch at {match['payload'].get('path', '?')} — running tests...")
#     # ... run tests, emit test.completed event ...
# json.dump({"last_idx": new_idx}, open(state_file, "w"))
```

## Multi-Agent Workflows

### Workflow: File-Changed Validator

Agent A modifies a file → cron detects `file.modified` → Agent B runs tests:

```python
# Agent A (Hermes session): modifies code
store.graph_emit(graph_id, "file.modified", {
    "path": "src/auth.py",
    "by": "patch",
    "session": "bugfix-session",
})

# Cron job (runs every 30s):
# 1. Check graph for new file.modified events
# 2. For each: run pytest on affected files
# 3. Emit test.completed event with results

# Equivalent cronjob call:
# cronjob action='create' \
#   schedule='every 30s' \
#   prompt='Check graph for new file.modified events. For each, run pytest.
#            Emit test.completed event with pass/fail counts.' \
#   skills='["esg/coordination"]' \
#   workdir='~/Documents/git/event-sourced-hermes'
```

### Workflow: Error Escalator

Tool errors → cron detects `tool.error` → notifies user or raises alert:

```python
# Any agent: tool fails
store.graph_emit(graph_id, "tool.error", {
    "tool_name": "terminal",
    "error": "Connection refused",
    "session": "deploy-session",
    "severity": "high",
})

# Cron job (runs every 15s):
# 1. Check for new tool.error events with severity="high"
# 2. Send notification via send_message or write to alerts file
# 3. Emit error.escalated event
```

### Workflow: Pipeline Orchestration

Sequential stages that trigger each other:

```python
# Stage 1: Lint completes
store.graph_emit(pipeline_graph, "stage.completed", {
    "stage": "lint",
    "passed": True,
})

# Cron detects stage.completed for stage="lint":
# → Kicks off stage 2: type checking
store.graph_emit(pipeline_graph, "stage.started", {"stage": "typecheck"})

# Stage 2 completes: cron detects → kicks off stage 3: tests
# Stage 3 completes: cron detects → kicks off stage 4: deploy
```

### Defining a Pipeline

```python
def define_pipeline(stages: list[str]) -> str:
    """
    Create a pipeline graph with cron jobs for each stage transition.
    Each stage is triggered when the previous stage completes.
    """
    pipeline_id = store.graph_ensure(f"pipeline-{'→'.join(stages)}")
    
    for i, stage in enumerate(stages):
        next_stage = stages[i + 1] if i + 1 < len(stages) else None
        
        if next_stage:
            print(f"Creating watcher: stage.completed({stage}) → starts {next_stage}")
            # This would be a cronjob create:
            # schedule='every 30s'
            # prompt=f'Check graph {pipeline_id} for stage.completed events where stage="{stage}".
            #          When found, start stage "{next_stage}".
            #          Emit stage.started event. When {next_stage} completes, emit stage.completed.'
    
    return pipeline_id


# define_pipeline(["lint", "typecheck", "test", "deploy"])
```

## State Management for Cron Jobs

### Tracking Last-Seen Position

Each cron job must track where it left off to avoid re-processing events:

```python
import json
from pathlib import Path

def load_state(skill_name: str) -> dict:
    """Load watcher state from ~/.hermes/esg/watcher-states/<skill>.json"""
    state_dir = Path.home() / ".hermes" / "esg" / "watcher-states"
    state_dir.mkdir(parents=True, exist_ok=True)
    state_file = state_dir / f"{skill_name}.json"
    if state_file.exists():
        return json.loads(state_file.read_text())
    return {}


def save_state(skill_name: str, state: dict):
    """Save watcher state."""
    state_dir = Path.home() / ".hermes" / "esg" / "watcher-states"
    state_dir.mkdir(parents=True, exist_ok=True)
    state_file = state_dir / f"{skill_name}.json"
    state_file.write_text(json.dumps(state, indent=2))


def get_last_seen(skill_name: str, graph_id: str) -> int:
    """Get the last-seen event index for a specific graph."""
    state = load_state(skill_name)
    return state.get("graphs", {}).get(graph_id, 0)


def set_last_seen(skill_name: str, graph_id: str, index: int):
    """Update the last-seen event index."""
    state = load_state(skill_name)
    state.setdefault("graphs", {})[graph_id] = index
    save_state(skill_name, state)
```

## Integration with Hermes Cron

### Creating a Reactive Cron Job

```python
# Example: File-change validator
cronjob(
    action="create",
    name="file-change-validator",
    schedule="every 30s",
    prompt="""
    Check all active graphs for new file.modified events.
    For each file.modified event found:
      1. Run pytest on the project
      2. Emit a test.completed event in the same graph with pass/fail counts
      3. If tests fail, emit an alert event with severity="high"
    Track last-seen position per graph using state files.
    """,
    skills=["esg/coordination"],
    workdir="~/Documents/git/event-sourced-hermes",
)
```

### Example Behaviors

**File-changed validator:**
```
pattern: file.modified
action: run tests, emit test.completed
goal: automatic CI without polling
```

**Model response auditor:**
```
pattern: turn.assistant
action: scan content for PII patterns, flag if found
goal: prevent accidental data leakage
```

**Error escalator:**
```
pattern: tool.error (severity=high)
action: send notification (send_message) and create escalation event
goal: real-time alerting on critical failures
```

**Session completer:**
```
pattern: session.ended
action: run compliance audit, emit audit.report event
goal: automatic post-session audit trail
```

## Pitfalls

- **Cron drift** — if a cron job takes longer than its interval, it may overlap. Use state tracking to ensure idempotency.
- **Stale state files** — if a watcher state file is deleted, it will re-process all historical events. Backup state files or use graph internal markers.
- **State file naming conflicts** — use unique names: `{skill_name}_{graph_id[:8]}.json`
- **Infinite reaction loops** — if action A emits an event that triggers action B, which emits an event that triggers A, you get a loop. Use event type namespaces (e.g., `ci.test.completed` vs `test.completed`) and have watchers only match specific prefixes.
- **Missing events** — if the cron interval is too long, events may be skipped if multiple arrive between polls. The watcher captures all new events since `last_seen_idx`, so no events are missed.

## References

- `esg` skill — core logging and event emission
- `audit` skill — monitoring and analyzing reactive workflows
- `fork-diff` skill — forking coordination pipelines for experimentation
- Hermes cron scheduler — `cronjob action='create'` for registering watchers
