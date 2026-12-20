"""Segmentation, then tracking, then Review's reading of the tracks, on a plate rendered here: no hand-built result.

``process_microscopy.main`` runs the real classical segmenter over ``A01.zip`` (two fields of three discs that walk three
pixels a timepoint, five timepoints) with ``--track``; the tracking step it starts is ``python -m pipeline.tracking`` in a
subprocess whose only stand-in is the Trackastra linker (``tests/_track_e2e``: nearest centroid, so no Torch). What the
run wrote is then read as Review reads it: ``review.data.track_store`` and the projector ``track_join`` for the per-cell
table, and ``review.features.tracking.collect`` for what the Tracking page draws.

Three runs: a 2-D plate; a three-plane plate under ``--z_handling max`` (the linker must be handed the projected 2-D
frames); and a whole-volume plate under ``--z_handling volume`` with two cylinders that share their XY footprint and
differ only in depth (they must stay two tracks, each with its own ``z_index``, linked with the ``ctc`` model).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("scipy")
pytest.importorskip("skimage")
pytest.importorskip("review.features.tracking.collect", reason="the Tracking feature is not in this build")

from pipeline import track_tables as tt  # noqa: E402
from review.data import data_loading, track_join, track_store  # noqa: E402
from review.features.tracking import collect  # noqa: E402
from tests import _track_e2e as e2e  # noqa: E402
from tests import _zstack_oracle as oracle  # noqa: E402

SCHEMA = "experiment:channel:well:fov:timepoint"
#: The area of a radius-5 disc as the classical segmenter masks it, in pixels.
DISC_AREA = 81


class Run:
    """One plate run through ``main`` with tracking on, and everything read back from it."""

    def __init__(self, root: Path, *, kind: str):
        self.root, self.kind = root, kind
        interpreter, self.log = e2e.make_interpreter(root / "interpreter")
        extra: tuple[str, ...] = ()
        if kind == "2d":
            e2e.render_plate(root / "in")
        elif kind == "max":
            e2e.render_plate(root / "in", planes=3)
            extra = ("--z_handling", "max")
        elif kind == "2d_conflict":     # 0.75 typed over a recorded 0.5, on the 2-D plate
            e2e.render_plate(root / "in")
            e2e.write_acquisition_record(root, timepoints=e2e.TIMEPOINTS, pixel_size_um=0.5, z_step_um=1.0,
                                         fields=tuple(e2e.FIELD_DISCS))
            extra = ("--pixel_size_um", "0.75")
        else:
            e2e.render_volume_plate(root / "in")
            if kind != "volume_typed":      # "volume_typed" is the plate with the sizes typed and no record at all
                e2e.write_acquisition_record(root, timepoints=e2e.TIMEPOINTS[:3], pixel_size_um=0.5, z_step_um=1.0)
            # "volume_conflict" types a pixel size (0.75) the record contradicts (it states 0.5)
            extra = ("--z_handling", "volume", "--z_step_um", "1",
                     "--pixel_size_um", "0.75" if kind == "volume_conflict" else "0.5")
        with pytest.MonkeyPatch.context() as patch:
            oracle.run_plate(patch, root / "in", root / "out", extra=(
                "--track", "greedy", "--track_no_drift", "--track_python", str(interpreter), *extra))
        self.out = root / "out"
        self.tracks_dir = self.out / "tracks"
        self.record = json.loads((self.tracks_dir / f"{e2e.WELL}_record.json").read_text())
        self.calls = e2e.linker_calls(self.log)
        self.info = json.loads((self.out / "pipeline_info.json").read_text())

    # --- what Review reads ---------------------------------------------------------------------------------

    def review_tracks(self) -> track_store.WellTracks:
        return track_store.load_well_tracks(self.out, e2e.WELL, schema=self.info.get("schema"),
                                            sep=self.info.get("separator"))

    def review_cells(self, column: str = "area_px"):
        """``collect.collect_wells`` on this dataset, with the per-cell table read the way the app's loader does it
        (``read_well_frame``) and the tracks joined by the function the app registers as its cache projector,
        ``track_join.apply_tracks_to_cache``."""
        frame = data_loading.read_well_frame(self.out / f"measurements_{e2e.WELL}.csv.gz")
        dataset = SimpleNamespace(data_dir=str(self.out), pipeline_info=self.info, cache={e2e.WELL: frame})
        ctx = SimpleNamespace(state=SimpleNamespace(dataset=dataset))
        assert track_join.apply_tracks_to_cache(ctx, e2e.WELL) == []
        frame = dataset.cache[e2e.WELL]
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(data_loading, "get_rows", lambda _ctx, _well: frame)
            return collect.collect_wells(ctx, [e2e.WELL], column)[e2e.WELL]


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    made: dict[str, Run] = {}

    def get(kind: str) -> Run:
        if kind not in made:
            made[kind] = Run(tmp_path_factory.mktemp(f"track_e2e_{kind}"), kind=kind)
        return made[kind]

    return get


def _paths(links, timepoints=e2e.TIMEPOINTS) -> dict[tuple[str, int], list[tuple[float, float]]]:
    """Each track as the corrected ``(row, col)`` of its cells in timepoint order, by ``(fov, track_id)``."""
    out: dict[tuple[str, int], list[tuple[float, float]]] = {}
    order = {t: i for i, t in enumerate(timepoints)}
    for (fov, track), rows in links.groupby(["fov", "track_id"]):
        rows = rows.iloc[np.argsort([order[t] for t in rows["timepoint"]], kind="stable")]
        out[(str(fov), int(track))] = [(float(r), float(c)) for r, c in zip(rows["corrected_row_px"],
                                                                            rows["corrected_col_px"])]
    return out


def _disc_path(fov: str, index: int, frames: int = 5) -> list[tuple[float, float]]:
    return [tuple(float(v) for v in e2e.centre(e2e.FIELD_DISCS[fov][index], t)) for t in range(frames)]


#: Every disc's track, by ``(field, track id)``: the discs of a field are numbered from the top of its first frame, and track
#: ids run on across the well's fields.
WALKED = {("1", 1): _disc_path("1", 0), ("1", 2): _disc_path("1", 1), ("1", 3): _disc_path("1", 2),
          ("2", 4): _disc_path("2", 0), ("2", 5): _disc_path("2", 1), ("2", 6): _disc_path("2", 2)}


# --- a 2-D plate ---------------------------------------------------------------------------------------------


def test_the_run_records_a_tracked_well_linked_by_the_stand_in_with_one_call_per_field(runs):
    run = runs("2d")
    assert {k: v["status"] for k, v in run.record["fields"].items()} == {"1": "tracked", "2": "tracked"}
    assert run.record["timepoints"] == list(e2e.TIMEPOINTS)
    assert run.record["provenance"]["model"] == "general_2d" and run.record["provenance"]["mode"] == "greedy"
    assert [(c.images.shape, c.labels.shape, c.volume) for c in run.calls] == [((5, 64, 64), (5, 64, 64), False)] * 2


def test_every_disc_is_one_track_of_five_cells_with_stable_ids(runs):
    links = tt.read_links(runs("2d").tracks_dir / f"{e2e.WELL}_links.csv.gz")
    assert _paths(links) == WALKED
    # the first two discs of field 1 pass each other's row at T3, so their segmenter labels swap there: a link made on the wrong id
    # column joins them to each other's earlier selves
    ids = {(str(f), int(t)): [int(i) for i in g.sort_values("timepoint")["nucleus_id"]] for (f, t), g in links.groupby(["fov", "track_id"])}
    assert ids[("1", 1)] == [1, 1, 2, 2, 2] and ids[("1", 2)] == [2, 2, 1, 1, 1] and ids[("1", 3)] == [3] * 5
    assert len(links) == 30 and set(links["track_n_cells"]) == {5}
    assert set(links["generation"]) == {0} and links["parent_track_id"].isna().all()
    # each cell's step is the three pixels its disc walked (its first cell has none)
    steps = links.groupby("track_id")["step_px"].apply(lambda s: [None if np.isnan(v) else round(v, 3) for v in s])
    assert all(s == [None, 3.0, 3.0, 3.0, 3.0] for s in steps)


def test_the_track_table_holds_the_walked_distances(runs):
    table = tt.read_table(runs("2d").tracks_dir / f"{e2e.WELL}_tracks.csv.gz").set_index("track_id")
    assert list(table.index) == [1, 2, 3, 4, 5, 6]
    assert set(table["n_cells"]) == {5} and set(table["first_timepoint"]) == {"T1"} and set(table["last_timepoint"]) == {"T5"}
    assert set(table["fate"]) == {"present_at_end"}
    # 3 px a frame over 4 steps, along a straight line, for every disc
    assert [round(v, 3) for v in table["path_px"]] == [12.0] * 6
    assert [round(v, 3) for v in table["net_px"]] == [12.0] * 6
    assert [round(v, 3) for v in table["straightness"]] == [1.0] * 6


def test_review_reads_the_same_tracks_for_the_well(runs):
    run = runs("2d")
    tracks = run.review_tracks()
    assert collect.well_status(tracks).kind == "usable"
    assert tracks.field_states == {"1": "tracked", "2": "tracked"}
    assert _paths(tracks.links) == WALKED
    data = run.review_cells()
    assert data.status.kind == "usable" and data.timepoints == e2e.TIMEPOINTS
    cells = data.cells
    assert len(cells) == 30 and set(cells["value"]) == {float(DISC_AREA)}      # the measured area of every cell
    by_track = {int(t): g.sort_values("index") for t, g in cells.groupby("track_id")}
    assert sorted(by_track) == [1, 2, 3, 4, 5, 6]
    for track, disc in zip(range(1, 7), [("1", 0), ("1", 1), ("1", 2), ("2", 0), ("2", 1), ("2", 2)]):
        group = by_track[track]
        assert list(group["fov"]) == [disc[0]] * 5 and list(group["index"]) == [0, 1, 2, 3, 4]
        assert list(zip(group["corrected_row_px"], group["corrected_col_px"])) == _disc_path(*disc)
    table = data.table.set_index("track_id")
    assert list(table["first_index"]) == [0] * 6 and list(table["last_index"]) == [4] * 6 and list(table["steps"]) == [4] * 6


# --- a three-plane plate under max ---------------------------------------------------------------------------


def test_under_max_the_linker_is_given_the_projected_two_d_frames(runs):
    run = runs("max")
    assert run.record["provenance"]["z"]["handling"] == "max"
    assert [(c.images.shape, c.labels.shape, c.volume) for c in run.calls] == [((5, 64, 64), (5, 64, 64), False)] * 2
    for call, fov in zip(run.calls, ("1", "2")):
        for t in range(5):
            cells = [e2e.centre(d, t) for d in e2e.FIELD_DISCS[fov]]
            stack = e2e.plane_stack(cells, 3)           # disc k is brightest on plane k, so no plane holds all three at 1000
            assert not any(np.array_equal(stack[p], stack.max(axis=0)) for p in range(3))
            assert np.array_equal(call.images[t], stack.max(axis=0)), (fov, t)
            assert np.array_equal(call.images[t], e2e.plane_image(cells, 1000)), (fov, t)
    links = tt.read_links(run.tracks_dir / f"{e2e.WELL}_links.csv.gz")
    assert _paths(links) == WALKED
    assert set(run.review_cells().cells["value"]) == {float(DISC_AREA)}


# --- a whole-volume plate ------------------------------------------------------------------------------------

#: The mean acquisition plane of the lower and the upper cylinder as the classical 3-D segmenter masks them.
Z_LOW, Z_HIGH = 0.486, 3.514
#: The same for the cylinder that appears at the second timepoint (``e2e.LATE_CYLINDER``, planes 0 and 1).
Z_LATE = 0.486


def test_under_volume_two_cylinders_that_differ_only_in_depth_stay_two_tracks(runs):
    run = runs("volume")
    assert run.record["fields"]["1"]["status"] == "tracked"
    call, = run.calls
    assert call.volume and call.model == "ctc" and call.images.shape == (3, 5, 64, 64) and call.labels.shape == (3, 5, 64, 64)
    assert run.record["provenance"]["model"] == "ctc" and run.record["provenance"]["z"]["handling"] == "volume"
    assert run.record["parameters"]["um_per_px"] == 0.5 and run.record["parameters"]["um_per_plane_index"] == 1.0
    links = tt.read_links(run.tracks_dir / f"{e2e.WELL}_links.csv.gz")
    walk = [tuple(float(v) for v in e2e.centre(e2e.FIELD_DISCS["1"][0], t)) for t in range(3)]
    late = [tuple(float(v) for v in e2e.LATE_CYLINDER)] * 2
    # the same footprint, twice; and a third cylinder that is there from T2 and begins its own track
    assert _paths(links, e2e.TIMEPOINTS[:3]) == {("1", 1): walk, ("1", 2): walk, ("1", 3): late}
    by_track = {int(t): [round(float(z), 3) for z in g.sort_values("timepoint")["z_index"]] for t, g in links.groupby("track_id")}
    assert by_track == {1: [Z_LOW] * 3, 2: [Z_HIGH] * 3, 3: [Z_LATE] * 2}
    # the segmenter's label of each cell differs from frame to frame (the late cylinder takes label 1 at T2), and the links follow it
    ids = {int(t): [int(i) for i in g.sort_values("timepoint")["nucleus_id"]] for t, g in links.groupby("track_id")}
    assert ids == {1: [1, 2, 2], 2: [2, 3, 3], 3: [1, 1]}
    assert sorted(links["track_n_cells"]) == [2, 2, 3, 3, 3, 3, 3, 3]


def test_the_volume_segmentation_labels_no_plane_that_holds_no_cylinder(runs):
    """At T2 the two cylinders of planes 0-1 have 145 and 137 voxels there and none on the empty plane 2 (a plane with no signal
    is not labelled); the one of planes 3-4 has 137 and 145."""
    import io
    import zipfile

    import tifffile

    run = runs("volume")
    with zipfile.ZipFile(run.out / f"{e2e.WELL}_out.zip") as archive:
        labels = tifffile.imread(io.BytesIO(archive.read(f"exp_DAPI_{e2e.WELL}_1_T2_labels.tif")))
    assert {int(i): [int((labels[p] == i).sum()) for p in range(5)] for i in np.unique(labels) if i} == {
        1: [145, 137, 0, 0, 0], 2: [145, 137, 0, 0, 0], 3: [0, 0, 0, 137, 145]}


def test_a_typed_pixel_size_reaches_the_tracking_record(runs):
    run = runs("volume_typed")
    assert run.record["parameters"]["um_per_plane_index"] == 1.0     # the typed Z step does reach it
    assert run.record["parameters"]["um_per_px"] == 0.5


def test_a_typed_pixel_size_wins_over_the_record_in_the_run_and_in_the_tracking_record_alike(runs):
    """The Analyze field's tooltip: "Blank uses the one the acquisition record holds", so a typed 0.75 beats the recorded 0.5.
    The run's own measurements and the tracking step must use the same size, never one each."""
    run = runs("volume_conflict")
    assert run.info["z"]["pixel_size_um"] == 0.75                     # what the run measured with
    assert run.record["parameters"]["um_per_px"] == 0.75              # what the tracking step scaled with
    assert run.record["parameters"]["um_per_plane_index"] == 1.0


