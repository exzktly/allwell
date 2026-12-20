"""K7: Review's track store and the Tracking page on a whole-volume run: the store reads and edits 3-D labels, the table's
*Planes* column, the inspector's *Z position*, the page's two honest notes, and lengths in three dimensions.

The dataset is ``tests/fixtures/tracked_dataset.py``'s volume variant (K11), whose ``expected`` is worked from the script alone
and never through ``pipeline.track_tables``. Its stacks are five pages deep and cut: the pages are acquisition planes
``CUT = (1, 3, 5, 7, 9)`` (so ``z_index`` is not the stack position), or ``UNEVEN = (0, 1, 2, 5, 9)`` (so the voxel mean of a
cell over three pages is a fraction, which a rule that reads the centre page gets wrong). The page tests build the real
Tracking page through ``tests/_minimal_shell.build_page``, select the well, open the Table view as a person does and read
what reached the table widget and the status line.
"""

from __future__ import annotations

import math
from types import SimpleNamespace

import pandas as pd
import pytest

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking.units_compute", reason="the Tracking feature is not in this build")      # the whole file skips when the feature is absent

from pipeline import track_tables as tt  # noqa: E402
from pipeline import tracking as trk  # noqa: E402
from review.data import effective_mask, track_store  # noqa: E402
from review.features.tracking import inspector_compute as ic  # noqa: E402
from review.features.tracking import units_compute  # noqa: E402
from review.persistence import mask_edits as mask_file  # noqa: E402
from tests._minimal_shell import build_page  # noqa: E402
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset  # noqa: E402

CUT = (1, 3, 5, 7, 9)
UNEVEN = (0, 1, 2, 5, 9)
PIXEL = 0.75
COLUMN = "gfp_mean_intensity"
HEADER_2D = ["Well", "Field", "Track", "Parent", "Lineage", "Gen.", "First (h)", "Last (h)", "Frames", "Start", "Fate",
             "Cell cycle (h)", "Speed (px/h)", "Net displacement (px)", "Path (px)", "Straightness"]
DRIFT_NOTE = "Drift is corrected in X and Y only."
NO_STEP_NOTE = "3-D distances need the Z step, which is not recorded."
TP = "01h30m"          # the last frame of nucleus 2


@pytest.fixture(autouse=True)
def clean_memo():
    track_store.clear_memo()
    yield
    track_store.clear_memo()


def _volume(tmp_path, *, plane_indices=CUT, z_step_um=1.0, pixel_size_um=PIXEL, fovs=("001",), name="ds"):
    return build_tracked_dataset(tmp_path / name, wells=("A01",), fovs=fovs, gap_fov=None, copies={}, with_images=True,
                                 pixel_size_um=pixel_size_um, depth=5, z_step_um=z_step_um, plane_indices=plane_indices)


def _load(ds):
    track_store.invalidate(ds.out_dir, "A01")
    return track_store.load_well_tracks(ds.out_dir, "A01", schema=SCHEMA, sep=SEPARATOR)


def _label_stack(ds, fov, timepoint):
    archive = ds.out_dir / "A01_out.zip"
    entry = effective_mask.frame_index(archive, schema=SCHEMA, sep=SEPARATOR)[(fov.lstrip("0") or "1", timepoint)]
    return effective_mask.read_label_stack(archive, entry.member)


# ── the store reads a volume ───────────────────────────────────────────────────────────────────────────────


def test_the_store_reads_a_volume_cell_in_three_dimensions(tmp_path):
    """Nucleus 1 of field 001 at index 4 is centred at row 8, column 8 + 2 * 4 = 16, on the page the script sinks it to (page 2
    of 0..4), which is acquisition plane ``CUT[2] = 5``: not the page number 2, and not the plane number 6."""
    ds = _volume(tmp_path)
    labels, planes = _label_stack(ds, "001", "02h00m")
    assert labels.shape == (5, 64, 64) and planes == CUT
    centre = track_store._pixel_centre(labels, 1, planes)
    assert centre == (8.0, 16.0, 5.0)
    assert ds.expected["A01"]["volume"]["cells"][("001", 4, 1)]["z_index"] == centre[2]
    # a 2-D frame still has two numbers
    assert track_store._pixel_centre(labels[2], 1) == (8.0, 16.0)


