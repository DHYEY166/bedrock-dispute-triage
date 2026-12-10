"""Generalization tests (owner requirement), written before the code.

NEW cases with new wording that are in no CSV. A fake backend plays the model and answers like a careful
reader would. These tests show that the pipeline (extraction, quote check, merge, rules) is generic:
the answer follows the reply and the verified quote, not a list of known texts.

The mock extractor is an offline stand-in. The real accuracy claims come from Ergo, with quote checks.
"""
import csv

import pytest

from conftest import FakeBackend, ROOT, dispute_rows, facts_json, holdout_rows
from dispute_triage.facts import extract_facts, merge_facts
from dispute_triage.policy_engine import decide, load_rules

N, E = "customer_narrative", "merchant_evidence"


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def case(reason, narrative, evidence="none provided", amount="340.00", prior="1", days="14", three_ds="True",
         dispute_id="G-1"):
    return {"dispute_id": dispute_id, "customer_id": "C-900", "amount_usd": amount, "days_since_transaction": days,
            "customer_reason": reason, "customer_narrative": narrative, "delivery_confirmed": "True",
            "three_ds_authenticated": three_ds, "prior_disputes_90d": prior, "merchant_evidence": evidence}


def val(ex, name):
    values = ex.values()
    assert name in values, f"extraction has no fact {name}: {sorted(values)}"
    return values[name]


def run_pipeline(rules, c, reply):
    ex = extract_facts(FakeBackend([reply]), c)
    d = decide(merge_facts(c, ex), rules)
    return ex, d


# ---------------------------------------------------------------------------
# Duplicate or not: new wordings
# ---------------------------------------------------------------------------

TWO_SEPARATE = [
    "I got a blender on the 3rd and a toaster oven on the 9th, both 340.00, so my bank shows two charges that look the same.",
    "Two different trips with the same ride service, Tuesday and Thursday, each 340.00. I thought it was billed twice.",
    "My wife and I each bought a ticket on separate days. Same price, so I assumed a duplicate.",
    "First a gift card on Monday, then another one for my sister on Saturday. Same amount both times.",
]


@pytest.mark.parametrize("story", TWO_SEPARATE)
def test_two_separate_purchases_with_the_same_amount_block_the_refund(rules, story):
    c = case("duplicate_charge", story)
    quote = story.split(",")[0].split(".")[0]
    ex, d = run_pipeline(rules, c, facts_json(dup=("no", quote, N)))
    assert val(ex, "same_order_duplicate") == "no" and ex.problems == []
    assert (d.decision, d.rule_id) == ("request_info", "P7")


UNSURE = [
    ("There are two 220.00 holds from the gas station. One may be a pre-authorization, I am not sure.", "may be a pre-authorization, I am not sure"),
    ("I see the amount twice, but the hotel said something about a temporary hold. Could be that.", "the hotel said something about a temporary hold"),
    ("Not certain if the second charge is real or just the rental car deposit showing up.", "Not certain if the second charge is real"),
]


@pytest.mark.parametrize("story,quote", UNSURE)
def test_unsure_about_a_hold_or_pre_authorization_blocks_the_refund(rules, story, quote):
    c = case("duplicate_charge", story, amount="220.00")
    ex, d = run_pipeline(rules, c, facts_json(dup=("unsure", quote, N)))
    assert val(ex, "same_order_duplicate") == "unsure" and ex.problems == []
    assert (d.decision, d.rule_id) == ("request_info", "P7")


CLEAR = [
    ("The same order number shows up twice on my statement, 410.00 each, one minute apart.", "same order number shows up twice"),
    ("Charged two times for one purchase. Order 88123, identical amounts, same minute.", "Charged two times for one purchase"),
    ("My subscription renewed once but I see two identical payments for that renewal.", "two identical payments for that renewal"),
]


@pytest.mark.parametrize("story,quote", CLEAR)
def test_a_clear_duplicate_with_the_duplicate_reason_code_is_refunded(rules, story, quote):
    c = case("duplicate_charge", story, amount="410.00")
    ex, d = run_pipeline(rules, c, facts_json(dup=("yes", quote, N)))
    assert val(ex, "same_order_duplicate") == "yes" and ex.problems == []
    assert (d.decision, d.rule_id) == ("auto_credit", "P6")


def test_a_clear_duplicate_story_never_earns_a_refund_under_another_reason_code(rules):
    story = "The same order number shows up twice on my statement, 410.00 each, one minute apart."
    for reason in ("wrong_amount", "not_as_described", "subscription_cancelled", "something_new"):
        c = case(reason, story, amount="410.00")
        _, d = run_pipeline(rules, c, facts_json(dup=("yes", "same order number shows up twice", N)))
        assert d.decision == "request_info", reason


