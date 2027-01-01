"""The shared settings one export run draws with: the state as it was when the run started.

A run draws on a worker thread while the window stays live, and the collectors and renderers it reuses read the shared
state themselves. :func:`copy_run_settings` takes a copy on the GUI thread as the run starts, and
:func:`run_settings_shown` shows that copy to the worker alone for the whole run (``review.domain.thread_scoped``), so
the error band, the per-FOV replicates, the fold-change control, the channel, the cutoffs, the floors, the selections
and the well labels of the last group are those of the first.

Which cells are counted is not held: the verdict columns live on the frames in the row cache, which the window draws
from, so they are judged by the window's state whichever thread reads a well (``thread_scoped.live_state``).
:func:`cells_counted` is what a run compares at its start and its end, so that it can say they changed.
"""
from __future__ import annotations

import copy
from contextlib import contextmanager

from review.core.cell_sets import excluded_cells
from review.domain import thread_scoped
from review.domain.qc_params import get_qc_params


def copy_run_settings(ctx) -> list[tuple[object, dict]]:
    """``(state object, {name: its value now})`` for each state object a run reads. On the GUI thread."""
    state = ctx.state
    held = (state.plot, state.selection, state.channel, state.cell_gating, state.cell_sets, state.scatter,
            state.dataset, state.feature_slice("response"))
    # One memo for the lot, so a value two of them share is still one value in the copy. A saved cell set is frozen,
    # its cells with it, so the copy holds the sets themselves: a large one would stall the window.
    saved = state.cell_sets.sets if state.cell_sets is not None else ()
    memo: dict = {id(cell_set): cell_set for cell_set in saved}
    values = [(obj, {name: copy.deepcopy(getattr(obj, name), memo) for name in type(obj).THREAD_SCOPED})
              for obj in held if thread_scoped.supports(obj)]
    # A gate being drawn or dragged on the Scatter page suspends *Plot only cells inside the gates* for that page; a
    # figure of the run takes whether one was when it started. Not copied: the edit holds the page's own handles.
    drawing = ctx.runtime.scatter
    if thread_scoped.supports(drawing):
        values.append((drawing, {"gate_draw_mode": drawing.gate_draw_mode, "gate_edit": drawing.gate_edit}))
    return values


@contextmanager
def run_settings_shown(held):
    """Show the calling thread the values of :func:`copy_run_settings` for the block."""
    if not held:
        yield
        return
    (obj, values), rest = held[0], held[1:]
    with thread_scoped.scoped(obj, **values), run_settings_shown(rest):
        yield


def cells_counted(ctx) -> dict[str, object]:
    """What decides which cells are counted, as the window has it now, whichever thread asks. The verdict columns
    these write are not held for a run, so a run compares this at its start and its end and says what changed."""
    with thread_scoped.live_state():
        state = ctx.state
        cell_sets, gating, qc = state.cell_sets, state.cell_gating, state.qc
        return {
            "saved cells left out": excluded_cells(ctx) if cell_sets is not None else None,
            "chosen fields": None if gating is None else copy.copy(gating.fov_selection),
            "gating": None if gating is None else copy.deepcopy(gating.applied_gating),
            # Read through the accessor, which seeds them: a first read during a run is not a change.
            "QC limits": None if qc is None else copy.deepcopy(get_qc_params(ctx)),
            "excluded fields": copy.deepcopy(state.dataset.field_exclusions),
            "crop": state.dataset.crop_region,
        }


def cells_counted_changes(ctx, at_start: dict[str, object]) -> list[str]:
    """The names of what :func:`cells_counted` reports differently now from *at_start*."""
    now = cells_counted(ctx)
    return [name for name, value in at_start.items() if now[name] != value]

