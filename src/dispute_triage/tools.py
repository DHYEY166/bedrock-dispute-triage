
"""Lookup tools the model can call: transaction, dispute history, merchant profile, policy rule.

All data is SYNTHETIC. The tools only read local CSV files under data/.
"""
from __future__ import annotations

import csv
import glob
import os
import re
from typing import Any, Dict, List, Optional

TOOL_NAMES = ["get_transaction", "get_dispute_history", "get_merchant_profile", "get_policy_rule"]


def _read(path: str) -> List[Dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class LookupStore:
    """Loads the synthetic lookup tables from a data folder."""

    def __init__(self, data_dir: str = "data", fallback_policy: str = ""):
        self.data_dir = data_dir
        self.fallback_policy = fallback_policy  # used when the folder has no policy.md
        self._transactions: Optional[List[Dict[str, str]]] = None
        self._history: Optional[List[Dict[str, str]]] = None
        self._merchants: Optional[List[Dict[str, str]]] = None
        self._policy: Optional[str] = None

    def _path(self, name: str) -> Optional[str]:
        """The file for a table: the standard name, or else one file named like <stem>_<set>.csv
        (for example dispute_history_holdout.csv in data/holdout)."""
        path = os.path.join(self.data_dir, name)
        if os.path.exists(path):
            return path
        stem = name[:-len(".csv")]
        others = sorted(glob.glob(os.path.join(glob.escape(self.data_dir), f"{stem}_*.csv")))
        return others[0] if others else None

    def _load(self, attr: str, name: str) -> List[Dict[str, str]]:
        if getattr(self, attr) is None:
            path = self._path(name)
            setattr(self, attr, _read(path) if path else [])
        return getattr(self, attr)

    @property
    def transactions(self) -> List[Dict[str, str]]:
        return self._load("_transactions", "transactions.csv")

    @property
    def history(self) -> List[Dict[str, str]]:
        return self._load("_history", "dispute_history.csv")

    @property
    def merchants(self) -> List[Dict[str, str]]:
        return self._load("_merchants", "merchants.csv")

    def policy(self) -> str:
        if self._policy is None:
            path = os.path.join(self.data_dir, "policy.md")
            self._policy = open(path, encoding="utf-8").read() if os.path.exists(path) else self.fallback_policy
        return self._policy

    def ids_for_dispute(self, dispute_id: str) -> Dict[str, str]:
        for t in self.transactions:
            if t["dispute_id"] == dispute_id:
                hist = next((h for h in self.history if h["dispute_id"] == dispute_id), {})
                return {
                    "transaction_id": t["transaction_id"],
                    "customer_id": hist.get("customer_id", ""),
                    "merchant_id": t["merchant_id"],
                }
        return {}


def _need(args: Dict[str, Any], key: str) -> Optional[str]:
    value = args.get(key) if isinstance(args, dict) else None
    if value is None or str(value).strip() == "":
        return None
    return str(value).strip()


def run_tool(store: LookupStore, name: str, args: Any) -> Dict[str, Any]:
    """Run one lookup. Always returns a dict. Errors are returned as {"error": ...}, never raised."""
    if not isinstance(args, dict):
        return {"error": "tool input must be a JSON object"}
    if name == "get_transaction":
        tid = _need(args, "transaction_id")
        if tid is None:
            return {"error": "missing required argument: transaction_id"}
        for t in store.transactions:
            if t["transaction_id"].lower() == tid.lower():
                return {"transaction": t, "source": "data/transactions.csv (synthetic)"}
        return {"error": f"no transaction with id {tid}"}

    if name == "get_dispute_history":
        cid = _need(args, "customer_id")
        did = _need(args, "dispute_id")
        if cid is None and did is None:
            return {"error": "missing required argument: customer_id"}
        rows = [h for h in store.history if (did and h["dispute_id"] == did) or (not did and cid and h["customer_id"] == cid)]
        if not rows:
            return {"error": f"no dispute history for {did or cid}"}
        if len(rows) > 1:
            return {
                "customer_id": cid,
                "note": "This customer has several disputes in the data. Each row is the history at the time of that dispute.",
                "history_by_dispute": rows,
                "source": "data/dispute_history.csv (synthetic)",
            }
        return {"history": rows[0], "source": "data/dispute_history.csv (synthetic)"}

    if name == "get_merchant_profile":
        mid = _need(args, "merchant_id")
        if mid is None:
            return {"error": "missing required argument: merchant_id"}
        for m in store.merchants:
            if m["merchant_id"].lower() == mid.lower():
                return {"merchant": m, "source": "data/merchants.csv (synthetic)"}
        return {"error": f"no merchant with id {mid}"}

    if name == "get_policy_rule":
        rid = _need(args, "rule_id")
        if rid is None:
            return {"error": "missing required argument: rule_id"}
        rid = rid.upper()
        for line in store.policy().splitlines():
            m = re.match(r"\s*-\s*(P\d+)\s+(.*)", line)
            if m and m.group(1) == rid:
                return {"rule_id": rid, "rule": m.group(2).strip()}
        return {"error": f"no policy rule with id {rid}"}

    return {"error": f"unknown tool: {name}"}


def tool_specs() -> List[Dict[str, Any]]:
    """Bedrock Converse toolConfig entries."""
    def spec(name: str, desc: str, props: Dict[str, Any], required: List[str]) -> Dict[str, Any]:
        return {"toolSpec": {"name": name, "description": desc,
                             "inputSchema": {"json": {"type": "object", "properties": props, "required": required}}}}

    return [
        spec("get_transaction",
             "Look up the transaction behind a dispute: amount, merchant, merchant id, MCC, date, days since the "
             "transaction, auth method, 3-D Secure, chip, device and IP country, delivery confirmed, merchant evidence.",
             {"transaction_id": {"type": "string", "description": "Transaction id, for example T-1001"}},
             ["transaction_id"]),
        spec("get_dispute_history",
             "Look up a customer's earlier disputes and their outcomes over 12 months, and the count in the last 90 days. "
             "Pass dispute_id too when you have it, so you get the history at the time of this dispute.",
             {"customer_id": {"type": "string", "description": "Customer id, for example C-123"},
              "dispute_id": {"type": "string", "description": "Dispute id, the dispute_id column of the cases file"}},
             ["customer_id"]),
        spec("get_merchant_profile",
             "Look up a merchant: category, chargeback rate, risk level and refund policy.",
             {"merchant_id": {"type": "string", "description": "Merchant id, for example M-001"}},
             ["merchant_id"]),
        spec("get_policy_rule",
             "Look up the text of one policy rule by its id, for example P3.",
             {"rule_id": {"type": "string", "description": "Rule id, for example P9"}},
             ["rule_id"]),
    ]
