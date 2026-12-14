"""The tracked dataset's volume variant has the answers it claims (row K11), and its 2-D output did not move.

``tests/fixtures/tracked_dataset.build_tracked_dataset(depth=...)`` writes stacks and derives ``expected["volume"]``
by arithmetic of its own, never through ``pipeline.track_tables``. Every other volume-tracking test takes those answers as
given, so this file is where they are checked against what was written: a hand-worked table for two cells, the voxels
of the stacks the fixture wrote (measured here with numpy, not with the pipeline), and the real reader of K1.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import math
import zipfile
from pathlib import Path

import numpy as np
import pytest

tifffile = pytest.importorskip("tifffile")

from pipeline import tracking as trk  # noqa: E402
from pipeline.zstack import ZSpec, read_plane_indices  # noqa: E402
from tests import _repo_scan  # noqa: E402
from tests.fixtures import tracked_dataset as fixture  # noqa: E402
from util.acquisition_record import dataset_z, read_record_file  # noqa: E402

PIXEL_UM = 0.75
Z_STEP_UM = 1.0
CUT = (1, 3, 5, 7, 9)  # the acquisition index of each of the five stack positions: planes 2, 4, 6, 8, 10

#: ``build_tracked_dataset(dest)`` and ``build_tracked_dataset(dest, with_images=True, pixel_size_um=0.5)`` as they were
#: written before the volume variant existed: SHA-256 of every file's path and bytes (a zip's members by name and bytes,
#: since the archive's own header carries the clock), recorded at the commit that added the variant.
DEFAULT_DIGEST = "23cd825c289bddf6236e7bc4c9ff8ac60b7bb0bd87ce57f59cc74daeb309b237"
IMAGES_DIGEST = "d3799332f0ce56c47912aa3782e8e1b8d782c907a90760cda24f8355e938ef08"


def _digest(root: Path) -> str:
    h = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        h.update(path.relative_to(root).as_posix().encode())
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                for name in sorted(archive.namelist()):
                    h.update(name.encode())
                    h.update(archive.read(name))
        else:
            h.update(path.read_bytes())
    return h.hexdigest()


def _volume(tmp_path, **kwargs):
    settings = {"wells": ("A01", "B01"), "copies": {}, "with_images": True, "pixel_size_um": PIXEL_UM,
                "depth": 5, "z_step_um": Z_STEP_UM, "plane_indices": CUT}
    settings.update(kwargs)
    return fixture.build_tracked_dataset(tmp_path / "ds", **settings)


@pytest.fixture(scope="module")
def cut_volume(tmp_path_factory):
    return _volume(tmp_path_factory.mktemp("k11_cut"))


def _label_stack(ds, well, fov, timepoint):
    with zipfile.ZipFile(ds.out_dir / f"{well}_out.zip") as archive:
        data = archive.read(f"exp_DAPI_{well}_{fov}_{timepoint}_labels.tif")
    return tifffile.imread(io.BytesIO(data)), read_plane_indices(io.BytesIO(data))


# --- the 2-D dataset did not move ------------------------------------------------------------------------------


def test_the_default_dataset_is_byte_identical_to_before_the_variant(tmp_path):
    fixture.build_tracked_dataset(tmp_path / "plain")
    fixture.build_tracked_dataset(tmp_path / "images", with_images=True, pixel_size_um=0.5)
    assert _digest(tmp_path / "plain") == DEFAULT_DIGEST
    assert _digest(tmp_path / "images") == IMAGES_DIGEST


def test_a_2d_dataset_has_no_volume_answers_and_refuses_z_settings_without_a_depth(tmp_path):
    ds = fixture.build_tracked_dataset(tmp_path / "ds", wells=("A01",), copies={})
    assert "volume" not in ds.expected["A01"]
    for kwargs in ({"z_step_um": 1.0}, {"plane_indices": (0, 1, 2, 3, 4)}):
        with pytest.raises(ValueError, match="give depth= with them"):
            fixture.build_tracked_dataset(tmp_path / "bad", **kwargs)


@pytest.mark.parametrize("kwargs, message", [
    ({"depth": 4}, "at least 5"),
    ({"depth": 5, "plane_indices": (0, 1, 2)}, "5 ascending non-negative indices"),
    ({"depth": 5, "plane_indices": (0, 2, 1, 3, 4)}, "ascending"),
    ({"depth": 5, "z_step_um": 0}, "must be positive"),
])
def test_a_volume_the_script_does_not_fit_is_refused(tmp_path, kwargs, message):
    with pytest.raises(ValueError, match=message):
        fixture.build_tracked_dataset(tmp_path / "bad", **kwargs)


# --- the answers, worked by hand for two cells ----------------------------------------------------------------


def test_expected_agrees_with_a_hand_written_table_for_two_cells(cut_volume):
    """Nucleus 1 of field 001 (track 1) moves 2 columns a frame and sinks one stack position at index 4 and at 8;
    nucleus 7 (track 3) moves 7 rows a frame and rises one position at index 3. Pixel 0.75 µm, 1 µm per acquired plane,
    so a column step is 1.5 µm, a position step on this cut (two acquired planes) is 2.0 µm and both together are 2.5."""
    volume = cut_volume.expected["A01"]["volume"]
    assert cut_volume.expected["A01"]["track_ids"]["001"][1] == (1,)
    assert cut_volume.expected["A01"]["track_ids"]["001"][7] == (3,)
    assert (volume["depth"], volume["plane_indices"], volume["um_per_px"], volume["um_per_plane_index"]) == (
        5, CUT, PIXEL_UM, Z_STEP_UM)
    assert volume["distances_3d"] is True

    one = {i: volume["cells"][("001", i, 1)] for i in range(12)}
    assert [one[i]["z_index"] for i in range(12)] == [3] * 4 + [5] * 4 + [7] * 4   # positions 1, 2, 3 on the cut
    assert one[0]["step_um"] is None
    assert [one[i]["step_um"] for i in range(1, 12)] == [
        pytest.approx(v) for v in (1.5, 1.5, 1.5, 2.5, 1.5, 1.5, 1.5, 2.5, 1.5, 1.5, 1.5)]
    track = volume["tracks"][1]
    assert track["planes"] == "4 to 8" and track["z_index_range"] == (3, 7)
    assert track["path_um"] == pytest.approx(9 * 1.5 + 2 * 2.5)
    assert track["net_um"] == pytest.approx(math.hypot(22 * PIXEL_UM, 4 * Z_STEP_UM))

    seven = {i: volume["cells"][("001", i, 7)] for i in range(6)}
    assert [seven[i]["z_index"] for i in range(6)] == [7, 7, 7, 5, 5, 5]
    assert [seven[i]["step_um"] for i in range(1, 6)] == [
        pytest.approx(v) for v in (5.25, 5.25, math.hypot(5.25, 2.0), 5.25, 5.25)]
    track = volume["tracks"][3]
    assert track["planes"] == "6 to 8" and track["z_index_range"] == (5, 7)
    assert track["path_um"] == pytest.approx(4 * 5.25 + math.hypot(5.25, 2.0))
    assert track["net_um"] == pytest.approx(math.hypot(35 * PIXEL_UM, 2.0))


def test_a_daughters_first_step_runs_from_its_mother_and_belongs_to_no_path(cut_volume):
    """Nucleus 3 is born from nucleus 2 at index 4: from (24, 12) at position 2 to (20, 12) at position 1."""
    volume = cut_volume.expected["A01"]["volume"]
    born = volume["cells"][("001", 4, 3)]
    assert born["z_index"] == 3
    assert born["step_um"] == pytest.approx(math.hypot(4 * PIXEL_UM, 2.0))
    track = volume["tracks"][cut_volume.expected["A01"]["track_ids"]["001"][3][0]]
    assert track["path_um"] == pytest.approx(0.0)           # it never moves again, and the birth step is not its own


def test_without_a_z_step_the_distances_stay_in_xy_and_without_a_pixel_size_there_are_none(tmp_path):
    xy = _volume(tmp_path / "xy", z_step_um=None).expected["A01"]["volume"]
    assert xy["distances_3d"] is False and xy["um_per_plane_index"] is None
    assert xy["cells"][("001", 4, 1)]["step_um"] == pytest.approx(1.5)         # the sink at index 4 costs nothing
    assert xy["tracks"][1]["path_um"] == pytest.approx(11 * 1.5)
    none = _volume(tmp_path / "none", pixel_size_um=None).expected["A01"]["volume"]
    assert none["cells"][("001", 4, 1)]["step_um"] is None and none["tracks"][1]["path_um"] is None
    assert none["tracks"][1]["planes"] == "4 to 8"                              # a plane needs no scale


# --- the answers, against what was written ------------------------------------------------------------------------


def test_every_expected_z_index_is_the_mean_of_the_voxels_the_fixture_wrote(cut_volume):
    """Measured with numpy over the written label stacks, by the rule 'mean stack position of the cell's voxels, read
    through the plane indices the stack records'."""
    checked = 0
    for well in ("A01", "B01"):
        for (fov, i, nucleus), answer in cut_volume.expected[well]["volume"]["cells"].items():
            stack, planes = _label_stack(cut_volume, well, fov, cut_volume.timepoints[i])
            assert stack.shape == (5, fixture.BLOCK, fixture.BLOCK) and planes == list(CUT)
            positions = np.argwhere(stack == nucleus)[:, 0]
            assert len(positions) == 25 * 3
            assert float(np.mean([CUT[p] for p in positions])) == answer["z_index"], (well, fov, i, nucleus)
            checked += 1
    assert checked > 100


