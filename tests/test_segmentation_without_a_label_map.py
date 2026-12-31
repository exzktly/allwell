"""Segmentation draws a frame that has no label map, says why, and turns off the tools that need outlines
(ARCHITECTURE §6.2l).

A nanowell run writes no label map, and Segmentation used to abort on a missing one — "Missing fluorescence image
or label map", nothing drawn, Delete / Crop / Edit still enabled. Now the image is drawn without outlines, the
status line says why, and on a nanowell run the Nanowells feature's ``segmentation.nanowell_overlay`` service adds
each counted cell as a point and each nanowell the tile owns as a rim. Without that feature the line says the
overlays are not in this build.

Through the real Segmentation panel builder and update / refresh path in a minimal shell, reading the pixmap
buffer and the status label (CLAUDE.md §7.4 #1).
"""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.features.image_browser.review_image import display_view as rr  # noqa: E402


@pytest.fixture
def tile():
    return "F0"


@pytest.fixture
def seg_ctx(qtbot, tmp_path, tile):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.preview.panel_view import build_review_image_panel
    from tests._minimal_shell import load_dataset, minimal_shell
    from tests.fixtures.nanowell_dataset import build_nanowell_dataset

    root = build_nanowell_dataset(tmp_path / "nw", tile=tile)
    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, root / "out")
    ctx.state.dataset.data_dir = root / "out"
    ctx.state.dataset.in_dir = root / "in"            # the raw tiles are the only frames a nanowell run has
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    build_review_image_panel(ctx, frame)
    ctx.state.channel.active_image_channel = "phase"
    ctx.state.preview.selected_well = "A01"
    return ctx


def _draw(ctx):
    rr.update_preview_ctx(ctx, "A01")
    rr.refresh_review_image_ctx(ctx)
    return ctx.widgets.get("_review_image_status").text(), ctx.runtime.review_image.base_rgb


def _buttons(ctx):
    return [ctx.widgets.get(n) for n in ("_review_image_delete_btn", "_review_image_crop_btn",
                                         "_review_image_edit_btn")]


@pytest.mark.parametrize("tile", ["F0", "001"])       # the table and the page's menu shorten the second to "1"
def test_the_tile_is_drawn_with_its_cells_as_points_and_the_tools_are_off(seg_ctx):
    status, rgb = _draw(seg_ctx)
    assert status.startswith(rr.NO_LABEL_MAP_NANOWELL.format(overlays=""))
    assert rgb is not None and rgb.shape[:2] == (64, 64)
    assert not any(b.isEnabled() for b in _buttons(seg_ctx))
    assert all("no label map" in b.toolTip() for b in _buttons(seg_ctx))
    # The overlay is painted: the cells' dots and the rims are in the accent and border inks.
    from matplotlib.colors import to_rgb

    from ui import theme
    dot = np.array([round(255 * c) for c in to_rgb(theme.Colors.accent)])
    assert (rgb.reshape(-1, 3) == dot).all(axis=1).sum() > 0


def test_the_overlay_puts_each_cell_where_the_grid_record_places_its_tile(seg_ctx):
    from review.features.nanowell.overlay_compute import nanowell_overlay
    from tests.fixtures.nanowell_dataset import COUNTS, PX_UM, SITES

    overlay = nanowell_overlay(seg_ctx, "A01", "F0", "0")
    # Tile F0 sits at the well frame's origin and a pixel's middle is half a pixel past its index, so a cell at
    # (100 + 20q, 100 + 20r) µm has that over 4.3 µm/px, less a half, as its index.
    want = sorted(((100.0 + 20.0 * q) / PX_UM - 0.5, (100.0 + 20.0 * r) / PX_UM - 0.5)
                  for (q, r), n in zip(SITES, COUNTS["A01"]["0h"]) for _ in range(n))
    assert np.allclose(sorted(map(tuple, overlay.points)), want)
    assert len(overlay.rims) == len(SITES)


