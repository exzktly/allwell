"""Spatial in three dimensions (Z-stack tracker V7, ruling Q57): a whole-volume dataset's cells placed in space, in µm.

Distances, nearest neighbours, local density and colonies use X, Y and Z; Ripley's L, hull areas and the radial profile
stay in X and Y. The pure compute is tested on fixtures where the 2-D and the 3-D answers differ; the rest drives the
real Spatial page (``build_page``) and its Distances control, and a 2-D dataset is pinned to the numbers it had before.

Fixture cells are written in pixels with ``x_um = 0.5`` and ``y_um = 0.25`` (a dataset's two axes differ on purpose),
so every wrong scaling gives a number the right one does not.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("PySide6")

X_UM, Y_UM = 0.5, 0.25

#: Three cells, in µm. A and B are 2 µm apart in X and Y and 10 µm apart in Z; A and C are 5 µm apart in Y at one Z.
#: So A's nearest neighbour is B (2.0) in the plane and C (5.0) in space.
CELLS_UM = np.array([[0.0, 0.0, 0.0], [2.0, 0.0, 10.0], [0.0, 5.0, 0.0]])


def _px_row(point_um) -> tuple[float, float, float]:
    """``(col, row, z)`` as the CSV holds a cell at *point_um*: pixels along X and Y, µm along Z."""
    return point_um[0] / X_UM, point_um[1] / Y_UM, point_um[2]


def write_volume_dataset(root, cells, *, z_step: float | None = 2.0, record_pixel=(X_UM, Y_UM), block_pixel=X_UM,
                         handling: str = "volume", kept=None, page0_wells=(), acquired=None, block_z_step="as_z_step"):
    """The mini dataset with well A01 holding *cells* (``(fov, col, row, z_um)``, one timepoint) and a sidecar whose
    ``z`` block says *handling*. With no *z_step* the Z column is the plane index, as a run with no step writes it."""
    from tests.fixtures.mini_dataset import build_mini_dataset
    from util.acquisition_record import new_record, new_timepoint, write_record

    path = build_mini_dataset(root / "volume", with_shape=True)
    frame = pd.read_csv(path / "mini_A01.csv")
    template = frame[frame["timepoint"] == "0h"].iloc[[0]]
    rows = pd.concat([template] * len(cells), ignore_index=True)
    rows["fov"] = [str(c[0]) for c in cells]
    rows["nucleus_id"] = range(1, len(cells) + 1)
    rows["shape_centroid_col"] = [float(c[1]) for c in cells]
    rows["shape_centroid_row"] = [float(c[2]) for c in cells]
    rows["centroid_z_um" if z_step is not None else "centroid_z_index"] = [float(c[3]) for c in cells]
    rows.to_csv(path / "mini_A01.csv", index=False)
    info = json.loads((path / "pipeline_info.json").read_text())
    block = {"handling": handling, "planes_total": 5, "z_step_um": z_step if block_z_step == "as_z_step" else block_z_step,
             "pixel_size_um": block_pixel,
             "page0_wells": list(page0_wells)}
    info["z"] = block
    (path / "pipeline_info.json").write_text(json.dumps(info))
    if record_pixel is not None:
        record = new_record()
        stamp = new_timepoint()
        stamp["pixel_size_um"] = {"x": record_pixel[0], "y": record_pixel[1]}
        if kept is not None:
            stamp["z_planes"] = 5
            stamp["z_plane_indices_kept"] = list(kept)
        if acquired is not None:
            stamp["z_step_acquired_um"] = acquired       # the source's own spacing, per original plane index
        record["timepoints"] = {"0h": stamp}
        record["source_files"] = ["source.czi"]
        record["tiles"] = [dict(well="A01", field="1", timepoint="0h", mosaic_xy_px=[2, 3], stage_xy_um=None,
                                source_file="source.czi")]
        write_record(path, record)
    return path


def _three_cells():
    return [(1, *_px_row(p)) for p in CELLS_UM]


@pytest.fixture
def page(qtbot, tmp_path):
    """The real Spatial page on the three-cell volume dataset, well A01 selected."""
    from tests._minimal_shell import build_page

    ctx, window, _frame, _bands = build_page(qtbot, "Spatial", write_volume_dataset(tmp_path, _three_cells()))
    ctx.state.selection.selected_wells = {"A01"}
    return ctx, window


def _payload(ctx) -> dict:
    from review.features.spatial import controller as sp_ctrl

    sp_ctrl.sp_recompute(ctx)
    return ctx.state.feature_slice("spatial").frames[0]


# ── the compute: right and wrong answers differ ──────────────────────────────────────────────────────────────────


def test_nearest_neighbour_uses_z():
    from review.domain import spatial_compute as spc

    assert spc.nearest_neighbour_distance(CELLS_UM)[0] == 5.0           # C, in space
    assert spc.nearest_neighbour_distance(CELLS_UM[:, :2])[0] == 2.0    # B, in the plane
    assert spc.knn_mean_distance(CELLS_UM, k=2)[0] == pytest.approx((5.0 + np.sqrt(104.0)) / 2)


def test_density_in_3d_is_per_cubic_micron():
    from review.domain import spatial_compute as spc
    from review.features.spatial.renderer import in_unit

    axis = 2.0 * np.arange(3)                                           # a cubic lattice, 2 µm apart
    lattice = np.array([[x, y, z] for x in axis for y in axis for z in axis])
    density = spc.local_density(lattice, k=5)
    # The centre cell has six neighbours at 2 µm, so its fifth is at 2 µm: 5 cells in a sphere of radius 2 µm.
    assert density[13] == pytest.approx(5 / (4 / 3 * np.pi * 2.0**3), rel=1e-12)
    assert density[13] == pytest.approx(0.14920, abs=1e-5)              # not the disc's 5 / (pi 2^2) = 0.3979
    # A corner has three neighbours at 2 µm and three at 2 sqrt(2): its fifth is at 2 sqrt(2).
    assert density[0] == pytest.approx(5 / (4 / 3 * np.pi * (2 * np.sqrt(2)) ** 3), rel=1e-12)
    assert density[13] != pytest.approx(spc.local_density(lattice[:, :2][[0, 1, 3, 4, 9, 10]], k=5)[0])
    assert in_unit(spc.summary_units("local_density_median", "cells/px²", 3), {"unit": "µm"}) == "cells/µm³"
    assert in_unit(spc.summary_units("local_density_median", "cells/px²", 2), {"unit": "px"}) == "cells/px²"
    assert in_unit(spc.summary_units("hull_area_median", "px²", 3), {"unit": "µm"}) == "µm²"    # stays an area


def test_a_planar_statistic_ignores_z():
    """Ripley's L, the hulls and the radial geometry are the same whatever the third column holds."""
    from review.domain import spatial_compute as spc

    rng = np.random.default_rng(3)
    flat = rng.uniform(0, 50, (60, 2))
    high = np.column_stack([flat, rng.uniform(0, 500, 60)])
    other = np.column_stack([flat, rng.uniform(0, 500, 60)])
    a, b, c = (spc.ripley_l(p, n_sims=6) for p in (flat, high, other))
    for result in (b, c):
        np.testing.assert_array_equal(result.r, a.r)
        np.testing.assert_array_equal(result.L_minus_r, a.L_minus_r)
        np.testing.assert_array_equal(result.csr_hi, a.csr_hi)
    labels = spc.detect_colonies(flat, eps_mult=1.0, min_samples=2).labels
    np.testing.assert_array_equal(spc.colony_stats(high, labels).hull_area, spc.colony_stats(flat, labels).hull_area)
    np.testing.assert_array_equal(spc.intra_colony_geometry(high, labels).r_over_R,
                                  spc.intra_colony_geometry(flat, labels).r_over_R)
    with pytest.raises(ValueError):
        spc.nearest_neighbour_distance(np.zeros((4, 4)))


