"""The tools, resources and prompts an agent sees. ``server``, ``schemas`` and the modules of ``tools`` are the only
ones of the server that import ``mcp`` or ``pydantic``.

Each tool is one method of ``agent.protocol.METHODS`` and is offered only when the worker's hello lists it. The models
of the arguments are declared in ``schemas``, and each tool's own arguments where the tool is, here or in ``tools``,
because their descriptions are what a model reads; ``tests/test_agent_mcp_server.py`` holds their names and defaults to
the protocol's dataclasses. ``tools.kit`` holds what the tools are built with.

Answers are carried through as the worker gave them. ``Answer`` and ``PictureAnswer`` name only what this server itself
relies on and allow the rest, so a field a worker adds reaches the model without a change here.
"""

from __future__ import annotations

import asyncio
import base64
import inspect
import json
import time
from collections.abc import Callable
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.apps import Apps
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ResourceNotFoundError, ToolError
from mcp.server.mcpserver.resolve import Elicit, ElicitationResult, Resolve
from mcp.server.mcpserver.tools import Tool
from mcp.types import CallToolResult
from pydantic import BaseModel, Field

from agent.mcp_server import installing, manual, picture_view
from agent.mcp_server.approval_windows import ApprovalWindows
from agent.mcp_server.paths import Allowed
from agent.mcp_server.supervisor import Hello, Supervisor
from agent.mcp_server.tools import images, kit, plots, reading, recipes, saved, work
from agent.mcp_server.tools.kit import (
    DOWNLOADS,
    READ_ONLY,
    by_window_too,
    must_be_able_to_ask,
    must_be_approved,
    said,
)
from agent.protocol import (
    METHODS,
    Refused,
)

INSTRUCTIONS = """\
A dataset is one folder: a plate's raw images and the per-cell measurements All-Well made from them. save_groups,
save_cell_rules, save_ratios, save_spot_counts, save_triage, save_cell_list, save_plot, remove_saved_plot and save_nanowell_settings change what is
saved with the open dataset. They are refused
while an All-Well window on this computer has it open ("open_in_a_window"): ask the person to close or switch it there. export_report
writes the saved plots to one PDF, asking before it replaces an earlier one. start_conversion, start_run and
start_dataset_change write files, and only after the person has approved it on their own screen. Raw images are changed
only by in_place, for a person who asked for it.

Call open_dataset first: other tools take only the well, channel, timepoint and group names it answers with.
One dataset is open at a time. A full plate loads for many minutes: while an answer says so, call again at
once, and never end your turn or ask the person about it.

Every answer states the wells, the replicate unit, n, the gates and cutoffs in force. Report those
beside any value or p-value. Null is not measured or not computable, never zero. Read
server_notices first.

Before concluding from a plate, call plate_briefing: what failed, what looks odd, what to look at first. With a path it answers for
a plate briefed earlier unopened. explain_value takes an odd value apart. Before planning, read lab_notes.

"time_correction" in an answer: ask for the hours in timepoints_h as ever, and give the person corrected_h.
"kept_copies": tell the person.

On a nanowell plate ("nanowells" in open_dataset's answer is not null), test with test_nanowells and draw with
draw_nanowells: they count each nanowell, where draw_plot and compare_groups pool a well's cells. "rules" says which
nanowells were used: tell the person, and lift them only when asked. Before a nanowell test, ask nanowell_test_design whether
the wells can give a verdict. Ask which group is the control, and whether a response is "higher" or "lower" than it, if the
person has not said.

Plots have more settings than arguments: see list_settings before saying one cannot be drawn so.
What a request leaves out is as All-Well's page has it; "settings_in_force" says what was not the default: name what the
person did not ask for. An unsaved cutoff or gate goes in "cells" of draw_plot or compare_groups; never judge a share of
cells by eye.

To see, crop, mark or compare any image, use edit_image. Never draw an imitation of one.

To make a dataset from CZI, ND2, OME-TIFF or loose TIFF files, call plan_conversion, ask the
person its needs_an_answer, then call start_conversion with the plan_id.

To make one out of others, use plan_concatenate (a later imaging of the same plate, joined in time),
plan_merge_plates (other wells, onto one plate) or plan_subset (part of one). plan_repair says which of the problems
validate_dataset finds All-Well can put right. start_dataset_change starts any of these plans by plan_id.

To measure a dataset, call plan_run, put its needs_an_answer questions to the person, then call start_run with the
plan_id. Give plan_run only what the person said: it states where every other setting came from. A run that ends as
"partial" did not measure everything: say what is missing before anything is concluded from it.

Each of these is a job. To follow one, call job_status with its job_id and wait_s 45: it answers as soon as the job ends
or needs attention, so never call it in quick turns. A job goes on when this session ends. If one will take hours,
tell the person after a few waits how far it is and its job_id, then end your turn. list_jobs has every job, also of earlier
sessions, and why one waits.

Any step can be planned while a job still makes its dataset (after_job for a run, after_jobs for the others). To do a chain
again on other files, save_recipe and plan_recipe. To start work when a microscope has finished writing a folder,
plan_watch. One approval covers all of either, but a recipe stops before a step in place: see continue_recipe."""




