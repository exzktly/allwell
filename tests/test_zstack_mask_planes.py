"""Review shows a plane's slice of a whole-volume dataset's masks, and mask edits are addressed by plane (Z-stack row V5).

Pure except the two tests that build Segmentation's page (``_World``): the mask the loader returns for each plane, the
signature the renderer's cache is keyed by, the per-plane apply of the mask-edit operations, the file's format version, the
sentences, and the Delete cell tool driven on a built page. A test that builds a real page says so in its name."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from pipeline.zstack import write_stack

H, W = 24, 30



# The mask-edit modules belong to the Tracking feature (``review.persistence.mask_edits`` is the Tracking editor's file, and
# the effective mask is applied by it): a build without the feature has no edits to address by plane, so these tests skip.
def _domain():
    return pytest.importorskip("review.domain.mask_edits", reason="the Tracking feature is not in this build")


def _persistence():
    return pytest.importorskip("review.persistence.mask_edits", reason="the Tracking feature is not in this build")


def _effective():
    return pytest.importorskip("review.data.effective_mask", reason="the Tracking feature is not in this build")


def _disc(row, col, radius=4):
    yy, xx = np.indices((H, W))
    return (yy - row) ** 2 + (xx - col) ** 2 <= radius**2


def _labels(kept=(0, 1, 2, 3, 4)):
    """A ``ZYX`` label stack of the measured planes *kept*: cell 1 on acquisition planes 0-2, cell 2 on planes 2-4, so no two
    planes hold the same ids and the first page (what the fixed-page reading returns) is plane 0's only."""
    stack = np.zeros((len(kept), H, W), np.int32)
    for page, plane in enumerate(kept):
        if plane <= 2:
            stack[page][_disc(8, 8)] = 1
        if plane >= 2:
            stack[page][_disc(14, 20)] = 2
    return stack


def _ids(array):
    return sorted(int(v) for v in np.unique(array) if v)


def _mask_ctx(tmp_path, kept=(0, 1, 2, 3, 4), *, tag=True):
    """A ctx and cache holding one mask member, the label stack of acquisition planes *kept* (tagged with them when *tag*)."""
    from review.data import image_discovery as D

    D.invalidate_decode_cache()
    path = tmp_path / "A01_DAPI_F001_0_labels.tif"
    write_stack(path, _labels(kept), z_step_um=None, plane_indices=list(kept) if tag else None)
    ref = D.ImgRef(disk_path=path)
    cache = {("A01", "__mask__", "raw"): {("F001", "0"): ref}}
    dataset = SimpleNamespace(pipeline_info={"z": {"handling": "volume", "planes_total": 5, "plane_indices": list(kept)}},
                              acquisition_record=None, data_dir=tmp_path)
    return SimpleNamespace(state=SimpleNamespace(dataset=dataset)), cache, ref


def test_the_mask_follows_the_plane(tmp_path):
    from review.data.frame_load import load_mask_array

    ctx, cache, _ref = _mask_ctx(tmp_path)
    shown = {plane: _ids(load_mask_array(ctx, cache, "A01", "0", "F001", plane=plane)) for plane in range(5)}
    assert shown == {0: [1], 1: [1], 2: [1, 2], 3: [2], 4: [2]}
    # the fixed-page reading, which is what the loader did before it knew about planes, answers plane 0 for every plane
    assert _ids(load_mask_array(ctx, cache, "A01", "0", "F001")) == [1]


def test_a_strided_run_maps_planes_through_the_indices(tmp_path):
    from review.data.frame_load import load_mask_array

    ctx, cache, _ref = _mask_ctx(tmp_path, kept=(0, 2, 4))
    notes: dict = {}
    assert _ids(load_mask_array(ctx, cache, "A01", "0", "F001", plane=4)) == [2]        # page 2, not page 4 (which is not there)
    assert _ids(load_mask_array(ctx, cache, "A01", "0", "F001", plane=2)) == [1, 2]     # page 1; by position it would be plane 1's
    skipped = load_mask_array(ctx, cache, "A01", "0", "F001", plane=3, frame_notes=notes)
    assert skipped is None
    assert notes[("A01", "0", "F001")].startswith("Plane 4 is not held by this file"), notes


