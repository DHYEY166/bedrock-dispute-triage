"""Output schema for one triage decision, and a small validator."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional, Sequence

DECISIONS = ["auto_credit", "request_info", "escalate_fraud", "deny_with_reason", "human_review"]

# The same schema as JSON Schema, for documentation and for tools that accept one.
JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": DECISIONS},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "policy_clause": {"type": "string", "pattern": "^[A-Za-z0-9_.-]{1,20}$"},
        "reason": {"type": "string", "minLength": 1},
        "missing_info": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["decision", "confidence", "policy_clause", "reason", "missing_info"],
}

_CLAUSE = re.compile(r"^[A-Za-z0-9_.-]{1,20}$")


class SchemaError(ValueError):
    """The model reply is not a valid decision."""


def validate_decision(obj: Any, decisions: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """Check a parsed reply. Return a clean dict or raise SchemaError.

    decisions is the list of allowed values. It defaults to the five dispute decisions.
    """
    allowed = list(decisions) if decisions else DECISIONS
    if not isinstance(obj, dict):
        raise SchemaError("reply must be a JSON object")

    decision = obj.get("decision")
    if decision not in allowed:
        raise SchemaError(f"decision must be one of {allowed}, got {decision!r}")

    confidence = obj.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise SchemaError("confidence must be a number from 0 to 1")
    if not 0 <= confidence <= 1:
        raise SchemaError(f"confidence must be from 0 to 1, got {confidence}")

    clause = obj.get("policy_clause")
    if not isinstance(clause, str) or not _CLAUSE.match(clause):
        raise SchemaError(f'policy_clause must be a short id such as "P2", got {clause!r}')

    reason = obj.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise SchemaError("reason must be a non-empty string")

    missing = obj.get("missing_info")
    if not isinstance(missing, list) or not all(isinstance(x, str) for x in missing):
        raise SchemaError("missing_info must be a list of strings")

    return {
        "decision": decision,
        "confidence": float(confidence),
        "policy_clause": clause,
        "reason": reason.strip(),
        "missing_info": list(missing),
    }
