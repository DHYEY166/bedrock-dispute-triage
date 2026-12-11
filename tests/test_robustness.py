"""Robustness (owner requirement): the application must never break on any case. Written before the code.

A case with missing, blank or garbage fields, an unknown reason code, a non-numeric amount, a model reply that
is invalid even after the retry, or an extraction failure must NOT crash a run. That case gets route
human_review with an error reason recorded, and the run goes on with the other cases. The pure
policy_engine.decide may still raise PolicyConfigError. The run level code catches it.
"""
import csv
import json

import pytest

from conftest import FakeBackend, ROOT, RoutedBackend, facts_json, good_json, row_by_id
from dispute_triage.backends import FatalBackendError, TransientBackendError
from dispute_triage.cli import main
from dispute_triage.policy_engine import load_rules
from dispute_triage.triage import run_triage

DATA = str(ROOT / "data")
N = "customer_narrative"


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def col(row, name):
    assert name in row, f"result row has no column {name}: {sorted(row)}"
    return row[name]


def true(v):
    return str(v).strip().lower() == "true"


def good(did):
    return row_by_id(did)


def broken_amount():
    return dict(row_by_id("D-1005"), dispute_id="X-AMOUNT", amount_usd="twelve")


def blank_case():
    return {"dispute_id": "X-BLANK", "customer_id": "", "amount_usd": "", "days_since_transaction": "",
            "customer_reason": "", "customer_narrative": "", "three_ds_authenticated": "",
            "prior_disputes_90d": "", "merchant_evidence": ""}


def five(*broken):
    """Five cases, the broken ones at positions 1 and 3."""
    return [good("D-1025"), broken[0], good("D-1002"), broken[1], good("D-1001")]


DECISIONS = {"D-1025": [good_json("auto_credit")], "D-1002": [good_json("deny_with_reason")],
             "D-1001": [good_json("human_review")]}
EXTRACT = {"D-1025": [facts_json(dup=("yes", "charged twice for the same order", N))]}


@pytest.mark.parametrize("workers", [1, 2])
def test_a_batch_of_5_with_2_broken_rows_gives_5_result_rows(policy, rules, workers):
    cases = five(broken_amount(), blank_case())
    rows = run_triage(RoutedBackend(decisions=DECISIONS, extractions=EXTRACT), policy, cases, checker=rules,
                      workers=workers)
    assert [r["dispute_id"] for r in rows] == ["D-1025", "X-AMOUNT", "D-1002", "X-BLANK", "D-1001"]
    assert [col(r, "route") for r in rows] == ["accept", "human_review", "accept", "human_review", "accept"]
    for r in (rows[1], rows[3]):
        assert str(r["error"]).strip() != ""
        assert not true(col(r, "checker_agrees"))
    assert "amount_usd" in rows[1]["error"]  # the message names the bad field
    for r in (rows[0], rows[2], rows[4]):
        assert r["error"] == ""


def test_a_broken_row_keeps_the_model_decision_and_records_why(policy, rules):
    rows = run_triage(RoutedBackend(decisions={"X-AMOUNT": [good_json("request_info")]}), policy,
                      [broken_amount()], checker=rules)
    assert rows[0]["decision"] == "request_info"
    assert col(rows[0], "route") == "human_review"
    assert "amount_usd" in rows[0]["error"]


BAD_FIELDS = [
    ("amount_usd", "twelve"), ("amount_usd", ""), ("amount_usd", None), ("amount_usd", "1e999999x"),
    ("days_since_transaction", "soon"), ("days_since_transaction", None),
    ("prior_disputes_90d", "many"), ("prior_disputes_90d", ""), ("prior_disputes_90d", None),
]


@pytest.mark.parametrize("field,value", BAD_FIELDS)
def test_garbage_in_a_numeric_field_never_crashes(policy, rules, field, value):
    case = dict(row_by_id("D-1005"), dispute_id="X-1", **{field: value})
    rows = run_triage(RoutedBackend(), policy, [case, good("D-1001")], checker=rules)
    assert len(rows) == 2
    assert col(rows[0], "route") == "human_review" and rows[0]["error"]
    assert field in rows[0]["error"]