# ── the positions: calibration, per field ────────────────────────────────────────────────────────────────────────


def test_xy_pixels_are_scaled_by_the_recorded_pixel_size(page):
    from review.features.spatial.collect import collect_spatial_frame
    from review.features.spatial.distances_compute import Calibration

    ctx, _window = page
    frame = collect_spatial_frame(ctx, "A01", calibration=Calibration(X_UM, Y_UM))
    np.testing.assert_allclose(frame["points_xyz"], CELLS_UM, rtol=0, atol=1e-12)      # x_um != y_um: 0.5 and 0.25
    np.testing.assert_allclose(frame["points"], CELLS_UM[:, :2], rtol=0, atol=1e-12)
    assert frame["unit"] == "µm"
    flat = collect_spatial_frame(ctx, "A01")                       # no calibration: pixels, as ever, and no Z
    np.testing.assert_allclose(flat["points"], [[0, 0], [4, 0], [0, 20]])
    assert flat["unit"] == "px" and flat["points_xyz"] is None


def test_3d_positions_stay_within_their_field(qtbot, tmp_path):
    """Two fields whose cells share coordinates (each field's own pixels): no cell's neighbour is in the other."""
    from tests._minimal_shell import build_page

    one_field = [_three_cells()[0], _three_cells()[1]]
    both = one_field + [(2, *c[1:]) for c in one_field]
    ctx, _window, _frame, _bands = build_page(qtbot, "Spatial", write_volume_dataset(tmp_path, both))
    ctx.state.selection.selected_wells = {"A01"}
    payload = _payload(ctx)
    assert payload["unit"] == "µm" and payload["fov"].tolist() == ["1", "1", "2", "2"]
    # One frame for the well would put each cell's twin at 0.0; the field's own cell is sqrt(2² + 10²) away.
    np.testing.assert_allclose(payload["nnd"], np.sqrt(104.0))


