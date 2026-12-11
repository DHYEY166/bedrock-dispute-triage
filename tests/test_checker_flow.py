"""The checker wired into runs (phase 3, part C) and the raw reply log (part D), written before the code.

After Ergo decides, facts are extracted and the policy rules check the decision. If they disagree, Ergo gets
one retry that shows the facts, but not the rules' decision. If they still disagree the route is human_review, and
Ergo's own decision stays recorded. Nothing is silently overridden.

Fake backends only. No AWS calls.
"""
import json

import pytest

from conftest import FakeBackend, ROOT, RoutedBackend, facts_json, good_json, row_by_id
from dispute_triage.agent import run_agent_triage
from dispute_triage.backends import Reply, TurnReply
from dispute_triage.policy_engine import load_rules
from dispute_triage.raw_log import RawLog
from dispute_triage.tools import LookupStore
from dispute_triage.triage import run_triage

N, E = "customer_narrative", "merchant_evidence"
DATA = str(ROOT / "data")
NEW_COLUMNS = ["extracted_facts", "quote_problems", "rule_decision", "rule_id", "checker_agrees", "checker_retry", "route"]


@pytest.fixture(scope="module")
def rules():
    return load_rules()


def col(row, name):
    assert name in row, f"result row has no column {name}: {sorted(row)}"
    return row[name]


def true(v):
    return str(v).strip().lower() == "true"


def one(case, backend, policy, rules, **kw):
    rows = run_triage(backend, policy, [case], checker=rules, **kw)
    assert len(rows) == 1
    return rows[0]


DUP_YES = facts_json(dup=("yes", "charged twice for the same order", N))


# ---------------------------------------------------------------------------
# Single shot: agree on the first pass
# ---------------------------------------------------------------------------

def test_agreement_on_the_first_pass_is_accepted(policy, rules):
    b = RoutedBackend(decisions={"D-1025": [good_json("auto_credit")]}, extractions={"D-1025": [DUP_YES]})
    row = one(row_by_id("D-1025"), b, policy, rules)
    assert row["decision"] == "auto_credit"
    assert col(row, "route") == "accept"
    assert true(col(row, "checker_agrees")) and not true(col(row, "checker_retry"))
    assert (col(row, "rule_decision"), col(row, "rule_id")) == ("auto_credit", "P6")
    assert col(row, "quote_problems") in ("", [], None)
    assert b.kinds() == ["decision", "extraction"]


def test_the_extracted_facts_are_stored_as_json(policy, rules):
    b = RoutedBackend(decisions={"D-1025": [good_json("auto_credit")]}, extractions={"D-1025": [DUP_YES]})
    row = one(row_by_id("D-1025"), b, policy, rules)
    stored = json.loads(col(row, "extracted_facts"))
    assert stored["same_order_duplicate"]["value"] == "yes"
    assert stored["same_order_duplicate"]["quote"] == "charged twice for the same order"
    assert stored["signed_delivery_proof"]["value"] == "no"


def test_a_rule_that_says_human_review_and_a_model_that_agrees_is_accepted(policy, rules):
    b = RoutedBackend(decisions={"D-1001": [good_json("human_review")]})
    row = one(row_by_id("D-1001"), b, policy, rules)  # 4 prior disputes: P9
    assert (col(row, "rule_id"), col(row, "route")) == ("P9", "accept")


# ---------------------------------------------------------------------------
# Single shot: disagreement, one retry
# ---------------------------------------------------------------------------

def test_disagreement_triggers_one_retry_that_shows_the_rule_result_and_the_facts(policy, rules):
    # D-1033: 89.99 USD, 0 priors, evidence is only the terms. The rules say auto_credit (P2). Ergo says human_review.
    b = RoutedBackend(decisions={"D-1033": [good_json("human_review"), good_json("auto_credit")]})
    row = one(row_by_id("D-1033"), b, policy, rules)
    assert b.kinds() == ["decision", "extraction", "decision"]
    retry_text = b.calls[2][2][-1]["text"]
    # Changed: the retry no longer tells the model the rules' decision (auto_credit) or the rule (P2).
    assert "Rules decision" not in retry_text and "P2" not in retry_text
    assert "Your decision: human_review" in retry_text
    assert "same_order_duplicate" in retry_text and "signed_delivery_proof" in retry_text
    assert true(col(row, "checker_retry")) and true(col(row, "checker_agrees"))
    assert col(row, "route") == "accept"
    assert row["decision"] == "auto_credit"  # Ergo revised its own answer


