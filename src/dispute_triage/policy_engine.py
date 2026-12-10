"""Config-driven policy engine. STUB, TO BE IMPLEMENTED.

This file is only a stub so the tests in tests/test_policy_engine.py can import it and fail
for the right reason (wrong values, not ImportError). Every function here returns an obviously
wrong placeholder. The real implementation must read data/policy_rules.yaml and apply the rules in
the order given by the config.

Contract that the tests rely on:

  Config file (YAML) has two top level keys:
    rules: a list of mappings, each with "id", "description", "outcome" and "conditions".
    order: a list of rule ids, the order in which rules are applied. First match wins.

  load_rules(path=None) -> RuleSet           default path is data/policy_rules.yaml
  decide(facts, rules)  -> RuleDecision      facts use the disputes.csv column names and string values
  check(model_decision, facts, rules) -> CheckResult

  Bad config or bad facts raise PolicyConfigError with a message that names the problem.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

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


def load_rules(path: Optional[Union[str, Path]] = None) -> RuleSet:
    """STUB: returns an empty RuleSet."""
    return RuleSet()


def decide(facts: Dict[str, Any], rules: RuleSet) -> RuleDecision:
    """STUB: always returns request_info from P7."""
    return RuleDecision(decision="request_info", rule_id="P7", matched=[])


def check(model_decision: str, facts: Dict[str, Any], rules: RuleSet) -> CheckResult:
    """STUB: always agrees."""
    return CheckResult(agrees=True, rule_decision=model_decision, rule_id="P7", route="accept")
