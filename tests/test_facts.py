"""Tests for fact extraction (phase 3, part A), written before the code (red phase).

The real path has no keyword or regex lists. The model reads the text and answers yes, no or unsure
with a quote. Plain code only checks that the quote really is in the named text.
"""
import json

import pytest

from conftest import FakeBackend, RoutedBackend, dispute_rows, facts_json, holdout_rows, load_judgment_fixture, row_by_id
from dispute_triage.backends import MockBackend, TransientBackendError
from dispute_triage.facts import (
    EXTRACTION_MARKER,
    FACT_SOURCES,
    JUDGMENT_FACTS,
    ExtractedFacts,
    ExtractionError,
    FactAnswer,
    build_extraction_prompt,
    extract_facts,
    merge_facts,
    parse_extraction,
    verify_quotes,
)

N, E = "customer_narrative", "merchant_evidence"

CASE = {
    "dispute_id": "X-1",
    "customer_reason": "duplicate_charge",
    "customer_narrative": "I was charged twice for the same order on the same day.",
    "merchant_evidence": "delivery signed for by the recipient, signature on file",
    "amount_usd": "245.0",
    "label": "LABEL_SENTINEL_auto_credit",
    "label_rationale": "RATIONALE_SENTINEL P6 because",
    "kind": "KIND_SENTINEL",
}


def fact(ex, name):
    assert isinstance(ex, ExtractedFacts), type(ex)
    assert name in ex.facts, f"extraction has no fact {name}: {sorted(ex.facts)}"
    return ex.facts[name]


def extracted(dup=("yes", "charged twice for the same order", N), signed=("no", None, None)):
    return ExtractedFacts(facts={
        "same_order_duplicate": FactAnswer(*dup),
        "signed_delivery_proof": FactAnswer(*signed),
    })


# ---------------------------------------------------------------------------
# What the module promises
# ---------------------------------------------------------------------------

def test_the_judgment_facts_and_their_allowed_values():
    assert set(JUDGMENT_FACTS) == {"same_order_duplicate", "signed_delivery_proof"}
    assert set(JUDGMENT_FACTS["same_order_duplicate"]) == {"yes", "no", "unsure"}
    assert set(JUDGMENT_FACTS["signed_delivery_proof"]) == {"yes", "no"}


def test_signed_proof_may_only_be_quoted_from_the_merchant_evidence():
    assert set(FACT_SOURCES["signed_delivery_proof"]) == {E}
    assert N in FACT_SOURCES["same_order_duplicate"]


# ---------------------------------------------------------------------------
# build_extraction_prompt
# ---------------------------------------------------------------------------

def test_prompt_has_the_marker_the_texts_and_the_fact_names():
    p = build_extraction_prompt(CASE)
    assert isinstance(p, str) and EXTRACTION_MARKER in p
    assert CASE["customer_narrative"] in p
    assert CASE["merchant_evidence"] in p
    assert "X-1" in p
    for name in JUDGMENT_FACTS:
        assert name in p
    for word in ("yes", "no", "unsure", "quote"):
        assert word in p


def test_prompt_never_shows_the_label_or_the_hand_notes():
    p = build_extraction_prompt(CASE)
    assert "LABEL_SENTINEL" not in p and "RATIONALE_SENTINEL" not in p and "KIND_SENTINEL" not in p
    assert "label_rationale" not in p


def test_prompt_is_deterministic():
    assert build_extraction_prompt(CASE) == build_extraction_prompt(dict(CASE))


@pytest.mark.parametrize("case", [
    {},
    {"dispute_id": "X-2"},
    {"dispute_id": "X-3", "customer_narrative": None, "merchant_evidence": None},
    {"dispute_id": "X-4", "customer_narrative": 12345, "merchant_evidence": ["a", "b"]},
    {"dispute_id": "X-5", "customer_narrative": "", "merchant_evidence": ""},
], ids=["empty", "id only", "none values", "wrong types", "blank texts"])
def test_prompt_never_crashes_on_broken_cases(case):
    p = build_extraction_prompt(case)
    assert isinstance(p, str) and EXTRACTION_MARKER in p


# ---------------------------------------------------------------------------
# parse_extraction
# ---------------------------------------------------------------------------

def test_parse_valid_reply():
    ex = parse_extraction(facts_json(dup=("yes", "charged twice", N), signed=("yes", "signature on file", E)))
    assert (fact(ex, "same_order_duplicate").value, fact(ex, "same_order_duplicate").quote,
            fact(ex, "same_order_duplicate").source) == ("yes", "charged twice", N)
    assert (fact(ex, "signed_delivery_proof").value, fact(ex, "signed_delivery_proof").source) == ("yes", E)
    assert ex.values() == {"same_order_duplicate": "yes", "signed_delivery_proof": "yes"}
    assert ex.problems == []


