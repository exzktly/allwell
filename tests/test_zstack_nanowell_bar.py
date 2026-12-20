"""The Nanowells page's Z bar: a look through the stack the wells were located on (tracker N9). Builds the real page.

The bar is the page's **display** control. It changes which plane of each raw tile the Array view's *Full resolution* layer
draws, it is the page's own view (``NanowellState.z_view``, never the one the three single-frame viewers share), and the
chip over the figure names what the wells were located on beside what is shown. The fixture is a three-plane stack per
tile whose planes hold different constants, so a tile's value says which plane it was read at; every tile is located on
plane 2 (the last), so *As measured* (plane 2) and the first step of the bar (plane 1) read different values.
"""

from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pytest
import tifffile

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from review.domain.z_view import ZView, nanowell_chip_text  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from tests.test_nanowell_full_montage import PHASE as PHASE_TOKEN  # noqa: E402
from tests.test_nanowell_full_montage import SIDE as TILE_SIDE  # noqa: E402
from tests.test_nanowell_full_montage import VALUES, _full, montage_page, write_montage_dataset  # noqa: E402,F401

LOCATED_PLANE = 2
Z_MAX = {"handling": "max", "planes_total": 3, "plane_indices": [0, 1, 2], "plane_index": None}


def _plane_value(tile: str, plane: int, *, channel: str = "") -> int:
    """Phase tile *tile* at *plane* holds its constant plus 100 a plane; GFP holds twice that, so a read of the wrong channel
    cannot pass for the right plane."""
    return (VALUES[tile] + 100 * plane) * (2 if channel else 1)


def _stack(tile: str, channel: str = "", pages: int = 3) -> bytes:
    """One tile as *pages* planes (a 1-page tile is a plain 2-D image, as a 2-D acquisition writes it)."""
    buffer = io.BytesIO()
    planes = np.stack([np.full((TILE_SIDE, TILE_SIDE), _plane_value(tile, k, channel=channel), np.uint16)
                       for k in range(pages)])
    tifffile.imwrite(buffer, planes if pages > 1 else planes[0], photometric="minisblack")
    return buffer.getvalue()


def _write_tiles(in_dir, pages: int) -> None:
    with zipfile.ZipFile(in_dir / "A01.zip", "w") as zf:
        for tp in ("t_c", "t_a"):
            for tile in VALUES:
                zf.writestr(f"exp-{PHASE_TOKEN}-A01-{tile}-{tp}.tif", _stack(tile, pages=pages))
                zf.writestr(f"exp-GFP-A01-{tile}-{tp}.tif", _stack(tile, "GFP", pages=pages))


def write_stack_dataset(tmp_path):
    """The montage dataset as a ``max`` run of three-plane tiles located on plane 2, as the pipeline records it on disk (the
    ``z`` block of ``pipeline_info.json``, ``geometry_plane_index`` in each grid tile): ``(output folder, in folder)``.
    The full-app test loads it into a real ``ReviewApp``."""
    out, in_dir = write_montage_dataset(tmp_path)
    _write_tiles(in_dir, 3)
    info = json.loads((out / "pipeline_info.json").read_text())
    info["z"] = dict(Z_MAX)
    (out / "pipeline_info.json").write_text(json.dumps(info))
    path = out / "nanowells" / "A01_grid.json"
    grid = json.loads(path.read_text())
    for block in grid["timepoints"].values():
        for tile in block.get("tiles") or []:
            tile["geometry_plane_index"] = LOCATED_PLANE
    path.write_text(json.dumps(grid))
    return out, in_dir


@pytest.fixture
def stack_page(montage_page):
    """The montage page, its raw tiles rewritten as three-plane phase and GFP stacks and its run recorded as ``max``."""
    ctx, in_dir = montage_page
    st = ctx.state.feature_slice("nanowell")
    _write_tiles(in_dir, 3)
    st.data.z_block = dict(Z_MAX)
    for block in st.data.grids["A01"].values():
        for tile in block.get("tiles") or []:
            tile["geometry_plane_index"] = LOCATED_PLANE
    nwc._call(ctx, "_nw_refresh_controls")
    return ctx


