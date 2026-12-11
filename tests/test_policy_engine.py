"""Tests for the config-driven policy engine (TDD, red phase).

These tests are written from data/policy.md only. They do not read labels.py logic. The facts use the
disputes.csv column names and the same string values as the CSV (for example "True", "99.99", "12").

Phase 3 change: P4 and P6 read the judgment facts signed_delivery_proof and same_order_duplicate
(values yes, no, unsure) instead of an exact evidence string and the reason code alone. Tests changed for
that are marked "PHASE 3 CHANGE". P3 is unchanged: it reads only the reason code and the 3-D Secure flag.

The tests say how the engine must behave:
  load_rules()  reads data/policy_rules.yaml (top level keys: rules, order)
  run()      applies the rules in the config order, first match wins
  run_check()       compares a model decision with the rule decision and gives a route
"""
import copy
import csv
import re
from pathlib import Path

import pytest
import yaml

from conftest import judgment_values, load_judgment_fixture
from dispute_triage.policy_engine import (
    ALLOWED_DECISIONS,
    CheckResult,
    PolicyConfigError,
    RuleDecision,
    RuleSet,
    check,
    decide,
    load_rules,
)

ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = ROOT / "data" / "policy_rules.yaml"
POLICY_PATH = ROOT / "data" / "policy.md"
DISPUTES_PATH = ROOT / "data" / "disputes.csv"

ALL_IDS = ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9"]
# The "Rule order" section of policy.md.
POLICY_ORDER = ["P3", "P9", "P8", "P1", "P5", "P4", "P6", "P2", "P7"]
POLICY_OUTCOMES = {
    "P1": "human_review",
    "P2": "auto_credit",
    "P3": "escalate_fraud",
    "P4": "human_review",
    "P5": "deny_with_reason",
    "P6": "auto_credit",
    "P7": "request_info",
    "P8": "human_review",
    "P9": "human_review",
}
SIGNED = "signed delivery proof attached"
REFUNDED = "refund already issued by merchant"
TERMS = "customer agreed to terms at checkout"
# PHASE 3 CHANGE: P4 and P6 read judgment facts. These bundles set the facts together with the data they go with.
PROOF = dict(merchant_evidence=SIGNED, signed_delivery_proof="yes")
DUP = dict(customer_reason="duplicate_charge", same_order_duplicate="yes")

# A case that matches no rule except the P7 default: 500 USD, day 10, authenticated, 1 prior dispute.
BASE = {
    "amount_usd": "500.0",
    "days_since_transaction": "10",
    "customer_reason": "not_as_described",
    "delivery_confirmed": "False",
    "three_ds_authenticated": "True",
    "prior_disputes_90d": "1",
    "merchant_evidence": "none provided",
    # PHASE 3 CHANGE: judgment facts, "no" by default
    "same_order_duplicate": "no",
    "signed_delivery_proof": "no",
}


def facts(**over):
    out = dict(BASE)
    for k, v in over.items():
        out[k] = str(v)
    return out


def rule_matches(matched):
    """The matched list without P7. Whether P7 itself is listed for the default is not fixed by the policy."""
    return set(matched) - {"P7"}


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def run(case, rs):
    """decide() with a guard, so a stub or empty config fails with a clear assertion."""
    assert isinstance(rs, RuleSet)
    assert len(rs.rules) == 9, "the config must define the nine rules P1 to P9"
    return decide(case, rs)


def run_check(model_decision, case, rs):
    assert isinstance(rs, RuleSet)
    assert len(rs.rules) == 9, "the config must define the nine rules P1 to P9"
    return check(model_decision, case, rs)


def read_config():
    data = yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and data.get("rules"), "data/policy_rules.yaml must define rules"
    return data


def write_config(tmp_path, data, name="rules.yaml"):
    p = tmp_path / name
    p.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return p


