"""The tools, resources and prompts an agent sees. The only module of the server that imports ``mcp``.

Each tool is one method of ``agent.protocol.METHODS`` and is offered only when the worker's hello lists it. Arguments
are declared here, because their descriptions are what a model reads, and ``tests/test_agent_mcp_server.py`` holds their
names and defaults to the protocol's dataclasses.

Answers are carried through as the worker gave them. ``Answer`` and ``PictureAnswer`` name only what this server itself
relies on and allow the rest, so a field a worker adds reaches the model without a change here.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceNotFoundError, ToolError
from mcp.server.mcpserver.tools import Tool
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from agent.mcp_server import manual
from agent.mcp_server.paths import Allowed
from agent.mcp_server.supervisor import Hello, Supervisor
from agent.protocol import METHODS, PlotKind, Refused, ReplicateUnit, Statistic

INSTRUCTIONS = """\
All-Well quantifies fluorescence microscopy of multi-well plates. A dataset is one folder: the plate's raw images and the
per-cell measurements All-Well made from them. These tools read an analysed dataset and change none of its files.

Call open_dataset first. It answers with the wells, channels, timepoints and groups that exist, and only those names work
elsewhere. One dataset is open at a time. A plate map file can be read before any dataset is open.

Every answer states what was actually done: the wells, the replicate unit, n, the gates and cutoffs in force. Report those
beside any value or p-value. A null value was not measured or cannot be computed; it is not zero. Before drawing a
conclusion from a plate, check whether every well was measured. If an answer carries server_notices, All-Well was
restarted or the open dataset changed: read them before you use the rest."""


class Group(BaseModel):
    """Wells drawn or tested together under one name."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="The name shown on the figure and in the answer. Each group needs its own.")
    wells: list[str] = Field(description='Well ids as open_dataset lists them, for example ["A01", "A02"].')


class Answer(BaseModel):
    """The worker's answer, whatever it holds, and what this server has to add."""

    model_config = ConfigDict(extra="allow")

    server_notices: list[str] = Field(
        default=[], description="Present when something changed since the last call, such as All-Well being restarted.")


class PictureAnswer(Answer):
    """What the picture shows, read back from All-Well after it was drawn."""

    drawn: dict[str, Any] = Field(description="What is in the picture: names, settings in force, values and n.")


Folder = Annotated[str, Field(description="The absolute path of the folder.")]
Channel = Annotated[str, Field(description="A fluorescence channel, as open_dataset lists it.")]
Hours = Annotated[float, Field(description="A timepoint in hours, as open_dataset lists it.")]

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def explain(exc: Exception) -> str:
    """The message for the model, with what is available unless the message already lists it."""
    available = exc.available if isinstance(exc, Refused) else None
    if not available or "Available:" in str(exc):
        return str(exc)
    return f"{exc} Available: {', '.join(map(str, available))}."