@pytest.mark.parametrize("field", ["amount_usd", "days_since_transaction", "customer_reason", "three_ds_authenticated",
                                   "prior_disputes_90d", "merchant_evidence", "customer_narrative"])
def test_a_missing_field_never_crashes(policy, rules, field):
    case = dict(row_by_id("D-1005"), dispute_id="X-1")
    del case[field]
    rows = run_triage(RoutedBackend(), policy, [case, good("D-1001")], checker=rules)
    assert len(rows) == 2
    assert col(rows[1], "route") in ("accept", "human_review")


def test_a_case_with_no_dispute_id_at_all_does_not_crash(policy, rules):
    rows = run_triage(RoutedBackend(), policy, [{}, {"amount_usd": "5"}, good("D-1001")], checker=rules)
    assert len(rows) == 3
    assert [col(r, "route") for r in rows[:2]] == ["human_review", "human_review"]
    assert all(r["error"] for r in rows[:2])


def test_an_unknown_reason_code_is_handled_by_the_default_rule(policy, rules):
    case = dict(row_by_id("D-1005"), dispute_id="X-1", customer_reason="alien_abduction", amount_usd="900",
                prior_disputes_90d="1", three_ds_authenticated="True", merchant_evidence="a handwritten note",
                days_since_transaction="10")
    row = run_triage(RoutedBackend(decisions={"X-1": [good_json("request_info")]}), policy, [case], checker=rules)[0]
    assert (col(row, "rule_id"), col(row, "route")) == ("P7", "accept")
    assert row["error"] == ""


def test_unicode_and_very_long_text_do_not_crash(policy, rules):
    case = dict(row_by_id("D-1001"), customer_narrative="Zwei Abbuchungen \u2603 " + "x" * 20000, merchant_evidence="\u2014")
    rows = run_triage(RoutedBackend(), policy, [case], checker=rules)
    assert len(rows) == 1


def test_a_model_reply_that_stays_invalid_after_the_retry_goes_to_a_person_and_the_run_continues(policy, rules):
    b = RoutedBackend(decisions={"D-1002": ["nope"], "D-1025": [good_json("auto_credit")]}, extractions=EXTRACT)
    rows = run_triage(b, policy, [good("D-1002"), good("D-1025")], checker=rules)
    assert [r["dispute_id"] for r in rows] == ["D-1002", "D-1025"]
    assert rows[0]["valid_json"] is False or str(rows[0]["valid_json"]) == "False"
    assert col(rows[0], "route") == "human_review" and rows[0]["error"]
    assert col(rows[1], "route") == "accept"


@pytest.mark.parametrize("kind", ["garbage twice", "transient error", "unexpected error"])
def test_an_extraction_failure_goes_to_a_person_and_the_run_continues(policy, rules, kind):
    reply = {"garbage twice": ["not json", "still not json"],
             "transient error": [TransientBackendError("throttled")],
             "unexpected error": [RuntimeError("boom in extraction")]}[kind]
    b = RoutedBackend(decisions=DECISIONS, extractions={**EXTRACT, "D-1002": reply})
    rows = run_triage(b, policy, [good("D-1025"), good("D-1002"), good("D-1001")], checker=rules)
    assert [col(r, "route") for r in rows] == ["accept", "human_review", "accept"]
    assert rows[1]["error"] and "extract" in rows[1]["error"].lower()
    assert rows[1]["decision"] == "deny_with_reason"  # Ergo's answer is kept


def test_a_fatal_setup_error_during_extraction_still_stops_the_run(policy, rules):
    b = RoutedBackend(extractions={"D-1002": [FatalBackendError("AccessDeniedException: nope")]})
    with pytest.raises(FatalBackendError):
        run_triage(b, policy, [good("D-1002")], checker=rules)