def build_tools(worker: Supervisor, allowed: Allowed) -> dict[str, Tool]:
    """Every tool, by the method it calls."""
    the_kit = kit.Kit(worker, allowed)
    reading.add(the_kit)
    images.add(the_kit)
    plots.add(the_kit)
    work.add(the_kit)
    recipes.add(the_kit)
    saved.add(the_kit)
    return the_kit.tools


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


INSTALL_INSTRUCTIONS = """All-Well measures microscope images and plots the results. Its connector runs, but All-Well itself cannot: packages it needs are not
installed on this computer. Only two tools are offered until they are. Call check_installation first, and tell the person in plain words what is
missing. install_allwell puts it there once they approve. It takes up to half an hour and goes on by itself; check_installation follows it. When it
is done they quit their client completely and open it again, and then All-Well's tools are there. Do not install anything in another way."""


class InstallApproval(BaseModel):
    """What the person fills in when asked about installing."""

    agree: bool = Field(default=False, description="Yes, download and install this. Without this tick nothing is installed.")


def install_question(app_python: str | None) -> str:
    env = json.dumps(str(installing.the_environment()), ensure_ascii=False)
    theirs = f" ({json.dumps(app_python, ensure_ascii=False)})" if app_python else ""
    return "\n".join([
        "Download and install what All-Well needs to run?", "",
        f"Installs: Python {installing.PYTHON} and the packages that All-Well's own lists name.",
        "From: conda-forge or python-build-standalone for Python, and pypi.org for the packages.",
        f"Size: up to {installing.DOWNLOAD_GB} GB to download and {installing.DISK_GB} GB on the disk, less on Windows and macOS.",
        f"Folder: {env}.",
        f"Your own Python{theirs} is not changed, and nothing is deleted.",
        "It can take half an hour. You can go on working."])