def disputes():
    """The 40 rows of disputes.csv with the judgment facts a careful reader gives each row
    (tests/fixtures/judgment_facts_40.json). PHASE 3 CHANGE: the rules need those facts."""
    fixture = load_judgment_fixture("judgment_facts_40.json")
    with open(DISPUTES_PATH, newline="", encoding="utf-8") as f:
        return [{**r, **judgment_values(fixture[r["dispute_id"]])} for r in csv.DictReader(f)]


# ---------------------------------------------------------------------------
# Config loading and shape
# ---------------------------------------------------------------------------

def test_default_config_loads_nine_rules(rules):
    assert sorted(rules.rules) == ALL_IDS


def test_explicit_path_loads_same_rules(rules):
    again = load_rules(RULES_PATH)
    assert sorted(again.rules) == ALL_IDS
    assert again.order == rules.order
    assert load_rules(str(RULES_PATH)).order == rules.order


def test_order_has_each_rule_exactly_once(rules):
    assert sorted(rules.order) == ALL_IDS
    assert len(rules.order) == len(set(rules.order)) == 9


def test_order_matches_policy_md_rule_order_section(rules):
    text = POLICY_PATH.read_text(encoding="utf-8")
    section = text.split("## Rule order", 1)[1].split("Edge cases", 1)[0]
    in_policy = re.findall(r"^\d+\.\s+(P\d)", section, flags=re.MULTILINE)
    assert in_policy == POLICY_ORDER  # guards the test constant itself
    assert rules.order == in_policy


def test_every_rule_has_an_allowed_outcome(rules):
    assert len(rules.rules) == 9
    for rid, rule in rules.rules.items():
        assert rule.id == rid
        assert rule.outcome in ALLOWED_DECISIONS, rid


def test_rule_outcomes_match_policy_text(rules):
    assert {rid: r.outcome for rid, r in rules.rules.items()} == POLICY_OUTCOMES


def test_every_rule_has_a_plain_description(rules):
    assert len(rules.rules) == 9
    for rid, rule in rules.rules.items():
        assert isinstance(rule.description, str) and len(rule.description.strip()) >= 10, rid


def test_every_rule_except_the_default_has_conditions(rules):
    assert len(rules.rules) == 9
    for rid, rule in rules.rules.items():
        if rid != "P7":
            assert rule.conditions, rid


def test_default_config_file_has_rules_and_order_keys():
    data = read_config()
    assert [r["id"] for r in data["rules"]] and data["order"]
    assert set(data["order"]) == set(ALL_IDS)


# ---------------------------------------------------------------------------
# Invalid config
# ---------------------------------------------------------------------------

def test_unknown_rule_id_in_order_is_rejected(tmp_path):
    data = read_config()
    data["order"] = [*data["order"][:-1], "P10", data["order"][-1]]
    with pytest.raises(PolicyConfigError, match="P10"):
        load_rules(write_config(tmp_path, data))


def test_duplicate_rule_id_in_order_is_rejected(tmp_path):
    data = read_config()
    data["order"] = [*data["order"], data["order"][0]]
    with pytest.raises(PolicyConfigError, match=data["order"][0]):
        load_rules(write_config(tmp_path, data))


def test_rule_missing_from_order_is_rejected(tmp_path):
    data = read_config()
    data["order"] = [r for r in data["order"] if r != "P5"]
    with pytest.raises(PolicyConfigError, match="P5"):
        load_rules(write_config(tmp_path, data))


def test_duplicate_rule_definition_is_rejected(tmp_path):
    data = read_config()
    data["rules"] = [*data["rules"], copy.deepcopy(data["rules"][0])]
    with pytest.raises(PolicyConfigError):
        load_rules(write_config(tmp_path, data))


def test_outcome_not_in_allowed_decisions_is_rejected(tmp_path):
    data = read_config()
    data["rules"][0]["outcome"] = "approve_everything"
    with pytest.raises(PolicyConfigError, match="approve_everything"):
        load_rules(write_config(tmp_path, data))


