
"""The agent loop: the model calls lookup tools itself through Bedrock Converse tool use.

Each case is sent with only its ids and the customer's claim. The model asks for facts with
toolUse blocks. This module runs the tool, sends a toolResult block back, and repeats until the
model gives its final JSON decision or the tool turn cap is reached.

Tokens, cost and latency are summed over every turn of a case.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from dispute_triage.backends import FatalBackendError, TransientBackendError
from dispute_triage.pricing import estimate_cost_with_cache
from dispute_triage.triage import turn_usage
from dispute_triage.usage import Usage
from dispute_triage.schema import DECISIONS, SchemaError, validate_decision
from dispute_triage.backends import TurnReply
from dispute_triage.tools import LookupStore, run_tool, tool_specs
from dispute_triage.triage import FALLBACK_DECISION, extract_json

log = logging.getLogger("dispute_triage")

DEFAULT_MAX_TOOL_TURNS = 6

AGENT_SYSTEM = (
    "You are a card dispute triage agent at a fictional bank. "
    "You get only the ids of a dispute and the customer's claim. "
    "Use the lookup tools to get the facts before you decide: the transaction, the customer's dispute history, "
    "and the merchant profile. Use get_policy_rule if you want to re-read one rule. "
    "Follow the policy exactly, including its rule order. "
    "When you have the facts, reply with ONE JSON object and nothing else."
)


def agent_case_view(case: Dict[str, Any], ids: Dict[str, str]) -> Dict[str, Any]:
    """Only ids and the customer's claim. No amount, no dates, no history."""
    view = {
        "dispute_id": case.get("dispute_id", ""),
        "transaction_id": ids.get("transaction_id", ""),
        "customer_id": case.get("customer_id", ids.get("customer_id", "")),
        "merchant_id": ids.get("merchant_id", ""),
        "customer_reason": case.get("customer_reason", ""),
        "customer_narrative": case.get("customer_narrative", ""),
    }
    return view


def build_agent_prompt(policy: str, view: Dict[str, Any], decisions: Optional[Sequence[str]] = None) -> str:
    allowed = list(decisions) if decisions else DECISIONS
    return f"""POLICY:
{policy}

DISPUTE (ids and the customer's claim only):
{json.dumps(view)}

Look up the facts with the tools, then pick exactly one decision from: {", ".join(allowed)}.
Return JSON with these keys:
  decision (one of the allowed values),
  confidence (number from 0 to 1),
  policy_clause (the main clause, for example "P2"),
  reason (one or two short plain sentences),
  missing_info (list of strings, empty if nothing is missing),
  evidence (short list of strings, each naming a fetched field and its value, for example "transaction.amount_usd = 19.99")."""


@dataclass
class AgentResult:
    decision: str
    confidence: Optional[float]
    policy_clause: str
    reason: str
    missing_info: List[str]
    evidence: List[str]
    valid_json: bool
    repaired: bool
    attempts: int
    model_turns: int
    input_tokens: int
    output_tokens: int
    cost_usd: Optional[float]
    latency_ms: float
    tool_calls: int = 0
    tool_turns: int = 0
    tools_used: List[str] = field(default_factory=list)
    tool_trace: List[Dict[str, Any]] = field(default_factory=list)
    tool_cap_hit: bool = False
    error: str = ""
    uncached_input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    usage_by_turn: List[Dict[str, Any]] = field(default_factory=list)


def _is_test_double(backend: Any) -> bool:
    """unittest.mock objects answer to every attribute, so they have no real converse_turn."""
    return type(backend).__module__.split(".")[0] == "unittest"


def _assistant_message(blocks: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"role": "assistant", "content": blocks}


