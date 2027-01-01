"""What the open dataset holds, in the names every other agent method takes (the ``agent.describe`` service).

Read from the app's own state after the load, never from the files again, so what is described is what a plot would use:
the wells that loaded, the gates in force, the groups as they stand. Two rules:

* **None is stated, never left out.** A dataset with no gates answers ``gates: []``, and one whose completeness was never
  recorded answers ``complete: null`` with the reason, so neither reads as a question this did not look at.
* **What excludes cells is in two lists.** ``gates`` are the person's choices on this dataset. ``quality_filters`` are the
  measurement-quality rules, one of which (cells the image border cuts) is on by default. A plot obeys both.

Qt-free.
"""

from __future__ import annotations

from agent import open_windows
from pipeline import completeness
from pipeline.shape_features import BORDER_COLUMN
from review.core.channel_state_controller import metric_options, ratio_label_for
from review.domain.cutoffs import get_all_fluor_gates, on_cutoff_for_column
from review.data.data_loading import get_timepoints_with_rows
from review.data.metric_labels import METRIC_LABEL_TO_KEY, SMFISH_SPOTS3D_SUFFIX, SMFISH_SUFFIX
from review.domain.channel_roles import phase_channel
from review.domain.dataset_name import dataset_display_name, dataset_folder
from review.domain.gating_state import DEFAULT_THRESH_COUNT_ON
from review.domain.qc_params import dataset_size_unit, is_nanowell_run
from review.domain.ratio_models import MADE_BY_AGENT
from review.domain.sample_variables import unassigned_wells, wells_with_value
from review.domain.size_classes import shape_column_label
from review.domain.time_rescale import rescale_for, stated
from util.fov import sort_key as fov_sort_key

from ._cutoffs import own_cutoff, ratio_keys, starting_cutoff


def describe(ctx, _params=None) -> dict:
    """Everything an agent needs to name before it asks for anything else."""
    dataset = ctx.state.dataset
    wells = sorted(dataset.well_paths)
    complete, note = _completeness(dataset.pipeline_info or {})
    return {
        "path": str(dataset_folder(dataset.data_dir)),
        "results": str(dataset.data_dir),
        "name": dataset_display_name(dataset.data_dir),
        "open_in_a_window": open_windows.seen(dataset.data_dir),
        "wells": wells,
        "cells": sum(s.n_rows for s in dataset.summaries.values()),
        "channels": _channels(ctx),
        "timepoints_h": get_timepoints_with_rows(ctx),
        "time_correction": stated(get_timepoints_with_rows(ctx), rescale_for(ctx.state.plot)),
        "fields_per_well": {w: sorted(dataset.summaries[w].fovs, key=fov_sort_key) for w in wells},
        "groups": _groups(ctx, wells),
        "well_labels": dict(sorted((dataset.well_labels or {}).items())),
        "variables": _variables(ctx, wells),
        "gates": _gates(ctx),
        "gates_not_used": _unused_gates(ctx),
        "size_classes": _size_classes(ctx),
        "quality_filters": _quality_filters(ctx),
        "cutoffs": _cutoffs(ctx),
        "replicate_unit": "field" if ctx.state.plot.use_fov_replicates else "well",
        "complete": complete,
        "complete_note": note,
        "saved_plots": [{"id": r.id, "title": r.title, "kind": r.tab, "saved_by_agent": r.saved_by == "agent"}
                        for r in ctx.features.query("saved_plots.gallery", ctx, default=[])],
        "nanowells": _nanowells(ctx),
        "tracks": ctx.features.query("agent.tracks_described", ctx, default=None)
                  or {"wells": None, "note": "This build of All-Well has no Tracking page, so whether cells were tracked is not said."},
        "notices": _notices(dataset),
    }


# ── what was measured ────────────────────────────────────────────────────────
def _channels(ctx) -> list[dict]:
    """Every value a plot can be drawn of. ``name`` is what the other methods take; ``label`` is what a figure writes.

    A phase image is measured like the others, and its brightness is not fluorescence, so it has a kind of its own."""
    channel = ctx.state.channel
    columns = {c for s in ctx.state.dataset.summaries.values() for c in s.columns}
    phase = phase_channel(ctx.state.dataset.pipeline_info or {})
    out = []
    for name in channel.fluor_channels:
        keys = [METRIC_LABEL_TO_KEY[o.value] for o in metric_options(ctx, channel_entry=name.upper(), smfish_channel=name)
                if o.enabled]
        # The app's Property list offers every intensity metric; a table that lacks one draws nothing for it.
        out.append({"name": name, "label": name.upper(), "kind": "phase" if name == phase else "fluorescence",
                    "metrics": [k for k in keys if f"{name}_{k}" in columns]})
    out += [{"name": r.key(), "label": ratio_label_for(ctx, r), "kind": "ratio", "metrics": [],
             "made_by_agent": r.made_by == MADE_BY_AGENT}
            for r in channel.ratio_metrics]
    out += [{"name": c, "label": shape_column_label(c), "kind": "shape", "metrics": []} for c in channel.shape_features]
    return out