def test_rule_without_outcome_is_rejected(tmp_path):
    data = read_config()
    del data["rules"][0]["outcome"]
    with pytest.raises(PolicyConfigError, match="outcome"):
        load_rules(write_config(tmp_path, data))


def test_rule_without_id_is_rejected(tmp_path):
    data = read_config()
    del data["rules"][0]["id"]
    with pytest.raises(PolicyConfigError, match="id"):
        load_rules(write_config(tmp_path, data))


def test_missing_order_key_is_rejected(tmp_path):
    data = read_config()
    del data["order"]
    with pytest.raises(PolicyConfigError, match="order"):
        load_rules(write_config(tmp_path, data))


def test_empty_config_file_is_rejected(tmp_path):
    p = tmp_path / "empty.yaml"
    p.write_text("", encoding="utf-8")
    with pytest.raises(PolicyConfigError):
        load_rules(p)


def test_malformed_yaml_is_rejected(tmp_path):
    p = tmp_path / "bad.yaml"
    p.write_text("rules: [unclosed\norder: {", encoding="utf-8")
    with pytest.raises(PolicyConfigError):
        load_rules(p)


def test_missing_config_file_gives_a_clear_error(tmp_path):
    with pytest.raises((PolicyConfigError, FileNotFoundError)):
        load_rules(tmp_path / "nope.yaml")


def test_deciding_with_an_empty_ruleset_is_rejected():
    with pytest.raises(PolicyConfigError):
        decide(facts(), RuleSet())


# ---------------------------------------------------------------------------
# The config really drives the decision
# ---------------------------------------------------------------------------

def test_changing_an_outcome_in_the_config_changes_the_decision(tmp_path):
    data = read_config()
    for r in data["rules"]:
        if r["id"] == "P2":
            r["outcome"] = "request_info"
    changed = load_rules(write_config(tmp_path, data))
    small = facts(amount_usd="50", prior_disputes_90d="0")
    assert run(small, changed).decision == "request_info"
    assert run(small, load_rules()).decision == "auto_credit"


def test_changing_the_order_in_the_config_changes_the_decision(tmp_path):
    # Duplicate charge of 50 USD with 3 priors: P9 first gives human_review. P6 before P9 gives auto_credit.
    data = read_config()
    order = [r for r in data["order"] if r != "P6"]
    order.insert(order.index("P9"), "P6")
    data["order"] = order
    changed = load_rules(write_config(tmp_path, data))
    case = facts(amount_usd="50", **DUP, prior_disputes_90d="3")
    assert run(case, changed).decision == "auto_credit"
    assert run(case, changed).rule_id == "P6"
    assert run(case, load_rules()).decision == "human_review"
    assert run(case, load_rules()).rule_id == "P9"


# ---------------------------------------------------------------------------
# run(): table of cases. (name, facts, decision, rule_id, rules that must be in matched)
# ---------------------------------------------------------------------------

HAPPY = [
    ("P1 day 130", facts(days_since_transaction=130), "human_review", "P1", {"P1"}),
    ("P2 small no priors", facts(amount_usd="42.5", prior_disputes_90d="0"), "auto_credit", "P2", {"P2"}),
    ("P3 fraud not authenticated", facts(customer_reason="fraud_unauthorized", three_ds_authenticated="False"),
     "escalate_fraud", "P3", {"P3"}),
    ("P4 signed proof not received",
     facts(customer_reason="item_not_received", signed_delivery_proof="yes",
           merchant_evidence="delivery signed for by the recipient, signature image attached"),
     "human_review", "P4", {"P4"}),
    ("P5 merchant refund", facts(merchant_evidence=REFUNDED), "deny_with_reason", "P5", {"P5"}),
    ("P6 duplicate charge", facts(**DUP), "auto_credit", "P6", {"P6"}),
    ("P7 default", facts(), "request_info", "P7", set()),
    ("P8 large amount", facts(amount_usd="2500"), "human_review", "P8", {"P8"}),
    ("P9 repeat disputer", facts(prior_disputes_90d="5"), "human_review", "P9", {"P9"}),
]