@pytest.mark.parametrize("cut", [CUT, UNEVEN], ids=["even_cut", "uneven_cut"])
def test_the_store_and_the_step_agree_on_z_index(tmp_path, cut):
    """The store's centre of every cell of a frame equals the tracking step's own (``cell_centroids`` over the same stack
    and plane indices): one rule for the cell the step linked and the cell the editor creates. On the uneven cut a cell on
    pages 2, 3 and 4 (indices 2, 5, 9) is at 16/3, which a centre-page rule (5) or a linear map of the mean page does not give."""
    ds = _volume(tmp_path, plane_indices=cut, fovs=("001", "002"))
    seen = set()
    for fov in ("001", "002"):
        for token in ds.timepoints[:6]:
            labels, planes = _label_stack(ds, fov, token)
            step = trk.cell_centroids(labels[None], planes)
            assert len(step) > 0
            for _, row in step.iterrows():
                mine = track_store._pixel_centre(labels, int(row["nucleus_id"]), planes)
                assert mine == pytest.approx((row["row"], row["col"], row["z"]))
                seen.add(round(mine[2], 6))
    if cut == UNEVEN:
        assert any(abs(z - round(z)) > 0.1 for z in seen)          # the fixture does tell the rules apart
        assert tt.z_index_from_stack_position([2, 3, 4], planes) == pytest.approx(16 / 3)


def test_an_edited_add_carries_z_index(tmp_path):
    """A cell the editor adds on acquisition plane 7 (page 3 of the cut) is created with ``z_index`` 7.0 and the position of its
    pixels; with no ``plane_index`` the volume refuses the edit rather than guessing a plane."""
    ds = _volume(tmp_path)
    labels, _planes = _label_stack(ds, "001", TP)
    assert labels.max() == 9
    sums = tt.frame_checksums(ds.out_dir / "A01_out.zip", schema=SCHEMA, sep=SEPARATOR)
    square = [[50, 50], [56, 50], [56, 56], [50, 56]]
    base = {"op": "add", "fov": "001", "timepoint": TP, "frames": {TP: sums[("001", TP)]}, "source": "all-well",
            "batch": "b1", "label": 10, "polygon": square}
    (applied,) = mask_file.append_ops(ds.out_dir, "A01", [{**base, "plane_index": 7}])
    tracks = _load(ds)
    report = tracks.mask_report
    assert report.applied == (applied,) and report.not_applicable == () and report.created == {("001", TP, 10)}
    row = tracks.links[(tracks.links["timepoint"] == TP) & (tracks.links["nucleus_id"] == 10)].iloc[0]
    assert (row["corrected_row_px"], row["corrected_col_px"], row["z_index"]) == (52.5, 52.5, 7.0)
    assert row["track_edited"] and pd.isna(row["prev_nucleus_id"])
    # a linked cell is untouched, and the new cell's track is its own one cell long
    assert tracks.links[tracks.links["nucleus_id"] == 2]["z_index"].tolist() == [5.0] * 4

    ds2 = _volume(tmp_path, name="ds2")
    sums2 = tt.frame_checksums(ds2.out_dir / "A01_out.zip", schema=SCHEMA, sep=SEPARATOR)
    (refused,) = mask_file.append_ops(ds2.out_dir, "A01", [{**base, "frames": {TP: sums2[("001", TP)]}}])
    again = _load(ds2)
    assert again.mask_report.applied == () and [i for i, _why in again.mask_report.not_applicable] == [refused]


def test_a_volume_links_file_without_z_index_is_named_unreadable(tmp_path):
    ds = _volume(tmp_path)
    links_file = tt.links_path(ds.out_dir / tt.TRACKS_DIR, "A01")
    links = pd.read_csv(links_file, dtype=str, keep_default_na=False)
    links.drop(columns=["z_index"]).to_csv(links_file, index=False, compression="gzip")
    tracks = _load(ds)
    assert track_store.well_kind(tracks) == ("unreadable", track_store.NO_Z_INDEX)
    assert "unreadable" in track_store.problems(tracks)


# ── the page ───────────────────────────────────────────────────────────────────────────────────────────────


def _page(qtbot, ds):
    ctx = build_page(qtbot, "Tracking", ds.out_dir)[0]
    from review.data.metric_labels import METRIC_KEY_TO_LABEL
    from review.features.tracking import controller
    from review.features.tracking.state import VIEWS

    ctx.window.show()
    qtbot.waitExposed(ctx.window)
    st = ctx.state.feature_slice("tracking")
    st.channel, st.metric = "GFP", METRIC_KEY_TO_LABEL["mean_intensity"]
    ctx.state.selection.selected_wells = {"A01"}
    controller.tr_on_selection_changed(ctx)
    qtbot.waitUntil(lambda: st.bridge is None and st.data is not None and "A01" in st.data, timeout=10000)
    ctx.widgets.get("_tr_view_bar").setCurrentIndex(VIEWS.index("table"))
    return ctx


