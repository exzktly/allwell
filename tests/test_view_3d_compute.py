"""The 3-D view's limits, computed without Qt or OpenGL (``review/features/view_3d/volume_compute.py``, ``collect.py``).

Each test names the wrong implementation it rules out. The fixtures are built so that the right answer and the wrong one differ:
a bright pixel on an odd row and column (a stride from 0 skips it), two adjacent ids whose mean is a third id, a focused cell that
is the largest (sorting by size would draw it last), two cells on one ray with the back one larger (most voxels would pick it).
"""

from __future__ import annotations

import numpy as np
import pytest

from review.features.view_3d import collect
from review.features.view_3d import volume_compute as vc


# ── shrinking to the texture limit ──────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("h, w, limit, want", [
    (2048, 2048, 2048, 1),
    (4097, 4097, 2048, 3),          # floor division gives 2: a 2049-px texture the driver refuses
    (1000, 5000, 2048, 3),          # the height alone gives 1
    (5000, 1000, 2048, 3),
    (10, 10, 2048, 1),
])
def test_the_stride_fits_the_longest_axis_rounding_up(h, w, limit, want):
    assert vc.xy_stride(h, w, limit) == want
    assert -(-max(h, w) // want) <= limit


def test_shrinking_the_image_keeps_a_one_pixel_bright_spot_at_its_full_value():
    stack = np.zeros((2, 5, 5), np.uint16)
    stack[1, 3, 3] = 9000                       # odd row and column: [::2, ::2] never reads it
    stack[0, 0, 0] = 10
    out = vc.shrink_image(stack, 2)
    assert out.shape == (2, 3, 3)               # the edge's part block is kept, not cropped
    assert out[1, 1, 1] == 9000                 # a block mean would give 2250
    assert out[0, 0, 0] == 10
    assert out.dtype == np.uint16


def test_shrinking_the_labels_never_invents_an_id():
    labels = np.zeros((1, 4, 4), np.int32)
    labels[0, :, 0::2] = 1
    labels[0, :, 1::2] = 3                      # 1 and 3 side by side: their mean is 2
    out = vc.shrink_labels(labels, 2)
    assert set(np.unique(out)) <= {0, 1, 3}
    assert out.shape == vc.shrink_image(labels.astype(np.uint16), 2).shape


# ── the surfaces and the face budget ────────────────────────────────────────────────────────────────────────────────

def _balls(radii, depth=12, size=64):
    """A label volume holding one ball per radius, on a row, and each ball's centre (z, y, x)."""
    zz, yy, xx = np.mgrid[:depth, :size, :size]
    labels = np.zeros((depth, size, size), np.int32)
    centres = {}
    x = 0
    for nid, r in enumerate(radii, 1):
        x += r + 2
        c = (depth // 2, size // 2, x)
        labels[((zz - c[0]) * 2) ** 2 + (yy - c[1]) ** 2 + (xx - c[2]) ** 2 <= r * r] = nid
        centres[nid] = c
        x += r + 1
    return labels, centres


class _Counting:
    def __init__(self):
        self.calls = 0

    def __call__(self, box, step):
        self.calls += 1
        return vc._cell_mesh(box, step)


def test_the_budget_stops_the_build_and_draws_the_focused_cell_first_even_the_largest():
    labels, _c = _balls([3, 4, 5, 6, 8])
    alone = {nid: len(vc.build_meshes(labels, [nid], budget=10**9).faces) for nid in range(1, 6)}
    assert all(alone.values())
    # Room for the largest (5, focused) and two more: by distance from it, 4 then 3.
    budget = alone[5] + alone[4] + alone[3] + alone[2] // 2
    counter = _Counting()
    m = vc.build_meshes(labels, [1, 2, 3, 4, 5], focused=5, budget=budget, mesher=counter)
    assert m.drawn == (5, 4, 3)                 # sorting by size would also start at 5, but then by size drops 3 for 4…
    assert m.left_out == (2, 1)
    assert len(m.faces) <= budget
    assert counter.calls == len(m.drawn) + 1    # building every cell then trimming would call it five times
    assert vc.masks_line(m) == f"Masks: 3 of 5 cells drawn (limit {budget:,} faces)."


def test_a_small_focused_cell_is_drawn_first_not_dropped_by_size():
    labels, _c = _balls([3, 6, 8])
    alone = {nid: len(vc.build_meshes(labels, [nid], budget=10**9).faces) for nid in range(1, 4)}
    m = vc.build_meshes(labels, [1, 2, 3], focused=1, budget=alone[1] + alone[2])
    assert m.drawn == (1, 2)
    assert m.left_out == (3,)


def test_with_nothing_focused_the_order_is_from_the_field_centre():
    labels = np.zeros((6, 21, 61), np.int32)
    labels[2:4, 9:12, 2:5] = 1                  # left edge
    labels[2:4, 9:12, 29:32] = 2                # the middle
    labels[2:4, 9:12, 45:48] = 3                # right of the middle
    order, _boxes = vc.build_order(labels, [1, 2, 3], None)
    assert order == [2, 3, 1]                   # by id, or from the corner, would start at 1


def test_a_cell_with_no_surface_is_counted_as_too_small_not_as_drawn():
    labels, _c = _balls([5, 5])
    labels[0, 0, 0] = 7                         # one voxel: no surface at step 2
    m = vc.build_meshes(labels, [1, 2, 7], budget=10**9)
    assert 7 not in m.drawn
    assert m.too_small == (7,)
    assert set(m.drawn) == {1, 2}
    assert vc.small_line(m) == "1 cell is too small to draw at this size."
    assert vc.masks_line(m) == ""               # nothing was left out by the budget


def test_the_small_line_counts_in_the_plural():
    m = vc.Meshes(np.zeros((0, 3)), np.zeros((0, 3)), np.zeros(0), (), (), (4, 9, 12), 3, 10)
    assert vc.small_line(m) == "3 cells are too small to draw at this size."


def test_a_cell_asked_for_but_gone_after_shrinking_is_counted():
    labels, _c = _balls([5])
    m = vc.build_meshes(labels, [1, 42], budget=10**9)
    assert m.too_small == (42,)
    assert m.total == 2


def test_every_face_carries_the_label_of_the_cell_it_lies_in():
    labels, _c = _balls([4, 5, 6])
    labels[2:4, 2:4, 2:4] = 9

    def mesher(box, step):                      # cell 9 (box of 2 × 2 × 2) yields no surface, between cells that do
        return None if box.sum() == 8 else vc._cell_mesh(box, step)

    m = vc.build_meshes(labels, [1, 9, 2, 3], budget=10**9, mesher=mesher)
    assert m.too_small == (9,)
    centroids = m.vertices[m.faces].mean(axis=1)            # (x, y, z)
    for nid in (1, 2, 3):
        mine = centroids[m.face_label == nid]
        assert len(mine)
        zz, yy, xx = np.nonzero(labels == nid)
        # Every face of a cell lies within a voxel of that cell's own extent (offsets not reset after the cell with no
        # surface would put one cell's faces on another's vertices).
        assert mine[:, 0].min() >= xx.min() - 1 and mine[:, 0].max() <= xx.max() + 1
        assert mine[:, 1].min() >= yy.min() - 1 and mine[:, 1].max() <= yy.max() + 1
        assert mine[:, 2].min() >= zz.min() - 1 and mine[:, 2].max() <= zz.max() + 1


def test_the_focused_cell_is_recoloured_alone():
    face_label = np.array([1, 1, 2, 3, 2])
    out = vc.face_colours(face_label, 2, (1, 0, 0, 1), (0, 0, 1, 1))
    assert out[[2, 4]].tolist() == [[0, 0, 1, 1]] * 2
    assert out[[0, 1, 3]].tolist() == [[1, 0, 0, 1]] * 3


# ── picking ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_a_ray_through_two_cells_picks_the_front_one_even_when_the_back_one_is_larger():
    labels = np.zeros((10, 20, 40), np.int32)
    labels[3:6, 8:12, 5:8] = 1                   # front: 36 voxels on the ray's side
    labels[1:9, 4:16, 20:38] = 2                 # back, much larger
    start, end = (0, 10, 4), (39, 10, 4)          # along x at y 10, z 4
    assert vc.first_label_along(labels, start, end) == 1
    assert vc.first_label_along(labels, end, start) == 2    # from the other side the other cell is in front


def test_a_ray_that_misses_is_none_and_one_that_starts_inside_is_that_cell():
    labels = np.zeros((10, 20, 40), np.int32)
    labels[3:6, 8:12, 5:8] = 1
    labels[3:6, 8:12, 20:30] = 2
    assert vc.first_label_along(labels, (0, 0, 0), (39, 0, 0)) is None
    assert vc.first_label_along(labels, (25, 10, 4), (0, 10, 4)) == 2
    assert vc.first_label_along(labels, (-50, 10, 4), (-40, 10, 4)) is None   # pointing away from the volume


# ── scale and spacing ───────────────────────────────────────────────────────────────────────────────────────────────

def test_the_scale_is_micrometres_with_the_stride_and_stretch():
    # 2.0 µm between stored planes is dataset_scale's (a cut keeping every second 1.0 µm plane is already in it).
    assert vc.voxel_scale(0.65, 2.0, 2, 1) == pytest.approx((1.3, 1.3, 2.0))
    assert vc.voxel_scale(0.65, 2.0, 2, 4) == pytest.approx((1.3, 1.3, 8.0))
    assert vc.scale_line(0.65, 2.0, 1) == "Z at true scale · 2.0 µm per plane"
    assert vc.scale_line(0.65, 2.0, 4) == "Z stretched ×4 · true: 2.0 µm per plane"


@pytest.mark.parametrize("um_px, um_plane, said, tail", [
    # the plane spacing is recorded; it is the pixel size that is not: the step is still printed, as the side views print it
    (None, 2.0, "Pixel size unknown: planes drawn ×", " · true: 2.0 µm per plane"),
    (0.0, 2.0, "Pixel size unknown: planes drawn ×", " · true: 2.0 µm per plane"),
    (0.65, None, "Z spacing unknown: planes drawn ×", ""),
    (None, None, "Pixel size and Z spacing unknown: planes drawn ×", ""),
    (0.0, 0.0, "Pixel size and Z spacing unknown: planes drawn ×", ""),
])
def test_an_unknown_size_is_drawn_one_plane_per_pixel_and_the_line_names_the_one_that_is_unknown(um_px, um_plane, said, tail):
    assert vc.voxel_scale(um_px, um_plane, 2, 1) == (2.0, 2.0, 1.0)
    assert vc.scale_line(um_px, um_plane, 1) == f"{said}1{tail}"
    assert vc.scale_line(um_px, um_plane, 8) == f"{said}8{tail}"


@pytest.mark.parametrize("um_px, um_plane", [(None, 2.0), (0.0, 2.0), (0.65, None), (None, None), (0.0, 0.0), (0.65, 2.0)])
def test_the_3d_view_and_the_side_views_say_the_same_of_the_same_field(um_px, um_plane):
    """One rule names what is not recorded, so the 3-D window and the Segmentation page's strips beside it never disagree about a
    field. Wrong implementations: either surface keeping its own rule (the strips said only ``Z spacing unknown`` when the pixel
    size was missing too, while the 3-D view named both)."""
    from review.domain import side_views as sv

    plan = sv.plan_stretch(5, sv.plane_aspect(um_px, um_plane), 100.0, um_plane)     # 500 screen pixels of planes: no stretch
    assert plan.factor == 1
    assert vc.scale_line(um_px, um_plane, 1).split(" · ")[0] == sv.stretch_lines(plan, um_px)[0]
    if not plan.known:      # the whole line, not only its head: a recorded step the strips print is printed here too
        assert vc.scale_line(um_px, um_plane, 1) == " · ".join(sv.stretch_lines(plan, um_px))


def test_the_scale_line_reuses_the_side_views_words():
    from review.domain import side_views as sv

    assert vc.scale_line(0.65, None, 1).startswith(sv.SPACING_UNKNOWN)
    assert vc.scale_line(1.0, 1.0, 1).startswith(sv.TRUE_SCALE)


def test_an_even_cut_is_drawn_and_an_uneven_one_is_refused_with_the_planes():
    assert vc.uneven_refusal((1, 3, 5)) == ""          # kept 2, 4, 6
    assert vc.uneven_refusal(None) == ""
    assert vc.uneven_refusal((2, 4, 7)) == ("This field cannot be drawn in 3-D: its planes were kept unevenly "
                                            "(planes 3, 5, 8), so there is no single plane spacing.")


def test_the_dataset_scale_of_an_even_cut_includes_the_gap():
    """The stored-plane spacing the window multiplies into Z is ``dataset_dims.dataset_scale``'s, and for a cut keeping planes
    2, 4 and 6 of an acquisition 1.0 µm apart it is 2.0 (ignoring the gap would draw the stack half as deep)."""
    from types import SimpleNamespace

    from review.data.dataset_dims import dataset_scale

    record = {"timepoints": {"00h00m": {"z_planes": 6, "z_plane_indices_kept": [1, 3, 5], "z_step_acquired_um": 1.0}}}
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(pipeline_info={"z": {"pixel_size_um": 0.65}},
                                                                        acquisition_record=record)))
    um_px, um_plane = dataset_scale(ctx)
    assert (um_px, um_plane) == (0.65, pytest.approx(2.0))
    assert vc.voxel_scale(um_px, um_plane, 2, 1) == pytest.approx((1.3, 1.3, 2.0))


