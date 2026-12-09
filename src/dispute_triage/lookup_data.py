
"""Build the SYNTHETIC lookup tables that the agent's tools read. Deterministic.

transactions.csv      one row per dispute: the transaction behind it
dispute_history.csv   one row per customer: prior disputes over 12 months
merchants.csv         one row per merchant: chargeback rate, category, refund policy

The facts that decide a case (amount, days, 3DS, prior disputes, merchant evidence) are copied
from data/disputes.csv, so the label checker gives the same answer whether the model reads the
case row (single shot) or looks the facts up with tools.
"""
from __future__ import annotations

import csv
import hashlib
import os
import random
from datetime import date, timedelta
from typing import Any, Dict, List

REFERENCE_DATE = date(2026, 12, 1)  # fixed so the files are reproducible

MCC = {
    "electronics": ("5732", "Electronics stores"),
    "travel": ("4722", "Travel agencies and tour operators"),
    "subscription": ("5815", "Digital goods: media, books, movies, music"),
    "grocery": ("5411", "Grocery stores and supermarkets"),
    "services": ("7699", "Repair shops and related services"),
}

MERCHANT_INFO = {
    "VoltMart": ("0.4", "low", "Refund within 30 days if unused."),
    "GadgetBarn": ("1.8", "high", "Refund within 14 days, opened items excluded."),
    "PixelHub": ("0.7", "medium", "Refund within 30 days."),
    "SkyLoom Air": ("0.9", "medium", "Refund depends on the fare rules."),
    "StayNest": ("1.2", "medium", "Refund per the listing cancellation policy."),
    "RoadRunner Rentals": ("0.5", "low", "Refund within 48 hours of booking."),
    "StreamBox": ("0.6", "low", "No refund for a started billing period."),
    "FitPulse App": ("2.1", "high", "No refund after the trial ends."),
    "CloudNotes Pro": ("0.3", "low", "Refund within 7 days."),
    "FreshCart": ("0.2", "low", "Refund or replacement for missing items."),
    "GreenBasket": ("0.3", "low", "Refund or replacement for missing items."),
    "QuickFix Repairs": ("1.6", "high", "Refund only if the repair was not done."),
    "HomeGlow Cleaning": ("0.4", "low", "Refund if cancelled 24 hours before."),
}

OUTCOMES = ["auto_credit", "deny_with_reason", "human_review", "request_info", "escalate_fraud"]


def _rng(key: str) -> random.Random:
    return random.Random(int(hashlib.sha256(key.encode()).hexdigest()[:12], 16))


def merchant_ids(rows: List[Dict[str, Any]]) -> Dict[str, str]:
    names = sorted({r["merchant"] for r in rows})
    return {name: f"M-{i:03d}" for i, name in enumerate(names, 1)}


def build_transactions(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    mids = merchant_ids(rows)
    out = []
    for r in rows:
        rng = _rng("txn-" + r["dispute_id"])
        three_ds = str(r["three_ds_authenticated"])
        if three_ds.lower() == "true":
            auth = "3-D Secure"
        else:
            auth = rng.choice(["card on file", "manual entry", "chip and PIN"])
        chip = "yes" if auth == "chip and PIN" else "no"
        home = "US"
        if r["customer_reason"] == "fraud_unauthorized" and three_ds.lower() != "true" and rng.random() < 0.6:
            device = rng.choice(["NG", "RO", "VN", "BR"])
        else:
            device = home
        ip = device if rng.random() < 0.85 else rng.choice(["US", "CA", "GB"])
        txn_date = REFERENCE_DATE - timedelta(days=int(r["days_since_transaction"]))
        mcc, mcc_name = MCC[r["category"]]
        out.append({
            "transaction_id": "T-" + r["dispute_id"].split("-")[1],
            "dispute_id": r["dispute_id"],
            "merchant_id": mids[r["merchant"]],
            "merchant": r["merchant"],
            "mcc": mcc,
            "mcc_name": mcc_name,
            "amount_usd": r["amount_usd"],
            "transaction_date": txn_date.isoformat(),
            "days_since_transaction": r["days_since_transaction"],
            "auth_method": auth,
            "three_ds_authenticated": three_ds,
            "chip_used": chip,
            "device_country": device,
            "ip_country": ip,
            "delivery_confirmed": r["delivery_confirmed"],
            "merchant_evidence": r["merchant_evidence"],
        })
    return out


def build_history(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    by_dispute = []
    for r in rows:
        rng = _rng("hist-" + r["dispute_id"])
        prior90 = int(r["prior_disputes_90d"])
        extra = rng.choice([0, 0, 1, 2])
        total = prior90 + extra
        outcomes = [rng.choice(OUTCOMES) for _ in range(total)]
        by_dispute.append({
            "dispute_id": r["dispute_id"],
            "customer_id": r["customer_id"],
            "prior_disputes_90d": prior90,
            "prior_disputes_12m": total,
            "outcomes_12m": "; ".join(outcomes),
        })
    return by_dispute


def build_merchants(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    mids = merchant_ids(rows)
    cat = {r["merchant"]: r["category"] for r in rows}
    out = []
    for name in sorted(mids):
        rate, risk, refund = MERCHANT_INFO[name]
        out.append({
            "merchant_id": mids[name],
            "merchant": name,
            "category": cat[name],
            "chargeback_rate_pct": rate,
            "risk_level": risk,
            "refund_policy": refund,
        })
    return out


def _write(path: str, rows: List[Dict[str, Any]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def write_lookup_files(cases_csv: str, out_dir: str) -> Dict[str, str]:
    with open(cases_csv, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    os.makedirs(out_dir, exist_ok=True)
    paths = {
        "transactions": os.path.join(out_dir, "transactions.csv"),
        "dispute_history": os.path.join(out_dir, "dispute_history.csv"),
        "merchants": os.path.join(out_dir, "merchants.csv"),
    }
    _write(paths["transactions"], build_transactions(rows))
    _write(paths["dispute_history"], build_history(rows))
    _write(paths["merchants"], build_merchants(rows))
    return paths
