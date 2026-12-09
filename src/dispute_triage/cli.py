"""Command line interface: triage, eval, run, generate-data."""
from __future__ import annotations

import argparse
import csv
import logging
import os
import sys
from datetime import datetime, timezone
from typing import List, Optional, Sequence, Tuple

from dispute_triage import __version__
from dispute_triage.backends import (
    Backend,
    BedrockBackend,
    FatalBackendError,
    MockBackend,
)
from dispute_triage.config import DEFAULT_MAX_TOKENS, settings_from_env
from dispute_triage.datagen import write_csv
from dispute_triage.evaluate import compute_metrics, load_results, render_report, select_rows
from dispute_triage.export import (
    DEFAULT_PREFIX,
    DEFAULT_REVIEW_THRESHOLD,
    build_export,
    new_run_id,
    upload_s3,
    write_local,
)
from dispute_triage.triage import SYSTEM, run_triage

log = logging.getLogger("dispute_triage")


def _add_triage_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--input", default="data/disputes.csv", help="cases CSV (default: %(default)s)")
    p.add_argument("--policy", default="data/policy.md", help="policy text (default: %(default)s)")
    p.add_argument("--output", default="out/results.csv", help="results CSV (default: %(default)s)")
    p.add_argument("--limit", type=int, help="only the first N cases (cheap smoke test)")
    p.add_argument("--only", help="comma separated dispute ids")
    p.add_argument("--mock", action="store_true", help="no AWS calls. Rule script, not AI. For testing the plumbing.")
    p.add_argument("--region", help="Bedrock Region (env DISPUTE_TRIAGE_REGION, default us-east-1)")
    p.add_argument("--model-id", help="inference profile ID (env DISPUTE_TRIAGE_MODEL_ID, default us.amazon.ergo-1.0)")
    p.add_argument("--max-tokens", type=int, help=f"max output tokens (default {DEFAULT_MAX_TOKENS})")
    p.add_argument("--decisions", help="comma separated allowed decisions (default: the five dispute decisions)")
    p.add_argument("--system", help="replace the system prompt, for another domain")
    p.add_argument("--workers", type=int, default=1, help="parallel requests (default: %(default)s)")
    p.add_argument("--review-threshold", type=float, default=DEFAULT_REVIEW_THRESHOLD,
                   help="confidence below this goes to the review queue (default: %(default)s)")
    p.add_argument("--export-dir", default="out/export", help="local export folder for Amazon Quick (default: %(default)s)")
    p.add_argument("--s3-bucket", help="also upload the export to this S3 bucket (not allowed with --mock)")
    p.add_argument("--s3-prefix", default=DEFAULT_PREFIX, help="S3 key prefix (default: %(default)s)")


def _add_eval_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--results", default="out/results.csv", help="results CSV (default: %(default)s)")
    p.add_argument("--report", default="out/eval_report.md", help="Markdown report (default: %(default)s)")
    p.add_argument("--limit", type=int, help="score only the first N labeled rows")
    p.add_argument("--only", help="comma separated dispute ids")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="dispute-triage", description="Triage disputes with Amazon Ergo on Amazon Bedrock.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    t = sub.add_parser("triage", help="decide each case and write results and the Quick export")
    _add_triage_args(t)

    e = sub.add_parser("eval", help="score a results CSV and write a Markdown report")
    _add_eval_args(e)

    r = sub.add_parser("run", help="triage, then eval")
    _add_triage_args(r)
    r.add_argument("--report", default="out/eval_report.md", help="Markdown report (default: %(default)s)")

    g = sub.add_parser("generate-data", help="write the synthetic cases with rule-based labels")
    g.add_argument("--output", default="data/disputes.csv")
    g.add_argument("--count", type=int, default=40)
    g.add_argument("--seed", type=int, default=7)
    return ap