def test_a_stack_deeper_than_the_limit_is_refused():
    assert vc.too_deep(11, 2048) == ""
    assert vc.too_deep(3000, 2048) == "This field has 3000 planes, more than this computer can draw (2,048)."


# ── the sentences ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_stride_line_only_when_shrunk():
    assert vc.stride_line(1, 2048) == ""
    assert vc.stride_line(2, 1024) == "XY shown at 1/2: this computer draws at most 1,024 pixels a side."


def test_the_other_field_and_title_lines():
    assert vc.elsewhere_line("C04", "3", "12") == "The selected cell is in another field (C04 · field 3 · t 12)."
    assert vc.title("C04", "3", "12") == "3-D view: C04 · field 3 · t 12"
    assert vc.phone_note() == "3-D view needs a desk-sized window. Side views show this field in depth on a phone."
    assert vc.phone_note(True) == ("3-D view needs a desk-sized window. Side views and the cell inspector show this field in "
                                   "depth on a phone.")


def test_the_segmentation_button_words_match_the_feature_s():
    from review.features.image_browser.review_image import _view_3d_entry as entry

    assert (entry.BUTTON, entry.BUTTON_TIP) == (vc.BUTTON, vc.BUTTON_TIP)


# ── prepare: what the canvas is handed ──────────────────────────────────────────────────────────────────────────────

