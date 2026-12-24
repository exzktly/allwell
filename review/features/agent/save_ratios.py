"""Changes to the open dataset's ratios (the ``agent.save_ratios`` service): what the Ratios page's table and *Apply* do.

Only the ``ratios`` section of ``persistence.json`` is written, and only while it holds what was read when the dataset was
opened. The app's own loader then reads it back (``persistence/ratios``), as a load does, so a figure or test of this
session has the ratio at once. The entries nobody named stay as the file has them.

``RatioMetric.made_by`` marks a ratio as an agent's, and only one with that mark is changed or removed here. ``restore``
keeps to that too: it puts an earlier answer's ``before`` back, unless the person's ratios are others by now.

The page renames nothing else when a ratio is renamed or removed, and neither does this. A cutoff saved for the old name
stays under it, and the answer's ``still_named_elsewhere`` says so.
"""

from __future__ import annotations

import copy
from dataclasses import replace

from agent import open_windows
from agent.protocol import Ratio, RatioChange, Refused, SavedRatios, SaveRatios, in_any_case, jsonable, need
from review.core.channel_state_controller import ratio_label_for
from review.data.data_loading import df_included_mask, resolve_value_series
from review.data.plate_scan import every_well
from review.domain.ratio_models import (
    EPSILON_MAX,
    EPSILON_PLACES,
    MADE_BY_AGENT,
    RATIO_METRICS,
    RATIO_PREFIX,
    RatioMetric,
    named_once,
    ratios_from_dict,
    ratios_to_dict,
)
from review.persistence import _doc
from review.persistence import ratios as ratios_io
from review.persistence.checked_update import ABSENT, ChangedUnderneath, replace_blocks

from ._cutoffs import on_in_words, own_cutoff
from .save_groups import _texts

BLOCK = "ratios"


def save_ratios(ctx, params: SaveRatios) -> dict:
    """Make the changes *params* asks for and answer with ``before``, ``after`` and what each ratio now is, or :class:`Refused`."""
    before = _as_read(ctx)
    after = _restored(before, params) if params.restore is not None else _edited(ctx, params, before)
    was = {r.name: r for r in ctx.state.channel.ratio_metrics}
    named_before = _names(ctx)
    path = _write(ctx, before, after)
    ctx.state.dataset.persistence_doc = None   # read again from the file
    ratios_io.load_from_data_dir(ctx)
    now = {r.name: r for r in ctx.state.channel.ratio_metrics}
    return jsonable({
        "saved_to": str(path), "before": before, "after": after,
        "ratios": [_about(ctx, r) for name, r in now.items() if was.get(name) != r],
        "no_longer_there": [name for name in was if name not in now],
        "still_named_elsewhere": _named_elsewhere(ctx, named_before - _names(ctx)), "note": open_windows.SAVED})


# ── the file ───────────────────────────────────────────────────────────────

def _as_read(ctx) -> SavedRatios:
    """The dataset's ratios as this process read them."""
    doc, dataset = _doc.read(ctx.state), ctx.state.dataset
    if dataset.persistence_doc_foreign or dataset.persistence_doc_degraded:
        raise Refused("This dataset's persistence.json cannot be read by this version of All-Well, so nothing can be saved in it.")
    path = _doc.path_for(ctx.state)
    if not path.exists() and any((path.parent / name).exists() for name in _doc.LEGACY_SIDECARS):
        raise Refused("This dataset's settings are saved in an older form that this request cannot edit. Opening it in All-Well "
                      "brings them up to date.")
    return SavedRatios(str(dataset.data_dir), copy.deepcopy(doc.get(BLOCK)))


def _write(ctx, before: SavedRatios, after: SavedRatios):
    open_windows.refuse_if_open(ctx.state.dataset.data_dir)
    path = _doc.path_for(ctx.state)
    was, now = ({BLOCK: ABSENT if side.ratios is None else side.ratios} for side in (before, after))
    if not path.exists():
        now = {"schema_version": _doc.SCHEMA_VERSION, **now}
    try:
        replace_blocks(ctx, path, now, was, create_missing=True)
    except ChangedUnderneath as exc:
        raise Refused("The dataset's ratios were changed by another program since it was opened here, so nothing was saved. "
                      "Open the dataset again and look at them first.") from exc
    except OSError as exc:
        raise Refused(f"The ratios could not be saved, and nothing was changed: {exc}") from exc
    return path


