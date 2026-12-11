"""The rule trace: each rule in order with pass, fail or skip, from the same engine that decides cases."""
import pytest

from dispute_triage import policy_engine
from dispute_triage.policy_engine import PolicyConfigError, decide, explain, load_rules

from ui_helpers import all_cases, judgments

CASES = all_cases()
J = judgments()


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def facts_of(case):
    facts = dict(case)
    facts.update(J[case["dispute_id"]])
    return facts


@pytest.mark.parametrize("case", CASES, ids=[c["dispute_id"] for c in CASES])
def test_the_trace_ends_in_the_same_decision_and_rule_as_decide(case, rules):
    facts = facts_of(case)
    trace, decision = explain(facts, rules), decide(facts, rules)
    assert (trace.decision, trace.rule_id) == (decision.decision, decision.rule_id)


def test_steps_follow_the_config_order(rules):
    trace = explain(facts_of(CASES[0]), rules)
    assert [s.rule_id for s in trace.steps] == rules.order


@pytest.mark.parametrize("case", CASES, ids=[c["dispute_id"] for c in CASES])
def test_states_are_fail_before_the_deciding_rule_pass_on_it_and_skip_after(case, rules):
    trace = explain(facts_of(case), rules)
    ids = [s.rule_id for s in trace.steps]
    cut = ids.index(trace.rule_id)
    states = [s.state for s in trace.steps]
    assert states == ["fail"] * cut + ["pass"] + ["skip"] * (len(ids) - cut - 1)
    assert [s.deciding for s in trace.steps] == [False] * cut + [True] + [False] * (len(ids) - cut - 1)


@pytest.mark.parametrize("case", CASES, ids=[c["dispute_id"] for c in CASES])
def test_condition_results_explain_each_state(case, rules):
    facts = facts_of(case)
    trace = explain(facts, rules)
    for step in trace.steps:
        holds = [c.holds for c in step.conditions]
        if step.state == "pass":
            assert all(holds)
        if step.state == "fail":
            assert not all(holds)
            assert any(not h for h in holds)


def test_a_skipped_step_says_if_it_would_also_have_matched(rules):
    for case in CASES:
        facts = facts_of(case)
        trace, decision = explain(facts, rules), decide(facts, rules)
        for step in trace.steps:
            if step.state == "skip":
                assert step.would_match == (step.rule_id in decision.matched)


def test_condition_results_carry_the_fact_the_operator_the_limit_and_the_actual_value(rules):
    facts = facts_of(CASES[0])
    trace = explain(facts, rules)
    step = next(s for s in trace.steps if s.conditions)
    for c in step.conditions:
        assert c.fact and c.op in policy_engine.OPERATORS
        assert c.actual == facts[c.fact]
    first = rules.rules[step.rule_id].conditions[0]
    assert (step.conditions[0].fact, step.conditions[0].op, step.conditions[0].value) == (
        first["fact"], first["op"], first["value"])


def test_the_default_rule_has_no_conditions_and_passes_when_nothing_else_does(rules):
    assert any(explain(facts_of(c), rules).rule_id == "P7" for c in CASES)
    trace = next(explain(facts_of(c), rules) for c in CASES if explain(facts_of(c), rules).rule_id == "P7")
    last = next(s for s in trace.steps if s.rule_id == "P7")
    assert last.conditions == [] and last.state == "pass"


def test_a_missing_fact_raises_the_same_error_as_decide(rules):
    facts = facts_of(CASES[0])
    del facts["amount_usd"]
    with pytest.raises(PolicyConfigError, match="amount_usd"):
        decide(facts, rules)
    with pytest.raises(PolicyConfigError, match="amount_usd"):
        explain(facts, rules)


def test_the_trace_uses_the_engines_own_condition_check(rules, monkeypatch):
    monkeypatch.setattr(policy_engine, "_condition_holds", lambda c, facts, rule_id: False)
    facts = facts_of(CASES[0])
    trace = explain(facts, rules)
    assert trace.rule_id == decide(facts, rules).rule_id == "P7"
    assert all(not c.holds for s in trace.steps for c in s.conditions)


def test_the_trace_follows_a_changed_rule_order(tmp_path):
    text = (policy_engine.DEFAULT_RULES_PATH).read_text(encoding="utf-8")
    text = text.replace("order: [P3, P9, P8, P1, P5, P4, P6, P2, P7]", "order: [P7, P3, P9, P8, P1, P5, P4, P6, P2]")
    path = tmp_path / "rules.yaml"
    path.write_text(text, encoding="utf-8")
    custom = load_rules(path)
    trace = explain(facts_of(CASES[0]), custom)
    assert [s.rule_id for s in trace.steps][0] == "P7"
    assert trace.rule_id == "P7" and [s.state for s in trace.steps][1:] == ["skip"] * 8