def _coarse(st, tile: str) -> list:
    levels = st.tile_store._coarse[tile]
    return np.unique(levels[max(levels)]).tolist()


def _press(qtbot, ctx, key) -> None:
    """A key as a person types it, with the keyboard focus on the figure (the page's own widget)."""
    canvas = ctx.widgets.get("_nw_canvas")
    canvas.setFocus()
    QTest.keyClick(canvas, key)


def _step_to_tiles(qtbot, ctx):
    return _full(qtbot, ctx)


def test_the_bar_shows_on_the_tiles_layer_only(stack_page, qtbot):
    ctx = stack_page
    st = ctx.state.feature_slice("nanowell")
    bar, chip = ctx.widgets.get("_nw_z_bar"), ctx.widgets.get("_nw_z_chip")
    image_cb = ctx.widgets.get("_nw_image_cb")
    assert st.layers.image != "tiles" and not bar.isVisible() and not chip.isVisible()
    image_cb.setCurrentIndex(image_cb.findData("montage"))
    assert not bar.isVisible() and not chip.isVisible()          # the run montage is a 2-D picture: no reason needed
    _step_to_tiles(qtbot, ctx)
    assert bar.isVisible() and chip.isVisible()
    image_cb.setCurrentIndex(image_cb.findData("montage"))
    assert not bar.isVisible() and not chip.isVisible()
    nwc.set_view(ctx, "distribution")
    assert not bar.isVisible()                                   # and on no other view


def test_a_stack_with_no_z_block_gets_the_bar_and_reads_page_zero(stack_page, qtbot):
    """A run from before the ``z`` block measured its multi-page tiles on page 0: it is a stack (Segmentation offers it a bar
    too), so the page offers one, opens it on plane 1, and says so in the chip, which has no ``Located on`` words."""
    ctx = stack_page
    st = ctx.state.feature_slice("nanowell")
    st.data.z_block = {}
    _step_to_tiles(qtbot, ctx)
    bar, chip = ctx.widgets.get("_nw_z_bar"), ctx.widgets.get("_nw_z_chip")
    assert bar.isVisible() and bar.isEnabled() and bar.scrubber.readout.text() == "1 / 3"
    assert chip.text() == "As measured · plane 1 of 3"
    assert st.z_view == ZView.MEASURED and _coarse(st, "F0") == [float(_plane_value("F0", 0))]     # page 0, not plane 2
    bar.set_view(ZView("plane", 2))
    assert chip.text() == "Plane 3 of 3 · not measured"


def test_a_two_d_dataset_has_no_bar_and_its_page_is_unchanged(stack_page, qtbot):
    """1-page tiles and no ``z`` block: no bar, no chip, page 0 read as it always was, and nothing to choose."""
    ctx = stack_page
    st = ctx.state.feature_slice("nanowell")
    _write_tiles(st.data.in_dir, 1)
    st.data.z_block = {}
    _step_to_tiles(qtbot, ctx)
    assert not ctx.widgets.get("_nw_z_bar").isVisible() and not ctx.widgets.get("_nw_z_chip").isVisible()
    assert st.z_view == ZView.MEASURED and _coarse(st, "F0") == [float(_plane_value("F0", 0))]


def test_one_page_of_tiles_disables_the_bar_with_its_reason(stack_page, qtbot):
    """What a run of a one-plane stack writes: a ``max`` handling over ``planes_total`` 1, on 1-page tiles."""
    from review.core.z_bar_view import ONE_PLANE

    ctx = stack_page
    st = ctx.state.feature_slice("nanowell")
    _write_tiles(st.data.in_dir, 1)
    st.data.z_block = {"handling": "max", "planes_total": 1, "plane_indices": [0], "plane_index": None}
    for block in st.data.grids["A01"].values():
        for tile in block.get("tiles") or []:
            tile["geometry_plane_index"] = 0
    _step_to_tiles(qtbot, ctx)
    bar = ctx.widgets.get("_nw_z_bar")
    assert bar.isVisible() and not bar.isEnabled() and bar.unavailable_reason() == ONE_PLANE == "This field has one plane."


