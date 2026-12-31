"""The inspector's arithmetic and words (CLAUDE.md §7.8): each test names the wrong implementation it rules out.

The fixture (``tests/_cell_inspector_fixtures.py``) is built so that right and wrong differ: a plane is 3.08 pixels thick (so a
``(1, 1, 1)`` spacing is a cell three times too flat), the cell is on planes 2, 3, 4 and 6 of 7 (so plane 5 is *inside* its span
and empty, planes 1 and 7 are outside it), and the pixel size is 0.65 (so an area in px² and one in µm² are different numbers)."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from review.features.cell_inspector import inspector_compute as ic
from tests import _cell_inspector_fixtures as fx


def _areas(**kw):
    d = fx.cell(**kw)
    return d, ic.area_per_plane(d.mask, d.plane_numbers, d.um_per_px)


def test_a_skipped_plane_is_named_and_is_not_a_zero_bar_and_the_flanking_planes_are_not_skipped():
    d, areas = _areas()
    by = {p.number: p for p in areas.planes}
    # rules out: a zero bar for plane 5 (area 0.0), and a gap sentence for the empty planes 1 and 7 that flank the cell
    assert by[5].state == ic.SKIPPED and by[5].area is None
    assert by[1].state == ic.NOT_OCCUPIED and by[7].state == ic.NOT_OCCUPIED
    assert by[1].area is None and by[7].area is None
    assert areas.skipped == (5,)
    assert areas.span == (2, 6)
    assert [p.state for p in areas.planes if p.state == ic.OCCUPIED] == [ic.OCCUPIED] * 4


def test_an_occupied_planes_area_is_its_voxel_count_times_the_pixel_area():
    d, areas = _areas()
    p3 = next(p for p in areas.planes if p.number == 3)
    assert p3.voxels == int(d.mask[2].sum())
    assert p3.area == pytest.approx(p3.voxels * 0.65 ** 2)          # rules out px² (or voxels) labelled as µm²
    assert areas.unit == "µm²"


def test_no_pixel_size_gives_areas_in_pixels_and_says_so():
    d, areas = _areas(um_per_px=None)
    p3 = next(p for p in areas.planes if p.number == 3)
    assert p3.area == p3.voxels and areas.unit == "px²"             # rules out µm² computed from a made-up size


def test_the_skip_sentence_for_one_and_for_several_planes():
    assert ic.skip_sentence((5,)) == "This cell skips plane 5. Check the stitching."
    assert ic.skip_sentence((8, 5, 6)) == "This cell skips planes 5 to 6, 8. Check the stitching."   # the shared plane_list: a run, then a gap
    assert ic.skip_sentence((4, 6, 8)) == "This cell skips planes 4, 6, 8. Check the stitching."
    assert ic.skip_sentence(()) == ""


def test_a_cell_on_every_plane_of_its_span_skips_nothing():
    _d, areas = _areas(planes=(1, 2, 3, 4))
    assert areas.skipped == () and areas.span == (2, 5)


def test_a_stored_plane_numbers_are_the_acquisitions_not_the_pages():
    # a strided volume: pages 0..3 are acquisition planes 1, 3, 5, 7. The skip is named by plane number.
    d = fx.cell(planes=(0, 1, 3))
    mask = d.mask[:4]
    areas = ic.area_per_plane(mask, (1, 3, 5, 7), 0.65)
    assert areas.skipped == (5,)                                    # rules out naming the page (2) instead


def test_the_mesh_is_drawn_at_the_voxel_spacing_not_one_unit_a_voxel():
    d = fx.cell(planes=(1, 2, 3, 4))                                # 4 planes of 2.0 µm
    mesh = ic.mesh_of(d.mask, d.um_per_px, d.um_per_plane)
    z, y, x = (float(v) for v in mesh.verts.max(axis=0) - mesh.verts.min(axis=0))
    assert mesh.known
    assert z == pytest.approx(4 * 2.0, abs=2.0)                     # within one voxel of planes x µm per plane
    assert z > 2.0 * y / 3.0                                        # rules out spacing (1, 1, 1): z would be about 4, a third of that
    assert y == pytest.approx(14 * 0.65, abs=0.65 * 2)


def test_an_unknown_scale_draws_unit_voxels_and_says_so():
    d = fx.cell(um_per_px=None)
    mesh = ic.mesh_of(d.mask, d.um_per_px, d.um_per_plane)
    assert not mesh.known
    from matplotlib.figure import Figure

    from review.features.cell_inspector import renderer
    from review.core.side_views_figure import SideInputs  # noqa: F401  (the strips' own drawing is what is read)

    fig = Figure(figsize=(3.6, 9.0), dpi=100)
    out = renderer.draw_inspector(fig, renderer.InspectorInputs(data=d, mesh=mesh, neighbours=(), left_out=0))
    plan = out["triplet"]["layout"]["plan"]
    assert not plan.known and plan.factor != 1                               # a fixture where "×1" (the old caption) is the wrong number
    assert any(t.get_text().count(f"Pixel size unknown: planes drawn ×{plan.factor}") for t in fig.findobj(__import__("matplotlib").text.Text))


def test_the_mesh_is_reduced_to_the_face_budget_and_stays_closed():
    big = fx.ellipsoid_mask(depth=30, size=80, planes=tuple(range(2, 28)), radius=30.0)
    mesh = ic.mesh_of(big, 0.65, 2.0, max_faces=ic.MAX_FACES)
    assert len(mesh.faces) <= ic.MAX_FACES and mesh.step > 1         # rules out drawing every face of a big cell


def test_an_empty_mask_has_no_surface():
    assert ic.mesh_of(np.zeros((3, 8, 8), bool), 0.65, 2.0) is None


def test_neighbours_are_the_cells_that_touch_it_most_and_a_far_cell_is_not_one():
    d = fx.cell()
    others = np.zeros(d.mask.shape, np.int32)
    ring = np.zeros_like(d.mask)
    from scipy import ndimage as ndi
    ring = ndi.binary_dilation(d.mask) & ~d.mask
    ys, xs = np.nonzero(ring[2])
    others[2][ys[:6], xs[:6]] = 11                                 # touches by 6 voxels
    others[2][ys[6:8], xs[6:8]] = 12                               # touches by 2
    others[0, 0:2, 0:2] = 13                                       # far away, touches nothing
    ids, left = ic.neighbour_ids(d.mask, others, limit=1)
    assert ids == [11] and left == 1                               # rules out "every cell in the crop" and an unbounded list
    ids, left = ic.neighbour_ids(d.mask, others)
    assert ids == [11, 12] and left == 0
    assert ic.neighbours_note(1) == "Showing the 6 neighbours that touch it most." and ic.neighbours_note(0) == ""


def test_measurements_show_only_what_the_run_wrote_and_never_a_surface_or_sphericity():
    d = fx.cell()
    areas = ic.area_per_plane(d.mask, d.plane_numbers, d.um_per_px)
    rows = dict(ic.measurement_rows(d, areas))
    assert rows["Volume"] == "1,234 µm³" and rows["GFP mean"] == "321.0"
    assert not any(k.startswith(("Surface", "Sphericity")) for k in rows)       # rules out numbers computed from the mesh
    assert "Centre plane" not in rows                                          # the viewer's choice of cut is not a run value


def test_a_run_with_voxels_and_no_microns_labels_the_volume_in_voxels():
    d = fx.cell(row={"volume_vox": 5400.0})
    rows = dict(ic.measurement_rows(d, ic.area_per_plane(d.mask, d.plane_numbers, d.um_per_px)))
    assert rows == {"Volume (voxels)": "5,400"}                                 # no Volume (µm³), no mean the run did not write


def test_planes_row_reads_the_span_only_when_the_run_agrees_with_the_mask():
    d = fx.cell(planes=(1, 2, 3, 4), row={"z_extent_planes": 4})
    areas = ic.area_per_plane(d.mask, d.plane_numbers, d.um_per_px)
    assert dict(ic.measurement_rows(d, areas))["Planes"] == "2–5 of 7"
    d2 = fx.cell(planes=(1, 2, 3, 4), row={"z_extent_planes": 6})              # the run says 6, the mask 4: the run's number is shown
    assert dict(ic.measurement_rows(d2, ic.area_per_plane(d2.mask, d2.plane_numbers, d2.um_per_px)))["Planes"] == "6 of 7"



def test_planes_row_counts_acquisition_numbers_against_the_acquired_total_on_a_cut_dataset():
    # 7 pages holding acquisition planes 6–12 of a 12-plane stack (a Subset cut): the span is in acquisition numbers, so its
    # total is the acquired count, never the 7 stored pages ("9–11 of 7" before the fix)
    d = fx.cell(planes=(3, 4, 5, 6), row={"z_extent_planes": 3}, total_planes=12)
    d = dataclasses.replace(d, plane_numbers=tuple(range(6, 13)), mask=d.mask.copy())
    d.mask[6] = False
    areas = ic.area_per_plane(d.mask, d.plane_numbers, d.um_per_px)
    assert dict(ic.measurement_rows(d, areas))["Planes"] == "9–11 of 12"
    unknown = dataclasses.replace(d, total_planes=None)                       # a cut whose acquired count is not recorded
    assert dict(ic.measurement_rows(unknown, areas))["Planes"] == "9–11"



def test_the_centre_note_says_when_the_cut_plane_holds_no_pixel_of_the_cell():
    # the fixture's cell is on pages 1, 2, 3 and 5; a cut centred on page 4, which it skips, draws an empty outline
    d = dataclasses.replace(fx.cell(), centre_page=4)
    assert ic.centre_note(d) == ("XY cut on plane 5, the centre of the mask drawn. "
                                 "This cell has no pixels on its centre plane; outline not drawn.")
    assert ic.centre_note(fx.cell()) == "XY cut on plane 3, the centre of the mask drawn."


def test_titles_and_hints():
    assert ic.title(1482) == "Cell 1,482"
    assert ic.subtitle("C04", "3", "12") == "C04 · field 3 · t 12"
    assert ic.hint(False).endswith("Drag to turn.") and ic.hint(True).endswith("Turn it with the buttons.")
    assert ic.track_position(11, 48) == "Frame 12 of 48" and ic.track_position(0, 3) == "Frame 1 of 3"


def test_the_z_centroid_is_the_runs_column_not_the_plane_the_viewer_cuts_at():
    """The fixture's mask is centred on page 2 (plane 3); the run's centroid says otherwise (a mask corrected since the run, or
    a centroid between planes), so a row read from the mask and one read from the run differ."""
    d = fx.cell(row={"centroid_z_um": 9.25})
    rows = dict(ic.measurement_rows(d, ic.area_per_plane(d.mask, d.plane_numbers, d.um_per_px)))
    assert rows["Centroid (Z)"] == "9.2 µm"                                  # the run's micrometres, as written
    d = fx.cell(row={"centroid_z_index": 4.6})
    rows = dict(ic.measurement_rows(d, ic.area_per_plane(d.mask, d.plane_numbers, d.um_per_px)))
    assert rows["Centroid (Z)"] == "plane 5.6"                               # 0-based index 4.6 is plane number 5.6
    d = fx.cell(row={"centroid_z_um": 9.25, "centroid_z_index": 4.6})
    assert dict(ic.measurement_rows(d, ic.area_per_plane(d.mask, d.plane_numbers, d.um_per_px)))["Centroid (Z)"] == "9.2 µm"
    d = fx.cell(row={"volume_um3": 10.0})
    assert "Centroid (Z)" not in dict(ic.measurement_rows(d, ic.area_per_plane(d.mask, d.plane_numbers, d.um_per_px)))


def test_the_plane_the_xy_cut_is_on_is_said_apart_from_the_runs_values():
    d = fx.cell()
    assert d.plane_numbers[d.centre_page] == 3
    assert ic.centre_note(d) == "XY cut on plane 3, the centre of the mask drawn."
    assert ic.centre_note(dataclasses.replace(d, centre_page=d.depth)) == ""          # a page off the stack names no plane
