"""Every plot says what the Z-stack data it draws was measured on, off the canvas (row R13, §6.4 rule 7).

The line is one sentence built in one function (``review.domain.z_view.measured_on_sentence``, read off ctx by
``review.core.z_note.measured_on_line``), shown by the Plotting band's help row for every leaf and written into the note
saved with a plot. The band is built once for every leaf, so the roster of leaves is the feature registry's and no test
here (or module) writes a list of tab titles.
"""

from __future__ import annotations

import types

import pytest

from review.core.z_note import measured_on_line
from review.domain.z_view import measured_on_sentence

Z_MAX = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11))}


@pytest.mark.parametrize(("z", "acquisition", "expected"), [
    pytest.param(Z_MAX, None, "Measured on: max projection (11 planes)", id="max over every plane"),
    pytest.param({"handling": "mean", "planes_total": 11, "plane_indices": [2, 4, 6]}, None,
                 "Measured on: mean projection (planes 3, 5, 7 of 11)", id="a subset says which planes"),
    pytest.param({"handling": "best_focus", "planes_total": 11}, None,
                 "Measured on: best-focus plane of each field (11 planes)", id="best focus"),
    pytest.param({"handling": "plane", "plane_index": 5, "planes_total": 11}, None,
                 "Measured on: plane 6 of 11", id="one plane is a 1-based number"),
    pytest.param({"handling": None}, {"timepoints": {"0": {"z_import": "max_projection", "z_planes": 11}}},
                 "Measured on: max projection at import (11 planes)", id="stacks collapsed by the converter"),
    pytest.param({"handling": None}, None, "", id="a legacy dataset says nothing"),
    pytest.param(None, None, "", id="no z block says nothing"),
])
def test_measured_on_line(z, acquisition, expected):
    assert measured_on_sentence(z, acquisition) == expected


def test_the_line_reuses_pipeline_infos_words():
    """The handling's words are the Pipeline info row's own, so the two surfaces cannot name it differently."""
    from review.domain.z_view import pipeline_info_z_rows

    row = dict(pipeline_info_z_rows(Z_MAX, None))["Measured on"]
    assert measured_on_sentence(Z_MAX, None).startswith(f"Measured on: {row.lower()}")


def _ctx(z, data_dir=None):
    info = {} if z is None else {"z": z}
    return types.SimpleNamespace(state=types.SimpleNamespace(
        dataset=types.SimpleNamespace(data_dir=data_dir, pipeline_info=info, well_paths={"A01": "x"})))


def test_measured_on_line_is_read_off_the_loaded_dataset():
    assert measured_on_line(_ctx(Z_MAX)) == "Measured on: max projection (11 planes)"
    assert measured_on_line(_ctx(None)) == ""


def test_the_saved_note_carries_the_line():
    from review.features.saved_plots.collect import build_summary

    line = "Measured on: max projection (11 planes)"
    with_z = build_summary("Heat Map", {"active_channel": "GFP", "active_metric": "Mean", "z_measured_on": line}, {})
    without = build_summary("Heat Map", {"active_channel": "GFP", "active_metric": "Mean"}, {})
    assert line in with_z.splitlines()
    assert "Measured on" not in without


def test_capture_params_stores_the_line_and_a_2d_dataset_stores_none(shell_ctx):
    from review.features.saved_plots.collect import capture_params

    ctx, _window = shell_ctx
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "z": Z_MAX}
    params, _ = capture_params(ctx, "Heat Map")
    assert params["z_measured_on"] == "Measured on: max projection (11 planes)"
    ctx.state.dataset.pipeline_info = {k: v for k, v in ctx.state.dataset.pipeline_info.items() if k != "z"}
    params, _ = capture_params(ctx, "Heat Map")
    assert "z_measured_on" not in params


def test_every_plotting_leaf_shows_the_line(shell_ctx):
    """The band's line follows ``observation_band.refresh`` for each leaf the registry declares, 2-D datasets hiding it."""
    from review.core import observation_band as ob
    from review.core.plotting_band import build_z_line
    from widgets.control_band import ControlBand

    ctx, _window = shell_ctx
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "z": Z_MAX}
    band = ControlBand()
    label = build_z_line(ctx, band)       # the band owns the label; keep it alive
    leaves = list(ctx.features.sub_leaves("Plotting"))
    assert leaves, "no Plotting leaves registered"
    missing = []
    for title in leaves:
        label.setVisible(False)
        label.setText("")
        ob.refresh(ctx, title)
        if label.isHidden() or label.text() != "Measured on: max projection (11 planes)":
            missing.append(title)
    assert not missing, f"leaves whose band lacks the Z line: {missing}"
    ctx.state.dataset.pipeline_info = {k: v for k, v in ctx.state.dataset.pipeline_info.items() if k != "z"}
    ob.refresh(ctx, leaves[0])
    assert label.isHidden() and label.text() == ""


def test_the_canvas_is_untouched(shell_ctx):
    """The footer every cell plot carries is not where the line goes: a stack dataset's figure holds no ``Measured on``."""
    from matplotlib.figure import Figure

    from review.core.observation_band import stamp_cells_footer

    ctx, _window = shell_ctx
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "z": Z_MAX}
    fig = Figure()
    fig.add_subplot(111)
    stamp_cells_footer(ctx, fig, list(ctx.state.dataset.well_paths)[:2])
    assert not [t.get_text() for t in fig.texts if "Measured on" in t.get_text()]


def test_the_real_band_builds_the_line(loaded_app):
    """Through the app's own band builder (``centre_view``): the label exists, sits in the shared help row, and shows."""
    from review.core import observation_band as ob

    ctx = loaded_app._ctx
    label = ctx.widgets.get("_plotting_z_line")
    assert label.parentWidget() is ctx.widgets.get("_plotting_notes")
    assert label.isHidden()                       # the mini dataset is 2-D
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "z": Z_MAX}
    ob.refresh_current(ctx)
    assert not label.isHidden() and label.text() == "Measured on: max projection (11 planes)"
