"""Row F8: a saved or withdrawn mask edit redraws the Image Table's grid and the Cell Browser's thumbnails.

Driven through the real writers (``controller.apply_mask_ops`` / ``withdraw_mask_ops``) on the real pages built in the minimal
shell, with the real frame loader on the tracked dataset (``A01`` field ``001``, nucleus 2 a 5 x 5 square until ``01h30m``).
Nothing here calls the pages' redraw: the landing of the save must. The assertion is at the boundary, the pixels the page
holds: the Image Table's label pixmap and the thumbnail the Cell Browser's worker emitted.
"""

from __future__ import annotations

import pytest

pytest.importorskip("tifffile")
pytest.importorskip("PySide6")

from review.data import mask_source  # noqa: E402
from tests.fixtures.tracked_dataset import build_tracked_dataset  # noqa: E402

WELL = "A01"
FIELD = "001"
LAST = "01h30m"


@pytest.fixture
def ds(tmp_path):
    mask_source.clear_mask_source()
    yield build_tracked_dataset(tmp_path / "ds", wells=(WELL,), gap_fov=None, with_images=True)
    mask_source.clear_mask_source()


def _op(ds, kind: str, **keys) -> dict:
    from pipeline import track_tables as tt
    from review.features.tracking import editor_tools_compute as tc
    from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR

    sums = tt.frame_checksums(ds.out_dir / f"{WELL}_out.zip", schema=SCHEMA, sep=SEPARATOR)
    return {"op": kind, "fov": FIELD, "timepoint": LAST, "frames": {LAST: sums[(FIELD, LAST)]},
            "source": "all-well", "batch": "b1", "id": tc.new_id(), **keys}


def _shell(qtbot, ds):
    from tests._minimal_shell import load_dataset, minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, ds.out_dir)
    ctx.state.dataset.data_dir = ds.out_dir
    ctx.state.dataset.in_dir = ds.in_dir
    return ctx, window


def _image_table(qtbot, ds, monkeypatch, *, showing: bool):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.core import tab_controller
    from review.features.image_browser.image_table.controller import image_table_generate
    from review.features.image_browser.image_table.tab_view import build_image_table_tab

    ctx, window = _shell(qtbot, ds)
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    build_image_table_tab(ctx, frame)
    monkeypatch.setattr(tab_controller, "current_centre_tab", lambda _ctx: "Image Table" if showing else "Tracking")
    ctx.runtime.image_table.cells = [[{"well": WELL, "chan": "DAPI", "tp": LAST, "fov": FIELD}]]
    ctx.state.image_table.channel_opts = {"DAPI": {"render": "mask", "boundary": True}}
    image_table_generate(ctx)
    return ctx


def _grid_pixels(ctx) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtWidgets import QLabel

    grid = ctx.runtime.image_table.render_grid
    labels = [grid.itemAt(i).widget().findChild(QLabel) for i in range(grid.count())]
    pixmaps = [lb.pixmap() for lb in labels if lb is not None and lb.pixmap() is not None and not lb.pixmap().isNull()]
    assert pixmaps, "the grid drew no picture, so the test would compare nothing with nothing"
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    pixmaps[0].toImage().save(buf, "PNG")
    return bytes(data)


def test_a_save_redraws_the_image_table_that_is_showing_and_a_withdraw_restores_it(qtbot, ds, monkeypatch):
    """Without the landing's service call the grid keeps the pixels it was drawn with; a redraw that ignored the edit
    (an unedited mask) would equal the first picture, and one that never reverted would differ from it after the
    withdraw."""
    from review.features.tracking import controller as trc

    ctx = _image_table(qtbot, ds, monkeypatch, showing=True)
    first = _grid_pixels(ctx)
    delete = _op(ds, "delete", label=2)
    trc.apply_mask_ops(ctx, WELL, [delete])
    qtbot.waitUntil(lambda: _grid_pixels(ctx) != first, timeout=20000)
    assert ctx.state.image_table.outlines_stale is False
    assert trc.withdraw_mask_ops(ctx, WELL, [delete["id"]]) == 1
    qtbot.waitUntil(lambda: _grid_pixels(ctx) == first, timeout=20000)


def test_a_grid_that_is_not_showing_is_drawn_when_its_page_is_activated(qtbot, ds, monkeypatch):
    """A built but hidden grid must not generate (a status line written then would describe a page not on screen) and
    must not stay stale either: the activation hook the registry declares draws it."""
    from review.features.registry import build_feature_registry
    from review.features.tracking import controller as trc

    ctx = _image_table(qtbot, ds, monkeypatch, showing=False)
    first = _grid_pixels(ctx)
    trc.apply_mask_ops(ctx, WELL, [_op(ds, "delete", label=2)])
    qtbot.waitUntil(lambda: ctx.state.image_table.outlines_stale, timeout=20000)
    assert _grid_pixels(ctx) == first, "not showing: nothing generated yet"
    build_feature_registry().get("Image Table").on_activate(ctx)
    assert ctx.state.image_table.outlines_stale is False
    assert _grid_pixels(ctx) != first


def test_an_image_table_never_generated_or_showing_another_well_is_left_alone(qtbot, ds, monkeypatch):
    from review.features.image_browser.image_table import controller as it

    ctx = _image_table(qtbot, ds, monkeypatch, showing=True)
    calls: list[int] = []
    monkeypatch.setattr(it, "image_table_generate", lambda c, **k: calls.append(1))
    it.image_table_refresh_outlines(ctx, "B07")
    assert calls == [] and ctx.state.image_table.outlines_stale is False
    ctx.state.image_table.last_render = {}
    it.image_table_refresh_outlines(ctx, WELL)
    assert calls == []


def test_a_save_composes_the_loaded_thumbnails_again_from_the_edited_mask(qtbot, ds):
    """The worker's composed thumbnails are what the grid shows: after the save the same cell is composed again and the
    new picture differs (nucleus 2's outline is gone)."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.image_browser.cell_browser import controller as cbc
    from review.features.image_browser.cell_browser.collect import CellDescriptor
    from review.features.image_browser.cell_browser.tab_view import build_cell_browser_tab
    from review.features.tracking import controller as trc

    ctx, window = _shell(qtbot, ds)
    frame = QWidget()
    QVBoxLayout(frame)
    window.setCentralWidget(frame)
    build_cell_browser_tab(ctx, frame)
    composed: list[tuple[int, bytes]] = []
    real = cbc.on_cell_ready

    def spy(c, payload):
        rgb = payload.get("rgb")
        composed.append((payload["gen"], b"" if rgb is None else rgb.tobytes()))
        real(c, payload)

    ctx.runtime.cell_browser.loader.cell_ready.disconnect()
    ctx.runtime.cell_browser.loader.cell_ready.connect(lambda p: spy(ctx, p))
    st = ctx.runtime.cell_browser.state
    st.channels_on = ["DAPI"]
    st.show_boundaries = True
    st.cells = [CellDescriptor(WELL, FIELD, LAST, 1.5, "", "2", 0, None, None)]
    ctx.runtime.cell_browser.gen = 1
    st.n_matched = 1
    cbc.load_next_page(ctx)
    qtbot.waitUntil(lambda: len(composed) == 1, timeout=20000)
    first = composed[0][1]
    assert first, "the cell must compose, or nothing is compared"
    trc.apply_mask_ops(ctx, WELL, [_op(ds, "delete", label=2)])
    qtbot.waitUntil(lambda: len(composed) >= 2, timeout=20000)
    assert composed[-1][0] > composed[0][0], "a new generation, so a page still composing is dropped"
    assert composed[-1][1] != first