def test_with_a_cell_focused_the_order_is_from_it_not_from_the_field_centre():
    labels = np.zeros((6, 21, 61), np.int32)
    labels[2:4, 9:12, 2:5] = 1                  # left edge: focused
    labels[2:4, 9:12, 29:32] = 2                # the middle
    labels[2:4, 9:12, 10:13] = 3                # near the focused cell
    order, _boxes = vc.build_order(labels, [1, 2, 3], 1)
    assert order == [1, 3, 2]                   # from the field's centre the middle cell would come second


def test_prepare_applies_the_stride_to_both_image_and_labels_and_draws_only_included_cells():
    labels, _c = _balls([4, 5, 6], size=64)
    stack = (labels > 0).astype(np.uint16) * 1000
    p = collect.prepare(stack, labels, {1, 3}, max_3d=32, focused=None, lut=(0, 1000))
    assert p.stride == 2
    assert p.image.shape == (labels.shape[0], 32, 32)
    assert p.labels.shape == p.image.shape
    assert set(p.meshes.drawn) == {1, 3}         # cell 2 is excluded: never drawn
    assert p.meshes.total == 2
    assert p.clim == (0.0, 1000.0)


def test_prepare_without_labels_draws_the_image_only():
    stack = np.ones((3, 10, 10), np.uint16)
    p = collect.prepare(stack, None, (), max_3d=2048, focused=None, lut=(5, 5))
    assert p.meshes is None and p.labels is None
    assert p.clim[1] > p.clim[0]                 # a flat window is widened rather than drawn as a division by zero


