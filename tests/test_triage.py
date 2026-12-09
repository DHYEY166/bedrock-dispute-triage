import json

from conftest import FakeBackend, good_json
from dispute_triage.triage import (
    FALLBACK_DECISION,
    build_prompt,
    extract_json,
    prompt_case,
    run_triage,
    triage_case,
)


def test_label_never_in_prompt(case, policy):
    prompt = build_prompt(policy, prompt_case(case))
    assert "label" not in json.dumps(prompt_case(case))
    assert case["label"] not in prompt.split("DISPUTE CASE (JSON):")[1].split("Pick exactly")[0]


def test_extract_json_handles_noise():
    text = 'Sure! Here you go: {"decision": "auto_credit"} Hope that helps {not json'
    assert extract_json(text) == {"decision": "auto_credit"}


def test_first_try_success(case, policy):
    backend = FakeBackend([good_json()])
    res = triage_case(backend, policy, case)
    assert res.valid_json and not res.repaired
    assert res.attempts == 1
    assert res.decision == "auto_credit"
    assert len(backend.calls) == 1


def test_one_repair_retry_then_success_adds_to_cost(case, policy):
    backend = FakeBackend(["not json at all", good_json()], input_tokens=1000, output_tokens=500)
    res = triage_case(backend, policy, case)
    assert res.valid_json and res.repaired
    assert res.attempts == 2
    # Tokens and cost cover BOTH calls.
    assert res.input_tokens == 2000 and res.output_tokens == 1000
    assert abs(res.cost_usd - (2000 * 1.10 + 1000 * 3.30) / 1_000_000) < 1e-12
    # The retry sends the bad reply back with the error.
    retry = backend.calls[1]
    assert [m["role"] for m in retry] == ["user", "assistant", "user"]
    assert "not valid" in retry[2]["text"]


def test_schema_error_also_triggers_repair(case, policy):
    bad = json.dumps({"decision": "approve", "confidence": 0.9, "policy_clause": "P2",
                      "reason": "x", "missing_info": []})
    res = triage_case(FakeBackend([bad, good_json()]), policy, case)
    assert res.repaired and res.valid_json


def test_only_one_retry(case, policy):
    backend = FakeBackend(["nope", "still nope", good_json()])
    res = triage_case(backend, policy, case)
    assert not res.valid_json
    assert res.attempts == 2
    assert res.decision == FALLBACK_DECISION
    assert len(backend.texts) == 1  # the third reply was never requested
    assert res.error


def test_run_triage_keeps_order_and_columns(case, policy):
    cases = [dict(case, dispute_id=f"D-{i}") for i in range(3)]
    backend = FakeBackend([good_json()] * 3)
    rows = run_triage(backend, policy, cases)
    assert [r["dispute_id"] for r in rows] == ["D-0", "D-1", "D-2"]
    assert rows[0]["label"] == "auto_credit"  # label is copied to the output for eval
    assert rows[0]["backend"] == "fake"
    assert rows[0]["cost_usd"] != ""


def test_custom_decisions_and_system_prompt(case, policy):
    seen = {}

    class Spy(FakeBackend):
        def complete(self, system, messages):
            seen["system"], seen["prompt"] = system, messages[0]["text"]
            return super().complete(system, messages)

    reply = good_json(decision="approve")
    res = triage_case(Spy([reply]), policy, case, decisions=["approve", "reject"], system="You review refunds.")
    assert res.valid_json and res.decision == "approve"
    assert seen["system"] == "You review refunds."
    assert "Pick exactly one decision from: approve, reject." in seen["prompt"]
