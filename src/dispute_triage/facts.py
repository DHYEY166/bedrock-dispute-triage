"""Fact extraction for judgment calls (phase 3). STUB for the red phase: signatures only, no logic.

Some policy questions cannot be answered from a column. They need the customer's story or the
merchant's note: is it a clear duplicate charge on the same order, is there signed delivery proof.
The model reads those texts once and answers each question with yes, no or unsure plus a short quote.
Plain code then checks the quote really appears in the named text, and the policy rules run on the
answers. There are no keyword or regex lists in the real path.

Decision rule (owner decision): the data decides. The customer's words can only make a decision more
careful. They can block a refund (P6) but never create one, and never cancel a fraud escalation (P3 reads
only the reason code and the 3-D Secure flag). Signed delivery proof is read from the merchant evidence only.

Model reply format (strict JSON, extra top level keys are ignored):

  {"same_order_duplicate":          {"value": "yes|no|unsure", "quote": "<text or null>", "source": "customer_narrative|merchant_evidence|null"},
   "signed_delivery_proof":         {"value": "yes|no",        "quote": ..., "source": "merchant_evidence"}}
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# fact name -> allowed values
JUDGMENT_FACTS: Dict[str, tuple] = {
    "same_order_duplicate": ("yes", "no", "unsure"),
    "signed_delivery_proof": ("yes", "no"),
}
# fact name -> the case fields its quote may come from
FACT_SOURCES: Dict[str, tuple] = {
    "same_order_duplicate": ("customer_narrative", "merchant_evidence"),
    "signed_delivery_proof": ("merchant_evidence",),
}
SOURCE_FIELDS = ("customer_narrative", "merchant_evidence")
EXTRACTION_MARKER = "FACT EXTRACTION"


class ExtractionError(ValueError):
    """The extraction reply is not valid JSON, or a fact is missing or has a value that is not allowed."""


@dataclass
class FactAnswer:
    value: str
    quote: Optional[str] = None
    source: Optional[str] = None


@dataclass
class ExtractedFacts:
    facts: Dict[str, FactAnswer] = field(default_factory=dict)
    problems: List[str] = field(default_factory=list)

    def values(self) -> Dict[str, str]:
        return {name: a.value for name, a in self.facts.items()}

    def to_dict(self) -> Dict[str, Any]:
        return {name: {"value": a.value, "quote": a.quote, "source": a.source} for name, a in self.facts.items()}


def build_extraction_prompt(case: Dict[str, Any]) -> str:
    return ""


def parse_extraction(text: str) -> ExtractedFacts:
    return ExtractedFacts()


def verify_quotes(extracted: ExtractedFacts, case: Dict[str, Any]) -> List[str]:
    return []


def extract_facts(backend: Any, case: Dict[str, Any]) -> ExtractedFacts:
    return ExtractedFacts()


def merge_facts(case_facts: Dict[str, Any], extracted: ExtractedFacts) -> Dict[str, Any]:
    return dict(case_facts)
