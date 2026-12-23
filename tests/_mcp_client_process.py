"""An MCP client in a process of its own, driven by a test that cannot import ``mcp`` (``tests/_real_agent.py``).

``python tests/_mcp_client_process.py <settings as JSON>`` in the environment of ``requirements-agent.txt``. The settings
are the server's ``command``, ``args``, ``cwd`` and ``env``, and ``can_ask``: whether this client can put a question to the
person. It connects over the server's real standard input and output, says ``{"ready": {...}}``, and then answers one line
with one line: ``{"tool", "arguments"}`` with what the tool answered. While a tool runs it may write ``{"asks", "form"}``
instead, which is what the person would see, and reads ``{"action", "content"}``, which is what they do.
"""

from __future__ import annotations

import asyncio
import json
import sys

from mcp import Client, StdioServerParameters
from mcp.types import ElicitResult


def _say(**what) -> None:
    sys.stdout.write(json.dumps(what) + "\n")
    sys.stdout.flush()


async def _hear() -> dict | None:
    line = await asyncio.to_thread(sys.stdin.readline)
    return json.loads(line) if line else None


async def _the_person(_context, params) -> ElicitResult:
    _say(asks=params.message, form=params.requested_schema)
    answer = await _hear()
    return ElicitResult(action=answer["action"], content=answer.get("content"))


async def main(settings: dict) -> None:
    server = StdioServerParameters(command=settings["command"], args=settings["args"], cwd=settings["cwd"],
                                   env=settings["env"])
    options = {"elicitation_callback": _the_person} if settings["can_ask"] else {}
    async with Client(server, **options) as client:
        tools = (await client.list_tools()).tools
        _say(ready={"tools": [t.name for t in tools], "instructions": client.instructions})
        while (asked := await _hear()) is not None:
            got = await client.call_tool(asked["tool"], asked["arguments"])
            _say(is_error=bool(got.is_error), data=got.structured_content,
                 text="".join(getattr(block, "text", "") for block in got.content),
                 pictures=[block.data for block in got.content if block.type == "image"])


if __name__ == "__main__":
    asyncio.run(main(json.loads(sys.argv[1])))