def test_a_label_volume_that_is_not_the_stack_s_shape_draws_no_surfaces():
    """Surfaces on a label volume of another shape would sit beside the cells they claim to be (labels are matched to the stack
    voxel for voxel)."""
    stack = np.ones((3, 10, 10), np.uint16)
    labels = np.zeros((3, 10, 12), np.int32)
    labels[1, 2:6, 2:6] = 1
    p = collect.prepare(stack, labels, {1}, max_3d=2048, focused=None, lut=(0, 1))
    assert p.meshes is None and p.labels is None
    assert p.masks == vc.WHY_MISMATCH                # not "no masks" and not "unreadable": a label volume that is not this stack's


def test_a_field_with_no_surfaces_says_which_of_three_things_happened():
    stack = np.ones((3, 10, 10), np.uint16)
    assert collect.prepare(stack, None, (), max_3d=2048, focused=None, lut=(0, 1), volume=False).masks == vc.WHY_NONE
    assert collect.prepare(stack, None, (), max_3d=2048, focused=None, lut=(0, 1), volume=True).masks == vc.WHY_UNREADABLE
    labels = np.zeros_like(stack)
    labels[1, 2:6, 2:6] = 1
    assert collect.prepare(stack, labels, {1}, max_3d=2048, focused=None, lut=(0, 1)).masks == ""
    assert vc.masks_missing_line(vc.WHY_NONE) == vc.NO_VOLUME_MASKS
    assert len({vc.masks_missing_line(w) for w in (vc.WHY_NONE, vc.WHY_UNREADABLE, vc.WHY_MISMATCH)}) == 3