def test_a_cut_dataset_numbers_the_bar_by_the_acquisition(stack_page, qtbot):
    """Kept planes 3, 5 and 7 of an 11-plane acquisition, and a ``plane`` run measured on the second (index 4, the page 1):
    the page's plan, and the bar built from it, say 3, 5, 7 of 11 and open on page 1."""
    from review.features.nanowell import z_bar_compute as zbc

    ctx = stack_page
    st = ctx.state.feature_slice("nanowell")
    st.data.z_block = {"handling": "plane", "plane_index": 4, "planes_total": 3}
    st.data.z_kept = (2, 4, 6)
    st.data.z_record = {"timepoints": {"t_c": {"z_planes": 11, "z_plane_indices_kept": [2, 4, 6]}}}
    for block in st.data.grids["A01"].values():
        for tile in block.get("tiles") or []:
            tile["geometry_plane_index"] = 4
    assert zbc.plan(st.data) == zbc.ZBarPlan(3, 1, (3, 5, 7), 11)
    _step_to_tiles(qtbot, ctx)
    bar, chip = ctx.widgets.get("_nw_z_bar"), ctx.widgets.get("_nw_z_chip")
    assert bar.scrubber.readout.text() == "5 / 11" and bar.scrubber.slider.value() == 1
    assert chip.text() == "Located on phase, best-focus plane · showing phase as measured (best-focus plane)"
    bar.set_view(ZView("plane", 2))
    assert chip.text().endswith("showing phase, plane 7 of 11") and bar.scrubber.readout.text() == "7 / 11"


def test_a_step_rebuilds_the_store_at_that_plane(stack_page, qtbot):
    ctx = stack_page
    st = _step_to_tiles(qtbot, ctx)
    bar = ctx.widgets.get("_nw_z_bar")
    assert st.z_view == ZView.MEASURED and st.tile_store.view == ZView.MEASURED
    assert _coarse(st, "F0") == [float(_plane_value("F0", LOCATED_PLANE))]        # as measured: the located plane
    before = st.tile_store
    _press(qtbot, ctx, Qt.Key_Period)                            # `.` from As measured on a max run: plane 2 of 3 (index 1)
    bar.flush()
    assert st.z_view == ZView("plane", 1) and bar.scrubber.readout.text() == "2 / 3"
    assert st.tile_store is not before and before.cancelled and st.tile_store.view == ZView("plane", 1)      # never the old store's plane
    qtbot.waitUntil(lambda: st.tile_store.loaded() == len(VALUES) and not st.tile_pending, timeout=20000)
    for tile in VALUES:
        assert _coarse(st, tile) == [float(_plane_value(tile, 1))], tile
    assert st.tile_key[-1] == ZView("plane", 1)
    # And the other controls of the real bar: Show → Max projection reads every plane's maximum, As measured goes back.
    bar.show_combo.setCurrentIndex(bar.show_combo.findText("Max projection"))
    qtbot.waitUntil(lambda: st.tile_store.view == ZView("max") and st.tile_store.loaded() == len(VALUES), timeout=20000)
    assert _coarse(st, "F1") == [float(_plane_value("F1", 2))]
    bar.show_combo.setCurrentIndex(bar.show_combo.findText("As measured"))
    qtbot.waitUntil(lambda: st.tile_store.view == ZView.MEASURED and st.tile_store.loaded() == len(VALUES), timeout=20000)
    assert _coarse(st, "F0") == [float(_plane_value("F0", LOCATED_PLANE))]


