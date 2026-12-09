import csv
import json
from unittest.mock import MagicMock, patch

import pytest

from conftest import FakeBackend, ROOT, good_json
from dispute_triage.cli import main
from dispute_triage.datagen import generate_rows, write_csv
from dispute_triage.labels import label_case


def args(tmp_path, *extra):
    return [
        "--input", str(ROOT / "data" / "disputes.csv"),
        "--policy", str(ROOT / "data" / "policy.md"),
        "--output", str(tmp_path / "results.csv"),
        "--export-dir", str(tmp_path / "export"),
        *extra,
    ]


def test_mock_end_to_end(tmp_path, capsys):
    code = main(["run", *args(tmp_path, "--mock"), "--report", str(tmp_path / "report.md")])
    assert code == 0
    rows = list(csv.DictReader(open(tmp_path / "results.csv", encoding="utf-8")))
    assert len(rows) == 40
    assert {r["backend"] for r in rows} == {"mock"}
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "MOCK RUN" in report and "## Confusion matrix" in report
    assert list((tmp_path / "export" / "results").glob("run_id=*/results.csv"))
    assert list((tmp_path / "export" / "manifests").glob("*.json"))
    assert "accuracy:" in capsys.readouterr().out


def test_limit_and_only(tmp_path):
    assert main(["triage", *args(tmp_path, "--mock", "--limit", "3")]) == 0
    assert len(list(csv.DictReader(open(tmp_path / "results.csv", encoding="utf-8")))) == 3
    assert main(["triage", *args(tmp_path, "--mock", "--only", "D-1005,D-1010")]) == 0
    ids = [r["dispute_id"] for r in csv.DictReader(open(tmp_path / "results.csv", encoding="utf-8"))]
    assert ids == ["D-1005", "D-1010"]


def test_mock_refuses_s3_upload(tmp_path, capsys):
    code = main(["triage", *args(tmp_path, "--mock", "--s3-bucket", "some-bucket")])
    assert code == 2
    assert "never uploaded" in capsys.readouterr().err
    assert not (tmp_path / "results.csv").exists()


def test_live_path_with_fake_bedrock_and_s3(tmp_path):
    fake = FakeBackend([good_json()] * 2)
    s3 = MagicMock()
    with patch("dispute_triage.cli.BedrockBackend", return_value=fake), patch("boto3.client", return_value=s3):
        code = main(["run", *args(tmp_path, "--limit", "2", "--s3-bucket", "my-bucket"),
                     "--report", str(tmp_path / "report.md")])
    assert code == 0
    keys = [c.kwargs["Key"] for c in s3.put_object.call_args_list]
    assert any(k.startswith("dispute-triage/results/run_id=") for k in keys)
    manifest = json.loads((tmp_path / "export" / "manifests" / "results_manifest.json").read_text())
    assert manifest["fileLocations"][0]["URIPrefixes"] == ["s3://my-bucket/dispute-triage/results/"]
    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "MOCK RUN" not in report
    assert "Cost at list price" in report


def test_missing_input_is_a_clean_error(tmp_path, capsys):
    code = main(["triage", "--mock", "--input", str(tmp_path / "nope.csv"),
                 "--policy", str(ROOT / "data" / "policy.md")])
    assert code == 2
    assert "not found" in capsys.readouterr().err


def test_fatal_backend_error_stops_the_run(tmp_path, capsys):
    from dispute_triage.backends import FatalBackendError

    bad = MagicMock()
    bad.name, bad.model_id = "bedrock", "us.amazon.ergo-1.0"
    bad.complete.side_effect = FatalBackendError("AccessDeniedException: nope")
    with patch("dispute_triage.cli.BedrockBackend", return_value=bad):
        code = main(["run", *args(tmp_path, "--limit", "3"), "--report", str(tmp_path / "r.md")])
    assert code == 1
    assert "AccessDeniedException" in capsys.readouterr().err
    assert bad.complete.call_count == 1


def test_committed_data_matches_generator(tmp_path):
    out = tmp_path / "d.csv"
    write_csv(str(out))
    assert out.read_bytes() == (ROOT / "data" / "disputes.csv").read_bytes()


def test_generator_is_deterministic_and_synthetic():
    a, b = generate_rows(), generate_rows()
    assert a == b and len(a) == 40
    assert all(r["dispute_id"].startswith("D-") for r in a)


@pytest.mark.parametrize("case,expected", [
    ({"amount_usd": 50, "prior_disputes_90d": 0, "days_since_transaction": 5, "customer_reason": "wrong_amount",
      "three_ds_authenticated": True, "merchant_evidence": "none provided"}, "auto_credit"),
    ({"amount_usd": 2000, "prior_disputes_90d": 0, "days_since_transaction": 5, "customer_reason": "wrong_amount",
      "three_ds_authenticated": True, "merchant_evidence": "none provided"}, "human_review"),
    ({"amount_usd": 50, "prior_disputes_90d": 0, "days_since_transaction": 5, "customer_reason": "fraud_unauthorized",
      "three_ds_authenticated": False, "merchant_evidence": "none provided"}, "escalate_fraud"),
    ({"amount_usd": 50, "prior_disputes_90d": 0, "days_since_transaction": 5, "customer_reason": "wrong_amount",
      "three_ds_authenticated": True, "merchant_evidence": "refund already issued by merchant"}, "deny_with_reason"),
    ({"amount_usd": 500, "prior_disputes_90d": 1, "days_since_transaction": 5, "customer_reason": "wrong_amount",
      "three_ds_authenticated": True, "merchant_evidence": "none provided"}, "request_info"),
])
def test_label_rules(case, expected):
    assert label_case(case) == expected
