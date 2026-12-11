"""Triage logic: build the prompt, call a backend, validate, retry once, record cost."""
from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from dispute_triage.backends import (
    Backend,
    FatalBackendError,
    Message,
    Reply,
    TransientBackendError,
)
from dispute_triage.pricing import estimate_cost, estimate_cost_with_cache
from dispute_triage.usage import Usage
from dispute_triage.schema import DECISIONS, SchemaError, validate_decision

log = logging.getLogger("dispute_triage")

SYSTEM = (
    "You are a card dispute triage agent at a fictional bank. "
    "Follow the policy exactly. Reply with ONE JSON object and nothing else."
)

# Used when a case cannot be decided. A person looks at it.
FALLBACK_DECISION = "human_review"


def turn_usage(reply: Any) -> Usage:
    """Usage of one reply. Older or test replies without a usage object: treat input as uncached."""
    u = getattr(reply, "usage", None)
    if isinstance(u, Usage) and (u.input_tokens or u.output_tokens):
        return u
    return Usage(uncached_input_tokens=int(getattr(reply, "input_tokens", 0) or 0),
                 output_tokens=int(getattr(reply, "output_tokens", 0) or 0))


def build_prompt(policy: str, case: Dict[str, Any], decisions: Optional[Sequence[str]] = None) -> str:
    allowed = list(decisions) if decisions else DECISIONS
    return f"""POLICY:
{policy}

DISPUTE CASE (JSON):
{json.dumps(case)}

Pick exactly one decision from: {", ".join(allowed)}.
Return JSON with these keys:
  decision (one of the allowed values),
  confidence (number from 0 to 1),
  policy_clause (the main clause, for example "P2"),
  reason (one or two short plain sentences),
  missing_info (list of strings, empty if nothing is missing)."""


def build_repair_prompt(error: str) -> str:
    return (
        f"Your last reply was not valid: {error}\n"
        "Reply again with ONE corrected JSON object and nothing else."
    )


def extract_json(text: str) -> Any:
    """Return the first JSON object found in text. Raises SchemaError if there is none."""
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            obj, _ = decoder.raw_decode(text, start)
            return obj
        except json.JSONDecodeError:
            start = text.find("{", start + 1)
    raise SchemaError(f"no JSON object in reply: {text[:120]!r}")


# Columns that hold the answer or hand notes about it. They never reach a prompt.
HIDDEN_COLUMNS = ("label", "label_rationale", "kind")


def prompt_case(case: Dict[str, Any]) -> Dict[str, Any]:
    """The case as the model sees it. The label and the hand notes are never included."""
    return {k: v for k, v in case.items() if k not in HIDDEN_COLUMNS}


@dataclass
class CaseResult:
    decision: str
    confidence: Optional[float]
    policy_clause: str
    reason: str
    missing_info: List[str]
    valid_json: bool
    repaired: bool
    attempts: int
    input_tokens: int
    output_tokens: int
    cost_usd: Optional[float]
    latency_ms: float
    error: str = ""
    uncached_input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    messages: List[Message] = field(default_factory=list)  # the conversation, for the checker retry
    last_text: str = ""  # the last model reply