def build_install_server(app_python: str | None, problem: str, missing: tuple[str, ...], windows: ApprovalWindows | None) -> MCPServer:
    """The server for when All-Well's source is here and its Python cannot run it: it says what is missing, and installs it.

    *problem* is why the Python that was named cannot be used at all, *missing* what the one that runs does not have."""
    kit.WINDOWS = windows

    def standing() -> dict:
        found = installing.look(app_python) if app_python and not problem else None
        lacking = list(found["missing"] if found else missing)
        out: dict = {"ready": False, "all_well_python": app_python, "python_version": found and found["python"],
                     "problem": problem or f"All-Well cannot start without: {', '.join(lacking)}.",
                     "missing": [{"package": p, "needed_for": installing.needed_for(p)} for p in (*lacking, *(found["parts"] if found else ()))]}
        if not installing.HAS_SOURCE:
            return out | {"next": "Tell the person this. All-Well itself is installed by them; then they quit their client and open it again."}
        last = installing.state()
        if last.get("state") == installing.RUNNING:
            out["installing"] = {"step": last.get("step"), "steps": last.get("steps"), "doing": last.get("doing"),
                                 "minutes_so_far": round((time.time() - last["since"]) / 60, 1), "folder": last.get("folder")}
            out["next"] = "It goes on by itself. Tell the person how far it is, and look again when they ask, or after some minutes."
        elif installing.installed_python():
            out |= {"installed": True, "problem": "", "missing": [], "next": "Everything is installed. Tell the person to quit their client completely, from its "
                    "icon near the clock on Windows, and open it again. All-Well's tools are there then."}
        elif last.get("state") == installing.FAILED:
            out["last_install"] = {"failed_at": last.get("doing"), "error": last.get("error"), "log": str(installing.log_file())}
            out["next"] = ("Tell the person what went wrong, in plain words. Unless the reason is still there, install_allwell can be called again: it goes on with "
                           "what is there.")
        else:
            out["next"] = "Tell the person what is missing, and offer to install it with install_allwell."
        return out

    async def check_installation() -> Annotated[CallToolResult, dict]:
        """Say what All-Well lacks on this computer to run, and what each missing package is for. While an install goes on, or after one, it says
        how far that is or how it ended. Changes nothing."""
        return said(await asyncio.to_thread(standing))

    async def ask_about_the_install(ctx: Context) -> Elicit[InstallApproval]:
        must_be_able_to_ask(ctx, f"run this themselves in a terminal, in the folder {installing.REPO}: python -m agent.mcp_server.installing")
        if installing.state().get("state") == installing.RUNNING:
            raise ToolError("It is being installed already. check_installation says how far it is.")
        if installing.installed_python():
            raise ToolError("It is installed already. The person quits their client completely and opens it again, and All-Well's tools are there.")
        return Elicit(install_question(app_python), InstallApproval)

    async def install_allwell(*, approval) -> Annotated[CallToolResult, dict]:
        """Install what All-Well needs to run, in a folder of its own. The person's own Python is not changed.

        What is installed is fixed: Python and the packages All-Well's own lists name. The person is asked to approve it on their own screen, and sees the size, the
        folder and where it comes from. Only that answer counts: telling this tool that they agreed is not approval. It goes on by itself, for up to half an hour, also
        when this conversation ends; check_installation follows it."""
        must_be_approved(approval, "agree", "install")
        try:
            await asyncio.to_thread(installing.start, app_python)
        except installing.CannotInstall as exc:
            raise ToolError(f"Nothing was started. {exc}") from exc
        return said(await asyncio.to_thread(standing))

    install_allwell.__annotations__["approval"] = Annotated[ElicitationResult[InstallApproval], Resolve(by_window_too(ask_about_the_install))]
    offered = [Tool.from_function(fn, description=inspect.getdoc(fn), annotations=hints)
               for fn, hints in ((check_installation, READ_ONLY), (install_allwell, DOWNLOADS))[:2 if installing.HAS_SOURCE else 1]]
    return MCPServer("allwell", title="All-Well", instructions=INSTALL_INSTRUCTIONS, tools=offered)


def build_server(worker: Supervisor, allowed: Allowed, hello: Hello, windows: ApprovalWindows | None = None) -> MCPServer:
    """The server. *windows* asks the person where their client cannot; without it what needs their yes is refused there."""
    kit.WINDOWS = windows
    tools = build_tools(worker, allowed)
    offered = [tools[m] for m in METHODS if m in tools and m in hello.methods]
    in_the_chat = Apps()
    in_the_chat.add_html_resource(picture_view.URI, picture_view.PAGE, name="picture", description="Shows the pictures of an answer in the chat.")
    server = MCPServer("allwell", title="All-Well", version=hello.app_version, instructions=INSTRUCTIONS, tools=offered,
                       extensions=[in_the_chat])

    @server.resource(picture_view.PICTURE, mime_type="application/octet-stream")
    def sent_picture(name: str) -> bytes:
        """One of the last pictures drawn, by the name of its file. For the page that shows them in the chat."""
        if name not in kit.SENT:
            raise ResourceNotFoundError(f"{name} is not one of the last {kit.MOST_SENT} pictures drawn.")
        return base64.b64decode(kit.SENT[name])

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
