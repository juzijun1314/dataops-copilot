from typing import Any

import httpx


class ExternalServiceError(Exception):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
        retryable: bool = False,
    ) -> None:
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds
        self.retryable = retryable
        super().__init__(message)


class ExternalJsonClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._base_url = base_url
        self._timeout_seconds = timeout_seconds
        self._transport = transport
        self._headers = dict(headers or {})

    async def get_json_object(self, path: str) -> dict[str, Any]:
        return await self._request_json_object("GET", path)

    async def post_json_object(
        self,
        path: str,
        json_body: dict[str, Any],
    ) -> dict[str, Any]:
        return await self._request_json_object("POST", path, json_body=json_body)

    async def _request_json_object(
        self,
        method: str,
        path: str,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        async with httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout_seconds,
            transport=self._transport,
        ) as client:
            try:
                response = await client.request(
                    method, path, json=json_body, headers=self._headers
                )
                response.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise ExternalServiceError(
                    str(exc),
                    status_code=exc.response.status_code,
                    retry_after_seconds=_parse_retry_after(
                        exc.response.headers.get("Retry-After")
                    ),
                    retryable=exc.response.status_code in {429, 502, 503, 504},
                ) from exc
            except httpx.HTTPError as exc:
                raise ExternalServiceError(
                    str(exc),
                    retryable=isinstance(
                        exc,
                        (httpx.TimeoutException, httpx.NetworkError),
                    ),
                ) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise ExternalServiceError("External service returned invalid JSON") from exc

        if not isinstance(data, dict):
            raise ExternalServiceError("External service returned non-object JSON")

        return data


def _parse_retry_after(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if seconds >= 0 else None