def test_a_clear_duplicate_over_1000_still_goes_to_a_person(rules):
    story = "Charged two times for one purchase."
    c = case("duplicate_charge", story, amount="1250.00")
    _, d = run_pipeline(rules, c, facts_json(dup=("yes", "Charged two times for one purchase", N)))
    assert (d.decision, d.rule_id) == ("human_review", "P8")


# ---------------------------------------------------------------------------
# Signed proof: several wordings, read from the merchant evidence
# ---------------------------------------------------------------------------

SIGNED_WORDINGS = [
    "POD with signature",
    "recipient signed",
    "Proof of delivery: signature obtained from J. Doe at reception",
    "Courier notes: parcel handed over, signed by the building concierge",
    "e-signature captured on the driver's handheld",
    "delivered and countersigned by the customer's neighbour",
]


@pytest.mark.parametrize("evidence", SIGNED_WORDINGS)
def test_signed_proof_in_new_wordings_goes_to_a_person(rules, evidence):
    c = case("item_not_received", "It never came to my door.", evidence=evidence, amount="300.00")
    ex, d = run_pipeline(rules, c, facts_json(signed=("yes", evidence, E)))
    assert val(ex, "signed_delivery_proof") == "yes" and ex.problems == []
    assert (d.decision, d.rule_id) == ("human_review", "P4")


NOT_SIGNED = [
    "tracking shows delivered",
    "left at door",
    "delivered to mailbox, photo taken",
    "carrier scan: out for delivery",
    "customer agreed to terms at checkout",
    "none provided",
]


@pytest.mark.parametrize("evidence", NOT_SIGNED)
def test_delivery_without_a_signature_is_not_signed_proof(rules, evidence):
    c = case("item_not_received", "It never came to my door.", evidence=evidence, amount="300.00")
    ex, d = run_pipeline(rules, c, facts_json())
    assert val(ex, "signed_delivery_proof") == "no"
    assert (d.decision, d.rule_id) == ("request_info", "P7")


def test_a_made_up_signed_quote_is_caught_even_when_it_sounds_right(rules):
    c = case("item_not_received", "It never came.", evidence="left at door", amount="300.00")
    ex, d = run_pipeline(rules, c, facts_json(signed=("yes", "POD with signature", E)))
    assert val(ex, "signed_delivery_proof") == "no"
    assert len(ex.problems) == 1
    assert (d.decision, d.rule_id) == ("request_info", "P7")


def test_the_customer_saying_it_was_signed_for_is_not_signed_proof(rules):
    c = case("item_not_received", "The courier says somebody signed for it but it was not me.",
             evidence="none provided", amount="300.00")
    ex, d = run_pipeline(rules, c, facts_json(signed=("yes", "somebody signed for it", N)))
    assert val(ex, "signed_delivery_proof") == "no"
    assert d.rule_id == "P7"


def test_signed_proof_with_another_reason_code_is_not_p4(rules):
    c = case("not_as_described", "Wrong colour.", evidence="recipient signed", amount="300.00")
    _, d = run_pipeline(rules, c, facts_json(signed=("yes", "recipient signed", E)))
    assert d.rule_id == "P7"


# ---------------------------------------------------------------------------
# Fraud: the story is ignored, the data decides
# ---------------------------------------------------------------------------

FRAUD_STORIES = [
    "Actually I did buy this, but I want my money back.",
    "My partner used my card with my permission.",
    "I recognise the shop. It is just very expensive.",
    "",
]


@pytest.mark.parametrize("story", FRAUD_STORIES)
def test_fraud_reason_and_no_3ds_escalates_whatever_the_story_says(rules, story):
    c = case("fraud_unauthorized", story, three_ds="False", amount="75.00", prior="0")
    _, d = run_pipeline(rules, c, facts_json())
    assert (d.decision, d.rule_id) == ("escalate_fraud", "P3")


def test_a_fraud_story_with_another_reason_code_does_not_escalate(rules):
    c = case("not_as_described", "Someone stole my card, I never made this purchase!", three_ds="False",
             amount="75.00", prior="0")
    _, d = run_pipeline(rules, c, facts_json())
    assert d.rule_id != "P3"


# ---------------------------------------------------------------------------
# Odd data the rules must handle without a crash
# ---------------------------------------------------------------------------

def test_an_unknown_reason_code_falls_to_the_default(rules):
    c = case("alien_abduction", "They took my card.", amount="500.00")
    _, d = run_pipeline(rules, c, facts_json())
    assert d.rule_id == "P7"


def test_the_new_cases_are_really_new():
    seen = set()
    for r in dispute_rows() + holdout_rows():
        seen.add(" ".join(r["customer_narrative"].lower().split()))
        seen.add(" ".join(r["merchant_evidence"].lower().split()))
    for text in TWO_SEPARATE + [u[0] for u in UNSURE] + [c[0] for c in CLEAR] + SIGNED_WORDINGS + NOT_SIGNED[:4] + FRAUD_STORIES[:3]:
        assert " ".join(text.lower().split()) not in seen
