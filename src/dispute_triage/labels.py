"""A rule checker that labels each synthetic case from policy.md.

The labels are worked out by code, so the eval can score the model.
They are only as good as this checker. Read a few rows yourself and fix any label
that does not match the policy as written.

This order is the "Rule order" section of policy.md, so the model reads the same
order that the checker uses.

Priority used (highest first):
  P3 fraud > P9 repeat disputers > P8 large amounts > P1 dispute window >
  P5 merchant refund > P4 delivery proof > P6 duplicate charge > P2 small amounts >
  P7 missing information (default)
"""
from __future__ import annotations

from typing import Any, Dict


def label_case(c: Dict[str, Any]) -> str:
    amount = float(c["amount_usd"])
    prior = int(c["prior_disputes_90d"])
    days = int(c["days_since_transaction"])
    reason = c["customer_reason"]
    authenticated = str(c["three_ds_authenticated"]).lower() == "true"
    evidence = c["merchant_evidence"]

    if reason == "fraud_unauthorized" and not authenticated:
        return "escalate_fraud"  # P3
    if prior >= 3:
        return "human_review"  # P9
    if amount >= 1000:
        return "human_review"  # P8
    if days > 120:
        return "human_review"  # P1
    if evidence == "refund already issued by merchant":
        return "deny_with_reason"  # P5
    if evidence == "signed delivery proof attached" and reason == "item_not_received":
        return "human_review"  # P4
    if reason == "duplicate_charge":
        return "auto_credit"  # P6
    if amount < 100 and prior == 0:
        return "auto_credit"  # P2
    return "request_info"  # P7