# ── the page: the control, the mode, the numbers ─────────────────────────────────────────────────────────────────


def test_flipping_distances_changes_the_numbers_the_way_the_spec_says(page):
    from review.features.spatial import distances_compute as sp_dist

    ctx, window = page
    seg = ctx.widgets.get("_sp_distances_seg")
    st = ctx.state.feature_slice("spatial")
    assert seg.isVisibleTo(window) and seg.isEnabled() and seg.currentData() == sp_dist.DISTANCES_3D
    three = _payload(ctx)
    assert three["nnd"][0] == pytest.approx(5.0) and three["unit"] == "µm" and three["distances"] == "3d"
    assert three["points"].shape == (3, 2)                          # what the map draws: X and Y
    seg.setCurrentByData(sp_dist.DISTANCES_2D)                      # the user's click, through the real controller
    assert st.distances == "2d"
    two = st.frames[0]
    # In the plane and in pixels: B is 4 px away along X, C is 20 px away along Y.
    assert two["nnd"][0] == pytest.approx(4.0) and two["unit"] == "px" and two["distances"] == "2d"
    seg.setCurrentByData(sp_dist.DISTANCES_3D)
    assert st.frames[0]["nnd"][0] == pytest.approx(5.0)


def test_ripley_stays_xy_in_3d_mode(page):
    from review.domain import spatial_compute as spc
    from review.features.spatial import state as sp_state

    ctx, _window = page
    st = ctx.state.feature_slice("spatial")
    st.viz = sp_state.VIZ_RIPLEY
    three = _payload(ctx)
    assert three["distances"] == "3d"
    want = spc.ripley_l(CELLS_UM[:, :2])
    np.testing.assert_allclose(three["ripley"].r, want.r, rtol=1e-12)
    np.testing.assert_allclose(three["ripley"].L_minus_r, want.L_minus_r, rtol=1e-12)
    np.testing.assert_allclose(three["ripley"].csr_hi, want.csr_hi, rtol=1e-12)


def test_the_figure_states_the_mode_and_what_stays_in_x_and_y(page):
    from review.features.spatial import distances_compute as sp_dist

    ctx, _window = page
    fig = ctx.widgets.get("_sp_canvas").figure
    _payload(ctx)
    assert fig._suptitle.get_text() == "3-D distances, µm. Ripley, colony area and the radial profile are measured in X and Y."
    ctx.widgets.get("_sp_distances_seg").setCurrentByData(sp_dist.DISTANCES_2D)
    assert fig._suptitle.get_text() == "2-D distances, px."
    assert {ax.get_xlabel() for ax in fig.axes} == {"x (px)"}


