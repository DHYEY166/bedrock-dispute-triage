
"""Regression tests: Converse usage with prompt cache fields (inputTokens is only the non-cached part)."""
import json
from pathlib import Path

from dispute_triage.agent import run_agent_case
from dispute_triage.backends import BedrockBackend
from dispute_triage.config import Settings
from dispute_triage.pricing import estimate_cost_with_cache
from dispute_triage.tools import LookupStore
from dispute_triage.triage import triage_case
from dispute_triage.usage import parse_usage

ROOT = Path(__file__).resolve().parent.parent
POLICY = (ROOT / "data" / "policy.md").read_text(encoding="utf-8")
FINAL = json.dumps({"decision": "escalate_fraud", "confidence": 0.9, "policy_clause": "P3", "reason": "Fraud.",
                    "missing_info": [], "evidence": []})


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)

    def converse(self, **kwargs):
        return self.responses.pop(0)


def backend(responses):
    b = BedrockBackend.__new__(BedrockBackend)
    b.settings = Settings(region="us-east-1", model_id="us.amazon.ergo-1.0", max_tokens=1000)
    b.client = FakeClient(responses)
    b.name = "bedrock"
    b.model_id = "us.amazon.ergo-1.0"
    return b


def case():
    import csv
    with open(ROOT / "data" / "disputes.csv", newline="", encoding="utf-8") as f:
        return next(r for r in csv.DictReader(f) if r["dispute_id"] == "D-1003")


def text_resp(usage):
    return {"output": {"message": {"content": [{"text": FINAL}]}}, "stopReason": "end_turn", "usage": usage}


def tool_resp(usage):
    uses = [
        {"toolUse": {"toolUseId": "t1", "name": "get_transaction", "input": {"transaction_id": "T-1003"}}},
    ]
    return {"output": {"message": {"content": uses}}, "stopReason": "tool_use", "usage": usage}


# Usage like Dhyey's live run: tiny inputTokens, the rest of the prompt in the cache fields.
CACHED_SINGLE = {"inputTokens": 4, "outputTokens": 432, "totalTokens": 436,
                 "cacheReadInputTokens": 856, "cacheWriteInputTokens": 0}


def test_parse_usage_adds_cache_fields():
    u = parse_usage(CACHED_SINGLE)
    assert u.uncached_input_tokens == 4
    assert u.cache_read_tokens == 856
    assert u.input_tokens == 860
    assert parse_usage({}).input_tokens == 0
    assert parse_usage(None).input_tokens == 0


def test_single_shot_counts_cached_input_tokens():
    b = backend([text_resp(CACHED_SINGLE)])
    res = triage_case(b, POLICY, case())
    assert res.input_tokens == 860
    assert res.uncached_input_tokens == 4
    assert res.cache_read_tokens == 856
    expected = (4 * 1.10 + 856 * 0.033 + 432 * 3.30) / 1_000_000
    assert abs(res.cost_usd - expected) < 1e-12


def test_agent_multi_turn_sums_cache_fields_across_turns():
    turn1 = {"inputTokens": 4, "outputTokens": 120, "totalTokens": 124,
             "cacheReadInputTokens": 0, "cacheWriteInputTokens": 1500}
    turn2 = {"inputTokens": 4, "outputTokens": 526, "totalTokens": 530,
             "cacheReadInputTokens": 1900, "cacheWriteInputTokens": 0}
    b = backend([tool_resp(turn1), text_resp(turn2)])
    res = run_agent_case(b, POLICY, case(), LookupStore(str(ROOT / "data")))
    assert res.model_turns == 2
    assert res.input_tokens == (4 + 1500) + (4 + 1900)
    assert res.output_tokens == 646
    assert res.cache_write_tokens == 1500 and res.cache_read_tokens == 1900
    assert [u["raw_usage"]["cacheWriteInputTokens"] for u in res.usage_by_turn] == [1500, 0]
    expected = ((4 + 4) * 1.10 + 1900 * 0.033 + 1500 * 1.375 + 646 * 3.30) / 1_000_000
    assert abs(res.cost_usd - expected) < 1e-12
    assert res.tool_calls == 1


def test_no_cache_fields_behaves_as_before():
    b = backend([text_resp({"inputTokens": 860, "outputTokens": 261, "totalTokens": 1121})])
    res = triage_case(b, POLICY, case())
    assert res.input_tokens == 860
    assert abs(res.cost_usd - (860 * 1.10 + 261 * 3.30) / 1_000_000) < 1e-12


def test_cache_cost_unknown_model_uses_input_rate():
    assert estimate_cost_with_cache("some.model", 10, 10, 10, 10) is None
