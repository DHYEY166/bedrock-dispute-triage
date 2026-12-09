"""A local MCP server (stdio) so an Amazon Quick chat agent can read the runs and start a run.

Start it with:
  dispute-triage mcp
  python -m dispute_triage.mcp_server

It reads the runs in the export folder. Everything is read-only except run_triage,
which starts a new triage run. Nothing is sent over the network by this server itself.
"""
from __future__ import annotations

import argparse
import io
import json
import logging
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from typing import Any, Dict, List, Optional

from dispute_triage.dashboard import Run, load_runs, mismatches, pick_run, review_queue
from dispute_triage.evaluate import predicted
from dispute_triage.labels import matching_rules

log = logging.getLogger("dispute_triage.mcp")

ENV_EXPORT_DIR = "DISPUTE_TRIAGE_EXPORT_DIR"
ENV_CASES = "DISPUTE_TRIAGE_CASES"
ENV_POLICY = "DISPUTE_TRIAGE_POLICY"

DEFAULT_RUN_LIMIT = 3
MAX_RUN_LIMIT = 50


class Store:
    """Where the server reads runs, cases and the policy."""

    def __init__(self, export_dir: Optional[str] = None, cases: Optional[str] = None, policy: Optional[str] = None):
        self.export_dir = os.path.abspath(export_dir or os.environ.get(ENV_EXPORT_DIR) or "out/export")
        self.cases = os.path.abspath(cases or os.environ.get(ENV_CASES) or "data/disputes.csv")
        self.policy = os.path.abspath(policy or os.environ.get(ENV_POLICY) or "data/policy.md")

    @property
    def base(self) -> str:
        return os.path.dirname(self.export_dir)

    def runs(self) -> List[Run]:
        try:
            return load_runs(self.export_dir)
        except FileNotFoundError:
            return []

    def run(self, run_id: Optional[str]) -> Run:
        runs = self.runs()
        if not runs:
            raise LookupError(f"No runs found in {self.export_dir}. Run: dispute-triage run --mock")
        return pick_run(runs, run_id)


