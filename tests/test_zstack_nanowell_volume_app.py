"""The Z-stack work's Nanowells pages in a real ``ReviewApp`` (tracker C4): a whole-volume run's cell volume metric and a
stack run's Z bar, each built from the rail through the feature registry.

``test_zstack_nanowell_volume_page.py`` and ``test_zstack_nanowell_bar.py`` drive the same pages in a minimal shell, which
has no registry, no rail, no Saved Plots store and no plotting band. This file is the one that goes through the app's own
entry points, two ``ReviewApp`` constructions (the slow lane: ``conftest.py`` marks ``viewer_app`` users ``slow``, and
``tests/test_zstack_tests_are_placed.py`` exempts a full-app file from the nanowell rosters).

The datasets are the two other files' writers, not copies: ``_write(volume=True)`` for the volume run (nanowell 2's three
cells are 100, 100 and 700 µm³, so a mean 300 is no median 100 and no sum 900), ``write_stack_dataset`` for three-plane tiles
whose planes hold different constants (a tile's value says which plane it was read at).
"""

from __future__ import annotations

import logging

import pytest

pytest.importorskip("PySide6")
from review.domain.z_view import ZView  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell.controls import VIEWS  # noqa: E402
from tests._page_tour import press_period  # noqa: E402
from tests.test_zstack_nanowell_bar import LOCATED_PLANE, _coarse, _plane_value, write_stack_dataset  # noqa: E402
from tests.test_zstack_nanowell_volume_page import _write  # noqa: E402

VOLUME_LABEL = "Cell volume (mean per cell, µm³)"
VOLUME_FC_LABEL = "Cell volume fold change"


def _open(app, qtbot, path, wells=("A01",)):
    """Load *path* and open Nanowells from the rail, as ``test_nanowell_page_app.py`` does."""
    from review.persistence import view_state

    app._load_path(path)
    ctx = app._ctx
    ctx.state.selection.selected_wells = set(wells)
    view_state._activate_tab(ctx, "Nanowells")
    st = ctx.state.feature_slice("nanowell")
    qtbot.waitUntil(lambda: st.metrics is not None and not st.computing, timeout=30000)
    return ctx, st


def _builder_errors(caplog):
    return [r.getMessage() for r in caplog.records if "Nanowells" in r.getMessage() and r.levelno >= logging.ERROR]


def test_a_whole_volume_run_offers_cell_volume_draws_every_view_with_it_and_a_saved_plot_restores_it(
        viewer_app, qtbot, tmp_path, caplog):
    from review.features.saved_plots.controller import get_store, restore_saved_plot, save_plot_from_card
    from review.persistence import view_state

    caplog.set_level(logging.WARNING, logger="review")
    ctx, st = _open(viewer_app, qtbot, _write(tmp_path, volume=True))
    assert ctx.widgets.get_or_none("_nw_canvas") is not None and not _builder_errors(caplog)
    assert st.data.is_volume
    combo = ctx.widgets.get("_nw_metric_cb")
    offered = {combo.itemData(i): combo.itemText(i) for i in range(combo.count())}
    assert offered["volume"] == VOLUME_LABEL and offered["volume_fc"] == VOLUME_FC_LABEL
    assert offered["n"] == "Cell count" and offered["c"] == "Confluence (on the locating plane)"

    # Choosing it as a user does: the combo, then the figure's axis says it, in the value the fixture makes (nanowell
    # 0's t0..t3 cells are 100, 200, 300 and 700 µm³).
    nwc.set_view(ctx, "distribution")
    combo.setCurrentIndex(combo.findData("volume"))
    qtbot.waitUntil(lambda: st.metric == "volume" and not st.computing, timeout=30000)
    assert ctx.widgets.get("_nw_fig").axes[0].get_ylabel() == VOLUME_LABEL
    assert st.metrics["volume"].dropna().max() == 700.0

    for view, _title in VIEWS:                                  # every view draws with it, none raises
        nwc.set_view(ctx, view)
        qtbot.waitUntil(lambda: not st.computing, timeout=30000)
        assert st.view == view and st.metric == "volume", view
    assert not _builder_errors(caplog)

    nwc.set_view(ctx, "distribution")
    assert save_plot_from_card(ctx, "Nanowells", b"\x89PNG", "Nanowells").startswith("Saved")
    view_state._activate_tab(ctx, "Home")
    st.metric = "n"
    restore_saved_plot(ctx, get_store(ctx).records[-1].id)
    qtbot.waitUntil(lambda: not st.computing, timeout=30000)
    assert st.metric == "volume"
    assert ctx.widgets.get("_nw_fig").axes[0].get_ylabel() == VOLUME_LABEL      # restored and redrawn


def test_the_array_views_z_bar_steps_with_the_period_key_in_the_real_app(viewer_app, qapp, qtbot, tmp_path, caplog):
    caplog.set_level(logging.WARNING, logger="review")
    out, _in_dir = write_stack_dataset(tmp_path)
    viewer_app.resize(1500, 900)
    viewer_app.show()                                           # the bar and chip are visible only on a shown window
    qtbot.waitExposed(viewer_app)
    ctx, st = _open(viewer_app, qtbot, out)
    nwc.set_view(ctx, "array")
    nwc.set_timepoint(ctx, "t_a")
    image_cb = ctx.widgets.get("_nw_image_cb")
    image_cb.setCurrentIndex(image_cb.findData("tiles"))
    qtbot.waitUntil(lambda: st.tile_store is not None and st.tile_store.loaded() == 4 and not st.tile_pending,
                    timeout=30000)
    bar, chip = ctx.widgets.get("_nw_z_bar"), ctx.widgets.get("_nw_z_chip")
    located = "Located on phase, best-focus plane"
    assert bar.isVisible() and st.z_view == ZView.MEASURED
    assert chip.text() == f"{located} · showing phase as measured (best-focus plane)"
    assert _coarse(st, "F0") == [float(_plane_value("F0", LOCATED_PLANE))]
    # `.` from As measured on a max run: plane 2 of 3, through the page's own '.' shortcut, as a person presses it.
    press_period(viewer_app, qapp, "Nanowells", bar, "2 / 3")
    bar.flush()
    assert st.z_view == ZView("plane", 1) and bar.scrubber.readout.text() == "2 / 3"
    assert chip.text() == f"{located} · showing phase, plane 2 of 3"
    qtbot.waitUntil(lambda: st.tile_store.view == ZView("plane", 1) and st.tile_store.loaded() == 4
                    and not st.tile_pending, timeout=30000)
    assert _coarse(st, "F0") == [float(_plane_value("F0", 1))]
    assert not _builder_errors(caplog)
