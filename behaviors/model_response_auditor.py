"""model-response-auditor: on llm.response events, check for PII leakage.

Detects email addresses, credit card numbers, SSN patterns, and phone numbers
in LLM response content. Returns a flagged/clean verdict with reasoning.
"""

import re

# ── PII patterns ───────────────────────────────────────────────────────

PII_PATTERNS = [
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b"), "email address"),
    (re.compile(r"\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14}|3[47][0-9]{13})\b"), "credit card number"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "SSN pattern"),
    (re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"), "phone number"),
]


def audit_response(event: dict) -> dict:
    """Check an llm.response event payload for PII patterns.

    Returns {"flagged": bool, "reason": str, "matches": list[str]}.
    """
    content = event.get("payload", {}).get("content", "")
    if not content:
        return {"flagged": False, "reason": "no content", "matches": []}

    matches = []
    for pattern, label in PII_PATTERNS:
        found = pattern.findall(content)
        if found:
            matches.append(f"{label}: {', '.join(found[:3])}")

    if matches:
        return {
            "flagged": True,
            "reason": f"PII detected: {'; '.join(matches)}",
            "matches": matches,
        }

    return {"flagged": False, "reason": "clean", "matches": []}


def handle(event: dict) -> dict:
    """Cron-handler entry point. Returns the audit result."""
    return audit_response(event)
