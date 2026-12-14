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
UNEVEN = (0, 1, 2, 5, 9)  # an uneven cut: a box over three positions has a fractional mean index (a centre rule is wrong)

#: ``build_tracked_dataset(dest)`` and ``build_tracked_dataset(dest, with_images=True, pixel_size_um=0.5)`` as they were
#: written before the volume variant existed. One SHA-256 per thing the **fixture itself** owns, so a failure names the
#: file that moved: each archive (its members' names, and each member decoded: shape, dtype and pixel bytes, since the
#: archive's own header carries the clock), each ``measurements_<well>.csv``, ``pipeline_info.json``, and ``ds.expected``.
#: Files written through ``pipeline.track_tables`` and ``util.acquisition_record`` are left out: a change in those
#: modules is theirs to pin, and the fixture's output is not what moved.
DEFAULT_DIGESTS = {
    "out/A01_out.zip": "6b63db563730c753ceb13fb7d016c9f4654e67219abcd463b88c0598fd49f047",
    "out/A02_out.zip": "8032dfc110f14d1464c4df498720e31751ea3e1f4e5d06f9872ca63fa8a128ea",
    "out/B01_out.zip": "8fc8f22c77a56061363d5017a79c1ab82bfd8467ccd319c0663f8becb7382451",
    "out/measurements_A01.csv": "2fe432019866eac48e2fbbef4b1337fc22e79ec9008611b9d2ae72242fe6ab53",
    "out/measurements_A02.csv": "7ee71c9341af856f93cb8bc2436b7da533139df20675c0024148446e38386a4f",
    "out/measurements_B01.csv": "5174a683e058246c0ba6f016da402b7e5fa12ea1a2b9ab2476328dcdd839e1cd",
    "out/pipeline_info.json": "012085652cc799a55c25177750461bd9bb2569274796ee5b07dd974f3830327a",
    "expected": "986f2def8e87be2b2e11a74d18d6c4da5b1543d3f4f94c9a85c6174cea872ab3",
}
IMAGES_DIGESTS = {
    "in/A01.zip": "2976224ca3746d767fb70d1f8835a0fae12c000824eb285a7ec4775d2555e118",
    "in/A02.zip": "c9d9ec5a21e88f4cb63b957e4e246f2b27140551b2774047f707bc1536e34e67",
    "in/B01.zip": "fae1b898479ff68d1ff9b006488b45e35157e5e167b98264041943feae731777",
    "out/A01_out.zip": "9e9102c1e0159f4befad9c2f8411b441405e6c96c648215d3176d3a8be6b3971",
    "out/A02_out.zip": "5b488490abb89ba4f5300650a9c2f9578c2b9d90c3a82910fc11010bf237b8b8",
    "out/B01_out.zip": "bca08e9b025fcd7a9973055d4da4636ee20dbf4aa140e5d8d885248d09a1d46f",
    "out/measurements_A01.csv": "2fe432019866eac48e2fbbef4b1337fc22e79ec9008611b9d2ae72242fe6ab53",
    "out/measurements_A02.csv": "7ee71c9341af856f93cb8bc2436b7da533139df20675c0024148446e38386a4f",
    "out/measurements_B01.csv": "5174a683e058246c0ba6f016da402b7e5fa12ea1a2b9ab2476328dcdd839e1cd",
    "out/pipeline_info.json": "012085652cc799a55c25177750461bd9bb2569274796ee5b07dd974f3830327a",
    "expected": "986f2def8e87be2b2e11a74d18d6c4da5b1543d3f4f94c9a85c6174cea872ab3",
}


def _sha(*parts: bytes) -> str:
    h = hashlib.sha256()
    for part in parts:
        h.update(part)
    return h.hexdigest()


