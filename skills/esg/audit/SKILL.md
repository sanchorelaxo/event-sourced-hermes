---
name: esg-audit
description: "Audit event-sourced session graphs — compliance review, decision-chain tracing, cost analysis across forked explorations."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [esg, audit, compliance, traceability, cost]
    related_skills: [esg, fork-diff, replay]
---

# Audit

## Overview

Every event in the ESG store is append-only and immutable. This makes the event log a natural audit trail. Use audit skills to:

- **Compliance audit** — prove what happened, when, and by whom
- **Chain of responsibility** — trace a decision through all downstream effects
- **Cost analysis** — sum tokens, tools, and time across sessions and forks

## Prerequisites

```python
from esg_store import Store
store = Store(data_dir="data")
```

## Compliance Audit

### What Compliance Requires

A compliance audit answers:

1. **What happened?** — the sequence of user requests, assistant responses, and tool invocations
2. **When?** — timestamps for every event
3. **Who?** — which model responded, which tools were used
4. **Why?** — the reasoning chain: user asked X → model used tool Y → model responded Z

### Audit Report

Generate a formal audit report from a session graph:

```python
from datetime import datetime

def compliance_audit(graph_id: str) -> dict:
    """
    Generate a compliance audit report for a session graph.
    Returns structured report suitable for export or review.
    """
    events = store.graph_events(graph_id, skip_internal=True)
    
    report = {
        "graph_id": graph_id,
        "generated_at": datetime.now().isoformat(),
        "total_events": len(events),
        "turns": [],
        "tools_used": set(),
        "models_used": set(),
        "timeline": [],
    }
    
    for i, e in enumerate(events):
        p = e["payload"]
        entry = {
            "index": i,
            "event_id": e["id"],
            "type": e["type"],
            "timestamp": p.get("timestamp", "unknown"),
        }
        
        if e["type"] == "turn.user":
            entry["content"] = p.get("content", "")
            report["turns"].append({"user": entry})
        elif e["type"] == "turn.assistant":
            entry["content"] = p.get("content", "")
            entry["model"] = p.get("model", "unknown")
            entry["tools_used"] = p.get("tools_used", [])
            report["models_used"].add(p.get("model", "unknown"))
            if report["turns"]:
                report["turns"][-1]["assistant"] = entry
        elif e["type"] == "turn.tool":
            entry["tool_name"] = p.get("tool_name", "unknown")
            entry["result"] = p.get("content", "")[:200]  # truncated
            entry["duration_ms"] = p.get("duration_ms", 0)
            report["tools_used"].add(p.get("tool_name", "unknown"))
        
        report["timeline"].append(entry)
    
    # Convert sets to lists for JSON serialization
    report["tools_used"] = sorted(report["tools_used"])
    report["models_used"] = sorted(report["models_used"])
    
    return report


# Usage
report = compliance_audit("bugfix-session")
print(f"Session: {report['graph_id']}")
print(f"Turns: {len(report['turns'])}")
print(f"Models: {', '.join(report['models_used'])}")
print(f"Tools: {', '.join(report['tools_used'])}")
for i, turn in enumerate(report["turns"]):
    user_msg = turn.get("user", {}).get("content", "")[:60]
    asst = turn.get("assistant", {})
    model = asst.get("model", "n/a")
    print(f"  Turn {i}: [{model}] {user_msg}...")
```

### Exporting Audit Reports

```python
import json

report = compliance_audit("some-graph")
with open(f"audit-{report['graph_id']}.json", "w") as f:
    json.dump(report, f, indent=2, default=str)
print(f"Audit report written to audit-{report['graph_id']}.json")
```

## Chain of Responsibility

### Tracing Decisions

When a decision leads to a cascade of actions, the audit trail connects them:

```python
def trace_decision_chain(graph_id: str, start_event_index: int) -> list[dict]:
    """
    Trace the chain of events triggered by a decision at start_event_index.
    Follows tool calls, assistant responses, and subsequent user interactions
    that are causally related.
    """
    events = store.graph_events(graph_id, skip_internal=True)
    chain = []
    
    for e in events[start_event_index:]:
        t = e["type"]
        p = e["payload"]
        
        if t == "turn.tool":
            chain.append({
                "step": "tool_invocation",
                "tool": p.get("tool_name", "?"),
                "duration_ms": p.get("duration_ms", 0),
                "preview": str(p.get("content", ""))[:100],
            })
        elif t == "turn.assistant":
            chain.append({
                "step": "assistant_response",
                "model": p.get("model", "?"),
                "tools_used": p.get("tools_used", []),
                "preview": (p.get("content", "") or "")[:100],
            })
        elif t == "turn.user" and len(chain) > 0:
            # New user message — this might be a new decision, but include it
            chain.append({
                "step": "user_followup",
                "preview": (p.get("content", "") or "")[:100],
            })
    
    return chain


# Trace from the decision point (e.g., event 3: user asked to fix auth bug)
chain = trace_decision_chain("bugfix-session", 3)
for step in chain:
    print(f"  {step['step']}: {step.get('tool', step.get('model', ''))} — {step['preview']}")
```

### Decision Mapping

Map all decision points in a session — every `turn.user` that causes a different path:

