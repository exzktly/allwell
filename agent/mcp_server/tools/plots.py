"""The tools that draw figures from a dataset and test what they show: plots, statistics, nanowells and tracks."""

from __future__ import annotations

from typing import Annotated, Literal

from mcp.types import CallToolResult
from pydantic import Field

from agent.mcp_server.schemas import (
    MULTIVARIATE_VIEWS,
    SPATIAL_VIEWS,
    Answer,
    ArrayPlace,
    At,
    Cells,
    First,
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
    Projection,
    Rules,
    SavedWindow,
    SettingValue,
    TrackAddress,
    rules,
)
from agent.mcp_server.tools.kit import Kit, said
from agent.protocol import (
    MultivariateView,
    NanowellTestName,
    PlotKind,
    ReplicateUnit,
    SettingsPage,
    SpatialView,
    Statistic,
    TrackingView,
)

def add(kit: Kit) -> None:
    ask, tool, picture = kit.ask, kit.tool, kit.picture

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
