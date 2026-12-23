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
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ResourceNotFoundError, ToolError
from mcp.server.mcpserver.resolve import AcceptedElicitation, Elicit, ElicitationResult, Resolve
from mcp.server.mcpserver.tools import Tool
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from agent.mcp_server import manual
from agent.mcp_server.paths import Allowed
from agent.mcp_server.supervisor import Hello, Supervisor
from agent.protocol import METHODS, PlotKind, Refused, ReplicateUnit, Statistic

INSTRUCTIONS = """\
All-Well quantifies fluorescence microscopy of multi-well plates. A dataset is one folder: the plate's raw images and the
per-cell measurements All-Well made from them. The tools that read a dataset change none of its files. save_groups,
save_plot and remove_saved_plot change what All-Well has saved with the open dataset: its groups and sample variables, and
its list of saved plots. start_conversion writes files, and only after the person has approved it in their own client. No
tool writes over raw image files, and none changes a dataset's gates or cutoffs.

To read a dataset, call open_dataset first. It answers with the wells, channels, timepoints and groups that exist, and only
those names work elsewhere. One dataset is open at a time. A plate map file can be read before any dataset is open.

Every answer states what was actually done: the wells, the replicate unit, n, the gates and cutoffs in force. Report those
beside any value or p-value. A null value was not measured or cannot be computed; it is not zero. Before drawing a
conclusion from a plate, check whether every well was measured. If an answer carries server_notices, All-Well was
restarted or the open dataset changed: read them before you use the rest.

To make a dataset from CZI files, call plan_conversion, put its needs_an_answer questions to the person, then call
start_conversion with the plan_id. It answers at once with a job_id; follow that with job_status."""


class Group(BaseModel):
    """Wells drawn or tested together under one name."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="The name shown on the figure and in the answer. Each group needs its own.")
    wells: list[str] = Field(description='Well ids as open_dataset lists them, for example ["A01", "A02"].')


class RenameGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(description="The group's name now.")
    new_name: str = Field(description="The name it gets.")


class PlateMapValue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    number: float | None
    wells: list[str]


class PlateMapVariable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    kind: Literal["text", "number"]
    unit: str
    values: list[PlateMapValue]


class PlateMapProposal(BaseModel):
    """The "proposal" of read_plate_map's answer, unchanged."""

    model_config = ConfigDict(extra="forbid")

    variables: list[PlateMapVariable]
    groups: list[Group]


class SavedDefinitions(BaseModel):
    """The "before" of an earlier save_groups answer, unchanged."""

    model_config = ConfigDict(extra="forbid")

    dataset: str
    groups: list[dict[str, Any]] | None
    current_group_id: str | None
    variables: dict[str, Any] | None


class ConversionSettings(BaseModel):
    """How the files become a dataset. Leave out what the person has not said: what matters is then asked."""

    model_config = ConfigDict(extra="forbid")

    well_source: Literal["file", "grid"] = Field(
        default="file", description='Where each image\'s well comes from: "file", the names in the files, or "grid", the '
                                    "order the images were taken in, laid over a grid of wells.")
    grid_rows: int | None = Field(default=None, description="Grid only: rows of wells that were imaged.")
    grid_cols: int | None = Field(default=None, description="Grid only: columns of wells that were imaged.")
    origin: str | None = Field(default=None, description='Grid only: the well imaged first, for example "A01".')
    direction: Literal["row", "col"] | None = Field(
        default=None, description="Grid only: whether the scan went along rows or down columns.")
    serpentine: bool | None = Field(default=None, description="Grid only: whether every second line ran backwards.")
    fovs_per_well: int | None = Field(default=None, description="Fields of view per well, when the files do not say.")
    timepoint_stride: int = Field(default=1, description="Keep every n-th timepoint.")
    timepoint_subset: list[str] = Field(
        default=[], description="Timepoints to keep, as plan_conversion lists them. Empty means all.")
    z_import: Literal["kept", "max_projection"] | None = Field(
        default=None, description="For Z stacks: keep every plane, or one image of the brightest value at each pixel.")
    z_plane_stride: int = Field(default=1, description="With kept stacks: keep every n-th plane.")
    z_plane_indices: list[int] = Field(
        default=[], description="With kept stacks: the planes to keep, counted from 0. Empty means all.")
    experiment: str = Field(default="", description="The experiment's name, used in file names. Empty takes the source's.")
    well_subset: list[str] = Field(default=[], description="Wells to convert. Empty means all.")
    workers: int = Field(default=0, description="Processes to use. 0 lets All-Well choose.")
    use_folder: bool | None = Field(
        default=None, description="When the source is one file: convert every CZI file beside it too, as one plate.")