def test_the_image_is_kept_in_the_stacks_own_dtype_for_vispy_to_scale():
    """A second float32 copy of a 2048 x 2048 x 11 stack is 185 MB held beside the 92 MB the read made. Wrong implementation:
    ``astype(np.float32)`` in ``prepare``."""
    stack = np.arange(3 * 8 * 8, dtype=np.uint16).reshape(3, 8, 8)
    p = collect.prepare(stack, None, (), max_3d=2048, focused=None, lut=(0, 100), volume=False)
    assert p.image.dtype == np.uint16 and np.array_equal(p.image, stack)
    shrunk = collect.prepare(stack, None, (), max_3d=4, focused=None, lut=(0, 100), volume=False)
    assert shrunk.image.dtype == np.uint16 and shrunk.image.shape == (3, 4, 4)


def test_the_uneven_refusal_and_the_side_views_sentence_name_the_same_planes():
    from review.domain import side_views as sv

    kept = (2, 4, 7)
    assert sv.uneven_plane_list(kept) == "planes 3, 5, 8"
    assert sv.uneven_planes(kept).endswith("keeps planes 3, 5, 8.")
    assert "(planes 3, 5, 8)" in vc.uneven_refusal(kept)
    assert sv.uneven_plane_list((1, 3, 5)) == "" and sv.uneven_planes((1, 3, 5)) == ""