def test_the_page_the_run_and_the_tracks_use_the_typed_pixel_size_in_a_volume_run_with_no_record(runs):
    """The size typed, no acquisition record at all: the Tracking page shows micrometres at 0.5 and 3-D distances."""
    units = runs("volume_typed").review_cells().units
    assert units.length == "µm" and units.um_per_px == 0.5 and units.distances_3d
    assert runs("volume_typed").record["parameters"]["um_per_px"] == 0.5


def test_the_page_the_run_and_the_tracks_use_one_pixel_size_in_a_2d_run_where_the_typed_size_beats_the_record(runs):
    run = runs("2d_conflict")
    assert run.info["classical_seeding"]["pixel_size_um"] == 0.75         # what the run segmented with
    assert run.record["parameters"]["um_per_px"] == 0.75                  # what the tracking step scaled with
    units = run.review_cells().units
    assert units.length == "µm" and units.um_per_px == 0.75               # what the page shows (the record says 0.5)


def test_review_reads_each_volume_cell_with_its_own_depth(runs):
    run = runs("volume")
    data = run.review_cells()
    cells = data.cells
    assert len(cells) == 8 and "z_index" in cells.columns
    assert {int(t): sorted(set(round(float(z), 3) for z in g["z_index"])) for t, g in cells.groupby("track_id")} == {
        1: [Z_LOW], 2: [Z_HIGH], 3: [Z_LATE]}
    tracks = run.review_tracks()
    assert track_store.is_volume_record(tracks.record) and track_store.record_z_scale(tracks.record) == 1.0
