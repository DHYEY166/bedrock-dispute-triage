"""Live mode: the real pipeline for one edited case, with a fake backend. No AWS here."""
import json

import pytest

from dispute_triage import live, ui_core
from dispute_triage.backends import FatalBackendError
from dispute_triage.policy_engine import load_rules

from conftest import RoutedBackend, facts_json, good_json

POLICY = (__import__("pathlib").Path(__file__).resolve().parent.parent / "data" / "policy.md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def case(**kw):
    c = ui_core.blank_case()
    c.update({"dispute_id": "playground", "amount_usd": "50", "days_since_transaction": "10",
              "prior_disputes_90d": "0", "customer_reason": "item_not_received", "three_ds_authenticated": "True",
              "merchant_evidence": "none provided", "customer_narrative": "It never arrived."})
    c.update(kw)
    return c


def run(backend, rules, **kw):
    return live.run_live(case(**kw), backend, POLICY, rules)


def test_a_decision_that_matches_the_rules_is_accepted(rules):
    backend = RoutedBackend()
    res = run(backend, rules)
    assert backend.kinds() == ["decision", "extraction"]
    assert (res.decision, res.first_decision, res.retry_decision) == ("auto_credit", "auto_credit", None)
    assert (res.agrees, res.retried, res.route) == (True, False, "accept")
    assert (res.rule_id, res.rule_decision) == ("P2", "auto_credit")
    assert res.trace.rule_id == "P2" and res.error == ""


def test_cost_latency_and_tokens_cover_every_call(rules):
    res = run(RoutedBackend(input_tokens=100, output_tokens=50), rules)
    assert res.input_tokens == 200 and res.output_tokens == 100
    assert res.latency_ms == pytest.approx(200.0)
    assert res.cost_usd is not None and res.cost_usd > 0
    assert res.model_id == "us.amazon.ergo-1.0" and res.backend_name == "fake"


def test_a_disagreement_gets_one_retry_and_the_retry_can_fix_it(rules):
    backend = RoutedBackend(decisions={"playground": [good_json("human_review"), good_json("auto_credit")]})
    res = run(backend, rules)
    assert backend.kinds() == ["decision", "extraction", "decision"]
    assert (res.first_decision, res.retry_decision, res.decision) == ("human_review", "auto_credit", "auto_credit")
    assert (res.retried, res.agrees, res.route) == (True, True, "accept")


def test_a_disagreement_that_stays_goes_to_a_person(rules):
    backend = RoutedBackend(decisions={"playground": [good_json("human_review"), good_json("human_review")]})
    res = run(backend, rules)
    assert (res.retried, res.agrees, res.route) == (True, False, "human_review")
    assert res.decision == "human_review" and res.rule_decision == "auto_credit"


def test_a_verified_quote_is_reported_and_used_by_the_rules(rules):
    story = "I was charged twice for order 77."
    backend = RoutedBackend(default_extraction=facts_json(dup=("yes", "charged twice for order 77", "customer_narrative")))
    res = run(backend, rules, customer_reason="duplicate_charge", customer_narrative=story)
    dup = next(f for f in res.extracted if f.name == "same_order_duplicate")
    assert (dup.value, dup.status) == ("yes", "verified")
    assert res.rule_id == "P6" and res.trace.rule_id == "P6"


def test_a_quote_that_is_not_in_the_text_is_rejected_and_the_answer_is_made_careful(rules):
    backend = RoutedBackend(default_extraction=facts_json(dup=("yes", "never said this", "customer_narrative")))
    res = run(backend, rules, customer_reason="duplicate_charge", customer_narrative="I was charged twice.",
              amount_usd="500")
    dup = next(f for f in res.extracted if f.name == "same_order_duplicate")
    assert dup.status == "rejected" and dup.value == "unsure" and "never said this" in dup.problem
    assert res.quote_problems and res.rule_id == "P7"


def test_the_label_and_notes_never_reach_the_model(rules):
    backend = RoutedBackend()
    run(backend, rules, label="human_review", label_rationale="secret note", kind="boundary")
    sent = json.dumps([m for _, _, msgs in backend.calls for m in msgs])
    assert "secret note" not in sent and "boundary" not in sent and '\\"label\\"' not in sent


def test_a_broken_extraction_sends_the_case_to_a_person_without_raising(rules):
    backend = RoutedBackend(default_extraction="not json at all")
    res = run(backend, rules)
    assert res.route == "human_review" and "fact extraction failed" in res.error
    assert res.extracted == [] and res.trace is None


def test_a_setup_problem_is_raised_for_the_app_to_show(rules):
    backend = RoutedBackend(decisions={"playground": [FatalBackendError("no access to the model")]})
    with pytest.raises(FatalBackendError, match="no access"):
        run(backend, rules)


def test_the_result_has_every_reply_for_the_replay_panel(rules):
    backend = RoutedBackend(decisions={"playground": [good_json("human_review"), good_json("auto_credit")]})
    res = run(backend, rules)
    assert [s for s, _ in res.replies] == ["triage", "extraction", "checker_retry"]
    assert all(isinstance(text, str) and text for _, text in res.replies)


# ---- setup state -------------------------------------------------------------------------------

def test_without_a_profile_live_mode_is_not_ready_and_says_how_to_fix_it():
    status = live.aws_status(env={}, credentials_check=lambda profile: True)
    assert status.ready is False
    assert "AWS_PROFILE" in status.message and "aws login" in status.message
    assert status.region == "us-east-1"


def test_with_a_profile_and_credentials_live_mode_is_ready():
    status = live.aws_status(env={"AWS_PROFILE": "demo"}, credentials_check=lambda profile: profile == "demo")
    assert status.ready is True and status.profile == "demo" and status.region == "us-east-1"


def test_a_profile_without_credentials_is_not_ready_and_names_the_profile():
    status = live.aws_status(env={"AWS_PROFILE": "demo"}, credentials_check=lambda profile: False)
    assert status.ready is False and "demo" in status.message


def test_the_region_comes_from_the_environment_when_set():
    status = live.aws_status(env={"AWS_PROFILE": "demo", "DISPUTE_TRIAGE_REGION": "us-west-2"},
                             credentials_check=lambda p: True)
    assert status.region == "us-west-2"


def test_the_default_credentials_check_does_not_raise_for_an_unknown_profile():
    status = live.aws_status(env={"AWS_PROFILE": "no-such-profile-here"})
    assert status.ready is False


def test_make_backend_uses_the_ergo_profile_by_default():
    backend = live.make_backend(client=object())
    assert backend.model_id == "us.amazon.ergo-1.0"