def test_parse_no_from_absence_has_no_quote():
    ex = parse_extraction(facts_json())
    assert fact(ex, "same_order_duplicate").quote is None
    assert fact(ex, "signed_delivery_proof").value == "no"


def test_parse_ignores_extra_top_level_keys():
    ex = parse_extraction(facts_json(note="MOCK RESULT for testing only."))
    assert set(ex.facts) == set(JUDGMENT_FACTS)


def test_to_dict_is_json_ready():
    ex = parse_extraction(facts_json(dup=("unsure", "not sure", N)))
    d = json.loads(json.dumps(ex.to_dict()))
    assert "same_order_duplicate" in d, sorted(d)
    assert d["same_order_duplicate"] == {"value": "unsure", "quote": "not sure", "source": N}


BAD_REPLIES = {
    "not json": "this is not json",
    "empty": "",
    "a list": "[]",
    "a number": "42",
    "missing fact": json.dumps({"same_order_duplicate": {"value": "no", "quote": None, "source": None}}),
    "unknown value": facts_json(dup=("maybe", None, None)),
    "unsure not allowed for signed proof": facts_json(signed=("unsure", None, None)),
    "value is a bool": facts_json(dup=(True, None, None)),
    "value is missing": json.dumps({"same_order_duplicate": {"quote": None, "source": None},
                                    "signed_delivery_proof": {"value": "no", "quote": None, "source": None}}),
    "quote is a number": facts_json(dup=("yes", 123, N)),
    "unknown source": facts_json(dup=("yes", "x", "somewhere_else")),
    "fact is a string": json.dumps({"same_order_duplicate": "yes", "signed_delivery_proof": "no"}),
}


@pytest.mark.parametrize("text", list(BAD_REPLIES.values()), ids=list(BAD_REPLIES))
def test_parse_rejects_bad_replies(text):
    with pytest.raises(ExtractionError):
        parse_extraction(text)


def test_extraction_error_is_a_value_error():
    assert issubclass(ExtractionError, ValueError)


# ---------------------------------------------------------------------------
# verify_quotes
# ---------------------------------------------------------------------------

def test_a_quote_in_the_named_text_passes():
    ex = extracted()
    assert verify_quotes(ex, CASE) == []
    assert fact(ex, "same_order_duplicate").value == "yes"
    assert ex.problems == []


def test_quote_with_extra_whitespace_and_other_case_passes():
    ex = extracted(dup=("yes", "  CHARGED   twice\nfor the   SAME order ", N))
    assert verify_quotes(ex, CASE) == []
    assert fact(ex, "same_order_duplicate").value == "yes"


def test_text_with_odd_whitespace_still_matches_a_clean_quote():
    case = dict(CASE, customer_narrative="I was charged  twice\n for the same\torder.")
    ex = extracted(dup=("yes", "charged twice for the same order", N))
    assert verify_quotes(ex, case) == []


def test_quote_not_in_the_text_downgrades_a_duplicate_to_unsure():
    ex = extracted(dup=("yes", "my card was cloned in a shop", N))
    problems = verify_quotes(ex, CASE)
    assert len(problems) == 1 and "same_order_duplicate" in problems[0]
    assert fact(ex, "same_order_duplicate").value == "unsure"
    assert ex.problems == problems


def test_quote_not_in_the_evidence_downgrades_signed_proof_to_no():
    ex = extracted(signed=("yes", "driver photographed the passport", E))
    problems = verify_quotes(ex, CASE)
    assert len(problems) == 1 and "signed_delivery_proof" in problems[0]
    assert fact(ex, "signed_delivery_proof").value == "no"


def test_a_real_quote_from_the_wrong_field_does_not_count():
    # The quote is in the narrative, but the answer says it came from the merchant evidence.
    ex = extracted(signed=("yes", "charged twice for the same order", E))
    assert verify_quotes(ex, CASE) != []
    assert fact(ex, "signed_delivery_proof").value == "no"


def test_signed_proof_quoted_from_the_customers_story_is_refused():
    # Signed proof is merchant data. The customer saying "someone signed for it" is not proof.
    case = dict(CASE, customer_narrative="The courier told me somebody signed for it.", merchant_evidence="none provided")
    ex = extracted(signed=("yes", "somebody signed for it", N))
    problems = verify_quotes(ex, case)
    assert problems != []
    assert fact(ex, "signed_delivery_proof").value == "no"


def test_yes_without_any_quote_is_downgraded():
    for quote in (None, "", "   "):
        ex = extracted(dup=("yes", quote, N))
        assert verify_quotes(ex, CASE) != []
        assert fact(ex, "same_order_duplicate").value == "unsure"


