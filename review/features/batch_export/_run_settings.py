"""The shared settings one export run draws with: the state as it was when the run started.

A run draws on a worker thread while the window stays live, and the collectors and renderers it reuses read the shared
state themselves. :func:`copy_run_settings` takes a copy on the GUI thread as the run starts, and
:func:`run_settings_shown` shows that copy to the worker alone for the whole run (``review.domain.thread_scoped``), so
the error band, the per-FOV replicates, the fold-change control, the channel, the cutoffs, the floors, the selections
and the well labels of the last group are those of the first.

The per-cell tables are not copied: a pass that rewrites their verdict columns is not a setting, and it is read as it
stands.
"""
from __future__ import annotations

import copy
from contextlib import contextmanager

from review.domain import thread_scoped


def copy_run_settings(ctx) -> list[tuple[object, dict]]:
    """``(state object, {name: its value now})`` for each state object a run reads. On the GUI thread."""
    state = ctx.state
    held = (state.plot, state.selection, state.channel, state.cell_gating, state.cell_sets, state.scatter,
            state.dataset)
    # One memo for the lot, so a value two of them share is still one value in the copy.
    memo: dict = {}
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
