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


FIXTURES = ROOT / "tests" / "fixtures"


def load_judgment_fixture(name: str):
    """Read tests/fixtures/<name>.json: {dispute_id: {fact: {"value", "quote", "source"}}}."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def judgment_values(entry):
    """{fact: value} from one fixture entry."""
    return {fact: answer["value"] for fact, answer in entry.items()}


# ---------------------------------------------------------------------------
# Phase 3 helpers (fact extraction, checker, raw log)
# ---------------------------------------------------------------------------
import csv as _csv
import re as _re


def dispute_rows():
    with open(ROOT / "data" / "disputes.csv", newline="", encoding="utf-8") as f:
        return list(_csv.DictReader(f))


def holdout_rows():
    with open(ROOT / "data" / "holdout" / "disputes_holdout.csv", newline="", encoding="utf-8") as f:
        return list(_csv.DictReader(f))


def row_by_id(dispute_id: str):
    for r in dispute_rows() + holdout_rows():
        if r["dispute_id"] == dispute_id:
            return dict(r)
    raise KeyError(dispute_id)


def facts_json(dup=("no", None, None), signed=("no", None, None), **extra) -> str:
    """A canned extraction reply. Each fact is (value, quote, source)."""
    def one(t):
        value, quote, source = t
        return {"value": value, "quote": quote, "source": source}

    body = {"same_order_duplicate": one(dup), "signed_delivery_proof": one(signed)}
    body.update(extra)
    return json.dumps(body)


class RoutedBackend:
    """Fake backend that answers by what the prompt asks for, not by call order.

    decisions and extractions map a dispute id to a list of replies (a reply is a string or an Exception to raise).
    The last reply in a list repeats when the list runs out. A case id that is not in the maps gets the
    defaults. A prompt that contains the extraction marker gets an extraction reply, any other prompt a decision.
    """

    name = "fake"
    model_id = "us.amazon.ergo-1.0"

    def __init__(self, decisions=None, extractions=None, default_decision=None, default_extraction=None,
                 input_tokens=100, output_tokens=50):
        from dispute_triage.facts import EXTRACTION_MARKER

        self.marker = EXTRACTION_MARKER
        self.decisions = {k: list(v) for k, v in (decisions or {}).items()}
        self.extractions = {k: list(v) for k, v in (extractions or {}).items()}
        self.default_decision = default_decision if default_decision is not None else good_json()
        self.default_extraction = default_extraction if default_extraction is not None else facts_json()
        self.input_tokens, self.output_tokens = input_tokens, output_tokens
        self.calls = []  # (kind, dispute_id, messages)

    def _case_id(self, text, known):
        found = [k for k in known if k and k in text]
        return max(found, key=len) if found else ""

    def complete(self, system: str, messages: List[Message]) -> Reply:
        first = messages[0]["text"]
        kind = "extraction" if self.marker in first else "decision"
        table = self.extractions if kind == "extraction" else self.decisions
        did = self._case_id(first, table.keys())
        self.calls.append((kind, did, messages))
        queue = table.get(did)
        if queue:
            item = queue.pop(0) if len(queue) > 1 else queue[0]
        else:
            item = self.default_extraction if kind == "extraction" else self.default_decision
        if isinstance(item, Exception):
            raise item
        return Reply(text=item, input_tokens=self.input_tokens, output_tokens=self.output_tokens, latency_ms=100.0)

    def kinds(self):
        return [c[0] for c in self.calls]
