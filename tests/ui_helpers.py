"""Shared helpers for the interactive app tests."""
import csv
import json
from pathlib import Path

from conftest import ROOT, dispute_rows, holdout_rows
from dispute_triage.cli import main

RUN_TS = "2026-12-11T05:03:33+00:00"


def judgments():
    """Case id -> {fact name: value} for all cases, from the saved extraction fixtures."""
    out = {}
    for name in ("judgment_facts_40.json", "judgment_facts_holdout.json"):
        data = json.loads((ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8"))
        for cid, facts in data.items():
            out[cid] = {k: v["value"] for k, v in facts.items()}
    return out


def all_cases():
    return [dict(r) for r in dispute_rows() + holdout_rows()]


def mock_run(base, name, cases_path=None, tools=True, limit=None):
    """Run the offline mock pipeline into base/name/export and return that export folder."""
    base = Path(base)
    export = base / name / "export"
    args = ["triage", "--input", str(cases_path or ROOT / "data" / "disputes.csv"),
            "--policy", str(ROOT / "data" / "policy.md"), "--data-dir", str(ROOT / "data"),
            "--output", str(base / name / "results.csv"), "--export-dir", str(export),
            "--no-dashboard", "--no-raw-log", "--mock"]
    if not tools:
        args.append("--no-tools")
    if limit:
        args += ["--limit", str(limit)]
    assert main(args) == 0
    return export


def read_results(export):
    folder = next((Path(export) / "results").iterdir())
    with open(folder / "results.csv", encoding="utf-8", newline="") as f:
        return folder, list(csv.DictReader(f))


def copy_run_with_changes(export, new_run_id, changes):
    """Copy the only run of an export folder as a new run in the same folder.

    changes: {row position: new decision}. Returns the new run folder.
    """
    folder, rows = read_results(export)
    new_folder = folder.parent / f"run_id={new_run_id}"
    new_folder.mkdir()
    for pos, decision in changes.items():
        rows[pos]["decision"] = decision
    for r in rows:
        r["run_id"] = new_run_id
    with open(new_folder / "results.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    return new_folder


def make_row(i, **kw):
    row = {
        "run_id": "R1", "run_timestamp": RUN_TS, "backend": "bedrock", "model_id": "us.amazon.ergo-1.0",
        "dispute_id": f"X-{i}", "customer_id": f"C-{i}", "amount_usd": "50.0", "merchant": "VoltMart",
        "category": "electronics", "days_since_transaction": "10", "customer_reason": "item_not_received",
        "customer_narrative": "It never arrived.", "delivery_confirmed": "False", "three_ds_authenticated": "True",
        "prior_disputes_90d": "0", "merchant_evidence": "none provided",
        "decision": "auto_credit", "confidence": "0.9", "policy_clause": "P2", "reason": "Small amount.",
        "missing_info": "", "label": "auto_credit", "is_correct": "1", "valid_json": "1", "repaired": "0",
        "attempts": "1", "input_tokens": "1500", "output_tokens": "500", "cost_usd": "0.004",
        "latency_ms": "3000", "needs_review": "0", "review_reason": "", "tools_mode": "single_shot",
        "extracted_facts": json.dumps({"same_order_duplicate": {"value": "no", "quote": None, "source": None},
                                       "signed_delivery_proof": {"value": "no", "quote": None, "source": None}}),
        "quote_problems": "", "rule_decision": "auto_credit", "rule_id": "P2", "checker_agrees": "1",
        "checker_retry": "0", "route": "accept", "error": "",
    }
    row.update(kw)
    return row