def test_a_plane_the_run_did_not_measure_is_not_a_decode_failure(tmp_path):
    from review.data.frame_load import load_mask_array

    ctx, cache, _ref = _mask_ctx(tmp_path, kept=(0, 2, 4))
    failed: set = set()
    assert load_mask_array(ctx, cache, "A01", "0", "F001", decode_errors=failed, plane=1) is None
    assert failed == set(), "a plane left out by the run's stride is absent, not undecodable"


def test_the_signature_changes_with_the_plane():
    from review.data import mask_source

    mask_source.register_mask_source(lambda ctx, well, fov, tp, original, plane_indices=None: original,
                                     lambda ctx, well: ("corrections.json", 120, 7))
    try:
        ctx = SimpleNamespace()
        five, six = mask_source.mask_signature(ctx, "A01", plane=4), mask_source.mask_signature(ctx, "A01", plane=5)
        assert five == (("corrections.json", 120, 7), 4) and six == (("corrections.json", 120, 7), 5)
        assert mask_source.mask_signature(ctx, "A01") == ("corrections.json", 120, 7), "no plane: the well's key as it was"
    finally:
        mask_source.clear_mask_source()


def test_edit_frame_mask_passes_the_stacks_plane_indices_to_the_source():
    from review.data import mask_source

    seen = []
    mask_source.register_mask_source(lambda ctx, well, fov, tp, original, plane_indices=None: seen.append(plane_indices) or original,
                                     lambda ctx, well: None)
    try:
        frame = np.zeros((3, 3), np.int32)
        mask_source.edit_frame_mask(SimpleNamespace(), "A01", "1", "0", frame, plane_indices=(0, 2, 4))
        mask_source.edit_frame_mask(SimpleNamespace(), "A01", "1", "0", frame)
        assert seen == [(0, 2, 4), None]
    finally:
        mask_source.clear_mask_source()


# ── the operations ───────────────────────────────────────────────────────────────────────────────────────────────

FRAME = {"fov": "1", "timepoint": "0", "frames": {}}


def _op(kind, **keys):
    return {"op": kind, "id": keys.pop("id", "a" * 32), **FRAME, **keys}