def test_the_boxes_are_five_by_five_by_three_and_the_raw_planes_differ(cut_volume):
    stack, _ = _label_stack(cut_volume, "A01", "001", cut_volume.timepoints[4])
    z, y, x = np.nonzero(stack == 1)
    assert (z.min(), z.max()) == (1, 3) and (y.max() - y.min(), x.max() - x.min()) == (4, 4)
    with zipfile.ZipFile(cut_volume.in_dir / "A01.zip") as archive:
        raw = tifffile.imread(io.BytesIO(archive.read(f"exp_DAPI_A01_001_{cut_volume.timepoints[4]}.tif")))
    assert raw.shape == (5, 64, 64)
    assert raw[:, 8, 16].tolist() == [100 + 0, 1400 + 10, 1400 + 20, 1400 + 30, 100 + 40]   # the box spans 1 to 3


def test_the_acquisition_record_states_the_cut_and_its_effective_step(cut_volume):
    z = dataset_z(read_record_file(cut_volume.root / "in" / "acquisition.json"))
    assert (z["z_planes"], z["z_step_um"]) == (10, 2.0)          # acquired depth reaches index 9; two planes apart


def test_the_tracking_record_is_a_volume_runs(cut_volume):
    record = json.loads((cut_volume.out_dir / "tracks" / "A01_record.json").read_text())
    assert record["provenance"]["z"]["handling"] == "volume"
    assert {entry["z_planes"] for entry in record["fields"].values()} == {5}