def run_agent_case(
    backend: Any,
    policy: str,
    case: Dict[str, Any],
    store: LookupStore,
    max_tool_turns: int = DEFAULT_MAX_TOOL_TURNS,
    price_override: Optional[Tuple[float, float]] = None,
    decisions: Optional[Sequence[str]] = None,
    system: str = AGENT_SYSTEM,
) -> AgentResult:
    """Decide one case with tools. FatalBackendError is raised to the caller."""
    ids = store.ids_for_dispute(str(case.get("dispute_id", "")))
    view = agent_case_view(case, ids)
    messages: List[Dict[str, Any]] = [
        {"role": "user", "content": [{"text": build_agent_prompt(policy, view, decisions)}]}
    ]
    tools = tool_specs()
    in_tok = out_tok = 0
    latency = 0.0
    tool_turns = 0
    repairs = 0
    attempts = 0
    model_turns = 0
    trace: List[Dict[str, Any]] = []
    tools_used: List[str] = []
    usage_total = Usage()
    usage_by_turn: List[Dict[str, Any]] = []
    decision: Optional[Dict[str, Any]] = None
    evidence: List[str] = []
    error = ""
    cap_hit = False
    t_start = time.perf_counter()

    while True:
        model_turns += 1
        try:
            if callable(getattr(backend, "converse_turn", None)) and not _is_test_double(backend):
                turn = backend.converse_turn(system, messages, tools)
            else:
                # Backend without Converse tool use (for example a test double): answer without tools.
                plain = backend.complete(system, messages)
                turn = TurnReply(text=plain.text, content_blocks=[{"text": plain.text}], tool_uses=[],
                                 stop_reason="end_turn", input_tokens=plain.input_tokens,
                                 output_tokens=plain.output_tokens, latency_ms=plain.latency_ms)
        except TransientBackendError as e:
            error = str(e)
            break
        in_tok += turn.input_tokens
        out_tok += turn.output_tokens
        latency += turn.latency_ms
        u = turn_usage(turn)
        usage_total = usage_total + u
        usage_by_turn.append({
            "model_turn": model_turns,
            "input_tokens_total": u.input_tokens,
            "uncached_input_tokens": u.uncached_input_tokens,
            "cache_read_tokens": u.cache_read_tokens,
            "cache_write_tokens": u.cache_write_tokens,
            "output_tokens": u.output_tokens,
            "raw_usage": u.raw,
        })

        if turn.tool_uses:
            tool_turns += 1
            messages.append(_assistant_message(turn.content_blocks))
            results = []
            over_cap = tool_turns > max_tool_turns
            for tu in turn.tool_uses:
                if over_cap:
                    cap_hit = True
                    payload = {"error": f"tool turn limit of {max_tool_turns} reached. Give your final JSON decision now."}
                    status = "error"
                else:
                    payload = run_tool(store, tu["name"], tu["input"])
                    status = "error" if "error" in payload else "success"
                    if tu["name"] not in tools_used:
                        tools_used.append(tu["name"])
                trace.append({
                    "turn": tool_turns,
                    "tool": tu["name"],
                    "input": tu["input"],
                    "status": status,
                    "output": payload,
                })
                results.append({"toolResult": {"toolUseId": tu["tool_use_id"], "content": [{"json": payload}],
                                               "status": status}})
            messages.append({"role": "user", "content": results})
            if over_cap and tool_turns > max_tool_turns + 1:
                error = f"tool turn limit of {max_tool_turns} exceeded"
                break
            continue

        # No tool call: this should be the final JSON decision.
        try:
            obj = extract_json(turn.text)
            decision = validate_decision(obj, decisions)
            ev = obj.get("evidence", []) if isinstance(obj, dict) else []
            evidence = [str(x) for x in ev] if isinstance(ev, list) else []
            error = ""
            break
        except SchemaError as e:
            error = str(e)
            if repairs == 0:
                repairs += 1
                messages.append(_assistant_message(turn.content_blocks or [{"text": turn.text or "(empty reply)"}]))
                messages.append({"role": "user", "content": [{"text":
                    f"Your last reply was not valid: {error}\nReply again with ONE corrected JSON object and nothing else."}]})
                continue
            break

    cost = estimate_cost_with_cache(backend.model_id, usage_total.uncached_input_tokens, usage_total.cache_read_tokens,
                                    usage_total.cache_write_tokens, out_tok, price_override)
    tool_calls = sum(1 for t in trace if not (t["status"] == "error" and "tool turn limit" in str(t["output"].get("error", ""))))
    common = dict(
        attempts=model_turns, model_turns=model_turns, input_tokens=in_tok, output_tokens=out_tok, cost_usd=cost,
        latency_ms=latency if latency else (time.perf_counter() - t_start) * 1000,
        tool_calls=tool_calls, tool_turns=min(tool_turns, max_tool_turns + 1), tools_used=tools_used,
        tool_trace=trace, tool_cap_hit=cap_hit,
        uncached_input_tokens=usage_total.uncached_input_tokens, cache_read_tokens=usage_total.cache_read_tokens,
        cache_write_tokens=usage_total.cache_write_tokens, usage_by_turn=usage_by_turn,
    )
    if decision is None:
        return AgentResult(
            decision=FALLBACK_DECISION, confidence=None, policy_clause="",
            reason=f"triage error: {error}"[:200], missing_info=[], evidence=[],
            valid_json=False, repaired=False, error=error[:200], **common,
        )
    return AgentResult(
        decision=decision["decision"], confidence=decision["confidence"],
        policy_clause=decision["policy_clause"], reason=decision["reason"],
        missing_info=decision["missing_info"], evidence=evidence,
        valid_json=True, repaired=repairs > 0, error="", **common,
    )


def agent_result_to_row(case, res: AgentResult, backend, tools_on: bool = True):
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
        "tools_mode": "agent" if tools_on else "single_shot",
        "tool_calls": res.tool_calls,
        "tools_used": "; ".join(res.tools_used),
        "tool_turns": res.tool_turns,
        "evidence": " | ".join(res.evidence),
        "tool_cap_hit": res.tool_cap_hit,
    })
    if "label" in case:
        row["label"] = case["label"]
    return row


def run_agent_triage(backend, policy, cases, store, max_tool_turns=DEFAULT_MAX_TOOL_TURNS, workers=1,
                     decisions=None, system=AGENT_SYSTEM, traces=None, checker=None, raw_log=None):
    from concurrent.futures import ThreadPoolExecutor

    def one(case):
        res = run_agent_case(backend, policy, case, store, max_tool_turns, None, decisions, system)
        if traces is not None:
            traces[str(case.get("dispute_id", ""))] = {"tool_calls": res.tool_trace, "usage_by_turn": res.usage_by_turn}
        row = agent_result_to_row(case, res, backend)
        log.info(
            "%s -> %s (%s) tools=%d [%s] tokens in/out=%d/%d cost=%s latency=%.0fms",
            case.get("dispute_id"), res.decision, res.policy_clause or "-", res.tool_calls,
            ", ".join(res.tools_used) or "-", res.input_tokens, res.output_tokens,
            "n/a" if res.cost_usd is None else "$%.5f" % res.cost_usd, res.latency_ms,
        )
        return row

    if workers <= 1:
        return [one(c) for c in cases]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, cases))
