"""A plane the run did not measure can be shown, and is look-only with no outlines, and plane lists
number planes as the acquisition did.

The renderer cases go through the real Segmentation refresh (``test_zstack_segmentation._World``, which builds the real panel
and the Z bar), because the claim is about what the page draws for the plane the user stepped to, not about a helper's return
value. Every fixture is built so the right answer and the wrong one differ: a stride run whose measured planes are the
odd-numbered *indexes*, a best-focus field whose plane is not the first, and a cut file whose numbers are not 1 to 7."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.data import dataset_dims
from review.domain.z_view import NOT_MEASURED_SUFFIX, ZView, chip_text, is_measured_plane
from tests.test_zstack_segmentation import _World, _boundary_pixels, _render_ctx, _square_frame
from tests._real_state import app_state, viewer_ctx

#: The boundary colour the page paints a kept cell's outline in (``ReviewImageState.boundary_color``); no grey pixel equals it.
BOUNDARY = np.array([255, 64, 64], np.uint8)

# A stride run over 5 planes: indexes 1 and 3 (plane numbers 2 and 4) were measured, so index 0, 2 and 4 were not.
STRIDE = {"handling": "max", "planes_total": 5, "plane_indices": [1, 3], "page0_wells": []}
STRIDE_11 = {"handling": "max", "planes_total": 11, "plane_indices": [1, 3, 5, 7], "page0_wells": []}


# A best-focus run over a range and a stride of an 11-plane stack: only indexes 1, 3, 5, 7 (planes 2, 4, 6, 8) were searched.
BEST_FOCUS_RANGE = {"handling": "best_focus", "planes_total": 11, "plane_indices": [1, 3, 5, 7], "range_index": [1, 7],
                    "step_every": 2, "page0_wells": []}


# ── which planes a run measured ─────────────────────────────────────────────────────────────────────────────────────

IS_MEASURED = [
    ("stride: an index in plane_indices", 3, STRIDE_11, None, None, True),
    ("stride: an index between them", 2, STRIDE_11, None, None, False),
    ("stride: before the range", 0, STRIDE_11, None, None, False),
    ("plane run: its plane", 5, {"handling": "plane", "plane_index": 5, "planes_total": 11}, None, None, True),
    ("plane run: the one before", 4, {"handling": "plane", "plane_index": 5, "planes_total": 11}, None, None, False),
    ("best focus: the field's plane", 3, {"handling": "best_focus", "planes_total": 11}, {"best_focus_plane_index": 3}, None, True),
    ("best focus: another plane", 5, {"handling": "best_focus", "planes_total": 11}, {"best_focus_plane_index": 3}, None, False),
    ("legacy dataset: index 0", 0, {"handling": None}, None, None, True),
    ("legacy dataset: index 1", 1, {"handling": None}, None, None, False),
    ("no z block at all: index 1", 1, None, None, None, False),
    ("a well kept from an earlier version: index 0", 0, {**STRIDE_11, "page0_wells": ["A01"]}, None, "A01", True),
    ("a well kept from an earlier version: a stride plane", 3, {**STRIDE_11, "page0_wells": ["A01"]}, None, "A01", False),
    # A best-focus run given a range and a stride only searched those planes: the others are unmeasured in every field.
    ("best focus with a range: a plane outside it, no record", 0, BEST_FOCUS_RANGE, None, None, False),
    ("best focus with a range: a plane outside it, with a record", 3, BEST_FOCUS_RANGE, {"best_focus_plane_index": 5}, None, False),
    ("best focus with a range: the recorded plane", 5, BEST_FOCUS_RANGE, {"best_focus_plane_index": 5}, None, True),
    ("best focus with a range: a plane inside it, no record", 3, BEST_FOCUS_RANGE, None, None, True),
    ("best focus with a range: a plane inside it, another recorded", 3, BEST_FOCUS_RANGE, {"best_focus_plane_index": 5}, None, False),
    # Undefined is not zero: nothing says these planes were not measured, so they are not called so.
    ("best focus with no record: cannot say", 5, {"handling": "best_focus", "planes_total": 11}, None, None, True),
    ("max with no plane list: cannot say", 5, {"handling": "max", "planes_total": 11}, None, None, True),
]


@pytest.mark.parametrize("name,index,block,record,well,expected", IS_MEASURED, ids=[c[0] for c in IS_MEASURED])
def test_is_measured_plane(name, index, block, record, well, expected):
    assert is_measured_plane(index, block, field_record=record, well=well) is expected


# ── what the page draws ─────────────────────────────────────────────────────────────────────────────────────────────

def _outline_pixels(world) -> int:
    """How many pixels of the frame the page just drew are in the kept-cell outline colour."""
    rgb = world.ctx.runtime.review_image.base_rgb
    return int((rgb == BOUNDARY).all(axis=2).sum())


def _show(world, view):
    world.ctx.state.image_view.set_z_view(view)
    world.wait_for_frame()
    world.ctx.state.image_view.lut_by_channel["gfp"] = (0.0, 100.0)
    world.refresh()


def test_an_unmeasured_plane_draws_no_outlines(qtbot, tmp_path):
    world = _World(qtbot, tmp_path, block=STRIDE)
    measured = _outline_pixels(world)
    assert measured == 40, f"the 10 x 12 disc's outline as measured is 40 pixels, drew {measured}"

    _show(world, ZView("plane", 1))                    # measured by the run (index 1), but not the image it measured: dashed
    dashed = _outline_pixels(world)
    assert 0 < dashed < measured, f"{dashed} of {measured} outline pixels on a measured plane shown look-only"

    _show(world, ZView("plane", 0))                    # the run's stride never measured index 0: no outline at all
    painted = _outline_pixels(world)
    assert painted == 0, f"{painted} outline pixels on a plane the run did not measure (a dashed look-only outline is {dashed})"
    label = world.label
    assert label._mask_arr is None, "the hover and a click would still find the cell"
    assert world.status == ("Showing channel GFP. The run did not measure this plane, so no cells are outlined; "
                            "switch Show to As measured to see the measured cells.")
    for name in ("_review_image_delete_btn", "_review_image_crop_btn", "_review_image_edit_btn"):
        btn = world.ctx.widgets.get(name)
        assert not btn.isEnabled() and btn.toolTip() == "Switch Show to As measured to edit."

    _show(world, ZView.MEASURED)                       # and the outline is back as measured
    assert _outline_pixels(world) == measured and world.label._mask_arr is not None


def test_draw_review_image_paints_nothing_for_an_unmeasured_plane():
    from review.features.image_browser.review_image import display_view as R

    arr, mask = _square_frame()
    boundary = _boundary_pixels(mask)
    assert int(boundary.sum()) == 120

    def painted(unmeasured, view):
        ctx = _render_ctx()
        ctx.state.image_view.set_z_view(view)
        R.draw_review_image(ctx, arr, mask, {1: True}, unmeasured=unmeasured)
        return int((ctx.runtime.review_image.base_rgb == np.array([250, 10, 10], np.uint8)).all(axis=2).sum())

    assert painted(False, ZView("plane", 3)) > 0         # the dashed look-only outline is the thing it must not be
    assert painted(True, ZView("plane", 3)) == 0
    assert painted(True, ZView.MEASURED) == 0            # whatever the view says, the caller's word is the rule


def test_the_chip_says_not_measured(qtbot, tmp_path):
    world = _World(qtbot, tmp_path, block=STRIDE)
    _show(world, ZView("plane", 0))
    assert world.chip.isVisible() and world.chip.text() == "Raw · plane 1 of 5 · not measured"
    _show(world, ZView("plane", 1))
    assert world.chip.text() == "Raw · plane 2 of 5 · measured on max projection"
    assert "not measured" not in world.chip.text()
    # Text, without a widget: the stage leads, and a projection is never called unmeasured.
    assert chip_text(ZView("plane", 2), z_block=STRIDE_11, field_record=None) == "Plane 3 of 11 · not measured"
    assert chip_text(ZView("max"), z_block=STRIDE_11, field_record=None) == "Max of 11 planes · measured on max projection"


# ── plane lists ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _loaded_record(data_dir):
    """The copy of the dataset's acquisition record that ``DatasetState.begin_load`` holds (what ``source_planes`` reads)."""
    from review.domain.acquisition_time import read_acquisition_record

    return None if data_dir is None else read_acquisition_record(data_dir)[0]


