import asyncio
import json

import httpx
import pytest
from pydantic import BaseModel, Field

from app.clients.llm_client import (
    LLMClient,
    LLMClientError,
    LLMRateLimitError,
    LLMServiceUnavailableError,
    LLMTransportError,
    LLMMessage,
    LLMToolDefinition,
)


class DiagnosisResult(BaseModel):
    root_cause: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)


def run_async(coro):
    return asyncio.run(coro)


def test_llm_client_posts_messages_and_returns_content() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/chat/completions"
        body = json.loads(request.content)
        assert body == {
            "model": "test-model",
            "messages": [{"role": "user", "content": "hello"}],
            "max_output_tokens": 128,
        }
        return httpx.Response(
            200,
            json={
                "content": "hi there",
                "usage": {
                    "input_tokens": 8,
                    "output_tokens": 2,
                    "total_tokens": 10,
                },
            },
        )

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    response = run_async(
        client.complete(
            [LLMMessage(role="user", content="hello")],
            max_output_tokens=128,
        )
    )

    assert response.content == "hi there"
    assert response.usage is not None
    assert response.usage.input_tokens == 8
    assert response.usage.output_tokens == 2
    assert response.usage.total_tokens == 10


def test_llm_client_sends_bearer_api_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer test-key"
        return httpx.Response(200, json={"content": "ok"})

    client = LLMClient(
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        api_key="test-key",
        transport=httpx.MockTransport(handler),
    )

    assert run_async(client.complete([LLMMessage(role="user", content="hi")])).content == "ok"


def test_llm_client_normalizes_openai_compatible_deepseek_response() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "get_status",
                                        "arguments": '{"task_id":"t1"}',
                                    }
                                }
                            ],
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 3,
                    "completion_tokens": 4,
                    "total_tokens": 7,
                },
            },
        )

    client = LLMClient(
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        transport=httpx.MockTransport(handler),
    )
    response = run_async(
        client.select_tool(
            [LLMMessage(role="user", content="status")],
            [
                LLMToolDefinition(
                    name="get_status",
                    description="Get status",
                    input_schema={"type": "object"},
                )
            ],
        )
    )

    assert response.tool_call.name == "get_status"
    assert response.tool_call.arguments == {"task_id": "t1"}
    assert response.usage is not None
    assert response.usage.total_tokens == 7


def test_llm_client_treats_plain_assistant_content_as_final_answer() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "Tools let an agent act on external systems.",
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 8,
                    "completion_tokens": 9,
                    "total_tokens": 17,
                },
            },
        )

    client = LLMClient(
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        transport=httpx.MockTransport(handler),
    )
    response = run_async(
        client.decide_next_action(
            [LLMMessage(role="user", content="What do tools do?")],
            [
                LLMToolDefinition(
                    name="get_status",
                    description="Get status",
                    input_schema={"type": "object"},
                )
            ],
        )
    )

    assert response.decision.final_answer == (
        "Tools let an agent act on external systems."
    )
    assert response.decision.tool_call is None
    assert response.usage is not None
    assert response.usage.total_tokens == 17


def test_llm_client_serializes_tool_history_with_matching_call_id() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        messages = json.loads(request.content)["messages"]
        assert messages[-2] == {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "get_status",
                        "arguments": '{"task_id": "missing-task"}',
                    },
                }
            ],
        }
        assert messages[-1] == {
            "role": "tool",
            "content": '{"ok": false}',
            "tool_call_id": "call_1",
        }
        return httpx.Response(
            200,
            json={"decision": {"final_answer": "A valid task ID is required."}},
        )

    client = LLMClient(
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        transport=httpx.MockTransport(handler),
    )
    response = run_async(
        client.decide_next_action(
            [
                LLMMessage(role="user", content="check missing-task"),
                LLMMessage(
                    role="assistant",
                    content=(
                        '{"tool_call":{"name":"get_status",'
                        '"arguments":{"task_id":"missing-task"}}}'
                    ),
                ),
                LLMMessage(
                    role="tool",
                    name="get_status",
                    content='{"ok": false}',
                ),
            ],
            [
                LLMToolDefinition(
                    name="get_status",
                    description="Get status",
                    input_schema={"type": "object"},
                )
            ],
        )
    )

    assert response.decision.final_answer == "A valid task ID is required."


