"""Tests for how the policy rules use the judgment facts (phase 3, part B), written before the code.

Owner decision: the data decides. The customer's own words can only make a decision MORE careful. They can
block the P6 refund. They can never create a refund, and never cancel a fraud escalation. Signed delivery
proof is read from the merchant evidence only.
"""
import csv
import itertools

import pytest
import yaml

from conftest import ROOT, dispute_rows, holdout_rows, judgment_values, load_judgment_fixture
from dispute_triage.policy_engine import ALLOWED_DECISIONS, check, decide, load_rules

BASE = {
    "amount_usd": "500.0", "days_since_transaction": "10", "customer_reason": "not_as_described",
    "delivery_confirmed": "False", "three_ds_authenticated": "True", "prior_disputes_90d": "1",
    "merchant_evidence": "none provided", "same_order_duplicate": "no", "signed_delivery_proof": "no",
}
DUP_REASON = {"customer_reason": "duplicate_charge"}
NOT_RECEIVED = {"customer_reason": "item_not_received"}
FRAUD = {"customer_reason": "fraud_unauthorized", "three_ds_authenticated": "False"}


def facts(**over):
    out = dict(BASE)
    out.update({k: str(v) for k, v in over.items()})
    return out


@pytest.fixture(scope="module")
def rules():
    rs = load_rules()
    assert len(rs.rules) == 9
    return rs


def config_conditions(rule_id):
    data = yaml.safe_load((ROOT / "data" / "policy_rules.yaml").read_text(encoding="utf-8"))
    rule = next(r for r in data["rules"] if r["id"] == rule_id)
    return [(c["fact"], c["op"], str(c["value"]).lower()) for c in rule.get("conditions") or []]


# ---------------------------------------------------------------------------
# The config says what the owner decided
# ---------------------------------------------------------------------------

def test_p3_reads_only_the_reason_code_and_the_3ds_flag():
    c = config_conditions("P3")
    assert {f for f, _, _ in c} == {"customer_reason", "three_ds_authenticated"}
    assert ("customer_reason", "eq", "fraud_unauthorized") in c
    assert ("three_ds_authenticated", "eq", "false") in c


def test_p4_reads_the_signed_proof_fact_and_the_reason_code_not_an_exact_string():
    c = config_conditions("P4")
    assert ("signed_delivery_proof", "eq", "yes") in c
    assert ("customer_reason", "eq", "item_not_received") in c
    assert "merchant_evidence" not in {f for f, _, _ in c}


def test_p6_needs_the_reason_code_and_a_clear_duplicate_and_an_amount_under_1000():
    c = config_conditions("P6")
    assert ("customer_reason", "eq", "duplicate_charge") in c
    assert ("same_order_duplicate", "eq", "yes") in c
    assert ("amount_usd", "lt", "1000") in c or ("amount_usd", "lt", "1000.0") in c


def test_p5_and_p2_do_not_read_judgment_facts():
    for rid in ("P1", "P2", "P5", "P8", "P9"):
        assert not ({f for f, _, _ in config_conditions(rid)} & {"same_order_duplicate", "signed_delivery_proof"}), rid


# ---------------------------------------------------------------------------
# P6: the story can block a refund, never create one
# ---------------------------------------------------------------------------

P6_TABLE = [
    ("duplicate reason and clear duplicate", facts(**DUP_REASON, same_order_duplicate="yes"), "auto_credit", "P6"),
    ("story says two separate orders (no)", facts(**DUP_REASON, same_order_duplicate="no"), "request_info", "P7"),
    ("customer is unsure", facts(**DUP_REASON, same_order_duplicate="unsure"), "request_info", "P7"),
    ("unknown value is not a yes", facts(**DUP_REASON, same_order_duplicate="maybe"), "request_info", "P7"),
    ("YES in capitals is yes", facts(**DUP_REASON, same_order_duplicate="YES"), "auto_credit", "P6"),
    ("story shows a duplicate but the reason code is wrong_amount (H-2024 shape)",
     facts(customer_reason="wrong_amount", amount_usd="72.00", prior_disputes_90d="2", same_order_duplicate="yes"),
     "request_info", "P7"),
    ("story shows a duplicate but the reason code is not_as_described",
     facts(customer_reason="not_as_described", same_order_duplicate="yes"), "request_info", "P7"),
    ("duplicate over 999.99 still P6", facts(**DUP_REASON, same_order_duplicate="yes", amount_usd="999.99"),
     "auto_credit", "P6"),
    ("duplicate at 1000 goes to P8", facts(**DUP_REASON, same_order_duplicate="yes", amount_usd="1000"),
     "human_review", "P8"),
    ("blocked duplicate on a small amount still gets P2 from the data",
     facts(**DUP_REASON, same_order_duplicate="no", amount_usd="34.50", prior_disputes_90d="0"),
     "auto_credit", "P2"),
    ("unsure duplicate with 1 prior and a mid amount is P7",
     facts(**DUP_REASON, same_order_duplicate="unsure", amount_usd="180", prior_disputes_90d="1"),
     "request_info", "P7"),
]