def test_a_cell_and_a_rim_are_on_the_pixels_they_were_measured_on_as_in_the_nanowells_crops(qtbot, tmp_path):
    """The run's own rule places one-pixel cells (``nanowell_measure.cell_table``); Segmentation's overlay, the pixels it
    paints and the Nanowells page's crop must all give those pixels back. Wrong implementation: micrometers over the pixel
    size, which is an edge-based position half a pixel right of and below the index."""
    from types import SimpleNamespace

    from pipeline.nanowell_measure import cell_table
    from review.features.nanowell import image_compute as ic
    from review.features.nanowell.collect import load_nanowell_data
    from review.features.nanowell.overlay_compute import nanowell_overlay
    from review.features.nanowell.series_compute import site_metrics
    from tests.fixtures import nanowell_address_dataset as painted
    from tests.test_agent_field_image import opened

    root = painted.build(tmp_path)
    ctx, site = opened(qtbot, root), painted.INSIDE
    pixels = painted.cell_pixels(site, "F0", site.cells[0])
    labels = np.zeros(painted.SHAPE, dtype=np.int32)
    for k, (column, row) in enumerate(pixels):
        labels[row, column] = k + 1
    counts = {0: SimpleNamespace(labels=[k + 1 for k in range(len(pixels))])}
    run = cell_table(labels, painted.PX_UM, None, counts, {0: (0, 0)})
    overlay = nanowell_overlay(ctx, "A01", "F0", "0h")
    mine = overlay.points[:len(pixels)]
    # The fixture's table is what the run writes for these pixels, so the positions below are the run's own.
    np.testing.assert_allclose((mine + 0.5) * painted.PX_UM, np.column_stack([run["x_um"], run["y_um"]]))
    np.testing.assert_allclose(mine, pixels)
    q0 = next(k for k, a in enumerate(overlay.addresses) if a == (site.q, site.r))
    ys, xs = np.nonzero((painted.tile_image("PHASE", "A01", "F0", "0h") >= painted.level("PHASE", "A01", "F0", "0h", site))
                        & (np.hypot(np.arange(painted.SHAPE[1])[None, :] - 30, np.arange(painted.SHAPE[0])[:, None] - 30) < 12))
    np.testing.assert_allclose(overlay.rims[q0][:2], (xs.mean(), ys.mean()))           # the middle of the painted disk

    # The Nanowells page's crop of the same nanowell, put back on the tile.
    data = load_nanowell_data(root / "out")
    crop = ic.site_crops(data, site_metrics(data, "earliest"), ("A01", site.q, site.r))["0h"]
    corner = np.array([18, 18])                                      # tests/test_agent_nanowell_image.CUT
    np.testing.assert_allclose(sorted(map(tuple, crop.cells + corner)), sorted(pixels))
    np.testing.assert_allclose(np.array(crop.rim[:2]) + corner, overlay.rims[q0][:2])

    # What is painted: a dot of three pixels a side about the cell, on its own pixel and no other.
    from matplotlib.colors import to_rgb

    from ui import theme
    alone = SimpleNamespace(rims=[], points=np.array(mine[:1]))
    dot = np.array([round(255 * c) for c in to_rgb(theme.Colors.accent)])
    hit = np.argwhere((rr.paint_nanowell_overlay(np.zeros((*painted.SHAPE, 3), np.uint8), alone) == dot).all(axis=-1))
    np.testing.assert_array_equal(hit.mean(axis=0)[::-1], pixels[0])
    assert len(hit) == 9


def test_without_the_nanowells_feature_it_says_the_overlays_are_not_in_this_build(seg_ctx, monkeypatch):
    monkeypatch.setattr(seg_ctx.features, "service", lambda key: None)
    status, rgb = _draw(seg_ctx)
    assert status == rr.NO_LABEL_MAP_NANOWELL.format(overlays=rr.OVERLAYS_NOT_IN_BUILD)
    assert rgb is not None


def test_the_status_line_wraps_rather_than_widening_the_page(seg_ctx):
    """The status line under the image read "Showing channel GFP with included cell boundaries." on one line, 543 px in
    phone layout's type, and its least width held the Segmentation page wider than the 540 px the Duo upright leaves
    beside its Controls (the every-page render test's ``under least``). Wrong implementation: a line that does not
    wrap, whose least width is its text's."""
    status = seg_ctx.widgets.get("_review_image_status")
    status.setText("Showing channel GFP with included cell boundaries.  ·  highlighted nucleus 1234 " * 3)
    assert status.minimumSizeHint().width() < status.fontMetrics().horizontalAdvance(status.text()) // 2
