"""Send JSON and turn every transport or status failure into one kind of error."""

from collections.abc import Callable
from typing import Any

import httpx

from .contracts import ProviderError, kind_for_status

Json = dict[str, Any]


async def post(
    http: httpx.AsyncClient, provider: str, path: str, body: Json, detail: Callable[[Any], str]
) -> Json:
    try:
        reply = await http.post(path, json=body)
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout", provider, "no answer in time") from exc
    except httpx.TransportError as exc:
        raise ProviderError("unavailable", provider, type(exc).__name__) from exc
    try:
        data = reply.json()
    except ValueError:
        data = None
    if not reply.is_success:
        why = detail(data) if isinstance(data, dict) else "no readable error body"
        raise ProviderError(kind_for_status(reply.status_code), provider, why)
    if not isinstance(data, dict):
        raise ProviderError("bad_reply", provider, "the reply is not a JSON object")
    return data