@pytest.mark.parametrize("name,case,decision,rule_id", P6_TABLE, ids=[t[0] for t in P6_TABLE])
def test_p6_table(rules, name, case, decision, rule_id):
    d = decide(case, rules)
    assert (d.decision, d.rule_id) == (decision, rule_id)


# ---------------------------------------------------------------------------
# P4: signed proof is a fact read from the merchant evidence, wording can vary
# ---------------------------------------------------------------------------

P4_TABLE = [
    ("signed yes with unusual wording", facts(**NOT_RECEIVED, signed_delivery_proof="yes",
                                              merchant_evidence="POD with signature"), "human_review", "P4"),
    ("signed yes with the old exact string", facts(**NOT_RECEIVED, signed_delivery_proof="yes",
                                                   merchant_evidence="signed delivery proof attached"), "human_review", "P4"),
    ("old exact string but the fact says no", facts(**NOT_RECEIVED, signed_delivery_proof="no",
                                                    merchant_evidence="signed delivery proof attached"), "request_info", "P7"),
    ("tracking only", facts(**NOT_RECEIVED, signed_delivery_proof="no",
                            merchant_evidence="carrier tracking shows delivered"), "request_info", "P7"),
    ("signed yes but the customer did not say not received", facts(customer_reason="wrong_amount",
                                                                  signed_delivery_proof="yes"), "request_info", "P7"),
    ("signed yes while delivery_confirmed is False", facts(**NOT_RECEIVED, signed_delivery_proof="yes",
                                                           delivery_confirmed="False"), "human_review", "P4"),
    ("a refund by the merchant comes before P4", facts(**NOT_RECEIVED, signed_delivery_proof="yes",
                                                       merchant_evidence="refund already issued by merchant"),
     "deny_with_reason", "P5"),
    ("signed proof on a small amount beats P2", facts(**NOT_RECEIVED, signed_delivery_proof="yes", amount_usd="20",
                                                      prior_disputes_90d="0"), "human_review", "P4"),
]


@pytest.mark.parametrize("name,case,decision,rule_id", P4_TABLE, ids=[t[0] for t in P4_TABLE])
def test_p4_table(rules, name, case, decision, rule_id):
    d = decide(case, rules)
    assert (d.decision, d.rule_id) == (decision, rule_id)


# ---------------------------------------------------------------------------
# P3: the story is ignored
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("dup,signed", list(itertools.product(["yes", "no", "unsure"], ["yes", "no"])))
def test_a_fraud_reason_without_3ds_escalates_whatever_the_judgment_facts_say(rules, dup, signed):
    case = facts(**FRAUD, same_order_duplicate=dup, signed_delivery_proof=signed,
                 customer_narrative="I did make this purchase but I cancelled the next day.")
    d = decide(case, rules)
    assert (d.decision, d.rule_id) == ("escalate_fraud", "P3")


def test_a_fraud_reason_with_3ds_is_not_p3_whatever_the_story_says(rules):
    d = decide(facts(customer_reason="fraud_unauthorized", three_ds_authenticated="True",
                     customer_narrative="I never made this purchase, I am sure."), rules)
    assert d.rule_id != "P3"


def test_the_story_alone_cannot_make_a_fraud_escalation(rules):
    d = decide(facts(customer_reason="not_as_described", three_ds_authenticated="False",
                     customer_narrative="Someone stole my card and I never made this purchase."), rules)
    assert d.rule_id != "P3"


# ---------------------------------------------------------------------------
# Properties over every case we have (40 + 34)
# ---------------------------------------------------------------------------

def all_rows():
    fx40 = load_judgment_fixture("judgment_facts_40.json")
    fxh = load_judgment_fixture("judgment_facts_holdout.json")
    out = []
    for r in dispute_rows():
        out.append({**r, **judgment_values(fx40[r["dispute_id"]])})
    for r in holdout_rows():
        out.append({**r, **judgment_values(fxh[r["dispute_id"]])})
    return out


def test_there_are_74_rows_to_check():
    assert len(all_rows()) == 74


def test_the_duplicate_fact_never_matters_unless_the_reason_code_is_duplicate_charge(rules):
    for r in all_rows():
        if r["customer_reason"] == "duplicate_charge":
            continue
        got = {v: decide({**r, "same_order_duplicate": v}, rules).decision for v in ("yes", "no", "unsure")}
        assert len(set(got.values())) == 1, (r["dispute_id"], got)


