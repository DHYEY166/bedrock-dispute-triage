"""Model backends: Amazon Bedrock (Ergo) and an offline mock.

A backend takes a system prompt and a list of messages and returns a Reply.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Protocol

from dispute_triage.config import Settings


@dataclass
class Reply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0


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
        usage = resp.get("usage", {})
        return Reply(
            text=text,
            input_tokens=int(usage.get("inputTokens", 0)),
            output_tokens=int(usage.get("outputTokens", 0)),
            latency_ms=latency_ms,
        )


_CASE_IN_PROMPT = re.compile(r"DISPUTE CASE \(JSON\):\n(\{[^\n]*\})\n")


class MockBackend:
    """Offline stand-in. It is NOT AI. It exists to test the plumbing without AWS.

    It reads the case back out of the prompt and applies a few crude rules,
    so it also proves the label is not in the prompt.
    """

    name = "mock"
    model_id = "mock"

    def complete(self, system: str, messages: List[Message]) -> Reply:
        match = _CASE_IN_PROMPT.search(messages[0]["text"])
        if not match:
            raise TransientBackendError("mock backend could not find the case in the prompt")
        case = json.loads(match.group(1))
        amount = float(case["amount_usd"])
        prior = int(case["prior_disputes_90d"])
        # Crude rules. Confidence is a fixed number so the review queue has something to show.
        if prior >= 3:
            decision, clause, confidence = "human_review", "P9", 0.9
        elif amount >= 1000:
            decision, clause, confidence = "human_review", "P8", 0.9
        elif case["merchant_evidence"] == "refund already issued by merchant":
            decision, clause, confidence = "deny_with_reason", "P5", 0.85
        elif amount < 100 and prior == 0:
            decision, clause, confidence = "auto_credit", "P2", 0.8
        else:
            decision, clause, confidence = "request_info", "P7", 0.55
        body = {
            "decision": decision,
            "confidence": confidence,
            "policy_clause": clause,
            "reason": "MOCK RESULT for testing only.",
            "missing_info": [],
        }
        return Reply(text=json.dumps(body))
