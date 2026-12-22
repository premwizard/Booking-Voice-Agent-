"""A stand-in for the hosted model: an OpenAI-compatible server that follows a script.

It lets the tests run the whole agent, voice included, offline and with no quota.
"""

import json

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


def tool(name: str, /, **args) -> dict:
    return {"tool": name, "args": args}


class FakeLLM:
    """`script` is a list of replies: a string to say, or tool(...) to call."""

    def __init__(self, script: list, fail_models: dict[str, int] | None = None,
                 retry_after: float = 30):
        self.script, self.fail = list(script), fail_models or {}
        self.retry_after = str(retry_after)
        self.requests: list[dict] = []
        self.app = FastAPI()
        self.app.post("/v1/chat/completions")(self.complete)

    async def complete(self, request: Request):
        body = await request.json()
        self.requests.append(body)
        if status := self.fail.get(body["model"]):
            return JSONResponse({"error": {"message": "nope"}}, status, {"retry-after": self.retry_after})
        step = self.script.pop(0) if self.script else "Anything else?"
        if isinstance(step, dict):
            message = {"role": "assistant", "content": None, "tool_calls": [
                {"index": 0, "id": f"call_{len(self.requests)}", "type": "function",
                 "function": {"name": step["tool"], "arguments": json.dumps(step["args"])}}]}
            finish = "tool_calls"
        else:
            message, finish = {"role": "assistant", "content": step}, "stop"
        base = {"id": "x", "created": 0, "model": body["model"]}
        return {**base, "object": "chat.completion",
                "choices": [{"index": 0, "message": message, "finish_reason": finish}]}


async def serve(app, port: int = 0):
    """Start an app on a free port. Returns (server, task, port)."""
    import asyncio

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
        if task.done():
            task.result()
    return server, task, server.servers[0].sockets[0].getsockname()[1]