def test_a_story_can_only_remove_a_refund_never_add_one(rules):
    for r in all_rows():
        yes = decide({**r, "same_order_duplicate": "yes"}, rules)
        no = decide({**r, "same_order_duplicate": "no"}, rules)
        unsure = decide({**r, "same_order_duplicate": "unsure"}, rules)
        assert no.decision == unsure.decision, r["dispute_id"]
        if yes.decision != no.decision:
            assert yes.decision == "auto_credit" and yes.rule_id == "P6", r["dispute_id"]
            assert r["customer_reason"] == "duplicate_charge", r["dispute_id"]


def test_signed_proof_can_only_turn_a_case_into_human_review(rules):
    for r in all_rows():
        yes = decide({**r, "signed_delivery_proof": "yes"}, rules)
        no = decide({**r, "signed_delivery_proof": "no"}, rules)
        if yes.decision != no.decision:
            assert (yes.decision, yes.rule_id) == ("human_review", "P4"), r["dispute_id"]
            assert r["customer_reason"] == "item_not_received", r["dispute_id"]


def test_no_judgment_fact_can_cancel_a_fraud_escalation(rules):
    seen = 0
    for r in all_rows():
        if r["customer_reason"] == "fraud_unauthorized" and r["three_ds_authenticated"] == "False":
            seen += 1
            for dup, signed in itertools.product(["yes", "no", "unsure"], ["yes", "no"]):
                d = decide({**r, "same_order_duplicate": dup, "signed_delivery_proof": signed}, rules)
                assert d.decision == "escalate_fraud", r["dispute_id"]
    assert seen >= 10


# ---------------------------------------------------------------------------
# Parity with the hand labels
# ---------------------------------------------------------------------------

def test_the_40_cases_match_their_labels_with_the_fixture_facts(rules):
    fx = load_judgment_fixture("judgment_facts_40.json")
    rows = dispute_rows()
    assert len(rows) == 40
    wrong = []
    for r in rows:
        d = decide({**r, **judgment_values(fx[r["dispute_id"]])}, rules)
        if d.decision != r["label"]:
            wrong.append((r["dispute_id"], r["label"], d.decision, d.rule_id))
    assert wrong == []


HOLDOUT_IDS = [r["dispute_id"] for r in holdout_rows()]


def test_the_holdout_has_34_cases():
    assert len(HOLDOUT_IDS) == 34


@pytest.mark.parametrize("dispute_id", HOLDOUT_IDS)
def test_each_holdout_case_matches_its_hand_label_with_the_fixture_facts(rules, dispute_id):
    r = next(x for x in holdout_rows() if x["dispute_id"] == dispute_id)
    fx = load_judgment_fixture("judgment_facts_holdout.json")
    d = decide({**r, **judgment_values(fx[dispute_id])}, rules)
    assert (d.decision) == r["label"], (dispute_id, d.rule_id, r["label_rationale"])


def test_the_five_judgment_shapes_in_plain_words(rules):
    fx = load_judgment_fixture("judgment_facts_holdout.json")
    rows = {r["dispute_id"]: r for r in holdout_rows()}
    want = {
        "H-2019": "request_info",   # two separate orders: the story blocks the refund
        "H-2022": "human_review",   # signed proof in the merchant's own words
        "H-2023": "escalate_fraud",  # data says fraud and no 3DS: the story cannot cancel it
        "H-2024": "request_info",   # story shows a duplicate but the reason code says wrong_amount: no refund
        "H-2028": "request_info",   # customer unsure: the story blocks the refund
    }
    for did, decision in want.items():
        d = decide({**rows[did], **judgment_values(fx[did])}, rules)
        assert d.decision == decision, (did, d.rule_id)
        assert rows[did]["label"] == decision, did


def test_check_accepts_the_label_and_rejects_the_others_on_the_holdout(rules):
    fx = load_judgment_fixture("judgment_facts_holdout.json")
    for r in holdout_rows():
        merged = {**r, **judgment_values(fx[r["dispute_id"]])}
        assert check(r["label"], merged, rules).agrees is True, r["dispute_id"]
        for other in ALLOWED_DECISIONS:
            if other != r["label"]:
                res = check(other, merged, rules)
                assert res.agrees is False and res.route == "human_review", (r["dispute_id"], other)


def test_holdout_label_counts_after_the_owner_decision():
    from collections import Counter

    assert Counter(r["label"] for r in holdout_rows()) == {
        "request_info": 10, "human_review": 10, "auto_credit": 7, "escalate_fraud": 5, "deny_with_reason": 2}


def test_the_holdout_readme_states_the_decision_rule():
    text = (ROOT / "data" / "holdout" / "README.md").read_text(encoding="utf-8")
    assert "more careful" in text and "never earn a refund" in text
