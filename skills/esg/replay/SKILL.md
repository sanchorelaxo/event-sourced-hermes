---
name: esg-replay
description: "Replay event-sourced session graphs — deterministic replay for tool behaviors, LLM replay with response caching, and crash recovery from last known-good event."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [esg, replay, recovery, determinism, caching]
    related_skills: [esg, fork-diff, audit]
---

# Replay

## Overview

Every Hermes session logged through the ESG store is replayable. Replay reconstructs the exact sequence of events from the append-only log, enabling:

- **Deterministic replay** — for behaviors that are pure functions of their input (tools, scripts)
- **LLM replay with caching** — re-execute LLM calls only when inputs differ; serve cached responses for identical prompts
- **Crash recovery** — resume a session from the last known-good event, skipping the corrupted/broken turn

## Prerequisites

The ESG store must be accessible and contain a session graph to replay.

```python
from esg_store import Store
store = Store(data_dir="data")
```

## Replaying a Session

### Reading the Event Log

```python
# Get all non-internal events from a session graph
events = store.graph_events(graph_id="<graph-id>", skip_internal=True)

for event in events:
    print(f"[{event['id']}] {event['type']}: {event['payload'].get('content', '')[:80]}")
```

### Full Session Reconstruction

Each event carries its type and payload. Reconstruct the session as a chronological narrative:

```python
def reconstruct_session(graph_id: str) -> list[dict]:
    """Return a structured timeline of a session."""
    events = store.graph_events(graph_id)
    timeline = []
    for e in events:
        t = e["type"]
        p = e["payload"]
        if t == "turn.user":
            timeline.append({"role": "user", "content": p.get("content", "")})
        elif t == "turn.assistant":
            timeline.append({
                "role": "assistant",
                "content": p.get("content", ""),
                "model": p.get("model", "unknown"),
                "tools_used": p.get("tools_used", []),
            })
        elif t == "turn.tool":
            timeline.append({
                "role": "tool",
                "tool": p.get("tool_name", "unknown"),
                "result": p.get("content", ""),
                "duration_ms": p.get("duration_ms", 0),
            })
        elif t == "session.ended":
            timeline.append({"role": "system", "action": "session_ended"})
    return timeline

timeline = reconstruct_session("abc123")
for step in timeline:
    print(f"{step['role']:>10}: {str(step.get('content', step.get('action', '')))[:100]}")
```

## Deterministic Replay

### What Can Be Deterministic

Behaviors that are pure functions of their inputs can be replayed exactly:

- **Tool calls** — given the same arguments, a tool returns the same result (e.g., `read_file`)
- **Script execution** — deterministic scripts produce identical output
- **Graph operations** — fork, diff are deterministic given the same event log

### What Cannot Be Deterministic

- **LLM calls** — models are non-deterministic by nature (temperature, sampling)
- **Web searches** — results change over time
- **Time-dependent operations** — timestamps, `datetime.now()`

### Detecting Determinism

Replay a sequence and compare:

```python
def is_deterministic(graph_id: str, replay_fn, *args) -> bool:
    """Check if replay produces the same output."""
    events = store.graph_events(graph_id)
    
    # Reconstruct the exact inputs from events
    inputs = []
    for e in events:
        if e["type"] != "graph.created":
            inputs.append(e["payload"])
    
    # Run the function with those inputs
    result1 = replay_fn(inputs, *args)
    result2 = replay_fn(inputs, *args)
    
    return result1 == result2  # True if deterministic
```

## Crash Recovery

### The Problem

Hermes crashes mid-session. The event log has events up to turn N-1 but turn N was partially written (or not at all). How do you resume?

### Recovery Strategy

1. Read all events from the graph
2. Identify the last complete turn (user + assistant + tools all present)
3. Resume from the next user message (or prompt the user to repeat their last message)

```python
def find_last_complete_turn(graph_id: str) -> tuple[int, dict | None]:
    """
    Find the last complete turn in a session graph.
    A complete turn has: user message + (optional tool calls) + assistant response.
    Returns (event_index, last_user_event) or (-1, None) if no complete turn found.
    """
    events = store.graph_events(graph_id, skip_internal=True)
    last_user = None
    last_user_idx = -1
    has_response_after = False

    for i, e in enumerate(events):
        if e["type"] == "turn.user":
            last_user = e
            last_user_idx = i
            has_response_after = False
        elif e["type"] in ("turn.assistant", "turn.tool"):
            has_response_after = True

    # A complete turn requires the user message AND something after it
    if last_user is not None and has_response_after:
        return last_user_idx, last_user
    return -1, None


idx, last_event = find_last_complete_turn("session-abc")
if idx >= 0:
    print(f"Last complete turn at event {idx}: {last_event['payload']['content'][:80]}")
    print(f"Resume from event {idx + 1}")
else:
    print("No complete turns found — session may be empty or corrupted at first turn")
```