def _ctx(block, data_dir=None):
    dataset = SimpleNamespace(pipeline_info={"z": block} if block else {}, data_dir=data_dir,
                              acquisition_record=_loaded_record(data_dir))
    return viewer_ctx(state=app_state(dataset=dataset))


def _write_cut_record(root, kept, total):
    from util.acquisition_record import new_record, new_timepoint, write_record

    record = new_record(source_files=["a.czi"])
    meta = new_timepoint()
    meta.update(z_planes=total, z_import="kept", z_plane_indices_kept=list(kept))
    record["timepoints"]["0h"] = meta
    record["tiles"].append({"well": "A01", "field": "f0", "timepoint": "0h", "mosaic_xy_px": None,
                            "stage_xy_um": None, "source_file": "a.czi"})
    (root / "in").mkdir(exist_ok=True)
    write_record(root, record)


def test_plane_options_mark_the_planes_a_stride_left_out():
    # Plane numbers 2, 4, 6, 8 were measured (indexes 1, 3, 5, 7 of 11); the others are marked, and the marked ones are
    # exactly the numbers 1, 3, 5, 7, 9, 10, 11.
    options = dataset_dims.plane_options(_ctx(STRIDE_11))
    assert len(options) == 11
    assert [i for _label, i in options] == list(range(11))
    marked = [label for label, _i in options if label.endswith(NOT_MEASURED_SUFFIX)]
    assert marked == [f"{n}{NOT_MEASURED_SUFFIX}" for n in (1, 3, 5, 7, 9, 10, 11)]
    assert [label for label, _i in options if not label.endswith(NOT_MEASURED_SUFFIX)] == ["2", "4", "6", "8"]


