#!/usr/bin/env python3
"""Dump, compare and measure everything an agent's client receives from All-Well's MCP server.

    PYTHONPATH=. <agent env>/bin/python scripts/agent_mcp_surface.py dump <out.json>
    PYTHONPATH=. <agent env>/bin/python scripts/agent_mcp_surface.py snapshot <out.json>
    PYTHONPATH=. <agent env>/bin/python scripts/agent_mcp_surface.py compare <a.json> <b.json> [--descriptions-only]
    PYTHONPATH=. <agent env>/bin/python scripts/agent_mcp_surface.py size [--json]

The agent environment is the one made from ``requirements-agent.txt``. No worker is started: the server is built
without one and asked over an in-memory client, so what is written is what a client is sent, in the order it is sent.

``dump`` writes one JSON file (two-space indent, UTF-8, a final newline), with every object's keys in the order a
client receives them, since a client reads a tool's arguments in that order: for the server and for the one offered
before All-Well can run, its name, version, capabilities and protocol version, its tools, instructions, resources,
resource templates, prompts (with their text) and the text of its resources. The manual is read whole, the list and
every section it names; ``allwell://picture/{name}`` holds only pictures drawn in a session and is listed, not read.
Two dumps of one tree are the same bytes.

``snapshot`` writes the structure of a dump with no wording in it: no description, title, examples or instructions, no
resource text and no text of a prompt's messages. A model the tools define under ``$defs`` is written once, in a top-level
``$defs`` list, and each schema names the ones it defines. ``tests/fixtures/agent_mcp_surface.json`` is such a file,
and ``tests/test_agent_mcp_server.py`` holds the server to it, so a change of a tool, an argument or a prompt is a
diff in the pull request that makes it.

``compare`` prints what differs between two such files and exits 1, or exits 0 when nothing does. Values are held to
their JSON text, so ``false`` and ``0``, or ``20`` and ``20.0``, differ, and so does a change of order. With
``--descriptions-only`` every description, title and ``INSTRUCTIONS`` is left out of both first, so it exits 0 when
nothing but that text changed. ``meta``, the text of prompts and resources and ``INSTALL_INSTRUCTIONS`` are not left
out. ``size`` counts the characters of the tool surface, which a model is sent at the start of every session.

The repository whose server is read is the one on ``PYTHONPATH``, not the one this file lies in, so the script of one
checkout can dump another.
"""

from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import re
import sys
from pathlib import Path

#: Keys of a tool as a client is sent them, and what a dump calls them.
_RENAMED = {"inputSchema": "parameters", "outputSchema": "output_schema", "_meta": "meta"}
#: What holds data: a "title" or "description" in there is a value (one an argument takes, or one a client's program
#: reads from ``meta``), not text about something.
_DATA = frozenset({"default", "enum", "const", "examples", "meta", "_meta"})
_TEXT = frozenset({"description", "title"})
#: An entry one dump has and the other has not.
_ABSENT = object()


def collect() -> dict:
    """Everything a client receives, as ``dump`` writes it."""
    return asyncio.run(_collect())


async def _collect() -> dict:
    # Here, so that ``compare`` needs neither ``mcp`` nor the server.
    from mcp import Client

    from agent.mcp_server import server
    from agent.mcp_server.supervisor import Hello
    from agent.protocol import METHODS

    def plain(model) -> dict:
        return model.model_dump(mode="json", by_alias=True, exclude_none=True)

    async def every(listing, field: str) -> list:
        found, cursor = [], None
        while True:
            page = await (listing(cursor=cursor) if cursor else listing())
            found += getattr(page, field)
            cursor = page.next_cursor
            if not cursor:
                return found

    def tool(model) -> dict:
        sent = {_RENAMED.get(key, key): value for key, value in plain(model).items()}
        return {"title": None, "meta": None, **sent}

    async def offered(built, prefix: str, instructions: str) -> dict:
        async with Client(built) as client:
            found: dict = {
                f"{prefix}server_info": plain(client.server_info),
                f"{prefix}capabilities": plain(client.server_capabilities),
                f"{prefix}protocol_version": client.protocol_version,
                f"{prefix}tools": [tool(t) for t in await every(client.list_tools, "tools")],
                instructions: client.instructions,
            }
            resources = await every(client.list_resources, "resources")
            found[f"{prefix}resources"] = [plain(r) for r in resources]
            found[f"{prefix}resource_templates"] = [
                plain(r) for r in await every(client.list_resource_templates, "resource_templates")]
            contents, to_read = [], [str(r.uri) for r in resources]
            for uri in to_read:
                read = [plain(c) for c in (await client.read_resource(uri)).contents]
                contents += read
                # The manual's list names its sections, which only the template offers.
                if uri == "allwell://manual":
                    to_read += re.findall(r"allwell://manual/[a-z0-9-]+", read[0]["text"])
            found[f"{prefix}resource_contents"] = contents
            prompts = found[f"{prefix}prompts"] = []
            for prompt in await every(client.list_prompts, "prompts"):
                # Each argument stands for itself, so the dump holds the words around what a person fills in.
                got = await client.get_prompt(prompt.name, {a.name: f"<{a.name}>" for a in prompt.arguments or []})
                prompts.append({**plain(prompt), "messages": [plain(m) for m in got.messages]})
        return found

    full = server.build_server(None, None, Hello(app_version="0", methods=tuple(METHODS)))
    out = await offered(full, "", "INSTRUCTIONS")
    out |= await offered(server.build_install_server(None, "", (), None), "install_", "INSTALL_INSTRUCTIONS")
    return out


