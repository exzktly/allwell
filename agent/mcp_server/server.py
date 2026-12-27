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
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.apps import Apps
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ResourceNotFoundError, ToolError
from mcp.server.mcpserver.resolve import AcceptedElicitation, Elicit, ElicitationResult, Resolve
from mcp.server.mcpserver.tools import Tool
from mcp.types import CallToolResult
from pydantic import BaseModel, Field

from agent.mcp_server import installing, manual, picture_view
from agent.mcp_server.approval_windows import ApprovalWindows
from agent.mcp_server.paths import Allowed
from agent.mcp_server.schemas import (
    MULTIVARIATE_VIEWS,
    SPATIAL_VIEWS,
    Answer,
    ArrayPlace,
    At,
    CellRules,
    Cells,
    CountsApproval,
    FigureGroups,
    First,
    Gate,
    GateChange,
    Group,
    Hours,
    Metric,
    NanowellChannel,
    NanowellRules,
    NanowellSettings,
    PageGroups,
    PageSettings,
    PictureAnswer,
    Plane,
    PlateMapProposal,
    Projection,
    Ratio,
    RatioChange,
    RenameGroup,
    ReplaceReport,
    Rules,
    SavedAnchor,
    SavedCellRules,
    SavedDefinitions,
    SavedNanowellSettings,
    SavedRatios,
    SavedTriage,
    SavedWindow,
    SetVariable,
    SettingValue,
    TrackAddress,
    rules,
)
from agent.mcp_server.questions import (
    counts_question,
    replace_question,
)
from agent.mcp_server.supervisor import Hello, Supervisor
from agent.mcp_server.tools import images, kit, reading, recipes, work
from agent.mcp_server.tools.kit import (
    ADDS_TO_SAVED,
    CHANGES_SAVED,
    DOWNLOADS,
    READ_ONLY,
    STARTS_WRITING,
    _about,
    by_window_too,
    can_ask,
    must_be_able_to_ask,
    must_be_approved,
    said,
    why_not_approved,
)
from agent.protocol import (
    METHODS,
    BatchKind,
    MultivariateView,
    NanowellKind,
    NanowellTestName,
    PlotKind,
    Refused,
    ReplicateUnit,
    SettingsPage,
    SpatialView,
    Statistic,
    TrackingView,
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
once, as often as it takes, and never end your turn or ask the person about it.

Every answer states the wells, the replicate unit, n, the gates and cutoffs in force. Report those
beside any value or p-value. Null is not measured or not computable, never zero. Read
server_notices first.

Before concluding from a plate, call plate_briefing: what failed, what looks odd, what to look at first. With a path it answers for
a plate briefed earlier unopened. explain_value takes an odd value apart. Before planning, read lab_notes.

"time_correction" in an answer: ask for the hours in timepoints_h as ever, and give the person corrected_h.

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
    ask, tool, picture = the_kit.ask, the_kit.tool, the_kit.picture

    @tool
    async def draw_plot(
        kind: Annotated[PlotKind, Field(description="Which figure to draw.")],
        channel: Annotated[str | None, Field(description="The channel, ratio or shape to plot, as open_dataset lists it. For "
                                                         "Scatter Plot, the x axis. Left out: the page's.")] = None,
        groups: Annotated[list[Group], Field(description="Wells to draw together, each group under one name. Leave "
                                                         "empty to use the dataset's own.")] = [],
        timepoints_h: Annotated[list[float], Field(description="Timepoints in hours, as open_dataset lists them. "
                                                               "Empty: those the plot's own page draws.")] = [],
        replicate_unit: Annotated[ReplicateUnit | None, Field(
            description="What counts as one replicate for the spread and n: a well, or a field of view. Fields of one "
                        "well are not independent samples. Leave out to keep the dataset's own setting.")] = None,
        channel_y: Annotated[str | None, Field(description="Scatter Plot only: the channel on the y axis. Left out: the page's.")] = None,
        variable: Annotated[str | None, Field(description="Response Curves only: the sample variable on the x axis, "
                                                          "such as a dose, as open_dataset lists it. Left out: the page's.")] = None,
        dpi: Annotated[int, Field(description="Resolution of the picture. 80 is enough to read it.")] = 80,
        settings: Annotated[dict[str, SettingValue], Field(
            description='Any other setting of this plot, by the names list_settings gives, for example {"show": "violin", '
                        '"y_lim_min": 0}. They apply to this figure alone.')] = {},
        timepoint_h: Annotated[float | None, Field(description="One timepoint in hours, in place of timepoints_h.")] = None,
        cells: Cells = None,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Draw one figure from the open dataset, as its page in All-Well draws it, and return the picture with its numbers.

        "drawn" states what is in the picture, read back after drawing: the groups with their wells, the timepoints, the
        replicate unit, the gates and cutoffs, and the values with their spread and n. Take numbers from "drawn", never
        by eye from the picture. A setting the figure does not use is refused, not ignored. "figure_id" is what save_plot
        takes to keep the figure with the dataset. Needs an open dataset.
        """
        return await picture("draw_plot", kind=kind, channel=channel, groups=[g.model_dump() for g in groups],
                             timepoints_h=timepoints_h, replicate_unit=replicate_unit, channel_y=channel_y,
                             variable=variable, dpi=dpi, timepoint_h=timepoint_h, settings=settings, cells=rules(cells))

    @tool
    async def draw_multivariate(
        features: Annotated[list[str], Field(description='What to compare the cells by: features by name, or a family: "Intensity", "Shape", '
                                                         '"Ratios". Two or more; one for Faceting. An unknown name is refused with the '
                                                         "dataset's list. Left out, those the page has saved.")] = [],
        groups: PageGroups = [],
        view: Annotated[MultivariateView | None, Field(description=MULTIVARIATE_VIEWS)] = None,
        timepoint_h: Annotated[float | None, Field(description="One timepoint in hours. Left out, what the page has saved, or else every "
                                                               "timepoint pooled.")] = None,
        all_timepoints: Annotated[bool, Field(description="Pool the cells of every timepoint, whatever the page has saved.")] = False,
        settings: PageSettings = {},
        cells: Cells = None,
        dpi: Annotated[int, Field(description="Resolution of the picture. 80 is enough to read it.")] = 80,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Draw how cells differ in many features at once, as All-Well's Multivariate page draws it: do the treatments separate, and which
        features drive it.

        "drawn" has the numbers of the picture: for a PCA each axis's share of the variance, every feature's loading, and where each
        well and group lies. Compare the wells' values: a cell is no independent sample, and this tests nothing (compare_groups does).
        Say what "notes" and "cells" state was left out. Whatever you leave out is as the page has it saved for the dataset; "as_the_page_has_it"
        names it. save_plot takes "figure_id". Needs an open dataset.
        """
        return await picture("draw_multivariate", features=features, groups=[g.model_dump() for g in groups], view=view,
                             timepoint_h=timepoint_h, all_timepoints=all_timepoints, settings=settings, cells=rules(cells), dpi=dpi)

    @tool
    async def draw_spatial(
        groups: PageGroups = [],
        view: Annotated[SpatialView | None, Field(description=SPATIAL_VIEWS)] = None,
        timepoint_h: Annotated[float | None, Field(description="One timepoint in hours. Left out, each well's first, as the page opens; "
                                                               "Summary draws them all and takes none.")] = None,
        metric: Annotated[str | None, Field(description="The measurement of a cell to color or compare by, such as a channel's intensity. An "
                                                        "unknown name is refused with the dataset's list.")] = None,
        settings: PageSettings = {},
        cells: Cells = None,
        dpi: Annotated[int, Field(description="Resolution of the picture. 80 is enough to read it.")] = 80,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Draw where cells lie, as All-Well's Spatial page draws it: do they cluster, how far apart are they, what are their colonies like.

        A picture has a panel a well, twelve at most; "wells_not_drawn" names the others and why. "drawn" has each well's numbers and each
        group's over its wells. Compare the wells' values: a cell is no independent sample, and this tests nothing. Pass on what "notes"
        says. Whatever you leave out is as the page opens. save_plot takes "figure_id". Needs an open dataset measured with shape features.
        """
        return await picture("draw_spatial", groups=[g.model_dump() for g in groups], view=view, timepoint_h=timepoint_h, metric=metric,
                             settings=settings, cells=rules(cells), dpi=dpi)

    @tool
    async def list_settings(
        kind: Annotated[SettingsPage, Field(description="Which figure to list the settings of (\"Nanowells\" is draw_nanowells, "
                                                        "\"Nanowell test\" test_nanowells, the other three nanowell_view, "
                                                        "\"Tracking ...\" draw_tracks and list_tracks; "
                                                        "\"Multivariate\" and \"Spatial\" also list features and metrics), "
                                                        "\"Statistics\", \"Cell Gating\" (gates, cutoffs), \"Quality filters\", "
                                                        "\"Image Table\" (image_grid), \"Image Table movie\" or \"Playground\" (try_segmentation). "
                                                        "\"Batch Export: …\" is a kind of batch_export.")],
        group: Annotated[str | None, Field(description="One group of settings, to get each one's value, default, choices, "
                                                       "range and help. Leave out to get every group's names.")] = None,
        channel: Annotated[str | None, Field(description="The channel the figure is of, since what it offers can depend "
                                                         "on it. Leave out for the page's.")] = None,
        settings: Annotated[dict[str, SettingValue], Field(
            description="Settings to put in force first, to see what they reveal, hide or limit.")] = {},
    ) -> Annotated[CallToolResult, Answer]:
        """List what can be set on a figure: the names its tool takes in settings.

        Ask without a group first, then for the group that holds what the person's words need. A setting with "not_now"
        cannot be set until the reason it gives is gone, usually by giving another setting with it. Needs an open dataset.
        """
        return said(await ask("list_settings", kind=kind, group=group, channel=channel, settings=settings))

    @tool
    async def compare_groups(
        groups: Annotated[list[Group], Field(description="The groups to compare, two or more, each with its wells.")],
        channel: Annotated[str, Field(description="The channel, ratio or shape to compare, as open_dataset lists it.")],
        timepoint_h: Hours,
        test: Annotated[str, Field(description='The test by its name in All-Well, for example "t-test (Welch, unequal '
                                               'var)" or "Mann-Whitney U". An unknown name is refused with the list.')],
        replicate_unit: Annotated[ReplicateUnit, Field(
            description="What counts as one sample. Use \"well\" unless the person asks otherwise: fields of one well "
                        "are not independent, and counting them as samples makes p-values far too small.")],
        statistic: Annotated[Statistic, Field(description="How a replicate's cells become one value: their mean, their "
                                                          "median, or the fraction above the channel's cutoff. mean is of "
                                                          "the ON cells, mean_all of every counted cell. A channel or ratio with no saved cutoff "
                                                          "has All-Well's starting one.")] = "mean",
        settings: Annotated[dict[str, SettingValue], Field(
            description='What some tests need, and property, by the names list_settings("Statistics") gives, for example '
                        '{"control": "Vehicle"} for Dunnett.')] = {},
        cells: Cells = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Test whether groups of wells differ in one channel at one timepoint.

        The answer gives p-values, whether they were adjusted for multiple comparisons, the effect size, and each group's
        replicate values and n. Report n and the replicate unit beside every p-value. Too few replicates is refused, with
        n per group. Needs an open dataset.
        """
        return said(await ask("compare_groups", groups=[g.model_dump() for g in groups], channel=channel,
                              timepoint_h=timepoint_h, test=test, replicate_unit=replicate_unit, statistic=statistic,
                              settings=settings, cells=rules(cells)))

    @tool
    async def suggest_cutoff(
        channel: Annotated[str, Field(description="The channel or ratio the cutoff is for.")],
        positive_well: Annotated[str, Field(description="A well whose cells should be ON. The person says which.")],
        negative_well: Annotated[str, Field(description="A well whose cells should not be ON. The person says which.")],
        timepoint_h: Annotated[float | None, Field(description="One timepoint in hours. Left out: all of them together.")] = None,
        value_min: Annotated[float | None, Field(description="The lowest cutoff to try. Left out: the wells' lowest value.")] = None,
        value_max: Annotated[float | None, Field(description="The highest cutoff to try. Left out: the wells' highest value.")] = None,
        specificity_weight: Annotated[float, Field(
            description="What a cell ON in the negative well costs, against one missed in the positive well.")] = 1.0,
        max_points: Annotated[int, Field(description="The most cutoffs to try, 10 or more.")] = 20001,
        control: Annotated[str | None, Field(description="A well or group both wells' shares ON are normalized to.")] = None,
        control_operator: Annotated[Literal["ratio", "subtract"], Field(description="How, with a control.")] = "ratio",
        baseline_h: Annotated[float | None, Field(description="Normalize each well to its own share ON at this timepoint.")] = None,
        baseline_first: Annotated[bool, Field(description="The same, to each well's first timepoint.")] = False,
        baseline_operator: Annotated[Literal["ratio", "subtract"], Field(description="How, with a baseline.")] = "ratio",
        order: Annotated[Literal["ctrl_first", "t0_first"], Field(description="With both: which is applied first.")] = "ctrl_first",
    ) -> Annotated[CallToolResult, Answer]:
        """Suggest a channel's ON cutoff: the one that best separates a positive from a negative control well.

        It is the optimizer of Cell Gating. Ask the person which wells are the two controls; never pick them yourself. The
        answer gives the cutoff, each well's share of cells above it and how sure the separation is. Nothing is saved:
        save_cell_rules saves it, once the person agrees.
        """
        return said(await ask("suggest_cutoff", channel=channel, positive_well=positive_well, negative_well=negative_well,
                              timepoint_h=timepoint_h, value_min=value_min, value_max=value_max,
                              specificity_weight=specificity_weight, max_points=max_points, control=control,
                              control_operator=control_operator, baseline_h=baseline_h, baseline_first=baseline_first,
                              baseline_operator=baseline_operator, order=order))


    @tool
    async def draw_nanowells(
        groups: Annotated[list[Group], Field(description="The groups to draw beside each other, each with its wells, in "
                                                         "the order they should stand in. Empty: those the page shows.")] = [],
        metric: Metric = None,
        channel: NanowellChannel = None,
        timepoint_h: At = None,
        first_timepoint_h: First = None,
        axis: Annotated[Literal["wells", "time"] | None, Field(
            description='"wells": the wells of each group beside each other at one timepoint. "time": every timepoint, one '
                        'panel per group. Left out: "wells" with a timepoint_h, else the page\'s.')] = None,
        style: Annotated[Literal["auto", "beeswarm", "violin", "histogram"] | None, Field(
            description="Beeswarm draws one dot per nanowell. Left out: the page's.")] = None,
        responding_above: Annotated[float | None, Field(
            description="Also give the fraction of nanowells above this value of the metric.")] = None,
        rules: Rules = NanowellRules(),
        dpi: Annotated[int, Field(description="Resolution of the picture. 100 is enough to read it.")] = 100,
        settings: NanowellSettings = {},
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Draw the nanowells of each group, well by well, in one metric. What is left out is as on the page.

        "drawn" gives each well's n, median, quartiles, minimum and maximum, each group's value over its wells, the rules
        that chose the nanowells, and how many each well kept and left out. Take numbers from it, not from the picture.
        "figure_id" is what save_plot takes.
        Needs an open dataset that was measured as a nanowell plate.
        """
        return await picture("draw_nanowells", groups=[g.model_dump() for g in groups], metric=metric, channel=channel,
                             timepoint_h=timepoint_h, first_timepoint_h=first_timepoint_h, axis=axis, style=style,
                             responding_above=responding_above, rules=rules.model_dump(), dpi=dpi, settings=settings)

    @tool
    async def draw_tracks(
        view: Annotated[TrackingView | None, Field(
            description='"motility": speed, straightness, displacement and paths. "divisions": cell-cycle length, the fraction that '
                        'divided, and divisions over time. "traces": a measurement of each cell over time, with group means. '
                        '"lineage": one family of cells as a tree. Left out: traces, as the page opens.')] = None,
        groups: Annotated[list[Group], Field(description="The groups to draw, each with its wells. Empty: the groups saved with "
                                                         "the dataset, as All-Well itself draws them.")] = [],
        channel: Annotated[str | None, Field(description="For traces and lineage: the channel or shape feature to follow, as "
                                                         "open_dataset lists it.")] = None,
        metric: Annotated[str | None, Field(description="For traces and lineage: what is measured in the channel, for example "
                                                        '"mean_intensity".')] = None,
        track: Annotated[TrackAddress | None, Field(description="One track to follow in the figure. The lineage view then draws its "
                                                                "family.")] = None,
        dpi: Annotated[int, Field(description="Resolution of the picture. 100 is enough to read it.")] = 100,
        settings: Annotated[dict[str, SettingValue], Field(
            description='Any other setting of the view, by the names list_settings gives for "Tracking motility" and so on, for '
                        'example {"min_steps": 3}, the shortest track in hours.')] = {},
        cells: Cells = None,
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Draw what All-Well's Tracking page draws of cells followed over time: how fast they move, when they divide.

        "drawn" gives each group's and well's values, how many tracks are behind them, and what was left out and why. The well is
        the unit: never give a number of tracks as the n of a comparison. "units" says whether speeds are in µm/h, and which
        frame interval and pixel size were used; without them they are in pixels or per frame, so do not convert them.
        "figure_id" is what save_plot takes. Needs an open dataset whose cells were tracked ("tracks" in describe_dataset).
        """
        return await picture("draw_tracks", view=view, groups=[g.model_dump() for g in groups], channel=channel, metric=metric,
                             track=track and track.model_dump(), dpi=dpi, settings=settings, cells=rules(cells))

    @tool
    async def list_tracks(
        groups: Annotated[list[Group], Field(description="Whose tracks to list, each group with its wells. Empty: the groups saved "
                                                         "with the dataset.")] = [],
        track: Annotated[TrackAddress | None, Field(description="One track, to get it timepoint by timepoint instead of the "
                                                                "table.")] = None,
        channel: Annotated[str | None, Field(description="With track: the channel or shape feature to give at each timepoint, as "
                                                         "open_dataset lists it.")] = None,
        metric: Annotated[str | None, Field(description='With track: what is measured in the channel, for example '
                                                        '"mean_intensity".')] = None,
        sort_by: Annotated[str | None, Field(description='A column of the table by its name, for example "Straightness". Left out: '
                                                         "by well and track.")] = None,
        descending: Annotated[bool, Field(description="With sort_by: the largest first.")] = False,
        first_row: Annotated[int, Field(description="The first row to give, from 1. next_first_row in an answer is where to go on.")] = 1,
        rows: Annotated[int, Field(description="How many rows, up to 200. With track, a row is a timepoint.")] = 50,
        settings: Annotated[dict[str, SettingValue], Field(
            description='The table\'s filters, by the names list_settings gives for "Tracking table", for example '
                        '{"table_fate": "divided"}.')] = {},
        cells: Cells = None,
    ) -> Annotated[CallToolResult, Answer]:
        """List the tracks All-Well's Tracking page lists: each cell's start, fate, parent, cell cycle, speed and path.

        Use it to find a cell worth following: sort it, then give a row's Well and Track as track here, to draw_tracks or to
        track_images. The columns name their units. Compare groups with draw_tracks, whose values are per well, not with these
        rows. Needs an open dataset whose cells were tracked.
        """
        return said(await ask("list_tracks", groups=[g.model_dump() for g in groups], track=track and track.model_dump(),
                              channel=channel, metric=metric, sort_by=sort_by, descending=descending, first_row=first_row,
                              rows=rows, settings=settings, cells=rules(cells)))


    @tool
    async def test_nanowells(
        groups: Annotated[list[Group], Field(description="The groups to test, each with its wells: for \"rare\", the control group "
                                                         "and one or more treatments. Empty: those the page shows.")] = [],
        metric: Metric = None,
        test: Annotated[NanowellTestName | None, Field(
            description='"rare" is the exceedance test, for a response in a few nanowells. The others ask whether values differ '
                        'overall: "welch", "student", "mannwhitney", "ks" and "dunnett", every group against the control. Left out: "rare" with a direction or a '
                        "stratify_by, else the page's.")] = None,
        control: Annotated[str | None, Field(description="The control: a group's name, or a well's when wells are compared. "
                                                         '"rare" and "dunnett" need one. Ask the person if they have not said; '
                                                         "never guess it. Left out: the page's, which \"control_guessed\" says "
                                                         'was taken by its name. "" for another test: every pair.')] = None,
        direction: Annotated[Literal["higher", "lower"] | None, Field(
            description='For "rare": whether a responding nanowell has a higher or a lower value than the '
                        "control's. Ask the person if they have not said: only this direction is tested, and a response in the "
                        "other goes unnoticed. Cells that are killed lower a cell count.")] = None,
        compare: Annotated[Literal["groups", "wells"] | None, Field(
            description='For the other tests, which need it: "groups" compares groups, each well one value; "wells" compares '
                        "single wells, each nanowell one value, which says nothing about replicates.")] = None,
        channel: NanowellChannel = None,
        timepoint_h: At = None,
        first_timepoint_h: First = None,
        stratify_by: Annotated[str | None, Field(
            description='For "rare": the sample variable whose values must not be compared with one another (a donor, a '
                        "patient, an animal, a batch): each value's groups are tested against that value's own control and "
                        'corrected on their own. "none": every group against the one control. Left out: the page\'s, which '
                        "is none unless chosen.")] = None,
        rules: Rules = NanowellRules(),
        dpi: Annotated[int, Field(description="Resolution of the pictures. 110 is enough to read them.")] = 110,
        settings: NanowellSettings = {},
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """The nanowell exceedance test (Rare responders): do more of a treatment's nanowells pass the control's cutoff?

        The wells are the replicates. "verdicts" gives each treatment's verdict in All-Well's words; report it as it is.
        "cannot be decided with these wells" is neither a yes nor a no: there are too few wells, whatever the p-value.
        So is "too few wells to detect rare responders": nothing was found, and these wells could not have shown it.
        "treatments" holds the counts past the cutoff per well, p, q, the p from relabeling the wells with the lowest it
        could be, the supporting tests and the caveats. "direction_is" says which direction was tested and that the other was
        not: report it beside the verdict. The figure comes as several pictures, and save_plot
        keeps them as one figure by its "figure_id". "nanowells_past_cutoff" names each nanowell counted past the cutoff:
        look at the furthest with nanowell_image before you call them responders. All of this is of the test "rare". For the
        others "comparisons" holds each p and what it is adjusted for. Needs an open nanowell dataset.
        """
        return await picture("test_nanowells", groups=[g.model_dump() for g in groups], control=control, metric=metric, test=test, compare=compare,
                             channel=channel, timepoint_h=timepoint_h, first_timepoint_h=first_timepoint_h,
                             direction=direction, stratify_by=stratify_by, rules=rules.model_dump(), dpi=dpi, settings=settings)


    @tool
    async def nanowell_view(
        view: Annotated[Literal["array", "extremes", "gallery"], Field(
            description='"array": one well at one timepoint, its nanowells over its image. "extremes": its largest and smallest '
                        'fold changes, as rows of crops. "gallery": every nanowell whose value is in a range, as rows or as one '
                        "hexagon.")],
        metric: Metric = None,
        well: Annotated[str | None, Field(description="The well, for array and extremes. Left out: the page's.")] = None,
        groups: Annotated[list[Group], Field(description="The groups to look through, for gallery. Empty: those the page shows.")] = [],
        channel: NanowellChannel = None,
        timepoint_h: At = None,
        first_timepoint_h: First = None,
        image_channel: Annotated[str | None, Field(description='The image: "phase", or a fluorescence channel. Left out: the page\'s.')
                                 ] = None,
        timepoints_h: Annotated[list[float], Field(description="The columns of crops, in hours. Empty: those the page is saved with, else "
                                                               "every timepoint.")] = [],
        value_low: Annotated[float | None, Field(description="For gallery: the lowest value of the metric shown.")] = None,
        value_high: Annotated[float | None, Field(description="For gallery: the highest.")] = None,
        page: Annotated[int, Field(description="For gallery: which page of nanowells, from 1.")] = 1,
        center_on: Annotated[ArrayPlace | None, Field(description="For array: look closely at this nanowell. Left out: the whole "
                                                                  "well.")] = None,
        plane: Plane = None,
        projection: Projection = None,
        window_low: Annotated[float | None, Field(description="The value drawn black. Give both ends or neither.")] = None,
        window_high: Annotated[float | None, Field(description="The value drawn white.")] = None,
        saved_window: SavedWindow = False,
        rules: Rules = NanowellRules(),
        dpi: Annotated[int, Field(description="Resolution of the picture. 110 is enough to read it.")] = 110,
        settings: NanowellSettings = {},
    ) -> Annotated[CallToolResult, PictureAnswer]:
        """Show many nanowells at once, as the Nanowells page does: a well's whole array, its extremes, or a gallery.

        "drawn" names the nanowells shown with their values, the rules that chose them, the brightness and the plane. The array's
        layers, the hexagon's layout, color and order, and how many rows are settings: ask list_settings. The hexagon is not a
        real array: it puts nanowells of several wells side by side. "figure_id" is what save_plot takes. Needs an open nanowell
        dataset.
        """
        return await picture("nanowell_view", view=view, metric=metric, well=well, groups=[g.model_dump() for g in groups],
                             channel=channel, timepoint_h=timepoint_h, first_timepoint_h=first_timepoint_h,
                             image_channel=image_channel, timepoints_h=timepoints_h, value_low=value_low, value_high=value_high,
                             page=page, center_on=center_on.model_dump() if center_on else None, plane=plane,
                             projection=projection, window_low=window_low, window_high=window_high, saved_window=saved_window,
                             rules=rules.model_dump(), dpi=dpi, settings=settings)

    @tool
    async def nanowell_test_design(
        control_wells: Annotated[int, Field(description="How many control wells there are.")],
        treatment_wells: Annotated[list[int], Field(description="How many wells each treatment group has, one number per "
                                                                "group.")],
    ) -> Annotated[CallToolResult, Answer]:
        """Say whether test_nanowells could detect anything with these numbers of wells, before running it.

        One treatment needs about 4 control and 3 treated wells. When "possible" is false the test can still be run and its
        figures drawn, but it cannot find responders however many there are: tell the person first. needs_an_answer holds what
        only the person can say before the test: put it to them unless they have said. Needs no open dataset.
        """
        return said(await ask("nanowell_test_design", control_wells=control_wells, treatment_wells=treatment_wells))

    work.add(the_kit)
    recipes.add(the_kit)
    _add_plate_map_and_what_is_saved(tool, ask, said)
    return the_kit.tools


def _add_plate_map_and_what_is_saved(tool: Callable, ask: Callable, said: Callable) -> None:
    """The tools that read a plate map, and those that write a report or change what the open dataset has saved."""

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
        rename: Annotated[list[RenameGroup], Field(
            description="Variables to give another name, by the names an earlier answer gave: for when the person says "
                        "what one is.")] = [],
        blanks_in_groups: Annotated[bool, Field(description="Make groups of the \"likely_blanks\" too: when the person says they "
                                                            "have cells, or wants them in the plots.")] = False,
    ) -> Annotated[CallToolResult, Answer]:
        """Read a plate map file: what each well was given, and the replicate groups that would follow. Saves nothing.

        Works before a dataset is open. With one open, the answer also lists the wells only the map or only the dataset
        has. "proposal" holds the variables and groups; "group_sizes" how many wells each group has. Show the person the
        proposal, "notes" and "not_used" before relying on it: every cell that was not understood is listed with the
        reason. A null value was not stated, or could not be read where "wells_left_out_of_groups" says so; it is never
        zero. "likely_controls" is a guess from the names, so ask which group is the control. "likely_blanks" are
        wells that seem to have no cells: do what "about_the_blanks" says before planning the analysis. A refusal names the cells in
        question: ask the person rather than choose.
        """
        return said(await ask("read_plate_map", path=path, sheet=sheet, leave_out=leave_out, decimal_mark=decimal_mark,
                              rename=[r.model_dump() for r in rename], blanks_in_groups=blanks_in_groups))

    async def ask_before_replacing(ctx: Context, destination: str, plots: list[str], title: str,
                                   replace: bool) -> Elicit[ReplaceReport] | None:
        if not replace:
            return None
        if not (can_ask(ctx) or kit.WINDOWS and not kit.WINDOWS.cannot):
            raise ToolError("Nothing was written. Replacing an earlier report needs the person's approval, and this client "
                            "has no way to ask them (it does not support MCP elicitation). Write the report under a new "
                            "name instead.")
        plan = await ask("export_report", destination=destination, plots=plots, title=title, replace=True)
        return Elicit(replace_question(plan), ReplaceReport) if plan["would_replace"] else None

    async def export_report(
        destination: Annotated[str, Field(description="The absolute path of the PDF file to write, ending in .pdf, in a "
                                                      "folder that exists and holds no raw images.")],
        plots: Annotated[list[str], Field(description="Ids from saved_plots in open_dataset's answer, in the order they "
                                                      "should appear. Empty means all of them.")] = [],
        title: Annotated[str, Field(description="The report's heading. Empty gives \"Saved Plots Report\".")] = "",
        replace: Annotated[bool, Field(description="Write over an earlier All-Well report at this path. The person is "
                                                   "asked first. No other file is ever written over.")] = False,
        *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Write the open dataset's saved plots to one PDF: a cover, then each plot with its title and settings.

        The plots are those saved in All-Well, as they looked when they were saved. The answer gives each plot's pages,
        title and caption. If all_drawn is false, tell the person which plots not_drawn names and why; each has a page
        saying so. The dataset and its saved plots are not changed. Needs an open dataset.
        """
        # Without a question there is nothing the person agreed to lose, so whatever is there by now stays.
        agreed = not (isinstance(approval, AcceptedElicitation) and approval.data is None)
        if agreed and (why := why_not_approved(approval, "replace")):
            raise ToolError(f"Nothing was written: {why} The earlier report is as it was. Ask them what they want before you ask "
                            "again to replace it.")
        return said(await ask("export_report", destination=destination, plots=plots, title=title, replace=agreed,
                              approved=agreed))

    export_report.__annotations__["approval"] = Annotated[ElicitationResult[ReplaceReport], Resolve(by_window_too(ask_before_replacing))]
    tool(export_report, STARTS_WRITING)

    async def batch_export(
        kinds: Annotated[list[BatchKind], Field(description="Which figures to make.")],
        destination: Annotated[str | None, Field(description="The absolute path of a folder for the figures: a new one in a folder "
                                                             "that exists, or an earlier batch's with other kinds or channels. It "
                                                             "holds no raw images. Leave out only with saved_plots.")] = None,
        channels: Annotated[list[str], Field(description="Channels or ratios, as open_dataset lists them; each is a figure of its "
                                                         "own, and the x axis of the scatter kinds. Empty means the one "
                                                         "the page is on.")] = [],
        channel_y: Annotated[str | None, Field(description="The scatter kinds only: the channel on the y axis. Leave "
                                                           "out for the page's.")] = None,
        variable: Annotated[str | None, Field(description="Response Curves only, which needs it: the numeric sample variable on "
                                                          "the x axis.")] = None,
        groups: Annotated[list[Group], Field(description="The groups, each with its wells. Empty means what the Batch Export page "
                                                         "has: its saved export groups, else the dataset's groups.")] = [],
        figures: Annotated[list[FigureGroups], Field(description="Which groups are drawn together, to compare them on one "
                                                                 "figure. Empty means the page's own, else a figure for each "
                                                                 "group, and one of them all for Response Curves.")] = [],
        timepoints_h: Annotated[list[float], Field(description="Timepoints in hours. Empty means all. Not for Line Graphs, "
                                                               "Nanowells and side views.")] = [],
        replicate_unit: Annotated[ReplicateUnit | None, Field(description="What the spread is over. Leave out for what the "
                                                                          "dataset is set to.")] = None,
        settings: Annotated[dict[str, SettingValue], Field(
            description='Any other setting, for every one of kinds, by the names list_settings gives for "Batch Export: …", for '
                        'example {"property": "Total Intensity", "fmt": "pdf", "axes_frac_included": false}.')] = {},
        cells: Cells = None,
        rules: Annotated[NanowellRules | None, Field(description="Nanowells only: conditions beyond the Subset of the Nanowells page, "
                                                                 "and whether to lift that (lift_base_rules).")] = None,
        deck: Annotated[bool, Field(description="Also a PowerPoint deck of each kind and channel, beside its files.")] = False,
        saved_plots: Annotated[bool, Field(description="Also put every figure in the dataset's Saved Plots, as a picture. "
                                                       "export_report then makes one PDF of them.")] = False,
    ) -> Annotated[CallToolResult, Answer]:
        """Make many figures of the open dataset in one go, as All-Well's Batch Export does, each with its numbers in a CSV file.

        Use it when the person wants files of many figures; draw_plot shows one here. Each kind and channel gets a new folder
        inside destination, and no file is ever written over. What you leave out is as the person's own Batch Export would
        have it, saved view included: say what settings_in_force and the saved_ fields name. A channel with no saved ON
        cutoff is cut where All-Well starts, at 50, which nobody chose: tell them when on_cutoff_is_the_starting_one.
        Nanowells draws the metrics in its setting nw_metrics and needs nw_cut_<metric>, the value above which a nanowell
        responds, for each: ask the person for it. At most 120 figures a request, 60 with deck or saved_plots, and it stops
        itself after two minutes. If all_made is false, tell the person what not_made names and why, and ask again for
        not_started_for_want_of_time. Tell them too what groups_with_no_value and timepoints_with_no_value name: a figure
        does not say it. The dataset is changed only by saved_plots. Needs an open dataset."""
        return said(await ask("batch_export", kinds=kinds, destination=destination, channels=channels, channel_y=channel_y,
                              variable=variable, groups=[g.model_dump() for g in groups],
                              figures=[f.model_dump() for f in figures], timepoints_h=timepoints_h,
                              replicate_unit=replicate_unit, settings=settings,
                              cells=cells.model_dump() if cells else None, rules=rules.model_dump() if rules else None, deck=deck, saved_plots=saved_plots))

    tool(batch_export, ADDS_TO_SAVED)

    async def save_groups(
        add: Annotated[list[Group], Field(description="Groups to add. A well is in one group, so none of their wells may be "
                                                      "in another.")] = [],
        replace: Annotated[list[Group], Field(description="Saved groups, by name, that get these wells instead. Name, "
                                                          "color and place in the list stay.")] = [],
        remove: Annotated[list[str], Field(description="Names of saved groups to take away.")] = [],
        rename: Annotated[list[RenameGroup], Field(description="Saved groups to give another name.")] = [],
        remove_variables: Annotated[list[str], Field(description="Names of sample variables to take away, with the value "
                                                                 "each well has.")] = [],
        set_variables: Annotated[list[SetVariable], Field(
            description="Sample variables, such as a dose or a cell line, set on wells as the person told you. For a plate map "
                        "file use plate_map.")] = [],
        groups_from_variables: Annotated[list[str], Field(
            description="Make a replicate group of the wells that have the same values of all these variables, saved or set in this "
                        "request. Name every variable that tells two conditions apart: one left out pools them. Saved groups "
                        "that hold the same wells have to be named in remove.")] = [],
        set_labels: Annotated[dict[str, str], Field(
            description='What figures call single wells, for example {"B02": "WT, 24 h"}. Only for names the person wants: a well '
                        "that has none is named by its variables. An empty text takes a label away.")] = {},
        plate_map: Annotated[PlateMapProposal | None, Field(
            description="The \"proposal\" of read_plate_map's answer, unchanged: its sample variables and groups are "
                        "added.")] = None,
        restore: Annotated[SavedDefinitions | None, Field(
            description="The \"before\" of an earlier answer, unchanged: puts the groups and variables back as they were. "
                        "With nothing else.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Change the groups, sample variables and well labels saved with the open dataset. All of a request is saved, or none of it.

        This writes to the dataset, and the person sees the result in All-Well. Do it when they asked for groups; before
        replacing, renaming or removing groups they made, tell them which. "changes" states what is different now, and
        "before" what was there: keep it, since passing it back as restore undoes the change exactly. A map's wells that
        the dataset does not have are left out of its groups and listed in "wells_only_in_map". A new name is
        given to the saved line order, fold-change control and other settings that name the group too
        ("renamed_in_settings"); "still_named_elsewhere" lists settings that use a name no group has any more, such as a
        removed group's. Results, gates and cutoffs are not touched.
        """
        return said(await ask("save_groups", add=[g.model_dump() for g in add], replace=[g.model_dump() for g in replace],
                              remove=remove, rename=[r.model_dump() for r in rename], remove_variables=remove_variables,
                              set_variables=[v.model_dump() for v in set_variables], groups_from_variables=groups_from_variables,
                              set_labels=set_labels,
                              plate_map=plate_map.model_dump() if plate_map else None,
                              restore=restore.model_dump() if restore else None))

    tool(save_groups, CHANGES_SAVED)

    async def save_cell_rules(
        cells: Annotated[CellRules | None, Field(description="Cutoffs, floors, gate use, fields and quality filters to save.")] = None,
        add_gates: Annotated[list[Gate], Field(description="Gates to draw. Name one in cells to use it.")] = [],
        change_gates: Annotated[list[GateChange], Field(description="Saved gates that get other edges or another name.")] = [],
        remove_gates: Annotated[list[str], Field(description="Names of gates to take away.")] = [],
        restore: Annotated[SavedCellRules | None, Field(
            description="The \"before\" of an earlier answer, unchanged: puts everything back. With nothing else.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Change the gates, cutoffs and quality filters saved with the open dataset. All of a request is saved, or none of it.

        Every figure and test of the dataset uses them from then on, the person's too, so do it only when they asked for it to
        be saved; for one figure or test give cells to draw_plot or compare_groups instead. Keep "before": passing it back as
        restore undoes the change exactly. They belong to this dataset and are never copied to another.
        """
        return said(await ask("save_cell_rules", cells=rules(cells), add_gates=[g.model_dump() for g in add_gates],
                              change_gates=[g.model_dump() for g in change_gates], remove_gates=remove_gates,
                              restore=restore.model_dump() if restore else None))

    tool(save_cell_rules, CHANGES_SAVED)

    async def save_ratios(
        add: Annotated[list[Ratio], Field(description="Ratios to make.")] = [],
        change: Annotated[list[RatioChange], Field(description="Ratios an agent made that get another definition or name.")] = [],
        remove: Annotated[list[str], Field(description="Names of ratios an agent made, to take away.")] = [],
        restore: Annotated[SavedRatios | None, Field(
            description="The \"before\" of an earlier answer, unchanged: puts the ratios back. With nothing else.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Make, change or remove ratios of two channels, as All-Well's Ratios page does. All of a request is saved, or none of it.

        This writes to the dataset, and the person sees the ratio in All-Well as one more channel. draw_plot and compare_groups
        take it at once, by the "channel" in the answer. Tell the person how many cells have no value. A new ratio's ON
        cutoff starts at 50, so nearly no cell of a ratio near 1 is ON: ask the person for a cutoff and save it with
        save_cell_rules, or use the mean of all cells. Only ratios an agent made can be changed or removed
        ("made_by_agent"); the others are the person's. "still_named_elsewhere" lists saved settings, such as a cutoff, that
        name a ratio by a name it no longer has. Keep "before": passing it back as restore undoes the change exactly.
        """
        return said(await ask("save_ratios", add=[r.model_dump() for r in add], change=[r.model_dump() for r in change],
                              remove=remove, restore=restore.model_dump() if restore else None))

    tool(save_ratios, CHANGES_SAVED)

    #: The plan the person was shown, by the channel and the threshold.
    counts_shown: dict[tuple, str] = {}

    async def ask_about_the_counts(ctx: Context, channel: str, threshold: float) -> Elicit[CountsApproval]:
        must_be_able_to_ask(ctx, "save the counts on the smFISH page in All-Well themselves, with Apply global threshold")
        planned, which = await ask("save_spot_counts", channel=channel, threshold=threshold, plan_id=None, approved=False), (channel, threshold)
        if not ctx.input_responses or which not in counts_shown:
            counts_shown[which] = planned["plan_id"]
        return _about(Elicit(counts_question(planned), CountsApproval), planned["plan_id"])

    async def save_spot_counts(
        channel: Annotated[str, Field(description="An smFISH channel of the dataset.")],
        threshold: Annotated[float, Field(description="What counts as a spot, as smfish_image takes it. The person agrees to the number.")],
        *, approval,
    ) -> Annotated[CallToolResult, Answer]:
        """Count the smFISH spots of every cell in every well at one threshold, and save the counts in the dataset's tables.

        This is the smFISH page's Apply global threshold, and only for when the person asked for it: it writes over the
        counts that are there, and every figure of them changes, the person's too. The person is asked to approve it in their own
        client, and sees the threshold, the wells and whether the counts there now can be brought back. Only that answer counts:
        telling this tool that they agreed is not approval. Afterwards draw_plot shows them with the
        setting plotting_metric "smFISH Count". "undo" says whether and how the earlier counts can be had back. It can take two
        minutes. When counting takes longer than a request can wait, nothing is written and the answer says so.
        """
        must_be_approved(approval, "agree", "count")
        return said(await ask("save_spot_counts", channel=channel, threshold=threshold, plan_id=counts_shown[(channel, threshold)],
                              approved=True))

    save_spot_counts.__annotations__["approval"] = Annotated[ElicitationResult[CountsApproval], Resolve(by_window_too(ask_about_the_counts))]
    tool(save_spot_counts, CHANGES_SAVED)

    async def set_nanowell_anchor(
        well: Annotated[str | None, Field(description="The well.")] = None,
        timepoint_h: Annotated[float | None, Field(description="The timepoint in hours.")] = None,
        name: Annotated[str | None, Field(description="The name under the square in nanowell_anchor_view's picture.")] = None,
        x_um: Annotated[float | None, Field(description="Instead of a name: the middle of the square, in the picture's um.")] = None,
        y_um: Annotated[float | None, Field(description="The same, downwards.")] = None,
        clear: Annotated[bool, Field(description="Take the anchor of this well and timepoint away.")] = False,
        replace_the_persons: Annotated[bool, Field(
            description="Replace or clear an anchor a person set. Only when the person asked for just that.")] = False,
        restore: Annotated[SavedAnchor | None, Field(
            description="The \"before\" of an earlier answer, unchanged: puts that anchor back. With nothing else.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Mark a nanowell array's central square at one timepoint, for the next run to count addresses from.

        Set one only when you have seen the square itself in nanowell_anchor_view's picture of this very timepoint. When it is not
        clearly visible, leave the timepoint as it is and tell the person which one. An anchor changes no image and no result
        until plan_run with rerun_for_anchors is started. "choice" says how far your choice is from what the run took for the
        square, and whether the well's other timepoints agree. A disagreement with the run alone is what an anchor is for;
        tell the person of any other. "before" puts things back by restore.
        """
        return said(await ask("set_nanowell_anchor", well=well, timepoint_h=timepoint_h, name=name, x_um=x_um, y_um=y_um, clear=clear,
                              replace_the_persons=replace_the_persons, restore=restore.model_dump() if restore else None))

    async def save_triage(
        accept: Annotated[list[str], Field(description="Findings the person has seen and finds acceptable: \"finding\" of "
                                                       "qc_triage's rows. Their cells still count.")] = [],
        leave_out: Annotated[list[str], Field(description="Findings whose field is to be left out. Only rows whose "
                                                          "\"the_page_offers\" has exclude_field.")] = [],
        reopen: Annotated[list[str], Field(description="Decided findings to make open again. A field left out counts again.")] = [],
        reason: Annotated[str, Field(description="Why, in the person's words. Needed for leave_out.")] = "",
        restore: Annotated[SavedTriage | None, Field(
            description="The \"before\" of an earlier answer, unchanged: puts every decision back. With nothing else.")] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Record the person's decisions on the QC Triage page of the open dataset. All of a request is saved, or none of it.

        Leaving out a field takes its cells out of every plot, test and export, the person's too. So list the findings, say
        which you would leave out and why, look at a flagged field with field_image if in doubt, and save only what the person
        agreed to. Never leave out a field because of the result it gives. No image or measurement is deleted. Keep "before":
        passing it back as restore undoes the change exactly.
        """
        return said(await ask("save_triage", accept=accept, leave_out=leave_out, reopen=reopen, reason=reason,
                              restore=restore.model_dump() if restore else None))

    tool(save_triage, CHANGES_SAVED)

    async def save_nanowell_settings(
        kind: Annotated[NanowellKind, Field(description="Which of the page's pictures or tests the settings are of, as in "
                                                        "list_settings.")] = "Nanowells",
        settings: Annotated[dict[str, SettingValue], Field(
            description="What to set, by the names list_settings gives for this kind. What a tool has an argument for goes here too, "
                        'by the name "set_by_a_field" gives: metric, channel, axis.')] = {},
        restore: Annotated[SavedNanowellSettings | None, Field(
            description='The "before" of an earlier answer, unchanged: puts the page back. With nothing else.')] = None,
    ) -> Annotated[CallToolResult, Answer]:
        """Change how the Nanowells page opens for the open dataset. Only when the person asked to keep settings there.

        This writes to the dataset, and the person sees it in All-Well. A figure or test you ask for takes nothing from the page:
        give its settings with it. "changes" states what is different, and "before" what was there: keep it, since passing it
        back as restore undoes the change. The page's Subset is the person's to change, and
        save_cell_rules saves the quality filters.
        """
        return said(await ask("save_nanowell_settings", kind=kind, settings=settings,
                              restore=restore.model_dump() if restore else None))

    tool(save_nanowell_settings, CHANGES_SAVED)
    tool(set_nanowell_anchor, CHANGES_SAVED)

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
