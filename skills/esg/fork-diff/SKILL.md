---
name: esg-fork-diff
description: "Fork event-sourced session graphs at decision points, diff alternative branches, and A/B test different models on the same history."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [esg, fork, diff, branching, exploration, experiment]
    related_skills: [esg, replay, audit]
---

# Fork & Diff

## Overview

When you're at a decision point and want to explore two paths without losing either, fork the event-sourced graph. A fork copies all events up to a chosen index into a new graph, then each branch continues independently. Diff compares two branches to pinpoint exactly where they diverged.

This enables:

- **Safe exploration** — try an alternative approach on a fork; the original graph is untouched
- **A/B model comparison** — fork at turn N, replay events 0..N-1 with two different models, diff the divergence
- **Decision archaeology** — trace every fork point in a session's history

## Prerequisites

The ESG store must be accessible. The `esg` skill handles low-level logging. This skill orchestrates fork/diff operations using the Store API.

```python
from esg_store import Store
store = Store(data_dir="data")
```

## Forking at a Decision Point

### When to Fork

Fork when you want to preserve the current path while trying a different one:

- "I don't like where this response is going" — fork from the last good turn
- "What if I'd asked differently?" — fork from the user message, rephrase
- "Let me try a different tool approach" — fork before the tool call

### How to Fork

```python
# Identify the event index where you want to branch
# graph_events returns all non-internal events; count up to the fork point
events = store.graph_events(graph_id="<current>", skip_internal=True)
fork_at_index = len(events) - 1  # fork at the last event, for example

# Create the fork — copies events 0..fork_at_index into a new graph
fork_id = store.graph_fork(
    gid="<current>",
    at_event_idx=fork_at_index,
    name="<descriptive-fork-name>"  # e.g. "alt-approach", "model-B-gpt5"
)

# From now on, emit events to fork_id instead of the original
store.graph_emit(fork_id, "turn.user", {"content": "alternative prompt"})
```

### Fork Naming Convention

- `alt-<approach>` — alternative strategy at same decision point
- `model-<name>` — same history, different model
- `fix-<issue>` — bug fix attempt
- `<date>-<session>-fork<N>` — generic fork

## Diffing Two Branches

### How to Diff

```python
diff = store.graph_diff(gid_a="<graph-a>", gid_b="<graph-b>")
# Returns:
# {
#   "common_prefix_len": 5,      # events 0..4 are identical
#   "diverged_at": 5,             # first divergent index (same as above)
#   "a_only": [...],              # events 5+ unique to branch A
#   "b_only": [...]               # events 5+ unique to branch B
# }
```

### Interpreting the Diff

- `common_prefix_len` is the last shared event index + 1
- Events before this index are identical — the fork point
- `a_only` and `b_only` show what happened AFTER the fork
- A diff where `diverged_at` equals total events in A means B is a superset of A

### Workflow: Fork, Explore, Diff, Decide

```python
# 1. Create the fork
fork_id = store.graph_fork(original, at_event_idx=5, name="explore-alt")

# 2. Work on the fork (emit events to fork_id)
store.graph_emit(fork_id, "turn.user", {"content": "alternative query"})
store.graph_emit(fork_id, "turn.assistant", {"content": "alt response...", "model": "deepseek-v4"})

# 3. Diff to see what changed
diff = store.graph_diff(original, fork_id)

# 4. Decide: keep original, switch to fork, or merge insights
if len(diff["b_only"]) > 0 and all(e["type"] != "tool.error" for e in diff["b_only"]):
    print(f"Fork added {len(diff['b_only'])} new events without errors — consider adopting")
```

## A/B Model Testing

### Strategy: Same History, Two Models

```python
# 1. Both models share history up to fork point
at_idx = 12  # fork after 13 common events (0..12)
fork_a = store.graph_fork(original, at_event_idx=at_idx, name="model-deepseek")
fork_b = store.graph_fork(original, at_event_idx=at_idx, name="model-claude")

# 2. Emit the SAME user prompt to both forks
shared_prompt = "Fix the authentication bug in auth.py"
store.graph_emit(fork_a, "turn.user", {"content": shared_prompt})
store.graph_emit(fork_b, "turn.user", {"content": shared_prompt})

# 3. Continue each fork with different models (this is where Hermes comes in —
#    use delegate_task to run two subagents with different models)
#    delegate_task(goal="Replay fork_a events then respond as deepseek-v4", ...)
#    delegate_task(goal="Replay fork_b events then respond as claude-sonnet-4", ...)

# 4. Diff the results
diff = store.graph_diff(fork_a, fork_b)
print(f"Diverged at event {diff['diverged_at']}")
print(f"Model A produced {len(diff['a_only'])} events, Model B produced {len(diff['b_only'])} events")
```

### Comparing Outputs

For meaningful comparison, extract just the `turn.assistant` events from each branch:

```python
def assistant_responses(graph_id):
    return [e for e in store.graph_events(graph_id) if e["type"] == "turn.assistant"]

responses_a = assistant_responses(fork_a)
responses_b = assistant_responses(fork_b)

# Compare quality metrics: length, tool count, confidence, correctness
for i, (ra, rb) in enumerate(zip(responses_a, responses_b)):
    pa, pb = ra["payload"], rb["payload"]
    model_a = pa.get("model", "unknown")
    model_b = pb.get("model", "unknown")
    tools_a = pa.get("tools_used", [])
    tools_b = pb.get("tools_used", [])
    print(f"Turn {i}: {model_a} used {len(tools_a)} tools vs {model_b} used {len(tools_b)} tools")
```

## Integration with Hermes

### Via the esg skill

The fork/diff operations complement the `esg` skill's logging:

1. `esg` logs every turn as it happens
2. At any point, call `graph_fork` to branch
3. Continue logging to the fork
4. `graph_diff` compares branches

### Via delegate_task for Model A/B

```python
delegate_task(
    tasks=[
        {
            "goal": f"Continue session from fork {fork_a}. Replay events, then respond to final user message as model deepseek-v4.",
            "context": f"Graph ID: {fork_a}. Use esg skill to log each turn. Final user message: '{shared_prompt}'",
            "toolsets": ["terminal", "file", "web"]
        },
        {
            "goal": f"Continue session from fork {fork_b}. Replay events, then respond to final user message as model claude-sonnet-4.",
            "context": f"Graph ID: {fork_b}. Use esg skill to log each turn. Final user message: '{shared_prompt}'",
            "toolsets": ["terminal", "file", "web"]
        }
    ]
)
```

## Pitfalls

- **Fork index off by one** — `graph_fork` copies events at indices `0..at_event_idx` (inclusive). Forking at index 5 copies events 0,1,2,3,4,5 (6 events). Verify with `len(store.graph_events(fork_id))`.
- **Forgetting to emit to fork** — after `graph_fork`, subsequent `graph_emit` calls must target the new fork_id, not the original
- **Fork at index 0** — creates a graph with only the `graph.created` event. Useful for starting fresh with the same name prefix.
- **Diff compares all events including internal** — `graph.created` events differ (different graph names), so `common_prefix_len` may be 0 if forked from different origins. Use `skip_internal=True` in `graph_events` when comparing branches.
- **Forks are independent** — events emitted to a fork do NOT propagate back to the parent. Once forked, branches diverge forever.

## References

- `esg` skill — core logging and graph_ensure/graph_emit operations
- `replay` skill — replaying events from a graph for A/B or recovery
- `audit` skill — analyzing event histories for compliance and traceability
- `coordination` skill — reactive cron jobs triggered by event patterns