def test_the_summary_is_3d_too_and_says_its_density_unit(page):
    from review.features.spatial import state as sp_state
    from review.features.spatial import controller as sp_ctrl

    ctx, _window = page
    st = ctx.state.feature_slice("spatial")
    sp_ctrl.sp_set_level(ctx, sp_state.LEVEL_SUMMARY)
    sp_ctrl.sp_recompute(ctx)
    result = st.last_result
    assert result["distances"] == "3d" and result["unit"] == "µm"
    assert result["summaries"][0, 0].nnd_median == pytest.approx(5.0)       # A 5.0, B 10.2, C 5.0
    ctx.widgets.get("_sp_distances_seg").setCurrentByData("2d")
    sp_ctrl.sp_recompute(ctx)
    assert st.last_result["distances"] == "2d" and st.last_result["unit"] == "px"
    assert st.last_result["summaries"][0, 0].nnd_median == pytest.approx(4.0)   # A 4, B 4, C 20, in pixels


def test_the_cell_export_names_the_3d_columns(page):
    from review.features.spatial import controller as sp_ctrl
    from review.features.spatial.cell_scope_compute import cell_scope

    ctx, _window = page
    sp_ctrl.sp_recompute(ctx)
    scope = cell_scope(ctx)
    assert scope.required_columns == ("shape_centroid_col", "shape_centroid_row", "centroid_z_um")
    geometry = dict(scope.notes)["geometry"]
    assert "shape_centroid_col x 0.5 µm" in geometry and "shape_centroid_row x 0.25 µm" in geometry
    assert geometry.endswith("Ripley, colony area and the radial profile are measured in X and Y.")


# ── when the control is offered, and when it cannot be used ──────────────────────────────────────────────────────


def _tracking_scales(path, tmp_path):
    """What the tracking step reads from the dataset's own acquisition record, put beside an input archive as the step finds it."""
    from pipeline import tracking as trk
    from review.domain.acquisition_time import read_acquisition_record
    from util.acquisition_record import write_record_file

    record = read_acquisition_record(path)[0]
    assert record is not None
    folder = tmp_path / "tracking_input"
    folder.mkdir(exist_ok=True)
    write_record_file(folder / "acquisition.json", record)
    return trk.well_scales(folder / "A01.zip", ["0h"], volume=True)


def _page_on(qtbot, tmp_path, **kwargs):
    from tests._minimal_shell import build_page

    ctx, window, _frame, _bands = build_page(qtbot, "Spatial", write_volume_dataset(tmp_path, _three_cells(), **kwargs))
    ctx.state.selection.selected_wells = {"A01"}
    return ctx, window


def test_distances_shows_only_on_a_volume_dataset_and_is_disabled_without_a_step(qtbot, tmp_path, mini_dataset_shape):
    from review.features.spatial import distances_compute as sp_dist
    from tests._minimal_shell import build_page

    ctx, window, _frame, _bands = build_page(qtbot, "Spatial", mini_dataset_shape)         # a 2-D dataset
    ctx.state.selection.selected_wells = {"A01"}
    assert not ctx.widgets.get("_sp_distances_seg").isVisibleTo(window)
    assert _payload(ctx)["distances"] is None

    projected, window = _page_on(qtbot, tmp_path / "p", handling="max")                     # a projection run, not a volume
    assert not projected.widgets.get("_sp_distances_seg").isVisibleTo(window)

    no_step, window = _page_on(qtbot, tmp_path / "s", z_step=None)
    seg = no_step.widgets.get("_sp_distances_seg")
    assert seg.isVisibleTo(window) and not seg.isEnabled()
    assert seg.toolTip().endswith("3-D distances need the Z step, which is not recorded.")
    assert seg.currentData() == sp_dist.DISTANCES_2D                    # it reads what the page computes
    payload = _payload(no_step)
    assert payload["distances"] == "2d" and payload["unit"] == "px"     # never a Z in one unit beside an X in another

    no_pixel, window = _page_on(qtbot, tmp_path / "x", record_pixel=None, block_pixel=None)
    seg = no_pixel.widgets.get("_sp_distances_seg")
    assert not seg.isEnabled() and seg.toolTip().endswith("3-D distances need the pixel size, which is not recorded.")

    neither, window = _page_on(qtbot, tmp_path / "n", z_step=None, record_pixel=None, block_pixel=None)
    assert neither.widgets.get("_sp_distances_seg").toolTip().endswith(       # one sentence, not the two joined
        "3-D distances need the Z step and the pixel size, which are not recorded.")


