"""The calling side of both protocols, recording each step it takes."""

import asyncio
from typing import Any

import httpx

from .a2a import FINAL, VERSION


class RemoteError(RuntimeError):
    """The other side answered with a JSON-RPC error, or never finished."""


class Client:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http
        self._count = 0
        self.log: list[str] = []

    async def _post(self, path: str, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._count += 1
        response = await self._http.post(
            path,
            json={"jsonrpc": "2.0", "id": self._count, "method": method, "params": params},
            headers={"A2A-Version": VERSION},
        )
        body = response.raise_for_status().json()
        if error := body.get("error"):
            raise RemoteError(f"{error['code']}: {error['message']}")
        return body["result"]

    async def call_tool(self, csv_text: str, key: str | None) -> dict[str, Any]:
        arguments = {"csv": csv_text} | ({"key": key} if key else {})
        result = await self._post(
            "/mcp", "tools/call", {"name": "check_csv", "arguments": arguments}
        )
        note = f"error: {result['content'][0]['text']}" if result["isError"] else "result"
        self.log.append(f"tools/call -> {note}")
        return result

    async def card_url(self) -> str:
        """Pick an interface we can speak. Never mix fields from two of them."""
        card = (await self._http.get("/.well-known/agent-card.json")).raise_for_status().json()
        for option in card["supportedInterfaces"]:
            if (option["protocolBinding"], option["protocolVersion"]) == ("JSONRPC", VERSION):
                self.log.append(f"agent card -> {card['name']}, A2A {VERSION}")
                return option["url"]
        raise RemoteError("no interface in common")

    async def send(
        self, url: str, message_id: str, texts: list[str], task_id: str | None = None
    ) -> dict[str, Any]:
        message: dict[str, Any] = {
            "messageId": message_id,
            "role": "ROLE_USER",
            "parts": [{"text": text} for text in texts],
        }
        if task_id:
            message["taskId"] = task_id
        params = {"message": message, "configuration": {"returnImmediately": True}}
        task = (await self._post(url, "SendMessage", params))["task"]
        self.log.append(f"SendMessage -> {task['status']['state']}")
        return task

    async def wait(self, url: str, task_id: str, timeout: float = 20) -> dict[str, Any]:  # noqa: ASYNC109
        """Poll until the task ends. The log shows changes of state, not every poll."""
        try:
            async with asyncio.timeout(timeout):
                while True:
                    task = await self._post(url, "GetTask", {"id": task_id})
                    if task["status"]["state"] in FINAL:
                        self.log.append(f"GetTask -> {task['status']['state']}")
                        return task
                    await asyncio.sleep(0.02)
        except TimeoutError as exc:
            raise RemoteError(f"{task_id} did not finish in time") from exc