@pytest.mark.parametrize("name,case,decision,rule_id,must_match", HAPPY, ids=[h[0] for h in HAPPY])
def test_happy_case_for_each_rule(rules, name, case, decision, rule_id, must_match):
    result = run(case, rules)
    assert isinstance(result, RuleDecision)
    assert result.decision == decision
    assert result.rule_id == rule_id
    assert must_match <= set(result.matched)
    assert rule_matches(result.matched) == must_match


BOUNDARY = [
    # P2 amount: under 100 and 0 priors
    ("P2 99.99 with 0 priors", facts(amount_usd="99.99", prior_disputes_90d="0"), "auto_credit", "P2"),
    ("P2 100.00 with 0 priors", facts(amount_usd="100.00", prior_disputes_90d="0"), "request_info", "P7"),
    ("P2 100 integer string", facts(amount_usd="100", prior_disputes_90d="0"), "request_info", "P7"),
    ("P2 0.01 with 0 priors", facts(amount_usd="0.01", prior_disputes_90d="0"), "auto_credit", "P2"),
    ("P2 99.99 with 1 prior", facts(amount_usd="99.99", prior_disputes_90d="1"), "request_info", "P7"),
    ("P2 99.99 with 2 priors", facts(amount_usd="99.99", prior_disputes_90d="2"), "request_info", "P7"),
    # P8 amount: 1000 or more
    ("P8 999.99", facts(amount_usd="999.99"), "request_info", "P7"),
    ("P8 1000", facts(amount_usd="1000"), "human_review", "P8"),
    ("P8 1000.00", facts(amount_usd="1000.00"), "human_review", "P8"),
    ("P8 1000.01", facts(amount_usd="1000.01"), "human_review", "P8"),
    # P1 window: 120 days is still inside
    ("P1 day 120", facts(days_since_transaction="120"), "request_info", "P7"),
    ("P1 day 121", facts(days_since_transaction="121"), "human_review", "P1"),
    ("P1 day 0", facts(days_since_transaction="0"), "request_info", "P7"),
    # P9 repeat disputers: 3 or more
    ("P9 2 priors", facts(prior_disputes_90d="2"), "request_info", "P7"),
    ("P9 3 priors", facts(prior_disputes_90d="3"), "human_review", "P9"),
    ("P9 4 priors", facts(prior_disputes_90d="4"), "human_review", "P9"),
    # P6 duplicate: any amount under 1000
    ("P6 999.99", facts(**DUP, amount_usd="999.99"), "auto_credit", "P6"),
    ("P6 1000", facts(**DUP, amount_usd="1000"), "human_review", "P8"),
    ("P6 100 USD is fine", facts(**DUP, amount_usd="100"), "auto_credit", "P6"),
    ("P6 2 priors is fine", facts(**DUP, prior_disputes_90d="2"), "auto_credit", "P6"),
    ("P6 3 priors", facts(**DUP, prior_disputes_90d="3"), "human_review", "P9"),
    ("P6 day 120", facts(**DUP, days_since_transaction="120"), "auto_credit", "P6"),
    ("P6 day 121", facts(**DUP, days_since_transaction="121"), "human_review", "P1"),
]


@pytest.mark.parametrize("name,case,decision,rule_id", BOUNDARY, ids=[b[0] for b in BOUNDARY])
def test_boundary_values(rules, name, case, decision, rule_id):
    result = run(case, rules)
    assert (result.decision, result.rule_id) == (decision, rule_id)


