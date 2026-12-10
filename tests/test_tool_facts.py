
"""The lookup tools must give the model the same decision facts as disputes.csv, for every case.

Single-shot mode puts the disputes.csv row in the prompt. Agent mode gives only ids and the claim, and the
model calls get_transaction and get_dispute_history. If a fact that a policy rule uses is missing, renamed or
different in the tool output, the two modes are not comparable.
"""
import csv
from pathlib import Path

from dispute_triage.labels import label_case
from dispute_triage.tools import LookupStore, run_tool

ROOT = Path(__file__).resolve().parent.parent
DATA = str(ROOT / "data")

# Fields used by the policy rules P1 to P9.
DECISION_FACTS = ["amount_usd", "days_since_transaction", "three_ds_authenticated", "merchant_evidence"]


def cases():
    with open(ROOT / "data" / "disputes.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def tool_facts(store, case, pass_dispute_id=True):
    ids = store.ids_for_dispute(case["dispute_id"])
    txn = run_tool(store, "get_transaction", {"transaction_id": ids["transaction_id"]})["transaction"]
    args = {"customer_id": case["customer_id"]}
    if pass_dispute_id:
        args["dispute_id"] = case["dispute_id"]
    hist = run_tool(store, "get_dispute_history", args)
    facts = {k: txn[k] for k in DECISION_FACTS}
    facts["customer_reason"] = case["customer_reason"]  # the claim is in the agent prompt itself
    if "history" in hist:
        facts["prior_disputes_90d"] = hist["history"]["prior_disputes_90d"]
    else:
        facts["prior_disputes_90d"] = None
        facts["history_by_dispute"] = hist["history_by_dispute"]
    return facts


def test_tool_outputs_carry_the_same_decision_facts_as_disputes_csv():
    store = LookupStore(DATA)
    rows = cases()
    assert len(rows) == 40
    for case in rows:
        facts = tool_facts(store, case)
        for k in DECISION_FACTS:
            assert facts[k] == case[k], (case["dispute_id"], k)
        assert facts["prior_disputes_90d"] == case["prior_disputes_90d"], case["dispute_id"]
        assert label_case(facts) == case["label"], case["dispute_id"]


def test_history_without_dispute_id_is_ambiguous_for_some_customers():
    """Documents a known ambiguity: a customer can have several disputes with different prior counts."""
    store = LookupStore(DATA)
    ambiguous = []
    for case in cases():
        facts = tool_facts(store, case, pass_dispute_id=False)
        if facts["prior_disputes_90d"] is None:
            counts = {h["prior_disputes_90d"] for h in facts["history_by_dispute"]}
            if len(counts) > 1:
                ambiguous.append(case["dispute_id"])
    assert "D-1032" in ambiguous