def test_if_ergo_sticks_with_its_answer_the_route_is_human_review_and_the_answer_is_kept(policy, rules):
    b = RoutedBackend(decisions={"D-1033": [good_json("request_info", 0.95)]})
    row = one(row_by_id("D-1033"), b, policy, rules)
    assert b.kinds() == ["decision", "extraction", "decision"]  # only one retry
    assert row["decision"] == "request_info"  # never silently overridden
    assert (col(row, "rule_decision"), col(row, "rule_id")) == ("auto_credit", "P2")
    assert not true(col(row, "checker_agrees")) and true(col(row, "checker_retry"))
    assert col(row, "route") == "human_review"


def test_a_retry_reply_that_is_not_valid_keeps_the_first_decision_and_routes_to_a_person(policy, rules):
    b = RoutedBackend(decisions={"D-1033": [good_json("human_review"), "no json here"]})
    row = one(row_by_id("D-1033"), b, policy, rules)
    assert row["decision"] == "human_review"
    assert col(row, "route") == "human_review" and not true(col(row, "checker_agrees"))


def test_the_model_missing_a_refund_is_caught(policy, rules):
    # D-1032: a real duplicate with 1 prior. The rules say auto_credit (P6). Ergo asks for more info.
    b = RoutedBackend(decisions={"D-1032": [good_json("request_info"), good_json("auto_credit")]},
                      extractions={"D-1032": [DUP_YES]})
    row = one(row_by_id("D-1032"), b, policy, rules)
    assert (col(row, "rule_id"), col(row, "route")) == ("P6", "accept")
    assert row["decision"] == "auto_credit"


def test_an_unsure_story_blocks_the_refund_so_a_model_refund_is_sent_to_a_person(policy, rules):
    unsure = facts_json(dup=("unsure", "might be the deposit hold, I am not sure", N))
    case = dict(row_by_id("D-1025"), customer_narrative="I see two charges. One might be the deposit hold, I am not sure.")
    b = RoutedBackend(decisions={"D-1025": [good_json("auto_credit")]}, extractions={"D-1025": [unsure]})
    row = one(case, b, policy, rules)
    assert (col(row, "rule_decision"), col(row, "rule_id")) == ("request_info", "P7")
    assert row["decision"] == "auto_credit"
    assert col(row, "route") == "human_review"


def test_a_made_up_quote_is_recorded_and_the_fact_is_downgraded(policy, rules):
    lie = facts_json(dup=("yes", "the merchant billed me two times", N))  # not in the case text
    b = RoutedBackend(decisions={"D-1025": [good_json("auto_credit")]}, extractions={"D-1025": [lie]})
    row = one(row_by_id("D-1025"), b, policy, rules)
    assert "same_order_duplicate" in str(col(row, "quote_problems"))
    assert json.loads(col(row, "extracted_facts"))["same_order_duplicate"]["value"] == "unsure"
    assert col(row, "rule_id") == "P7"  # 245 USD, no small amount rule
    assert col(row, "route") == "human_review"


def test_the_checker_cost_is_counted(policy, rules):
    b = RoutedBackend(decisions={"D-1033": [good_json("human_review"), good_json("auto_credit")]},
                      input_tokens=100, output_tokens=50)
    row = one(row_by_id("D-1033"), b, policy, rules)
    assert len(b.calls) == 3
    assert (row["input_tokens"], row["output_tokens"]) == (300, 150)


def test_without_a_checker_nothing_changes(policy):
    b = RoutedBackend(decisions={"D-1033": [good_json("human_review")]})
    rows = run_triage(b, policy, [row_by_id("D-1033")])
    assert b.kinds() == ["decision"]
    for name in NEW_COLUMNS:
        assert str(rows[0].get(name, "")) == ""


def test_a_label_in_the_case_is_never_sent_to_either_prompt(policy, rules):
    case = dict(row_by_id("H-2019"))
    b = RoutedBackend(decisions={"H-2019": [good_json("request_info")]})
    one(case, b, policy, rules)
    for _, _, messages in b.calls:
        text = " ".join(m["text"] for m in messages)
        assert case["label_rationale"] not in text
        assert "label_rationale" not in text


def test_the_single_shot_prompt_for_a_holdout_row_does_not_leak_the_hand_notes(policy):
    case = row_by_id("H-2024")
    b = FakeBackend([good_json("request_info")])
    run_triage(b, policy, [case])
    sent = b.calls[0][0]["text"]
    assert "label_rationale" not in sent
    assert case["label_rationale"] not in sent


