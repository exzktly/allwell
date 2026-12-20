"""The Z-stack work's Nanowells pages in a real ``ReviewApp`` (tracker C4): a whole-volume run's cell volume metric and a
stack run's Z bar, each built from the rail through the feature registry.

``test_zstack_nanowell_volume_page.py`` and ``test_zstack_nanowell_bar.py`` drive the same pages in a minimal shell, which
has no registry, no rail, no Saved Plots store and no plotting band. This file is the one that goes through the app's own
entry points, three ``ReviewApp`` constructions (the slow lane: ``conftest.py`` marks ``viewer_app`` users ``slow``, and
``tests/test_zstack_tests_are_placed.py`` exempts a full-app file from the nanowell rosters).

The datasets are the two other files' writers, not copies. ``_write(volume=True)`` is the volume run's tables for the first
test (nanowell 0's t0..t3 cells are 100, 200, 300 and 700 µm³); it has no raw tiles, so it draws the Array view's montage and
never Full resolution. The second test is the whole-volume run's Array view at Full resolution: ``write_stack_dataset`` with
a volume run's record over three-plane tiles whose planes hold different constants (a tile's value says which plane it was
read at). The third is its control, a ``max`` run, whose bar still offers As measured.
"""

from __future__ import annotations

import logging

import pytest

pytest.importorskip("PySide6")
from review.domain.z_view import ZView  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell.controls import VIEWS  # noqa: E402
from tests._page_tour import press_period  # noqa: E402
from tests.test_nanowell_full_montage import LEFT_TOP, SHADE, VALUES, _shade_at  # noqa: E402
from tests.test_zstack_nanowell_bar import (  # noqa: E402
    LOCATED_PLANE, VOLUME_CHIP, VOLUME_LOCATED, Z_VOLUME, _coarse, _plane_value, write_stack_dataset)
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


#: The text each view draws a metric in, for the volume metric: the axis label of the value views, the title of the
#: fold-change and test views (read off the figure itself, the Extremes view's title being its fold change's). QC and
#: Identity draw no nanowell's value (``NO_VALUE_VIEWS``), so the Metric means nothing to them and they have no row here.
VOLUME_DRAWN = {"distribution": VOLUME_LABEL, "array": VOLUME_LABEL, "trajectories": VOLUME_LABEL,
                "position": VOLUME_LABEL, "extremes": VOLUME_FC_LABEL, "statistics": VOLUME_LABEL}


def _drawn_text(fig) -> list:
    """Every piece of text the figure carries: its axes' titles, labels and texts, and its own."""
    out = [t.get_text() for t in fig.texts]
    for ax in fig.axes:
        out += [ax.get_title(), ax.get_xlabel(), ax.get_ylabel()] + [t.get_text() for t in ax.texts]
    return [s for s in out if s]


def _draw_each_view(ctx, st, qtbot) -> dict:
    drawn = {}
    for view, _title in VIEWS:
        nwc.set_view(ctx, view)
        qtbot.waitUntil(lambda: not st.computing, timeout=30000)
        assert st.view == view, view
        drawn[view] = _drawn_text(ctx.widgets.get("_nw_fig"))
    return drawn


def _pick_metric(ctx, st, qtbot, key):
    """Choose *key* in the Metric combo as a user does and wait for the figure to be drawn with it."""
    combo = ctx.widgets.get("_nw_metric_cb")
    combo.setCurrentIndex(combo.findData(key))
    qtbot.waitUntil(lambda: st.metric == key and not st.computing, timeout=30000)


def _y_label(ctx) -> str:
    return ctx.widgets.get("_nw_fig").axes[0].get_ylabel()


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

    # Choosing it as a user does: the combo, then the figure's axis says it, in the value the fixture makes.
    nwc.set_view(ctx, "distribution")
    _pick_metric(ctx, st, qtbot, "volume")
    assert _y_label(ctx) == VOLUME_LABEL
    assert st.metrics["volume"].dropna().max() == 700.0

    with_volume = _draw_each_view(ctx, st, qtbot)                   # what every view drew, none raising
    assert not _builder_errors(caplog)
    for view, words in VOLUME_DRAWN.items():
        assert any(words in text for text in with_volume[view]), (view, with_volume[view])
    assert any(text.startswith("0,0\n100") for text in with_volume["array"])      # nanowell 0 at t0, labelled by value
    assert "#1  0,0\n7×" in with_volume["extremes"]                                 # 700 µm³ over its t0 100

    nwc.set_view(ctx, "distribution")
    assert save_plot_from_card(ctx, "Nanowells", b"\x89PNG", "Nanowells").startswith("Saved")
    saved_id = get_store(ctx).records[-1].id
    view_state._activate_tab(ctx, "Home")

    _pick_metric(ctx, st, qtbot, "n")                               # the same views with the count: not the volume's words
    with_count = _draw_each_view(ctx, st, qtbot)
    for view, words in VOLUME_DRAWN.items():
        assert not any(words in text for text in with_count[view]), (view, with_count[view])
    nwc.set_view(ctx, "distribution")
    assert st.metric == "n" and _y_label(ctx) == "Cell count"

    restore_saved_plot(ctx, saved_id)
    qtbot.waitUntil(lambda: st.metric == "volume" and not st.computing and _y_label(ctx) == VOLUME_LABEL, timeout=30000)