def test_the_view_is_the_page_s_own(stack_page, qtbot):
    ctx = stack_page
    st = _step_to_tiles(qtbot, ctx)
    bar = ctx.widgets.get("_nw_z_bar")
    bar.set_view(ZView("plane", 0))
    assert st.z_view == ZView("plane", 0) and ctx.state.image_view.z_view == ZView.MEASURED
    bar.set_view(ZView.MEASURED)
    ctx.state.image_view.set_z_view(ZView("plane", 2))           # another viewer's bar
    assert st.z_view == ZView.MEASURED and bar.view() == ZView.MEASURED
    assert ctx.state.image_view.z_view == ZView("plane", 2)


def test_a_new_dataset_puts_the_view_back_to_as_measured(stack_page, qtbot):
    ctx = stack_page
    st = _step_to_tiles(qtbot, ctx)
    ctx.widgets.get("_nw_z_bar").set_view(ZView("plane", 0))
    assert st.z_view == ZView("plane", 0)
    st.reset_data()
    assert st.z_view == ZView.MEASURED


def test_the_chip_names_the_located_and_shown_images(stack_page, qtbot):
    ctx = stack_page
    st = _step_to_tiles(qtbot, ctx)
    chip, bar = ctx.widgets.get("_nw_z_chip"), ctx.widgets.get("_nw_z_bar")
    located = "Located on phase, best-focus plane"
    assert chip.text() == f"{located} · showing phase as measured (best-focus plane)"
    nwc.set_image_channel(ctx, "GFP")
    qtbot.waitUntil(lambda: st.tile_store is not None and st.tile_store.loaded() == len(VALUES), timeout=20000)
    assert chip.text() == f"{located} · showing GFP as measured (max of 3 planes)"
    bar.set_view(ZView("plane", 1))
    assert chip.text() == f"{located} · showing GFP, plane 2 of 3" and chip.toolTip() == chip.text()
    bar.set_view(ZView("mean"))
    assert chip.text() == f"{located} · showing GFP, mean of 3 planes"


def test_the_chip_words_every_handling_and_a_cut_dataset():
    located = "Located on phase, best-focus plane · showing "
    view = ZView.MEASURED
    assert nanowell_chip_text(view, {"handling": "mean", "planes_total": 11, "plane_indices": [2, 3, 4]}, "GFP") == (
        located + "GFP as measured (mean of planes 3 to 5 of 11)")
    assert nanowell_chip_text(view, {"handling": "best_focus", "planes_total": 11}, "GFP") == (
        located + "GFP as measured (each tile's best-focus plane)")
    assert nanowell_chip_text(view, {"handling": "plane", "plane_index": 5, "planes_total": 11}, "GFP") == (
        located + "GFP as measured (plane 6 of 11)")
    assert nanowell_chip_text(ZView("plane", 5), {"handling": "max", "planes_total": 11}, "GFP") == (
        located + "GFP, plane 6 of 11")
    # A file holding acquisition planes 3 to 9 of 11: its page 1 is plane 4 of 11.
    cut = nanowell_chip_text(ZView("plane", 1), {"handling": "max", "planes_total": 7}, "GFP",
                             numbers=tuple(range(3, 10)), source_total=11)
    assert cut == located + "GFP, plane 4 of 11"
    assert nanowell_chip_text(ZView("max"), {"handling": "max", "planes_total": 11}, "GFP") == located + "GFP, max of 11 planes"
    assert nanowell_chip_text(ZView("mean"), {"handling": "mean"}, "") == located + "phase, mean projection"
    assert nanowell_chip_text(view, {"handling": "best_focus", "planes_total": 11}, "") == (
        located + "phase as measured (best-focus plane)")
    assert nanowell_chip_text(view, {"handling": "max", "planes_total": 11}, "GFP", numbers=(3, 4, 5), source_total=11) == (
        located + "GFP as measured (max of 11 planes)")
    assert nanowell_chip_text(view, {"handling": None}, "GFP") == "" == nanowell_chip_text(ZView("plane", 1), {}, "")
    assert nanowell_chip_text(view, {"handling": None}, "GFP", depth=1) == ""
    assert nanowell_chip_text(view, {}, "GFP", depth=11) == "As measured · plane 1 of 11"      # a stack from before the z block
    volume = {"handling": "volume", "planes_total": 11, "plane_indices": list(range(11))}
    with pytest.raises(NotImplementedError):                      # a volume has no single measured image to word
        nanowell_chip_text(view, volume, "GFP")
    assert nanowell_chip_text(ZView("plane", 2), volume, "GFP") == located + "GFP, plane 3 of 11 \u00b7 measured as a whole volume"
    assert nanowell_chip_text(ZView("max"), volume, "") == located + "phase, max of 11 planes \u00b7 measured as a whole volume"