def test_an_unevenly_cut_volume_is_placed_in_3d_when_the_record_states_its_step(qtbot, tmp_path):
    """Q150: the record's acquired step is per original plane index, so planes 1, 2 and 5 (spaced 1 and then 3) still have
    micrometres, as the cell table's ``centroid_z_um`` and the tracking record say for the same dataset."""
    from review.features.spatial import distances_compute as sp_dist

    path = write_volume_dataset(tmp_path, _three_cells(), kept=[0, 1, 4], acquired=2.0,
                                 block_z_step=None,                 # nothing typed: only the record states a step
                                 record_pixel=(X_UM, X_UM))      # square: the tracking step needs one size
    from tests._minimal_shell import build_page

    ctx, window, _frame, _bands = build_page(qtbot, "Spatial", path)
    ctx.state.selection.selected_wells = {"A01"}
    seg = ctx.widgets.get("_sp_distances_seg")
    assert seg.isVisibleTo(window) and seg.isEnabled()
    found = sp_dist.dataset_distances(ctx)
    assert found.available and found.reason is None
    payload = _payload(ctx)
    assert payload["distances"] == "3d" and "error" not in payload
    scales = _tracking_scales(path, tmp_path)                                  # the tracking step, same record
    assert scales["um_per_plane_index"] == 2.0 and scales["distances_3d_reason"] == found.reason


def test_an_unevenly_cut_volume_with_no_recorded_step_has_the_same_reason_on_the_page_and_in_the_tracking_record(qtbot, tmp_path):
    from review.features.spatial import distances_compute as sp_dist
    from tests._minimal_shell import build_page

    path = write_volume_dataset(tmp_path, _three_cells(), kept=[0, 1, 4], record_pixel=(X_UM, X_UM))   # typed 2.0, none recorded
    ctx, window, _frame, _bands = build_page(qtbot, "Spatial", path)
    ctx.state.selection.selected_wells = {"A01"}
    seg = ctx.widgets.get("_sp_distances_seg")
    assert seg.isVisibleTo(window) and not seg.isEnabled()                       # no one number divides a typed step
    assert seg.toolTip().endswith("3-D distances need the Z step, which is not recorded.")
    assert _payload(ctx)["distances"] == "2d"
    assert _tracking_scales(path, tmp_path)["distances_3d_reason"] == sp_dist.dataset_distances(ctx).reason
    even, _w = _page_on(qtbot, tmp_path / "even", kept=[0, 2, 4])             # one step of two planes: fine
    assert even.widgets.get("_sp_distances_seg").isEnabled()


def test_a_page_0_well_in_a_3d_dataset_is_named_not_reported_as_empty(qtbot, tmp_path):
    from review.features.spatial import controller as sp_ctrl
    from review.features.spatial import distances_compute as sp_dist
    from review.features.spatial import state as sp_state

    ctx, _window = _page_on(qtbot, tmp_path, page0_wells=("A02",))
    ctx.state.selection.selected_wells = {"A01", "A02"}
    sp_ctrl.sp_recompute(ctx)
    frames = {f["well"]: f for f in ctx.state.feature_slice("spatial").frames}
    assert frames["A01"]["nnd"][0] == pytest.approx(5.0) and "error" not in frames["A01"]       # the others compute in 3-D
    assert frames["A02"]["error"] == "This well has no Z positions; set Distances to 2-D to analyse it."
    assert frames["A02"]["error"] == sp_dist.NO_Z_POSITIONS
    ctx.widgets.get("_sp_distances_seg").setCurrentByData(sp_dist.DISTANCES_2D)          # in 2-D it is analysed
    two = {f["well"]: f for f in ctx.state.feature_slice("spatial").frames}
    assert "error" not in two["A02"] and two["A02"]["n_cells"] > 0
    ctx.widgets.get("_sp_distances_seg").setCurrentByData(sp_dist.DISTANCES_3D)
    sp_ctrl.sp_set_level(ctx, sp_state.LEVEL_SUMMARY)
    sp_ctrl.sp_recompute(ctx)
    result = ctx.state.feature_slice("spatial").last_result
    assert result["no_z_wells"] == ["A02"] and result["wells"] == ["A01", "A02"]
    assert result["summaries"][1, 0] is None                              # no number for it, and the figure says why
    labels = [t.get_text() for t in ctx.widgets.get("_sp_canvas").figure.axes[0].get_yticklabels()]
    assert labels == ["A01", "A02 (no\u00a0Z)"]