def _square(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def test_a_pixel_op_lands_on_its_plane_only():
    domain = _domain()
    apply_mask_edits = domain.apply_mask_edits

    stack = _labels()
    out, report = apply_mask_edits(
        stack, [_op("add", label=7, polygon=_square(0, 0, 4, 4), plane_index=3)], None)
    assert report.applied == ("a" * 32,) and report.not_applicable == ()
    assert [int((page == 7).sum()) for page in out] == [0, 0, 0, 16, 0], "the new cell is on plane 3 and on no other"
    # a plane index is the acquisition's: a stack of planes 0, 2, 4 puts plane 4 on its third page, never its fifth
    out, _ = apply_mask_edits(_labels((0, 2, 4)), [_op("add", label=7, polygon=_square(0, 0, 4, 4), plane_index=4)], None,
                              plane_indices=(0, 2, 4))
    assert [int((page == 7).sum()) for page in out] == [0, 0, 16]
    assert np.array_equal(stack, _labels()), "the input is never written"


def test_delete_without_a_plane_clears_every_plane():
    domain = _domain()
    apply_mask_edits = domain.apply_mask_edits

    out, report = apply_mask_edits(_labels(), [_op("delete", label=1)], None)
    assert not (out == 1).any() and (out == 2).sum() == (_labels() == 2).sum()
    assert report.removed == frozenset({1})


def test_a_pixel_op_without_a_plane_on_a_volume_is_refused():
    domain = _domain()
    REASON_NO_PLANE = domain.REASON_NO_PLANE
    REASON_PLANE_NOT_HELD = domain.REASON_PLANE_NOT_HELD
    apply_mask_edits = domain.apply_mask_edits

    stack = _labels()
    for kind, keys in (("add", {"label": 7, "polygon": _square(0, 0, 4, 4)}),
                       ("redraw", {"label": 1, "polygon": _square(0, 0, 4, 4)}),
                       ("paint", {"label": 9, "rle": [0, 3]})):
        out, report = apply_mask_edits(stack, [_op(kind, **keys)], None)
        assert report.not_applicable == (("a" * 32, REASON_NO_PLANE),), kind
        assert np.array_equal(out, stack), f"a {kind} with no plane is not applied to a guessed one"
    out, report = apply_mask_edits(stack, [_op("add", label=7, polygon=_square(0, 0, 4, 4), plane_index=9)], None)
    assert report.not_applicable == (("a" * 32, REASON_PLANE_NOT_HELD),)


def test_split_check_refuses_an_erase_that_cuts_a_cell_in_z():
    domain = _domain()
    apply_mask_edits = domain.apply_mask_edits
    split_check = domain.split_check
    from review.domain.z_view import split_refusal

    stack = np.zeros((3, 6, 6), np.int32)
    stack[:, 2:4, 2:4] = 41                                   # cell 41 is a column through three planes
    middle, report = apply_mask_edits(stack, [_op("delete", label=41, plane_index=1)], None)
    assert report.applied == () and report.not_applicable == (("a" * 32, split_refusal(41)),)
    assert split_refusal(41) == "This would split cell 41 into two objects. Erase it on every plane, or delete it."
    assert np.array_equal(middle, stack), "a refused erase changes nothing"
    end, report = apply_mask_edits(stack, [_op("delete", label=41, plane_index=2)], None)
    assert report.applied == ("a" * 32,) and (end[2] == 0).all() and (end[:2] == 41).any()
    cut = stack.copy()
    cut[1] = 0
    assert not split_check(end, 41) and split_check(cut, 41)


def test_split_check_is_26_connected_not_6():
    """Two planes whose cell shows only a diagonal neighbour in the next plane are one cell: with 6-connectivity the accepted
    erase below would read as a split."""
    domain = _domain()
    apply_mask_edits = domain.apply_mask_edits
    split_check = domain.split_check

    stack = np.zeros((3, 6, 6), np.int32)
    stack[0, 1, 1] = 5          # touches plane 1's pixel only at a corner (a diagonal neighbour)
    stack[1, 2, 2] = 5
    stack[1, 2, 3] = 5
    stack[2, 3, 3] = 5
    assert not split_check(stack, 5)
    out, report = apply_mask_edits(stack, [_op("delete", label=5, plane_index=2)], None)
    assert report.applied == ("a" * 32,), report.not_applicable
    assert (out == 5).sum() == 3


# ── the file ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _written_version(tmp_path, *ops):
    persistence = _persistence()
    append_ops = persistence.append_ops
    mask_edits_path = persistence.mask_edits_path

    append_ops(tmp_path, "A01", list(ops))
    return json.loads(mask_edits_path(tmp_path, "A01").read_text(encoding="utf-8"))["format_version"]


def test_format_2_is_written_only_when_an_op_has_a_plane(tmp_path):
    flat = _op("delete", label=3, id="b" * 32)
    assert _written_version(tmp_path, flat) == 1, "a 2-D dataset's file stays readable by an older build"
    assert _written_version(tmp_path, _op("add", label=7, polygon=_square(0, 0, 4, 4), plane_index=3, id="c" * 32)) == 2
    persistence = _persistence()
    remove_ops = persistence.remove_ops

    remove_ops(tmp_path, "A01", ["c" * 32])
    persistence = _persistence()
    mask_edits_path = persistence.mask_edits_path

    assert json.loads(mask_edits_path(tmp_path, "A01").read_text(encoding="utf-8"))["format_version"] == 1


def test_a_version_1_file_reads_as_before(tmp_path):
    persistence = _persistence()
    mask_edits_path = persistence.mask_edits_path
    read_mask_edits = persistence.read_mask_edits

    path = mask_edits_path(tmp_path, "A01")
    path.parent.mkdir(parents=True)
    old = _op("delete", label=3, id="d" * 32)
    path.write_text(json.dumps({"format_version": 1, "ops": [old]}), encoding="utf-8")
    assert read_mask_edits(tmp_path, "A01") == [old]


def test_an_older_build_refuses_a_version_2_file_it_would_misapply(tmp_path, monkeypatch):
    """What the older build does is its own ``EditsFormatTooNew``: read here with the version it knew (1)."""
    persistence = _persistence()

    _written_version(tmp_path, _op("add", label=7, polygon=_square(0, 0, 4, 4), plane_index=3, id="e" * 32))
    monkeypatch.setattr(persistence, "MASK_EDITS_FORMAT_VERSION", 1)
    with pytest.raises(persistence.EditsFormatTooNew):
        persistence.read_mask_edits(tmp_path, "A01")


def test_a_plane_index_is_an_integer_and_a_merge_has_none(tmp_path):
    persistence = _persistence()
    append_ops = persistence.append_ops

    for bad in (-1, 2.5, "3", True):
        with pytest.raises(ValueError, match="plane_index"):
            append_ops(tmp_path, "A01", [_op("delete", label=3, plane_index=bad)])
    with pytest.raises(ValueError, match="plane_index"):
        append_ops(tmp_path, "A01", [_op("merge", labels=[1, 2], into=1, plane_index=1)])


def test_the_effective_frame_of_a_volume_applies_each_edit_to_its_plane_and_a_lone_slice_is_no_volume(tmp_path):
    effective_frame = _effective().effective_frame
    append_ops = _persistence().append_ops

    append_ops(tmp_path, "A01", [_op("add", label=7, polygon=_square(0, 0, 4, 4), plane_index=3, id="1" * 32),
                                 _op("add", label=8, polygon=_square(10, 10, 14, 14), plane_index=1, id="2" * 32)])
    stack = _labels()
    whole = effective_frame(tmp_path, "A01", "1", "0", stack, plane_indices=(0, 1, 2, 3, 4), schema=None, sep=None)
    assert [_ids(page) for page in whole.mask] == [[1], [1, 8], [1, 2], [2, 7], [2]]
    lone = effective_frame(tmp_path, "A01", "1", "0", stack[3], schema=None, sep=None)
    assert lone.problem and np.array_equal(lone.mask, stack[3]), "a 2-D slice is not edited on a guessed plane"


# ── the words ────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_edit_sentences():
    from review.domain.z_view import delete_notice, edit_notice, reshaped_notice, split_refusal

    assert edit_notice(6, 11) == "Editing plane 6 of 11. A cell here is one object through its planes."
    assert edit_notice(6, None) == "Editing plane 6. A cell here is one object through its planes."
    assert delete_notice(4, 8) == "Delete removes the cell from every plane (4 to 8)."
    assert delete_notice(5, 5) == "Delete removes the cell from every plane (5)."
    assert reshaped_notice(41, 6) == "Cell 41 reshaped on plane 6. Volume and Z extent re-measured."
    assert split_refusal(41) == "This would split cell 41 into two objects. Erase it on every plane, or delete it."


VOLUME = {"handling": "volume", "planes_total": 11, "plane_indices": list(range(2, 9))}


def test_one_middle_plane_rule_serves_the_opening_plane_and_the_blank_fields_reference_plane():
    """Four planes: the upper middle (index 2), not the lower one, whichever of the two callers asks."""
    from pipeline.zstack import middle_plane
    from review.domain.z_view import volume_default_plane

    assert middle_plane([3, 1, 0, 2]) == 2 and middle_plane([4]) == 4 and middle_plane([]) is None
    assert volume_default_plane({"plane_indices": [1, 3, 5, 7]}) == 5, "the middle of the measured planes, as an acquisition index"
    assert volume_default_plane({"planes_total": 4}) == 2


def test_every_page_to_acquisition_conversion_goes_through_the_plane_index_rule(monkeypatch):
    """A cut file holds acquisition planes 2, 4, 6 (plane numbers 3, 5, 7) as pages 0, 1, 2. The page a user picked is turned
    into the plane the run knows by ``plane_number`` / ``plane_index``, in each of the three places that need it."""
    from review.data import dataset_dims
    from review.data.volume_mask import shown_plane
    from review.domain.z_view import ZRead, is_measured_plane

    numbers = (3, 5, 7)
    assert [shown_plane(ZRead("plane", page), numbers) for page in range(3)] == [2, 4, 6]
    block = {"handling": "max", "planes_total": 3, "plane_indices": [2, 6]}
    assert [is_measured_plane(page, block, numbers=numbers) for page in range(3)] == [True, False, True]
    monkeypatch.setattr(dataset_dims, "source_planes", lambda ctx: ((2, 4, 6), 7))
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(pipeline_info={"z": block})))
    assert dataset_dims.plane_options(ctx) == [("3", 0), ("5 (not measured)", 1), ("7", 2)]


