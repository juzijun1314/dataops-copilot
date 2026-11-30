import asyncio

import httpx
import pytest

from app.clients.http_client import ExternalJsonClient, ExternalServiceError


def run_async(coro):
    return asyncio.run(coro)


def test_get_json_object_returns_response_data() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/status"
        return httpx.Response(200, json={"status": "ok"})

    client = ExternalJsonClient(
        base_url="https://example.test",
        transport=httpx.MockTransport(handler),
    )

    data = run_async(client.get_json_object("/status"))

    assert data == {"status": "ok"}


def test_get_json_object_raises_for_http_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "unavailable"})

    client = ExternalJsonClient(
        base_url="https://example.test",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ExternalServiceError):
        run_async(client.get_json_object("/status"))


def test_http_error_preserves_status_and_retry_after() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"Retry-After": "12.5"},
            json={"error": "rate limited"},
        )

    client = ExternalJsonClient(
        base_url="https://example.test",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ExternalServiceError) as exc_info:
        run_async(client.get_json_object("/status"))

    assert exc_info.value.status_code == 429
    assert exc_info.value.retry_after_seconds == 12.5
    assert exc_info.value.retryable


def test_timeout_has_no_http_status_and_is_retryable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    client = ExternalJsonClient(
        base_url="https://example.test",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ExternalServiceError) as exc_info:
        run_async(client.get_json_object("/status"))

    assert exc_info.value.status_code is None
    assert exc_info.value.retry_after_seconds is None
    assert exc_info.value.retryable


def test_get_json_object_rejects_non_object_json() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["not", "an", "object"])

    client = ExternalJsonClient(
        base_url="https://example.test",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ExternalServiceError, match="non-object JSON"):
        run_async(client.get_json_object("/status"))
