"""error-escalator: on tool.error events, create paging alerts.

Classifies tool errors by severity and produces structured alert payloads
suitable for escalation (e.g., sent to Telegram/Discord via Hermes cron delivery).
"""

import json

# ── Severity classification ────────────────────────────────────────────

HIGH_SEVERITY_TOOLS = {
    "terminal": True,     # shell errors can indicate system issues
    "delegate_task": True,  # subagent failures affect work output
    "browser_navigate": True,  # network issues
}

MEDIUM_SEVERITY_TOOLS = {
    "web_search": True,
    "web_extract": True,
    "write_file": True,
    "patch": True,
    "read_file": True,
}


def classify_severity(tool_name: str, error_msg: str) -> str:
    """Return 'high', 'medium', or 'low' based on tool and error content."""
    if tool_name in HIGH_SEVERITY_TOOLS:
        return "high"
    if tool_name in MEDIUM_SEVERITY_TOOLS:
        return "medium"
    if "permission denied" in error_msg.lower():
        return "high"
    return "medium"


def create_alert(event: dict) -> dict:
    """Create a structured alert from a tool.error event.

    Returns {"severity": str, "tool": str, "message": str, "event_id": str}.
    """
    payload = event.get("payload", {})
    tool_name = payload.get("tool", "unknown")
    error_msg = payload.get("error", "no error message")
    severity = classify_severity(tool_name, error_msg)

    return {
        "severity": severity,
        "tool": tool_name,
        "message": f"[{tool_name}] {error_msg}",
        "event_id": event.get("id", ""),
    }


def handle(event: dict) -> dict:
    """Cron-handler entry point. Returns the alert dict."""
    return create_alert(event)