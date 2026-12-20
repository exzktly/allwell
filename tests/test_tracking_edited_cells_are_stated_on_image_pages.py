"""Row M5: the image pages that draw edited outlines (row E4) say the well holds edited cells, in the plots' words.

Segmentation (its status line), the Image Table (its Generate status line) and the Cell Browser (its count label) each
get the sentence from the one seam ``review.data.mask_source.edit_notice``, for the wells *the page shows* and no
others (a plot says the dataset's edited wells because a figure cannot say which it holds; an image page can).

Every test builds the page through the registry's own builder (``tests/_minimal_shell.build_page``) on the dataset of
``test_tracking_mask_projector.py`` (one well, ``A01``, with its raw frames and a sidecar), writes the edit the way the
editor's writers do, and re-projects the well (``refresh_well``) as the editor's last step does. The expectations are
literal sentences.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("pyarrow.parquet")
pytest.importorskip("tifffile")

from review.data import data_loading as dl  # noqa: E402
from review.data import track_store  # noqa: E402
from tests._minimal_shell import build_page  # noqa: E402
from tests.test_tracking_mask_projector import (  # noqa: E402
    EMPTY_GROUND, INSIDE_NUCLEUS_2, WELL, _build,
)

NOTICE_REMOVED = "Includes cells edited in the track editor (1 removed; well A01)."
NOTICE_EDITED = "Includes cells edited in the track editor (1 removed, 1 reshaped, 1 created; well A01)."


@pytest.fixture
def world(tmp_path):
    from review.data import mask_source
    from review.features.tracking import _mask_projector

    track_store.clear_memo()
    _mask_projector.forget()
    yield _build(tmp_path)
    mask_source.clear_mask_source()
    track_store.clear_memo()
    _mask_projector.forget()


def _page(qtbot, world, name):
    ctx = build_page(qtbot, name, world.ds.out_dir)[0]
    ctx.state.dataset.in_dir = world.ds.in_dir
    dl.get_rows(ctx, WELL)                      # the well's rows are held, as on a page that shows it
    return ctx


def _edit(world, ctx, *ops) -> None:
    from review.features.tracking._mask_projector import refresh_well

    world.write(*ops)
    refresh_well(ctx, WELL)


def _withdraw(world, ctx) -> None:
    from review.features.tracking._mask_projector import refresh_well
    from review.persistence import mask_edits as mask_file

    mask_file.mask_edits_path(world.out_dir, WELL).unlink()
    refresh_well(ctx, WELL)


# -- Segmentation ---------------------------------------------------------------------------------------------------


def _segmentation_status(ctx) -> str:
    from review.features.image_browser.review_image import renderer as rr

    ctx.state.channel.active_image_channel = "DAPI"
    ctx.state.preview.selected_well = WELL
    rr.update_preview_ctx(ctx, WELL)
    rr.refresh_review_image_ctx(ctx)
    label = ctx.runtime.review_image.label
    status = ctx.widgets.get("_review_image_status").text()
    assert label is not None and getattr(label, "_mask_arr", None) is not None, status
    return status


def test_segmentation_status_names_the_edit_and_clears_when_it_is_withdrawn(qtbot, world):
    ctx = _page(qtbot, world, "Segmentation")
    assert "track editor" not in _segmentation_status(ctx)
    _edit(world, ctx, world.op("delete", label=1))
    status = _segmentation_status(ctx)
    assert status.startswith("Showing channel DAPI with included cell boundaries.")
    assert status.endswith("  ·  " + NOTICE_REMOVED)
    _withdraw(world, ctx)
    assert "track editor" not in _segmentation_status(ctx)


def test_segmentation_names_only_the_well_it_shows(qtbot, world):
    from review.features.image_browser.review_image import renderer as rr

    ctx = _page(qtbot, world, "Segmentation")
    _edit(world, ctx, world.op("delete", label=1))
    ctx.state.preview.selected_well = "B02"
    assert rr._edit_notice_suffix(ctx) == ""
    ctx.state.preview.selected_well = WELL
    assert rr._edit_notice_suffix(ctx) == "  ·  " + NOTICE_REMOVED


# -- Image Table ----------------------------------------------------------------------------------------------------


def _image_table_status(ctx, monkeypatch) -> str:
    from review.features.image_browser.image_table import controller as C

    lines: list[str] = []
    monkeypatch.setattr(ctx.window, "_set_status", lines.append, raising=False)
    cell = {"well": WELL, "chan": "DAPI", "tp": "00h00m", "fov": "001"}
    ctx.runtime.image_table.cells = [[cell]]
    C.image_table_generate(ctx)
    generated = [line for line in lines if line.startswith("Image Table: generated")]
    assert generated, lines
    return generated[-1]


def test_the_image_table_status_names_the_edit_and_clears_when_it_is_withdrawn(qtbot, world, monkeypatch):
    ctx = _page(qtbot, world, "Image Table")
    assert "track editor" not in _image_table_status(ctx, monkeypatch)
    _edit(world, ctx, world.op("delete", label=1), world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2),
          world.op("add", label=world.next_label(), polygon=EMPTY_GROUND))
    assert _image_table_status(ctx, monkeypatch).endswith(" " + NOTICE_EDITED)
    _withdraw(world, ctx)
    assert "track editor" not in _image_table_status(ctx, monkeypatch)


def test_the_image_table_clause_names_only_the_wells_in_the_grid(qtbot, world):
    from review.features.image_browser.image_table import image_compose as C

    ctx = _page(qtbot, world, "Image Table")
    _edit(world, ctx, world.op("delete", label=1))
    other = [[{"well": "B02", "chan": "DAPI", "tp": "", "fov": ""}]]
    assert C.edit_notice_clause(ctx, other) == ""
    assert C.edit_notice_clause(ctx, [[{"well": WELL}, {"well": "B02"}]]) == " " + NOTICE_REMOVED


# -- Cell Browser ---------------------------------------------------------------------------------------------------


def _count_label(ctx, well=WELL) -> str:
    from review.features.image_browser.cell_browser import controller as C

    st = ctx.runtime.cell_browser.state
    st.cells = [SimpleNamespace(well=well, fov="001", tp_token="00h00m", nucleus_id="2")]
    st.n_matched, st.loaded = 1, 1
    C._update_count(ctx)
    return ctx.widgets.get("_cell_browser_count_label").text()


def test_the_cell_browser_count_names_the_edit_and_clears_when_it_is_withdrawn(qtbot, world):
    ctx = _page(qtbot, world, "Cell Browser")
    assert _count_label(ctx) == "Showing 1 / 1 cells"
    _edit(world, ctx, world.op("delete", label=1))
    assert _count_label(ctx) == "Showing 1 / 1 cells  ·  " + NOTICE_REMOVED
    _withdraw(world, ctx)
    assert _count_label(ctx) == "Showing 1 / 1 cells"


def test_a_deleted_corrections_file_read_again_leaves_no_notice_on_the_cell_browser(qtbot, world):
    """Row F3 on an image page (the Cell Browser; Segmentation and the Image Table read the same seam): the file is deleted and the well evicted and read again (no ``refresh_well``)."""
    from review.persistence import mask_edits as mask_file

    ctx = _page(qtbot, world, "Cell Browser")
    _edit(world, ctx, world.op("delete", label=1))
    assert _count_label(ctx) == "Showing 1 / 1 cells  ·  " + NOTICE_REMOVED
    mask_file.mask_edits_path(world.out_dir, WELL).unlink()
    del ctx.state.dataset.cache[WELL]
    dl.get_rows(ctx, WELL)
    assert _count_label(ctx) == "Showing 1 / 1 cells"


def test_the_cell_browser_says_nothing_of_a_well_it_does_not_show(qtbot, world):
    ctx = _page(qtbot, world, "Cell Browser")
    _edit(world, ctx, world.op("delete", label=1))
    assert _count_label(ctx, well="B02") == "Showing 1 / 1 cells"


def test_without_the_feature_registered_no_page_says_anything(qtbot, world):
    from review.data import mask_source

    ctx = _page(qtbot, world, "Cell Browser")
    _edit(world, ctx, world.op("delete", label=1))
    mask_source.clear_mask_source()
    assert _count_label(ctx) == "Showing 1 / 1 cells"


# -- an erased cell is not a tile (question Q156, row R29) -----------------------------------------------------------


def _first_timepoint_ids(ctx) -> list[str]:
    return sorted(c.nucleus_id for c in ctx.runtime.cell_browser.state.cells if c.tp_token == "00h00m")


def test_a_cell_erased_in_the_track_editor_is_not_a_tile_but_a_cell_that_failed_another_verdict_is(qtbot, world,
                                                                                                    monkeypatch):
    """The Cell Browser lists cells by criteria and ignores the QC / crop / gating verdicts on purpose, so a cell that
    failed QC is still a tile. A cell the editor erased has no mask left, and is not. A fixture where nucleus 2 fails
    ``QC_Pass`` (kept) and nucleus 1 is erased (dropped) separates the two wrong answers: listing both leaves 1 in,
    and dropping every failed verdict takes 2 out."""
    from review.features.image_browser.cell_browser import controller as C

    def _every_tile_shown(ctx) -> None:
        # which cells are listed is decided by ``apply_filters``; cutting their pictures (a worker thread) is not under
        # test, so the page counts every listed cell as shown, which is what makes the count line name their wells
        ctx.runtime.cell_browser.state.loaded = len(ctx.runtime.cell_browser.state.cells)
        C._update_count(ctx)

    monkeypatch.setattr(C, "load_next_page", _every_tile_shown)
    ctx = _page(qtbot, world, "Cell Browser")
    frame = dl.get_rows(ctx, WELL)
    frame["QC_Pass"] = 1
    frame.loc[frame["nucleus_id"].astype(str) == "2", "QC_Pass"] = 0
    C.apply_filters(ctx, live_sync=True)
    before = _first_timepoint_ids(ctx)
    assert "1" in before and "2" in before, before

    _edit(world, ctx, world.op("delete", label=1))
    frame = dl.get_rows(ctx, WELL)
    frame["QC_Pass"] = 1
    frame.loc[frame["nucleus_id"].astype(str) == "2", "QC_Pass"] = 0
    C.apply_filters(ctx, live_sync=True)
    after = _first_timepoint_ids(ctx)
    assert "1" not in after, f"nucleus 1 was erased in the track editor and is still a tile: {after}"
    assert after == [i for i in before if i != "1"], after
    assert "(1 removed; well A01)" in ctx.widgets.get("_cell_browser_count_label").text()