def test_workers_give_the_same_rows(policy, rules):
    cases = [row_by_id(i) for i in ("D-1025", "D-1033", "D-1001", "D-1032")]
    def run(workers):
        b = RoutedBackend(decisions={"D-1033": [good_json("auto_credit")], "D-1025": [good_json("auto_credit")],
                                     "D-1001": [good_json("human_review")], "D-1032": [good_json("auto_credit")]},
                          extractions={"D-1025": [DUP_YES], "D-1032": [DUP_YES]})
        return run_triage(b, policy, cases, checker=rules, workers=workers)
    a, b2 = run(1), run(3)
    assert [r["dispute_id"] for r in a] == [r["dispute_id"] for r in b2] == ["D-1025", "D-1033", "D-1001", "D-1032"]
    assert [col(r, "route") for r in a] == [col(r, "route") for r in b2] == ["accept"] * 4


# ---------------------------------------------------------------------------
# Agent mode
# ---------------------------------------------------------------------------

class AgentFake:
    """Converse turns come from turns (a string is a final reply, a list is tool uses). Plain complete() calls
    (fact extraction) come from completes. events records the order of the calls."""

    name = "fake"
    model_id = "us.amazon.ergo-1.0"

    def __init__(self, turns, completes):
        self.turns, self.completes = list(turns), list(completes)
        self.events, self.sent, self.plain = [], [], []

    @staticmethod
    def _next(items):
        return items.pop(0) if len(items) > 1 else items[0]

    def converse_turn(self, system, messages, tools):
        self.events.append("converse")
        self.sent.append(json.loads(json.dumps(messages)))
        t = self._next(self.turns)
        if isinstance(t, list):
            blocks = [{"toolUse": {"toolUseId": u["tool_use_id"], "name": u["name"], "input": u["input"]}} for u in t]
            return TurnReply(text="", content_blocks=blocks, tool_uses=t, stop_reason="tool_use",
                             input_tokens=100, output_tokens=20, latency_ms=50)
        return TurnReply(text=t, content_blocks=[{"text": t}], tool_uses=[], stop_reason="end_turn",
                         input_tokens=300, output_tokens=60, latency_ms=70)

    def complete(self, system, messages):
        self.events.append("complete")
        self.plain.append(messages)
        return Reply(text=self._next(self.completes), input_tokens=100, output_tokens=50, latency_ms=40)


def agent_one(case, backend, policy, rules, **kw):
    rows = run_agent_triage(backend, policy, [case], LookupStore(DATA), checker=rules, **kw)
    assert len(rows) == 1
    return rows[0]


def test_agent_mode_agrees_on_the_first_pass(policy, rules):
    b = AgentFake([good_json("auto_credit")], [DUP_YES])
    row = agent_one(row_by_id("D-1025"), b, policy, rules)
    assert b.events == ["converse", "complete"]
    assert (col(row, "route"), col(row, "rule_id")) == ("accept", "P6")
    assert row["tools_mode"] == "agent"


def test_agent_mode_retries_once_after_a_disagreement(policy, rules):
    b = AgentFake([good_json("human_review"), good_json("auto_credit")], [facts_json()])
    row = agent_one(row_by_id("D-1033"), b, policy, rules)
    assert b.events == ["converse", "complete", "converse"]
    last_user = b.sent[-1][-1]["content"][0]["text"]
    # Changed: the retry no longer tells the model the rules' decision (auto_credit) or the rule (P2).
    assert "Rules decision" not in last_user and "P2" not in last_user and "signed_delivery_proof" in last_user
    assert true(col(row, "checker_retry")) and true(col(row, "checker_agrees"))
    assert (row["decision"], col(row, "route")) == ("auto_credit", "accept")


def test_agent_mode_sticking_with_a_wrong_answer_goes_to_a_person_and_keeps_the_answer(policy, rules):
    b = AgentFake([good_json("human_review", 0.95)], [facts_json()])
    row = agent_one(row_by_id("D-1033"), b, policy, rules)
    assert b.events == ["converse", "complete", "converse"]
    assert row["decision"] == "human_review"
    assert (col(row, "rule_decision"), col(row, "route")) == ("auto_credit", "human_review")
    assert not true(col(row, "checker_agrees"))