def test_the_reviewers_blank_reference_read_is_the_shared_middle_plane():
    """``reference_read`` for a blank best-focus field names the upper middle plane of an even number, from ``middle_plane``."""
    from review.domain.z_view import reference_read

    read = reference_read({"handling": "best_focus"}, 4, blank=True, phase=False)
    assert (read.kind, read.plane_index) == ("plane", 2)


def test_the_blank_fields_reference_plane_is_the_shared_middle_plane(tmp_path):
    from pipeline.io import load_2d_reduced
    from pipeline.zstack import ZSpec

    stack = np.zeros((4, 6, 6), np.uint16)
    path = tmp_path / "blank.tif"
    write_stack(path, stack, z_step_um=None)
    frame = load_2d_reduced(path, ZSpec(handling="best_focus"), blank=True)
    assert frame.plane_index == 2, "a blank field's reference is the shared upper-middle plane of four"


@pytest.mark.parametrize("view,expected", [
    ("plane5", "Plane 6 of 11 · measured as a whole volume"),
    ("max", "Max of 11 planes · measured as a whole volume"),
    ("mean", "Mean of 11 planes · measured as a whole volume"),
    ("plane1", "Plane 2 of 11 · not measured (run used planes 3 to 9)"),
])
def test_the_chip_of_a_whole_volume(view, expected):
    from review.domain.z_view import ZView, chip_text

    shown = ZView("plane", int(view[5:])) if view.startswith("plane") else ZView(view)
    assert chip_text(shown, z_block=VOLUME, field_record=None) == expected
    assert chip_text(shown, z_block=VOLUME, field_record=None, stage="Raw").startswith("Raw · ")


