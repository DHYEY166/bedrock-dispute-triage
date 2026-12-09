
"""Tests for the agent loop (lookup tools), the mock rule order, confident errors and quick-connect env."""
import csv
import json
from pathlib import Path

import pytest

from dispute_triage.agent import run_agent_case
from dispute_triage.backends import MockBackend, TurnReply
from dispute_triage.evaluate import compute_metrics, render_report
from dispute_triage.quickconnect import aws_env, build_config
from dispute_triage.tools import LookupStore, run_tool

ROOT = Path(__file__).resolve().parent.parent
DATA = str(ROOT / "data")
POLICY = (ROOT / "data" / "policy.md").read_text(encoding="utf-8")


def cases():
    with open(ROOT / "data" / "disputes.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def case(cid):
    return next(c for c in cases() if c["dispute_id"] == cid)


FINAL = json.dumps({"decision": "escalate_fraud", "confidence": 0.9, "policy_clause": "P3", "reason": "Fraud.",
                    "missing_info": [], "evidence": ["transaction.three_ds_authenticated = False"]})


class Scripted:
    """A fake Converse backend. Each item is a TurnReply or a list of tool uses."""

    name = "fake"
    model_id = "us.amazon.ergo-1.0"

    def __init__(self, turns):
        self.turns = list(turns)
        self.sent = []

    def converse_turn(self, system, messages, tools):
        self.sent.append(json.loads(json.dumps(messages)))
        t = self.turns.pop(0)
        if isinstance(t, TurnReply):
            return t
        uses = t
        blocks = [{"toolUse": {"toolUseId": u["tool_use_id"], "name": u["name"], "input": u["input"]}} for u in uses]
        return TurnReply(text="", content_blocks=blocks, tool_uses=uses, stop_reason="tool_use",
                         input_tokens=100, output_tokens=20, latency_ms=50)


def text_turn(text, tin=300, tout=60):
    return TurnReply(text=text, content_blocks=[{"text": text}], tool_uses=[], stop_reason="end_turn",
                     input_tokens=tin, output_tokens=tout, latency_ms=70)


def use(name, inp, i="u1"):
    return {"tool_use_id": i, "name": name, "input": inp}


def test_mock_agent_trace_is_deterministic_and_uses_tools():
    store = LookupStore(DATA)
    a = run_agent_case(MockBackend(), POLICY, case("D-1001"), store)
    b = run_agent_case(MockBackend(), POLICY, case("D-1001"), store)
    assert a.tool_trace == b.tool_trace
    assert a.tool_calls == 3
    assert a.tools_used == ["get_transaction", "get_dispute_history", "get_merchant_profile"]
    assert a.valid_json and a.evidence


def test_mock_follows_policy_order_d1003_fraud_beats_repeat_disputer():
    c = case("D-1003")
    assert c["label"] == "escalate_fraud"
    from dispute_triage.triage import build_prompt

    single = MockBackend().complete("s", [{"role": "user", "text": build_prompt(POLICY, c)}])
    assert json.loads(single.text)["decision"] == "escalate_fraud"
    agent = run_agent_case(MockBackend(), POLICY, c, LookupStore(DATA))
    assert (agent.decision, agent.policy_clause) == ("escalate_fraud", "P3")


def test_mock_matches_labels_on_all_cases_in_both_modes():
    store = LookupStore(DATA)
    for c in cases():
        assert run_agent_case(MockBackend(), POLICY, c, store).decision == c["label"], c["dispute_id"]


def test_agent_prompt_has_only_ids_and_claim():
    b = Scripted([text_turn(FINAL)])
    run_agent_case(b, POLICY, case("D-1003"), LookupStore(DATA))
    prompt = b.sent[0][0]["content"][0]["text"]
    body = json.loads(prompt.split("DISPUTE (ids and the customer's claim only):\n")[1].split("\n")[0])
    assert set(body) == {"dispute_id", "transaction_id", "customer_id", "merchant_id", "customer_reason",
                         "customer_narrative"}


def test_tool_turn_cap_is_enforced():
    loop = [[use("get_transaction", {"transaction_id": "T-1001"})]]
    b = Scripted([loop[0]] * 20)
    res = run_agent_case(b, POLICY, case("D-1001"), LookupStore(DATA), max_tool_turns=2)
    assert res.tool_cap_hit
    assert res.tool_turns <= 3
    assert len(b.sent) <= 5
    assert not res.valid_json
    assert "tool turn limit" in res.error


def test_malformed_tool_input_returns_error_result_and_loop_continues():
    store = LookupStore(DATA)
    assert "error" in run_tool(store, "get_transaction", "not an object")
    assert "error" in run_tool(store, "get_transaction", {})
    assert "error" in run_tool(store, "nope", {})
    assert "error" in run_tool(store, "get_merchant_profile", {"merchant_id": "M-999"})
    b = Scripted([[use("get_transaction", "garbage")], text_turn(FINAL)])
    res = run_agent_case(b, POLICY, case("D-1001"), store)
    assert res.tool_trace[0]["status"] == "error"
    assert res.valid_json and res.decision == "escalate_fraud"
    tool_result = b.sent[1][-1]["content"][0]["toolResult"]
    assert tool_result["status"] == "error"


def test_cost_and_tokens_are_summed_across_turns():
    b = Scripted([[use("get_transaction", {"transaction_id": "T-1001"})],
                  [use("get_merchant_profile", {"merchant_id": "M-007"}, "u2")],
                  text_turn(FINAL, 300, 60)])
    res = run_agent_case(b, POLICY, case("D-1001"), LookupStore(DATA))
    assert (res.input_tokens, res.output_tokens) == (500, 100)
    assert res.cost_usd == pytest.approx((500 * 1.10 + 100 * 3.30) / 1_000_000)
    assert res.latency_ms == pytest.approx(170)
    assert res.tool_calls == 2


def test_lookup_tables_match_generator(tmp_path):
    from dispute_triage.lookup_data import write_lookup_files

    write_lookup_files(str(ROOT / "data" / "disputes.csv"), str(tmp_path))
    for name in ("transactions.csv", "dispute_history.csv", "merchants.csv"):
        assert (tmp_path / name).read_bytes() == (ROOT / "data" / name).read_bytes()


def test_confident_errors_are_counted():
    rows = [
        {"dispute_id": "A", "label": "auto_credit", "decision": "human_review", "confidence": "0.9", "valid_json": "true"},
        {"dispute_id": "B", "label": "auto_credit", "decision": "human_review", "confidence": "0.5", "valid_json": "true"},
        {"dispute_id": "C", "label": "auto_credit", "decision": "auto_credit", "confidence": "0.95", "valid_json": "true"},
        {"dispute_id": "D", "label": "auto_credit", "decision": "human_review", "confidence": "", "valid_json": "false"},
    ]
    m = compute_metrics(rows)
    assert m["n_confident_errors"] == 1
    assert "## Confident errors" in render_report(m)
    assert compute_metrics(rows, 0.95)["n_confident_errors"] == 0


def test_quick_connect_includes_aws_profile_and_region_from_shell():
    env = aws_env(None, {"AWS_PROFILE": "cb-builder", "AWS_REGION": "us-east-1", "AWS_SECRET_ACCESS_KEY": "x"})
    assert env == {"AWS_PROFILE": "cb-builder", "AWS_REGION": "us-east-1"}
    assert aws_env("other", {"AWS_PROFILE": "cb-builder"}) == {"AWS_PROFILE": "other"}
    assert aws_env(None, {}) == {}
    cfg = build_config("/py", "/repo", "/repo/out/export", env)
    got = cfg["mcpServers"]["dispute-triage"]["env"]
    assert got["AWS_PROFILE"] == "cb-builder" and "AWS_SECRET_ACCESS_KEY" not in got