def _summary_with_a_marked_well(qtbot, tmp_path, *, display, label=None):
    from review.features.spatial import controller as sp_ctrl
    from review.features.spatial import state as sp_state

    ctx, window = _page_on(qtbot, tmp_path, page0_wells=("A02",))
    ctx.state.selection.selected_wells = {"A01", "A02"}
    if label:
        ctx.state.dataset.well_labels = {"A02": label}                       # a typed Well Labels entry, as users have
    st = ctx.state.feature_slice("spatial")
    st.summary_display = display
    sp_ctrl.sp_set_level(ctx, sp_state.LEVEL_SUMMARY)
    sp_ctrl.sp_recompute(ctx)
    assert st.last_result["no_z_wells"] == ["A02"]
    return ctx, st


def test_the_no_z_mark_is_never_split_across_lines_on_a_narrow_canvas(qtbot, tmp_path):
    # A typed label that tick_fit breaks at its spaces ("Treated well (no Z)" came out as Treated / well (no / Z)).
    # Whether tick_fit wraps at all on a given canvas depends on the font and the dpi (it shrinks the labels first,
    # and DejaVu Sans at 100 dpi, as in CI, fits by shrinking alone), so the drawn label is checked whole at every
    # width, and the wrapping rule itself is checked on the label the page builds, at every line count it tries.
    from review.core.tick_fit import WRAP_LINES, _wrapped

    ctx, _st = _summary_with_a_marked_well(qtbot, tmp_path, display="heatmap", label="Treated well")
    canvas = ctx.widgets.get("_sp_canvas")
    fig = canvas.figure
    for width in (512, 300, 160):
        fig.set_size_inches(width / fig.dpi, 300 / fig.dpi)
        canvas.draw()
        labels = [t.label1.get_text() for t in fig.axes[0].yaxis.get_major_ticks()]  # as drawn, after tick_fit
        assert labels[0] == "A01", labels                                 # the well with Z positions carries no mark
        assert labels[1].replace("\n", " ") == "Treated well (no\u00a0Z)", (width, labels)
        assert labels[1].endswith("(no\u00a0Z)") and "(no\n" not in labels[1], (width, labels)
    built = labels[1].replace("\n", " ")
    for lines in WRAP_LINES:
        wrapped = _wrapped((built,), lines)[0]
        assert wrapped.endswith("(no\u00a0Z)") and "(no\n" not in wrapped, (lines, wrapped)
    assert _wrapped((built,), 3)[0] == "Treated\nwell\n(no\u00a0Z)"      # broken between the name and the mark only


def test_a_marked_well_is_named_in_the_lines_legend_not_left_out(qtbot, tmp_path):
    ctx, _st = _summary_with_a_marked_well(qtbot, tmp_path, display="line")
    ax = ctx.widgets.get("_sp_canvas").figure.axes[0]
    assert [t.get_text() for t in ax.get_legend().get_texts()] == ["A01", "A02 (no\u00a0Z)"]
    assert len(ax.lines) == 2 and not len(ax.lines[1].get_xdata())          # the mark has a handle and no line


def test_the_3d_note_does_not_run_into_the_axes_title_on_a_narrow_canvas(qtbot, tmp_path):
    ctx, _st = _summary_with_a_marked_well(qtbot, tmp_path, display="heatmap")
    canvas = ctx.widgets.get("_sp_canvas")
    fig = canvas.figure
    fig.set_size_inches(512 / fig.dpi, 250 / fig.dpi)
    canvas.draw()
    renderer = canvas.get_renderer()
    note, title = fig._suptitle.get_window_extent(renderer), fig.axes[0].title.get_window_extent(renderer)
    assert fig._suptitle.get_text().startswith("3-D distances") and title.width > 0
    assert not note.overlaps(title), (note, title)


