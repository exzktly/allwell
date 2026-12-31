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
    from review.features.image_browser.review_image import display_view as rr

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
    from review.features.image_browser.review_image import display_view as rr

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


class _RecordingLoader:
    """Stands in for the thumbnail worker: which cells the gallery asked to have composed, and nothing is cut."""

    def __init__(self):
        self.asked: list[list[str]] = []

    def load_page(self, cells, *_args, **_kw) -> None:
        self.asked.append([str(c.nucleus_id) for c in cells if c.tp_token == "00h00m"])


def _open_gallery(qtbot, world, monkeypatch):
    from review.features.image_browser.cell_browser import controller as C

    def _every_tile_shown(ctx) -> None:
        ctx.runtime.cell_browser.state.loaded = len(ctx.runtime.cell_browser.state.cells)
        C._update_count(ctx)

    monkeypatch.setattr(C, "load_next_page", _every_tile_shown)
    ctx = _page(qtbot, world, "Cell Browser")
    loader = _RecordingLoader()
    ctx.runtime.cell_browser.loader = loader
    C.apply_filters(ctx, live_sync=True)
    return ctx, loader


def test_an_erase_saved_in_the_editor_takes_the_cell_out_of_the_open_gallery_and_withdrawing_it_brings_it_back(
        qtbot, world, monkeypatch):
    """The editor's own landing (``apply_mask_ops`` then ``withdraw_mask_ops``) reaches an already generated gallery:
    its tiles and its count follow, with no new Generate. Leaving the cells alone, as the landing did when it only
    recomposed the loaded tiles, keeps nucleus 1 on screen under a line that says it was removed."""
    from review.features.tracking import controller as trc
    from tests.test_tracking_mask_edit_reaches_every_page import _op

    ctx, loader = _open_gallery(qtbot, world, monkeypatch)
    st = ctx.runtime.cell_browser.state
    n = len(st.cells)
    assert _first_timepoint_ids(ctx) == ["1", "2", "7", "8"]

    erase = _op(world, "delete", label=1)
    trc.apply_mask_ops(ctx, WELL, [erase])
    qtbot.waitUntil(lambda: bool(loader.asked), timeout=20000)
    assert _first_timepoint_ids(ctx) == ["2", "7", "8"]
    assert loader.asked[-1] == ["2", "7", "8"]
    assert (st.n_matched, st.loaded) == (n - 1, n - 1)
    assert ctx.widgets.get("_cell_browser_count_label").text() == (
        f"Showing {n - 1} / {n - 1} cells  ·  " + NOTICE_REMOVED)

    assert trc.withdraw_mask_ops(ctx, WELL, [erase["id"]]) == 1
    qtbot.waitUntil(lambda: len(loader.asked) == 2, timeout=20000)
    assert _first_timepoint_ids(ctx) == ["1", "2", "7", "8"] and loader.asked[-1] == ["1", "2", "7", "8"]
    assert ctx.widgets.get("_cell_browser_count_label").text() == f"Showing {n} / {n} cells"


def test_a_saved_set_lists_a_member_that_failed_qc_but_not_one_the_editor_erased(qtbot, world, monkeypatch):
    """The saved-set source applies no verdict of its own (the set is the user's list), except that an erased cell has
    no mask left. Nucleus 2 fails QC and stays; nucleus 1 is erased and goes. Putting the exclusion only in the
    criteria branch of ``_source_mask`` leaves 1 listed."""
    from review.core.cell_sets import add_set
    from review.features.image_browser.cell_browser import controller as C

    monkeypatch.setattr(C, "load_next_page", lambda ctx: None)
    ctx = _page(qtbot, world, "Cell Browser")
    add_set(ctx, [(WELL, "001", "00h00m", 1), (WELL, "001", "00h00m", 2)], source="test", name="Pair")
    _edit(world, ctx, world.op("delete", label=1))
    frame = dl.get_rows(ctx, WELL)
    frame["QC_Pass"] = 1
    frame.loc[frame["nucleus_id"].astype(str) == "2", "QC_Pass"] = 0
    ctx.runtime.cell_browser.state.saved_cells = "Pair"
    listed = C.collect_cells(ctx, [], None, None, None, live_sync=True)
    assert sorted(str(c.nucleus_id) for c in listed) == ["2"], [str(c.nucleus_id) for c in listed]


def _only_nucleus_1_at_the_first_timepoint(monkeypatch):
    from review.features.image_browser.cell_browser import collect as K
    from review.features.image_browser.cell_browser import controller as C

    monkeypatch.setattr(C, "read_criteria", lambda ctx: [K.Criterion("nucleus_id", 1, 1)])
    monkeypatch.setattr(C, "read_timepoints", lambda ctx: [0.0])