def test_the_real_reader_reads_the_fixture_as_the_fixture_says(cut_volume):
    in_zip, out_zip = cut_volume.in_dir / "A01.zip", cut_volume.out_dir / "A01_out.zip"
    frames = trk.list_well_frames(in_zip, out_zip, schema=fixture.SCHEMA, sep=fixture.SEPARATOR,
                                  nuclear_token=fixture.NUCLEAR_TOKEN)
    stacks = trk.read_field_stacks(in_zip, out_zip, frames, "001", z_spec=ZSpec("volume"))
    assert stacks.is_volume and stacks.labels.shape == (12, 5, 64, 64) and stacks.z_plane_indices == CUT
    centroids = trk.cell_centroids(stacks.labels, stacks.z_plane_indices)
    cells = cut_volume.expected["A01"]["volume"]["cells"]
    for row in centroids.itertuples():
        assert row.z == cells[("001", int(row.t), int(row.nucleus_id))]["z_index"]


# --- independence ----------------------------------------------------------------------------------------------


def test_the_answers_are_computed_without_the_modules_they_check():
    """``expected`` is two implementations' comparison only if the fixture never asks ``pipeline.track_tables`` for it."""
    tree = _repo_scan.parse_source(Path(fixture.__file__))
    answers = {"_expected_for", "_volume_answers", "_segments", "_paint_volume", "_zpos", "_planes_text",
               "_left_the_field", "_cells_of_field"}
    used: set[str] = set()
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in answers:
            found.add(node.name)
            used |= {n.attr for n in ast.walk(node)
                     if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "tt"}
    assert found == answers
    assert used == {"EDGE_MARGIN_PX"}       # the one constant the rule of decision 5 is written against