def test_a_best_focus_run_over_every_plane_marks_none_in_the_list():
    options = dataset_dims.plane_options(_ctx({"handling": "best_focus", "planes_total": 4}))
    assert options == [("1", 0), ("2", 1), ("3", 2), ("4", 3)]       # each field has its own; the list is the dataset's


def test_a_best_focus_run_marks_the_planes_outside_its_range():
    options = dataset_dims.plane_options(_ctx(BEST_FOCUS_RANGE))
    marked = [label for label, _i in options if label.endswith(NOT_MEASURED_SUFFIX)]
    assert marked == [f"{n}{NOT_MEASURED_SUFFIX}" for n in (1, 3, 5, 7, 9, 10, 11)]
    assert [label for label, _i in options if not label.endswith(NOT_MEASURED_SUFFIX)] == ["2", "4", "6", "8"]
    # The task's own block, whose indexes are the 1-based numbers 2, 4, 6, 8 read as indexes: indexes 0, 1, 3, 5, 7, 9, 10 marked.
    block = {"handling": "best_focus", "planes_total": 11, "plane_indices": [2, 4, 6, 8], "range_index": [2, 8], "step_every": 2}
    options = dataset_dims.plane_options(_ctx(block))
    assert [i for label, i in options if label.endswith(NOT_MEASURED_SUFFIX)] == [0, 1, 3, 5, 7, 9, 10]
    assert is_measured_plane(0, block) is False
    assert is_measured_plane(2, block) is True


def test_plane_options_use_original_numbers_for_a_cut_dataset(tmp_path):
    _write_cut_record(tmp_path, kept=range(2, 9), total=11)         # source indexes 2 to 8 of 11: numbers 3 to 9
    block = {"handling": "max", "planes_total": 7, "plane_indices": list(range(2, 9))}
    options = dataset_dims.plane_options(_ctx(block, tmp_path))
    assert options == [(str(n), i) for i, n in enumerate(range(3, 10))]
    assert options[0] == ("3", 0), "numbered from the cut file's own first page"
    # A record that does not describe a file of this depth does not renumber it.
    block6 = {**block, "planes_total": 6, "plane_indices": list(range(6))}
    assert dataset_dims.plane_options(_ctx(block6, tmp_path)) == [(str(i + 1), i) for i in range(6)]


def test_the_readout_of_a_cut_file_reads_the_source_numbers(qtbot, tmp_path):
    from PySide6.QtCore import Qt

    _write_cut_record(tmp_path, kept=range(2, 9), total=11)
    block = {"handling": "max", "planes_total": 7, "plane_indices": list(range(2, 9)), "page0_wells": []}
    world = _World(qtbot, tmp_path, block=block, depth=7)
    world.ctx.state.review_image.source_planes = None                 # the record was written after the first refresh
    world.ctx.state.dataset.acquisition_record = _loaded_record(tmp_path)
    world.refresh()
    qtbot.waitUntil(world.window.isActiveWindow, timeout=5000)        # the keys are scoped to the page in the active window
    assert world.bar.scrubber.readout.text() == "3 / 11", "the first page of source planes 3 to 9 of 11, not 1 / 7"
    world.press(Qt.Key_Period)
    world.wait_for_frame()
    assert world.ctx.state.image_view.z_view == ZView("plane", 1)
    assert world.bar.scrubber.readout.text() == "4 / 11"
    world.press(Qt.Key_Comma)
    world.press(Qt.Key_Comma)
    assert world.bar.scrubber.readout.text() == "3 / 11", "the first page clamps; nothing wraps"


def test_the_readout_of_an_uncut_file_is_the_files_own(qtbot, tmp_path):
    world = _World(qtbot, tmp_path, block={"handling": "max", "planes_total": 5, "plane_indices": list(range(5)),
                                            "page0_wells": []})
    assert world.bar.scrubber.readout.text() == "1 / 5"


def test_the_chip_on_a_best_focus_run_says_where_the_cells_are(qtbot, tmp_path, monkeypatch):
    from review.data import frame_load

    block = {"handling": "best_focus", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "page0_wells": []}
    monkeypatch.setattr(frame_load, "field_record", lambda *_a: {"best_focus_plane_index": 1})
    world = _World(qtbot, tmp_path, block=block)
    _show(world, ZView("plane", 3))
    assert world.chip.text() == "Raw · plane 4 of 5 · not measured (measured on best-focus plane 2)"
    assert _outline_pixels(world) == 0 and world.label._mask_arr is None
    _show(world, ZView("plane", 1))                    # the field's own plane: the image it measured, look-only
    assert world.chip.text() == "Raw · plane 2 of 5 · measured on best-focus plane 2"


