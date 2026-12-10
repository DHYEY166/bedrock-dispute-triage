"""The policy checker that runs after the model decides.

Steps for one case:
  1. The model has given its decision (single shot or agent mode).
  2. The model extracts the two judgment facts from the texts, and their quotes are checked (facts.py).
  3. The policy rules (policy_engine.py) decide the case from the structured data plus those facts.
  4. Same decision: route "accept". Different: the model gets ONE retry that shows the rule id, the rule
     decision and the facts. If it then agrees, "accept". If not, route "human_review".

The model's own latest valid decision is always kept in the decision column. The rule decision is never
written over it. Any failure in steps 2 or 3 (bad extraction, a broken row) routes the case to
human_review with the reason in the error column, and the run goes on. Only a FatalBackendError stops it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from dispute_triage.backends import FatalBackendError
from dispute_triage.facts import JUDGMENT_FACTS, ExtractedFacts, extract_facts, merge_facts
from dispute_triage.policy_engine import RuleDecision, RuleSet, decide
from dispute_triage.pricing import estimate_cost_with_cache

CHECK_COLUMNS = ["extracted_facts", "quote_problems", "rule_decision", "rule_id", "checker_agrees",
                 "checker_retry", "route"]

# A retry function takes the retry message and returns the model's new valid decision dict, or None.
RetryFn = Callable[[str], Optional[Dict[str, Any]]]


@dataclass
class CheckOutcome:
    route: str = "human_review"
    agrees: bool = False
    retried: bool = False
    extracted: Optional[ExtractedFacts] = None
    rule: Optional[RuleDecision] = None
    revised: Optional[Dict[str, Any]] = None  # the model's decision after the retry, when it was valid
    error: str = ""
    replies: List[Any] = field(default_factory=list)  # extraction replies, for token counts


def _data_facts(case: Dict[str, Any], rules: RuleSet) -> Dict[str, Any]:
    """The structured facts the rules read, in rule order, without the judgment facts."""
    names: List[str] = []
    for rid in rules.order:
        for c in rules.rules[rid].conditions or []:
            name = str(c["fact"])
            if name not in JUDGMENT_FACTS and name not in names:
                names.append(name)
    return {n: case.get(n) for n in names}


def build_retry_prompt(model_decision: str, rule: RuleDecision, extracted: ExtractedFacts,
                       data_facts: Dict[str, Any]) -> str:
    """The message for the one checker retry: the rule result and the facts it came from."""
    lines = [
        "POLICY CHECK: your decision does not match the policy rules.",
        f"Your decision: {model_decision}",
        f"Rules decision: {rule.decision} (rule {rule.rule_id})",
        "",
        "Judgment facts read from the texts (quotes checked against the case):",
    ]
    for name, answer in extracted.facts.items():
        quote = f' (quote from {answer.source}: "{answer.quote}")' if answer.quote else ""
        lines.append(f"- {name} = {answer.value}{quote}")
    lines += ["", "Structured facts used by the rules:"]
    lines += [f"- {k} = {v}" for k, v in data_facts.items()]
    lines += [
        "",
        "Check the policy again with these facts. If the rules are right, change your decision. "
        "If you are sure your decision is right, keep it and say why. A person will then review the case.",
        "Reply with ONE JSON object with the same keys as before, and nothing else.",
    ]
    return "\n".join(lines)


def run_checker(backend: Any, case: Dict[str, Any], model_decision: str, rules: RuleSet, retry: RetryFn,
                raw_log: Any = None) -> CheckOutcome:
    """Extract facts, run the rules, compare, and retry once on a disagreement. Never raises, except
    FatalBackendError (a setup problem that stops the whole run)."""
    out = CheckOutcome()
    try:
        out.extracted = extract_facts(backend, case, raw_log, out.replies)
    except FatalBackendError:
        raise
    except Exception as e:
        out.error = f"fact extraction failed: {type(e).__name__}: {e}"[:300]
        return out
    try:
        out.rule = decide(merge_facts(case, out.extracted), rules)
    except Exception as e:
        out.error = f"policy rules could not run: {e}"[:300]
        return out
    if model_decision == out.rule.decision:
        out.agrees, out.route = True, "accept"
        return out

    out.retried = True
    text = build_retry_prompt(model_decision, out.rule, out.extracted, _data_facts(case, rules))
    try:
        out.revised = retry(text)
    except FatalBackendError:
        raise
    except Exception:
        out.revised = None
    if out.revised is not None and out.revised["decision"] == out.rule.decision:
        out.agrees, out.route = True, "accept"
    return out


def checker_columns(out: Optional[CheckOutcome]) -> Dict[str, Any]:
    """The result columns for one checked case. None means the model gave no valid decision to check."""
    if out is None:
        return {"extracted_facts": "", "quote_problems": "", "rule_decision": "", "rule_id": "",
                "checker_agrees": False, "checker_retry": False, "route": "human_review"}
    ex = out.extracted
    return {
        "extracted_facts": json.dumps(ex.to_dict(), ensure_ascii=False) if ex else "",
        "quote_problems": "; ".join(ex.problems) if ex else "",
        "rule_decision": out.rule.decision if out.rule else "",
        "rule_id": out.rule.rule_id if out.rule else "",
        "checker_agrees": out.agrees,
        "checker_retry": out.retried,
        "route": out.route,
    }


def apply_decision(res: Any, decision: Dict[str, Any]) -> None:
    """Put a revised model decision on a CaseResult or AgentResult."""
    res.decision = decision["decision"]
    res.confidence = decision["confidence"]
    res.policy_clause = decision["policy_clause"]
    res.reason = decision["reason"]
    res.missing_info = decision["missing_info"]


def add_usage(res: Any, replies: List[Any], model_id: str,
              price_override: Optional[Tuple[float, float]] = None) -> None:
    """Add the tokens and latency of extra model calls to a result and price the total again."""
    from dispute_triage.triage import turn_usage

    for reply in replies:
        u = turn_usage(reply)
        res.input_tokens += int(getattr(reply, "input_tokens", 0) or 0)
        res.output_tokens += int(getattr(reply, "output_tokens", 0) or 0)
        res.latency_ms += float(getattr(reply, "latency_ms", 0.0) or 0.0)
        res.uncached_input_tokens += u.uncached_input_tokens
        res.cache_read_tokens += u.cache_read_tokens
        res.cache_write_tokens += u.cache_write_tokens
    if replies:
        res.cost_usd = estimate_cost_with_cache(model_id, res.uncached_input_tokens, res.cache_read_tokens,
                                                res.cache_write_tokens, res.output_tokens, price_override)