@pytest.mark.parametrize("use_checker", [True, False])
def test_an_unexpected_error_from_the_model_call_is_recorded_for_that_case_only(policy, rules, use_checker):
    b = RoutedBackend(decisions={"D-1002": [RuntimeError("boom")], "D-1025": [good_json("auto_credit")]}, extractions=EXTRACT)
    rows = run_triage(b, policy, [good("D-1025"), good("D-1002"), good("D-1001")],
                      checker=rules if use_checker else None)
    assert len(rows) == 3
    assert "boom" in rows[1]["error"]
    assert rows[1]["decision"] == "human_review"
    assert rows[0]["error"] == "" and rows[2]["error"] == ""
    if use_checker:
        assert col(rows[1], "route") == "human_review"


def test_without_a_checker_a_broken_row_still_gives_a_row(policy):
    rows = run_triage(RoutedBackend(), policy, five(broken_amount(), blank_case()))
    assert len(rows) == 5


def test_a_transient_model_error_is_recorded_and_the_run_continues(policy, rules):
    b = RoutedBackend(decisions={"D-1002": [TransientBackendError("throttled")]}, extractions=EXTRACT)
    rows = run_triage(b, policy, [good("D-1002"), good("D-1025")], checker=rules)
    assert len(rows) == 2 and rows[0]["error"] and col(rows[0], "route") == "human_review"


# ---------------------------------------------------------------------------
# The same through the command line, with a messy CSV (mock backend, both modes)
# ---------------------------------------------------------------------------

HEADER = ["dispute_id", "customer_id", "amount_usd", "merchant", "category", "days_since_transaction",
          "customer_reason", "customer_narrative", "delivery_confirmed", "three_ds_authenticated",
          "prior_disputes_90d", "merchant_evidence", "label"]


def messy_csv(path):
    rows = [
        ["D-1025", "C-1", "245.0", "VoltMart", "electronics", "118", "duplicate_charge",
         "I was charged twice for the same order on the same day.", "True", "True", "0", "none provided", "auto_credit"],
        ["D-1005", "C-2", "twelve dollars", "VoltMart", "electronics", "5", "fraud_unauthorized",
         "I did not make this purchase.", "False", "False", "0", "none provided", "escalate_fraud"],
        ["D-1002", "C-3", "19.99", "VoltMart", "electronics", "12", "never_heard_of_this_code",
         "I ordered this item and it never arrived.", "False", "True", "1", "refund already issued by merchant", "deny_with_reason"],
        ["D-1004", "C-4"],  # short row
        ["D-1001", "C-5", "19.99", "StayNest", "travel", "12", "subscription_cancelled", "text", "True", "True", "4",
         "none provided", "human_review", "an unexpected extra column"],  # long row
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)


def cli(tmp_path, *extra, command="run"):
    messy_csv(tmp_path / "messy.csv")
    argv = [command, "--input", str(tmp_path / "messy.csv"), "--policy", str(ROOT / "data" / "policy.md"),
            "--output", str(tmp_path / "results.csv"), "--export-dir", str(tmp_path / "export"),
            "--no-dashboard", "--mock", "--data-dir", DATA, *extra]
    if command == "run":
        argv += ["--report", str(tmp_path / "report.md")]
    return main(argv)


@pytest.mark.parametrize("mode", [[], ["--no-tools"]], ids=["agent mode", "single shot"])
def test_a_messy_csv_gives_one_result_row_per_input_row_and_exit_code_0(tmp_path, mode):
    assert cli(tmp_path, *mode) == 0
    rows = list(csv.DictReader(open(tmp_path / "results.csv", encoding="utf-8")))
    assert [r["dispute_id"] for r in rows] == ["D-1025", "D-1005", "D-1002", "D-1004", "D-1001"]
    by_id = {r["dispute_id"]: r for r in rows}
    for did in ("D-1005", "D-1004"):  # garbage amount, short row
        assert by_id[did]["route"] == "human_review", did
        assert by_id[did]["error"], did
    assert by_id["D-1025"]["route"] == "accept"
    assert (tmp_path / "report.md").exists()