# Edge cases written in policy.md.
EDGE = [
    ("fraud older than 120 days still escalates (P3 before P1)",
     facts(customer_reason="fraud_unauthorized", three_ds_authenticated="False", days_since_transaction="200"),
     "escalate_fraud", "P3"),
    ("fraud on day 121 escalates",
     facts(customer_reason="fraud_unauthorized", three_ds_authenticated="False", days_since_transaction="121"),
     "escalate_fraud", "P3"),
    ("authenticated fraud under 100 with 0 priors gets auto_credit from P2",
     facts(customer_reason="fraud_unauthorized", three_ds_authenticated="True", amount_usd="89.99",
           prior_disputes_90d="0"),
     "auto_credit", "P2"),
    ("authenticated fraud at 500 with 1 prior is not P3, falls to the P7 default",
     facts(customer_reason="fraud_unauthorized", three_ds_authenticated="True"), "request_info", "P7"),
    ("authenticated fraud over 1000 goes to P8",
     facts(customer_reason="fraud_unauthorized", three_ds_authenticated="True", amount_usd="1500"),
     "human_review", "P8"),
    ("authenticated fraud with 3 priors goes to P9",
     facts(customer_reason="fraud_unauthorized", three_ds_authenticated="True", prior_disputes_90d="3"),
     "human_review", "P9"),
    ("authenticated fraud older than 120 days goes to P1",
     facts(customer_reason="fraud_unauthorized", three_ds_authenticated="True", days_since_transaction="150"),
     "human_review", "P1"),
    ("not authenticated but not a fraud claim is not P3",
     facts(customer_reason="item_not_received", three_ds_authenticated="False"), "request_info", "P7"),
    ("P3 exception for P8: unauthorized fraud over 1000 escalates",
     facts(customer_reason="fraud_unauthorized", three_ds_authenticated="False", amount_usd="4800"),
     "escalate_fraud", "P3"),
]


@pytest.mark.parametrize("name,case,decision,rule_id", EDGE, ids=[e[0] for e in EDGE])
def test_documented_edge_cases(rules, name, case, decision, rule_id):
    result = run(case, rules)
    assert (result.decision, result.rule_id) == (decision, rule_id)


FRAUD = dict(customer_reason="fraud_unauthorized", three_ds_authenticated="False")

CLASHES = [
    # (name, facts, decision, winning rule, other rules that must also be in matched)
    ("P3 over P9", facts(**FRAUD, prior_disputes_90d="5"), "escalate_fraud", "P3", {"P9"}),
    ("P3 over P8", facts(**FRAUD, amount_usd="3000"), "escalate_fraud", "P3", {"P8"}),
    ("P3 over P1", facts(**FRAUD, days_since_transaction="150"), "escalate_fraud", "P3", {"P1"}),
    ("P3 over P5", facts(**FRAUD, merchant_evidence=REFUNDED), "escalate_fraud", "P3", {"P5"}),
    ("P3 over P2", facts(**FRAUD, amount_usd="20", prior_disputes_90d="0"), "escalate_fraud", "P3", {"P2"}),
    ("P3 over everything", facts(**FRAUD, amount_usd="3000", prior_disputes_90d="6", days_since_transaction="300",
                                  merchant_evidence=REFUNDED), "escalate_fraud", "P3", {"P9", "P8", "P1", "P5"}),
    ("P9 over P8", facts(prior_disputes_90d="3", amount_usd="1200"), "human_review", "P9", {"P8"}),
    ("P9 over P1", facts(prior_disputes_90d="3", days_since_transaction="200"), "human_review", "P9", {"P1"}),
    ("P9 over P5", facts(prior_disputes_90d="3", merchant_evidence=REFUNDED), "human_review", "P9", {"P5"}),
    ("P9 over P6", facts(prior_disputes_90d="3", **DUP, amount_usd="50"),
     "human_review", "P9", set()),
    ("P8 over P1", facts(amount_usd="2000", days_since_transaction="200"), "human_review", "P8", {"P1"}),
    ("P8 over P5", facts(amount_usd="1500", merchant_evidence=REFUNDED), "human_review", "P8", {"P5"}),
    ("P8 over P4", facts(amount_usd="2000", customer_reason="item_not_received", **PROOF),
     "human_review", "P8", {"P4"}),
    ("P1 over P5", facts(days_since_transaction="130", merchant_evidence=REFUNDED), "human_review", "P1", {"P5"}),
    ("P1 over P4", facts(days_since_transaction="130", customer_reason="item_not_received", **PROOF),
     "human_review", "P1", {"P4"}),
    ("P1 over P6", facts(days_since_transaction="130", **DUP),
     "human_review", "P1", set()),
    ("P1 over P2", facts(days_since_transaction="130", amount_usd="20", prior_disputes_90d="0"),
     "human_review", "P1", {"P2"}),
    ("P5 over P6", facts(**DUP, merchant_evidence=REFUNDED),
     "deny_with_reason", "P5", {"P6"}),
    ("P5 over P2", facts(amount_usd="20", prior_disputes_90d="0", merchant_evidence=REFUNDED),
     "deny_with_reason", "P5", {"P2"}),
    ("P4 over P2", facts(amount_usd="20", prior_disputes_90d="0", customer_reason="item_not_received",
                         **PROOF), "human_review", "P4", {"P2"}),
    ("P6 over P2", facts(amount_usd="20", prior_disputes_90d="0", **DUP),
     "auto_credit", "P6", {"P2"}),
]


