"""The tools that read a plate map, and those that write a report or change what the open dataset has saved."""

from __future__ import annotations

from typing import Annotated, Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.resolve import AcceptedElicitation, Elicit, ElicitationResult, Resolve
from mcp.types import CallToolResult
from pydantic import Field

from agent.mcp_server.schemas import (
    Answer,
    Cells,
    CellRules,
    CountsApproval,
    FigureGroups,
    Gate,
    GateChange,
    Group,
    NanowellRules,
    PlateMapProposal,
    Ratio,
    RatioChange,
    RenameGroup,
    ReplaceReport,
    SavedAnchor,
    SavedCellRules,
    SavedDefinitions,
    SavedNanowellSettings,
    SavedRatios,
    SavedTriage,
    SetVariable,
    SettingValue,
    rules,
)
from agent.mcp_server.questions import counts_question, replace_question
from agent.mcp_server.tools import kit as kit_module
from agent.mcp_server.tools.kit import (
    ADDS_TO_SAVED,
    CHANGES_SAVED,
    STARTS_WRITING,
    Kit,
    _about,
    by_window_too,
    can_ask,
    must_be_able_to_ask,
    must_be_approved,
    said,
    why_not_approved,
)
from agent.protocol import BatchKind, NanowellKind, ReplicateUnit


def add(kit: Kit) -> None:
    ask, tool = kit.ask, kit.tool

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
        if not (can_ask(ctx) or kit_module.WINDOWS and not kit_module.WINDOWS.cannot):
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