class Approval(BaseModel):
    """What the person fills in when asked."""

    convert: bool = Field(description="Yes, convert these files.")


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

Source = Annotated[str, Field(description="The absolute path of a folder of CZI files, or of one CZI file.")]
Destination = Annotated[str, Field(description="The absolute path of the dataset folder to write. It need not exist. It "
                                               "cannot be a folder that holds the source files.")]
Settings = Annotated[ConversionSettings, Field(description="How to convert. Leave out what the person has not said.")]
JobId = Annotated[str, Field(description="The job_id the tool that started the job answered with.")]

STARTS_WRITING = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False,
                                 open_world_hint=False)
STOPS_WORK = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
#: Changes what the person saved, which can be put back.
CHANGES_SAVED = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False)
ADDS_TO_SAVED = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def explain(exc: Exception) -> str:
    """The message for the model, with what is available unless the message already lists it."""
    available = exc.available if isinstance(exc, Refused) else None
    if not available or "Available:" in str(exc):
        return str(exc)
    return f"{exc} Available: {', '.join(map(str, available))}."


def can_ask(ctx: Context) -> bool:
    """Whether the client can put a question to the person. One that says only "elicitation" means a form."""
    asks = ctx.client_capabilities.elicitation if ctx.client_capabilities else None
    return asks is not None and (asks.form is not None or asks.url is None)


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1000:
            break
        n /= 1000
    else:
        unit = "TB"
    return f"{n:.0f} {unit}" if n >= 10 or unit == "bytes" else f"{n:.1f} {unit}"


def _some(names: list[str], total: int | None = None) -> str:
    total = len(names) if total is None else total
    shown = names[:24]
    return ", ".join(shown) + (f" and {total - len(shown)} more" if total > len(shown) else "")


def approval_question(plan: dict) -> str:
    """What the person reads before a conversion starts, from the plan All-Well made and not from what an agent says.

    The same plan must give the same words: a newer client's answer is matched to its question, and one that had changed
    would be asked again. So it carries nothing that moves by itself, such as the free space. A name can hold a line
    break, and the agent chose the destination's, so none may start a line of its own.
    """
    source, dest, would = plan["source"], plan["destination"], plan["would_write"]
    lines = ["An AI agent asks to convert CZI files into an All-Well dataset.", "",
             f"From: {source['path']} ({source['files']['count']} file(s), {_size(source['bytes'])})",
             f"To: {dest['path']}",
             f"Wells to write ({len(would['wells'])}): {_some(would['wells'])}",
             f"What it makes: {plan['summary']}",
             f"Size: about {_size(would['about_bytes'])}"]
    if not dest["exists"]:
        lines.append("Already there: nothing. The folder will be made.")
    else:
        holds = dest["holds"]
        lines.append(f"Already there: {_some(holds['names'], holds['count']) or 'an empty folder'}")
    if would["keeps_wells"]:
        lines.append(f"Kept as they are: {_some(would['keeps_wells'])}")
    if would["replaces_wells"]:
        lines.append(f"WILL BE WRITTEN OVER: {_some(would['replaces_wells'])}")
    lines += [f"Note: {text}" for text in plan["warnings"]]
    lines += ["", "The CZI files themselves are not changed."]
    return "\n".join("".join(c if c.isprintable() else "?" for c in line) for line in lines)