@pytest.mark.parametrize("name,case,decision,rule_id,others", CLASHES, ids=[c[0] for c in CLASHES])
def test_rule_order_clashes(rules, name, case, decision, rule_id, others):
    result = run(case, rules)
    assert (result.decision, result.rule_id) == (decision, rule_id)
    assert {rule_id} | others <= set(result.matched)


def test_matched_lists_every_rule_that_fired_before_order_was_applied(rules):
    case = facts(**FRAUD, amount_usd="3000", prior_disputes_90d="6", days_since_transaction="300",
                 merchant_evidence=REFUNDED)
    result = run(case, rules)
    assert isinstance(result.matched, list)
    assert rule_matches(result.matched) == {"P3", "P9", "P8", "P1", "P5"}


def test_matched_excludes_rules_whose_conditions_are_false(rules):
    result = run(facts(prior_disputes_90d="3"), rules)
    assert rule_matches(result.matched) == {"P9"}


def test_p5_and_p4_cannot_both_match_with_one_evidence_value(rules):
    # merchant_evidence holds a single value, so a refund and signed proof never match together.
    refund = run(facts(customer_reason="item_not_received", merchant_evidence=REFUNDED), rules)
    assert refund.rule_id == "P5"
    assert "P4" not in refund.matched
    signed = run(facts(customer_reason="item_not_received", **PROOF), rules)
    assert signed.rule_id == "P4"
    assert "P5" not in signed.matched


# ---------------------------------------------------------------------------
# Delivery confirmed is NOT signed delivery proof
# ---------------------------------------------------------------------------

def test_delivery_confirmed_alone_does_not_trigger_p4(rules):
    case = facts(customer_reason="item_not_received", delivery_confirmed="True", merchant_evidence="none provided")
    result = run(case, rules)
    assert "P4" not in result.matched
    assert (result.decision, result.rule_id) == ("request_info", "P7")


def test_terms_evidence_with_delivery_confirmed_is_not_signed_proof_small_amount(rules):
    # Shape of D-1033: 89.99 USD, 0 priors, day 118, delivery_confirmed True, evidence is only the terms.
    case = facts(customer_reason="item_not_received", amount_usd="89.99", days_since_transaction="118",
                 prior_disputes_90d="0", delivery_confirmed="True", merchant_evidence=TERMS)
    result = run(case, rules)
    assert (result.decision, result.rule_id) == ("auto_credit", "P2")
    assert "P4" not in result.matched


def test_terms_evidence_with_delivery_confirmed_is_not_signed_proof_mid_amount(rules):
    # Shape of D-1035: 899 USD, delivery_confirmed True, evidence is only the terms. No rule fits.
    case = facts(customer_reason="item_not_received", amount_usd="899", prior_disputes_90d="1",
                 delivery_confirmed="True", merchant_evidence=TERMS)
    result = run(case, rules)
    assert (result.decision, result.rule_id) == ("request_info", "P7")
    assert "P4" not in result.matched