def _array_tiles_of(ctx, st, qtbot, *, channel: str):
    """The Array view of the run at t_a on its Full resolution layer, of *channel*, with the page's own controls."""
    nwc.set_view(ctx, "array")
    nwc.set_timepoint(ctx, "t_a")
    if channel:
        channel_cb = ctx.widgets.get("_nw_strip_image_channel_cb")
        channel_cb.setCurrentIndex(channel_cb.findText(channel))
    image_cb = ctx.widgets.get("_nw_image_cb")
    image_cb.setCurrentIndex(image_cb.findData("tiles"))
    qtbot.waitUntil(lambda: st.tile_store is not None and st.tile_store.loaded() == len(VALUES) and not st.tile_pending,
                    timeout=30000)


def _show_at_desk_size(viewer_app, qtbot):
    # The Array view draws only on a window of this size (tracker row N16: below it the figure stays empty), and the bar and
    # the chip are visible only on a shown window.
    viewer_app.resize(1500, 900)
    viewer_app.show()
    qtbot.waitExposed(viewer_app)


def _shades(st) -> dict:
    return {tile: _shade_at(st, x + 60, y + 60) for tile, (x, y) in LEFT_TOP.items()}


def test_a_whole_volume_runs_array_view_opens_on_its_middle_plane_and_the_period_key_steps_the_planes(
        viewer_app, qapp, qtbot, tmp_path, caplog):
    """The row's last clause for the run it names: a whole-volume run's Array view at Full resolution in the real app. The page
    opens on the middle plane (no As measured, ``z_bar_compute.opening_view``) though no tile was located on it, the GFP tiles
    are the GFP of that plane, and ``.`` through the page's own shortcut moves them to the next."""
    caplog.set_level(logging.WARNING, logger="review")
    out, _in_dir = write_stack_dataset(tmp_path, Z_VOLUME, VOLUME_LOCATED)
    _show_at_desk_size(viewer_app, qtbot)
    ctx, st = _open(viewer_app, qtbot, out)
    assert st.data.z_block["handling"] == "volume" and st.z_view == ZView("plane", 1)
    _array_tiles_of(ctx, st, qtbot, channel="GFP")
    bar, chip = ctx.widgets.get("_nw_z_bar"), ctx.widgets.get("_nw_z_chip")
    assert bar.isVisible() and bar.isEnabled() and bar.show_combo.view().isRowHidden(0)
    assert bar.scrubber.readout.text() == "2 / 3" and chip.text() == VOLUME_CHIP.format(plane=2)
    for tile in VALUES:                  # plane 2 of three, whichever of planes 1 and 3 the tile was located on
        assert _coarse(st, tile) == [float(_plane_value(tile, 1, channel="GFP"))], tile
    assert _shades(st) == SHADE
    press_period(viewer_app, qapp, "Nanowells", bar, "3 / 3")
    bar.flush()
    assert st.z_view == ZView("plane", 2) and chip.text() == VOLUME_CHIP.format(plane=3)
    qtbot.waitUntil(lambda: st.tile_store.view == ZView("plane", 2) and st.tile_store.loaded() == len(VALUES)
                    and not st.tile_pending, timeout=30000)
    for tile in VALUES:
        assert _coarse(st, tile) == [float(_plane_value(tile, 2, channel="GFP"))], tile
    assert _shades(st) == SHADE
    assert not _builder_errors(caplog)


def test_a_max_runs_array_view_still_opens_on_as_measured_and_the_period_key_steps_from_it(
        viewer_app, qapp, qtbot, tmp_path, caplog):
    """The control for the test above: a ``max`` run located on plane 3 offers As measured and opens on it, and ``.`` goes to
    plane 2 of 3."""
    caplog.set_level(logging.WARNING, logger="review")
    out, _in_dir = write_stack_dataset(tmp_path)
    _show_at_desk_size(viewer_app, qtbot)
    ctx, st = _open(viewer_app, qtbot, out)
    _array_tiles_of(ctx, st, qtbot, channel="")
    bar, chip = ctx.widgets.get("_nw_z_bar"), ctx.widgets.get("_nw_z_chip")
    located = "Located on phase, best-focus plane"
    assert bar.isVisible() and not bar.show_combo.view().isRowHidden(0) and st.z_view == ZView.MEASURED
    assert chip.text() == f"{located} · showing phase as measured (best-focus plane)"
    assert _coarse(st, "F0") == [float(_plane_value("F0", LOCATED_PLANE))]
    press_period(viewer_app, qapp, "Nanowells", bar, "2 / 3")
    bar.flush()
    assert st.z_view == ZView("plane", 1) and chip.text() == f"{located} · showing phase, plane 2 of 3"
    qtbot.waitUntil(lambda: st.tile_store.view == ZView("plane", 1) and st.tile_store.loaded() == len(VALUES)
                    and not st.tile_pending, timeout=30000)
    assert _coarse(st, "F0") == [float(_plane_value("F0", 1))]
    assert not _builder_errors(caplog)