def build_tools(worker: Supervisor, allowed: Allowed) -> dict[str, Tool]:
    """Every tool, by the method it calls."""

    async def ask(method: str, **params) -> dict:
        try:
            for name in {"path", "source"} & params.keys():
                params[name] = allowed.check(params[name])
            if "destination" in params:
                params["destination"] = allowed.check_new(params["destination"])
                # The images go into this folder of it, which may be there already and be a link.
                allowed.check_new(f"{params['destination']}/in")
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

    def tool(fn: Callable, annotations: ToolAnnotations = READ_ONLY) -> Callable:
        made = Tool.from_function(fn, description=inspect.getdoc(fn), annotations=annotations)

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
        by eye from the picture. A setting the figure does not use is refused, not ignored. "figure_id" is what save_plot
        takes to keep the figure with the dataset. Needs an open dataset.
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
    async def plan_conversion(source: Source, destination: Destination,
                              settings: Settings = ConversionSettings()) -> Annotated[CallToolResult, Answer]:
        """Work out what converting CZI files into an All-Well dataset would do. Writes no dataset.

        The answer lists the wells, fields, channels, timepoints and Z planes found, the settings in force, what is at
        the destination, what would be written and roughly how large, and every warning All-Well shows a person. If
        needs_an_answer is not empty, put each question to the person and call this again with the settings it names; do
        not answer for them, because a wrong answer can put images in the wrong wells. Otherwise plan_id is what
        start_conversion takes. The first look at many files can take minutes.
        """
        return said(await ask("plan_conversion", source=source, destination=destination,
                              settings=settings.model_dump()))

    async def ask_the_person(ctx: Context, source: str, destination: str, plan_id: str,
                             settings: ConversionSettings) -> Elicit[Approval]:
        if not can_ask(ctx):
            raise ToolError(
                "Nothing was started. Converting files needs the person's approval, and this client has no way to ask "
                "them (it does not support MCP elicitation). Use a client that does, or ask the person to convert the "
                "files in All-Well themselves: Datasets, Convert CZI. Telling this tool that they agreed does not help.")
        plan = await ask("start_conversion", source=source, destination=destination, plan_id=plan_id,
                         settings=settings.model_dump(), approved=False)
        return Elicit(approval_question(plan), Approval)

    async def start_conversion(
        source: Source, destination: Destination,
        plan_id: Annotated[str, Field(description="The plan_id of plan_conversion's answer to these same arguments.")],
        settings: Settings = ConversionSettings(), *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Convert CZI files into an All-Well dataset, as plan_conversion planned it. Writes files.

        The person is asked to approve it in their own client, and sees the source, the destination, the wells, the size
        and what is already there. Only that answer counts: telling this tool that they agreed is not approval. It is
        refused if the files, the destination or the settings are no longer what was planned. The conversion runs by
        itself and continues if this connection ends: the answer carries a job_id for job_status. CZI files are never
        changed.
        """
        if not (isinstance(approval, AcceptedElicitation) and approval.data.convert):
            raise ToolError("Nothing was started: the person did not approve this conversion. Ask them what they want "
                            "changed before you try again.")
        return said(await ask("start_conversion", source=source, destination=destination, plan_id=plan_id,
                              settings=settings.model_dump(), approved=True))

    # Set as an object: the SDK looks a written annotation up among the module's names, and the function that asks is
    # made here, with the worker it asks about.
    start_conversion.__annotations__["approval"] = Annotated[ElicitationResult[Approval], Resolve(ask_the_person)]
    tool(start_conversion, STARTS_WRITING)

    async def job(job_id: str) -> dict:
        """The job's status, if it writes in a folder this server may use. Another server's jobs are listed with ours."""
        status = await ask("job_status", job_id=job_id)
        try:
            allowed.check_new(status["folder"])
        except Refused as exc:
            raise ToolError(f"Job {job_id} is not one this server may use. {exc}") from exc
        return status

    @tool
    async def job_status(job_id: JobId) -> Annotated[CallToolResult, Answer]:
        """Say how a job is going: its state, how much is done, and the last lines of its log.

        "done" comes with the result, which names the folder to use next and states under "shortfall" anything that is
        missing; tell the person about a shortfall. "failed" comes with the error. "died" means the job's process ended
        without saying how it went. For any of those that did not finish, what_next says how to go on. A long job takes
        minutes to hours, so wait between calls.
        """
        return said(await job(job_id))

    async def stop_job(
        job_id: JobId,
        force: Annotated[bool, Field(description="End the job even if it does not stop when asked. Use only after a "
                                                 "plain stop left it in the state \"stopping\".")] = False,
    ) -> Annotated[CallToolResult, Answer]:
        """Stop a job. It is asked to finish what it is in the middle of, so that what it has made stays usable.

        Answers with its status. "stopping" means it has not stopped yet: look again with job_status. Stop a job only
        when the person wants it stopped.
        """
        await job(job_id)
        return said(await ask("stop_job", job_id=job_id, force=force))

    tool(stop_job, STOPS_WORK)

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

    async def save_groups(
        add: Annotated[list[Group], Field(description="Groups to add. A well is in one group, so none of their wells may be "
                                                      "in another.")] = [],
        replace: Annotated[list[Group], Field(description="Saved groups, by name, that get these wells instead. Name, "
                                                          "color and place in the list stay.")] = [],
        remove: Annotated[list[str], Field(description="Names of saved groups to take away.")] = [],
        rename: Annotated[list[RenameGroup], Field(description="Saved groups to give another name.")] = [],
        remove_variables: Annotated[list[str], Field(description="Names of sample variables to take away, with the value "
                                                                 "each well has.")] = [],
        plate_map: Annotated[PlateMapProposal | None, Field(
            description="The \"proposal\" of read_plate_map's answer, unchanged: its sample variables and groups are "
                        "added.")] = None,
        restore: Annotated[SavedDefinitions | None, Field(
            description="The \"before\" of an earlier answer, unchanged: puts the groups and variables back as they were. "
                        "With nothing else.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Change the groups and sample variables saved with the open dataset. All of a request is saved, or none of it.

        This writes to the dataset, and the person sees the result in All-Well. Do it when they asked for groups; before
        replacing, renaming or removing groups they made, tell them which. "changes" states what is different now, and
        "before" what was there: keep it, since passing it back as restore undoes the change exactly. A map's wells that
        the dataset does not have are left out of its groups and listed in "wells_only_in_map". "still_named_elsewhere"
        lists other saved settings that use a name no group has any more. Results, gates and cutoffs are not touched.
        """
        return said(await ask("save_groups", add=[g.model_dump() for g in add], replace=[g.model_dump() for g in replace],
                              remove=remove, rename=[r.model_dump() for r in rename], remove_variables=remove_variables,
                              plate_map=plate_map.model_dump() if plate_map else None,
                              restore=restore.model_dump() if restore else None))

    tool(save_groups, CHANGES_SAVED)

    async def save_plot(
        figure_id: Annotated[str, Field(description="The figure_id of the answer that drew the figure. The last few are "
                                                    "kept while the dataset stays open.")],
        title: Annotated[str, Field(description="The title the person will see. Say what the figure shows: the channel, the "
                                                "measure and what is compared.")],
    ) -> Annotated[CallToolResult, Answer]:
        """Add a figure you drew to the open dataset's Saved Plots, where the person and All-Well's reports find it.

        This writes to the dataset and replaces nothing. "description" is what All-Well writes under the figure, made from
        what is in it. "saved_as" is "plot" when All-Well redraws the same figure from its settings, which was checked, and
        "picture" when it cannot: then the picture is kept as drawn, and "saved_as_picture_because" gives the reason.
        """
        return said(await ask("save_plot", figure_id=figure_id, title=title))

    tool(save_plot, ADDS_TO_SAVED)

    async def remove_saved_plot(
        plot_id: Annotated[str, Field(description="The plot_id save_plot answered with, or the id of one that "
                                                  "open_dataset marks saved_by_agent.")],
    ) -> Annotated[CallToolResult, Answer]:
        """Take a plot that an agent saved out of the open dataset's Saved Plots, with its pictures. It cannot be undone.

        A plot the person saved is refused: only they can remove it, in All-Well.
        """
        return said(await ask("remove_saved_plot", plot_id=plot_id))

    tool(remove_saved_plot, CHANGES_SAVED)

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
