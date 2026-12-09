import json
from pathlib import Path
from typing import List

import pytest

from dispute_triage.backends import Message, Reply

ROOT = Path(__file__).resolve().parent.parent

CASE = {
    "dispute_id": "D-1",
    "customer_id": "C-1",
    "amount_usd": "42.5",
    "merchant": "VoltMart",
    "category": "electronics",
    "days_since_transaction": "12",
    "customer_reason": "item_not_received",
    "customer_narrative": "It never arrived.",
    "delivery_confirmed": "False",
    "three_ds_authenticated": "True",
    "prior_disputes_90d": "0",
    "merchant_evidence": "none provided",
    "label": "auto_credit",
}


def good_json(decision: str = "auto_credit", confidence: float = 0.9) -> str:
    return json.dumps({
        "decision": decision,
        "confidence": confidence,
        "policy_clause": "P2",
        "reason": "Small amount, no prior disputes.",
        "missing_info": [],
    })


class FakeBackend:
    """Returns scripted replies and records every prompt it was sent."""

    name = "fake"
    model_id = "us.amazon.ergo-1.0"

    def __init__(self, texts: List[str], input_tokens: int = 100, output_tokens: int = 50):
        self.texts = list(texts)
        self.calls: List[List[Message]] = []
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens

    def complete(self, system: str, messages: List[Message]) -> Reply:
        self.calls.append(messages)
        text = self.texts.pop(0)
        return Reply(text=text, input_tokens=self.input_tokens, output_tokens=self.output_tokens, latency_ms=200.0)


@pytest.fixture
def case():
    return dict(CASE)


@pytest.fixture
def policy():
    return (ROOT / "data" / "policy.md").read_text(encoding="utf-8")