def _table(ctx):
    table = ctx.widgets.get("_tr_table")
    header = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    rows = [[table.item(r, c).text() for c in range(table.columnCount())] for r in range(table.rowCount())]
    return header, rows


def _status(ctx) -> str:
    return ctx.widgets.get("_tr_status").text()


def _cell(header, rows, track, column):
    (row,) = [r for r in rows if r[header.index("Track")] == str(track)]
    return row[header.index(column)]


def test_the_planes_column_reads_four_to_eight(qtbot, tmp_path):
    """Track 1 (nucleus 1) is on acquisition indices 3 to 7, plane numbers 4 to 8; track 3 (nucleus 7) on 5 to 7, planes 6 to 8; and
    track 2 (nucleus 2) stays on index 5, plane 6."""
    ctx = _page(qtbot, _volume(tmp_path))
    header, rows = _table(ctx)
    assert header[-1] == "Planes" and header[-2] == "Straightness"
    assert [_cell(header, rows, t, "Planes") for t in (1, 2, 3)] == ["4 to 8", "6", "6 to 8"]


def test_every_track_s_planes_are_the_fixtures_on_an_uneven_cut(qtbot, tmp_path):
    ds = _volume(tmp_path, plane_indices=UNEVEN, fovs=("001", "002"))
    ctx = _page(qtbot, ds)
    header, rows = _table(ctx)
    tracks = ds.expected["A01"]["volume"]["tracks"]
    got = {(r[header.index("Field")], int(r[header.index("Track")])): r[header.index("Planes")] for r in rows}
    want = {(t["fov"], track_id): t["planes"] for track_id, t in tracks.items()}
    assert got == want
    assert any(v == "6" for v in want.values())                   # a fraction (16/3) rounded half up to plane number 6


def test_the_page_says_drift_is_xy_only(qtbot, tmp_path):
    ctx = _page(qtbot, _volume(tmp_path))
    assert _status(ctx).endswith(f" · {DRIFT_NOTE}")
    assert NO_STEP_NOTE not in _status(ctx)                        # the step is recorded, so distances are 3-D


def test_the_page_says_why_distances_are_xy(qtbot, tmp_path):
    ctx = _page(qtbot, _volume(tmp_path, z_step_um=None))
    assert _status(ctx).endswith(f" · {NO_STEP_NOTE} · {DRIFT_NOTE}")
    header, rows = _table(ctx)
    assert (header[header.index("Path (µm)")], _cell(header, rows, 1, "Path (µm)")) == ("Path (µm)", "16.5")   # XY only: 22 px


def test_lengths_are_in_three_dimensions_when_the_run_recorded_both_scales(qtbot, tmp_path):
    """Track 1 walks 22 columns (16.5 µm) and sinks two pages of two planes each (2 µm a plane): path 9 steps of 1.5 µm and 2 of
    2.5 µm = 18.5, net hypot(16.5, 4); speed is the mean 3-D step over the half-hour frame. Every one is a number the XY columns
    cannot give."""
    ctx = _page(qtbot, _volume(tmp_path))
    header, rows = _table(ctx)
    assert _cell(header, rows, 1, "Path (µm)") == "18.5"
    assert _cell(header, rows, 1, "Net displacement (µm)") == f"{math.hypot(22 * PIXEL, 4.0):.1f}"
    assert _cell(header, rows, 1, "Speed (µm/h)") == f"{18.5 / 11 / 0.5:.2f}"