def test_a_plane_is_the_measured_data_and_only_a_projection_is_look_only():
    from review.domain.z_view import ZView, is_look_only, volume_default_plane

    assert [is_look_only(v, volume=True) for v in (ZView.MEASURED, ZView("plane", 3), ZView("max"), ZView("mean"))] == [
        False, False, True, True]
    assert is_look_only(ZView("plane", 3)) is True, "in a dataset of one image per stack a plane is still a look"
    assert volume_default_plane(VOLUME) == 5, "the middle of planes 2 to 8"
    assert volume_default_plane({"handling": "volume", "plane_indices": [0, 2, 4, 6]}) == 4, "the upper middle of four"
    assert volume_default_plane({"handling": "volume", "planes_total": 5}) == 2


# ── Segmentation's page, built for real ───────────────────────────────────────────────────────────────────────────

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QVBoxLayout, QWidget  # noqa: E402

DEPTH = 5


class _World:
    """A built Segmentation panel on a one-field whole-volume dataset: a raw stack whose plane *k* is flat at ``10 * (k + 1)``,
    a label stack of cell 1 (planes 0-2) and cell 2 (planes 2-4), and the corrected stack (read when Stage is Corrected)."""

    def __init__(self, qtbot, tmp_path, *, kept=(0, 1, 2, 3, 4)):
        from review.core.ui_helpers import set_combo_values
        from review.data import image_discovery as D
        from review.features.image_browser.review_image import renderer as R
        from review.features.preview.panel_view import build_review_image_panel
        from tests._minimal_shell import minimal_shell

        self.R, self.qtbot, self.kept = R, qtbot, tuple(kept)
        self.ctx, self.window = minimal_shell(qtbot)
        ctx = self.ctx
        self.window._ctx, self.window._app_state, self.window._features = ctx, ctx.state, ctx.features
        frame = QWidget()
        QVBoxLayout(frame)
        self.window.setCentralWidget(frame)
        build_review_image_panel(ctx, frame)
        self.window.resize(1100, 800)
        self.window.show()
        qtbot.waitExposed(self.window)
        D.invalidate_decode_cache()
        raw = np.zeros((DEPTH, H, W), np.uint16)
        for k in range(DEPTH):
            raw[k] = 10 * (k + 1)
        raw_path = tmp_path / "A01_GFP_F001_0.tif"
        write_stack(raw_path, raw, z_step_um=None)
        tophat_path = tmp_path / "A01_GFP_F001_0_tophat.tif"
        write_stack(tophat_path, raw[list(self.kept)] + 1, z_step_um=None, plane_indices=list(self.kept))
        self.mask_path = tmp_path / "A01_GFP_F001_0_labels.tif"
        write_stack(self.mask_path, _labels(self.kept), z_step_um=None, plane_indices=list(self.kept))
        key = ("F001", "0")
        ctx.state.dataset.data_dir = tmp_path
        csv = tmp_path / "A01.csv"
        csv.write_text("well,fov,timepoint,timepoint_hours,channel,nucleus_id,area_px,gfp_mean_intensity\n"
                       "A01,F001,0,0.0,gfp,1,120,25.0\nA01,F001,0,0.0,gfp,2,120,25.0\n")
        ctx.state.repo.load_well("A01", csv)
        pv = ctx.state.preview
        pv.selected_well = "A01"
        pv.fluor = {key: D.ImgRef(disk_path=raw_path)}
        pv.tophat_fluor = {key: D.ImgRef(disk_path=tophat_path)}
        pv.mask = {key: D.ImgRef(disk_path=self.mask_path)}
        block = {"handling": "volume", "planes_total": DEPTH, "plane_indices": list(self.kept), "page0_wells": []}
        ctx.state.dataset.pipeline_info = {"available_timepoints": ["0"], "z": block}
        ctx.state.channel.active_image_channel = "gfp"
        R._offer(ctx.widgets.get("_review_image_fov_menu"), ["F001"], set_combo_values)
        self.refresh()

    def refresh(self):
        self.R.refresh_review_image_ctx(self.ctx)

    @property
    def view(self):
        return self.ctx.state.image_view.z_view

    @property
    def chip(self):
        return self.ctx.widgets.get("_review_image_z_chip")

    @property
    def mask(self):
        return self.ctx.runtime.review_image.label._mask_arr

    def show(self, view):
        self.ctx.state.image_view.set_z_view(view)
        self.refresh()


