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


# The rules in the order the policy states ("Rule order" section of policy.md).
RULE_ORDER = [
    ("P3", "Fraud signals: unauthorized and not 3-D Secure authenticated", "escalate_fraud"),
    ("P9", "Repeat disputers: 3 or more prior disputes in the last 90 days", "human_review"),
    ("P8", "Large amounts: 1000 USD or more", "human_review"),
    ("P1", "Dispute window: filed more than 120 days after the transaction", "human_review"),
    ("P5", "Merchant refund: the merchant already issued a refund", "deny_with_reason"),
    ("P4", "Delivery proof: signed delivery proof and the customer says not received", "human_review"),
    ("P6", "Duplicate charge: a clear duplicate charge on the same order", "auto_credit"),
    ("P2", "Small amounts: under 100 USD and 0 prior disputes in the last 90 days", "auto_credit"),
    ("P7", "Missing information: nothing else matches", "request_info"),
]


def matching_rules(c: Dict[str, Any]) -> list:
    """Every rule whose condition is true for this case, in policy order. The first one decides."""
    amount = float(c["amount_usd"])
    prior = int(c["prior_disputes_90d"])
    days = int(c["days_since_transaction"])
    reason = c["customer_reason"]
    authenticated = str(c["three_ds_authenticated"]).lower() == "true"
    evidence = c["merchant_evidence"]
    hit = {
        "P3": reason == "fraud_unauthorized" and not authenticated,
        "P9": prior >= 3,
        "P8": amount >= 1000,
        "P1": days > 120,
        "P5": evidence == "refund already issued by merchant",
        "P4": evidence == "signed delivery proof attached" and reason == "item_not_received",
        "P6": reason == "duplicate_charge",
        "P2": amount < 100 and prior == 0,
        "P7": True,
    }
    return [{"clause": k, "rule": text, "outcome": out} for k, text, out in RULE_ORDER if hit[k]]