def test_a_2d_run_shows_no_planes_column_and_no_note(qtbot, tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds2d", wells=("A01",), fovs=("001",), gap_fov=None, copies={})
    ctx = _page(qtbot, ds)
    header, _rows = _table(ctx)
    assert header == HEADER_2D
    assert _status(ctx) == "9 tracks in 1 well · 1 is one frame long · Click a row to follow that cell"


# ── the notes and the Z position, without a page ──────────────────────────────────────────────────────────


def test_the_notes_of_a_volume_run_are_the_records_sentence_and_the_drift_one_and_a_2d_run_has_neither():
    notes = units_compute.make_units(0.5, "", None, volume=True, um_per_plane_index=None, distances_3d_reason=NO_STEP_NOTE,
                                     drift_axes=("y", "x")).notes
    assert notes == (NO_STEP_NOTE, DRIFT_NOTE)
    assert units_compute.make_units(0.5, "", None, volume=True, um_per_plane_index=2.0, distances_3d_reason=None,
                                    drift_axes=("y", "x")).z_notes == (DRIFT_NOTE,)
    # no drift correction was made: nothing to say about its axes
    assert units_compute.make_units(0.5, "", None, volume=True, drift_axes=None).z_notes == ()
    two_d = units_compute.make_units(0.5, "", None, volume=False, um_per_plane_index=2.0, distances_3d_reason=NO_STEP_NOTE,
                                     drift_axes=("y", "x"))
    assert two_d.notes == () and two_d.um_per_plane_index is None


@pytest.mark.parametrize("first, last, words", [(3, 7, "4 to 8"), (5, 5, "6"), (16 / 3, 16 / 3, "6"), (2.5, 4.4, "4 to 5")])
def test_the_planes_words_round_half_up_to_plane_numbers(first, last, words):
    assert units_compute.planes_text(first, last) == words


def test_the_inspector_states_the_z_position_in_micrometres(tmp_path):
    """Nucleus 1 at index 4 is on acquisition index 5 (plane 6), and the run's step is 2.5 µm per plane index."""
    ds = _volume(tmp_path, z_step_um=2.5)
    tracks = _load(ds)
    scale = track_store.record_z_scale(tracks.record)
    assert scale == 2.5
    words = ic.z_position_of(tracks.links, "001", "02h00m", 1, scale, 11)
    assert words == "12.5 µm (plane 6 of 11)"
    cell = ic.build_cell(1, "02h00m", list(ds.timepoints), "001", tracks.links, "tracked", {}, None, [], z_position=words)
    assert cell.measures[0] == ic.Measure("Z position", "12.5 µm (plane 6 of 11)")


def test_the_inspector_states_the_z_position_without_a_z_step(tmp_path):
    ds = _volume(tmp_path, z_step_um=None)
    tracks = _load(ds)
    scale = track_store.record_z_scale(tracks.record)
    assert scale is None
    assert ic.z_position_of(tracks.links, "001", "02h00m", 1, scale, 11) == "plane 6 of 11 · Z step not recorded"
    assert ic.z_position_of(tracks.links, "001", "02h00m", 1, scale, None) == "plane 6 · Z step not recorded"


def test_a_2d_dataset_s_cell_has_no_z_position_line(tmp_path):
    ds = build_tracked_dataset(tmp_path / "ds2d", wells=("A01",), fovs=("001",), gap_fov=None, copies={})
    tracks = _load(ds)
    assert ic.z_position_of(tracks.links, "001", "02h00m", 1, None, 11) == ""
    cell = ic.build_cell(1, "02h00m", list(ds.timepoints), "001", tracks.links, "tracked", {}, None, [])
    assert [m.name for m in cell.measures] == []


def _say_z_block(ds, planes_total=5, plane_indices=CUT):
    """Write the ``z`` block a whole-volume run puts in ``pipeline_info.json``: its ``planes_total`` is the planes the files HOLD."""
    import json

    path = ds.out_dir / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["z"] = {"handling": "volume", "planes_total": planes_total, "plane_indices": list(plane_indices)}
    path.write_text(json.dumps(info))


def _z_position_line(qtbot, ds, tracks):
    from review.features.tracking import editor_inspector_view as view

    ctx = _page(qtbot, ds)
    editor = SimpleNamespace(ctx=ctx, well="A01", fov="001", _links=tracks.links)
    cls = next(c for c in vars(view).values() if isinstance(c, type) and hasattr(c, "_z_position"))
    return ctx, editor, cls


def test_the_editors_inspector_counts_a_cut_datasets_planes_against_the_acquired_stack(qtbot, tmp_path):
    """The wiring, with nothing patched: the files hold five pages (the run block's ``planes_total``) but they are acquisition
    acquisition indices 1, 3, 5, 7, 9 (planes 2, 4, 6, 8, 10) of ten, so a cell on plane 6 reads ``plane 6 of 10``; ``of 5`` would be the held pages, the false total
    the Z bar never prints. The scale is the record's the store holds."""
    ds = _volume(tmp_path, z_step_um=2.5)
    _say_z_block(ds)
    tracks = _load(ds)
    ctx, editor, cls = _z_position_line(qtbot, ds, tracks)
    assert cls._z_position(editor, "02h00m", 1) == "12.5 µm (plane 6 of 10)"
    editor_2d = SimpleNamespace(ctx=ctx, well="A01", fov="001", _links=tracks.links.drop(columns=["z_index"]))
    assert cls._z_position(editor_2d, "02h00m", 1) == ""


def test_the_editors_inspector_counts_an_uncut_datasets_planes_against_its_held_pages(qtbot, tmp_path):
    ds = _volume(tmp_path, plane_indices=None, z_step_um=2.5)
    _say_z_block(ds, plane_indices=range(5))
    tracks = _load(ds)
    _ctx, editor, cls = _z_position_line(qtbot, ds, tracks)
    assert cls._z_position(editor, "02h00m", 1) == "5.0 µm (plane 3 of 5)"


@pytest.mark.parametrize("held, kept, acquired, total", [
    (5, CUT, 10, 10),        # a cut: the planes acquired
    (5, None, None, 5),      # no cut: the held pages are the stack
    (5, CUT, None, None),    # a cut of unknown acquired depth: no total, never "of 5"
])
def test_the_acquired_total_is_the_z_bars_rule(held, kept, acquired, total):
    from review.domain import z_view

    assert z_view.acquired_total(held, kept, acquired) == total


# ── the Motility view in three dimensions ──────────────────────────────────────────────────────────────────


def _motility(qtbot, ds):
    from review.features.tracking import motility_compute as mc

    ctx = _page(qtbot, ds)
    data = ctx.state.feature_slice("tracking").data
    return data, mc.collect_motility(data, [("A01", ["A01"])], min_steps=10, msd_min_steps=10, max_lag_steps=3)


def test_motility_speed_and_msd_are_in_three_dimensions(qtbot, tmp_path):
    """Only track 1 is 10 frames long. It steps 2 px (1.5 µm) in X, and where it sinks two planes (2 µm) the step is 2.5 µm:
    9 steps of 1.5 and 2 of 2.5. Speed is their mean over the half-hour frame, 18.5 / 11 / 0.5; the lag-1 MSD is
    (9 * 1.5**2 + 2 * 2.5**2) / 11. The XY-only values (3.0 µm/h, 2.25 µm²) are what a view that dropped Z would show."""
    _data, motility = _motility(qtbot, _volume(tmp_path))
    assert motility.speed_label == "Speed (µm/h)"
    assert motility.speed["A01"].tolist() == pytest.approx([18.5 / 11 / 0.5])
    lag_h, msd, frames = motility.msd["A01"]
    assert frames == (1, 2, 3)
    assert msd[0] == pytest.approx((9 * 1.5**2 + 2 * 2.5**2) / 11)
    assert lag_h.tolist() == [0.5, 1.0, 1.5]


def test_the_motility_page_has_one_pixel_size_the_records(qtbot, tmp_path):
    """The acquisition record says 0.75 µm a pixel and the run, as it ran, 0.5: the table's 3-D columns (``step_um``) were made
    with 0.5, so the MSD and the paths must be too, not 0.75. A step is then hypot(2 * 0.5, 2) = sqrt(5) where Z moves and 1
    elsewhere; the path of track 1 ends 22 px * 0.5 = 11 µm from its start."""
    import json

    ds = _volume(tmp_path)
    record_file = tt.record_path(ds.out_dir / tt.TRACKS_DIR, "A01")
    record = json.loads(record_file.read_text())
    assert record["parameters"]["um_per_px"] == PIXEL
    record["parameters"]["um_per_px"] = 0.5
    record_file.write_text(json.dumps(record))
    data, motility = _motility(qtbot, ds)
    wd = data["A01"]
    assert wd.units.um_per_px == 0.5 == track_store.record_scales(record)["um_per_px"]
    assert motility.speed["A01"].tolist() == pytest.approx([(9 * 1.0 + 2 * math.sqrt(5)) / 11 / 0.5], rel=1e-4)    # step_um is stored to four places
    assert motility.msd["A01"][1][0] == pytest.approx((9 * 1.0 + 2 * 5.0) / 11)
    line = next(p for p in motility.paths["A01"] if p.key == ("A01", 1))
    assert line.x[-1] == pytest.approx(11.0)