def _completeness(info: dict) -> tuple[bool | None, str]:
    """Whether the plate was recorded complete, and the sentence saying so. ``None``: nobody recorded it."""
    record = info.get("run_check")
    if not isinstance(record, dict) or not record:
        return None, "No completeness record: whether every field was measured is not known."
    if record.get("skipped"):
        return None, "The completeness check was turned off for this run, so whether every field was measured is not known."
    totals = record.get("totals") or {}
    done, total = int(totals.get("complete") or 0), completeness.plate_total(totals)
    short = sorted(w for w, r in (record.get("wells") or {}).items() if r.get("health") in completeness.NEEDS_ATTENTION)
    note = f"{done} of {total} well(s) were recorded complete."
    if short:
        note += f" Not complete: {', '.join(short)}."
    if completeness.unreadable_note(totals):
        note += f" {completeness.unreadable_note(totals)}."
    if record.get("partial_scan"):
        note += " The check itself stopped before the last well."
    if record.get("ended_early"):
        note += " The run stopped before its end."
    whole = not (short or totals.get("unreadable") or record.get("partial_scan") or record.get("ended_early"))
    # A record of no wells, or of wells with nothing expected, has found nothing complete.
    return whole and done > 0, note


# ── how the person organised it ──────────────────────────────────────────────
def _groups(ctx, wells: list[str]) -> list[dict]:
    """The saved replicate groups, hidden ones said to be. A well a group names but the plate lacks is listed apart."""
    out = []
    for saved in ctx.state.selection.selections:
        named = list(saved.get("wells") or [])
        group = {"name": saved.get("name") or "", "wells": [w for w in named if w in wells]}
        if saved.get("hidden"):
            group["hidden"] = True
        if len(group["wells"]) < len(named):
            group["wells_not_in_dataset"] = [w for w in named if w not in wells]
        out.append(group)
    return out


def _variables(ctx, wells: list[str]) -> list[dict]:
    vset = ctx.state.selection.variables
    return [{"name": v.name, "kind": v.kind, "unit": v.unit,
             "values": [{"label": v.display_label(x.id), "number": x.number,
                         "wells": wells_with_value(vset, v.id, x.id, wells)} for x in v.values],
             "wells_without_a_value": unassigned_wells(vset, v.id, wells)} for v in vset.variables]


# ── which cells count ────────────────────────────────────────────────────────
def _selected_gates(gating, choices: set[str] | None) -> list[dict]:
    """The scatter gates a layer uses; ``None`` means every one (``CellGatingState``)."""
    return [g for g in gating.scatter_gates if choices is None or str(g.get("name") or "") in choices]


def _unused_gates(ctx) -> list[str]:
    """The names of the drawn gates that decide nothing: neither which cells count nor which are ON."""
    gating = ctx.state.cell_gating
    used = [g for on, choices in ((gating.use_scatter_gates, gating.gating_choices), (gating.use_scatter_thresh, gating.thresh_choices))
            if on for g in _selected_gates(gating, choices)]
    return [str(g.get("name") or "unnamed") for g in gating.scatter_gates if g not in used]


def _not_used_in_words(names: list[str]) -> str:
    return (f"{'Gate' if len(names) == 1 else 'Gates'} {', '.join(names)} {'is' if len(names) == 1 else 'are'} drawn on this dataset "
            "and not used.")


def _gates(ctx) -> list[dict]:
    """What the person set on Cell Gating that leaves cells out, as in force: floors do not apply under scatter gates."""
    gating = ctx.state.cell_gating
    out: list[dict] = [{"kind": "fluorescence", "channel": ch, "keeps_above": v}
                       for ch, v in get_all_fluor_gates(ctx).items() if v > 0]
    if gating.use_scatter_gates:
        out += [{"kind": "scatter", "name": str(g.get("name") or ""), "x": g.get("x_col"), "y": g.get("y_col"),
                 "x_range": sorted((g["x0"], g["x1"])), "y_range": sorted((g["y0"], g["y1"]))}
                for g in _selected_gates(gating, gating.gating_choices)]
    if gating.fov_selection is not None:
        out.append({"kind": "fields", "keeps_fields": sorted(gating.fov_selection)})
    return out


def _cutoffs(ctx) -> list[dict]:
    """Per channel and ratio, the value above which a cell counts as ON, from this dataset's own saved cutoffs. ``None`` where
    it saved none: ``app_starts_at`` is then in force, in the window as in every figure and test."""
    gating, channel = ctx.state.cell_gating, ctx.state.channel
    by_gate = [str(g.get("name") or "") for g in _selected_gates(gating, gating.thresh_choices)] \
        if gating.use_scatter_thresh else []
    out = []
    for name in [*channel.fluor_channels, *ratio_keys(ctx)]:
        row = {"channel": name, "on_above": own_cutoff(ctx, name)}
        if row["on_above"] is None:
            row["app_starts_at"] = starting_cutoff(ctx, name)
        if by_gate:
            row["on_inside_gates_instead"] = by_gate
        for held, key, suffix in ((channel.smfish_channels, "spots_on_above", SMFISH_SUFFIX),
                                  (channel.smfish_spots3d_channels, "spots3d_on_above", SMFISH_SPOTS3D_SUFFIX)):
            if name in held:
                cut = on_cutoff_for_column(ctx, name + suffix)
                row[key] = None if cut == DEFAULT_THRESH_COUNT_ON else cut
        out.append(row)
    return out


