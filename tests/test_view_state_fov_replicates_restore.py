"""Regression: the FOV-spread toggle must persist across a dataset reopen.

``use_fov_replicates`` (the "FOV" toggle on Line Graphs / Bar Plots) was not
captured in the view-state snapshot, so reopening a dataset always reverted it
to off. This drives the real snapshot → restore round-trip on a loaded app.
"""
from __future__ import annotations

import pytest

from review.core import view_state_controller as view_state

pytestmark = pytest.mark.qt


def test_use_fov_replicates_round_trips(loaded_app):
    app = loaded_app

    app._app_state.plot.use_fov_replicates = True
    snap = view_state.snapshot(app._ctx)
    assert snap["use_fov_replicates"] is True

    # Simulate a fresh open where the toggle starts off, then restore.
    app._app_state.plot.use_fov_replicates = False
    view_state.restore(app._ctx, snap)
    assert app._app_state.plot.use_fov_replicates is True

    # And the off state round-trips too.
    snap_off = view_state.snapshot(app._ctx)
    assert snap_off["use_fov_replicates"] is True
    app._app_state.plot.use_fov_replicates = False
    snap2 = view_state.snapshot(app._ctx)
    view_state.restore(app._ctx, snap2)
    assert app._app_state.plot.use_fov_replicates is False


def test_the_choice_belongs_to_the_dataset_it_was_made_on(loaded_app, tmp_path):
    """A field-counting dataset, then one with nothing saved, then the first again, each opened as a person opens it.

    The wrong implementation this fails: the unit staying as the previous dataset left it, so the second plate's n, error
    bars and p-values count fields nobody chose there."""
    from tests.fixtures.mini_dataset import build_mini_dataset

    app = loaded_app
    ctx = app._ctx
    plot = ctx.state.plot
    first, second, older = (build_mini_dataset(tmp_path / n, n_fovs=2) for n in ("first", "second", "older"))
    # Saved by a version that had no such setting: a view that says nothing about it is not a choice of fields.
    (older / "persistence.json").write_text('{"schema_version": 1, "view_state": {"show_legend": true}}')
    shown = []
    ctx.runtime.fov.observers.append(shown.append)

    app._load_path(first)
    plot.use_fov_replicates = True
    app._load_path(second)
    assert plot.use_fov_replicates is False
    assert shown[-1] is False, "the controls on screen say wells too"

    app._load_path(first)
    assert plot.use_fov_replicates is True and shown[-1] is True, "the dataset it was chosen on keeps it"
    app._load_path(first)
    assert plot.use_fov_replicates is True, "opening it again does not lose it"

    app._load_path(older)
    assert plot.use_fov_replicates is False
