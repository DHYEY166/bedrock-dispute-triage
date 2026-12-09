import pytest

from dispute_triage.schema import DECISIONS, SchemaError, validate_decision


def ok(**over):
    base = {"decision": "auto_credit", "confidence": 0.8, "policy_clause": "P2",
            "reason": "Small amount.", "missing_info": []}
    base.update(over)
    return base


def test_valid_reply_passes():
    out = validate_decision(ok())
    assert out["decision"] == "auto_credit"
    assert out["confidence"] == 0.8


@pytest.mark.parametrize("decision", DECISIONS)
def test_every_allowed_decision(decision):
    assert validate_decision(ok(decision=decision))["decision"] == decision


@pytest.mark.parametrize("bad", [
    ok(decision="approve"),
    ok(confidence=1.5),
    ok(confidence=-0.1),
    ok(confidence="high"),
    ok(confidence=True),
    ok(policy_clause="clause 2"),
    ok(policy_clause=None),
    ok(reason="  "),
    ok(missing_info="none"),
    ok(missing_info=[1, 2]),
    [],
    "text",
])
def test_bad_replies_raise(bad):
    with pytest.raises(SchemaError):
        validate_decision(bad)


def test_missing_key_raises():
    reply = ok()
    del reply["reason"]
    with pytest.raises(SchemaError):
        validate_decision(reply)


def test_custom_decisions():
    assert validate_decision(ok(decision="approve"), ["approve", "reject"])["decision"] == "approve"
    with pytest.raises(SchemaError):
        validate_decision(ok(decision="auto_credit"), ["approve", "reject"])


def test_policy_clause_can_be_any_short_id():
    assert validate_decision(ok(policy_clause="R-4.2"))["policy_clause"] == "R-4.2"