def as_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def _keywords(node: dict, names: bool):
    """Each entry of a schema object as ``(key, value, is_a_keyword, value_holds_names)``.

    Under ``properties`` and ``$defs`` the keys are names somebody chose, so an argument called "default" or "title" is
    read as a schema like any other.
    """
    for key, value in node.items():
        yield key, value, not names, not names and key in ("properties", "$defs")


def without_text(surface: dict, also: frozenset = frozenset()) -> dict:
    """*surface* with nothing that only describes: every description and title, and ``INSTRUCTIONS``.

    *also* names further keywords of a schema to leave out, whatever they hold.
    """
    def strip(node, names=False):
        if isinstance(node, list):
            return [strip(item) for item in node]
        if not isinstance(node, dict):
            return node
        out = {}
        for key, value, keyword, holds_names in _keywords(node, names):
            if keyword and (key in also or key in _TEXT and (value is None or isinstance(value, str))):
                continue
            out[key] = value if keyword and key in _DATA else strip(value, holds_names)
        return out

    return {key: strip(value) for key, value in surface.items() if key != "INSTRUCTIONS"}


def snapshot(surface: dict) -> dict:
    """The structure of a dump, as ``tests/fixtures/agent_mcp_surface.json`` commits it: what a client is sent, with no
    wording, examples among it.

    A model is written once, since most are repeated by several tools. Where tools define different models under one
    name, the name goes to the one most of them use (a tie to the first by its JSON text) and the others are listed as
    ``name (2)`` and on, so that a change in one tool's model is a change of that tool and not of the rest.
    """
    out = without_text(surface, also=frozenset({"examples"}))
    for key in ("resource_contents", "install_resource_contents", "INSTALL_INSTRUCTIONS"):
        del out[key]
    schemas = ("parameters", "output_schema")
    uses: dict = {}   # name -> {a model's JSON text: how many tools define it so}
    for tool in [*out["tools"], *out["install_tools"]]:
        for name, text in {(name, json.dumps(model))
                           for key in schemas for name, model in tool.get(key, {}).get("$defs", {}).items()}:
            used = uses.setdefault(name, {})
            used[text] = used.get(text, 0) + 1
    listed, models = {}, {}
    for name, used in uses.items():
        for number, text in enumerate(sorted(used, key=lambda text: (-used[text], text)), 1):
            key = name if number == 1 else f"{name} ({number})"
            listed[name, text] = key
            models[key] = json.loads(text)

    def named(schema: dict) -> dict:
        if "$defs" not in schema:
            return schema
        return {**schema, "$defs": [listed[name, json.dumps(model)] for name, model in schema["$defs"].items()]}

    def wordless(message: dict) -> dict:
        return {**message, "content": {k: v for k, v in message["content"].items() if k != "text"}}

    for prefix in ("", "install_"):
        out[f"{prefix}tools"] = [{key: named(value) if key in schemas else value for key, value in tool.items()}
                                 for tool in out[f"{prefix}tools"]]
        out[f"{prefix}prompts"] = [{**prompt, "messages": [wordless(m) for m in prompt["messages"]]}
                                   for prompt in out[f"{prefix}prompts"]]
    out["$defs"] = [{"name": name, "model": models[name]} for name in sorted(models)]
    return out


def _keyed(value) -> dict | None:
    """A list's entries by what tells them apart, or None for what is not such a list, or where two share it."""
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        return None
    # Resources are told apart by their address: two may have one name.
    for field in ("uri", "uriTemplate", "name"):
        if all(field in item for item in value):
            keyed = {item[field]: item for item in value}
            return keyed if len(keyed) == len(value) else None
    return None


def _diff(label: str, a, b) -> str:
    def lines(value) -> list[str]:
        return [] if value is _ABSENT else as_text(value).splitlines()

    body = "\n".join(difflib.unified_diff(lines(a), lines(b), "a", "b", lineterm=""))
    return f"== {label} differs\n{body}"