# ── the change ─────────────────────────────────────────────────────────────

def _restored(before: SavedRatios, params: SaveRatios) -> SavedRatios:
    if params != SaveRatios(restore=params.restore):
        raise Refused("restore puts back everything as it was, so it cannot be combined with another change.")
    want = params.restore
    if want.dataset != before.dataset:
        raise Refused(f"restore holds the ratios of {want.dataset}, and the dataset that is open is {before.dataset}.")
    if want.ratios is None:
        entries = None
    else:
        # A number that went through a client may come back as 1 for 1.0, and the file has the latter.
        held = before.ratios or []
        entries = [next((e for e in held if e == entry), None) or _with_a_float(entry) for entry in want.ratios]
        ours = [e for e in entries if _is_ours(e)]
        try:
            whole = ratios_to_dict(ratios_from_dict(ours)) == ours and named_once(ratios_from_dict(entries)) is not None
        except ValueError:
            whole = False
        if not whole:
            raise Refused("restore is not the before of an earlier answer: its ratios are not as All-Well saves them.")
    if _theirs(entries) != _theirs(before.ratios):
        raise Refused("The person's own ratios are not what they were at that answer, and restore would change them, so nothing "
                      "was put back. Change or remove the ratios an agent made by name instead.")
    return SavedRatios(before.dataset, copy.deepcopy(entries))


def _with_a_float(entry: dict) -> dict:
    return {**entry, "epsilon": float(entry["epsilon"])} if type(entry.get("epsilon")) is int else entry


def _is_ours(entry) -> bool:
    return isinstance(entry, dict) and entry.get("made_by") == MADE_BY_AGENT


def _theirs(entries: list | None) -> list:
    return [e for e in entries or [] if not _is_ours(e)]


def _edited(ctx, params: SaveRatios, before: SavedRatios) -> SavedRatios:
    if params == SaveRatios():
        raise Refused("Nothing was asked for: give a ratio to add, change or remove, or restore an earlier answer's before.")
    changes, gone = {c.name: c for c in params.change}, set(params.remove)
    if len(changes) < len(params.change) or len(gone) < len(params.remove) or gone & changes.keys():
        raise Refused("A ratio is named twice in change and remove. Say once what becomes of it.")
    held = {r.name: r for r in ctx.state.channel.ratio_metrics}
    ours = [name for name, r in held.items() if r.made_by == MADE_BY_AGENT]
    for name in [*changes, *params.remove]:
        need(name, list(held), "ratio")
        if name not in ours:
            raise Refused(f"The ratio {name!r} is the person's, and only they can change or remove it, on All-Well's Ratios "
                          f"page. Made by an agent: {', '.join(ours) or 'none'}.", ours)
    entries = []
    for entry in before.ratios or []:
        name = str(entry.get("name", "")).strip() if isinstance(entry, dict) else None
        if name in gone:
            continue
        entries.append(_checked(ctx, _changed(held[name], changes[name])).to_dict() if name in changes else entry)
    entries += [_checked(ctx, _made(ratio)).to_dict() for ratio in params.add]
    try:
        named_once(ratios_from_dict(entries))
    except ValueError as exc:
        raise Refused(f"{exc}. Each ratio needs a name of its own.", list(held)) from exc
    return SavedRatios(before.dataset, entries)


def _made(asked: Ratio) -> RatioMetric:
    return RatioMetric(asked.name.strip(), asked.numerator, asked.numerator_metric, asked.denominator, asked.denominator_metric,
                       asked.epsilon, made_by=MADE_BY_AGENT)


def _changed(was: RatioMetric, asked: RatioChange) -> RatioMetric:
    given = {"name": None if asked.new_name is None else asked.new_name.strip(),
             "numerator_channel": asked.numerator, "numerator_metric": asked.numerator_metric,
             "denominator_channel": asked.denominator, "denominator_metric": asked.denominator_metric, "epsilon": asked.epsilon}
    new = replace(was, **{key: value for key, value in given.items() if value is not None})
    if new == was:
        raise Refused(f"The ratio {was.name!r} is like that already, so there is nothing to change.")
    return new


