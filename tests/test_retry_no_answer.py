"""The checker retry does not tell the model the rules' decision or the deciding rule.

Telling the model the answer lets it copy the answer instead of checking the policy. The retry still
shows the mismatch, the model's own decision, the judgment facts with quotes and the structured facts.
Fake backends only. No AWS calls.
"""
import json

import pytest

from conftest import ROOT, RoutedBackend, good_json, row_by_id
from dispute_triage import live, ui_core
from dispute_triage.agent import run_agent_triage
from dispute_triage.checker import build_retry_prompt
from dispute_triage.facts import ExtractedFacts, FactAnswer
from dispute_triage.policy_engine import RuleDecision, load_rules
from dispute_triage.tools import LookupStore
from dispute_triage.triage import run_triage

POLICY = (ROOT / "data" / "policy.md").read_text(encoding="utf-8")
DECISIONS = ["auto_credit", "request_info", "human_review", "escalate_fraud", "deny_with_reason"]


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def prompt():
    facts = ExtractedFacts(facts={
        "same_order_duplicate": FactAnswer("no", "two separate orders", "customer_narrative"),
        "signed_delivery_proof": FactAnswer("no"),
    })
    data = {"amount_usd": "89.99", "prior_disputes_90d": "0"}
    return build_retry_prompt("human_review", RuleDecision("auto_credit", "P2"), facts, data)


def test_the_retry_text_is_the_old_text_minus_the_rules_decision_line():
    assert prompt() == "\n".join([
        "POLICY CHECK: your decision does not match the policy rules.",
        "Your decision: human_review",
        "",
        "Judgment facts read from the texts (quotes checked against the case):",
        '- same_order_duplicate = no (quote from customer_narrative: "two separate orders")',
        "- signed_delivery_proof = no",
        "",
        "Structured facts used by the rules:",
        "- amount_usd = 89.99",
        "- prior_disputes_90d = 0",
        "",
        "Check the policy again with these facts. If the rules are right, change your decision. "
        "If you are sure your decision is right, keep it and say why. A person will then review the case.",
        "Reply with ONE JSON object with the same keys as before, and nothing else.",
    ])


def test_the_retry_text_has_no_rules_decision_and_no_rule_id():
    text = prompt()
    assert "Rules decision" not in text
    assert "(rule " not in text and "P2" not in text
    assert "Your decision: human_review" in text
    assert "does not match the policy rules" in text


def retry_messages_single_shot(rules):
    # The rules say auto_credit (P2). The model says human_review, so it gets one retry.
    b = RoutedBackend(decisions={"D-1033": [good_json("human_review"), good_json("auto_credit")]})
    rows = run_triage(b, POLICY, [row_by_id("D-1033")], checker=rules)
    assert b.kinds() == ["decision", "extraction", "decision"]
    return rows[0], [m["text"] for m in b.calls[2][2]]


def test_the_single_shot_retry_sent_to_the_model_has_no_answer(rules):
    row, texts = retry_messages_single_shot(rules)
    assert str(row["checker_retry"]).lower() == "true"
    assert row["rule_decision"] == "auto_credit" and row["rule_id"] == "P2"  # still recorded for people
    joined = "\n".join(texts)
    assert "Rules decision" not in joined
    assert "POLICY CHECK" in joined


def test_the_live_mode_retry_has_no_answer(rules):
    case = dict(row_by_id("D-1033"))
    b = RoutedBackend(default_decision=good_json("human_review"))
    res = live.run_live(case, b, POLICY, rules)
    assert res.retried
    for _, _, messages in b.calls:
        for m in messages:
            assert "Rules decision" not in m["text"]