def _same(a, b) -> bool:
    """Whether a client is sent the same: Python's ``==`` takes false for 0, 20 for 20.0 and no notice of order."""
    if a is _ABSENT or b is _ABSENT:
        return a is b
    return json.dumps(a) == json.dumps(b)


def differences(a: dict, b: dict) -> list[str]:
    """One report for each entry that differs: a tool, a resource, a prompt, an order, or another top-level key."""
    found = []
    for key in dict.fromkeys([*a, *b]):
        old, new = a.get(key, _ABSENT), b.get(key, _ABSENT)
        if _same(old, new):
            continue
        old_keyed, new_keyed = _keyed(old), _keyed(new)
        if old_keyed is None or new_keyed is None:
            found.append(_diff(key, old, new))
            continue
        each = []
        for name in dict.fromkeys([*old_keyed, *new_keyed]):
            one, other = old_keyed.get(name, _ABSENT), new_keyed.get(name, _ABSENT)
            if not _same(one, other):
                each.append(_diff(f"{key}: {name}", one, other))
        if list(old_keyed) != list(new_keyed):
            each.append(_diff(f"{key}: the order", list(old_keyed), list(new_keyed)))
        found += each
    return found


def _descriptions(node, names=False):
    """Every description in an input schema."""
    if isinstance(node, list):
        for item in node:
            yield from _descriptions(item)
    elif isinstance(node, dict):
        for key, value, keyword, holds_names in _keywords(node, names):
            if keyword and key == "description" and isinstance(value, str):
                yield value
            elif not (keyword and key in _DATA):
                yield from _descriptions(value, holds_names)


def measure(surface: dict) -> dict:
    """The sizes of a dump's tool surface, in characters."""
    tools = surface["tools"]
    listed = {t["name"]: len(json.dumps({"name": t["name"], "description": t["description"], "inputSchema": t["parameters"]}))
              for t in tools}
    defs = [t["parameters"]["$defs"] for t in tools if "$defs" in t["parameters"]]
    once = {(name, json.dumps(model, sort_keys=True)) for d in defs for name, model in d.items()}
    return {
        "tools": len(tools),
        "read_only_tools": sum(bool(t.get("annotations", {}).get("readOnlyHint")) for t in tools),
        "tools_list": sum(listed.values()),
        "tool_descriptions": sum(len(t["description"]) for t in tools),
        "argument_descriptions": sum(len(text) for t in tools for text in _descriptions(t["parameters"])),
        "defs": sum(len(json.dumps(d)) for d in defs),
        "defs_each_model_once": sum(len(model) for _, model in once),
        "instructions": len(surface["INSTRUCTIONS"]),
        "largest_tools": [[name, size] for name, size in sorted(listed.items(), key=lambda item: (-item[1], item[0]))[:10]],
    }


def _size_report(sizes: dict) -> str:
    lines = [f"tools: {sizes['tools']}, of which read-only: {sizes['read_only_tools']}"]
    for key, label in (("tools_list", "tools/list"), ("tool_descriptions", "tool descriptions"),
                       ("argument_descriptions", "argument descriptions"), ("defs", "$defs"),
                       ("defs_each_model_once", "$defs, each model once"), ("instructions", "INSTRUCTIONS")):
        lines.append(f"{label}: {sizes[key]:,} characters")
    lines.append("largest tools:")
    lines += [f"  {size:>7,}  {name}" for name, size in sizes["largest_tools"]]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("dump", help="write what a client receives to one JSON file").add_argument("out", type=Path)
    commands.add_parser("snapshot", help="write the structure a client is sent, without wording").add_argument("out", type=Path)
    comparing = commands.add_parser("compare", help="say what differs between two dumps; exit 1 if anything does")
    comparing.add_argument("a", type=Path)
    comparing.add_argument("b", type=Path)
    comparing.add_argument("--descriptions-only", action="store_true",
                           help="leave out descriptions, titles and INSTRUCTIONS, so that only other changes count; meta, "
                                "prompt and resource text and INSTALL_INSTRUCTIONS are still compared")
    commands.add_parser("size", help="count the characters of the tool surface").add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.command in ("dump", "snapshot"):
        sent = collect()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(as_text(snapshot(sent) if args.command == "snapshot" else sent).encode("utf-8"))
        return 0
    if args.command == "size":
        sizes = measure(collect())
        print(json.dumps(sizes, indent=2) if args.json else _size_report(sizes))
        return 0
    a, b = (json.loads(path.read_text(encoding="utf-8")) for path in (args.a, args.b))
    if args.descriptions_only:
        a, b = without_text(a), without_text(b)
    found = differences(a, b)
    print("\n\n".join(found) if found else "compare: nothing differs")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