def test_signed_proof_needs_the_customer_to_say_not_received(rules):
    case = facts(customer_reason="not_as_described", **PROOF)
    result = run(case, rules)
    assert "P4" not in result.matched
    assert result.rule_id == "P7"


def test_signed_proof_with_not_received_is_p4_even_when_delivery_confirmed_is_false(rules):
    case = facts(customer_reason="item_not_received", delivery_confirmed="False", **PROOF)
    assert run(case, rules).rule_id == "P4"


def test_delivery_confirmed_never_changes_any_decision(rules):
    for row in disputes():
        a = run({**row, "delivery_confirmed": "True"}, rules)
        b = run({**row, "delivery_confirmed": "False"}, rules)
        assert (a.decision, a.rule_id) == (b.decision, b.rule_id), row["dispute_id"]


# ---------------------------------------------------------------------------
# P7 default and input handling
# ---------------------------------------------------------------------------

def test_p7_default_when_nothing_matches(rules):
    result = run(facts(), rules)
    assert (result.decision, result.rule_id) == ("request_info", "P7")
    assert rule_matches(result.matched) == set()


def test_unknown_customer_reason_falls_to_p7(rules):
    result = run(facts(customer_reason="something_new"), rules)
    assert (result.decision, result.rule_id) == ("request_info", "P7")


def test_unknown_merchant_evidence_falls_to_p7(rules):
    result = run(facts(merchant_evidence="a handwritten note"), rules)
    assert (result.decision, result.rule_id) == ("request_info", "P7")


def test_extra_keys_are_ignored_and_the_label_is_never_used(rules):
    row = facts()
    row.update({"dispute_id": "D-9", "customer_id": "C-9", "merchant": "X", "category": "travel",
                "customer_narrative": "please refund me", "label": "auto_credit"})
    assert run(row, rules).decision == "request_info"


def test_boolean_text_is_case_insensitive(rules):
    a = run(facts(**{**FRAUD, "three_ds_authenticated": "false"}), rules)
    b = run(facts(**{**FRAUD, "three_ds_authenticated": "FALSE"}), rules)
    assert a.rule_id == b.rule_id == "P3"
    assert run(facts(customer_reason="fraud_unauthorized", three_ds_authenticated="true"), rules).rule_id == "P7"


def test_decide_does_not_change_the_facts(rules):
    case = facts(**FRAUD, amount_usd="3000")
    before = dict(case)
    run(case, rules)
    assert case == before


REQUIRED = ["amount_usd", "days_since_transaction", "customer_reason", "three_ds_authenticated",
            "prior_disputes_90d", "merchant_evidence",
            "same_order_duplicate", "signed_delivery_proof"]  # PHASE 3 CHANGE: the last two are new


@pytest.mark.parametrize("fact", REQUIRED)
def test_missing_fact_raises_and_names_the_fact(rules, fact):
    case = facts()
    del case[fact]
    with pytest.raises(PolicyConfigError, match=fact):
        run(case, rules)


def test_missing_prior_count_as_none_raises(rules):
    # The history tool can return no single count when a customer has several disputes.
    case = facts()
    case["prior_disputes_90d"] = None
    with pytest.raises(PolicyConfigError, match="prior_disputes_90d"):
        run(case, rules)


@pytest.mark.parametrize("fact,bad", [("amount_usd", "twelve"), ("amount_usd", ""),
                                      ("days_since_transaction", "soon"), ("prior_disputes_90d", "many")])
def test_non_numeric_fact_raises_and_names_the_fact(rules, fact, bad):
    with pytest.raises(PolicyConfigError, match=fact):
        run(facts(**{fact: bad}), rules)


# ---------------------------------------------------------------------------
# run_check(): agree or send to a person
# ---------------------------------------------------------------------------

