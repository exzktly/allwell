"""The Cell Gating page's fields show the open dataset's own gates and cutoffs, also when it has none.

The fields outlive a dataset, and committing any one of them reads all of them back into the state and into the
dataset's file. A field that kept the previous dataset's cutoff therefore wrote it into the next dataset the first time
anything was committed there: one plate's cutoff decided another plate's ON cells.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402

#: What the page shows for a dataset that has saved nothing (dapi is the segmentation channel).
NO_GATES = {"gfp": "0.0", "mcherry": "0.0", "dapi": "0.0"}
NO_CUTOFFS = {"gfp": "50.0", "mcherry": "50.0", "dapi": "0.0"}
OF_A = {"fluor_gates": {"gfp": 123.0}, "thresh_frac_on": {"gfp": 77.0}, "use_scatter_gates": True}


def _with_gating(folder, block):
    build_mini_dataset(folder)
    sidecar = folder / "pipeline_info.json"
    info = json.loads(sidecar.read_text())
    sidecar.write_text(json.dumps({**info, "cell_gating": block} if block else info))
    return folder


def _shown(ctx):
    rt = ctx.runtime.cell_gating
    return tuple({ch: edit.text() for ch, edit in edits.items()} for edits in (rt.fluor_gate_edits, rt.thresh_frac_edits))


def _saved(folder):
    return json.loads((folder / "pipeline_info.json").read_text()).get("cell_gating")


@pytest.mark.slow
def test_opening_a_dataset_without_cutoffs_takes_the_last_one_s_off_the_page(viewer_app, tmp_path):
    from review.features.home.cell_gating import controller

    a, b = _with_gating(tmp_path / "a", OF_A), _with_gating(tmp_path / "b", None)
    app, ctx = viewer_app, viewer_app._ctx
    app._load_path(a)
    assert _shown(ctx) == ({**NO_GATES, "gfp": "123.0"}, {**NO_CUTOFFS, "gfp": "77.0"})
    app._load_path(b)
    assert _shown(ctx) == (NO_GATES, NO_CUTOFFS)
    # The choice of what includes a cell went back too: the first of its two radio buttons, and not neither of them.
    scatter = ctx.runtime.cell_gating.use_scatter_gates_cb
    assert [b.isChecked() for b in scatter.group().buttons()] == [True, False]
    # One field committed on the second dataset saves that field, and nothing of the first dataset's.
    ctx.runtime.cell_gating.fluor_gate_edits["mcherry"].setText("9")
    controller.cell_gating_on_gating_change(ctx)
    assert _saved(b) == {"fluor_gates": {"mcherry": 9.0}}
    app._load_path(a)
    assert _shown(ctx) == ({**NO_GATES, "gfp": "123.0"}, {**NO_CUTOFFS, "gfp": "77.0"})


@pytest.mark.slow
def test_restoring_a_plot_saved_without_cutoffs_clears_the_fields(viewer_app, tmp_path):
    from review.features.saved_plots.controller import restore_saved_plot, save_figure_to_gallery
    from review.features.saved_plots.state import get_store

    a = _with_gating(tmp_path / "a", OF_A)
    app, ctx = viewer_app, viewer_app._ctx
    app._load_path(a)
    save_figure_to_gallery(ctx, tab="Bar Plots", title="no gates", png_bytes=b"x", thresholds={},
                           params={"active_centre_tab": "Bar Plots"})
    restore_saved_plot(ctx, get_store(ctx).records[-1].id)
    assert _shown(ctx) == (NO_GATES, NO_CUTOFFS)


@pytest.mark.parametrize("block", [None, {"fluor_gates": {"mcherry": 5.0}}], ids=["nothing saved", "another channel's gate"])
def test_the_fields_follow_the_file_that_is_read(shell_ctx, tmp_path, block):
    """The same reload without the window: the channel recalculation of a second dataset, on a page built for the first."""
    from PySide6.QtWidgets import QWidget

    from review.core.load_controller import _reset_gating_state
    from review.features.home.cell_gating.tab_view import build_cell_gating_tab
    from tests._minimal_shell import load_dataset

    ctx, window = shell_ctx
    window._app_state = ctx.state
    load_dataset(ctx, _with_gating(tmp_path / "a", OF_A))
    build_cell_gating_tab(ctx, QWidget(window))
    load_dataset(ctx, tmp_path / "a")
    assert _shown(ctx) == ({**NO_GATES, "gfp": "123.0"}, {**NO_CUTOFFS, "gfp": "77.0"})
    second = _with_gating(tmp_path / "b", block)
    _reset_gating_state(ctx)
    load_dataset(ctx, second)
    assert _shown(ctx) == ({**NO_GATES, **({"mcherry": "5.0"} if block else {})}, NO_CUTOFFS)