def test_the_summary_csv_says_the_distances_on_a_volume_dataset_only(page):
    from review.features.spatial import controller as sp_ctrl
    from review.features.spatial import state as sp_state
    from review.features.spatial.collect import summary_matrix_to_csv_rows

    ctx, _window = page
    st = ctx.state.feature_slice("spatial")
    sp_ctrl.sp_set_level(ctx, sp_state.LEVEL_SUMMARY)
    sp_ctrl.sp_recompute(ctx)
    row = summary_matrix_to_csv_rows(st.last_result)[0]
    assert (row["distances"], row["position_unit"]) == ("3d", "um") and list(row)[-2:] == ["distances", "position_unit"]
    ctx.widgets.get("_sp_distances_seg").setCurrentByData("2d")
    sp_ctrl.sp_recompute(ctx)
    row = summary_matrix_to_csv_rows(st.last_result)[0]
    assert (row["distances"], row["position_unit"]) == ("2d", "px")
    plain = {"wells": ["A01"], "timepoints": [0.0], "metric_col": "", "summaries": st.last_result["summaries"]}
    mixed = dict(st.last_result, unit="mixed")                                # more than one unit: said, not guessed
    assert summary_matrix_to_csv_rows(mixed)[0]["position_unit"] == "mixed"
    assert "distances" not in summary_matrix_to_csv_rows(plain)[0]          # a 2-D dataset's file is as it was
    assert list(summary_matrix_to_csv_rows(plain)[0]) == [
        "well", "timepoint_hours", "n_cells", "n_colonies", "n_colonies_with_hull", "nnd_median", "knn5_mean_median",
        "local_density_median", "colony_size_mean", "hull_area_median", "packing_density_median", "icc_metric_col", "icc"]


def test_an_entered_pixel_size_that_contradicts_the_record_stands_for_both_axes(qtbot, tmp_path):
    from review.features.spatial.distances_compute import dataset_distances

    ctx, _window = _page_on(qtbot, tmp_path, block_pixel=0.8)       # the record says 0.5 x 0.25
    cal = dataset_distances(ctx).calibration
    assert (cal.x_um, cal.y_um) == (0.8, 0.8)
    payload = _payload(ctx)                                          # B 3.2 µm along X, C 16 µm along Y, 10 up in Z
    assert payload["nnd"][0] == pytest.approx(np.sqrt(3.2**2 + 10.0**2))      # the record's own axes would give 5.0
    same, _w = _page_on(qtbot, tmp_path / "same", block_pixel=0.5004)   # within tolerance: the record's two axes
    cal = dataset_distances(same).calibration
    assert (cal.x_um, cal.y_um) == (X_UM, Y_UM)


def test_the_dataset_is_read_once_per_recompute_and_again_after_a_reload(page, monkeypatch):
    from review.features.spatial import controller as sp_ctrl
    from review.features.spatial import distances_compute as sp_dist

    ctx, _window = page
    ctx.state.selection.selected_wells = {"A01", "A02", "B01"}
    reads = []
    real = sp_dist.dataset_distances
    monkeypatch.setattr(sp_dist, "dataset_distances", lambda c: reads.append(1) or real(c))
    sp_ctrl.sp_recompute(ctx)
    assert len(ctx.state.feature_slice("spatial").frames) == 3 and len(reads) == 1       # not one per well
    store = ctx.widgets.get("_sp_binder").store
    assert store.distances.offered
    ctx.state.dataset.pipeline_info["z"]["handling"] = "max"        # the dataset changed under the page
    assert store.distances.offered                                   # held until the page reloads it...
    store.reload(timepoints=False)
    assert not store.distances.offered                               # ...and then it is read afresh


def test_the_run_s_pixel_size_stands_in_for_a_record_that_states_none(qtbot, tmp_path):
    ctx, _window = _page_on(qtbot, tmp_path, record_pixel=None, block_pixel=0.5)
    payload = _payload(ctx)
    # Both axes at the run's 0.5 µm: B is 2 µm along X, C is 10 µm along Y (5.0 only had y_um been the record's 0.25).
    assert payload["distances"] == "3d" and payload["nnd"][0] == pytest.approx(10.0)


