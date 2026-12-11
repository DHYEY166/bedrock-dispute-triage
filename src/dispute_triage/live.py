"""Live mode for the app: run the real pipeline for one case, and check that AWS is set up.

The case goes straight into the prompt (no lookup tools), so the facts you edit are the facts Ergo sees.
The label and hand notes never reach the model. The same functions as the command line run the case:
triage_case, the fact extraction with its quote check, the rules, and the one checker retry.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from dispute_triage.backends import Backend, BedrockBackend
from dispute_triage.config import DEFAULT_REGION, Settings, settings_from_env
from dispute_triage.policy_engine import PolicyConfigError, RuleSet, RuleTrace, explain
from dispute_triage.schema import SchemaError, validate_decision
from dispute_triage.triage import SYSTEM, extract_json, run_triage
from dispute_triage.ui_core import PLAYGROUND_ID, FactView, extracted_views


@dataclass
class AwsStatus:
    ready: bool
    profile: str
    region: str
    message: str


def _has_credentials(profile: str) -> bool:
    """True when the named profile has credentials. This does not call Bedrock."""
    try:
        import boto3

        return boto3.Session(profile_name=profile).get_credentials() is not None
    except Exception:
        return False


def aws_status(env: Optional[Mapping[str, str]] = None,
               credentials_check: Optional[Callable[[str], bool]] = None) -> AwsStatus:
    """Is live mode ready? It needs AWS_PROFILE and credentials for it. The Region is us-east-1 unless set."""
    env = os.environ if env is None else env
    profile = str(env.get("AWS_PROFILE", "")).strip()
    region = str(env.get("DISPUTE_TRIAGE_REGION", "")).strip() or DEFAULT_REGION
    if not profile:
        return AwsStatus(False, "", region, (
            f"AWS_PROFILE is not set. Live mode calls Amazon Bedrock in {region}. "
            "Sign in with aws login, export AWS_PROFILE, then start the app again."))
    check = credentials_check or _has_credentials
    if not check(profile):
        return AwsStatus(False, profile, region, (
            f"The AWS profile {profile} has no usable credentials. Run aws login --profile {profile}, "
            "then reload this page."))
    return AwsStatus(True, profile, region, f"Ready. Profile {profile}, Region {region}.")


def make_backend(settings: Optional[Settings] = None, client: Any = None) -> Backend:
    """The Bedrock backend with Amazon Ergo. Raises CredentialsSetupError when AWS is not set up."""
    return BedrockBackend(settings or settings_from_env(), client=client)


class _Collect:
    """A raw log that keeps replies in memory instead of writing a file."""

    def __init__(self) -> None:
        self.items: List[Tuple[str, str]] = []

    def write(self, dispute_id: str, stage: str, attempt: int, text: str) -> None:
        self.items.append((stage, text if isinstance(text, str) else str(text)))


@dataclass
class LiveResult:
    case_id: str
    decision: str
    first_decision: str
    retry_decision: Optional[str]
    confidence: Optional[float]
    reason: str
    extracted: List[FactView]
    quote_problems: str
    rule_id: str
    rule_decision: str
    agrees: bool
    retried: bool
    route: str
    trace: Optional[RuleTrace]
    cost_usd: Optional[float]
    latency_ms: float
    input_tokens: int
    output_tokens: int
    error: str
    backend_name: str
    model_id: str
    replies: List[Tuple[str, str]] = field(default_factory=list)


def _decision_in(text: str) -> Optional[str]:
    try:
        return validate_decision(extract_json(text))["decision"]
    except (SchemaError, ValueError, KeyError):
        return None


def _float(v: Any) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def run_live(case: Mapping[str, Any], backend: Backend, policy: str, rules: RuleSet,
             system: str = SYSTEM) -> LiveResult:
    """Triage one case with the real pipeline. A FatalBackendError (a setup problem) is raised to the caller."""
    case = dict(case)
    case.setdefault("dispute_id", PLAYGROUND_ID)
    log = _Collect()
    row = run_triage(backend, policy, [case], workers=1, system=system, checker=rules, raw_log=log)[0]
    replies = log.items
    first = next((_decision_in(t) for s, t in replies if s == "triage"), None)
    retry = next((_decision_in(t) for s, t in replies if s == "checker_retry"), None)
    extracted = extracted_views(row.get("extracted_facts"), row.get("quote_problems"), case)
    trace: Optional[RuleTrace] = None
    if extracted and row.get("rule_id"):
        try:
            trace = explain({**case, **{f.name: f.value for f in extracted}}, rules)
        except PolicyConfigError:
            trace = None
    return LiveResult(
        case_id=str(case.get("dispute_id", "")), decision=str(row.get("decision", "")),
        first_decision=first or str(row.get("decision", "")), retry_decision=retry,
        confidence=_float(row.get("confidence")), reason=str(row.get("reason", "")), extracted=extracted,
        quote_problems=str(row.get("quote_problems", "")), rule_id=str(row.get("rule_id", "")),
        rule_decision=str(row.get("rule_decision", "")), agrees=bool(row.get("checker_agrees")),
        retried=bool(row.get("checker_retry")), route=str(row.get("route", "")), trace=trace,
        cost_usd=_float(row.get("cost_usd")), latency_ms=float(row.get("latency_ms") or 0.0),
        input_tokens=int(row.get("input_tokens") or 0), output_tokens=int(row.get("output_tokens") or 0),
        error=str(row.get("error", "")), backend_name=str(row.get("backend", "")),
        model_id=str(row.get("model_id", "")), replies=list(replies))
