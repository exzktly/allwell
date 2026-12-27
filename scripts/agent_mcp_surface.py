#!/usr/bin/env python3
"""Dump, compare and measure everything an agent's client receives from All-Well's MCP server.

    PYTHONPATH=. <agent env>/bin/python scripts/agent_mcp_surface.py dump <out.json>
    PYTHONPATH=. <agent env>/bin/python scripts/agent_mcp_surface.py compare <a.json> <b.json> [--descriptions-only]
    PYTHONPATH=. <agent env>/bin/python scripts/agent_mcp_surface.py size [--json]

The agent environment is the one made from ``requirements-agent.txt``. No worker is started: the server is built
without one and asked over an in-memory client, so what is written is what a client is sent, in the order it is sent.

``dump`` writes one canonical JSON file (sorted keys, two-space indent, UTF-8, a final newline): every tool of the
server, its instructions, resources, resource templates and prompts (with their text), and the tools and instructions
of the server offered before All-Well can run. ``compare`` prints what differs between two such files and exits 1, or
exits 0 when nothing does; with ``--descriptions-only`` every description, title and ``INSTRUCTIONS`` is left out of
both first, so it exits 0 when nothing but that text changed. ``size`` counts the characters of the tool surface,
which a model is sent at the start of every session.

The repository whose server is read is the one on ``PYTHONPATH``, not the one this file lies in, so the script of one
checkout can dump another.
"""

from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import sys
from pathlib import Path

#: Keys of a tool as a client is sent them, and what a dump calls them.
_RENAMED = {"inputSchema": "parameters", "outputSchema": "output_schema", "_meta": "meta"}
#: What a schema keeps as data: a "title" or "description" in there is a value an argument takes, not text about one.
_DATA = frozenset({"default", "enum", "const", "examples"})
_TEXT = frozenset({"description", "title"})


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

    out: dict = {}
    full = server.build_server(None, None, Hello(app_version="0", methods=tuple(METHODS)))
    async with Client(full) as client:
        out["tools"] = [tool(t) for t in await every(client.list_tools, "tools")]
        out["INSTRUCTIONS"] = client.instructions
        out["resources"] = [plain(r) for r in await every(client.list_resources, "resources")]
        out["resource_templates"] = [plain(r) for r in await every(client.list_resource_templates, "resource_templates")]
        out["prompts"] = []
        for prompt in await every(client.list_prompts, "prompts"):
            # Each argument stands for itself, so the dump holds the words around what a person fills in.
            got = await client.get_prompt(prompt.name, {a.name: f"<{a.name}>" for a in prompt.arguments or []})
            out["prompts"].append({**plain(prompt), "messages": [plain(m) for m in got.messages]})
    install = server.build_install_server(None, "", (), None)
    async with Client(install) as client:
        out["install_tools"] = [tool(t) for t in await every(client.list_tools, "tools")]
        out["INSTALL_INSTRUCTIONS"] = client.instructions
    return out


def as_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _keywords(node: dict, names: bool):
    """Each entry of a schema object as ``(key, value, is_a_keyword, value_holds_names)``.

    Under ``properties`` and ``$defs`` the keys are names somebody chose, so an argument called "default" or "title" is
    read as a schema like any other.
    """
    for key, value in node.items():
        yield key, value, not names, not names and key in ("properties", "$defs")


def without_text(surface: dict) -> dict:
    """*surface* with nothing that only describes: every description and title, and ``INSTRUCTIONS``."""
    def strip(node, names=False):
        if isinstance(node, list):
            return [strip(item) for item in node]
        if not isinstance(node, dict):
            return node
        out = {}
        for key, value, keyword, holds_names in _keywords(node, names):
            if keyword and key in _TEXT and (value is None or isinstance(value, str)):
                continue
            out[key] = value if keyword and key in _DATA else strip(value, holds_names)
        return out

    return {key: strip(value) for key, value in surface.items() if key != "INSTRUCTIONS"}


def _named(value) -> dict | None:
    """A list's entries by their name, or None for what is not such a list."""
    if not isinstance(value, list) or not all(isinstance(item, dict) and "name" in item for item in value):
        return None
    return {item["name"]: item for item in value}


def _diff(label: str, a, b) -> str:
    def lines(value) -> list[str]:
        return [] if value is None else as_text(value).splitlines()

    body = "\n".join(difflib.unified_diff(lines(a), lines(b), "a", "b", lineterm=""))
    return f"== {label} differs\n{body}"


def differences(a: dict, b: dict) -> list[str]:
    """One report for each entry that differs: a tool, a resource, a prompt, an order, or another top-level key."""
    found = []
    for key in sorted(a.keys() | b.keys()):
        old, new = a.get(key), b.get(key)
        if old == new:
            continue
        old_named, new_named = _named(old), _named(new)
        if old_named is None or new_named is None:
            found.append(_diff(key, old, new))
            continue
        each = [_diff(f"{key}: {name}", old_named.get(name), new_named.get(name))
                for name in dict.fromkeys([*old_named, *new_named]) if old_named.get(name) != new_named.get(name)]
        order_a, order_b = [item["name"] for item in old], [item["name"] for item in new]
        if order_a != order_b:
            each.append(_diff(f"{key}: the order", order_a, order_b))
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
    comparing = commands.add_parser("compare", help="say what differs between two dumps; exit 1 if anything does")
    comparing.add_argument("a", type=Path)
    comparing.add_argument("b", type=Path)
    comparing.add_argument("--descriptions-only", action="store_true",
                           help="leave out descriptions, titles and INSTRUCTIONS, so that only other changes count")
    commands.add_parser("size", help="count the characters of the tool surface").add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "dump":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes(as_text(collect()).encode("utf-8"))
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
