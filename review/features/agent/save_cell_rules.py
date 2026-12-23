"""Changes to what the open dataset has saved on Cell Gating: ON cutoffs, inclusion floors, the drawn gates and their use, the
fields that count, and the quality filters (the ``agent.save_cell_rules`` service).

The rules are those a figure or a test takes for one request (``_cell_rules``), written on the app's state and turned into the
two blocks the app itself would save: ``cell_gating`` in ``pipeline_info.json`` and ``qc_params`` in ``persistence.json``.
Nothing else in either file is touched, and each is written only while it still holds what was read when the dataset was
opened. Both are written or neither is.

``before`` and ``after`` are the two blocks as the files hold them, and ``before`` passed back as ``restore`` puts them back
exactly. Whatever happens, the app's state is what the files say when this returns.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import fields, replace
from pathlib import Path

from agent import open_windows
from agent.protocol import CellRules, Refused, SaveCellRules, SavedCellRules, jsonable
from core.safe import swallowed
from review.core.cell_gating_state import CellGatingState
from review.domain.gating_state import CELL_GATING_KEY, _with_z_provenance
from review.domain.viewer_state import resolve_pipeline_info_path
from review.persistence import _doc, cell_gating, qc_params
from review.persistence.checked_update import ABSENT, ChangedUnderneath, replace_blocks

from . import _cell_rules, _drawn_gates
from .describe import _cutoffs, _gates, _quality_filters

QUALITY_KEY = "qc_params"


def save_cell_rules(ctx, params: SaveCellRules) -> dict:
    """Make the changes *params* asks for and answer with ``before``, ``after`` and what changed, or :class:`Refused`."""
    path = resolve_pipeline_info_path(ctx.state.dataset.data_dir)
    if path is None or not path.is_file():
        raise Refused("This dataset has no pipeline_info.json, which is where All-Well keeps its gates and cutoffs, so none can "
                      "be saved.")
    before = _saved(ctx)
    with _as_the_files_say(ctx):
        if params.restore is not None:
            after, changes, said = _restored(before, params), [], ["The gates, cutoffs and quality filters were put back."]
        else:
            after, changes, said = _edited(ctx, path, params, before)
        open_windows.refuse_if_open(ctx.state.dataset.data_dir)
        _write(ctx, path, before, after)
    return jsonable({
        "saved_to": sorted({str(p) for p, was, now in _parts(ctx, path, before, after) if was != now}),
        "before": before, "after": after, "changes": changes, "in_words": said,
        "now": {"gates": _gates(ctx), "every_drawn_gate": _drawn_gates.every_gate(ctx), "cutoffs": _cutoffs(ctx),
                "quality_filters": _quality_filters(ctx)},
        "note": open_windows.SAVED})


# ── the files ──────────────────────────────────────────────────────────────

def _saved(ctx) -> SavedCellRules:
    """The two blocks as this process read them; ``None`` for one that is not there."""
    return copy.deepcopy(SavedCellRules(str(ctx.state.dataset.data_dir), ctx.state.cell_gating.sidecar_seen or None,
                                        _doc.read(ctx.state).get(QUALITY_KEY)))


def _parts(ctx, path: Path, before: SavedCellRules, after: SavedCellRules) -> list[tuple]:
    return [(path, before.gating, after.gating), (_doc.path_for(ctx.state), before.quality, after.quality)]


def _write(ctx, path: Path, before: SavedCellRules, after: SavedCellRules) -> None:
    done = []
    try:
        for (file, was, now), key in zip(_parts(ctx, path, before, after), (CELL_GATING_KEY, QUALITY_KEY), strict=True):
            if was != now:
                was, now = ({key: ABSENT if v is None else v} for v in (was, now))
                replace_blocks(ctx, file, now, was, create_missing=key == QUALITY_KEY)
                done.append((file, was, now))
    except (ChangedUnderneath, OSError) as exc:
        for file, was, now in done:
            try:
                replace_blocks(ctx, file, was, now)
            except (ChangedUnderneath, OSError) as again:
                swallowed("agent save_cell_rules: the gates were saved and the quality filters were not")
                raise Refused(f"The gates and cutoffs were saved, and the quality filters could not be: {exc}") from again
        if isinstance(exc, ChangedUnderneath):
            raise Refused("The dataset's saved gates, cutoffs or quality filters were changed by another program since it was "
                          "opened here, so nothing was saved. Open the dataset again and look at them first.") from exc
        raise Refused(f"The rules could not be saved, and nothing was changed: {exc}") from exc


@contextmanager
def _as_the_files_say(ctx) -> Iterator[None]:
    """However the block ends, read both blocks back and apply them to the cells."""
    gating = ctx.state.cell_gating
    kept, quality = {f.name: copy.deepcopy(getattr(gating, f.name)) for f in fields(gating)}, _cell_rules.quality_of(ctx)
    wrote = False
    try:
        yield
        wrote = True
    finally:
        if not wrote:
            # Nothing was applied to the cells yet, so the state is all there is to put back.
            for name, value in kept.items():
                setattr(gating, name, value)
            ctx.state.qc.params = quality
        else:
            ctx.state.dataset.persistence_doc = None
            fresh = CellGatingState()
            for name in kept:
                if name not in ("applied_gating", "starting_cutoffs"):
                    setattr(gating, name, getattr(fresh, name))
            cell_gating.reread(ctx)
            qc_params.load_from_data_dir(ctx)
            _cell_rules.reapply(ctx, kept, quality)


# ── the change ─────────────────────────────────────────────────────────────

def _restored(before: SavedCellRules, params: SaveCellRules) -> SavedCellRules:
    if params != SaveCellRules(restore=params.restore):
        raise Refused("restore puts back everything as it was, so it cannot be combined with another change.")
    want = params.restore
    if want.dataset != before.dataset:
        raise Refused(f"restore holds the gates and cutoffs of {want.dataset}, and the dataset that is open is {before.dataset}. "
                      "They are each dataset's own.")
    return copy.deepcopy(want)


def _edited(ctx, path: Path, params: SaveCellRules, before: SavedCellRules) -> tuple[SavedCellRules, list[dict], list[str]]:
    if params == SaveCellRules() or params == SaveCellRules(cells=CellRules()):
        raise Refused("Nothing was asked for: give cells the rules to save, a gate to add, change or remove, or restore an "
                      "earlier answer's before.")
    was, quality_was = cell_gating.live_block(ctx), _cell_rules.quality_of(ctx)
    said = _drawn_gates.edit(ctx, add=params.add_gates, change=params.change_gates, remove=params.remove_gates)
    asked = _cell_rules.put(ctx, params.cells or CellRules(), list(ctx.state.channel.fluor_channels), to_keep=True)
    _need_kept(ctx, params, asked)
    now, after = cell_gating.live_block(ctx), before
    if now != was:
        # The run's record of the Z setting is beside the gates in the file, and the app stamps the block with it.
        block = _with_z_provenance(now, json.loads(path.read_text(encoding="utf-8"))) if now else None
        after = replace(after, gating=block)
    if _cell_rules.quality_of(ctx) != quality_was:
        after = replace(after, quality=qc_params.payload(ctx))
    changes = [{key: row[key] for key in ("rule", "channel", "saved", "value") if key in row} for row in asked.changes]
    return after, changes, said + [row["in_words"] for row in asked.changes]


def _need_kept(ctx, params: SaveCellRules, asked) -> None:
    """Refuse what the app would leave out of the file: a gate no layer uses, and a cutoff that is where the app starts."""
    gating = ctx.state.cell_gating
    if gating.scatter_gates and not (gating.use_scatter_gates or gating.use_scatter_thresh):
        names = ", ".join(repr(_drawn_gates.name_of(g)) for g in gating.scatter_gates)
        raise Refused(f"All-Well keeps a dataset's gates only while one of them is used, so {names} would be lost. Say in cells which "
                      "gates_to_count or gates_to_be_on, or name them in remove_gates.")
    for channel in (params.cells.on_cutoffs if params.cells else {}):
        row = next(r for r in asked.changes if r["rule"] == "on_cutoffs" and r["channel"] == channel)
        if row["value"] is not None and _cell_rules.is_the_starting_cutoff(ctx, channel, row["value"]):
            raise Refused(f"{row['value']:g} is the ON cutoff All-Well starts {channel} at, and a dataset that has it is read as having "
                          "none of its own, so it cannot be saved. It can be given for one figure or test, or save a number beside it.")