def test_an_erase_that_empties_the_gallery_is_undone_by_its_withdrawal_and_the_buttons_come_back(
        qtbot, world, monkeypatch):
    """The gallery lists one cell. Erasing it leaves the gallery empty (with the removal named and Generate usable, not
    stuck on "Loading…"); withdrawing the erase brings it back. Judging the early returns on the list before the
    re-collect, as the first version did, never brought it back and dropped the notice from the count line."""
    from review.features.tracking import controller as trc
    from tests.test_tracking_mask_edit_reaches_every_page import _op

    _only_nucleus_1_at_the_first_timepoint(monkeypatch)
    ctx, loader = _open_gallery(qtbot, world, monkeypatch)
    assert _first_timepoint_ids(ctx) == ["1"]
    cb = ctx.runtime.cell_browser
    erase = _op(world, "delete", label=1)
    cb.generate_btn.setEnabled(False)                 # a page was being composed when the landing arrived
    cb.generate_btn.setText("Loading…")
    trc.apply_mask_ops(ctx, WELL, [erase])
    qtbot.waitUntil(lambda: cb.state.cells == [], timeout=20000)
    assert cb.generate_btn.isEnabled() and cb.generate_btn.text() == "Generate"
    assert cb.state.loading_page is False
    assert ctx.widgets.get("_cell_browser_count_label").text().endswith("  ·  " + NOTICE_REMOVED)

    assert trc.withdraw_mask_ops(ctx, WELL, [erase["id"]]) == 1
    qtbot.waitUntil(lambda: bool(loader.asked) and loader.asked[-1] == ["1"], timeout=20000)
    assert _first_timepoint_ids(ctx) == ["1"]
    assert ctx.widgets.get("_cell_browser_count_label").text() == "Showing 1 / 1 cells"


def test_erasing_a_cell_listed_past_the_loaded_tiles_leaves_the_loaded_count_alone(qtbot, world, monkeypatch):
    """Two of the first timepoint's four cells are loaded (1 and 2). Erasing nucleus 8, which is listed after them,
    leaves two tiles; erasing nucleus 1, which is one of them, leaves one. Crediting the shorter list to the loaded
    tiles takes a tile away in both."""
    from review.features.tracking import controller as trc
    from tests.test_tracking_mask_edit_reaches_every_page import _op

    ctx, loader = _open_gallery(qtbot, world, monkeypatch)
    st = ctx.runtime.cell_browser.state
    ids = [str(c.nucleus_id) for c in st.cells]
    assert ids[:4] == ["1", "2", "7", "8"], ids
    st.loaded = 2
    trc.apply_mask_ops(ctx, WELL, [_op(world, "delete", label=8)])
    qtbot.waitUntil(lambda: len(st.cells) == len(ids) - 1, timeout=20000)
    assert st.loaded == 2 and loader.asked[-1] == ["1", "2"]
    trc.apply_mask_ops(ctx, WELL, [_op(world, "delete", label=1)])
    qtbot.waitUntil(lambda: len(st.cells) == len(ids) - 2, timeout=20000)
    assert st.loaded == 1 and loader.asked[-1] == ["2"]


def test_a_reshape_that_moves_a_cell_in_a_measurement_sort_leaves_the_loaded_count_alone(qtbot, world, monkeypatch):
    """Sorted by area, largest first, with two tiles loaded: redrawing nucleus 2 to a 3 x 3 polygon moves it from the
    top of the list towards its end. No cell left or joined, so two tiles stay loaded; placing the loaded count by the
    last on-screen cell's new position composes every cell up to it (17 here, up to the cap on a real gallery)."""
    from review.features.image_browser.cell_browser import collect as K
    from review.features.image_browser.cell_browser import controller as C
    from review.features.tracking import controller as trc
    from tests.test_tracking_mask_edit_reaches_every_page import _op

    monkeypatch.setattr(C, "read_sort_keys", lambda ctx: [K.SortKey("area_px", ascending=False)])
    ctx, loader = _open_gallery(qtbot, world, monkeypatch)
    st = ctx.runtime.cell_browser.state
    n = len(st.cells)
    st.loaded = 2
    shown_before = [(str(c.nucleus_id), c.tp_token) for c in st.cells[:2]]
    trc.apply_mask_ops(ctx, WELL, [_op(world, "redraw", label=2, polygon=INSIDE_NUCLEUS_2)])
    qtbot.waitUntil(lambda: bool(loader.asked), timeout=20000)
    assert len(st.cells) == n
    assert st.loaded == 2, f"{st.loaded} tiles loaded after a reshape that added and removed no cell (was {shown_before})"
    assert ("2", "00h00m") not in [(str(c.nucleus_id), c.tp_token) for c in st.cells[:2]], (
        "the reshaped cell did not move out of the top of the list: the fixture proves nothing")