def build_tools(worker: Supervisor, allowed: Allowed) -> dict[str, Tool]:
    """Every tool, by the method it calls."""

    async def ask(method: str, **params) -> dict:
        try:
            if "path" in params:
                params["path"] = allowed.check(params["path"])
        except Refused as exc:
            raise ToolError(explain(exc)) from exc
        answer = await worker.call(method, params)
        if answer.error is not None:
            raise ToolError(" ".join([*answer.notices, explain(answer.error)])) from answer.error
        return {**answer.result, "server_notices": answer.notices} if answer.notices else answer.result

    def said(result: dict, *pictures: ImageContent) -> CallToolResult:
        # As text too: not every client shows its model the structured half.
        text = TextContent(type="text", text=json.dumps(result, ensure_ascii=False))
        return CallToolResult(content=[text, *pictures], structured_content=result)

    async def picture(method: str, **params) -> CallToolResult:
        result = dict(await ask(method, **params))
        png = result.pop("png", None)
        if not isinstance(png, str) or not isinstance(result.get("drawn"), dict):
            raise ToolError(f"All-Well's answer to {method} is missing its picture or what the picture shows, so neither "
                            "is given. This is a defect in All-Well, not in the request.")
        return said(result, ImageContent(type="image", data=png, mime_type="image/png"))

    tools: dict[str, Tool] = {}

    def tool(fn: Callable) -> Callable:
        made = Tool.from_function(fn, description=inspect.getdoc(fn), annotations=READ_ONLY)

        # The SDK drops an argument it does not know, and the call then succeeds with the default: a plausible picture
        # of something that was not asked for.
        class Strict(made.fn_metadata.arg_model):
            model_config = ConfigDict(extra="forbid")

        made.fn_metadata.arg_model = Strict
        made.parameters["additionalProperties"] = False
        tools[made.name] = made
        return fn

    @tool
    async def open_dataset(path: Folder) -> Annotated[CallToolResult, Answer]:
        """Open an analysed All-Well dataset so that the other tools can read it. Call this first.

        A dataset is one folder holding a plate's images and All-Well's measurements of them. The answer lists its wells,
        channels, metrics, timepoints in hours, saved groups and sample variables, and the gates and cutoffs in force.
        Other tools accept only names from these lists, spelled as they are here. It also says which replicate unit the
        dataset uses and whether the plate was recorded as completely measured. Opening another dataset replaces this
        one. Loading a large plate can take minutes. None of the dataset's files is changed; All-Well may add a cache
        folder of its own, .aw_parquet, so that the next load is quicker.
        """
        return said(await ask("open_dataset", path=path))

    @tool
    async def describe_dataset() -> Annotated[CallToolResult, Answer]:
        """List again what the open dataset contains: the same answer open_dataset gave.

        Use it to look up a well, channel, timepoint or group name. Needs an open dataset.
        """
        return said(await ask("describe_dataset"))

    @tool
    async def validate_dataset(path: Folder) -> Annotated[CallToolResult, Answer]:
        """Check whether a dataset folder was measured completely, and list what is missing or wrong.

        The verdict is "complete" only if every field that should have been measured was. A run can finish without an
        error having measured only part of a plate, or none of it, so check this before trusting a comparison between
        wells. Does not need the dataset to be open, and does not open it.
        """
        return said(await ask("validate_dataset", path=path))

    @tool
    async def run_errors(
        path: Folder,
        limit: Annotated[int, Field(description="The most error records to return.")] = 20,
    ) -> Annotated[CallToolResult, Answer]:
        """List the errors All-Well recorded while it measured a dataset: well, field, exception and traceback.

        Use it when wells or fields are missing from the results, to say why. Errors that still stand come before those
        a later run resolved. Does not need the dataset to be open.
        """
        return said(await ask("run_errors", path=path, limit=limit))

    @tool
    async def inspect_input(path: Folder) -> Annotated[CallToolResult, Answer]:
        """Look at a folder of raw images that has not been analysed: how it is laid out and how its files are named.

        For raw images only. For a folder All-Well has already measured, use open_dataset.
        """
        return said(await ask("inspect_input", path=path))

    @tool
    async def draw_plot(
        kind: Annotated[PlotKind, Field(description="Which figure to draw.")],
        channel: Annotated[str, Field(description="The channel to plot, as open_dataset lists it. For Scatter Plot, "
                                                  "the x axis.")],
        groups: Annotated[list[Group], Field(description="Wells to draw together, each group under one name. Leave "
                                                         "empty to use the dataset's own.")] = [],
        timepoints_h: Annotated[list[float], Field(description="Timepoints in hours, as open_dataset lists them. "
                                                               "Empty means every timepoint, for the figures that draw "
                                                               "several.")] = [],
        replicate_unit: Annotated[ReplicateUnit | None, Field(
            description="What counts as one replicate for the spread and n: a well, or a field of view. Fields of one "
                        "well are not independent samples. Leave out to keep the dataset's own setting.")] = None,
        channel_y: Annotated[str | None, Field(description="Scatter Plot only: the channel on the y axis.")] = None,
        variable: Annotated[str | None, Field(description="Response Curves only: the sample variable on the x axis, "
                                                          "such as a dose, as open_dataset lists it.")] = None,
        dpi: Annotated[int, Field(description="Resolution of the picture. 80 is enough to read it.")] = 80,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Draw one figure from the open dataset, as All-Well draws it, and return the picture with its numbers.

        "drawn" states what is in the picture, read back after drawing: the groups with their wells, the timepoints, the
        replicate unit, the gates and cutoffs, and the values with their spread and n. Take numbers from "drawn", never
        by eye from the picture. A setting the figure does not use is refused, not ignored. Needs an open dataset.
        """
        return await picture("draw_plot", kind=kind, channel=channel, groups=[g.model_dump() for g in groups],
                             timepoints_h=timepoints_h, replicate_unit=replicate_unit, channel_y=channel_y,
                             variable=variable, dpi=dpi)

    @tool
    async def compare_groups(
        groups: Annotated[list[Group], Field(description="The groups to compare, two or more, each with its wells.")],
        channel: Channel,
        timepoint_h: Hours,
        test: Annotated[str, Field(description='The test by its name in All-Well, for example "t-test (Welch, unequal '
                                               'var)" or "Mann-Whitney U". An unknown name is refused with the list.')],
        replicate_unit: Annotated[ReplicateUnit, Field(
            description="What counts as one sample. Use \"well\" unless the person asks otherwise: fields of one well "
                        "are not independent, and counting them as samples makes p-values far too small.")],
        statistic: Annotated[Statistic, Field(description="How a replicate's cells become one value: their mean, their "
                                                          "median, or the fraction above the channel's cutoff.")] = "mean",
    ) -> Annotated[CallToolResult, Answer]:
        """Test whether groups of wells differ in one channel at one timepoint.

        The answer gives p-values, whether they were adjusted for multiple comparisons, the effect size, and each group's
        replicate values and n. Report n and the replicate unit beside every p-value. Too few replicates is refused, with
        n per group. Needs an open dataset.
        """
        return said(await ask("compare_groups", groups=[g.model_dump() for g in groups], channel=channel,
                              timepoint_h=timepoint_h, test=test, replicate_unit=replicate_unit, statistic=statistic))

    @tool
    async def field_image(
        well: Annotated[str, Field(description="A well id, as open_dataset lists it.")],
        fov: Annotated[str, Field(description="The field of view within the well, as open_dataset lists it.")],
        timepoint_h: Hours,
        channel: Channel,
        outlines: Annotated[bool, Field(description="Draw the outline of each cell that was measured.")] = True,
        max_px: Annotated[int, Field(description="The longest side of the picture, in pixels.")] = 800,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Show one microscope field in one channel, with the outlines of the cells All-Well measured.

        Use it to see whether cells were found correctly, or what an unusual value looks like. "drawn" states the source
        file, the brightness window, the scale and the cell counts. The brightness is set for display, so compare
        intensities with draw_plot or compare_groups, not by eye. Needs an open dataset.
        """
        return await picture("field_image", well=well, fov=fov, timepoint_h=timepoint_h, channel=channel,
                             outlines=outlines, max_px=max_px)

    @tool
    async def read_plate_map(
        path: Annotated[str, Field(description="The absolute path of the plate map file: an Excel workbook (.xlsx), or "
                                               "comma-, tab- or semicolon-delimited text.")],
        sheet: Annotated[str | None, Field(description="Read only this sheet of a workbook, which may be a hidden one. "
                                                       "Leave out to read every visible sheet.")] = None,
        leave_out: Annotated[list[str], Field(description="Variables to ignore, by the names an earlier answer gave: those "
                                                          "that only label the wells, such as a replicate number or a "
                                                          "sample name, and would put every well in a group of its "
                                                          "own.")] = [],
        decimal_mark: Annotated[Literal[".", ","] | None, Field(
            description="What the person said a comma in a number such as 1,000 is: \",\" for the decimal mark, \".\" for "
                        "a separator of thousands. Only when an earlier call asked for it.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Read a plate map file: what each well was given, and the replicate groups that would follow. Saves nothing.

        Works before a dataset is open. With one open, the answer also lists the wells only the map or only the dataset
        has. "proposal" holds the variables and groups; "group_sizes" how many wells each group has. Show the person the
        proposal, "notes" and "not_used" before relying on it: every cell that was not understood is listed with the
        reason. A null value was not stated, or could not be read where "wells_left_out_of_groups" says so; it is never
        zero. "likely_controls" is a guess from the names, so ask which group is the control. A refusal names the cells in
        question: ask the person rather than choose.
        """
        return said(await ask("read_plate_map", path=path, sheet=sheet, leave_out=leave_out, decimal_mark=decimal_mark))

    return tools


def check_plate(path: Annotated[str, Field(description="The dataset folder.")]) -> str:
    """Check a measured plate before using it: is it complete, and which wells look wrong?"""
    return (f"Check the plate in {path} before anyone draws a conclusion from it.\n"
            "1. Call validate_dataset. Say whether it is complete, and name every well or field that is missing.\n"
            "2. If anything is missing, call run_errors and give the recorded reason for each. If no reason is recorded, "
            "say so.\n"
            "3. Call open_dataset, then draw_plot with kind \"Heat Map\" for each channel, and name the wells that stand "
            "out from their own replicates, with their values and n.\n"
            "Separate what the tools stated from what you infer. Do not call a well wrong only because it differs.")


def dose_response(path: Annotated[str, Field(description="The dataset folder.")],
                  channel: Annotated[str, Field(description="The channel to plot.")],
                  variable: Annotated[str, Field(description="The sample variable holding the dose.")]) -> str:
    """Draw a dose-response figure and describe it with its numbers."""
    return (f"Make a dose-response figure of {channel} against {variable} for the dataset in {path}.\n"
            "1. Call open_dataset. Check that the channel and the variable exist, and say whether the plate was recorded "
            "as complete.\n"
            f"2. Call draw_plot with kind \"Response Curves\", channel {channel!r} and variable {variable!r}. If there are "
            "several timepoints, ask which one matters unless it is obvious.\n"
            "3. Describe the curve from the values in \"drawn\": the response at the lowest and highest dose, with spread, "
            "n and the replicate unit, and the gates and cutoffs in force. State a half-maximal dose only if the answer "
            "contains one.")


#: Each prompt with the tools its text names. A prompt that sends a model to a tool that is not there is not offered.
PROMPTS: tuple[tuple[Callable[..., str], tuple[str, ...]], ...] = (
    (check_plate, ("validate_dataset", "run_errors", "open_dataset", "draw_plot")),
    (dose_response, ("open_dataset", "draw_plot")),
)


def build_server(worker: Supervisor, allowed: Allowed, hello: Hello) -> MCPServer:
    tools = build_tools(worker, allowed)
    offered = [tools[m] for m in METHODS if m in tools and m in hello.methods]
    server = MCPServer("allwell", title="All-Well", version=hello.app_version, instructions=INSTRUCTIONS, tools=offered)

    for prompt, uses in PROMPTS:
        if set(uses) <= set(hello.methods):
            server.prompt()(prompt)

    parts = manual.sections(manual.MANUAL.read_text(encoding="utf-8")) if manual.MANUAL.is_file() else []
    if parts:
        @server.resource("allwell://manual", mime_type="text/markdown")
        def user_manual() -> str:
            """All-Well's user manual: its sections and the address of each."""
            return manual.contents(parts)

        @server.resource("allwell://manual/{section}", mime_type="text/markdown")
        def user_manual_section(section: str) -> str:
            """One section of All-Well's user manual. allwell://manual lists them."""
            try:
                return manual.section(parts, section)
            except Refused as exc:
                raise ResourceNotFoundError(str(exc)) from exc

    return server
