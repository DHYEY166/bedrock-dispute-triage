"""Model backends: Amazon Bedrock (Ergo) and an offline mock.

A backend takes a system prompt and a list of messages and returns a Reply.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

from dispute_triage.config import Settings
from dispute_triage.usage import Usage, parse_usage


@dataclass
class Reply:
    text: str
    input_tokens: int = 0  # all input tokens: uncached + cache read + cache write
    output_tokens: int = 0
    latency_ms: float = 0.0
    usage: Usage = field(default_factory=Usage)


Message = Dict[str, str]  # {"role": "user" | "assistant", "text": "..."}


class Backend(Protocol):
    name: str
    model_id: str

    def complete(self, system: str, messages: List[Message]) -> Reply: ...


class FatalBackendError(RuntimeError):
    """A setup problem (credentials, permissions, model ID). Retrying will not help."""


class TransientBackendError(RuntimeError):
    """A per-request problem (throttling, timeout). The row is flagged and the run goes on."""


# Error codes that mean the whole run cannot work.
_FATAL_CODES = {
    "AccessDeniedException": "Access denied. Check the IAM policy in the README (InvokeModel on the "
    "inference profile and on the foundation model ARNs in us-east-1 and us-east-2).",
    "ResourceNotFoundException": "Model or inference profile not found. Check --model-id and --region.",
    "ValidationException": "Bedrock rejected the request. Check --model-id, --region and --max-tokens.",
    "UnrecognizedClientException": "AWS did not accept these credentials.",
    "ExpiredTokenException": "Your AWS session expired. Sign in again (for example: aws login).",
    "InvalidSignatureException": "AWS did not accept these credentials.",
    "ModelNotReadyException": "The model is not ready. Try again later.",
}


CREDENTIALS_HELP = (
    "Could not load AWS credentials.\n"
    "  1. Sign in:            aws login --profile <name>\n"
    "  2. Use that profile:   export AWS_PROFILE=<name>\n"
    "  3. If the error mentions botocore[crt], install it:  pip install \"boto3[crt]\"\n"
    "Then check with: aws sts get-caller-identity"
)


class CredentialsSetupError(FatalBackendError):
    """AWS credentials are missing, the profile does not exist, or botocore[crt] is not installed."""


def _credential_errors():
    from botocore import exceptions as be

    names = ["NoCredentialsError", "MissingDependencyException", "ProfileNotFound",
             "PartialCredentialsError", "UnauthorizedSSOTokenError", "TokenRetrievalError",
             "LoginRefreshRequired", "CredentialRetrievalError"]
    return tuple(getattr(be, n) for n in names if hasattr(be, n))


class BedrockBackend:
    """Calls Amazon Bedrock with the Converse API."""

    name = "bedrock"

    def __init__(self, settings: Settings, client: Optional[Any] = None):
        self.settings = settings
        self.model_id = settings.model_id
        if client is None:
            import boto3
            from botocore.config import Config

            try:
                client = boto3.client(
                    "bedrock-runtime",
                    region_name=settings.region,
                    config=Config(
                        read_timeout=settings.timeout_s,
                        retries={"max_attempts": 5, "mode": "standard"},
                    ),
                )
            except _credential_errors() as e:
                raise CredentialsSetupError(f"{CREDENTIALS_HELP}\nDetails: {type(e).__name__}: {e}") from e
        self.client = client

    def complete(self, system: str, messages: List[Message]) -> Reply:
        from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

        t0 = time.perf_counter()
        try:
            resp = self.client.converse(
                modelId=self.settings.model_id,
                system=[{"text": system}],
                messages=[{"role": m["role"], "content": [{"text": m["text"]}]} for m in messages],
                inferenceConfig={"maxTokens": self.settings.max_tokens},
            )
        except NoCredentialsError as e:
            raise FatalBackendError("No AWS credentials found. Run: aws login") from e
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if code in _FATAL_CODES:
                msg = e.response.get("Error", {}).get("Message", "")
                raise FatalBackendError(f"{code}: {_FATAL_CODES[code]} AWS said: {msg}") from e
            raise TransientBackendError(f"{code or 'ClientError'}: {e}") from e
        except BotoCoreError as e:
            raise TransientBackendError(f"{type(e).__name__}: {e}") from e
        latency_ms = (time.perf_counter() - t0) * 1000

        blocks = resp["output"]["message"]["content"]
        # Ergo can return reasoning blocks too. Keep only the text blocks.
        text = "".join(b["text"] for b in blocks if "text" in b)
        usage = parse_usage(resp.get("usage", {}))
        return Reply(
            text=text,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            latency_ms=latency_ms,
            usage=usage,
        )


    def converse_turn(self, system: str, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]]) -> TurnReply:
        """One Converse call with toolConfig. messages already use content blocks."""
        from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

        kwargs: Dict[str, Any] = dict(
            modelId=self.settings.model_id,
            system=[{"text": system}],
            messages=messages,
            inferenceConfig={"maxTokens": self.settings.max_tokens},
        )
        if tools:
            kwargs["toolConfig"] = {"tools": tools}
        t0 = time.perf_counter()
        try:
            resp = self.client.converse(**kwargs)
        except NoCredentialsError as e:
            raise FatalBackendError("No AWS credentials found. Run: aws login") from e
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            if code in _FATAL_CODES:
                msg = e.response.get("Error", {}).get("Message", "")
                raise FatalBackendError(f"{code}: {_FATAL_CODES[code]} AWS said: {msg}") from e
            raise TransientBackendError(f"{code or 'ClientError'}: {e}") from e
        except BotoCoreError as e:
            raise TransientBackendError(f"{type(e).__name__}: {e}") from e
        latency_ms = (time.perf_counter() - t0) * 1000
        blocks = resp["output"]["message"]["content"]
        tool_uses = []
        for b in blocks:
            if "toolUse" in b:
                tu = b["toolUse"]
                tool_uses.append({"tool_use_id": tu.get("toolUseId", ""), "name": tu.get("name", ""),
                                  "input": tu.get("input", {})})
        text = "".join(b["text"] for b in blocks if "text" in b)
        usage = parse_usage(resp.get("usage", {}))
        return TurnReply(
            text=text, content_blocks=blocks, tool_uses=tool_uses,
            stop_reason=resp.get("stopReason", ""),
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            latency_ms=latency_ms,
            usage=usage,
        )



_CASE_IN_PROMPT = re.compile(r"DISPUTE CASE \(JSON\):\n(\{[^\n]*\})\n")



@dataclass
class TurnReply:
    """One Converse response in the tool loop."""

    text: str
    content_blocks: List[Dict[str, Any]]
    tool_uses: List[Dict[str, Any]]  # {"tool_use_id", "name", "input"}
    stop_reason: str = ""
    input_tokens: int = 0  # all input tokens: uncached + cache read + cache write
    output_tokens: int = 0
    latency_ms: float = 0.0
    usage: Usage = field(default_factory=Usage)


_AGENT_CASE = re.compile(r"DISPUTE \(ids and the customer's claim only\):\n(\{[^\n]*\})\n")


def _collect_tool_results(messages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for m in messages:
        if m.get("role") != "user":
            continue
        for b in m.get("content", []):
            if "toolResult" in b:
                for c in b["toolResult"].get("content", []):
                    if "json" in c:
                        out.append(c["json"])
    return out


MOCK_CONFIDENCE = {"P3": 0.9, "P9": 0.9, "P8": 0.9, "P1": 0.85, "P5": 0.85, "P4": 0.8, "P6": 0.85,
                   "P2": 0.8, "P7": 0.55}


def mock_rule_decision(case: Dict[str, Any]):
    """Mock decision from the label checker, so it follows the policy rule order (P3 > P9 > ...)."""
    from dispute_triage.labels import matching_rules

    c = dict(case)
    c.setdefault("days_since_transaction", "0")
    c.setdefault("customer_reason", "")
    c.setdefault("three_ds_authenticated", "False")
    c.setdefault("merchant_evidence", "")
    rule = matching_rules(c)[0]
    return rule["outcome"], rule["clause"], MOCK_CONFIDENCE[rule["clause"]]


def _mock_decision_from_facts(facts: Dict[str, Any]) -> Dict[str, Any]:
    decision, clause, confidence = mock_rule_decision(facts)
    return {
        "decision": decision,
        "confidence": confidence,
        "policy_clause": clause,
        "reason": "MOCK RESULT for testing only.",
        "missing_info": [],
        "evidence": [
            f"transaction.amount_usd = {facts.get('amount_usd', '')}",
            f"history.prior_disputes_90d = {facts.get('prior_disputes_90d', '')}",
            f"transaction.three_ds_authenticated = {facts.get('three_ds_authenticated', '')}",
        ],
    }



class MockToolBackendMixin:
    """Deterministic tool trace for the offline mock. It is NOT AI.

    Turn 1 asks for the transaction, the dispute history and the merchant profile in one go.
    Turn 2 reads the tool results and gives the final JSON decision.
    """

    always_call_tools = False  # set True in tests to check the tool turn cap

    def converse_turn(self, system: str, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]]) -> "TurnReply":
        first_text = ""
        for b in messages[0].get("content", []):
            if "text" in b:
                first_text = b["text"]
        match = _AGENT_CASE.search(first_text)
        if not match:
            raise TransientBackendError("mock backend could not find the dispute in the prompt")
        view = json.loads(match.group(1))
        results = _collect_tool_results(messages)
        if self.always_call_tools or not results:
            uses = [
                {"tool_use_id": "mock-1", "name": "get_transaction", "input": {"transaction_id": view["transaction_id"]}},
                {"tool_use_id": "mock-2", "name": "get_dispute_history",
                 "input": {"customer_id": view["customer_id"], "dispute_id": view["dispute_id"]}},
                {"tool_use_id": "mock-3", "name": "get_merchant_profile", "input": {"merchant_id": view["merchant_id"]}},
            ]
            blocks = [{"toolUse": {"toolUseId": u["tool_use_id"], "name": u["name"], "input": u["input"]}} for u in uses]
            return TurnReply(text="", content_blocks=blocks, tool_uses=uses, stop_reason="tool_use",
                             input_tokens=900, output_tokens=120)
        facts: Dict[str, Any] = {k: view[k] for k in ("customer_reason",) if k in view}
        for r in results:
            if "transaction" in r:
                facts.update(r["transaction"])
            if "history" in r:
                facts.update(r["history"])
            if "history_by_dispute" in r:
                for h in r["history_by_dispute"]:
                    if h["dispute_id"] == view["dispute_id"]:
                        facts.update(h)
        if "amount_usd" not in facts or "prior_disputes_90d" not in facts:
            body = {"decision": "request_info", "confidence": 0.4, "policy_clause": "P7",
                    "reason": "MOCK RESULT: the lookups did not return the facts.", "missing_info": ["transaction"],
                    "evidence": []}
        else:
            body = _mock_decision_from_facts(facts)
        text = json.dumps(body)
        return TurnReply(text=text, content_blocks=[{"text": text}], tool_uses=[], stop_reason="end_turn",
                         input_tokens=1600, output_tokens=150)


_EXTRACTION_TEXTS = re.compile(r"TEXTS \(JSON\):\n(\{[^\n]*\})\n")


def mock_extraction(texts: Dict[str, Any]) -> Dict[str, Any]:
    """OFFLINE STAND-IN for the model's fact extraction. It is NOT AI and it is not the real path.

    It uses two crude shortcuts so the plumbing can be tested without AWS: a story with the word
    "twice" counts as a duplicate, and only the policy's exact evidence value counts as signed proof.
    It quotes the whole text, so the quote check passes. Real judgment calls come from Ergo, with the
    quotes checked by plain code (see facts.py).
    """
    narrative = texts.get("customer_narrative") or ""
    evidence = texts.get("merchant_evidence") or ""
    dup = {"value": "no", "quote": None, "source": None}
    if "twice" in narrative.lower():
        dup = {"value": "yes", "quote": narrative, "source": "customer_narrative"}
    signed = {"value": "no", "quote": None, "source": None}
    if " ".join(evidence.lower().split()) == "signed delivery proof attached":
        signed = {"value": "yes", "quote": evidence, "source": "merchant_evidence"}
    return {"same_order_duplicate": dup, "signed_delivery_proof": signed,
            "note": "MOCK RESULT for testing only. Not AI."}


class MockBackend(MockToolBackendMixin):
    """Offline stand-in. It is NOT AI. It exists to test the plumbing without AWS.

    It reads the case back out of the prompt and applies the policy rules in the policy's rule order,
    so it also proves the label is not in the prompt.
    """

    name = "mock"
    model_id = "mock"

    def complete(self, system: str, messages: List[Message]) -> Reply:
        from dispute_triage.facts import EXTRACTION_MARKER

        if EXTRACTION_MARKER in messages[0]["text"]:
            return self._extract(messages[0]["text"])
        match = _CASE_IN_PROMPT.search(messages[0]["text"])
        if not match:
            raise TransientBackendError("mock backend could not find the case in the prompt")
        case = json.loads(match.group(1))
        # Uses the label checker's rule order (P3 fraud > P9 repeat disputers > ...).
        # Confidence is a fixed number per rule so the review queue has something to show.
        decision, clause, confidence = mock_rule_decision(case)
        body = {
            "decision": decision,
            "confidence": confidence,
            "policy_clause": clause,
            "reason": "MOCK RESULT for testing only.",
            "missing_info": [],
        }
        return Reply(text=json.dumps(body))

    def _extract(self, prompt: str) -> Reply:
        match = _EXTRACTION_TEXTS.search(prompt)
        if not match:
            raise TransientBackendError("mock backend could not find the texts in the extraction prompt")
        return Reply(text=json.dumps(mock_extraction(json.loads(match.group(1)))))