def triage_case(
    backend: Backend,
    policy: str,
    case: Dict[str, Any],
    price_override: Optional[Tuple[float, float]] = None,
    decisions: Optional[Sequence[str]] = None,
    system: str = SYSTEM,
    raw_log: Optional[Any] = None,
) -> CaseResult:
    """Decide one case. One repair retry if the reply is not valid. Tokens and cost cover both calls.

    raw_log (a RawLog) records each reply with the stage "triage"."""
    messages: List[Message] = [{"role": "user", "text": build_prompt(policy, prompt_case(case), decisions)}]
    in_tok = out_tok = 0
    usage_total = Usage()
    latency = 0.0
    attempts = 0
    error = ""
    decision: Optional[Dict[str, Any]] = None
    last_text = ""

    for attempt in range(2):  # first try, then one repair retry
        attempts += 1
        try:
            reply: Reply = backend.complete(system, messages)
        except TransientBackendError as e:
            error = str(e)
            log.warning("%s: backend error: %s", case.get("dispute_id"), error)
            break
        if raw_log is not None:
            raw_log.write(str(case.get("dispute_id", "")), "triage", attempt + 1, reply.text)
        in_tok += reply.input_tokens
        out_tok += reply.output_tokens
        usage_total = usage_total + turn_usage(reply)
        latency += reply.latency_ms
        last_text = reply.text
        try:
            decision = validate_decision(extract_json(reply.text), decisions)
            error = ""
            break
        except SchemaError as e:
            error = str(e)
            if attempt == 0:
                messages = messages + [
                    {"role": "assistant", "text": reply.text or "(empty reply)"},
                    {"role": "user", "text": build_repair_prompt(error)},
                ]

    cost = estimate_cost_with_cache(backend.model_id, usage_total.uncached_input_tokens, usage_total.cache_read_tokens,
                                    usage_total.cache_write_tokens, out_tok, price_override)
    cache_fields = dict(uncached_input_tokens=usage_total.uncached_input_tokens,
                        cache_read_tokens=usage_total.cache_read_tokens, cache_write_tokens=usage_total.cache_write_tokens)
    if decision is None:
        return CaseResult(
            decision=FALLBACK_DECISION, confidence=None, policy_clause="",
            reason=f"triage error: {error}"[:200], missing_info=[],
            valid_json=False, repaired=False, attempts=attempts,
            input_tokens=in_tok, output_tokens=out_tok, cost_usd=cost,
            latency_ms=latency, error=error[:200], **cache_fields,
        )
    return CaseResult(
        decision=decision["decision"], confidence=decision["confidence"],
        policy_clause=decision["policy_clause"], reason=decision["reason"],
        missing_info=decision["missing_info"], valid_json=True, repaired=attempts > 1,
        attempts=attempts, input_tokens=in_tok, output_tokens=out_tok, cost_usd=cost,
        latency_ms=latency, messages=messages, last_text=last_text, **cache_fields,
    )


RESULT_FIELDS = [
    "decision", "confidence", "policy_clause", "reason", "missing_info",
    "valid_json", "repaired", "attempts", "input_tokens", "output_tokens",
    "cost_usd", "latency_ms", "error", "backend", "model_id",
    "uncached_input_tokens", "cache_read_tokens", "cache_write_tokens",
    "tools_mode", "tool_calls", "tools_used", "tool_turns", "evidence", "tool_cap_hit",
    "extracted_facts", "quote_problems", "rule_decision", "rule_id", "checker_agrees", "checker_retry", "route",
]


def result_to_row(case: Dict[str, Any], res: CaseResult, backend: Backend) -> Dict[str, Any]:
    """Case columns first, the label last, so the CSV reads in a natural order."""
    row = {k: v for k, v in case.items() if k != "label"}
    row.update({
        "decision": res.decision,
        "confidence": "" if res.confidence is None else res.confidence,
        "policy_clause": res.policy_clause,
        "reason": res.reason,
        "missing_info": "; ".join(res.missing_info),
        "valid_json": res.valid_json,
        "repaired": res.repaired,
        "attempts": res.attempts,
        "input_tokens": res.input_tokens,
        "output_tokens": res.output_tokens,
        "cost_usd": "" if res.cost_usd is None else f"{res.cost_usd:.6f}",
        "latency_ms": round(res.latency_ms, 1),
        "error": res.error,
        "backend": backend.name,
        "model_id": backend.model_id,
        "uncached_input_tokens": res.uncached_input_tokens,
        "cache_read_tokens": res.cache_read_tokens,
        "cache_write_tokens": res.cache_write_tokens,
        "tools_mode": "single_shot",
        "tool_calls": 0,
        "tools_used": "",
        "tool_turns": 0,
        "evidence": "",
        "tool_cap_hit": False,
    })
    if "label" in case:
        row["label"] = case["label"]
    return row