def test_agent_mode_with_a_tool_call_and_then_the_checker(policy, rules):
    tools = [{"tool_use_id": "u1", "name": "get_transaction", "input": {"transaction_id": "T-1033"}}]
    b = AgentFake([tools, good_json("auto_credit")], [facts_json()])
    row = agent_one(row_by_id("D-1033"), b, policy, rules)
    assert row["tool_calls"] == 1
    assert (col(row, "rule_id"), col(row, "route")) == ("P2", "accept")


# ---------------------------------------------------------------------------
# D. Raw reply log
# ---------------------------------------------------------------------------

def read_log(path):
    assert path.exists(), f"raw reply log not written: {path}"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_every_model_reply_is_logged_with_case_stage_attempt_and_text(tmp_path, policy, rules):
    log = RawLog(tmp_path / "raw.jsonl")
    first, second = good_json("human_review"), good_json("auto_credit")
    b = RoutedBackend(decisions={"D-1033": [first, second]})
    one(row_by_id("D-1033"), b, policy, rules, raw_log=log)
    lines = read_log(tmp_path / "raw.jsonl")
    assert [(x["stage"], x["attempt"]) for x in lines] == [("triage", 1), ("extraction", 1), ("checker_retry", 1)]
    assert all(x["dispute_id"] == "D-1033" for x in lines)
    assert lines[0]["text"] == first and lines[2]["text"] == second
    assert json.loads(lines[1]["text"])["same_order_duplicate"]["value"] == "no"


def test_the_repair_retries_are_logged_as_attempt_2_with_the_bad_text(tmp_path, policy, rules):
    log = RawLog(tmp_path / "raw.jsonl")
    b = RoutedBackend(decisions={"D-1033": ["this is not json", good_json("auto_credit")]},
                      extractions={"D-1033": ["bad extraction", facts_json()]})
    one(row_by_id("D-1033"), b, policy, rules, raw_log=log)
    lines = read_log(tmp_path / "raw.jsonl")
    assert [(x["stage"], x["attempt"]) for x in lines] == [("triage", 1), ("triage", 2), ("extraction", 1), ("extraction", 2)]
    assert lines[0]["text"] == "this is not json" and lines[2]["text"] == "bad extraction"


def test_the_log_is_written_without_a_checker_too(tmp_path, policy):
    log = RawLog(tmp_path / "raw.jsonl")
    run_triage(RoutedBackend(), policy, [row_by_id("D-1001")], raw_log=log)
    assert [x["stage"] for x in read_log(tmp_path / "raw.jsonl")] == ["triage"]


def test_agent_mode_logs_only_the_final_replies(tmp_path, policy, rules):
    log = RawLog(tmp_path / "raw.jsonl")
    tools = [{"tool_use_id": "u1", "name": "get_transaction", "input": {"transaction_id": "T-1033"}}]
    b = AgentFake([tools, good_json("human_review"), good_json("auto_credit")], [facts_json()])
    agent_one(row_by_id("D-1033"), b, policy, rules, raw_log=log)
    stages = [x["stage"] for x in read_log(tmp_path / "raw.jsonl")]
    assert stages == ["agent_final", "extraction", "checker_retry"]


def test_no_log_object_means_no_file(tmp_path, policy, rules):
    one(row_by_id("D-1001"), RoutedBackend(decisions={"D-1001": [good_json("human_review")]}), policy, rules)
    assert list(tmp_path.iterdir()) == []


def test_log_lines_stay_whole_with_parallel_workers(tmp_path, policy, rules):
    log = RawLog(tmp_path / "raw.jsonl")
    cases = [row_by_id(i) for i in ("D-1001", "D-1002", "D-1003", "D-1004", "D-1005", "D-1006")]
    run_triage(RoutedBackend(), policy, cases, checker=rules, workers=3, raw_log=log)
    lines = read_log(tmp_path / "raw.jsonl")
    # one decision and one extraction per case, plus a retry line for each case where the rules disagreed
    assert len(lines) >= 12
    assert {x["dispute_id"] for x in lines} == {c["dispute_id"] for c in cases}
    assert {x["stage"] for x in lines} <= {"triage", "extraction", "checker_retry"}


def test_an_unwritable_log_does_not_stop_the_run(tmp_path, policy, rules):
    blocker = tmp_path / "file.txt"
    blocker.write_text("x", encoding="utf-8")
    rows = run_triage(RoutedBackend(), policy, [row_by_id("D-1001"), row_by_id("D-1002")], checker=rules,
                      raw_log=RawLog(blocker / "sub" / "raw.jsonl"))
    assert len(rows) == 2