@pytest.fixture
def world(qtbot, tmp_path):
    from review.data import image_discovery as D

    w = _World(qtbot, tmp_path)
    yield w
    D.invalidate_decode_cache()


def test_the_page_opens_on_the_middle_plane_and_says_it_is_measured_as_a_volume(world):
    from review.domain.z_view import ZView

    assert world.view == ZView("plane", 2), "no As measured in a volume: the page opens on the middle measured plane"
    assert world.chip.text() == "Plane 3 of 5 · measured as a whole volume"
    assert _ids(world.mask) == [1, 2]


def test_stepping_the_bar_changes_the_outlines_the_page_draws_with_a_real_page(world):
    from review.domain.z_view import ZView

    seen = {}
    for plane in range(DEPTH):
        world.show(ZView("plane", plane))
        seen[plane] = _ids(world.mask)
    assert seen == {0: [1], 1: [1], 2: [1, 2], 3: [2], 4: [2]}, "the outlines belong to the shown plane, not to the first page"


def test_a_strided_page_draws_each_planes_own_cell_and_names_a_skipped_plane_not_measured(qtbot, tmp_path):
    from review.domain.z_view import ZView

    w = _World(qtbot, tmp_path, kept=(0, 2, 4))
    w.show(ZView("plane", 4))
    assert _ids(w.mask) == [2] and w.chip.text() == "Plane 5 of 5 · measured as a whole volume"
    w.show(ZView("plane", 3))
    assert w.chip.text() == "Plane 4 of 5 · not measured (run used planes 1, 3, 5)"
    assert w.mask is None or not w.mask.any(), "a plane the run skipped has no outlines at all"


def test_a_projection_is_look_only_with_the_reason_and_dashed_footprints(world):
    from review.domain.z_view import EDIT_PROJECTION, ZView

    world.show(ZView("max"))
    assert world.chip.text() == "Max of 5 planes · measured as a whole volume"
    assert _ids(world.mask) == [1, 2]
    tools = [world.ctx.widgets.get_or_none(name) for name in world.R.CELL_TOOLS]
    assert tools and all(not t.isEnabled() and t.toolTip() == EDIT_PROJECTION for t in tools if t is not None)
    assert EDIT_PROJECTION == "Switch Show to Plane to edit."


def test_edit_tools_are_disabled_under_a_projection_with_the_reason_and_back_on_a_plane(world):
    from review.domain.z_view import EDIT_PROJECTION, ZView

    names = [n for n in world.R.CELL_TOOLS if world.ctx.widgets.get_or_none(n) is not None]
    world.show(ZView("mean"))
    assert [(world.ctx.widgets.get(n).isEnabled(), world.ctx.widgets.get(n).toolTip()) for n in names] == [
        (False, EDIT_PROJECTION)] * len(names)
    world.show(ZView("plane", 1))
    assert all(world.ctx.widgets.get(n).isEnabled() for n in names), "a plane is the measured data: its tools are on"


