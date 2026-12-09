import csv
import io
import json
from unittest.mock import MagicMock

from dispute_triage.export import (
    case_columns,
    export_fields,
    review_fields,
    build_export,
    build_manifest,
    new_run_id,
    review_reason,
    upload_s3,
    write_local,
)

RUN_ID = "20261209T120000Z-ab12"
TS = "2026-12-09T12:00:00+00:00"


def result_row(i, confidence="0.9", valid=True, label="auto_credit", decision="auto_credit"):
    return {
        "dispute_id": f"D-{i}", "customer_id": "C-1", "amount_usd": "10", "merchant": "m",
        "category": "c", "days_since_transaction": "5", "customer_reason": "x",
        "customer_narrative": "n", "delivery_confirmed": "True", "three_ds_authenticated": "True",
        "prior_disputes_90d": "0", "merchant_evidence": "none provided",
        "decision": decision, "confidence": confidence, "policy_clause": "P2", "reason": "r",
        "missing_info": "", "valid_json": valid, "repaired": False, "attempts": 1,
        "input_tokens": 100, "output_tokens": 50, "cost_usd": "0.000275", "latency_ms": 321.0,
        "error": "", "backend": "bedrock", "model_id": "us.amazon.ergo-1.0", "label": label,
    }


ROWS = [
    result_row(1),
    result_row(2, confidence="0.4"),                       # low confidence
    result_row(3, confidence="", valid=False),             # invalid output
    result_row(4, decision="request_info"),                # wrong, but confident
]


def parse(data: bytes):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8"))))


def test_review_reasons():
    assert review_reason(ROWS[0], 0.7) == ""
    assert review_reason(ROWS[1], 0.7) == "low_confidence"
    assert review_reason(ROWS[2], 0.7) == "invalid_output"
    assert review_reason(result_row(5, confidence="0.7"), 0.7) == ""  # threshold is exclusive


def test_layout_and_columns():
    files = build_export(ROWS, "policy text", RUN_ID, TS, bucket="b", prefix="p")
    assert set(files) == {
        f"results/run_id={RUN_ID}/results.csv",
        f"review_queue/run_id={RUN_ID}/review_queue.csv",
        f"summaries/run_id={RUN_ID}/run_summary.json",
        "policy/policy.md",
    }
    with_manifests = build_export(ROWS, "policy text", RUN_ID, TS, bucket="b", prefix="p", include_manifests=True)
    assert "manifests/results_manifest.json" in with_manifests
    assert "manifests/review_queue_manifest.json" in with_manifests
    results = parse(files[f"results/run_id={RUN_ID}/results.csv"])
    assert list(results[0].keys()) == export_fields(case_columns(ROWS))
    assert "dispute_id" in results[0] and "label" in results[0]
    assert len(results) == 4
    assert results[0]["run_id"] == RUN_ID and results[0]["run_timestamp"] == TS
    assert [r["is_correct"] for r in results] == ["1", "1", "0", "0"]
    assert [r["needs_review"] for r in results] == ["0", "1", "1", "0"]


def test_review_queue_contents():
    files = build_export(ROWS, "p", RUN_ID, TS)
    queue = parse(files[f"review_queue/run_id={RUN_ID}/review_queue.csv"])
    assert list(queue[0].keys()) == review_fields(case_columns(ROWS))
    assert [(r["dispute_id"], r["review_reason"]) for r in queue] == [
        ("D-2", "low_confidence"), ("D-3", "invalid_output")]


def test_no_review_file_when_nothing_flagged():
    files = build_export([result_row(1)], "p", RUN_ID, TS)
    assert not any(k.startswith("review_queue/run_id") for k in files)


def test_csv_has_no_bom_and_is_utf8():
    files = build_export(ROWS, "p", RUN_ID, TS)
    data = files[f"results/run_id={RUN_ID}/results.csv"]
    assert not data.startswith(b"\xef\xbb\xbf")
    data.decode("utf-8")


def test_manifest_points_at_one_folder():
    m = build_manifest("my-bucket", "dispute-triage", "results")
    assert m["fileLocations"][0]["URIPrefixes"] == ["s3://my-bucket/dispute-triage/results/"]
    assert m["globalUploadSettings"]["format"] == "CSV"
    assert m["globalUploadSettings"]["containsHeader"] == "true"
    assert build_manifest("b", "", "results")["fileLocations"][0]["URIPrefixes"] == ["s3://b/results/"]


def test_summary_json():
    files = build_export(ROWS, "p", RUN_ID, TS)
    s = json.loads(files[f"summaries/run_id={RUN_ID}/run_summary.json"])
    assert s["rows"] == 4 and s["review_queue_rows"] == 2
    assert s["accuracy"] == 0.5
    assert s["input_tokens"] == 400


def test_write_local(tmp_path):
    files = build_export(ROWS, "p", RUN_ID, TS)
    paths = write_local(files, str(tmp_path))
    assert len(paths) == len(files)
    assert (tmp_path / "results" / f"run_id={RUN_ID}" / "results.csv").exists()


def test_upload_s3_uses_prefix_and_content_type():
    client = MagicMock()
    files = build_export(ROWS, "p", RUN_ID, TS)
    uris = upload_s3(files, "my-bucket", "/dispute-triage/", client)
    keys = {c.kwargs["Key"] for c in client.put_object.call_args_list}
    assert f"dispute-triage/results/run_id={RUN_ID}/results.csv" in keys
    assert all(c.kwargs["Bucket"] == "my-bucket" for c in client.put_object.call_args_list)
    types = {c.kwargs["Key"].rsplit(".", 1)[-1]: c.kwargs["ContentType"] for c in client.put_object.call_args_list}
    assert types["csv"] == "text/csv" and types["json"] == "application/json"
    assert len(uris) == len(files)


def test_run_id_shape():
    import re

    assert re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{4}", new_run_id())


def test_case_columns_follow_the_input_csv():
    rows = [dict(result_row(1)), ]
    rows[0]["ticket_topic"] = "billing"
    assert "ticket_topic" in case_columns(rows)
    assert "decision" not in case_columns(rows) and "label" not in case_columns(rows)


def test_newlines_in_text_do_not_break_rows():
    rows = [dict(result_row(1), reason="line one\nline two", confidence="0.2")]
    files = build_export(rows, "p", RUN_ID, TS)
    data = files[f"results/run_id={RUN_ID}/results.csv"].decode("utf-8")
    assert len(data.strip().split("\n")) == 2  # header and one record
    assert "line one line two" in data