def _read_cases(path: str) -> List[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _write_rows(path: str, rows: Sequence[dict]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def cmd_triage(args: argparse.Namespace) -> Tuple[int, List[dict], str]:
    if args.mock and args.s3_bucket:
        print("error: --mock results are never uploaded to S3. Remove --s3-bucket.", file=sys.stderr)
        return 2, [], ""
    for label, path in (("cases", args.input), ("policy", args.policy)):
        if not os.path.exists(path):
            print(f"error: {label} file not found: {path}", file=sys.stderr)
            return 2, [], ""

    settings = settings_from_env(region=args.region, model_id=args.model_id, max_tokens=args.max_tokens)
    if settings.max_tokens < DEFAULT_MAX_TOKENS:
        log.warning("max tokens %d is below %d. The Ergo model card recommends 8192 or more.",
                    settings.max_tokens, DEFAULT_MAX_TOKENS)

    cases = select_rows(_read_cases(args.input), args.limit, args.only)
    if not cases:
        print("error: no cases to triage", file=sys.stderr)
        return 2, [], ""
    with open(args.policy, encoding="utf-8") as f:
        policy = f.read()

    backend: Backend = MockBackend() if args.mock else BedrockBackend(settings)
    if args.mock:
        log.warning("MOCK mode: no AWS calls. Decisions come from a rule script, not from Ergo.")
    else:
        log.info("model %s in %s, %d cases", settings.model_id, settings.region, len(cases))

    started = datetime.now(timezone.utc)
    run_id = new_run_id(started)
    try:
        decisions = [d.strip() for d in args.decisions.split(",") if d.strip()] if args.decisions else None
        rows = run_triage(backend, policy, cases, workers=args.workers,
                          decisions=decisions, system=args.system or SYSTEM)
    except FatalBackendError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1, [], ""

    _write_rows(args.output, rows)
    print(f"wrote {len(rows)} rows to {args.output}")

    files = build_export(
        rows, policy, run_id, started.isoformat(timespec="seconds"),
        bucket=args.s3_bucket or "YOUR_BUCKET", prefix=args.s3_prefix,
        threshold=args.review_threshold,
    )
    paths = write_local(files, args.export_dir)
    queue_n = sum(1 for k in files if k.startswith("review_queue/") and k.endswith(".csv"))
    flagged = sum(1 for r in rows if _flagged(r, args.review_threshold))
    print(f"wrote Quick export ({len(paths)} files) to {args.export_dir}, run id {run_id}")
    print(f"review queue: {flagged} of {len(rows)} cases" + ("" if queue_n else " (no file written)"))

    if args.s3_bucket:
        import boto3

        client = boto3.client("s3", region_name=settings.region)
        try:
            uris = upload_s3(files, args.s3_bucket, args.s3_prefix, client)
        except Exception as e:  # report and fail. The local files are still there.
            print(f"error: S3 upload failed: {e}", file=sys.stderr)
            return 1, rows, run_id
        print(f"uploaded {len(uris)} files under s3://{args.s3_bucket}/{args.s3_prefix.strip('/')}/")
    return 0, rows, run_id


def _flagged(row: dict, threshold: float) -> bool:
    from dispute_triage.export import review_reason

    return bool(review_reason(row, threshold))


def cmd_eval(results: str, report: str, limit: Optional[int], only: Optional[str], run_id: str = "") -> int:
    if not os.path.exists(results):
        print(f"error: results file not found: {results}", file=sys.stderr)
        return 2
    rows = select_rows(load_results(results), limit, only)
    if not rows:
        print("error: no rows to score", file=sys.stderr)
        return 2
    metrics = compute_metrics(rows)
    text = render_report(metrics, run_id)
    os.makedirs(os.path.dirname(os.path.abspath(report)), exist_ok=True)
    with open(report, "w", encoding="utf-8") as f:
        f.write(text)
    if metrics["accuracy"] is not None:
        print(f"accuracy: {metrics['correct']}/{metrics['n_labeled']} = {metrics['accuracy']:.0%}")
    if metrics["cost_total"] is not None:
        print(f"cost at list price: ${metrics['cost_total']:.4f}")
    print(f"wrote report to {report}")
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stderr)
    args = build_parser().parse_args(argv)

    if args.command == "generate-data":
        rows = write_csv(args.output, args.count, args.seed)
        print(f"wrote {len(rows)} synthetic disputes with labels to {args.output}")
        return 0
    if args.command == "triage":
        code, _, _ = cmd_triage(args)
        return code
    if args.command == "eval":
        return cmd_eval(args.results, args.report, args.limit, args.only)
    if args.command == "run":
        code, rows, run_id = cmd_triage(args)
        if code != 0 and not rows:
            return code
        eval_code = cmd_eval(args.output, args.report, None, None, run_id)
        return code or eval_code
    return 2