def _digests(ds) -> dict[str, str]:
    """``{path: SHA-256}`` of what the fixture owns (see the comment above the recorded digests)."""
    root, found = ds.root, {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                parts = []
                for name in sorted(archive.namelist()):
                    array = tifffile.imread(io.BytesIO(archive.read(name)))
                    parts += [name.encode(), repr(array.shape).encode(), str(array.dtype).encode(), array.tobytes()]
            found[rel] = _sha(*parts)
        elif path.suffix == ".csv" or path.name == "pipeline_info.json":
            found[rel] = _sha(path.read_bytes())
    found["expected"] = _sha(repr(ds.expected).encode())
    return found


def _differences(found: dict[str, str], recorded: dict[str, str]) -> list[str]:
    return sorted(name for name in found.keys() | recorded.keys() if found.get(name) != recorded.get(name))


def _volume(tmp_path, **kwargs):
    settings = {"wells": ("A01", "B01"), "copies": {}, "with_images": True, "pixel_size_um": PIXEL_UM,
                "depth": 5, "z_step_um": Z_STEP_UM, "plane_indices": CUT}
    settings.update(kwargs)
    return fixture.build_tracked_dataset(tmp_path / "ds", **settings)


@pytest.fixture(scope="module")
def cut_volume(tmp_path_factory):
    return _volume(tmp_path_factory.mktemp("k11_cut"))


@pytest.fixture(scope="module", params=[CUT, UNEVEN], ids=["even_cut", "uneven_cut"])
def any_cut(request, tmp_path_factory):
    return _volume(tmp_path_factory.mktemp("k11_any"), plane_indices=request.param), request.param


@pytest.fixture(scope="module")
def uneven_volume(tmp_path_factory):
    return _volume(tmp_path_factory.mktemp("k11_uneven"), plane_indices=UNEVEN)


def _label_stack(ds, well, fov, timepoint):
    with zipfile.ZipFile(ds.out_dir / f"{well}_out.zip") as archive:
        data = archive.read(f"exp_DAPI_{well}_{fov}_{timepoint}_labels.tif")
    return tifffile.imread(io.BytesIO(data)), read_plane_indices(io.BytesIO(data))


# --- the 2-D dataset did not move ------------------------------------------------------------------------------


def test_the_default_dataset_is_byte_identical_to_before_the_variant(tmp_path):
    plain = fixture.build_tracked_dataset(tmp_path / "plain")
    images = fixture.build_tracked_dataset(tmp_path / "images", with_images=True, pixel_size_um=0.5)
    assert _differences(_digests(plain), DEFAULT_DIGESTS) == [], "the default dataset's files that differ from before the variant"
    assert _differences(_digests(images), IMAGES_DIGESTS) == [], "the images dataset's files that differ from before the variant"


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


def test_a_cell_on_an_uneven_cut_is_at_the_mean_of_its_voxels_indices_not_at_its_centre_positions(uneven_volume):
    """Cut (0, 1, 2, 5, 9). Nucleus 8 of field 002 is boxed over positions 2, 3 and 4 (indices 2, 5 and 9) at every
    timepoint: (2 + 5 + 9) / 3 = 16 / 3 = 5.333..., where reading the centre position's own index would say 5. The
    track's Planes words round that half up to index 5, plane number 6."""
    volume = uneven_volume.expected["A01"]["volume"]
    assert volume["plane_indices"] == UNEVEN
    assert volume["cells"][("002", 5, 8)]["z_index"] == pytest.approx(5.333, abs=1e-3)
    (track_id,) = uneven_volume.expected["A01"]["track_ids"]["002"][8]
    assert volume["tracks"][track_id]["planes"] == "6"
    assert volume["tracks"][track_id]["z_index_range"] == (pytest.approx(16 / 3), pytest.approx(16 / 3))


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


def test_every_expected_z_index_is_the_mean_of_the_voxels_the_fixture_wrote(any_cut):
    """Measured with numpy over the written label stacks, by the rule 'mean stack position of the cell's voxels, read
    through the plane indices the stack records'."""
    cut_volume, cut = any_cut
    checked = 0
    for well in ("A01", "B01"):
        for (fov, i, nucleus), answer in cut_volume.expected[well]["volume"]["cells"].items():
            stack, planes = _label_stack(cut_volume, well, fov, cut_volume.timepoints[i])
            assert stack.shape == (5, fixture.BLOCK, fixture.BLOCK) and planes == list(cut)
            positions = np.argwhere(stack == nucleus)[:, 0]
            assert len(positions) == 25 * 3
            assert float(np.mean([cut[p] for p in positions])) == pytest.approx(answer["z_index"]), (well, fov, i, nucleus)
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


def test_the_real_reader_reads_the_fixture_as_the_fixture_says(any_cut):
    cut_volume, cut = any_cut
    in_zip, out_zip = cut_volume.in_dir / "A01.zip", cut_volume.out_dir / "A01_out.zip"
    frames = trk.list_well_frames(in_zip, out_zip, schema=fixture.SCHEMA, sep=fixture.SEPARATOR,
                                  nuclear_token=fixture.NUCLEAR_TOKEN)
    stacks = trk.read_field_stacks(in_zip, out_zip, frames, "001", z_spec=ZSpec("volume"))
    assert stacks.is_volume and stacks.labels.shape == (12, 5, 64, 64) and stacks.z_plane_indices == cut
    centroids = trk.cell_centroids(stacks.labels, stacks.z_plane_indices)
    cells = cut_volume.expected["A01"]["volume"]["cells"]
    for row in centroids.itertuples():
        assert row.z == pytest.approx(cells[("001", int(row.t), int(row.nucleus_id))]["z_index"])


# --- independence ----------------------------------------------------------------------------------------------


#: The functions that compute ``expected`` and the geometry it is checked against.
ANSWERS = {"_expected_for", "_volume_answers", "_segments", "_paint_volume", "_zpos", "_planes_text",
           "_left_the_field", "_cells_of_field"}
#: The one thing from ``pipeline`` an answer function may name: the edge margin the rule of decision 5 is written against.
EXEMPT = "EDGE_MARGIN_PX"


def _pipeline_names(tree: ast.Module) -> set[str]:
    """Every name the module binds at its top level to ``pipeline`` or something in it, under whatever alias."""
    bound: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            bound |= {(a.asname or a.name.split(".")[0]) for a in node.names if a.name.split(".")[0] == "pipeline"}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").split(".")[0] == "pipeline":
            bound |= {a.asname or a.name for a in node.names}
    return bound


def _independence_violations(tree: ast.Module) -> list[str]:
    """What the answer functions of *tree* reach in ``pipeline``: any import inside one, and any use of a name the module
    bound to ``pipeline`` (``tt.x``, an aliased module, a from-imported function), save ``EDGE_MARGIN_PX``."""
    bound = _pipeline_names(tree)
    found, problems = set(), []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.FunctionDef) and node.name in ANSWERS):
            continue
        found.add(node.name)
        exempt = {id(n.value) for n in ast.walk(node)
                  if isinstance(n, ast.Attribute) and n.attr == EXEMPT and isinstance(n.value, ast.Name)}
        for inner in ast.walk(node):
            if isinstance(inner, (ast.Import, ast.ImportFrom)):
                problems.append(f"{node.name} imports at line {inner.lineno}")
            elif isinstance(inner, ast.Name) and inner.id in bound and id(inner) not in exempt and inner.id != EXEMPT:
                problems.append(f"{node.name} uses {inner.id} (bound to pipeline) at line {inner.lineno}")
    missing = ANSWERS - found
    return problems + [f"answer function {name} not found" for name in sorted(missing)]