def failed_result(error: str) -> CaseResult:
    """The result for a case that failed in an unexpected way. A person looks at it."""
    return CaseResult(decision=FALLBACK_DECISION, confidence=None, policy_clause="",
                      reason=f"triage error: {error}"[:200], missing_info=[], valid_json=False, repaired=False,
                      attempts=0, input_tokens=0, output_tokens=0, cost_usd=None, latency_ms=0.0, error=error[:200])


def check_single_shot(backend: Backend, case: Dict[str, Any], res: CaseResult, rules: Any, system: str,
                      decisions: Optional[Sequence[str]], price_override: Optional[Tuple[float, float]],
                      raw_log: Optional[Any]) -> Dict[str, Any]:
    """Run the policy checker on a single-shot result. Updates res and returns the checker columns."""
    from dispute_triage.checker import add_usage, apply_decision, checker_columns, run_checker

    if not res.valid_json:
        return checker_columns(None)
    extra: List[Reply] = []

    def retry(text: str) -> Optional[Dict[str, Any]]:
        messages = res.messages + [{"role": "assistant", "text": res.last_text or "(empty reply)"},
                                   {"role": "user", "text": text}]
        reply = backend.complete(system, messages)
        extra.append(reply)
        if raw_log is not None:
            raw_log.write(str(case.get("dispute_id", "")), "checker_retry", 1, reply.text)
        return validate_decision(extract_json(reply.text), decisions)

    out = run_checker(backend, case, res.decision, rules, retry, raw_log)
    if out.revised is not None:
        apply_decision(res, out.revised)
    if out.error:
        res.error = out.error
    add_usage(res, out.replies + extra, backend.model_id, price_override)
    return checker_columns(out)


def add_columns(row: Dict[str, Any], columns: Dict[str, Any]) -> Dict[str, Any]:
    """Add the checker columns to a result row, keeping the label as the last column."""
    if columns:
        label = row.pop("label", None)
        row.update(columns)
        if label is not None:
            row["label"] = label
    return row


def run_triage(
    backend: Backend,
    policy: str,
    cases: Sequence[Dict[str, Any]],
    workers: int = 1,
    price_override: Optional[Tuple[float, float]] = None,
    on_row: Optional[Callable[[Dict[str, Any]], None]] = None,
    decisions: Optional[Sequence[str]] = None,
    system: str = SYSTEM,
    checker: Optional[Any] = None,
    raw_log: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    """Triage every case. Rows come back in input order. Only a FatalBackendError stops the run.

    checker: a policy_engine.RuleSet. When given, facts are extracted after the decision and the
    rules check it (see checker.py). raw_log: a raw_log.RawLog that records every model reply.
    Any other error in one case gives that case a human_review row with the error, and the run goes on.
    """
    from dispute_triage.checker import checker_columns

    def one(case: Dict[str, Any]) -> Dict[str, Any]:
        columns: Dict[str, Any] = {}
        try:
            res = triage_case(backend, policy, case, price_override, decisions, system, raw_log)
            if checker is not None:
                columns = check_single_shot(backend, case, res, checker, system, decisions, price_override, raw_log)
        except FatalBackendError:
            raise
        except Exception as e:
            res = failed_result(f"{type(e).__name__}: {e}")
            columns = checker_columns(None) if checker is not None else {}
        row = add_columns(result_to_row(case, res, backend), columns)
        log.info(
            "%s -> %s (%s) tokens in/out=%d/%d cost=%s latency=%.0fms%s%s",
            case.get("dispute_id"), res.decision, res.policy_clause or "-",
            res.input_tokens, res.output_tokens,
            "n/a" if res.cost_usd is None else "$%.5f" % res.cost_usd,
            res.latency_ms, " repaired" if res.repaired else "",
            " route=" + str(columns["route"]) if columns else "",
        )
        return row

    rows: List[Dict[str, Any]] = []
    if workers <= 1:
        for case in cases:
            row = one(case)
            rows.append(row)
            if on_row:
                on_row(row)
        return rows

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for row in pool.map(one, cases):
            rows.append(row)
            if on_row:
                on_row(row)
    return rows