### Recovery Workflow

```python
def recover_session(graph_id: str, user_prompt: str | None = None):
    """Resume a session from the last known-good state."""
    idx, last_event = find_last_complete_turn(graph_id)
    
    if idx < 0:
        # No complete turns — ask the user to restart
        print(f"Session {graph_id} has no complete turns. Please restart the session.")
        return
    
    # Replay the session up to the last complete turn to re-establish context
    events = store.graph_events(graph_id, skip_internal=True)[:idx+1]
    print(f"Replaying {len(events)} events to rebuild context...")
    for e in events:
        print(f"  [{e['type']}] {e['payload'].get('content', '')[:60]}")
    
    # If a new prompt is provided, log it and continue
    if user_prompt:
        store.graph_emit(graph_id, "turn.user", {"content": user_prompt})
        print(f"Logged recovery prompt: {user_prompt[:80]}")
    else:
        print(f"Session ready to resume. Last user message was: {last_event['payload']['content'][:100]}")
```

### Integration with Hermes Resume

Hermes already supports `/rollback` and session resume. The ESG replay complements this:

1. Hermes session resume restores the conversation state
2. ESG replay provides the immutable audit trail of exactly what happened
3. Use `find_last_complete_turn()` to detect corrupted/incomplete turns
4. Fork from the last complete turn to try a different continuation

## Replay with LLM Response Caching

### Why Cache LLM Responses

When replaying a session for audit or A/B testing, you often replay the same prompts. Cache responses to avoid re-spending tokens and to ensure consistency:

```python
import hashlib
import json

class ResponseCache:
    """Simple cache: prompt hash → response."""
    def __init__(self):
        self._cache: dict[str, str] = {}

    def key(self, prompt: str, model: str) -> str:
        return hashlib.sha256(f"{model}:{prompt}".encode()).hexdigest()[:16]

    def get(self, prompt: str, model: str) -> str | None:
        return self._cache.get(self.key(prompt, model))

    def set(self, prompt: str, model: str, response: str):
        self._cache[self.key(prompt, model)] = response


def replay_with_cache(graph_id: str, llm_fn, cache: ResponseCache | None = None):
    """
    Replay a session, calling the LLM only for uncached prompts.
    llm_fn(prompt, model) → response_text
    """
    if cache is None:
        cache = ResponseCache()

    events = store.graph_events(graph_id, skip_internal=True)
    for e in events:
        if e["type"] != "turn.user":
            continue
        prompt = e["payload"]["content"]
        
        # Find the corresponding assistant response
        # (simplified: assumes next assistant event is the response)
        idx = events.index(e)
        response_event = None
        for future in events[idx+1:]:
            if future["type"] == "turn.assistant":
                response_event = future
                break
        
        if response_event is None:
            continue

        model = response_event["payload"].get("model", "unknown")
        original = response_event["payload"].get("content", "")
        
        cached = cache.get(prompt, model)
        if cached is not None:
            print(f"[CACHE HIT] prompt={prompt[:40]}... model={model}")
            assert cached == original, f"Cache mismatch! Cached response differs from original."
        else:
            print(f"[CACHE MISS] calling LLM for: {prompt[:40]}...")
            response = llm_fn(prompt, model)
            cache.set(prompt, model, response)
```

## Pitfalls

- **Replaying stale events** — if the underlying system state has changed (files modified, packages updated), replay may produce different results even for deterministic functions
- **Incomplete turns** — a crash might leave a `turn.user` event with no corresponding `turn.assistant`. The recovery function handles this.
- **Cache invalidation** — the simple cache hashes prompt + model; it does NOT account for system prompt changes, tool availability, or context window differences
- **Large graphs** — replaying 100+ turn sessions with LLM calls is expensive. Use fork+dry-run to preview before committing to full replay.

## References

- `esg` skill — core logging and event structure
- `fork-diff` skill — forking before replay for safe experimentation
- `audit` skill — analyzing replayed sessions for compliance
