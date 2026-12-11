"""Command line, results columns, report and review queue for phase 3 (parts C, D, E), written before the code.

Mock backend or fake backends only. No AWS calls.
"""
import csv
import json
import shutil
from unittest.mock import patch

import pytest

from conftest import FakeBackend, ROOT, facts_json, good_json
from dispute_triage.cli import build_parser, main
from dispute_triage.evaluate import compute_metrics, render_report
from dispute_triage.export import review_reason

HOLDOUT = ROOT / "data" / "holdout" / "disputes_holdout.csv"
NEW_COLUMNS = ["extracted_facts", "quote_problems", "rule_decision", "rule_id", "checker_agrees", "checker_retry", "route"]


def argv(tmp_path, *extra, cases=None, command="triage"):
    out = [command, "--input", str(cases or ROOT / "data" / "disputes.csv"),
           "--policy", str(ROOT / "data" / "policy.md"),
           "--output", str(tmp_path / "results.csv"), "--export-dir", str(tmp_path / "export"),
           "--no-dashboard", *extra]
    if command == "run":
        out += ["--report", str(tmp_path / "report.md")]
    return out


def read_results(tmp_path):
    assert (tmp_path / "results.csv").exists(), "no results.csv"
    with open(tmp_path / "results.csv", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def raw_files(tmp_path):
    return sorted((tmp_path / "raw_replies").glob("*.jsonl")) if (tmp_path / "raw_replies").exists() else []


def first_raw(tmp_path):
    files = raw_files(tmp_path)
    assert files, "no raw reply log was written"
    return files[0]


def true(v):
    return str(v).strip().lower() == "true"


def has_cols(rows):
    assert rows, "no rows"
    missing = [c for c in NEW_COLUMNS if c not in rows[0]]
    assert not missing, f"missing result columns: {missing}"


# ---------------------------------------------------------------------------
# Flags
# ---------------------------------------------------------------------------

def test_the_new_flags_parse():
    p = build_parser()
    a = p.parse_args(["triage", "--no-checker", "--no-raw-log"])
    assert a.no_checker is True and a.no_raw_log is True
    b = p.parse_args(["triage"])
    assert b.no_checker is False and b.no_raw_log is False


def test_cases_is_another_name_for_input():
    a = build_parser().parse_args(["triage", "--cases", "data/holdout/disputes_holdout.csv"])
    assert a.input == "data/holdout/disputes_holdout.csv"


# ---------------------------------------------------------------------------
# Mock runs: checker on by default
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("mode", [["--no-tools"], []], ids=["single shot", "agent mode"])
def test_mock_run_on_the_40_cases_has_the_checker_columns_and_every_row_agrees(tmp_path, mode):
    assert main(argv(tmp_path, "--mock", *mode)) == 0
    rows = read_results(tmp_path)
    assert len(rows) == 40
    has_cols(rows)
    assert all(true(r["checker_agrees"]) for r in rows), [r["dispute_id"] for r in rows if not true(r["checker_agrees"])]
    assert {r["route"] for r in rows} == {"accept"}
    assert not any(true(r["checker_retry"]) for r in rows)
    assert all(r["rule_id"].startswith("P") and r["rule_decision"] for r in rows)
    stored = json.loads(rows[0]["extracted_facts"])
    assert set(stored) == {"same_order_duplicate", "signed_delivery_proof"}


def test_no_checker_gives_the_old_behavior(tmp_path):
    assert main(argv(tmp_path, "--mock", "--no-tools", "--no-checker")) == 0
    rows = read_results(tmp_path)
    assert len(rows) == 40
    for r in rows:
        for name in NEW_COLUMNS:
            assert r.get(name, "") == "", (r["dispute_id"], name)
    assert "decision" in rows[0] and "cost_usd" in rows[0]


def test_the_raw_reply_log_is_written_next_to_the_results_and_named_by_run_id(tmp_path):
    assert main(argv(tmp_path, "--mock", "--no-tools", "--limit", "3")) == 0
    files = raw_files(tmp_path)
    assert len(files) == 1
    run_dirs = [p.name for p in (tmp_path / "export" / "results").glob("run_id=*")]
    assert files[0].stem == run_dirs[0].split("=", 1)[1]
    lines = [json.loads(x) for x in files[0].read_text(encoding="utf-8").splitlines()]
    assert [(x["dispute_id"], x["stage"]) for x in lines] == [
        ("D-1001", "triage"), ("D-1001", "extraction"), ("D-1002", "triage"), ("D-1002", "extraction"),
        ("D-1003", "triage"), ("D-1003", "extraction")]
    assert all(x["attempt"] == 1 and x["text"] for x in lines)


def test_agent_mode_log_uses_the_agent_final_stage(tmp_path):
    assert main(argv(tmp_path, "--mock", "--limit", "2")) == 0
    lines = [json.loads(x) for x in first_raw(tmp_path).read_text(encoding="utf-8").splitlines()]
    assert [x["stage"] for x in lines] == ["agent_final", "extraction", "agent_final", "extraction"]


def test_no_raw_log_writes_nothing(tmp_path):
    assert main(argv(tmp_path, "--mock", "--no-tools", "--limit", "3", "--no-raw-log")) == 0
    assert raw_files(tmp_path) == []
    assert len(read_results(tmp_path)) == 3


def test_no_checker_still_logs_the_decision_replies(tmp_path):
    assert main(argv(tmp_path, "--mock", "--no-tools", "--limit", "3", "--no-checker")) == 0
    lines = first_raw(tmp_path).read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["stage"] for x in lines] == ["triage"] * 3


