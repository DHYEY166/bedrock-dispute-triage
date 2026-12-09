from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError, NoCredentialsError

from dispute_triage.backends import (
    BedrockBackend,
    FatalBackendError,
    MockBackend,
    TransientBackendError,
)
from dispute_triage.config import Settings, settings_from_env
from dispute_triage.triage import build_prompt, prompt_case, SYSTEM


def converse_response(text="{}", extra_blocks=()):
    return {
        "output": {"message": {"role": "assistant", "content": [*extra_blocks, {"text": text}]}},
        "usage": {"inputTokens": 321, "outputTokens": 45, "totalTokens": 366},
        "metrics": {"latencyMs": 100},
    }


def client_error(code):
    return ClientError({"Error": {"Code": code, "Message": "boom"}}, "Converse")


def test_converse_call_shape_and_usage():
    client = MagicMock()
    client.converse.return_value = converse_response('{"a": 1}')
    backend = BedrockBackend(Settings(), client=client)
    reply = backend.complete("sys", [{"role": "user", "text": "hi"}])

    kwargs = client.converse.call_args.kwargs
    assert kwargs["modelId"] == "us.amazon.ergo-1.0"
    assert kwargs["system"] == [{"text": "sys"}]
    assert kwargs["messages"] == [{"role": "user", "content": [{"text": "hi"}]}]
    assert kwargs["inferenceConfig"]["maxTokens"] == 8192
    assert reply.text == '{"a": 1}'
    assert (reply.input_tokens, reply.output_tokens) == (321, 45)
    assert reply.latency_ms >= 0


def test_reasoning_blocks_are_dropped():
    client = MagicMock()
    reasoning = {"reasoningContent": {"reasoningText": {"text": "thinking..."}}}
    client.converse.return_value = converse_response("answer", extra_blocks=[reasoning])
    reply = BedrockBackend(Settings(), client=client).complete("s", [{"role": "user", "text": "q"}])
    assert reply.text == "answer"


def test_boto3_client_is_built_with_region():
    with patch("boto3.client") as make:
        BedrockBackend(Settings(region="us-east-2"))
    assert make.call_args.args[0] == "bedrock-runtime"
    assert make.call_args.kwargs["region_name"] == "us-east-2"


@pytest.mark.parametrize("code", ["AccessDeniedException", "ResourceNotFoundException", "ValidationException", "ExpiredTokenException"])
def test_setup_errors_are_fatal(code):
    client = MagicMock()
    client.converse.side_effect = client_error(code)
    with pytest.raises(FatalBackendError) as exc:
        BedrockBackend(Settings(), client=client).complete("s", [{"role": "user", "text": "q"}])
    assert code in str(exc.value)


def test_throttling_is_transient():
    client = MagicMock()
    client.converse.side_effect = client_error("ThrottlingException")
    with pytest.raises(TransientBackendError):
        BedrockBackend(Settings(), client=client).complete("s", [{"role": "user", "text": "q"}])


def test_no_credentials_is_fatal():
    client = MagicMock()
    client.converse.side_effect = NoCredentialsError()
    with pytest.raises(FatalBackendError, match="aws login"):
        BedrockBackend(Settings(), client=client).complete("s", [{"role": "user", "text": "q"}])


def test_settings_precedence():
    env = {"DISPUTE_TRIAGE_REGION": "us-west-2", "DISPUTE_TRIAGE_MODEL_ID": "global.amazon.ergo-1.0"}
    s = settings_from_env(env)
    assert (s.region, s.model_id) == ("us-west-2", "global.amazon.ergo-1.0")
    s = settings_from_env(env, region="us-east-2")
    assert s.region == "us-east-2"
    d = settings_from_env({})
    assert (d.region, d.model_id, d.max_tokens) == ("us-east-1", "us.amazon.ergo-1.0", 8192)


def test_mock_backend_reads_case_from_prompt(case, policy):
    prompt = build_prompt(policy, prompt_case(case))
    reply = MockBackend().complete(SYSTEM, [{"role": "user", "text": prompt}])
    assert '"decision"' in reply.text