def test_llm_client_raises_when_service_fails() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "model unavailable"})

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(LLMClientError):
        run_async(client.complete([LLMMessage(role="user", content="hello")]))


def test_llm_client_translates_rate_limit_to_structured_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"Retry-After": "8"},
            json={"error": "rate limited"},
        )

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(LLMRateLimitError) as exc_info:
        run_async(client.complete([LLMMessage(role="user", content="hello")]))

    assert exc_info.value.status_code == 429
    assert exc_info.value.retry_after_seconds == 8


def test_llm_client_translates_service_unavailable_to_retryable_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            503,
            headers={"Retry-After": "3"},
            json={"error": "temporarily unavailable"},
        )

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(LLMServiceUnavailableError) as exc_info:
        run_async(client.complete([LLMMessage(role="user", content="hello")]))

    assert exc_info.value.status_code == 503
    assert exc_info.value.retry_after_seconds == 3


def test_llm_client_keeps_bad_request_non_retryable() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid request"})

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(LLMClientError) as exc_info:
        run_async(client.complete([LLMMessage(role="user", content="hello")]))

    assert not isinstance(exc_info.value, LLMServiceUnavailableError)
    assert not isinstance(exc_info.value, LLMRateLimitError)


def test_llm_client_translates_timeout_to_retryable_transport_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(LLMTransportError) as exc_info:
        run_async(client.complete([LLMMessage(role="user", content="hello")]))

    assert exc_info.value.status_code is None
    assert exc_info.value.retry_after_seconds is None


def test_llm_client_rejects_missing_content() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": "missing content"})

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(LLMClientError, match="missing content"):
        run_async(client.complete([LLMMessage(role="user", content="hello")]))


def test_llm_client_allows_response_without_usage() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"content": "hi there"})

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    response = run_async(
        client.complete([LLMMessage(role="user", content="hello")])
    )

    assert response.usage is None


def test_llm_client_rejects_invalid_usage() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "content": "hi there",
                "usage": {
                    "input_tokens": -1,
                    "output_tokens": 2,
                    "total_tokens": 1,
                },
            },
        )

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(LLMClientError, match="invalid usage"):
        run_async(client.complete([LLMMessage(role="user", content="hello")]))


def test_llm_client_rejects_non_positive_max_output_tokens() -> None:
    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
    )

    with pytest.raises(ValueError, match="at least 1"):
        run_async(
            client.complete(
                [LLMMessage(role="user", content="hello")],
                max_output_tokens=0,
            )
        )


def test_llm_client_returns_validated_structured_output() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["response_format"] == {
            "type": "json_schema",
            "json_schema": {
                "name": "DiagnosisResult",
                "schema": DiagnosisResult.model_json_schema(),
            },
        }
        return httpx.Response(
            200,
            json={
                "content": json.dumps(
                    {"root_cause": "upstream_delay", "confidence": 0.9}
                ),
                "usage": {
                    "input_tokens": 20,
                    "output_tokens": 12,
                    "total_tokens": 32,
                },
            },
        )

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    response = run_async(
        client.complete_structured(
            [LLMMessage(role="user", content="diagnose task-123")],
            DiagnosisResult,
        )
    )

    assert response.output == DiagnosisResult(
        root_cause="upstream_delay",
        confidence=0.9,
    )
    assert response.usage is not None
    assert response.usage.total_tokens == 32


def test_llm_client_rejects_structured_output_that_is_not_json() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"content": "upstream delay"})

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(LLMClientError, match="not valid JSON"):
        run_async(
            client.complete_structured(
                [LLMMessage(role="user", content="diagnose task-123")],
                DiagnosisResult,
            )
        )


def test_llm_client_rejects_structured_output_with_wrong_schema() -> None:
    #构造模型响应部分
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "content": json.dumps(
                    {"root_cause": "upstream_delay", "confidence": 1.5}
                )
            },
        )

    client = LLMClient(
        base_url="https://llm.example.test",
        model="test-model",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(LLMClientError, match="requested schema"):
        run_async(
            client.complete_structured(
                [LLMMessage(role="user", content="diagnose task-123")],
                DiagnosisResult,
            )
        )