def test_a_best_focus_field_with_no_record_keeps_the_look_only_fallback(qtbot, tmp_path, monkeypatch):
    from review.data import frame_load

    block = {"handling": "best_focus", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "page0_wells": []}
    monkeypatch.setattr(frame_load, "field_record", lambda *_a: {})
    world = _World(qtbot, tmp_path, block=block)
    _show(world, ZView("plane", 3))
    assert world.chip.text() == "Raw · plane 4 of 5 · measured on best-focus plane"      # not called unmeasured: nothing says so
    assert 0 < _outline_pixels(world), "dashed look-only outlines, as before"
    assert world.label._mask_arr is not None


def test_a_best_focus_plane_outside_the_range_is_unmeasured_without_a_record(qtbot, tmp_path, monkeypatch):
    from review.data import frame_load

    block = {"handling": "best_focus", "planes_total": 5, "plane_indices": [1, 3], "range_index": [1, 3], "step_every": 2,
             "page0_wells": []}
    monkeypatch.setattr(frame_load, "field_record", lambda *_a: {})
    world = _World(qtbot, tmp_path, block=block)
    _show(world, ZView("plane", 2))
    assert world.chip.text() == "Raw · plane 3 of 5 · not measured"
    assert _outline_pixels(world) == 0


def test_a_plane_run_names_its_own_plane_on_an_unmeasured_one(qtbot, tmp_path):
    block = {"handling": "plane", "planes_total": 5, "plane_index": 1, "plane_indices": [1], "page0_wells": []}
    world = _World(qtbot, tmp_path, block=block)
    _show(world, ZView("plane", 2))
    assert world.chip.text() == "Raw · plane 3 of 5 · not measured (measured on plane 2)"
    assert _outline_pixels(world) == 0


def test_a_stacked_legacy_dataset_shows_the_chip_with_the_bars_depth(qtbot, tmp_path, monkeypatch):
    # The panel's shell has no wells to count a file's depth from, so the one fallback that answers it is told 5.
    monkeypatch.setattr(dataset_dims, "_first_image_depth", lambda _ctx: 5)
    world = _World(qtbot, tmp_path, block=None, depth=5)
    assert world.chip.isVisible() and world.chip.text() == "As measured · plane 1 of 5"
    _show(world, ZView("plane", 2))
    assert world.chip.text() == "Raw · plane 3 of 5 · not measured"
    assert _outline_pixels(world) == 0 and world.label._mask_arr is None
    _show(world, ZView("plane", 0))
    assert world.chip.text() == "Raw · plane 1 of 5 · measured on plane 1"


def test_chip_label_and_readout_agree_on_a_cut_file(qtbot, tmp_path):
    from review.features.image_browser.image_table.image_compose import cell_z_token

    _write_cut_record(tmp_path, kept=range(2, 9), total=11)
    block = {"handling": "max", "planes_total": 7, "plane_indices": list(range(2, 9)), "page0_wells": []}
    world = _World(qtbot, tmp_path, block=block, depth=7)
    world.ctx.state.review_image.source_planes = None                 # the record was written after the first refresh
    world.ctx.state.dataset.acquisition_record = _loaded_record(tmp_path)
    view = ZView("plane", 0)
    _show(world, view)
    cell = {"chan": "gfp", "well": "A01", "fov": "F001", "tp": "0"}
    assert world.bar.scrubber.readout.text() == "3 / 11"
    assert world.chip.text() == "Raw · plane 3 of 11 · measured on max projection"
    assert cell_z_token(world.ctx, cell, view) == "Z:3/11"
    _show(world, ZView.MEASURED)
    assert world.chip.text() == "As measured · max of planes 3 to 9 of 11"


def test_the_text_of_a_cut_file_uses_the_source_numbers():
    numbers = tuple(range(3, 10))
    block = {"handling": "plane", "planes_total": 7, "plane_index": 3, "plane_indices": [3]}
    kw = {"numbers": numbers, "source_total": 11}
    assert chip_text(ZView("plane", 4), z_block=block, field_record=None, **kw) == "Plane 7 of 11 · not measured (measured on plane 4)"
    assert chip_text(ZView.MEASURED, z_block=block, field_record=None, **kw) == "As measured · plane 4 of 11"
    from review.domain.z_view import label_token

    assert label_token(ZView("plane", 0), z_block=block, field_record=None, **kw) == "Z:3/11"
    assert label_token(ZView.MEASURED, z_block=block, field_record=None, **kw) == "Z:4/11"