def test_check_agrees_when_model_matches_the_rules(rules):
    res = run_check("auto_credit", facts(amount_usd="42.5", prior_disputes_90d="0"), rules)
    assert isinstance(res, CheckResult)
    assert res.agrees is True
    assert res.route == "accept"
    assert res.rule_decision == "auto_credit"
    assert res.rule_id == "P2"


def test_check_disagrees_and_routes_to_human_review(rules):
    res = run_check("auto_credit", facts(), rules)  # the rules say request_info (P7)
    assert res.agrees is False
    assert res.route == "human_review"
    assert res.rule_decision == "request_info"
    assert res.rule_id == "P7"


def test_check_flags_a_wrong_human_review_even_though_the_route_is_the_same(rules):
    # Shape of D-1033: the model sends it to a person but the rules say auto_credit.
    case = facts(customer_reason="item_not_received", amount_usd="89.99", days_since_transaction="118",
                 prior_disputes_90d="0", delivery_confirmed="True", merchant_evidence=TERMS)
    res = run_check("human_review", case, rules)
    assert res.agrees is False
    assert res.rule_decision == "auto_credit"
    assert res.rule_id == "P2"
    assert res.route == "human_review"


def test_check_agrees_when_model_and_rules_both_say_human_review(rules):
    res = run_check("human_review", facts(prior_disputes_90d="4"), rules)
    assert res.agrees is True and res.route == "accept" and res.rule_id == "P9"


def test_check_catches_the_model_missing_a_fraud_escalation(rules):
    res = run_check("request_info", facts(**FRAUD, days_since_transaction="200"), rules)
    assert res.agrees is False
    assert (res.rule_decision, res.rule_id) == ("escalate_fraud", "P3")
    assert res.route == "human_review"


def test_check_with_an_invalid_model_decision_disagrees(rules):
    for bad in ["approve", "", "AUTO_CREDIT maybe", None]:
        res = run_check(bad, facts(), rules)
        assert res.agrees is False, bad
        assert res.route == "human_review", bad
        assert res.rule_decision == "request_info"


def test_check_matches_decide(rules):
    case = facts(prior_disputes_90d="3")
    d = run(case, rules)
    res = run_check(d.decision, case, rules)
    assert (res.rule_decision, res.rule_id) == (d.decision, d.rule_id)
    assert res.agrees is True


def test_check_with_missing_fact_raises(rules):
    case = facts()
    del case["amount_usd"]
    with pytest.raises(PolicyConfigError, match="amount_usd"):
        run_check("request_info", case, rules)


def test_check_follows_the_config(tmp_path):
    data = read_config()
    for r in data["rules"]:
        if r["id"] == "P2":
            r["outcome"] = "request_info"
    changed = load_rules(write_config(tmp_path, data))
    small = facts(amount_usd="50", prior_disputes_90d="0")
    assert run_check("request_info", small, changed).agrees is True
    assert run_check("auto_credit", small, changed).agrees is False


# ---------------------------------------------------------------------------
# Parity with the 40 labelled cases in data/disputes.csv
# ---------------------------------------------------------------------------

def test_parity_with_every_label_in_disputes_csv(rules):
    rows = disputes()
    assert len(rows) == 40
    wrong = [(r["dispute_id"], r["label"], run(r, rules).decision)
             for r in rows if run(r, rules).decision != r["label"]]
    assert wrong == []


def test_parity_every_decision_type_appears_in_the_dataset(rules):
    # Each decision type should come out of the engine at least once on the 40 cases.
    seen = {run(r, rules).decision for r in disputes()}
    assert seen == set(ALLOWED_DECISIONS)


def test_check_accepts_every_label_and_rejects_every_other_decision(rules):
    for row in disputes():
        assert run_check(row["label"], row, rules).agrees is True, row["dispute_id"]
        for other in ALLOWED_DECISIONS:
            if other != row["label"]:
                res = run_check(other, row, rules)
                assert res.agrees is False, (row["dispute_id"], other)
                assert res.route == "human_review"