def _checked(ctx, ratio: RatioMetric) -> RatioMetric:
    """*ratio* as the page's row would hold it, or :class:`Refused` for what the page has no place for."""
    if not ratio.name:
        raise Refused("A ratio needs a name.")
    if ratio.name.startswith(RATIO_PREFIX):
        raise Refused(f"Give a ratio's name without {RATIO_PREFIX!r}, which All-Well puts before it by itself.")
    channels = list(ctx.state.channel.fluor_channels)
    columns = {c for s in ctx.state.dataset.summaries.values() for c in s.columns}
    halves = {}
    for half in ("numerator", "denominator"):
        asked = getattr(ratio, f"{half}_channel")
        channel = in_any_case(asked, channels) or need(asked, channels, "channel")
        metric = getattr(ratio, f"{half}_metric")
        need(metric, RATIO_METRICS, "ratio metric")
        # The page lets it through, and no cell then has a value.
        if f"{channel}_{metric}" not in columns:
            there = [m for m in RATIO_METRICS if f"{channel}_{m}" in columns]
            raise Refused(f"No cell of this dataset has a {metric} of {channel}, so the ratio would have no value. Measured for it: "
                          f"{', '.join(there) or 'none'}.", there)
        halves[f"{half}_channel"] = channel
    if not 0 <= ratio.epsilon <= EPSILON_MAX or round(ratio.epsilon, EPSILON_PLACES) != ratio.epsilon:
        raise Refused(f"epsilon is a number from 0 to {EPSILON_MAX:g} with at most {EPSILON_PLACES} decimals, as on the Ratios page.")
    return replace(ratio, **halves, epsilon=float(ratio.epsilon))


# ── the answer ─────────────────────────────────────────────────────────────

def _about(ctx, ratio: RatioMetric) -> dict:
    """What *ratio* is, how many of the counted cells have no value for it, and where its ON cutoff is."""
    key = ratio.key()

    def count(rows) -> tuple[int, int]:
        counted = df_included_mask(rows).astype(bool)
        return int(counted.sum()), int((resolve_value_series(rows, key, {key: ratio}).isna() & counted).sum())

    params = (ratio.numerator_col(), ratio.denominator_col(), float(ratio.epsilon))
    found = every_well(ctx, "agent_ratio_values", params, count, columns=set(params[:2])).values()
    cells, without = (sum(n) for n in zip(*found, strict=True)) if found else (0, 0)
    said = [f"{without} of the {cells} cells that count, over all wells and timepoints, have no value for it."]
    if without:
        said.append("A cell has none where one of the two was not measured" + (
            "." if ratio.epsilon else ", or where the denominator is 0: an epsilon above 0 would keep the latter."))
    cutoff, on = on_in_words(ctx, key, "")
    if own_cutoff(ctx, key) is None:
        on.append("Of a ratio near 1, almost no cell is ON at that cutoff. save_cell_rules saves another one, in on_cutoffs "
                  f"under {key!r}.")
    return {"name": ratio.name, "channel": key, "label": ratio_label_for(ctx, ratio), "made_by_agent": ratio.made_by == MADE_BY_AGENT,
            "is": f"{ratio.numerator_col()} / " + (
                f"max({ratio.denominator_col()}, {ratio.epsilon:g})" if ratio.epsilon else ratio.denominator_col()),
            "cells": cells, "cells_without_a_value": without, "on_cutoff": cutoff, "in_words": [*said, *on]}


def _names(ctx) -> set[str]:
    """What the dataset's settings can name a ratio by: its key, and the label the pages' lists show."""
    return {name for r in ctx.state.channel.ratio_metrics for name in (r.key(), ratio_label_for(ctx, r))}


def _named_elsewhere(ctx, gone: set[str]) -> list[dict]:
    """The saved settings that name a ratio by a name none has any more. A saved plot keeps its own, so none is looked at."""
    doc = {key: value for key, value in _doc.read(ctx.state).items() if key not in (BLOCK, "saved_plots")}
    doc["cell_gating"] = ctx.state.cell_gating.sidecar_seen
    return [{"name": name, "in": where} for name in sorted(gone) if (where := [k for k, value in doc.items() if name in _texts(value)])]
