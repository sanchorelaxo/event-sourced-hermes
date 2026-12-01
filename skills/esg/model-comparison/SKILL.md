---
name: esg-model-comparison
description: "A/B test two LLM models against the identical session prefix using fork/diff/delegate_task."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [esg, model-comparison, ab-testing, fork, delegate_task]
    related_skills: [esg-fork-diff, esg-replay, esg-audit, esg-coordination]
---

# ESG Model Comparison

Compare two LLM models by forking a session at a turn boundary, replaying the
prefix through both models simultaneously via `delegate_task`, and diffing the
resulting event graphs.

This is the "Model A/B harness" — it lets you ask: "Would model X have done
better than model Y at turn 12?"

## Prerequisites

- Event-sourced session already logged to a graph (via `esg_session` plugin or
  manual `esg_log` tool).
- Hermes `delegate_task` available (included in Nous subscription and local).

## Model A/B Harness

### Step 1 — Identify the fork point

Pick the turn index where you want the models to diverge.  Use the Store to
inspect events:

```python
from esg_store import Store

store = Store()
gid = store.graph_ensure("my-session")
events = store.graph_events(gid, skip_internal=True)
# Print each turn index and type
for i, ev in enumerate(events):
    print(i, ev["type"])
```

Decide on a turn boundary — e.g., fork after turn 11 so both models receive
the same 12-turn prefix.

### Step 2 — Fork for model A

```python
from esg_store import Store

store = Store()
parent_gid = store.graph_ensure("my-session")
fork_a = store.graph_fork(parent_gid, at_event_idx=11, name="my-session-model-A")
print(f"Model A fork: {fork_a}")
```

### Step 3 — Fork for model B

```python
fork_b = store.graph_fork(parent_gid, at_event_idx=11, name="my-session-model-B")
print(f"Model B fork: {fork_b}")
```

## Parallel Subagents

Dispatch both models in parallel with `delegate_task`.  The subagent's goal is
to replay the prefix events (rebuilding the conversation state) and then
continue generating from the fork point.

```python
# Hermes will use delegate_task to spawn both simultaneously.
# The subagent for model A:
delegate_task(
    goal="Replay the event prefix and continue the session as model A",
    context="""
You are continuing a forked session. The fork contains events up to turn 11.
Read the events, rebuild the conversation history, then respond to what you
see. Use the model assigned to you — you are MODEL A.

Store path: ~/.hermes/esg/graphs/
Fork graph id: {fork_a}

After you've finished generating, emit a session.completed event into the
fork graph so we can diff later.
""",
    toolsets=["terminal", "file"],
)

# The subagent for model B (same prefix, different model):
delegate_task(
    goal="Replay the event prefix and continue the session as model B",
    context="""
You are continuing a forked session. The fork contains events up to turn 11.
Read the events, rebuild the conversation history, then respond to what you
see. Use the model assigned to you — you are MODEL B.

Store path: ~/.hermes/esg/graphs/
Fork graph id: {fork_b}
""",
    toolsets=["terminal", "file"],
)
```

## Diffing Results

After both subagents complete, compare the two fork graphs:

```python
from esg_store import Store

store = Store()
diff = store.graph_diff(fork_a, fork_b)
print(f"First divergence at event index: {diff['first_divergence']}")
for key in ("a_events", "b_events"):
    if diff.get(key):
        print(f"{key}:")
        for ev in diff[key]:
            print(f"  [{ev['type']}] {ev.get('payload', {})}")
```

The diff tells you:
- Where the models first diverged (the answer "did it matter?")
- What each model said or did differently
- Whether tool calls, reasoning paths, or final answers differed

## Interpreting Results

- **No divergence:** Both models produced identical event sequences — they
  agreed on tool calls, reasoning, and final response.
- **Early divergence:** The models disagreed quickly — one may have taken a
  wrong turn.  Inspect the fork graphs to see who did what.
- **Late divergence:** Both arrived at similar conclusions but with different
  intermediate steps.  Often the case with equivalent-capability models.
- **Tool divergence:** One model called tools the other didn't.  Analyze
  whether the extra tool calls were necessary or wasteful.

## Cost Tracking

Use the `esg-audit` skill to compare token consumption across both forks:

```python
from esg_store import Store

store = Store()
for label, gid in [("Model A", fork_a), ("Model B", fork_b)]:
    events = store.graph_events(gid, skip_internal=True)
    tokens = sum(
        ev["payload"].get("tokens", 0)
        for ev in events
        if ev["type"] in ("turn.assistant",)
    )
    print(f"{label}: {tokens} tokens across {len(events)} events")
```

## Pitfalls

- **Fork index off by one.**  Event indices in the graph are zero-based.  If
  you fork at index N, the fork *copies* events 0..N and the *next* event
  after the fork is index N+1.  Verify with `graph_events()` before dispatching.
- **Subagent timeouts.**  Long completions may need generous timeouts.
  `delegate_task` runs synchronously — set timeouts appropriately.
- **Model assignment.**  Subagents inherit the parent's model unless
  `delegate_task` supports a model override.  Check the current Hermes
  `delegate_task` API for the `model` parameter.
- **Graph names must be unique.**  Fork names must differ from each other and
  from the parent.

## See Also

- [esg-fork-diff](../fork-diff/SKILL.md) — basic fork and diff operations
- [esg-replay](../replay/SKILL.md) — deterministic replay and crash recovery
- [esg-audit](../audit/SKILL.md) — compliance audit and cost analysis
