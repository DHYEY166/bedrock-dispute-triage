"""Export a run in a layout that Amazon Quick can read, and build the review queue.

Layout under one prefix (the same keys are used on disk and in S3):

  results/run_id=<RUN_ID>/results.csv           one row per case, one file per run
  review_queue/run_id=<RUN_ID>/review_queue.csv cases a person should look at
  summaries/run_id=<RUN_ID>/run_summary.json    totals for the run
  manifests/results_manifest.json               Quick Sight manifest for results/ (only with --s3-bucket)
  manifests/review_queue_manifest.json          Quick Sight manifest for review_queue/ (only with --s3-bucket)
  quick_pack/run_id=<RUN_ID>/quick_pack.xlsx    the two Quick pack files, only uploaded to S3 with --s3-bucket
  quick_pack/run_id=<RUN_ID>/dashboard.pdf      (locally they live in out/quick_pack/<run_id>/)
  policy/policy.md                              the policy used, for a Quick Space

Each folder holds one kind of file with the same columns in every run, because a
Quick Sight manifest needs that. Files are UTF-8 CSV without a byte order mark.
"""
from __future__ import annotations

import csv
import io
import json
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

from dispute_triage.evaluate import _truthy, compute_metrics, predicted
from dispute_triage.triage import RESULT_FIELDS

DEFAULT_PREFIX = "dispute-triage"
DEFAULT_REVIEW_THRESHOLD = 0.7

# Columns for results/. Booleans are 1 or 0 so a dashboard can average them.
# The case columns in the middle are whatever the input CSV has, minus the label.
_HEAD = ["run_id", "run_timestamp", "backend", "model_id"]
_RESULT_TAIL = [
    "decision", "confidence", "policy_clause", "reason", "missing_info",
    "label", "is_correct", "valid_json", "repaired", "attempts",
    "input_tokens", "output_tokens", "cost_usd", "latency_ms",
    "uncached_input_tokens", "cache_read_tokens", "cache_write_tokens",
    "needs_review", "review_reason",
    "tools_mode", "tool_calls", "tools_used", "tool_turns", "evidence", "tool_cap_hit",
    "extracted_facts", "quote_problems", "rule_decision", "rule_id", "checker_agrees", "checker_retry", "route",
]
_REVIEW_HEAD = ["run_id", "run_timestamp"]
_REVIEW_TAIL = ["decision", "confidence", "policy_clause", "reason", "missing_info", "review_reason"]


def case_columns(rows: Sequence[Mapping[str, Any]]) -> List[str]:
    """The columns that came from the input CSV: everything the triage step did not add."""
    if not rows:
        return []
    added = set(RESULT_FIELDS) | {"label"}
    return [k for k in rows[0].keys() if k not in added]


def export_fields(case_cols: Sequence[str]) -> List[str]:
    return _HEAD + list(case_cols) + _RESULT_TAIL


def review_fields(case_cols: Sequence[str]) -> List[str]:
    return _REVIEW_HEAD + list(case_cols) + _REVIEW_TAIL


def new_run_id(now: Optional[datetime] = None) -> str:
    now = now or datetime.now(timezone.utc)
    return f"{now:%Y%m%dT%H%M%SZ}-{secrets.token_hex(2)}"


def review_reason(row: Mapping[str, Any], threshold: float) -> str:
    """Why a case needs a person, or an empty string if it does not."""
    reasons = []
    if not _truthy(row.get("valid_json", "true")):
        reasons.append("invalid_output")
    else:
        conf = row.get("confidence", "")
        if conf == "" or conf is None:
            reasons.append("no_confidence")
        else:
            try:
                if float(conf) < threshold:
                    reasons.append("low_confidence")
            except (TypeError, ValueError):
                reasons.append("no_confidence")
    if str(row.get("route", "")).strip() == "human_review":
        reasons.append("checker_human_review")
    return ";".join(reasons)


def _flag(v: Any) -> str:
    return "1" if _truthy(v) else "0"


def export_row(row: Mapping[str, Any], run_id: str, run_ts: str, reason: str, fields: Sequence[str]) -> Dict[str, Any]:
    has_label = bool(str(row.get("label", "")).strip())
    out = {k: row.get(k, "") for k in fields}
    out.update({
        "run_id": run_id,
        "run_timestamp": run_ts,
        "is_correct": ("1" if predicted(dict(row)) == row["label"] else "0") if has_label else "",
        "valid_json": _flag(row.get("valid_json", "true")),
        "repaired": _flag(row.get("repaired", "false")),
        "needs_review": "1" if reason else "0",
        "review_reason": reason,
    })
    for name in ("checker_agrees", "checker_retry"):
        if str(row.get(name, "")).strip():
            out[name] = _flag(row[name])
    return out