def test_the_answers_are_computed_without_the_modules_they_check():
    """``expected`` is two implementations' comparison only if the fixture never asks ``pipeline`` for it."""
    assert _independence_violations(_repo_scan.parse_source(Path(fixture.__file__))) == []


def _synthetic(call: str, header: str = "from pipeline import track_tables as tt\n") -> ast.Module:
    names = "".join(f"def {name}():\n    pass\n" for name in sorted(ANSWERS - {"_zpos"}))
    return ast.parse(f"{header}{names}def _zpos():\n    return {call}\n")


@pytest.mark.parametrize("header, call", [
    ("from pipeline import track_tables as tt\n", "tt.number_tracks()"),                       # the plain attribute
    ("from pipeline import track_tables as answers_from\n", "answers_from.number_tracks()"),    # under another name
    ("from pipeline.track_tables import number_tracks\n", "number_tracks()"),                    # from-imported function
    ("import pipeline.track_tables as ttt\n", "ttt.number_tracks()"),
])
def test_the_independence_guard_catches_what_it_exists_to_catch(header, call):
    problems = _independence_violations(_synthetic(call, header))
    assert len(problems) == 1 and "_zpos uses" in problems[0] and "bound to pipeline" in problems[0], problems


def test_the_independence_guard_catches_an_import_inside_an_answer_function_and_clears_the_exempt_constant():
    tree = _synthetic("1", "")
    inner = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_zpos")
    inner.body.insert(0, ast.parse("from pipeline import track_tables").body[0])
    assert any("_zpos imports" in p for p in _independence_violations(ast.fix_missing_locations(tree)))
    assert _independence_violations(_synthetic("tt.EDGE_MARGIN_PX")) == []