def test_a_look_marks_the_hover_values_as_the_run_s(stack_page, qtbot):
    from review.features.nanowell import array_hover_compute as ahc

    ctx = stack_page
    st = _step_to_tiles(qtbot, ctx)
    nwc.redraw(ctx)
    ax = st.drawn.ax
    site = st.drawn.scene.sites.sites[0]
    x, y = st.drawn.scene.sites.x[0], st.drawn.scene.sites.y[0]
    plain = ax._aw_hover_label(x, y)
    assert ahc.MEASURED_PREFIX not in plain and not st.drawn.look_only
    ctx.widgets.get("_nw_z_bar").set_view(ZView("plane", 0))
    nwc.redraw(ctx)
    ax = st.drawn.ax
    looked = ax._aw_hover_label(x, y)
    assert st.drawn.look_only and ahc.MEASURED_PREFIX == "measured: "
    assert looked == plain.replace(plain.split(" · ")[-1], f"measured: {plain.split(' · ')[-1]}") and site is not None
    footer = " ".join(nwc_footer(ctx))
    assert "showing phase, plane 1 of 3" in footer           # the saved figure says it is a look too
    ctx.widgets.get("_nw_z_bar").set_view(ZView.MEASURED)
    nwc.redraw(ctx)
    assert "showing" not in " ".join(nwc_footer(ctx))        # as measured it is the run's picture: no chip's words in it


def nwc_footer(ctx):
    from tests.test_nanowell_page import _texts

    return _texts(ctx, "nw-array-footer")


def test_the_counts_do_not_change_with_the_bar(stack_page, qtbot):
    ctx = stack_page
    st = _step_to_tiles(qtbot, ctx)
    nwc.redraw(ctx)
    before = (st.metrics.copy(), list(st.drawn.scene.sites.values), list(map(str, st.drawn.scene.sites.state)))
    ctx.widgets.get("_nw_z_bar").set_view(ZView("plane", 0))
    nwc.redraw(ctx)
    assert st.metrics.equals(before[0])
    assert list(st.drawn.scene.sites.values) == before[1] and list(map(str, st.drawn.scene.sites.state)) == before[2]


def test_the_view_is_never_saved(stack_page, qtbot):
    """What the page saves is the same whatever its Z view is: the snapshot at *As measured* and at one plane are equal."""
    from review.features.nanowell.view_state_io import snapshot_nanowell

    ctx = stack_page
    st = _step_to_tiles(qtbot, ctx)
    at_measured = json.dumps(snapshot_nanowell(ctx), default=str, sort_keys=True)
    ctx.widgets.get("_nw_z_bar").set_view(ZView("plane", 1))
    assert st.z_view == ZView("plane", 1)
    assert json.dumps(snapshot_nanowell(ctx), default=str, sort_keys=True) == at_measured
    assert at_measured != "{}"