def test_no_and_unsure_without_a_quote_are_fine():
    ex = extracted(dup=("no", None, None), signed=("no", None, None))
    assert verify_quotes(ex, CASE) == []
    ex = extracted(dup=("unsure", None, None))
    assert verify_quotes(ex, CASE) == []
    assert fact(ex, "same_order_duplicate").value == "unsure"


def test_no_with_a_made_up_quote_is_downgraded_to_unsure():
    ex = extracted(dup=("no", "I bought two different items on two days", N))
    assert verify_quotes(ex, CASE) != []
    assert fact(ex, "same_order_duplicate").value == "unsure"


def test_unsure_with_a_made_up_quote_stays_unsure_and_is_reported():
    ex = extracted(dup=("unsure", "it might be a deposit", N))
    assert verify_quotes(ex, CASE) != []
    assert fact(ex, "same_order_duplicate").value == "unsure"


@pytest.mark.parametrize("narrative", ["", None, "   ", 0, ["x"]])
def test_an_empty_or_broken_text_cannot_support_a_quote(narrative):
    case = dict(CASE, customer_narrative=narrative)
    ex = extracted(dup=("yes", "charged twice for the same order", N))
    problems = verify_quotes(ex, case)
    assert problems != []
    assert fact(ex, "same_order_duplicate").value == "unsure"


def test_empty_text_with_honest_no_answers_has_no_problem():
    case = {"dispute_id": "X-9", "customer_narrative": "", "merchant_evidence": ""}
    assert verify_quotes(extracted(dup=("no", None, None)), case) == []


def test_missing_fields_in_the_case_do_not_crash():
    assert verify_quotes(extracted(), {}) != []


def test_unknown_source_name_is_a_problem():
    ex = extracted(dup=("yes", "charged twice", "the_moon"))
    assert verify_quotes(ex, CASE) != []
    assert fact(ex, "same_order_duplicate").value == "unsure"


def test_verify_reports_one_problem_per_bad_fact():
    ex = extracted(dup=("yes", "nonsense one", N), signed=("yes", "nonsense two", E))
    problems = verify_quotes(ex, CASE)
    assert len(problems) == 2


# ---------------------------------------------------------------------------
# extract_facts with a fake backend
# ---------------------------------------------------------------------------

def test_extract_makes_one_call_and_verifies():
    b = FakeBackend([facts_json(dup=("yes", "charged twice for the same order", N))])
    ex = extract_facts(b, CASE)
    assert len(b.calls) == 1
    assert EXTRACTION_MARKER in b.calls[0][0]["text"]
    assert fact(ex, "same_order_duplicate").value == "yes"
    assert ex.problems == []


def test_extract_downgrades_a_fabricated_quote():
    b = FakeBackend([facts_json(dup=("yes", "I never ordered it twice, it was one order, charged twice", N))])
    ex = extract_facts(b, CASE)
    assert fact(ex, "same_order_duplicate").value == "unsure"
    assert len(ex.problems) == 1


def test_extract_repairs_invalid_json_once():
    b = FakeBackend(["not json", facts_json()])
    ex = extract_facts(b, CASE)
    assert len(b.calls) == 2
    assert [m["role"] for m in b.calls[1]] == ["user", "assistant", "user"]
    assert "not valid" in b.calls[1][2]["text"]
    assert fact(ex, "same_order_duplicate").value == "no"


def test_extract_repairs_a_bad_value_once():
    b = FakeBackend([facts_json(dup=("maybe", None, None)), facts_json()])
    assert fact(extract_facts(b, CASE), "same_order_duplicate").value == "no"
    assert len(b.calls) == 2


def test_extract_gives_up_after_one_repair():
    b = FakeBackend(["nope", "still nope", facts_json()])
    with pytest.raises(ExtractionError):
        extract_facts(b, CASE)
    assert len(b.calls) == 2
    assert len(b.texts) == 1  # the third reply was never asked for


def test_extract_does_not_hide_a_backend_error():
    b = RoutedBackend(extractions={"X-1": [TransientBackendError("throttled")]})
    with pytest.raises((TransientBackendError, ExtractionError)):
        extract_facts(b, CASE)


def test_the_model_answer_is_never_overridden_by_text_matching():
    # The texts are full of words a keyword list would catch. The model says no, so the answer is no.
    case = dict(CASE, customer_narrative="Charged twice for the same order, a duplicate charge, two charges.",
                merchant_evidence="POD with signature, recipient signed, signature on file")
    ex = extract_facts(FakeBackend([facts_json()]), case)
    assert fact(ex, "same_order_duplicate").value == "no"
    assert fact(ex, "signed_delivery_proof").value == "no"
    assert ex.problems == []