def test_a_saved_choice_survives_and_a_bad_one_falls_back():
    from review.features.spatial.state import SpatialState

    st = SpatialState()
    assert st.distances == "3d" and st.to_config()["distances"] == "3d"
    st.apply_config({"distances": "2d"})
    assert st.distances == "2d"
    st.apply_config({"distances": "4d"})
    assert st.distances == "3d"


# ── a 2-D dataset is exactly what it was ─────────────────────────────────────────────────────────────────────────
# The expected values were measured on the commit these changes are based on (4593a44bc) and are compared exactly.


def test_two_d_compute_is_unchanged():
    from review.domain import spatial_compute as spc

    rng = np.random.default_rng(11)
    pts = rng.uniform(0, 100, (40, 2))
    fields = np.array(["1", "2"] * 20)
    assert float(spc.nearest_neighbour_distance(pts).sum()) == 341.23135602687034
    assert float(np.nansum(spc.nearest_neighbour_distance(pts, fields))) == 461.93460914375675
    assert float(spc.knn_mean_distance(pts, 5).sum()) == 645.5625978224285
    assert float(spc.local_density(pts, 5).sum()) == 0.13492978473237544
    ripley = spc.ripley_l(pts, n_sims=5)
    assert [float(v) for v in ripley.L_minus_r[:3]] == [-0.5977047073950745, -1.195409414790149, -1.7931141221852236]
    assert [float(v) for v in ripley.csr_hi[:3]] == [1.1619960684980097, 0.7598136695355004, 0.8910008892337998]
    colonies = spc.detect_colonies(pts, eps_mult=1.0, min_samples=2)
    assert colonies.labels.tolist() == [-1, -1, 0, 1, -1, 2, 3, -1, -1, 4, 5, -1, -1, -1, -1, -1, 0, 6, 3, 5, 1, 2, -1,
                                        -1, 0, -1, 7, 4, -1, 1, -1, 6, 3, -1, -1, 3, 7, -1, -1, -1]
    np.testing.assert_array_equal(spc.colony_stats(pts, colonies.labels).hull_area,
                                  [20.188468116267465, 14.689332003330358, np.nan, 47.88098063470826, np.nan, np.nan,
                                   np.nan, np.nan])
    geometry = spc.intra_colony_geometry(pts, colonies.labels)
    assert float(np.nansum(geometry.r_over_R)) == 17.511723229086936 and float(np.nansum(geometry.d_edge)) == 0.0
    s = spc.summarise_frame(pts, metric=pts[:, 0], eps_mult=1.0, min_samples=2)
    assert (s.n_cells, s.n_colonies, s.n_colonies_with_hull) == (40, 8, 3)
    assert (s.nnd_median, s.knn5_mean_median, s.local_density_median) == (
        8.102757431896336, 15.604378408614384, 0.0031758143530861965)
    assert (s.colony_size_mean, s.hull_area_median, s.packing_density_median, s.icc) == (
        2.5, 20.188468116267465, 0.14859968486577046, 0.9842399520217693)


def test_a_two_d_dataset_through_the_page_is_unchanged(qtbot, mini_dataset_shape):
    from review.features.spatial import controller as sp_ctrl
    from review.features.spatial import state as sp_state
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Spatial", mini_dataset_shape)
    ctx.state.selection.selected_wells = {"A01"}
    payload = _payload(ctx)
    # Cells sit at (3c, 2c) pixels, so each one's nearest neighbour is the next, sqrt(3² + 2²) away.
    assert payload["unit"] == "px" and payload["distances"] is None and payload["distances_note"] == ""
    np.testing.assert_array_equal(payload["points"], np.array([[3.0 * c, 2.0 * c] for c in range(1, 7)]))
    np.testing.assert_array_equal(payload["nnd"], np.full(6, 3.605551275463989))
    fig = ctx.widgets.get("_sp_canvas").figure
    assert fig._suptitle is None
    sp_ctrl.sp_set_level(ctx, sp_state.LEVEL_SUMMARY)
    sp_ctrl.sp_recompute(ctx)
    summary = ctx.state.feature_slice("spatial").last_result
    assert summary["unit"] == "px" and summary["summaries"][0, 0].nnd_median == 3.605551275463989