def _quality_filters(ctx) -> list[str]:
    """The measurement-quality rules leaving cells out, one sentence each; a rule this table has no column for is not in
    force and is not listed."""
    dataset, out = ctx.state.dataset, []
    columns = {c for s in dataset.summaries.values() for c in s.columns}
    qc = ctx.features.query("qc.get_params", ctx, default=None)
    if qc is not None:
        if qc.is_active:
            unit = qc.size_unit or "px"
            bounds = [("area at least {:g} " + unit, qc.min_area), ("area at most {:g} " + unit, qc.max_area),
                      ("solidity at least {:g}", qc.min_solidity), ("region area at most {:g}", qc.max_region_area),
                      ("circularity at least {:g}", qc.min_circularity), ("circularity at most {:g}", qc.max_circularity)]
            out.append(f"Debris gate: keeps cells with {', '.join(t.format(v) for t, v in bounds if v is not None)}.")
        if qc.exclude_border_cells and BORDER_COLUMN in columns:
            out.append("Cells cut by the edge of the image are left out.")
        if qc.exclude_flagged_fields:
            out.append("Fields the run flagged for poor quality are left out.")
        if qc.focus_gate_is_active:
            out.append(f"Cells with an outline focus below {qc.focus_min:g} are left out.")
        if qc.exclude_soft_nanowells and is_nanowell_run(dataset.pipeline_info):
            out.append(f"Cells in a nanowell whose rim is out of focus (below {qc.nanowell_focus_fraction:g} of the well's "
                       "sharp rims) are left out at that timepoint.")
        label = qc.population_label(dataset_size_unit(ctx))
        if label:
            out.append(f"Only cells of the size class {label!r} are kept.")
    if dataset.crop_region is not None:
        out.append(f"Only cells inside the crop {tuple(dataset.crop_region)} (pixels) are kept, on the frames it covers.")
    if dataset.field_exclusions:
        out.append(f"{len(dataset.field_exclusions)} field(s) the person excluded by hand are left out.")
    if ctx.state.cell_sets.exclude:
        out.append(f"The saved cells {ctx.state.cell_sets.exclude!r} are left out.")
    return out


def _size_classes(ctx) -> list[dict]:
    """The kinds of cell the person tells apart by size on Cell Gating, by their own names: a population they speak of may be one."""
    qc = ctx.features.query("qc.get_params", ctx, default=None)
    rule = getattr(qc, "size_classes", None)
    if rule is None or not rule.active():
        return []
    return [{"name": c.label, "size": c.range_text(rule.unit_text)} for c in rule.classes]


def _conditions(figure_text: str) -> str:
    """A subset's conditions without the word a figure puts before them."""
    return figure_text.removeprefix("Subset: ")


def _nanowells(ctx) -> dict | None:
    """The Nanowells page's saved choices, or ``None`` for a run that measured no nanowells. Taken from what is saved:
    how many nanowells a subset keeps needs every well's site table, which nothing here reads."""
    if not is_nanowell_run(ctx.state.dataset.pipeline_info):
        return None
    choices = ctx.features.query("nanowell.scope_choices", ctx, default=None)
    if choices is None:
        # A build without the Nanowells page cannot read them, which is not the same as there being none.
        return {"saved_subsets": None, "active_subset": None, "baseline": None}
    saved = [{"name": r["name"], "conditions": _conditions(r["text"])}
             for r in ctx.features.query("nanowell.saved_subsets", ctx, default=None) or []]
    key = choices["subset"]
    active = next((s for s in saved if s["name"] == key), None)
    if key and active is None:
        active = {"name": None, "conditions": _conditions(ctx.features.query("nanowell.subset_label", ctx, default=""))}
    if active is not None:
        # Nobody may have chosen it: a dataset with nothing saved opens on All-Well's own.
        active = {**active, "app_default": choices["subset_is_default"]}
    return {"saved_subsets": saved, "active_subset": active, "baseline": choices["baseline"],
            "metrics": ctx.features.query("nanowell.metric_names", ctx, default=[])}


def _notices(dataset) -> list[str]:
    """What makes this description, or a number drawn from it, less than it looks."""
    out = []
    if dataset.persistence_doc_foreign:
        out.append("The saved groups, plots and settings were written by a different version of All-Well and could not be "
                   "read, so this describes the dataset without them.")
    elif dataset.persistence_doc_degraded:
        out.append("The file of saved groups, plots and settings could not be read, so this describes the dataset "
                   "without them.")
    doubtful = {w: v.reason for w, v in sorted(dataset.fov_integrity.items()) if not v.trusted}
    if doubtful:
        out.append(f"The field labels of {', '.join(doubtful)} are not reliable, so per-field numbers there are not either: "
                   f"{next(iter(doubtful.values()))}")
    return out
