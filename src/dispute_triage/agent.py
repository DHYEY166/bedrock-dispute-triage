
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


class AgentConversation:
    """One case's Converse conversation with the tool loop. It can be continued for the checker retry.

    Tokens, cost, latency and the tool trace are summed over every turn, including the retry.
    """

    def __init__(self, backend: Any, policy: str, case: Dict[str, Any], store: LookupStore,
                 max_tool_turns: int = DEFAULT_MAX_TOOL_TURNS, decisions: Optional[Sequence[str]] = None,
                 system: str = AGENT_SYSTEM, raw_log: Any = None):
        self.backend, self.store, self.system = backend, store, system
        self.max_tool_turns, self.decisions, self.raw_log = max_tool_turns, decisions, raw_log
        self.dispute_id = str(case.get("dispute_id", "") or "")
        view = agent_case_view(case, store.ids_for_dispute(self.dispute_id))
        self.messages: List[Dict[str, Any]] = [
            {"role": "user", "content": [{"text": build_agent_prompt(policy, view, decisions)}]}
        ]
        self.tools = tool_specs()
        self.in_tok = self.out_tok = 0
        self.latency = 0.0
        self.tool_turns = self.model_turns = 0
        self.trace: List[Dict[str, Any]] = []
        self.tools_used: List[str] = []
        self.usage = Usage()
        self.usage_by_turn: List[Dict[str, Any]] = []
        self.cap_hit = False
        self.last_blocks: List[Dict[str, Any]] = []
        self.t_start = time.perf_counter()

    def _turn(self) -> TurnReply:
        """One model turn, with token and latency accounting."""
        self.model_turns += 1
        if callable(getattr(self.backend, "converse_turn", None)) and not _is_test_double(self.backend):
            turn = self.backend.converse_turn(self.system, self.messages, self.tools)
        else:
            # Backend without Converse tool use (for example a test double): answer without tools.
            plain = self.backend.complete(self.system, self.messages)
            turn = TurnReply(text=plain.text, content_blocks=[{"text": plain.text}], tool_uses=[],
                             stop_reason="end_turn", input_tokens=plain.input_tokens,
                             output_tokens=plain.output_tokens, latency_ms=plain.latency_ms)
        self.in_tok += turn.input_tokens
        self.out_tok += turn.output_tokens
        self.latency += turn.latency_ms
        u = turn_usage(turn)
        self.usage = self.usage + u
        self.usage_by_turn.append({
            "model_turn": self.model_turns,
            "input_tokens_total": u.input_tokens,
            "uncached_input_tokens": u.uncached_input_tokens,
            "cache_read_tokens": u.cache_read_tokens,
            "cache_write_tokens": u.cache_write_tokens,
            "output_tokens": u.output_tokens,
            "raw_usage": u.raw,
        })
        return turn

    def _run_tools(self, turn: TurnReply) -> bool:
        """Answer the tool calls of one turn. Returns False when the model keeps calling tools past the cap."""
        self.tool_turns += 1
        self.messages.append(_assistant_message(turn.content_blocks))
        results = []
        over_cap = self.tool_turns > self.max_tool_turns
        for tu in turn.tool_uses:
            if over_cap:
                self.cap_hit = True
                payload = {"error": f"tool turn limit of {self.max_tool_turns} reached. Give your final JSON decision now."}
                status = "error"
            else:
                payload = run_tool(self.store, tu["name"], tu["input"])
                status = "error" if "error" in payload else "success"
                if tu["name"] not in self.tools_used:
                    self.tools_used.append(tu["name"])
            self.trace.append({"turn": self.tool_turns, "tool": tu["name"], "input": tu["input"],
                               "status": status, "output": payload})
            results.append({"toolResult": {"toolUseId": tu["tool_use_id"], "content": [{"json": payload}],
                                           "status": status}})
        self.messages.append({"role": "user", "content": results})
        return not (over_cap and self.tool_turns > self.max_tool_turns + 1)

    def until_final(self, stage: str, allow_repair: bool) -> Tuple[Optional[Dict[str, Any]], List[str], str, bool]:
        """Run turns until the model gives a final reply. Returns (decision, evidence, error, repaired).

        decision is None when the reply stays invalid, the backend has a transient error or the tool cap
        is passed. Each final reply is written to the raw log under stage. FatalBackendError is raised.
        """
        repairs = attempt = 0
        while True:
            try:
                turn = self._turn()
            except TransientBackendError as e:
                return None, [], str(e), repairs > 0
            if turn.tool_uses:
                if not self._run_tools(turn):
                    return None, [], f"tool turn limit of {self.max_tool_turns} exceeded", repairs > 0
                continue
            attempt += 1
            if self.raw_log is not None:
                self.raw_log.write(self.dispute_id, stage, attempt, turn.text)
            self.last_blocks = turn.content_blocks or [{"text": turn.text or "(empty reply)"}]
            try:
                obj = extract_json(turn.text)
                decision = validate_decision(obj, self.decisions)
            except SchemaError as e:
                if allow_repair and repairs == 0:
                    repairs += 1
                    self.messages.append(_assistant_message(self.last_blocks))
                    self.messages.append({"role": "user", "content": [{"text":
                        f"Your last reply was not valid: {e}\nReply again with ONE corrected JSON object and nothing else."}]})
                    continue
                return None, [], str(e), repairs > 0
            ev = obj.get("evidence", []) if isinstance(obj, dict) else []
            return decision, ([str(x) for x in ev] if isinstance(ev, list) else []), "", repairs > 0

    def ask_again(self, text: str) -> None:
        """Continue the same conversation: the model's last reply, then a new user message."""
        self.messages.append(_assistant_message(self.last_blocks or [{"text": "(empty reply)"}]))
        self.messages.append({"role": "user", "content": [{"text": text}]})

    def result(self, decision: Optional[Dict[str, Any]], evidence: List[str], error: str, repaired: bool,
               price_override: Optional[Tuple[float, float]] = None) -> AgentResult:
        u = self.usage
        cost = estimate_cost_with_cache(self.backend.model_id, u.uncached_input_tokens, u.cache_read_tokens,
                                        u.cache_write_tokens, self.out_tok, price_override)
        tool_calls = sum(1 for t in self.trace
                         if not (t["status"] == "error" and "tool turn limit" in str(t["output"].get("error", ""))))
        common = dict(
            attempts=self.model_turns, model_turns=self.model_turns, input_tokens=self.in_tok,
            output_tokens=self.out_tok, cost_usd=cost,
            latency_ms=self.latency if self.latency else (time.perf_counter() - self.t_start) * 1000,
            tool_calls=tool_calls, tool_turns=min(self.tool_turns, self.max_tool_turns + 1),
            tools_used=list(self.tools_used), tool_trace=self.trace, tool_cap_hit=self.cap_hit,
            uncached_input_tokens=u.uncached_input_tokens, cache_read_tokens=u.cache_read_tokens,
            cache_write_tokens=u.cache_write_tokens, usage_by_turn=self.usage_by_turn,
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
            valid_json=True, repaired=repaired, error="", **common,
        )