def test_a_click_is_a_press_and_release_closer_than_the_drag_distance_on_both_axes():
    """Wrong implementations: one axis only (a vertical drag selects), ``<=`` (a move of exactly the threshold selects), or any
    fixed number in place of the platform's distance."""
    assert vc.is_click((10, 10), (10, 10), 10)
    assert vc.is_click((10, 10), (19, 1), 10)
    assert not vc.is_click((10, 10), (20, 10), 10)
    assert not vc.is_click((10, 10), (10, 20), 10)
    assert not vc.is_click((10, 10), (10, 0), 10)
    assert vc.is_click((10, 10), (13, 10), 4) and not vc.is_click((10, 10), (14, 10), 4)


# ── where a surface sits (Z is never stepped over; the labels are sampled where the image's block is) ─────────────────

@pytest.mark.parametrize("z0", [1, 2, 3])
@pytest.mark.parametrize("planes", [1, 2, 3])
def test_a_surface_sits_half_a_plane_outside_the_planes_its_cell_is_on(z0, planes):
    """A cell on planes ``z0 .. z0 + planes - 1`` is drawn from ``z0 - 0.5`` to ``z0 + planes - 0.5``, whatever plane it starts on
    and however many it spans. Stepping Z by two moved such a surface by up to a plane: a one-plane cell on plane 2 was drawn
    from 1.0 to 3.0, and a one-plane and a two-plane cell starting on plane 1 were drawn alike, 0.0 to 2.0."""
    labels = np.zeros((10, 64, 64), np.int32)
    labels[z0:z0 + planes, 10:40, 11:40] = 1
    m = vc.build_meshes(labels, [1], budget=10**9)
    assert m.drawn == (1,)
    x, y, z = m.vertices[:, 0], m.vertices[:, 1], m.vertices[:, 2]
    assert z.min() == pytest.approx(z0 - 0.5, abs=0.01)
    assert z.max() == pytest.approx(z0 + planes - 0.5, abs=0.01)
    # X and Y are still sampled every MESH_STEP pixels: each edge within half a step of the cell's own.
    half = vc.MESH_STEP / 2 + 0.01
    assert abs(x.min() - 10.5) <= half and abs(x.max() - 39.5) <= half
    assert abs(y.min() - 9.5) <= half and abs(y.max() - 39.5) <= half


def test_a_surface_on_a_cell_whose_last_sampled_row_is_inside_it_is_closed_at_the_field_s_edge():
    """The XY sampling can land on the cell's last row with no background after it (a cell running to the field's edge, whose box
    has one row of padding there, not two); the sampled grid is padded again so the surface still closes (every edge shared by
    exactly two faces). Without that 24 edges are open on this cell."""
    from collections import Counter

    labels = np.zeros((6, 11, 11), np.int32)
    labels[1:4, 2:, 2:] = 1                      # to the edge: the box is rows 1..10 plus one row of padding each side, 12
                                                 # rows, sampled at 0, 2, …, 10, and row 10 is the cell's last
    m = vc.build_meshes(labels, [1], budget=10**9)
    edges = Counter()
    for a, b, c in m.faces:
        for u, v in ((a, b), (b, c), (c, a)):
            edges[(min(u, v), max(u, v))] += 1
    assert edges and all(n == 2 for n in edges.values())


def test_shrunk_labels_are_sampled_at_each_block_s_centre_where_the_image_draws_it():
    """At stride 3 a block of pixels 0..2 is drawn at its centre, pixel 1; the label taken for it is pixel 1's, not pixel 0's
    (which put every surface a pixel off the image it outlines), and the edge's part block takes its own last pixel."""
    labels = np.zeros((1, 8, 7), np.int32)
    labels[0, :, 1] = 5                          # the centre column of the first block
    labels[0, :, 0] = 9                          # the first column: what sampling at the block's start took
    labels[0, 6:8, 6] = 4                        # the part blocks (rows 6 and 7, column 6 alone)
    out = vc.shrink_labels(labels, 3)
    assert out.shape == vc.shrink_image(labels.astype(np.uint16), 3).shape == (1, 3, 3)
    assert out[0, :, 0].tolist() == [5, 5, 5]   # rows 1, 4, 7 of column 1
    assert out[0, :, 2].tolist() == [0, 0, 4]   # column 6 (the part block's own last pixel) at rows 1, 4 and 7


