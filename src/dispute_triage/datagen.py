"""Generate 40 SYNTHETIC card dispute cases. No real people, banks or card data."""
from __future__ import annotations

import csv
import random
from typing import Any, Dict, List

from dispute_triage.labels import label_case

MERCHANTS = {
    "electronics": ["VoltMart", "GadgetBarn", "PixelHub"],
    "travel": ["SkyLoom Air", "StayNest", "RoadRunner Rentals"],
    "subscription": ["StreamBox", "FitPulse App", "CloudNotes Pro"],
    "grocery": ["FreshCart", "GreenBasket"],
    "services": ["QuickFix Repairs", "HomeGlow Cleaning"],
}

# (dispute_type, narrative, delivery_confirmed, three_ds)
CASES = [
    ("item_not_received", "I ordered this item and it never arrived. I waited two weeks.", False, True),
    ("item_not_received", "Tracking says delivered but I was not home and nothing was at my door.", True, True),
    ("fraud_unauthorized", "I did not make this purchase. I still have my card with me.", False, False),
    ("fraud_unauthorized", "I do not recognize this charge at all. Please block my card.", False, False),
    ("duplicate_charge", "I was charged twice for the same order on the same day.", True, True),
    ("subscription_cancelled", "I cancelled this subscription last month but I was charged again.", True, True),
    ("wrong_amount", "The receipt said the total was lower than what I was charged.", True, True),
    ("not_as_described", "The item is not what the listing showed. It is a cheaper model.", True, True),
]

EVIDENCE = [
    "none provided",
    "signed delivery proof attached",
    "customer agreed to terms at checkout",
    "refund already issued by merchant",
]

FIELDS = [
    "dispute_id", "customer_id", "amount_usd", "merchant", "category",
    "days_since_transaction", "customer_reason", "customer_narrative",
    "delivery_confirmed", "three_ds_authenticated", "prior_disputes_90d",
    "merchant_evidence", "label",
]


def generate_rows(count: int = 40, seed: int = 7) -> List[Dict[str, Any]]:
    rng = random.Random(seed)
    rows: List[Dict[str, Any]] = []
    for i in range(1, count + 1):
        dtype, narrative, delivered, three_ds = rng.choice(CASES)
        category = rng.choice(list(MERCHANTS))
        merchant = rng.choice(MERCHANTS[category])
        amount = rng.choice([19.99, 42.50, 59.00, 89.99, 120.00, 245.00, 480.00, 899.00, 1450.00, 2300.00])
        days = rng.choice([5, 12, 20, 33, 47, 70, 95, 118, 135])
        prior = rng.choice([0, 0, 0, 1, 1, 2, 4])
        evidence = rng.choice(EVIDENCE)
        rows.append({
            "dispute_id": f"D-{1000 + i}",
            "customer_id": f"C-{rng.randint(100, 160)}",
            "amount_usd": amount,
            "merchant": merchant,
            "category": category,
            "days_since_transaction": days,
            "customer_reason": dtype,
            "customer_narrative": narrative,
            "delivery_confirmed": delivered,
            "three_ds_authenticated": three_ds,
            "prior_disputes_90d": prior,
            "merchant_evidence": evidence,
        })
    for r in rows:
        r["label"] = label_case(r)
    return rows


def write_csv(path: str, count: int = 40, seed: int = 7) -> List[Dict[str, Any]]:
    rows = generate_rows(count, seed)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return rows