# ── a whole-volume run (N15): no single measured image, so the page opens on a plane and has no As measured ──────────
Z_VOLUME = {"handling": "volume", "planes_total": 3, "plane_indices": [0, 1, 2]}
#: Where each tile's wells were located, none of them the middle plane the page opens on, and not all the same plane.
VOLUME_LOCATED = {"F0": 0, "F1": 2, "F2": 0, "F3": 2}
VOLUME_CHIP = "Located on phase, best-focus plane \u00b7 showing GFP, plane {plane} of 3 \u00b7 measured as a whole volume"


@pytest.fixture
def volume_page(montage_page, qtbot):
    """The montage page loaded again from a dataset on disk whose run recorded ``handling: volume`` over three-plane tiles
    (the pipeline's own record, ``record_z_block``): the page's own load decides the view it opens on."""
    from pathlib import Path

    from tests._nanowell_stack import record_z_block
    from tests.test_nanowell_page import _loaded

    ctx, in_dir = montage_page
    st = ctx.state.feature_slice("nanowell")
    out = Path(st.loaded_for[0])
    _write_tiles(in_dir, 3)
    record_z_block(out, Z_VOLUME, VOLUME_LOCATED)
    nwc.nw_on_dataset_loaded(ctx)
    _loaded(qtbot, ctx)
    nwc.set_view(ctx, "array")
    nwc.set_timepoint(ctx, "t_a")
    nwc.set_image_channel(ctx, "GFP")
    return ctx


def test_a_whole_volume_run_opens_on_its_middle_plane_with_no_as_measured(volume_page, qtbot):
    """§6.14 rule 1: no single measured image, so the bar has no *As measured* and the page opens on the middle plane (the
    same ``volume_default_plane`` rule every viewer opens on), not on the plane any tile was located on (0 and 2), and draws
    every GFP tile at it. The bar is offered, its first plane is not skipped by ``.`` and ``,``, and the chip says it."""
    from review.core.z_bar_view import NO_MEASURED_IMAGE
    from review.features.nanowell import z_bar_compute as zbc

    ctx = volume_page
    st = ctx.state.feature_slice("nanowell")
    assert st.data.z_block["handling"] == "volume"
    assert st.z_view == ZView("plane", 1) == zbc.opening_view(st.data), "the page opens on the middle measured plane"
    _step_to_tiles(qtbot, ctx)
    bar, chip = ctx.widgets.get("_nw_z_bar"), ctx.widgets.get("_nw_z_chip")
    assert bar.isVisible() and bar.isEnabled()
    assert bar.show_combo.view().isRowHidden(0), "As measured is left out of Show on a volume run"
    assert bar.show_combo.itemData(0, Qt.ToolTipRole) == NO_MEASURED_IMAGE
    assert bar.view() == ZView("plane", 1) and bar.scrubber.readout.text() == "2 / 3"
    for tile in VALUES:                                               # GFP at the opening plane, not at the located one
        assert _coarse(st, tile) == [float(_plane_value(tile, 1, channel="GFP"))], tile
    assert chip.text() == VOLUME_CHIP.format(plane=2)
    _press(qtbot, ctx, Qt.Key_Period)                                 # `.` goes to the next plane, 3, and no plane is skipped
    bar.flush()
    assert st.z_view == ZView("plane", 2) and bar.scrubber.readout.text() == "3 / 3"
    qtbot.waitUntil(lambda: st.tile_store.loaded() == len(VALUES) and not st.tile_pending, timeout=20000)
    for tile in VALUES:
        assert _coarse(st, tile) == [float(_plane_value(tile, 2, channel="GFP"))], tile
    _press(qtbot, ctx, Qt.Key_Comma)
    bar.flush()
    _press(qtbot, ctx, Qt.Key_Comma)
    bar.flush()
    assert st.z_view == ZView("plane", 0) and bar.scrubber.readout.text() == "1 / 3"
    assert chip.text() == VOLUME_CHIP.format(plane=1)