def test_the_build_order_measures_distance_in_micrometres_not_voxels():
    """Cell 2 is two planes above the focused cell and cell 3 five pixels beside it. In voxels cell 2 is nearer; at 2 µm planes
    under 0.5 µm pixels it is 4 µm away against 2.5 µm, so cell 3 is built first."""
    labels = np.zeros((8, 20, 40), np.int32)
    labels[1, 8:11, 8:11] = 1                    # focused
    labels[3, 8:11, 8:11] = 2                    # two planes up
    labels[1, 8:11, 13:16] = 3                   # five pixels along x
    order, _boxes = vc.build_order(labels, [1, 2, 3], 1)
    assert order == [1, 2, 3]                    # in voxels: 2 is nearer
    spacing = vc.order_spacing(0.5, 2.0, 1)
    assert spacing == (2.0, 0.5, 0.5)
    order, _boxes = vc.build_order(labels, [1, 2, 3], 1, spacing)
    assert order == [1, 3, 2]
    m = vc.build_meshes(labels, [1, 2, 3], focused=1, budget=10**9, spacing=spacing)
    assert m.drawn == (1, 3, 2)


def test_the_order_spacing_with_a_size_unknown_is_the_drawn_voxel():
    """With either size unknown a plane is drawn one original pixel deep, so at stride 4 a shrunk pixel is four planes wide."""
    assert vc.order_spacing(None, 2.0, 4) == (1.0, 4.0, 4.0)
    assert vc.order_spacing(0.5, 2.0, 4) == (2.0, 2.0, 2.0)


def test_prepare_orders_the_surfaces_by_the_dataset_s_scale():
    labels = np.zeros((8, 20, 40), np.int32)
    labels[1, 8:11, 8:11] = 1
    labels[3, 8:11, 8:11] = 2
    labels[1, 8:11, 13:16] = 3
    stack = (labels > 0).astype(np.uint16)
    p = collect.prepare(stack, labels, {1, 2, 3}, max_3d=2048, focused=1, lut=(0, 1), um=(0.5, 2.0))
    assert p.meshes.drawn == (1, 3, 2)
    p = collect.prepare(stack, labels, {1, 2, 3}, max_3d=2048, focused=1, lut=(0, 1))
    assert p.meshes.drawn == (1, 2, 3)           # no scale known: one plane is one pixel deep


# ── picking only what is drawn ──────────────────────────────────────────────────────────────────────────────────────

def test_a_ray_passes_through_a_cell_that_is_not_drawn_to_the_drawn_one_behind_it():
    labels = np.zeros((6, 20, 20), np.int32)
    labels[1, 5:10, 5:10] = 2                     # nearer the eye looking down from z 10, but excluded: never drawn
    labels[4, 5:10, 5:10] = 1
    labels[2, 12:16, 12:16] = 3                   # alone on its column, and not drawn either
    m = vc.build_meshes(labels, [1], budget=10**9)
    assert m.drawn == (1,)
    down, up = ((7, 7, -5), (7, 7, 10)), ((7, 7, 10), (7, 7, -5))
    assert vc.first_label_along(labels, *down) == 2                       # every id counts with no allowed set
    assert vc.first_label_along(labels, *down, allowed=m.drawn) == 1
    assert vc.first_label_along(labels, *up, allowed=m.drawn) == 1
    assert vc.first_label_along(labels, (14, 14, -5), (14, 14, 10), allowed=m.drawn) is None
    assert vc.first_label_along(labels, *down, allowed=frozenset()) is None   # nothing drawn: nothing to pick
