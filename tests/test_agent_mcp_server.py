"""The MCP server as a client meets it: the tools, what they answer, and the process over real standard input and output.

Needs ``mcp``, which cannot be installed beside All-Well's own packages, so this file skips in the suite's environment
and in CI. Run it from the repository root in an environment made from ``requirements-agent.txt`` plus pytest::

    <agent env>/bin/python -m pytest --noconftest -p no:cacheprovider tests/test_agent_mcp_server.py

``--noconftest`` because the suite's conftest imports the application. The worker is ``tests/_fake_agent_worker.py``.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("mcp", reason="the MCP server's own environment only (requirements-agent.txt)")

from mcp import Client, StdioServerParameters  # noqa: E402

from agent.mcp_server.paths import Allowed  # noqa: E402
from agent.mcp_server.server import build_server, build_tools  # noqa: E402
from agent.mcp_server.supervisor import Hello, Supervisor  # noqa: E402
from agent.protocol import METHODS  # noqa: E402
from tests._agent_processes import gone  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
FAKE = Path(__file__).with_name("_fake_agent_worker.py")
READ_ONLY_METHODS = [m for m in METHODS if m != "shutdown"]
GROUPS = [{"name": "Drug", "wells": ["B02", "B01"]}, {"name": "Ctrl", "wells": ["A01"]}]


def journal(tmp_path) -> list[str]:
    return (tmp_path / "journal").read_text().splitlines()


def asked(tmp_path) -> list[dict]:
    return [json.loads(line) for line in journal(tmp_path) if line.startswith("{")]


def pids(tmp_path) -> list[int]:
    return [int(line.split()[1]) for line in journal(tmp_path) if line.startswith("start ")]


def words(result) -> str:
    return "".join(getattr(block, "text", "") for block in result.content)


def talk(tmp_path, scenario, hello: str = "all", **kwargs) -> None:
    """Run *scenario(client)* against the server in this process, over the fake worker."""
    (tmp_path / "data" / "plate").mkdir(parents=True, exist_ok=True)

    async def body():
        worker = Supervisor([sys.executable, str(FAKE), str(tmp_path / "journal"), hello], tmp_path / "log", **kwargs)
        try:
            server = build_server(worker, Allowed([str(tmp_path / "data")]), await worker.start())
            async with Client(server) as client:
                await scenario(client)
        finally:
            await worker.close()

    asyncio.run(asyncio.wait_for(body(), 60))


# ── the tools ───────────────────────────────────────────────────────────────

def test_one_read_only_tool_per_method_with_the_protocols_own_params():
    """The arguments are written out in ``server.py`` for their descriptions, so this holds them to the dataclasses."""
    tools = build_tools(None, None)
    assert list(tools) == READ_ONLY_METHODS
    for name, tool in tools.items():
        fields = {f.name: f for f in dataclasses.fields(METHODS[name])}
        shown = tool.parameters["properties"]
        assert set(shown) == set(fields), name
        needed = {n for n, f in fields.items()
                  if f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING}
        assert set(tool.parameters.get("required", [])) == needed, name
        for key, f in fields.items():
            assert shown[key].get("description"), f"{name}.{key} has no description"
            if key not in needed:
                default = f.default_factory() if f.default is dataclasses.MISSING else f.default
                assert shown[key]["default"] == default, f"{name}.{key}"
        assert tool.parameters["additionalProperties"] is False
        assert tool.annotations.read_only_hint is True and tool.annotations.destructive_hint is False
        assert "\n " not in tool.description, f"{name}'s description carries its source indentation"
        assert len(tool.description) > 80 and tool.output_schema["type"] == "object"


def test_only_what_the_worker_answers_is_offered(tmp_path):
    async def scenario(client):
        assert [t.name for t in (await client.list_tools()).tools] == ["open_dataset", "describe_dataset"]
        assert (await client.list_prompts()).prompts == []
        assert (await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "gfp"})).is_error

    talk(tmp_path, scenario, hello="few")
    assert [r["method"] for r in asked(tmp_path)] == ["shutdown"]


def test_every_argument_reaches_the_worker(tmp_path):
    """Each set away from its default, so one that is dropped or crossed with another shows."""
    calls = {
        "open_dataset": {"path": str(tmp_path / "data" / "plate")},
        "describe_dataset": {},
        "validate_dataset": {"path": str(tmp_path / "data" / "plate")},
        "run_errors": {"path": str(tmp_path / "data" / "plate"), "limit": 7},
        "inspect_input": {"path": str(tmp_path / "data")},
        "draw_plot": {"kind": "Scatter Plot", "channel": "gfp", "groups": GROUPS, "timepoints_h": [48.0, 6.5],
                      "replicate_unit": "field", "channel_y": "rfp", "variable": "Dose", "dpi": 120},
        "compare_groups": {"groups": GROUPS, "channel": "rfp", "timepoint_h": 6.5, "test": "Mann-Whitney U",
                           "replicate_unit": "field", "statistic": "fraction_on"},
        "field_image": {"well": "B02", "fov": "3", "timepoint_h": 48.0, "channel": "rfp", "outlines": False,
                        "max_px": 333},
        "read_plate_map": {"path": str(tmp_path / "data" / "map.xlsx"), "sheet": "Dose", "leave_out": ["Replicate"],
                           "decimal_mark": ","},
    }
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "map.xlsx").write_bytes(b"PK")
    assert list(calls) == READ_ONLY_METHODS

    async def scenario(client):
        for name, arguments in calls.items():
            result = await client.call_tool(name, arguments)
            assert not result.is_error, words(result)

    talk(tmp_path, scenario)
    assert [(r["method"], r["params"]) for r in asked(tmp_path)][:-1] == list(calls.items())


def test_an_argument_the_tool_does_not_have_is_refused(tmp_path):
    """The SDK alone drops it and answers with the default: here, every timepoint instead of the one asked for."""
    async def scenario(client):
        flat = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "gfp", "timepoint_h": 48})
        assert flat.is_error and "timepoint_h" in words(flat)
        nested = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "gfp",
                                                      "groups": [{"name": "a", "wells": ["A01"], "colour": "red"}]})
        assert nested.is_error and "colour" in words(nested)

    talk(tmp_path, scenario)
    assert [r["method"] for r in asked(tmp_path)] == ["shutdown"]


def test_a_picture_comes_with_its_values(tmp_path):
    async def scenario(client):
        for name, arguments in (("draw_plot", {"kind": "Bar Plots", "channel": "big"}),
                                ("field_image", {"well": "A01", "fov": "1", "timepoint_h": 0, "channel": "gfp"})):
            result = await client.call_tool(name, arguments)
            text, image = result.content
            assert result.structured_content == json.loads(text.text)
            assert result.structured_content["drawn"]["undefined"] is None
            assert result.structured_content["extra"] == ["kept"], "a field this server does not know was dropped"
            assert "png" not in result.structured_content
            assert (image.type, image.mime_type) == ("image", "image/png")
            assert base64.b64decode(image.data).startswith(b"\x89PNG")
            assert len(image.data) == (320_000 if name == "draw_plot" else 16)

    talk(tmp_path, scenario)


def test_an_answer_without_its_picture_is_an_error(tmp_path):
    async def scenario(client):
        result = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "no-picture"})
        assert result.is_error and "draw_plot is missing its picture" in words(result)

    talk(tmp_path, scenario)


def test_a_refusal_reaches_the_model_with_what_is_available(tmp_path):
    async def scenario(client):
        result = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "refuse"})
        assert result.is_error
        assert words(result) == "Error executing tool draw_plot: Unknown channel 'refuse'. Available: gfp, rfp."

    talk(tmp_path, scenario)


@pytest.mark.parametrize("tool", ["open_dataset", "validate_dataset", "run_errors", "inspect_input", "read_plate_map"])
def test_a_folder_that_is_not_allowed_never_reaches_the_worker(tmp_path, tool):
    (tmp_path / "data").mkdir()
    (tmp_path / "secret").mkdir()
    (tmp_path / "data" / "link").symlink_to(tmp_path / "secret")

    async def scenario(client):
        for given in (tmp_path / "secret", tmp_path / "data" / "link"):
            result = await client.call_tool(tool, {"path": str(given)})
            assert result.is_error and f"{given} is outside the folders" in words(result)

    talk(tmp_path, scenario)
    assert [r["method"] for r in asked(tmp_path)] == ["shutdown"]


def test_a_restart_is_said_on_the_answer_and_on_an_error(tmp_path):
    plate = tmp_path / "data" / "plate"

    async def scenario(client):
        await client.call_tool("open_dataset", {"path": str(plate)})
        for after in ("gfp", "refuse"):
            broken = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "die"})
            assert broken.is_error and "stopped (exit code 3)" in words(broken)
            result = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": after})
            assert result.is_error is (after == "refuse")
            assert f"{plate} was reopened after that restart." in words(result)
            if after == "gfp":
                assert len(result.structured_content["server_notices"]) == 2
        plain = await client.call_tool("describe_dataset", {})
        assert "server_notices" not in plain.structured_content

    talk(tmp_path, scenario)


def test_a_client_that_gives_up_does_not_pass_its_answer_on(tmp_path):
    async def scenario(client):
        call = asyncio.create_task(client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "slow"}))
        await asyncio.sleep(0.4)
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        after = await client.call_tool("describe_dataset", {})
        assert after.structured_content == {"open": None, "answered": 2, "undefined": None}

    talk(tmp_path, scenario)
    assert len(pids(tmp_path)) == 1


# ── the manual and the prompts ──────────────────────────────────────────────

def test_the_manual_is_readable_by_section(tmp_path):
    async def scenario(client):
        listing = (await client.read_resource("allwell://manual")).contents[0].text
        assert "- Bar Plots: allwell://manual/bar-plots\n" in listing
        section = (await client.read_resource("allwell://manual/bar-plots")).contents[0].text
        assert section.lstrip("#").startswith(" Bar Plots\n")
        with pytest.raises(Exception, match="no section 'nope'"):
            await client.read_resource("allwell://manual/nope")

    talk(tmp_path, scenario)


def test_the_prompts_name_only_tools_that_are_offered(tmp_path):
    async def scenario(client):
        assert [p.name for p in (await client.list_prompts()).prompts] == ["check_plate", "dose_response"]
        got = await client.get_prompt("dose_response", {"path": "/p", "channel": "gfp", "variable": "Dose"})
        text = got.messages[0].content.text
        assert "channel 'gfp' and variable 'Dose'" in text and "/p" in text

    talk(tmp_path, scenario)

    server = build_server(None, None, Hello("0", tuple(m for m in METHODS if m != "run_errors")))
    assert [p.name for p in asyncio.run(server.list_prompts())] == ["dose_response"]


# ── the process itself ──────────────────────────────────────────────────────

@pytest.fixture
def launch(tmp_path):
    """``python -m agent.mcp_server`` with its real flags. The "app python" is a script that starts the fake, and
    records that it was given ``allwell_agent.py`` to run."""
    (tmp_path / "data" / "plate").mkdir(parents=True)
    python = tmp_path / "app-python"

    def command(hello: str = "all") -> list[str]:
        python.write_text(f'#!/bin/sh\necho "$1" > "{tmp_path}/ran"\n'
                          f'exec "{sys.executable}" "{FAKE}" "{tmp_path}/journal" {hello}\n')
        python.chmod(0o755)
        return [sys.executable, "-m", "agent.mcp_server", "--app-python", str(python),
                "--allow", str(tmp_path / "data"), "--log-dir", str(tmp_path / "logs")]

    return command


def test_a_client_over_real_standard_input_and_output(tmp_path, launch):
    command = launch()

    async def body():
        params = StdioServerParameters(command=command[0], args=command[1:], cwd=str(REPO))
        async with Client(params) as client:
            assert [t.name for t in (await client.list_tools()).tools] == READ_ONLY_METHODS
            opened = await client.call_tool("open_dataset", {"path": str(tmp_path / "data" / "plate")})
            assert opened.structured_content["open"] == str((tmp_path / "data" / "plate").resolve())
            drawn = await client.call_tool("draw_plot", {"kind": "Bar Plots", "channel": "big"})
            assert len(drawn.content[1].data) == 320_000

    asyncio.run(asyncio.wait_for(body(), 60))
    assert (tmp_path / "ran").read_text().strip() == str(REPO / "allwell_agent.py")
    assert "the fake worker's log line" in (tmp_path / "logs" / "worker.log").read_text()
    assert journal(tmp_path)[-1] == "left politely"
    assert gone(pids(tmp_path)[0])


def _mid_request(tmp_path, launch) -> subprocess.Popen:
    """The server, driven by hand, with a request running in the worker that would take a minute."""
    server = subprocess.Popen(launch(), cwd=REPO, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def send(**message) -> None:
        server.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())
        server.stdin.flush()

    send(id=1, method="initialize", params={"protocolVersion": "2025-06-18", "capabilities": {},
                                            "clientInfo": {"name": "t", "version": "0"}})
    assert json.loads(server.stdout.readline())["result"]["serverInfo"]["name"] == "allwell"
    send(method="notifications/initialized")
    send(id=2, method="tools/call", params={"name": "draw_plot", "arguments": {"kind": "Bar Plots", "channel": "hang"}})
    deadline = time.monotonic() + 20
    while not asked(tmp_path) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert asked(tmp_path)[0]["method"] == "draw_plot"
    return server


@pytest.mark.parametrize("how", ["the client closes the pipe", "SIGTERM", "SIGINT"])
def test_ending_the_server_mid_request_leaves_no_worker(tmp_path, launch, how):
    server = _mid_request(tmp_path, launch)
    if how.startswith("SIG"):
        server.send_signal(getattr(signal, how))
        assert server.wait(timeout=5) == -getattr(signal, how)
    else:
        server.stdin.close()
        # A client waits two seconds before it kills the server.
        assert server.wait(timeout=2) == 0
    assert gone(pids(tmp_path)[0], within_s=1)
    rest = [json.loads(line) for line in server.stdout.read().splitlines()]       # raises on anything that is not MCP
    assert all(m["jsonrpc"] == "2.0" for m in rest)


def test_a_server_whose_worker_does_not_start_says_why_and_stops(tmp_path, launch):
    ran = subprocess.run(launch("exit"), cwd=REPO, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    assert ran.returncode == 1 and ran.stdout == ""
    assert "All-Well's MCP server did not start. All-Well did not start: it stopped (exit code 4)." in ran.stderr
    assert "Traceback" not in ran.stderr