def _one_line(v: Any) -> Any:
    """Keep each record on one line so every CSV reader agrees on the row count."""
    return v.replace("\r", " ").replace("\n", " ") if isinstance(v, str) else v


def _csv_bytes(fields: Sequence[str], rows: Sequence[Mapping[str, Any]]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(fields), extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows({k: _one_line(v) for k, v in r.items()} for r in rows)
    return buf.getvalue().encode("utf-8")  # no BOM


def build_manifest(bucket: str, prefix: str, folder: str) -> Dict[str, Any]:
    """A Quick Sight manifest that reads every CSV under one folder of the layout."""
    base = f"s3://{bucket}/{prefix.strip('/')}/{folder}/" if prefix.strip("/") else f"s3://{bucket}/{folder}/"
    return {
        "fileLocations": [{"URIPrefixes": [base]}],
        "globalUploadSettings": {
            "format": "CSV",
            "delimiter": ",",
            "textqualifier": '"',
            "containsHeader": "true",
        },
    }


def build_export(
    rows: Sequence[Mapping[str, Any]],
    policy_text: str,
    run_id: str,
    run_ts: str,
    bucket: str = "YOUR_BUCKET",
    prefix: str = DEFAULT_PREFIX,
    threshold: float = DEFAULT_REVIEW_THRESHOLD,
    include_manifests: bool = False,
    region: Optional[str] = None,
) -> Dict[str, bytes]:
    """Return {relative key: file bytes} for one run.

    Quick Sight manifests are only written when include_manifests is True (the S3 / Enterprise path).
    """
    cols = case_columns(rows)
    out_fields, queue_fields = export_fields(cols), review_fields(cols)
    export_rows: List[Dict[str, Any]] = []
    review_rows: List[Dict[str, Any]] = []
    for row in rows:
        reason = review_reason(row, threshold)
        export_rows.append(export_row(row, run_id, run_ts, reason, out_fields))
        if reason:
            r = {k: row.get(k, "") for k in queue_fields}
            r.update({"run_id": run_id, "run_timestamp": run_ts, "review_reason": reason})
            review_rows.append(r)

    metrics = compute_metrics(rows)
    summary = {
        "run_id": run_id,
        "run_timestamp": run_ts,
        "backends": metrics["backends"],
        "model_ids": metrics["model_ids"],
        "rows": metrics["n_rows"],
        "labeled_rows": metrics["n_labeled"],
        "accuracy": metrics["accuracy"],
        "valid_json_rate": metrics["valid_rate"],
        "repaired_rows": metrics["n_repaired"],
        "input_tokens": metrics["input_tokens"],
        "output_tokens": metrics["output_tokens"],
        "cost_usd": metrics["cost_total"],
        "latency_p50_ms": metrics["latency_p50_ms"],
        "latency_p95_ms": metrics["latency_p95_ms"],
        "review_threshold": threshold,
        "review_queue_rows": len(review_rows),
        "decision_mix": metrics["decision_mix"],
    }
    if region:
        summary["region"] = region

    files: Dict[str, bytes] = {
        f"results/run_id={run_id}/results.csv": _csv_bytes(out_fields, export_rows),
        f"summaries/run_id={run_id}/run_summary.json": (json.dumps(summary, indent=2) + "\n").encode("utf-8"),
        "policy/policy.md": policy_text.encode("utf-8"),
    }
    if include_manifests:
        files["manifests/results_manifest.json"] = (json.dumps(build_manifest(bucket, prefix, "results"), indent=2) + "\n").encode("utf-8")
        files["manifests/review_queue_manifest.json"] = (json.dumps(build_manifest(bucket, prefix, "review_queue"), indent=2) + "\n").encode("utf-8")
    # No file when nothing is flagged. A header-only file adds nothing for the dashboard.
    if review_rows:
        files[f"review_queue/run_id={run_id}/review_queue.csv"] = _csv_bytes(queue_fields, review_rows)
    return files


def write_local(files: Mapping[str, bytes], out_dir: str) -> List[str]:
    import os

    written = []
    for key, data in files.items():
        path = os.path.join(out_dir, *key.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        written.append(path)
    return written


_CONTENT_TYPES = {
    ".csv": "text/csv", ".json": "application/json", ".md": "text/markdown", ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def upload_s3(files: Mapping[str, bytes], bucket: str, prefix: str, client: Any) -> List[str]:
    """Upload with s3:PutObject. Returns the s3:// URIs."""
    uris = []
    base = prefix.strip("/")
    for key, data in files.items():
        full_key = f"{base}/{key}" if base else key
        ext = "." + key.rsplit(".", 1)[-1]
        client.put_object(
            Bucket=bucket,
            Key=full_key,
            Body=data,
            ContentType=_CONTENT_TYPES.get(ext, "application/octet-stream"),
        )
        uris.append(f"s3://{bucket}/{full_key}")
    return uris