def test_a_non_volume_run_keeps_as_measured_in_its_bar(stack_page, qtbot):
    """The control for the test above: a ``max`` run still lists *As measured* (row 0 shown, no tooltip) and opens on it."""
    ctx = stack_page
    st = _step_to_tiles(qtbot, ctx)
    bar = ctx.widgets.get("_nw_z_bar")
    assert not bar.show_combo.view().isRowHidden(0) and bar.show_combo.itemText(0) == "As measured"
    assert st.z_view == ZView.MEASURED


def test_every_view_of_a_volume_run_is_a_look_the_hover_footer_and_crop_note_say(volume_page, qtbot):
    """A plane or a projection of a volume run is a look of the measured volume: a nanowell's hover value begins ``measured: ``,
    the figure's footer carries the chip's words, and the Extremes crop note names the plane in them."""
    from review.features.nanowell import array_hover_compute as ahc

    ctx = volume_page
    st = _step_to_tiles(qtbot, ctx)
    nwc.redraw(ctx)
    x, y = st.drawn.scene.sites.x[0], st.drawn.scene.sites.y[0]
    assert st.drawn.look_only, "the opening view of a volume run is a look"
    assert ahc.MEASURED_PREFIX in st.drawn.ax._aw_hover_label(x, y)
    words = VOLUME_CHIP.format(plane=2)
    assert any(words in " ".join(t.split()) for t in nwc_footer(ctx)), nwc_footer(ctx)
    assert nwc.crop_z_sentence(st, "GFP", {}).endswith(f"{words}.")
    nwc.set_view(ctx, "extremes")
    fig = ctx.widgets.get("_nw_fig")
    qtbot.waitUntil(lambda: any(words in " ".join(t.get_text().split()) for t in fig.texts
                                if t.get_gid() == "nw-extremes-caption"), timeout=10000)
    nwc.set_view(ctx, "array")
    ctx.widgets.get("_nw_z_bar").set_view(ZView("max"))              # a projection is a look too
    nwc.redraw(ctx)
    assert st.drawn.look_only and ahc.MEASURED_PREFIX in st.drawn.ax._aw_hover_label(x, y)
    assert words.replace("plane 2 of 3", "max of 3 planes") in nwc.crop_z_sentence(st, "GFP", {})


def test_a_reload_of_a_volume_run_keeps_the_plane_the_user_stepped_to(volume_page, qtbot):
    """Opening is for a page still on its first view: the same dataset landing again (more wells, a gate edit) must not put a
    plane the user chose back on the middle one."""
    from review.features.nanowell import z_bar_compute as zbc

    ctx = volume_page
    st = _step_to_tiles(qtbot, ctx)
    ctx.widgets.get("_nw_z_bar").set_view(ZView("plane", 2))
    zbc.open_on(st)                                                   # what each landing of the same dataset runs
    assert st.z_view == ZView("plane", 2)
    st.reset_data()                                                   # a new dataset: a plane means nothing on another
    assert st.z_view == ZView.MEASURED


def test_the_opening_plane_of_a_cut_volume_is_the_page_that_holds_the_middle_acquisition_plane():
    """A converter-cut volume (acquisition planes 3 to 9 of 11, seven pages) opens on the middle *measured* plane, named by
    its acquisition index (6, the fifth of 3..9) and shown at the page that holds it (page 3), as the bar's readout numbers it."""
    from types import SimpleNamespace

    from review.features.nanowell import z_bar_compute as zbc

    kept = tuple(range(2, 9))
    data = SimpleNamespace(z_block={"handling": "volume", "planes_total": 7, "plane_indices": list(kept)}, z_kept=kept,
                           z_record={"z_planes": 11, "z_plane_indices_kept": list(kept)})
    assert zbc.opening_view(data) == ZView("plane", 3)
    assert zbc.opening_view(SimpleNamespace(z_block={"handling": "max", "planes_total": 7}, z_kept=None, z_record=None)) == ZView.MEASURED