```python
def find_decision_points(graph_id: str) -> list[dict]:
    """
    Identify every user-initiated decision point in a session.
    A decision point is a turn.user event that is followed by tool calls
    or a response that differs from the previous pattern.
    """
    events = store.graph_events(graph_id, skip_internal=True)
    decisions = []
    
    for i, e in enumerate(events):
        if e["type"] != "turn.user":
            continue
        
        # What happens after this user message?
        consequences = []
        for future in events[i+1:]:
            if future["type"] == "turn.user":
                break  # next user message starts a new decision
            if future["type"] == "turn.tool":
                consequences.append(f"tool:{future['payload'].get('tool_name', '?')}")
            elif future["type"] == "turn.assistant":
                consequences.append("assistant_response")
        
        decisions.append({
            "event_index": i,
            "event_id": e["id"],
            "prompt": (e["payload"].get("content", "") or "")[:120],
            "consequence_count": len(consequences),
            "consequences": consequences[:5],  # top 5
        })
    
    return decisions


for d in find_decision_points("bugfix-session"):
    tools = [c for c in d["consequences"] if c.startswith("tool:")]
    print(f"Event {d['event_index']}: '{d['prompt']}' → {len(tools)} tools, {d['consequence_count']} consequences")
```

## Cost Analysis

### Per-Session Cost

Estimate the cost of a session based on tool usage and model calls:

```python
def analyze_session_cost(graph_id: str) -> dict:
    """
    Analyze cost metrics for a session graph.
    Returns tool usage counts, model call counts, and estimated duration.
    """
    events = store.graph_events(graph_id, skip_internal=True)
    
    analysis = {
        "graph_id": graph_id,
        "total_events": len(events),
        "turn_count": {"user": 0, "assistant": 0, "tool": 0},
        "tools": {},
        "models": {},
        "total_tool_duration_ms": 0,
        "avg_tool_duration_ms": 0,
    }
    
    tool_durations = []
    for e in events:
        t = e["type"]
        p = e["payload"]
        
        if t == "turn.user":
            analysis["turn_count"]["user"] += 1
        elif t == "turn.assistant":
            analysis["turn_count"]["assistant"] += 1
            model = p.get("model", "unknown")
            analysis["models"][model] = analysis["models"].get(model, 0) + 1
        elif t == "turn.tool":
            analysis["turn_count"]["tool"] += 1
            tool_name = p.get("tool_name", "unknown")
            analysis["tools"][tool_name] = analysis["tools"].get(tool_name, 0) + 1
            duration = p.get("duration_ms", 0)
            analysis["total_tool_duration_ms"] += duration
            tool_durations.append(duration)
    
    if tool_durations:
        analysis["avg_tool_duration_ms"] = sum(tool_durations) / len(tool_durations)
    
    return analysis


# Single session
cost = analyze_session_cost("bugfix-session")
print(f"Session: {cost['graph_id']}")
print(f"Turns: {cost['turn_count']}")
print(f"Tools: {cost['tools']}")
print(f"Models: {cost['models']}")
print(f"Total tool time: {cost['total_tool_duration_ms']}ms ({cost['total_tool_duration_ms']/1000:.1f}s)")
```

### Cross-Fork Cost Comparison

Compare costs across a session and its forks:

```python
def compare_fork_costs(original_graph: str, forked_graphs: list[str]) -> dict:
    """Compare cost metrics across original session and its forks."""
    results = {}
    for gid in [original_graph] + forked_graphs:
        results[gid] = analyze_session_cost(gid)
    
    # Summary comparison
    print(f"{'Graph':<12} {'Turns':>8} {'Tools':>8} {'Tool ms':>10}")
    print("-" * 45)
    for gid, cost in results.items():
        total_turns = sum(cost["turn_count"].values())
        total_tools = cost["turn_count"]["tool"]
        print(f"{gid:<12} {total_turns:>8} {total_tools:>8} {cost['total_tool_duration_ms']:>10}")
    
    return results


# Compare original + forks
compare_fork_costs("bugfix-session", ["alt-approach", "model-claude"])
```

## Integration with Hermes

### Audit as First-Class Property

The ESG store makes audit a first-class property — every event is recorded by default (via the `esg_session` plugin):

```python
# The plugin logs every turn automatically
# No extra steps needed — audit is always available

# When you need to review:
report = compliance_audit(session_graph_id)
costs = analyze_session_cost(session_graph_id)
decisions = find_decision_points(session_graph_id)

# Export for compliance review:
import json
with open(f"compliance-{session_graph_id}.json", "w") as f:
    json.dump({
        "audit": report,
        "costs": costs,
        "decisions": decisions,
    }, f, indent=2, default=str)
```

### Automated Audit via Cron

Set up a cron job that runs compliance checks on completed sessions:

```python
# cronjob create schedule='0 6 * * *'  # daily at 6am
#   prompt='Audit all sessions from yesterday. Run compliance_audit and cost analysis.
#           Flag: sessions with >50 tools, sessions with errors, sessions missing turns.'
#   skills=['esg/audit']
```

## Pitfalls

- **Timestamps may be missing** — events logged without timestamps show "unknown". Ensure the logging tool/plugin includes timestamps.
- **Incomplete turns corrupt audits** — a `turn.user` without a following response looks like a broken session. Use `find_last_complete_turn()` from the replay skill to detect this.
- **Cost estimates are approximations** — tool duration is wall-clock, not token cost. For accurate token cost, you'd need model-specific token counting.
- **Large audit reports** — 100+ turn sessions generate large reports. Use pagination or summaries for display.

## References

- `esg` skill — core logging and event structure
- `replay` skill — replaying sessions and detecting incomplete turns
- `fork-diff` skill — comparing costs across branches
- `coordination` skill — automating audits via cron