def _case_view(row: Dict[str, str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in row.items():
        out[k] = v
    out["model_decision"] = row.get("decision", "")
    if str(row.get("label", "")).strip():
        out["matches_label"] = predicted(dict(row)) == row["label"]
    return out


def _summary(run: Run) -> Dict[str, Any]:
    m = run.metrics
    return {
        "run_id": run.run_id,
        "run_timestamp_utc": run.timestamp,
        "backend": run.backend,
        "model_id": run.model,
        "mock_run": run.is_mock,
        "cases": m["n"],
        "labeled_cases": m["n_labeled"],
        "accuracy": m["accuracy"],
        "json_validity": m["valid_rate"],
        "review_threshold": run.threshold,
        "review_queue_cases": m["review_n"],
        "total_cost_usd_list_price": m["cost_total"],
        "cost_per_case_usd_list_price": m["cost_per_case"],
        "latency_p50_ms": m["latency_p50"],
        "latency_p95_ms": m["latency_p95"],
        "mismatches": len(mismatches(run)),
        "note": "MOCK RUN: a rule script, not Amazon Ergo. Do not quote as model results." if run.is_mock else "",
    }


def build_server(store: Optional[Store] = None) -> Any:
    from mcp.server.mcpserver import MCPServer

    store = store or Store()
    server = MCPServer(
        name="dispute-triage",
        instructions=(
            "Tools for the dispute triage runs made by the bedrock-dispute-triage project. "
            "Ergo decides, people supervise. Use these tools to read run summaries, the review queue, "
            "single cases and the policy. run_triage starts a new run. Always say if a run is a MOCK run."
        ),
    )

    @server.tool(description="Summary of the latest triage run: accuracy, JSON validity, review queue size, cost, latency.")
    def get_latest_run_summary() -> Dict[str, Any]:
        return _summary(store.run(None))

    @server.tool(description="List all triage runs found in the export folder, oldest first.")
    def list_runs() -> Dict[str, Any]:
        runs = store.runs()
        return {"export_dir": store.export_dir, "count": len(runs), "runs": [
            {"run_id": r.run_id, "run_timestamp_utc": r.timestamp, "backend": r.backend,
             "cases": r.metrics["n"], "accuracy": r.metrics["accuracy"], "mock_run": r.is_mock}
            for r in runs]}

    @server.tool(description="List the cases flagged for a person to review (low confidence or invalid output). "
                            "run_id is optional and defaults to the latest run. limit caps the number of rows.")
    def list_review_queue(run_id: Optional[str] = None, limit: int = 20) -> Dict[str, Any]:
        run = store.run(run_id)
        queue = review_queue(run)
        limit = max(1, min(int(limit), 200))
        return {"run_id": run.run_id, "mock_run": run.is_mock, "review_threshold": run.threshold,
                "total_in_queue": len(queue), "returned": min(limit, len(queue)),
                "cases": [_case_view(r) for r in queue[:limit]]}

    @server.tool(description="Get one case by its id (for example D-1001): the model decision, reason, confidence, "
                            "policy clause, label and whether it is in the review queue. run_id is optional.")
    def get_case(case_id: str, run_id: Optional[str] = None) -> Dict[str, Any]:
        run = store.run(run_id)
        for r in run.rows:
            if r.get("dispute_id") == case_id:
                return {"run_id": run.run_id, "mock_run": run.is_mock, "case": _case_view(r)}
        return {"error": f"case {case_id} not found in run {run.run_id}"}

    @server.tool(description="Explain one case: the case data, the model decision and reason, and the policy rules "
                            "that apply in the policy's rule order, with the rule that decides the label.")
    def explain_case(case_id: str, run_id: Optional[str] = None) -> Dict[str, Any]:
        run = store.run(run_id)
        row = next((r for r in run.rows if r.get("dispute_id") == case_id), None)
        if row is None:
            return {"error": f"case {case_id} not found in run {run.run_id}"}
        rules = matching_rules(row)
        deciding = rules[0]
        return {
            "run_id": run.run_id,
            "mock_run": run.is_mock,
            "case": _case_view(row),
            "rules_that_apply_in_policy_order": rules,
            "rule_that_decides": deciding,
            "checker_label": label_of(row),
            "model_decision": row.get("decision", ""),
            "model_agrees_with_checker": row.get("decision", "") == deciding["outcome"],
            "note": "The checker applies the rule order written in policy.md. It is a guide for a person, not a verdict.",
        }

    @server.tool(description="Return the full policy text, including the rule order.")
    def get_policy() -> Dict[str, Any]:
        if not os.path.exists(store.policy):
            raise ValueError(f"policy file not found: {store.policy}")
        with open(store.policy, encoding="utf-8") as f:
            return {"policy_path": store.policy, "policy": f.read()}

    @server.tool(description=(
        "Start a new triage run and return its summary. limit is required and is capped at "
        f"{MAX_RUN_LIMIT} cases (default {DEFAULT_RUN_LIMIT}). mock=true makes no AWS calls and costs nothing. "
        "mock=false calls Amazon Ergo on Amazon Bedrock and costs money at list price."))
    def run_triage(limit: int = DEFAULT_RUN_LIMIT, mock: bool = True) -> Dict[str, Any]:
        from dispute_triage.cli import main as cli_main

        limit = int(limit)
        if limit < 1:
            raise ValueError("limit must be 1 or more")
        capped = min(limit, MAX_RUN_LIMIT)
        before = {r.run_id for r in store.runs()}
        argv = ["run", "--limit", str(capped),
                "--input", store.cases, "--policy", store.policy,
                "--export-dir", store.export_dir,
                "--output", os.path.join(store.base, "results.csv"),
                "--report", os.path.join(store.base, "eval_report.md"),
                "--no-dashboard"]  # skip charts, PNG and PDF: they start a headless browser, which is slow
        if mock:
            argv.append("--mock")
        sink = io.StringIO()
        with redirect_stdout(sink), redirect_stderr(sink):
            code = cli_main(argv)
        if code != 0:
            raise RuntimeError("the run failed: " + sink.getvalue()[-600:])
        new = [r for r in store.runs() if r.run_id not in before]
        if not new:
            raise RuntimeError("the run finished but no new run was found")
        result = _summary(new[-1])
        result["requested_limit"] = limit
        result["cases_requested_after_cap"] = capped
        if capped < limit:
            result["limit_note"] = f"limit was capped at {MAX_RUN_LIMIT}"
        return result

    return server


def label_of(row: Dict[str, str]) -> str:
    return matching_rules(row)[0]["outcome"]


def serve(export_dir: Optional[str] = None, cases: Optional[str] = None, policy: Optional[str] = None) -> None:
    # stdout is the MCP transport. Logs go to stderr.
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    build_server(Store(export_dir, cases, policy)).run("stdio")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="dispute-triage mcp", description="Local MCP server (stdio) for the triage runs.")
    ap.add_argument("--export-dir", help=f"export folder (env {ENV_EXPORT_DIR}, default out/export)")
    ap.add_argument("--cases", help=f"cases CSV used by run_triage (env {ENV_CASES}, default data/disputes.csv)")
    ap.add_argument("--policy", help=f"policy file (env {ENV_POLICY}, default data/policy.md)")
    args = ap.parse_args(argv)
    serve(args.export_dir, args.cases, args.policy)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