def test_the_answer_comes_from_the_reply_when_the_text_has_no_keywords():
    case = dict(CASE, customer_narrative="Zwei Abbuchungen derselben Bestellung heute.",
                merchant_evidence="Ablieferbeleg mit Unterschrift des Empfaengers")
    ex = extract_facts(FakeBackend([facts_json(dup=("yes", "derselben Bestellung", N),
                                               signed=("yes", "Unterschrift des Empfaengers", E))]), case)
    assert ex.values() == {"same_order_duplicate": "yes", "signed_delivery_proof": "yes"}
    assert ex.problems == []


# ---------------------------------------------------------------------------
# merge_facts
# ---------------------------------------------------------------------------

def test_merge_adds_the_judgment_facts_and_keeps_the_rest():
    base = {"amount_usd": "10", "customer_reason": "duplicate_charge"}
    merged = merge_facts(base, extracted(dup=("unsure", None, None)))
    assert merged.get("same_order_duplicate") == "unsure"
    assert merged.get("signed_delivery_proof") == "no"
    assert merged["amount_usd"] == "10" and merged["customer_reason"] == "duplicate_charge"


def test_merge_does_not_change_its_input():
    base = {"amount_usd": "10"}
    merge_facts(base, extracted())
    assert base == {"amount_usd": "10"}


# ---------------------------------------------------------------------------
# The fixtures (the facts a careful reader gives each row) are consistent
# ---------------------------------------------------------------------------

def _norm(s):
    return " ".join(str(s).lower().split())


@pytest.mark.parametrize("name,rows", [("judgment_facts_40.json", dispute_rows), ("judgment_facts_holdout.json", holdout_rows)])
def test_fixture_quotes_are_in_the_named_text(name, rows):
    fx = load_judgment_fixture(name)
    for r in rows():
        entry = fx[r["dispute_id"]]
        assert set(entry) == set(JUDGMENT_FACTS), r["dispute_id"]
        for fname, ans in entry.items():
            assert ans["value"] in JUDGMENT_FACTS[fname], (r["dispute_id"], fname)
            if ans["quote"]:
                assert ans["source"] in FACT_SOURCES[fname], (r["dispute_id"], fname)
                assert _norm(ans["quote"]) in _norm(r[ans["source"]]), (r["dispute_id"], fname)
            else:
                assert ans["value"] != "yes", (r["dispute_id"], fname)


@pytest.mark.parametrize("name,rows", [("judgment_facts_40.json", dispute_rows), ("judgment_facts_holdout.json", holdout_rows)])
def test_a_model_that_answers_like_the_fixture_round_trips_with_no_problems(name, rows):
    fx = load_judgment_fixture(name)
    for r in rows():
        entry = fx[r["dispute_id"]]
        reply = json.dumps(entry)
        ex = extract_facts(FakeBackend([reply]), r)
        assert ex.values() == {k: v["value"] for k, v in entry.items()}, r["dispute_id"]
        assert ex.problems == [], r["dispute_id"]


def test_the_prompt_for_a_holdout_row_does_not_leak_the_hand_notes():
    r = row_by_id("H-2019")
    p = build_extraction_prompt(r)
    assert r["label_rationale"] not in p
    assert "label_rationale" not in p


# ---------------------------------------------------------------------------
# The offline mock extractor: a clearly labeled stand-in, NOT AI
# ---------------------------------------------------------------------------

def test_mock_backend_answers_the_extraction_prompt_with_a_labeled_reply():
    reply = MockBackend().complete("s", [{"role": "user", "text": build_extraction_prompt(CASE)}])
    assert "MOCK" in reply.text
    ex = parse_extraction(reply.text)
    assert set(ex.facts) == set(JUDGMENT_FACTS)


def test_mock_extraction_is_deterministic():
    p = build_extraction_prompt(row_by_id("D-1025"))
    a = MockBackend().complete("s", [{"role": "user", "text": p}]).text
    b = MockBackend().complete("s", [{"role": "user", "text": p}]).text
    assert a == b


def test_mock_extraction_matches_the_fixture_on_the_40_cases_and_its_quotes_verify():
    fx = load_judgment_fixture("judgment_facts_40.json")
    for r in dispute_rows():
        ex = extract_facts(MockBackend(), r)
        assert ex.values() == {k: v["value"] for k, v in fx[r["dispute_id"]].items()}, r["dispute_id"]
        assert ex.problems == [], r["dispute_id"]


def test_mock_extraction_never_crashes_or_fails_verification_on_the_holdout_cases():
    for r in holdout_rows():
        ex = extract_facts(MockBackend(), r)
        assert set(ex.facts) == set(JUDGMENT_FACTS)
        assert ex.problems == [], r["dispute_id"]


def test_mock_extraction_survives_broken_cases():
    for case in ({"dispute_id": "X-1"}, {"dispute_id": "X-2", "customer_narrative": None, "merchant_evidence": None}):
        ex = extract_facts(MockBackend(), case)
        assert set(ex.facts) == set(JUDGMENT_FACTS)
