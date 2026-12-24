"""One capability behind two protocols: an MCP-style tool call and an A2A 1.0 style agent.

Both run the csv-health-check skill. The tool needs every input at once. The agent keeps a task
open, so it can ask for what is missing.
"""

import asyncio
import json
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .skills import Skill, SkillError, run_script

VERSION = "1.0"
SCRIPT = "scripts/check_csv.py"
FINAL = {
    "TASK_STATE_COMPLETED",
    "TASK_STATE_FAILED",
    "TASK_STATE_CANCELED",
    "TASK_STATE_REJECTED",
}
CARD: dict[str, Any] = {
    "name": "Data review desk",
    "description": "Checks a CSV file and asks which column is the key when it isn't told.",
    "version": "1.2.0",
    "supportedInterfaces": [
        {
            "url": "http://127.0.0.1/a2a",
            "protocolBinding": "JSONRPC",
            "protocolVersion": VERSION,
        }
    ],
    "capabilities": {"streaming": False, "pushNotifications": False},
    "defaultInputModes": ["text/plain"],
    "defaultOutputModes": ["application/json"],
    "skills": [
        {
            "id": "review-csv",
            "name": "Review a CSV",
            "description": "Finds uneven rows, duplicate keys, missing values and mixed types.",
            "tags": ["csv", "data quality"],
        }
    ],
}


class RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


class ReviewAgent:
    """Holds tasks in memory. A real service would use a database and check who is asking."""

    def __init__(self, skill: Skill) -> None:
        self._skill = skill
        self._tasks: dict[str, dict[str, Any]] = {}
        self._files: dict[str, str] = {}
        self._jobs: dict[str, asyncio.Task[None]] = {}
        self._by_message: dict[str, str] = {}

    async def handle(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        match method:
            case "SendMessage":
                return {"task": await self._send(params)}
            case "GetTask":
                return self._find(params.get("id"))
            case "CancelTask":
                return self._cancel(self._find(params.get("id")))
        raise RpcError(-32601, f"Method not found: {method}")

    def _find(self, task_id: object) -> dict[str, Any]:
        task = self._tasks.get(str(task_id))
        if task is None:
            raise RpcError(-32001, "Task not found")
        return task

    async def _send(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            message = params["message"]
            message_id = str(message["messageId"])
            texts = [str(part["text"]) for part in message["parts"] if "text" in part]
        except (KeyError, TypeError) as exc:
            raise RpcError(-32602, "message needs messageId and parts") from exc
        if known := self._by_message.get(message_id):
            return self._tasks[known]  # The same message again, for example after a lost reply.
        if "taskId" in message:
            task = self._find(message["taskId"])
            if task["status"]["state"] != "TASK_STATE_INPUT_REQUIRED":
                raise RpcError(-32004, "this task is not waiting for a message")
            key = texts[0].strip() if texts else ""
        else:
            if not texts:
                raise RpcError(-32602, "send the CSV as a text part")
            number = len(self._tasks) + 1
            task = {"id": f"task-{number}", "contextId": f"context-{number}", "status": {}}
            self._tasks[task["id"]], self._files[task["id"]] = task, texts[0]
            key = texts[1].strip() if len(texts) > 1 else ""
        self._by_message[message_id] = task["id"]
        if not key:
            self._status(task, "INPUT_REQUIRED", "Which column should be unique?")
            return task
        self._status(task, "WORKING")
        job = self._jobs[task["id"]] = asyncio.create_task(self._work(task, key))
        if not params.get("configuration", {}).get("returnImmediately"):
            await asyncio.wait([job])
        return task

    async def _work(self, task: dict[str, Any], key: str) -> None:
        text = self._files[task["id"]]
        try:
            output = await asyncio.to_thread(run_script, self._skill, SCRIPT, ["--key", key], text)
        except SkillError as exc:
            self._status(task, "FAILED", str(exc))
            return
        task["artifacts"] = [{"artifactId": "report", "parts": [{"data": json.loads(output)}]}]
        self._status(task, "COMPLETED")

    def _cancel(self, task: dict[str, Any]) -> dict[str, Any]:
        if task["status"]["state"] in FINAL:
            raise RpcError(-32002, "Task cannot be canceled")
        if job := self._jobs.get(task["id"]):
            job.cancel()
        self._status(task, "CANCELED")
        return task

    def _status(self, task: dict[str, Any], state: str, text: str | None = None) -> None:
        status: dict[str, Any] = {"state": f"TASK_STATE_{state}"}
        task["status"] = status
        if text:
            status["message"] = {
                "messageId": f"{task['id']}-{state.lower()}",
                "role": "ROLE_AGENT",
                "parts": [{"text": text}],
            }


def call_tool(skill: Skill, params: dict[str, Any]) -> dict[str, Any]:
    """The `result` of an MCP tools/call. Week 12 builds the rest of such a server."""
    if params.get("name") != "check_csv":
        raise RpcError(-32602, f"Unknown tool: {params.get('name')}")
    arguments = params.get("arguments", {})
    try:
        if missing := [name for name in ("csv", "key") if not arguments.get(name)]:
            raise SkillError(f"missing argument: {', '.join(missing)}")
        output = run_script(skill, SCRIPT, ["--key", str(arguments["key"])], str(arguments["csv"]))
    except SkillError as exc:
        return {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    return {
        "content": [{"type": "text", "text": output}],
        "structuredContent": json.loads(output),
        "isError": False,
    }


def create_app(skill: Skill) -> FastAPI:
    app = FastAPI(openapi_url=None)
    agent = ReviewAgent(skill)

    async def read(request: Request) -> tuple[Any, str, dict[str, Any]]:
        try:
            body = await request.json()
            return body["id"], str(body["method"]), dict(body.get("params") or {})
        except (ValueError, KeyError, TypeError) as exc:
            raise RpcError(-32600, "Invalid request") from exc

    def reply(message_id: object, **outcome: object) -> JSONResponse:
        return JSONResponse({"jsonrpc": "2.0", "id": message_id, **outcome})

    @app.get("/.well-known/agent-card.json")
    async def card() -> dict[str, Any]:
        return CARD

    @app.post("/a2a")
    async def a2a(request: Request) -> JSONResponse:
        message_id = None
        try:
            message_id, method, params = await read(request)
            if request.headers.get("a2a-version") != VERSION:
                raise RpcError(-32009, f"Send A2A-Version: {VERSION}")
            return reply(message_id, result=await agent.handle(method, params))
        except RpcError as exc:
            return reply(message_id, error={"code": exc.code, "message": str(exc)})

    @app.post("/mcp")
    async def mcp(request: Request) -> JSONResponse:
        message_id = None
        try:
            message_id, method, params = await read(request)
            if method != "tools/call":
                raise RpcError(-32601, f"Method not found: {method}")
            return reply(message_id, result=await asyncio.to_thread(call_tool, skill, params))
        except RpcError as exc:
            return reply(message_id, error={"code": exc.code, "message": str(exc)})

    return app
