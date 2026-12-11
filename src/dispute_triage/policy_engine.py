"""Config-driven policy engine.

The rules P1 to P9 and their order live in data/policy_rules.yaml, not in Python code.
This module loads and checks that file, applies the rules in the config order (first match
wins) and compares a model decision with the rule decision.

Contract:

  Config file (YAML) has two top level keys:
    rules: a list of mappings, each with "id", "description", "outcome" and "conditions".
    order: a list of rule ids, the order in which rules are applied. First match wins.

  A condition is {fact: <name>, op: <operator>, value: <value>}. All conditions of a rule
  are ANDed. A rule with no conditions always matches (the default, P7).
  Operators: eq, ne (text, ignoring case), lt, lte, gt, gte (numbers), in, not_in (lists).

  load_rules(path=None) -> RuleSet           default path is data/policy_rules.yaml
  decide(facts, rules)  -> RuleDecision      facts use the disputes.csv column names and string values
  check(model_decision, facts, rules) -> CheckResult

  Bad config or bad facts raise PolicyConfigError with a message that names the problem.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import yaml

from .schema import DECISIONS as ALLOWED_DECISIONS

DEFAULT_RULES_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "policy_rules.yaml"


class PolicyConfigError(ValueError):
    """The rules config or the facts passed in are invalid."""


@dataclass
class Rule:
    id: str
    description: str
    outcome: str
    conditions: Any = None


@dataclass
class RuleSet:
    rules: Dict[str, Rule] = field(default_factory=dict)
    order: List[str] = field(default_factory=list)


@dataclass
class RuleDecision:
    decision: str
    rule_id: str
    matched: List[str] = field(default_factory=list)


@dataclass
class CheckResult:
    agrees: bool
    rule_decision: str
    rule_id: str
    route: str  # "accept" when the model agrees with the rules, else "human_review"


@dataclass
class ConditionResult:
    """One condition of a rule, with the value it was checked against and whether it holds."""
    fact: str
    op: str
    value: Any
    actual: Any
    holds: bool


@dataclass
class RuleStep:
    """One rule in the trace. state is "fail" (checked, not matched), "pass" (the rule that decided) or
    "skip" (after the deciding rule, so never needed). would_match says if a skipped rule would also match."""
    rule_id: str
    description: str
    outcome: str
    state: str
    deciding: bool
    would_match: bool
    conditions: List[ConditionResult] = field(default_factory=list)


@dataclass
class RuleTrace:
    decision: str
    rule_id: str
    steps: List[RuleStep] = field(default_factory=list)


NUMBER_OPS = {"lt", "lte", "gt", "gte"}
TEXT_OPS = {"eq", "ne"}
LIST_OPS = {"in", "not_in"}
OPERATORS = NUMBER_OPS | TEXT_OPS | LIST_OPS


def _is_number(v: Any) -> bool:
    if isinstance(v, bool) or v is None:
        return False
    try:
        float(str(v).strip())
    except ValueError:
        return False
    return True


def _text(v: Any) -> str:
    """Text form of a value, ignoring case. YAML true/false become "true"/"false"."""
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v).strip().lower()


# ---------------------------------------------------------------------------
# Loading and validating the config
# ---------------------------------------------------------------------------

def _check_conditions(rule_id: str, conditions: Any) -> List[Dict[str, Any]]:
    if conditions is None:
        return []
    if not isinstance(conditions, list):
        raise PolicyConfigError(f"rule {rule_id}: conditions must be a list")
    for c in conditions:
        if not isinstance(c, dict):
            raise PolicyConfigError(f"rule {rule_id}: each condition must be a mapping with fact, op, value")
        missing = [k for k in ("fact", "op", "value") if k not in c]
        if missing:
            raise PolicyConfigError(f"rule {rule_id}: condition is missing {', '.join(missing)}")
        op = c["op"]
        if op not in OPERATORS:
            raise PolicyConfigError(f"rule {rule_id}: unknown op {op!r}, use one of {sorted(OPERATORS)}")
        if op in NUMBER_OPS and not _is_number(c["value"]):
            raise PolicyConfigError(f"rule {rule_id}: op {op} needs a number, got {c['value']!r}")
        if op in LIST_OPS and not isinstance(c["value"], list):
            raise PolicyConfigError(f"rule {rule_id}: op {op} needs a list of values")
    return conditions


def load_rules(path: Optional[Union[str, Path]] = None) -> RuleSet:
    """Read the rules YAML file and return a checked RuleSet."""
    path = Path(path) if path is not None else DEFAULT_RULES_PATH
    if not path.is_file():
        raise PolicyConfigError(f"rules config file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise PolicyConfigError(f"rules config {path} is not valid YAML: {e}") from e
    if not isinstance(data, dict) or not data:
        raise PolicyConfigError(f"rules config {path} is empty or is not a mapping with rules and order")
    for key in ("rules", "order"):
        if key not in data:
            raise PolicyConfigError(f"rules config {path} is missing the '{key}' key")
    raw_rules, order = data["rules"], data["order"]
    if not isinstance(raw_rules, list) or not raw_rules:
        raise PolicyConfigError(f"rules config {path}: 'rules' must be a non-empty list")
    if not isinstance(order, list) or not order:
        raise PolicyConfigError(f"rules config {path}: 'order' must be a non-empty list of rule ids")

    rules: Dict[str, Rule] = {}
    for i, r in enumerate(raw_rules):
        if not isinstance(r, dict):
            raise PolicyConfigError(f"rule #{i + 1} must be a mapping")
        if "id" not in r or r["id"] in (None, ""):
            raise PolicyConfigError(f"rule #{i + 1} has no id")
        rid = str(r["id"])
        if rid in rules:
            raise PolicyConfigError(f"duplicate rule definition for id {rid}")
        if "outcome" not in r:
            raise PolicyConfigError(f"rule {rid} has no outcome")
        if r["outcome"] not in ALLOWED_DECISIONS:
            raise PolicyConfigError(
                f"rule {rid} has outcome {r['outcome']!r}, which is not one of {ALLOWED_DECISIONS}")
        rules[rid] = Rule(id=rid, description=str(r.get("description", "")), outcome=r["outcome"],
                          conditions=_check_conditions(rid, r.get("conditions")))

    order = [str(o) for o in order]
    seen = set()
    for rid in order:
        if rid not in rules:
            raise PolicyConfigError(f"order names {rid}, which is not a defined rule")
        if rid in seen:
            raise PolicyConfigError(f"duplicate rule id {rid} in order")
        seen.add(rid)
    missing = [rid for rid in rules if rid not in seen]
    if missing:
        raise PolicyConfigError(f"rule {', '.join(missing)} is missing from order")
    return RuleSet(rules=rules, order=order)


# ---------------------------------------------------------------------------
# Evaluating conditions
# ---------------------------------------------------------------------------

def _fact_value(facts: Dict[str, Any], name: str, rule_id: str) -> Any:
    if name not in facts or facts[name] is None:
        raise PolicyConfigError(f"missing fact {name}, needed by rule {rule_id}")
    return facts[name]


def _number(v: Any, name: str) -> float:
    if not _is_number(v):
        raise PolicyConfigError(f"fact {name} is not a number: {v!r}")
    return float(str(v).strip())


def _condition_holds(c: Dict[str, Any], facts: Dict[str, Any], rule_id: str) -> bool:
    name, op, value = str(c["fact"]), c["op"], c["value"]
    actual = _fact_value(facts, name, rule_id)
    if op in NUMBER_OPS:
        a, b = _number(actual, name), float(str(value).strip())
        return {"lt": a < b, "lte": a <= b, "gt": a > b, "gte": a >= b}[op]
    if op in TEXT_OPS:
        same = _text(actual) == _text(value)
        return same if op == "eq" else not same
    inside = _text(actual) in {_text(v) for v in value}
    return inside if op == "in" else not inside


def _rule_matches(rule: Rule, facts: Dict[str, Any]) -> bool:
    """True when every condition of the rule holds. No conditions means always true."""
    return all(_condition_holds(c, facts, rule.id) for c in (rule.conditions or []))


def _check_facts_present(facts: Dict[str, Any], rules: RuleSet) -> None:
    """Every fact used by any rule must be present, even if an earlier condition is already false."""
    for rid in rules.order:
        for c in rules.rules[rid].conditions or []:
            _fact_value(facts, str(c["fact"]), rid)


def decide(facts: Dict[str, Any], rules: RuleSet) -> RuleDecision:
    """Apply the rules in config order. The first rule that matches decides.

    `matched` lists every rule whose conditions hold, in config order.
    """
    if not rules.rules or not rules.order:
        raise PolicyConfigError("the RuleSet is empty, load a rules config first")
    _check_facts_present(facts, rules)
    matched = [rid for rid in rules.order if _rule_matches(rules.rules[rid], facts)]
    if not matched:
        raise PolicyConfigError("no rule matches these facts and there is no default rule without conditions")
    winner = rules.rules[matched[0]]
    return RuleDecision(decision=winner.outcome, rule_id=winner.id, matched=matched)


def explain(facts: Dict[str, Any], rules: RuleSet) -> RuleTrace:
    """Show how decide() reaches its answer: every rule in config order with each condition checked.

    The deciding rule comes from decide() and the condition checks use the same code, so the trace can
    never disagree with the pipeline. Raises PolicyConfigError in the same cases as decide().
    """
    decision = decide(facts, rules)
    cut = rules.order.index(decision.rule_id)
    steps: List[RuleStep] = []
    for i, rid in enumerate(rules.order):
        rule = rules.rules[rid]
        conditions = [ConditionResult(fact=str(c["fact"]), op=c["op"], value=c["value"],
                                      actual=facts[str(c["fact"])], holds=_condition_holds(c, facts, rid))
                      for c in rule.conditions or []]
        state = "fail" if i < cut else ("pass" if i == cut else "skip")
        steps.append(RuleStep(rule_id=rid, description=rule.description, outcome=rule.outcome, state=state,
                              deciding=i == cut, would_match=rid in decision.matched, conditions=conditions))
    return RuleTrace(decision=decision.decision, rule_id=decision.rule_id, steps=steps)


def check(model_decision: str, facts: Dict[str, Any], rules: RuleSet) -> CheckResult:
    """Compare a model decision with the rules. Accept when they agree, else send to human_review."""
    rd = decide(facts, rules)
    agrees = isinstance(model_decision, str) and model_decision == rd.decision
    return CheckResult(agrees=agrees, rule_decision=rd.decision, rule_id=rd.rule_id,
                       route="accept" if agrees else "human_review")
