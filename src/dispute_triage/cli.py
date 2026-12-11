"""Command line interface: triage, eval, run, generate-data."""
from __future__ import annotations

import argparse
import csv
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from dispute_triage import __version__
from dispute_triage.backends import (
    Backend,
    BedrockBackend,
    CredentialsSetupError,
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
from dispute_triage.agent import AGENT_SYSTEM, DEFAULT_MAX_TOOL_TURNS, run_agent_triage
from dispute_triage.policy_engine import PolicyConfigError, load_rules
from dispute_triage.raw_log import RawLog
from dispute_triage.tools import LookupStore

log = logging.getLogger("dispute_triage")


def _add_triage_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--input", "--cases", dest="input", default="data/disputes.csv", help="cases CSV (default: %(default)s)")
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
    p.add_argument("--no-tools", action="store_true",
                   help="old single-shot mode: the full case is in the prompt and the model calls no lookup tools")
    p.add_argument("--max-tool-turns", type=int, default=DEFAULT_MAX_TOOL_TURNS,
                   help="max rounds of lookup tool calls per case in agent mode (default: %(default)s)")
    p.add_argument("--data-dir", default="data", help="folder with the synthetic lookup tables (default: %(default)s)")
    p.add_argument("--no-checker", action="store_true",
                   help="do not extract facts or check the decision against the policy rules (old behavior)")
    p.add_argument("--no-raw-log", action="store_true", help="do not save the raw model replies to out/raw_replies/")
    p.add_argument("--review-threshold", type=float, default=DEFAULT_REVIEW_THRESHOLD,
                   help="confidence below this goes to the review queue (default: %(default)s)")
    p.add_argument("--export-dir", default="out/export", help="local export folder for Amazon Quick (default: %(default)s)")
    p.add_argument("--s3-bucket", help="also upload the export, manifests and Quick pack to this S3 bucket "
                                      "(only useful with a console-provisioned Quick account; not allowed with --mock)")
    p.add_argument("--no-dashboard", action="store_true", help="skip the HTML dashboard, the PNG charts and the Quick pack")
    p.add_argument("--no-png", action="store_true", help="skip the PNG charts (the HTML dashboard and PDF are still made)")
    p.add_argument("--open", action="store_true", help="open the Quick pack folder and the Amazon Quick sign-in page")
    p.add_argument("--s3-prefix", default=DEFAULT_PREFIX, help="S3 key prefix (default: %(default)s)")


def _add_eval_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--results", default="out/results.csv", help="results CSV (default: %(default)s)")
    p.add_argument("--report", default="out/eval_report.md", help="Markdown report (default: %(default)s)")
    p.add_argument("--limit", type=int, help="score only the first N labeled rows")
    p.add_argument("--only", help="comma separated dispute ids")
    p.add_argument("--review-threshold", type=float, default=0.7,
                   help="confidence threshold used for the confident errors count (default: %(default)s)")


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

    d = sub.add_parser("dashboard", help="build the dashboard and Quick pack from runs already in the export folder")
    d.add_argument("--export-dir", default="out/export", help="export folder with results/run_id=... (default: %(default)s)")
    d.add_argument("--out-base", default=None, help="where dashboard/ and quick_pack/ go (default: the parent of --export-dir)")
    d.add_argument("--policy", default="data/policy.md", help="policy text for the Quick pack (default: %(default)s)")
    d.add_argument("--run-id", help="which run to show (default: the latest)")
    d.add_argument("--region", help="Bedrock Region to show for runs that did not record one, for example us-east-1")
    d.add_argument("--no-png", action="store_true", help="skip the PNG charts")
    d.add_argument("--open", action="store_true", help="open the Quick pack folder and the Amazon Quick sign-in page")

    ap_ = sub.add_parser("app", help="open the interactive app (needs the ui extra: pip install -e \".[ui]\")")
    ap_.add_argument("--export-dir", default="out",
                     help="folder with runs, searched below too (default: %(default)s)")
    ap_.add_argument("--data-dir", help="folder with the cases and policy files (default: the repo data folder)")
    ap_.add_argument("--port", type=int, default=8501, help="port for the app (default: %(default)s)")
    ap_.add_argument("--no-browser", action="store_true", help="do not open a browser window")

    mc = sub.add_parser("mcp", help="run the local MCP server (stdio) for the Amazon Quick desktop app")
    mc.add_argument("--export-dir", help="export folder with the runs (default out/export)")
    mc.add_argument("--cases", help="cases CSV used by the run_triage tool (default data/disputes.csv)")
    mc.add_argument("--policy", help="policy file (default data/policy.md)")

    qc = sub.add_parser("quick-connect", help="print the MCP config for the Quick desktop app and copy it to the clipboard")
    qc.add_argument("--export-dir", default="out/export", help="export folder the MCP server reads (default: %(default)s)")
    qc.add_argument("--repo-dir", default=".", help="repo folder that holds data/ (default: current folder)")
    qc.add_argument("--write", metavar="FILE", help="also save the config to FILE, for the Import option in Quick")
    qc.add_argument("--profile", help="AWS profile name to put in the config env as AWS_PROFILE "
                    "(default: the AWS_PROFILE set in this shell, if any)")

    g = sub.add_parser("generate-data", help="write the synthetic cases with rule-based labels")
    g.add_argument("--output", default="data/disputes.csv")
    g.add_argument("--count", type=int, default=40)
    g.add_argument("--seed", type=int, default=7)
    return ap


def _read_cases(path: str) -> List[dict]:
    """Read the cases CSV. A short row gets empty values. Extra values past the header are dropped."""
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    clean = []
    for i, row in enumerate(rows, start=2):
        if None in row:
            log.warning("cases file line %d has more values than the header. The extra values are ignored.", i)
        clean.append({k: ("" if v is None else v) for k, v in row.items() if k is not None})
    return clean


def _write_rows(path: str, rows: Sequence[dict]) -> None:
    """Write result rows. The columns are every key seen, in first-seen order, so uneven rows still fit."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fields: List[str] = []
    for r in rows:
        fields += [k for k in r if k not in fields]
    if "label" in fields:  # keep the label last, as in each row
        fields = [k for k in fields if k != "label"] + ["label"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, restval="")
        w.writeheader()
        w.writerows(rows)


def _write_traces(results_paths, run_id: str, traces: Dict[str, List[dict]]) -> str:
    """Save the per-case tool trace (each tool call with its input and result) next to results.csv
    and in the run folder of the export, so the MCP server can read it."""
    import json
    if isinstance(results_paths, str):
        results_paths = [results_paths]
    first = ""
    for results_path in results_paths:
        folder = os.path.join(os.path.dirname(os.path.abspath(results_path)), "tool_traces")
        _write_trace_folder(folder, run_id, traces)
        first = first or os.path.join(folder, "latest.json")
    print(f"wrote tool traces to {first}")
    return first


def _write_trace_folder(folder: str, run_id: str, traces: Dict[str, List[dict]]) -> None:
    import json
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{run_id}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"run_id": run_id, "synthetic": True, "traces": traces}, f, indent=2, default=str)
    latest = os.path.join(folder, "latest.json")
    with open(latest, "w", encoding="utf-8") as f:
        json.dump({"run_id": run_id, "synthetic": True, "traces": traces}, f, indent=2, default=str)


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

    try:
        backend: Backend = MockBackend() if args.mock else BedrockBackend(settings)
    except CredentialsSetupError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2, [], ""
    if args.mock:
        log.warning("MOCK mode: no AWS calls. Decisions come from a rule script, not from Ergo.")
    else:
        log.info("model %s in %s, %d cases", settings.model_id, settings.region, len(cases))

    rules = None
    if not args.no_checker:
        try:
            rules = load_rules()
        except PolicyConfigError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2, [], ""

    started = datetime.now(timezone.utc)
    run_id = new_run_id(started)
    raw_log = None
    if not args.no_raw_log:
        raw_path = os.path.join(os.path.dirname(os.path.abspath(args.output)), "raw_replies", f"{run_id}.jsonl")
        raw_log = RawLog(raw_path)
        log.info("raw model replies go to %s", raw_path)
    try:
        decisions = [d.strip() for d in args.decisions.split(",") if d.strip()] if args.decisions else None
        if args.no_tools:
            rows = run_triage(backend, policy, cases, workers=args.workers,
                              decisions=decisions, system=args.system or SYSTEM, checker=rules, raw_log=raw_log)
        else:
            store = LookupStore(args.data_dir, fallback_policy=policy)
            traces: Dict[str, Any] = {}
            rows = run_agent_triage(backend, policy, cases, store, max_tool_turns=args.max_tool_turns,
                                    workers=args.workers, decisions=decisions,
                                    system=args.system or AGENT_SYSTEM, traces=traces, checker=rules,
                                    raw_log=raw_log)
            _write_traces([args.output, os.path.join(args.export_dir, "results", f"run_id={run_id}", "x.csv")],
                          run_id, traces)
    except FatalBackendError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1, [], ""

    _write_rows(args.output, rows)
    print(f"wrote {len(rows)} rows to {args.output}")

    files = build_export(
        rows, policy, run_id, started.isoformat(timespec="seconds"),
        bucket=args.s3_bucket or "YOUR_BUCKET", prefix=args.s3_prefix,
        threshold=args.review_threshold,
        include_manifests=bool(args.s3_bucket),
        region=None if args.mock else settings.region,
    )
    paths = write_local(files, args.export_dir)
    queue_n = sum(1 for k in files if k.startswith("review_queue/") and k.endswith(".csv"))
    flagged = sum(1 for r in rows if _flagged(r, args.review_threshold))
    print(f"wrote Quick export ({len(paths)} files) to {args.export_dir}, run id {run_id}")
    print(f"review queue: {flagged} of {len(rows)} cases" + ("" if queue_n else " (no file written)"))

    base = os.path.dirname(os.path.abspath(args.export_dir))
    pack_files: Dict[str, bytes] = {}
    if not args.no_dashboard:
        try:
            res = make_outputs(base, args.export_dir, policy, run_id, png=not args.no_png)
            pack_files = res["pack_files"]
            print_next_steps(res)
            if args.open:
                open_for_user(res["pack"]["dir"])
        except Exception as e:  # the results are written. A dashboard problem must not lose them.
            print(f"warning: dashboard or Quick pack failed: {e}", file=sys.stderr)

    if args.s3_bucket:
        import boto3

        files.update(pack_files)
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


def cmd_eval(results: str, report: str, limit: Optional[int], only: Optional[str], run_id: str = "",
            review_threshold: float = 0.7) -> int:
    if not os.path.exists(results):
        print(f"error: results file not found: {results}", file=sys.stderr)
        return 2
    rows = select_rows(load_results(results), limit, only)
    if not rows:
        print("error: no rows to score", file=sys.stderr)
        return 2
    metrics = compute_metrics(rows, review_threshold)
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



QUICK_URL = "https://aws.com/quick"


def make_outputs(base: str, export_dir: str, policy: str, run_id: Optional[str], png: bool = True,
                 region: Optional[str] = None) -> Dict[str, object]:
    """Build the HTML dashboard, PNG charts and the Quick pack for one run."""
    from dispute_triage.dashboard import generate_dashboard, kaleido_session, load_runs, pick_run
    from dispute_triage.quickpack import build_quick_pack, pack_s3_files

    with kaleido_session():
        return _make_outputs(base, export_dir, policy, run_id, png, region)


def _make_outputs(base: str, export_dir: str, policy: str, run_id: Optional[str], png: bool,
                  region: Optional[str] = None) -> Dict[str, object]:
    from dispute_triage.dashboard import generate_dashboard, load_runs, pick_run
    from dispute_triage.quickpack import build_quick_pack, pack_s3_files

    dash = generate_dashboard(export_dir, out_dir=os.path.join(base, "dashboard"), run_id=run_id, png=png,
                              region=region)
    runs = load_runs(export_dir, region=region)
    run = pick_run(runs, dash["run_id"])
    pack = build_quick_pack(base, run, runs, policy)
    return {"dashboard": dash, "pack": pack, "pack_files": pack_s3_files(pack, run.run_id)}


def print_next_steps(res: Dict[str, object]) -> None:
    dash = res["dashboard"]  # type: ignore[index]
    pack = res["pack"]  # type: ignore[index]
    print(f"wrote dashboard to {dash['html']}" + (f" and {len(dash['pngs'])} PNG charts" if dash["pngs"] else ""))
    if dash["png_failed"]:
        print("warning: PNG export failed for: " + ", ".join(dash["png_failed"]), file=sys.stderr)
    print(f"Quick pack: {pack['dir']}")
    pack_dir = pack["dir"]
    print("Connect Quick: run `dispute-triage quick-connect` (see docs/quick-setup.md). "
          f"Browser-only? Drag the two files in {pack_dir}/.")


def open_for_user(folder: str) -> None:
    import webbrowser

    try:
        webbrowser.open(Path(os.path.abspath(folder)).as_uri())
    except Exception as e:
        print(f"warning: could not open the folder: {e}", file=sys.stderr)
    try:
        webbrowser.open(QUICK_URL)
    except Exception as e:
        print(f"warning: could not open {QUICK_URL}: {e}", file=sys.stderr)


def cmd_dashboard(args: argparse.Namespace) -> int:
    export_dir = args.export_dir
    base = args.out_base or os.path.dirname(os.path.abspath(export_dir))
    policy = ""
    if os.path.exists(args.policy):
        with open(args.policy, encoding="utf-8") as f:
            policy = f.read()
    try:
        res = make_outputs(base, export_dir, policy, args.run_id, png=not args.no_png, region=args.region)
    except (FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print_next_steps(res)
    if args.open:
        open_for_user(res["pack"]["dir"])  # type: ignore[index]
    return 0


def streamlit_installed() -> bool:
    import importlib.util

    return importlib.util.find_spec("streamlit") is not None


def launch_app(cmd: List[str], env: Dict[str, str]) -> int:
    import subprocess

    try:
        return subprocess.call(cmd, env=env)
    except KeyboardInterrupt:
        return 0


def cmd_app(args: argparse.Namespace) -> int:
    """Start the interactive app with Streamlit, using the same colors as the dashboard."""
    if not streamlit_installed():
        print('error: the app needs Streamlit. Install it with: pip install -e ".[ui]"', file=sys.stderr)
        return 2
    from dispute_triage import theme

    script = Path(__file__).resolve().parent / "webapp" / "entry.py"
    cmd = [sys.executable, "-m", "streamlit", "run", str(script),
           "--server.port", str(args.port), "--server.headless", "true" if args.no_browser else "false",
           "--browser.gatherUsageStats", "false",
           "--theme.primaryColor", theme.ACCENT, "--theme.backgroundColor", theme.BG,
           "--theme.secondaryBackgroundColor", theme.SURFACE, "--theme.textColor", theme.INK,
           "--theme.font", "sans serif"]
    env = dict(os.environ)
    env["DISPUTE_TRIAGE_EXPORT_DIR"] = str(Path(args.export_dir).resolve())
    if args.data_dir:
        env["DISPUTE_TRIAGE_DATA_DIR"] = str(Path(args.data_dir).resolve())
    print(f"starting the app on http://localhost:{args.port}. Press Ctrl+C to stop.")
    return launch_app(cmd, env)


def silence_chart_logs() -> None:
    """Hide the INFO chatter from the PNG export (kaleido, choreographer, logistro)."""
    import warnings

    for name in ("kaleido", "choreographer", "logistro", "chrome_wrapper"):
        logging.getLogger(name).setLevel(logging.WARNING)
    warnings.filterwarnings("ignore", message="The kopts argument is ignored")


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stderr)
    silence_chart_logs()
    args = build_parser().parse_args(argv)

    if args.command == "app":
        return cmd_app(args)
    if args.command == "mcp":
        from dispute_triage.mcp_server import serve

        serve(args.export_dir, args.cases, args.policy)
        return 0
    if args.command == "quick-connect":
        from dispute_triage.quickconnect import quick_connect

        quick_connect(args.repo_dir, args.export_dir, write_to=args.write, profile=getattr(args, "profile", None))
        return 0
    if args.command == "dashboard":
        return cmd_dashboard(args)
    if args.command == "generate-data":
        rows = write_csv(args.output, args.count, args.seed)
        print(f"wrote {len(rows)} synthetic disputes with labels to {args.output}")
        return 0
    if args.command == "triage":
        code, _, _ = cmd_triage(args)
        return code
    if args.command == "eval":
        return cmd_eval(args.results, args.report, args.limit, args.only,
                       review_threshold=getattr(args, "review_threshold", 0.7))
    if args.command == "run":
        code, rows, run_id = cmd_triage(args)
        if code != 0 and not rows:
            return code
        eval_code = cmd_eval(args.output, args.report, None, None, run_id, review_threshold=args.review_threshold)
        return code or eval_code
    return 2
