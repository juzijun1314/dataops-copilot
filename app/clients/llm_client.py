import json
import asyncio
from urllib.parse import urlparse
from typing import Any, Generic, Literal, TypeVar

import httpx
from pydantic import BaseModel, Field, ValidationError, model_validator

from app.clients.http_client import ExternalJsonClient, ExternalServiceError
from app.observability.models import TraceContext
from app.observability.tracing import Tracer


class LLMClientError(Exception):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
    ) -> None:
        self.status_code = status_code
        super().__init__(message)


class LLMRetryableError(LLMClientError):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        self.retryable = True
        self.retry_after_seconds = retry_after_seconds
        super().__init__(message, status_code=status_code)


class LLMRateLimitError(LLMRetryableError):
    def __init__(
        self,
        message: str,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(
            message,
            status_code=429,
            retry_after_seconds=retry_after_seconds,
        )


class LLMServiceUnavailableError(LLMRetryableError):
    pass


class LLMTransportError(LLMRetryableError):
    pass


class LLMMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = Field(min_length=1)
    name: str | None = Field(default=None, min_length=1)


class LLMUsage(BaseModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)


class LLMResponse(BaseModel):
    content: str = Field(min_length=1)
    usage: LLMUsage | None = None


StructuredOutput = TypeVar("StructuredOutput", bound=BaseModel)


class StructuredLLMResponse(BaseModel, Generic[StructuredOutput]):
    output: StructuredOutput
    usage: LLMUsage | None = None


class LLMToolDefinition(BaseModel):
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    input_schema: dict[str, Any]


class LLMToolCall(BaseModel):
    name: str = Field(min_length=1)
    arguments: dict[str, Any]


class LLMToolResponse(BaseModel):
    tool_call: LLMToolCall
    usage: LLMUsage | None = None


class LLMAgentDecision(BaseModel):
    tool_call: LLMToolCall | None = None
    final_answer: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def require_exactly_one_action(self) -> "LLMAgentDecision":
        if (self.tool_call is None) == (self.final_answer is None):
            raise ValueError("Decision must contain exactly one action")
        return self


class LLMAgentResponse(BaseModel):
    decision: LLMAgentDecision
    usage: LLMUsage | None = None


class LLMClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
        api_key: str | None = None,
        tracer: Tracer | None = None,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.5,
    ) -> None:
        self._model = model
        self._tracer = tracer
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        if retry_backoff_seconds < 0:
            raise ValueError("retry_backoff_seconds must not be negative")
        self._max_retries = max_retries
        self._retry_backoff_seconds = retry_backoff_seconds
        self._json_client = ExternalJsonClient(
            base_url=base_url,
            timeout_seconds=timeout_seconds,
            transport=transport,
            headers=(
                {"Authorization": f"Bearer {api_key}"}
                if api_key
                else None
            ),
        )

    async def complete(
        self,
        messages: list[LLMMessage],
        max_output_tokens: int = 512,
    ) -> LLMResponse:
        if max_output_tokens < 1:
            raise ValueError("max_output_tokens must be at least 1")

        request_body = {
            "model": self._model,
            "messages": [message.model_dump(exclude_none=True) for message in messages],
            "max_output_tokens": max_output_tokens,
        }

        data = await self._post_completion(request_body)

        content = data.get("content")
        if not isinstance(content, str) or content == "":
            raise LLMClientError("Model response missing content")

        return LLMResponse(content=content, usage=self._parse_usage(data))

    async def complete_structured(
        self,
        messages: list[LLMMessage],
        response_model: type[StructuredOutput],
        max_output_tokens: int = 512,
        trace_context: TraceContext | None = None,
    ) -> StructuredLLMResponse[StructuredOutput]:
        if max_output_tokens < 1:
            raise ValueError("max_output_tokens must be at least 1")

        request_body = {
            "model": self._model,
            "messages": [message.model_dump(exclude_none=True) for message in messages],
            "max_output_tokens": max_output_tokens,
            "response_format": self._structured_response_format(response_model),
        }
        if self._tracer is None or trace_context is None:
            data = await self._post_completion(request_body)
            return self._parse_structured_response(data, response_model)

        async with self._tracer.span(
            "llm.request",
            trace_context,
            {
                "llm.model": self._model,
                "llm.operation": "complete_structured",
                "llm.response_model": response_model.__name__,
                "llm.max_output_tokens": max_output_tokens,
            },
        ) as scope:
            try:
                data = await self._post_completion(request_body)
                response = self._parse_structured_response(data, response_model)
            except LLMClientError as exc:
                if exc.status_code is not None:
                    scope.set_attribute("http.status_code", exc.status_code)
                raise
            if response.usage is not None:
                scope.set_attributes(
                    {
                        "llm.input_tokens": response.usage.input_tokens,
                        "llm.output_tokens": response.usage.output_tokens,
                        "llm.total_tokens": response.usage.total_tokens,
                    }
                )
            return response

    def _parse_structured_response(
        self,
        data: dict[str, Any],
        response_model: type[StructuredOutput],
    ) -> StructuredLLMResponse[StructuredOutput]:

        content = data.get("content")
        if not isinstance(content, str) or content == "":
            raise LLMClientError("Model response missing content")

        try:
            raw_output = json.loads(content)
        except json.JSONDecodeError as exc:
            raise LLMClientError("Model response content is not valid JSON") from exc

        try:
            output = response_model.model_validate(raw_output)
        except ValidationError as exc:
            raise LLMClientError(
                "Model response does not match the requested schema"
            ) from exc

        return StructuredLLMResponse(
            output=output,
            usage=self._parse_usage(data),
        )

    def _structured_response_format(
        self,
        response_model: type[StructuredOutput],
    ) -> dict[str, Any]:
        """Choose the wire format while keeping Pydantic validation local.

        DeepSeek's Chat Completions endpoint currently supports JSON Object
        mode rather than OpenAI's strict ``json_schema`` mode.  The latter is
        retained for generic OpenAI-compatible providers and for tests.  In
        both cases ``model_validate`` below remains the authoritative check.
        """
        host = urlparse(str(self._json_client._base_url)).hostname or ""
        if host == "api.deepseek.com" or host.endswith(".deepseek.com"):
            return {"type": "json_object"}
        return {
            "type": "json_schema",
            "json_schema": {
                "name": response_model.__name__,
                "schema": response_model.model_json_schema(),
            },
        }

    async def _post_completion(
        self,
        request_body: dict[str, Any],
    ) -> dict[str, Any]:
        last_error: ExternalServiceError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                data = await self._json_client.post_json_object(
                    "/chat/completions",
                    request_body,
                )
                return self._normalize_openai_response(data)
            except ExternalServiceError as exc:
                last_error = exc
                if exc.retryable and attempt < self._max_retries:
                    delay = exc.retry_after_seconds
                    if delay is None:
                        delay = self._retry_backoff_seconds * (2**attempt)
                    await asyncio.sleep(delay)
                    continue
                break
        if last_error is None:
            raise LLMClientError("Model request failed without an error detail")
        if last_error.status_code == 429:
            raise LLMRateLimitError(
                str(last_error),
                retry_after_seconds=last_error.retry_after_seconds,
            ) from last_error
        if last_error.status_code in {502, 503, 504}:
            raise LLMServiceUnavailableError(
                str(last_error),
                status_code=last_error.status_code,
                retry_after_seconds=last_error.retry_after_seconds,
            ) from last_error
        if last_error.retryable:
            raise LLMTransportError(
                str(last_error),
                status_code=None,
            ) from last_error
        raise LLMClientError(
            str(last_error), status_code=last_error.status_code
        ) from last_error

    def _normalize_openai_response(self, data: dict[str, Any]) -> dict[str, Any]:
        """Normalize OpenAI-compatible DeepSeek responses for this client."""
        if "choices" not in data:
            return data
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMClientError("Model response contains no choices")
        message = choices[0].get("message")
        if not isinstance(message, dict):
            raise LLMClientError("Model response contains invalid message")
        normalized: dict[str, Any] = {
            "content": message.get("content") or "",
            "usage": {
                "input_tokens": data.get("usage", {}).get("prompt_tokens", 0),
                "output_tokens": data.get("usage", {}).get("completion_tokens", 0),
                "total_tokens": data.get("usage", {}).get("total_tokens", 0),
            },
        }
        tool_calls = message.get("tool_calls")
        if isinstance(tool_calls, list) and tool_calls:
            call = tool_calls[0]
            function = call.get("function", {})
            try:
                arguments = json.loads(function.get("arguments", "{}"))
            except (TypeError, json.JSONDecodeError) as exc:
                raise LLMClientError("Model returned invalid tool arguments") from exc
            normalized["tool_call"] = {
                "name": function.get("name"),
                "arguments": arguments,
            }
            normalized["decision"] = {"tool_call": normalized["tool_call"]}
        elif isinstance(normalized["content"], str) and normalized["content"]:
            try:
                parsed = json.loads(normalized["content"])
                if isinstance(parsed, dict) and (
                    "tool_call" in parsed or "final_answer" in parsed
                ):
                    normalized["decision"] = parsed
            except json.JSONDecodeError:
                normalized["decision"] = {
                    "final_answer": normalized["content"]
                }
        return normalized

    async def select_tool(
        self,
        messages: list[LLMMessage],
        tools: list[LLMToolDefinition],
        max_output_tokens: int = 512,
    ) -> LLMToolResponse:
        if not tools:
            raise ValueError("tools must not be empty")
        if max_output_tokens < 1:
            raise ValueError("max_output_tokens must be at least 1")

        request_body = {
            "model": self._model,
            "messages": [message.model_dump(exclude_none=True) for message in messages],
            "max_output_tokens": max_output_tokens,
            "tools": [self._to_openai_tool(tool) for tool in tools],
        }
        data = await self._post_completion(request_body)

        try:
            #根据LLMToolCall去校验tool_call下面字段的格式，且返回LLMToolCall这个实例
            tool_call = LLMToolCall.model_validate(data.get("tool_call"))
        except ValidationError as exc:
            raise LLMClientError("Model response contains invalid tool call") from exc

        allowed_tool_names = {tool.name for tool in tools}
        if tool_call.name not in allowed_tool_names:
            raise LLMClientError(
                f"Model selected unavailable tool: {tool_call.name}"
            )

        return LLMToolResponse(
            tool_call=tool_call,
            usage=self._parse_usage(data),
        )

    async def decide_next_action(
        self,
        messages: list[LLMMessage],
        tools: list[LLMToolDefinition],
        max_output_tokens: int = 512,
        trace_context: TraceContext | None = None,
    ) -> LLMAgentResponse:
        if not tools:
            raise ValueError("tools must not be empty")
        if max_output_tokens < 1:
            raise ValueError("max_output_tokens must be at least 1")

        request_body = {
            "model": self._model,
            "messages": self._to_openai_messages(messages),
            "max_output_tokens": max_output_tokens,
            "tools": [self._to_openai_tool(tool) for tool in tools],
        }
        if self._tracer is None or trace_context is None:
            data = await self._post_completion(request_body)
            return self._parse_agent_response(data, tools)

        async with self._tracer.span(
            "llm.request",
            trace_context,
            {
                "llm.model": self._model,
                "llm.operation": "decide_next_action",
                "llm.max_output_tokens": max_output_tokens,
            },
        ) as scope:
            try:
                data = await self._post_completion(request_body)
                response = self._parse_agent_response(data, tools)
            except LLMClientError as exc:
                if exc.status_code is not None:
                    scope.set_attribute("http.status_code", exc.status_code)
                raise
            if response.usage is not None:
                scope.set_attributes(
                    {
                        "llm.input_tokens": response.usage.input_tokens,
                        "llm.output_tokens": response.usage.output_tokens,
                        "llm.total_tokens": response.usage.total_tokens,
                    }
                )
            return response

    def _parse_agent_response(
        self,
        data: dict[str, Any],
        tools: list[LLMToolDefinition],
    ) -> LLMAgentResponse:

        try:
            decision = LLMAgentDecision.model_validate(data.get("decision"))
        except ValidationError as exc:
            raise LLMClientError("Model response contains invalid decision") from exc

        if decision.tool_call is not None:
            allowed_tool_names = {tool.name for tool in tools}
            if decision.tool_call.name not in allowed_tool_names:
                raise LLMClientError(
                    f"Model selected unavailable tool: {decision.tool_call.name}"
                )

        return LLMAgentResponse(
            decision=decision,
            usage=self._parse_usage(data),
        )

    @staticmethod
    def _to_openai_tool(tool: LLMToolDefinition) -> dict[str, Any]:
        """Convert the project's tool definition to OpenAI-compatible shape."""
        return {
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.input_schema,
            },
        }

    @staticmethod
    def _to_openai_messages(
        messages: list[LLMMessage],
    ) -> list[dict[str, Any]]:
        wire_messages: list[dict[str, Any]] = []
        pending_tool_call_id: str | None = None
        for index, message in enumerate(messages):
            if message.role == "assistant":
                try:
                    payload = json.loads(message.content)
                except json.JSONDecodeError:
                    payload = None
                raw_tool_call = (
                    payload.get("tool_call")
                    if isinstance(payload, dict)
                    else None
                )
                if isinstance(raw_tool_call, dict):
                    tool_call = LLMToolCall.model_validate(raw_tool_call)
                    pending_tool_call_id = f"call_{index}"
                    wire_messages.append(
                        {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": pending_tool_call_id,
                                    "type": "function",
                                    "function": {
                                        "name": tool_call.name,
                                        "arguments": json.dumps(
                                            tool_call.arguments,
                                            ensure_ascii=False,
                                        ),
                                    },
                                }
                            ],
                        }
                    )
                    continue
            if message.role == "tool" and pending_tool_call_id is not None:
                wire_messages.append(
                    {
                        "role": "tool",
                        "content": message.content,
                        "tool_call_id": pending_tool_call_id,
                    }
                )
                pending_tool_call_id = None
                continue
            wire_messages.append(message.model_dump(exclude_none=True))
        return wire_messages

    def _parse_usage(self, data: dict[str, Any]) -> LLMUsage | None:
        raw_usage = data.get("usage")
        if raw_usage is None:
            return None

        try:
            return LLMUsage.model_validate(raw_usage)
        except ValidationError as exc:
            raise LLMClientError("Model response contains invalid usage") from exc