def run_agent_case(
    backend: Any,
    policy: str,
    case: Dict[str, Any],
    store: LookupStore,
    max_tool_turns: int = DEFAULT_MAX_TOOL_TURNS,
    price_override: Optional[Tuple[float, float]] = None,
    decisions: Optional[Sequence[str]] = None,
    system: str = AGENT_SYSTEM,
    raw_log: Any = None,
) -> AgentResult:
    """Decide one case with tools. FatalBackendError is raised to the caller."""
    conv = AgentConversation(backend, policy, case, store, max_tool_turns, decisions, system, raw_log)
    return conv.result(*conv.until_final("agent_final", allow_repair=True), price_override=price_override)


def check_agent_case(conv: AgentConversation, case: Dict[str, Any], rules: Any,
                     first: Tuple[Optional[Dict[str, Any]], List[str], str, bool],
                     price_override: Optional[Tuple[float, float]] = None) -> Tuple[AgentResult, Dict[str, Any]]:
    """Run the policy checker after the agent's decision. A retry continues the same conversation."""
    from dispute_triage.checker import add_usage, checker_columns, run_checker

    decision, evidence, error, repaired = first
    if decision is None:
        return conv.result(*first, price_override=price_override), checker_columns(None)
    final = [decision, evidence]

    def retry(text: str) -> Optional[Dict[str, Any]]:
        conv.ask_again(text)
        new, new_evidence, _, _ = conv.until_final("checker_retry", allow_repair=False)
        if new is not None:
            final[:] = [new, new_evidence]
        return new

    out = run_checker(conv.backend, case, decision["decision"], rules, retry, conv.raw_log)
    res = conv.result(final[0], final[1], "", repaired, price_override)
    if out.error:
        res.error = out.error
    add_usage(res, out.replies, conv.backend.model_id, price_override)
    return res, checker_columns(out)


def failed_agent_result(error: str) -> AgentResult:
    """The result for a case that failed in an unexpected way. A person looks at it."""
    return AgentResult(decision=FALLBACK_DECISION, confidence=None, policy_clause="",
                       reason=f"triage error: {error}"[:200], missing_info=[], evidence=[], valid_json=False,
                       repaired=False, attempts=0, model_turns=0, input_tokens=0, output_tokens=0, cost_usd=None,
                       latency_ms=0.0, error=error[:200])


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
    """Agent mode for every case. Rows come back in input order. Only a FatalBackendError stops the run.

    checker (a policy_engine.RuleSet) turns on the policy check after each decision. raw_log (a RawLog)
    records every final model reply, extraction reply and checker retry reply.
    """
    from concurrent.futures import ThreadPoolExecutor

    from dispute_triage.checker import checker_columns
    from dispute_triage.triage import add_columns

    def one(case):
        columns = {}
        try:
            conv = AgentConversation(backend, policy, case, store, max_tool_turns, decisions, system, raw_log)
            first = conv.until_final("agent_final", allow_repair=True)
            if checker is not None:
                res, columns = check_agent_case(conv, case, checker, first)
            else:
                res = conv.result(*first)
        except FatalBackendError:
            raise
        except Exception as e:
            res = failed_agent_result(f"{type(e).__name__}: {e}")
            columns = checker_columns(None) if checker is not None else {}
        if traces is not None:
            traces[str(case.get("dispute_id", ""))] = {"tool_calls": res.tool_trace, "usage_by_turn": res.usage_by_turn}
        row = add_columns(agent_result_to_row(case, res, backend), columns)
        log.info(
            "%s -> %s (%s) tools=%d [%s] tokens in/out=%d/%d cost=%s latency=%.0fms%s",
            case.get("dispute_id"), res.decision, res.policy_clause or "-", res.tool_calls,
            ", ".join(res.tools_used) or "-", res.input_tokens, res.output_tokens,
            "n/a" if res.cost_usd is None else "$%.5f" % res.cost_usd, res.latency_ms,
            " route=" + str(columns["route"]) if columns else "",
        )
        return row

    if workers <= 1:
        return [one(c) for c in cases]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, cases))
