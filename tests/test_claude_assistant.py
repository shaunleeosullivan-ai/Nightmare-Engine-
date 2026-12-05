"""Exercises ClaudeAssistant through the real Anthropic SDK against a mocked HTTP transport."""

import asyncio
import json

import anthropic
import httpx2
import pytest

from nebraska.ai import AIError, AIRefusal, ClaudeAssistant
from nebraska.domain import Build, Substrate


def _client(handler):
    return anthropic.AsyncAnthropic(
        api_key="test-key", max_retries=0,
        http_client=anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler)),
    )


def _message(text: str | None, stop_reason: str = "end_turn") -> dict:
    content = [] if text is None else [{"type": "text", "text": text}]
    return {
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": content, "stop_reason": stop_reason,
        "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 10},
    }


def test_distill_request_shape_and_parsing():
    seen = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["body"] = json.loads(request.content)
        seen["beta"] = request.headers.get("anthropic-beta", "")
        out = {"candidates": [{"first_component_type": "trope", "first_component": "Final Girl",
                               "rule": "Vigilance must survive", "rationale": "r"}]}
        return httpx2.Response(200, json=_message(json.dumps(out)))

    ai = ClaudeAssistant(model="claude-opus-5-5", effort="high", client=_client(handler))
    result = asyncio.run(ai.distill("disruptive, secure", Substrate.brand_strategy, 1))

    assert result.candidates[0].rule == "Vigilance must survive"
    body = seen["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in seen["beta"]
    assert body["output_config"]["effort"] == "high"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert "<brainstorm>" in body["messages"][0]["content"]
    assert "thinking" not in body  # adaptive by default; disabling is a 400 on this model


def test_refusal_raises():
    ai = ClaudeAssistant(
        model="claude-opus-5-5", effort="high",
        client=_client(lambda r: httpx2.Response(200, json=_message(None, stop_reason="refusal"))),
    )
    build = Build(owner="t", title="t", substrate=Substrate.fiction)
    with pytest.raises(AIRefusal):
        asyncio.run(ai.audit(build))


def test_malformed_output_is_a_clean_error():
    ai = ClaudeAssistant(
        model="claude-opus-5-5", effort="high",
        client=_client(lambda r: httpx2.Response(200, json=_message('{"nope": 1}'))),
    )
    build = Build(owner="t", title="t", substrate=Substrate.fiction)
    with pytest.raises(AIError) as info:
        asyncio.run(ai.audit(build))
    assert info.value.code == "AI_ERROR"