def test_live_path_with_fake_bedrock_and_the_checker(tmp_path):
    # D-1001 has 4 prior disputes (P9, human_review). D-1002 has a merchant refund (P5, deny_with_reason).
    fake = FakeBackend([good_json("human_review"), facts_json(), good_json("deny_with_reason"), facts_json()])
    with patch("dispute_triage.cli.BedrockBackend", return_value=fake):
        code = main(argv(tmp_path, "--limit", "2", command="run"))
    assert code == 0
    rows = read_results(tmp_path)
    has_cols(rows)
    assert len(rows) == 2 and fake.texts == []
    assert "## Checker" in (tmp_path / "report.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# E. Holdout runs end to end with the mock backend
# ---------------------------------------------------------------------------

def test_holdout_single_shot_with_the_mock_backend(tmp_path):
    assert main(argv(tmp_path, "--mock", "--no-tools", cases=HOLDOUT)) == 0
    rows = read_results(tmp_path)
    assert len(rows) == 34
    has_cols(rows)
    assert {r["route"] for r in rows} <= {"accept", "human_review"}
    for r in rows:
        assert true(r["checker_agrees"]) == (r["route"] == "accept")
        assert r["error"] == "", (r["dispute_id"], r["error"])
    assert rows[0]["label"] == "auto_credit"


def test_holdout_run_with_cases_name_and_a_report(tmp_path):
    code = main(["run", "--cases", str(HOLDOUT), "--policy", str(ROOT / "data" / "policy.md"), "--mock", "--no-tools",
                 "--output", str(tmp_path / "results.csv"), "--export-dir", str(tmp_path / "export"),
                 "--no-dashboard", "--report", str(tmp_path / "report.md")])
    assert code == 0
    text = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "## Checker" in text and "MOCK RUN" in text


def copy_holdout_lookup(dst):
    """The way data/holdout/README.md says to use agent mode today: standard file names in one folder."""
    src = ROOT / "data" / "holdout"
    dst.mkdir()
    for name in ("transactions", "dispute_history", "merchants"):
        shutil.copy(src / f"{name}_holdout.csv", dst / f"{name}.csv")
    shutil.copy(ROOT / "data" / "policy.md", dst / "policy.md")
    return dst


def check_agent_holdout(tmp_path):
    rows = read_results(tmp_path)
    assert len(rows) == 34
    has_cols(rows)
    assert all(r["tools_mode"] == "agent" for r in rows)
    assert all(int(r["tool_calls"]) >= 1 for r in rows)
    assert not any("lookups did not return" in r["reason"] for r in rows)


def test_holdout_agent_mode_with_a_copied_lookup_folder(tmp_path):
    lookup = copy_holdout_lookup(tmp_path / "lookup")
    assert main(argv(tmp_path, "--mock", "--data-dir", str(lookup), cases=HOLDOUT)) == 0
    check_agent_holdout(tmp_path)


def test_holdout_folder_works_directly_as_the_data_dir(tmp_path):
    # Either the loader accepts the *_holdout.csv names, or the files are renamed. Both pass this test.
    assert main(argv(tmp_path, "--mock", "--data-dir", str(ROOT / "data" / "holdout"), cases=HOLDOUT)) == 0
    check_agent_holdout(tmp_path)


# ---------------------------------------------------------------------------
# Report: the Checker section
# ---------------------------------------------------------------------------

def crow(label, decision, agrees, retry, route, **kw):
    r = {"dispute_id": "D", "label": label, "decision": decision, "valid_json": "True", "repaired": "False",
         "input_tokens": "10", "output_tokens": "5", "cost_usd": "0.001", "latency_ms": "100", "backend": "bedrock",
         "model_id": "us.amazon.ergo-1.0", "policy_clause": "P2", "reason": "r", "confidence": "0.9",
         "checker_agrees": str(agrees), "checker_retry": str(retry), "route": route, "rule_id": "P2",
         "rule_decision": label, "extracted_facts": "{}", "quote_problems": ""}
    r.update(kw)
    return r


CHECKED = [
    crow("auto_credit", "auto_credit", True, False, "accept"),                 # agreed first time, right
    crow("auto_credit", "auto_credit", True, False, "accept"),                 # agreed first time, right
    crow("auto_credit", "auto_credit", True, True, "accept"),                  # retry fixed it, right
    crow("auto_credit", "human_review", False, True, "human_review"),          # still wrong, caught
    crow("auto_credit", "human_review", False, True, "human_review"),          # still wrong, caught
    crow("request_info", "request_info", False, True, "human_review"),         # model right, checker false alarm
    crow("human_review", "auto_credit", True, False, "accept"),                # wrong but the rules agreed: missed
]


def test_checker_metrics_count_agreement_retries_catches_and_misses():
    m = compute_metrics(CHECKED)
    c = m.get("checker")
    assert c, "metrics have no checker block"
    assert c["rows"] == 7
    assert c["agree_rate"] == pytest.approx(4 / 7)
    assert c["first_pass_disagreements"] == 4
    assert c["retries_resolved"] == 1
    assert c["still_disagree"] == 3
    assert c["caught_errors"] == 2
    assert c["false_alarms"] == 1
    assert c["missed_errors"] == 1


def test_the_report_has_a_checker_section_with_those_numbers():
    text = render_report(compute_metrics(CHECKED))
    assert "## Checker" in text
    section = text.split("## Checker", 1)[1].split("\n## ", 1)[0]
    assert "agreement" in section.lower()
    assert "retr" in section.lower()


def test_old_results_without_checker_columns_have_no_checker_section():
    rows = [{k: v for k, v in r.items() if k not in NEW_COLUMNS} for r in CHECKED]
    m = compute_metrics(rows)
    assert m.get("checker") is None
    assert "## Checker" not in render_report(m)


# ---------------------------------------------------------------------------
# Review queue: a case the checker sent to a person is in the queue
# ---------------------------------------------------------------------------

def test_a_checker_route_to_human_review_puts_the_case_in_the_review_queue():
    base = {"valid_json": "True", "confidence": "0.95"}
    assert review_reason({**base, "route": "accept"}, 0.7) == ""
    assert "checker" in review_reason({**base, "route": "human_review"}, 0.7)


def test_old_rows_without_a_route_are_unchanged_in_the_review_queue():
    assert review_reason({"valid_json": "True", "confidence": "0.95"}, 0.7) == ""
    assert review_reason({"valid_json": "True", "confidence": "0.5"}, 0.7) == "low_confidence"