def _click_delete(world, monkeypatch, label_id):
    """Arm Delete and click cell *label_id* on the page's shown plane; return the status line it set and what it wrote."""
    from PySide6.QtCore import QPointF

    from review.features.image_browser.review_image import controller as C

    world.R.set_review_image_include_mode(world.ctx, True)
    messages, written = [], []
    world.ctx.notify.set_status = messages.append
    monkeypatch.setattr(C, "set_review_cell_included", lambda ctx, fov, tp, nid, value: written.append((nid, value)))
    label = world.ctx.runtime.review_image.label
    label._mask_arr = world.mask
    row, col = np.argwhere(world.mask == label_id)[0]
    world.ctx.runtime.review_image.scale = 1.0
    pm = label.pixmap()
    off_x, off_y = max(0, (label.width() - pm.width()) // 2), max(0, (label.height() - pm.height()) // 2)
    event = SimpleNamespace(position=lambda: QPointF(float(col + off_x), float(row + off_y)))
    C.on_review_image_click.__wrapped__(world.ctx, event, SimpleNamespace(info=lambda *a, **k: None))
    return messages, written


def test_the_delete_notice_names_the_cells_planes_with_a_real_page(world, monkeypatch):
    from review.domain.z_view import ZView

    world.show(ZView("plane", 1))
    messages, written = _click_delete(world, monkeypatch, 1)
    assert written == [("1", "0")]
    assert messages and messages[-1].endswith("Delete removes the cell from every plane (1 to 3).")
    world.R.set_review_image_include_mode(world.ctx, False)
    messages.clear()
    world.R.set_review_image_include_mode(world.ctx, True)
    assert messages[-1].endswith("Editing plane 2 of 5. A cell here is one object through its planes.")


def test_the_delete_notice_of_a_strided_run_names_acquisition_planes_not_pages(qtbot, tmp_path, monkeypatch):
    """Kept planes 0, 2, 4: cell 2 is on the pages 1 and 2, which are acquisition planes 2 and 4 (planes 3 to 5 as a person
    reads them). A notice built from the page numbers would read ``2 to 3``."""
    from review.domain.z_view import ZView

    w = _World(qtbot, tmp_path, kept=(0, 2, 4))
    w.show(ZView("plane", 4))
    messages, _written = _click_delete(w, monkeypatch, 2)
    assert messages[-1].endswith("Delete removes the cell from every plane (3 to 5).")


class _Corrected:
    """The Tracking feature's mask source registered for one test, so a page draws the saved corrections as the app does."""

    def __enter__(self):
        from review.data import effective_mask_source, mask_source

        self.calls = []

        def edit(ctx, well, fov, tp, original, plane_indices=None):
            self.calls.append(plane_indices)
            return effective_mask_source.edit_frame(ctx, well, fov, tp, original, plane_indices)

        mask_source.register_mask_source(edit, effective_mask_source.signature)
        return self

    def __exit__(self, *exc):
        from review.data import mask_source

        mask_source.clear_mask_source()


def test_a_planes_view_of_a_refused_split_still_shows_the_cell_with_a_real_page(world):
    """Cell 1 is a column on planes 0 to 2 and the saved correction erases it on plane 1 only: the volume refuses it (it would
    cut the cell in two), so the page on plane 1 draws the cell as it was. Editing the shown slice alone would erase it."""
    from review.domain.z_view import ZView

    _domain()
    _persistence().append_ops(world.ctx.state.dataset.data_dir, "A01",
                              [_op("delete", label=1, plane_index=1, fov="F001", id="3" * 32)])
    with _Corrected():
        world.show(ZView("plane", 1))
        assert _ids(world.mask) == [1], "the refused erase leaves cell 1 on plane 1"
        world.show(ZView("plane", 0))
        assert _ids(world.mask) == [1]
        world.show(ZView("plane", 2))
        assert _ids(world.mask) == [1, 2]


def test_a_planes_view_of_a_redraw_that_grows_a_cell_onto_a_new_plane_with_a_real_page(world):
    """Cell 1 is on planes 0 to 2; a correction redraws it on plane 3, where it is not. The volume accepts that (the cell grows
    one plane), so plane 3 draws it. Editing plane 3's slice alone refuses it with ``the cell is not in this frame``."""
    from review.domain.z_view import ZView

    _domain()
    _persistence().append_ops(world.ctx.state.dataset.data_dir, "A01",
                              [_op("redraw", label=1, polygon=_square(6, 6, 11, 11), plane_index=3, fov="F001", id="4" * 32)])
    with _Corrected():
        world.show(ZView("plane", 3))
        assert _ids(world.mask) == [1, 2], "cell 1 now reaches plane 3"
        world.show(ZView("plane", 4))
        assert _ids(world.mask) == [2], "and no further"


def test_stepping_the_bar_applies_the_saved_corrections_to_the_volume_once_with_a_real_page(world):
    from review.domain.z_view import ZView

    _domain()
    _persistence().append_ops(world.ctx.state.dataset.data_dir, "A01",
                              [_op("redraw", label=1, polygon=_square(6, 6, 11, 11), plane_index=3, fov="F001", id="4" * 32)])
    with _Corrected() as source:
        for plane in (3, 4, 3, 2, 1):
            world.show(ZView("plane", plane))
        assert source.calls == [(0, 1, 2, 3, 4)], "the whole stack is edited once for the field, whichever plane is shown"


def test_as_measured_is_not_offered_for_a_volume_with_a_real_page(world):
    """The Show list of a whole-volume dataset has no *As measured*: the entry is greyed with the reason and left out of the list."""
    from PySide6.QtCore import Qt

    from review.features.image_browser.review_image.volume_view import NO_MEASURED_IMAGE

    combo = world.ctx.widgets.get("_review_image_z_bar").show_combo
    assert combo.itemText(0) == "As measured"
    assert not combo.model().item(0).isEnabled(), "the As measured entry is greyed"
    assert combo.itemData(0, Qt.ToolTipRole) == NO_MEASURED_IMAGE
    assert combo.view().isRowHidden(0)
    assert not combo.view().isRowHidden(1), "One plane stays in the list"
    from PySide6.QtWidgets import QComboBox

    phone = world.ctx.widgets.get("_review_image_phone_show")
    phone_combos = phone.findChildren(QComboBox)
    assert phone_combos, "the phone's Show item holds the same list"
    for phone_combo in phone_combos:
        assert phone_combo.itemText(0) == "As measured"
        assert not phone_combo.model().item(0).isEnabled(), "the phone Show list's As measured entry is greyed"
        assert phone_combo.itemData(0, Qt.ToolTipRole) == NO_MEASURED_IMAGE
        assert phone_combo.view().isRowHidden(0)


def test_a_new_edit_appended_between_two_showings_of_a_plane_is_drawn_with_a_real_page(world):
    """The kept edited stack is keyed on the corrections file's state: an op appended after plane 3 was shown (the file already
    existed, so the stack was kept) is drawn when plane 3 is shown again."""
    from review.domain.z_view import ZView

    _domain()
    _persistence().append_ops(world.ctx.state.dataset.data_dir, "A01",
                              [_op("redraw", label=2, polygon=_square(16, 12, 22, 17), plane_index=4, fov="F001", id="5" * 32)])
    with _Corrected():
        world.show(ZView("plane", 3))
        assert _ids(world.mask) == [2], "the first correction does not touch plane 3: cell 1 stops at plane 2"
        _persistence().append_ops(world.ctx.state.dataset.data_dir, "A01",
                                  [_op("redraw", label=1, polygon=_square(6, 6, 11, 11), plane_index=3, fov="F001", id="4" * 32)])
        world.show(ZView("plane", 3))
        assert _ids(world.mask) == [1, 2], "the new edit is applied, not the stack kept before it"


def test_a_label_file_rewritten_at_the_same_path_is_drawn_anew_with_a_real_page(world):
    """A pipeline re-run into the same folder rewrites the label stack (cell 2 renumbered 5) and leaves the corrections file as
    it was: the kept edited stack must not serve the old labels, with or without the frame cache being invalidated."""
    from review.data import image_discovery as D
    from review.domain.z_view import ZView

    _domain()
    _persistence().append_ops(world.ctx.state.dataset.data_dir, "A01",
                              [_op("redraw", label=1, polygon=_square(6, 6, 11, 11), plane_index=3, fov="F001", id="4" * 32)])
    with _Corrected():
        world.show(ZView("plane", 3))
        assert _ids(world.mask) == [1, 2]
        stack = _labels(world.kept)
        stack[stack == 2] = 5
        write_stack(world.mask_path, stack, z_step_um=None, plane_indices=list(world.kept))
        D.invalidate_decode_cache()
        world.show(ZView("plane", 4))
        world.show(ZView("plane", 3))
        assert _ids(world.mask) == [1, 5]


def test_invalidating_the_frame_cache_drops_the_kept_edited_stacks(world):
    from review.data import volume_mask

    volume_mask._EDITED[("k",)] = (np.zeros((1, 2, 2), np.int32), (0,))
    world.R.invalidate_review_image_frame_cache(world.ctx)
    assert not volume_mask._EDITED
