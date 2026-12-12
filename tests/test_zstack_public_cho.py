"""The public Fluo-N3DH-CHO stacks as an All-Well dataset, run end to end at each 2-D Z handling (public-data lane, tracker row E2).

``Fluo-N3DH-CHO/01`` and ``/02`` become the two fields of one well ``A01`` of a plate (three timepoints in the short
form every test uses, 92 in the full form the ``slow`` cases use) by two routes, the two shapes the world has:

* ``multipage``: each ``t###.tif`` is already a five-page stack, so Zip Loose Folder keeps the file as it is;
* ``per_plane``: each page is written as its own file (``..._z1.tif`` to ``..._z5.tif``) and Zip Loose Folder stacks them.

Each is then run through the real ``process_microscopy.py`` in a subprocess (the decode path a user's run takes) once
per 2-D handling. **Every oracle is built here from the source pixels with numpy/scipy and never through
``pipeline.zstack``'s reducer**: a plate of 2-D members holding ``stack.max(axis=0)``, page 2, the float64 mean cast
to float32, or the plane this file scores sharpest, run with no Z flag. The runs' decompressed per-well CSV text and
their ``_labels`` members must be equal to it. (The CSV is compared as text because a gzip header carries a time.)

The sharpness score the *best-focus* oracle uses is the one ``pipeline.zstack.best_focus_index`` documents (variance of
the Laplacian of Gaussian at sigma 3 px over the plane's variance, section 8a Q70), written out again here, not called.
Q50 of section 8a, which the tracker's row first named, is superseded by it (it picks plane 4 on five of these six
frames); on the six short-form fields every plane picked is plane 0, so the short form alone cannot tell *best focus*
from "page 0" or "once per well" -- the full form (planes 0, 3, 4, 2 and 6 chosen across 184 frames) does, and the
``max`` / ``mean`` / ``plane`` oracles reject a reducer that takes page 0 under every handling.
"""
from __future__ import annotations

import gzip
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile
from scipy import ndimage

from datasets.import_loose import apply as il_apply
from datasets.import_loose import import_loose_compute as ilc
from pipeline import zstack
from pipeline.field_quality_record import FOCUS_PLANE_KEY
from tests._public_data import extract, require
from tests._repo_scan import REPO_ROOT

SCHEMA_2D = "experiment:channel:well:fov:timepoint"
SCHEMA_Z = SCHEMA_2D + ":z"
DEPTH = 5
FIELDS = ("f0", "f1")             # sequences 01 and 02
SEQUENCE = {"f0": "01", "f1": "02"}
HANDLINGS = ("max", "mean", "best_focus", "plane")
PLANE = 2                          # --z_plane_index for the "plane" handling
FORMS = ("multipage", "per_plane")
SHORT, FULL = 3, 92


def _workdir(prefix: str) -> Path:
    """A fresh directory under this worker's scratch root (never a numbered pytest temp directory, CLAUDE.md section 2)."""
    return Path(tempfile.mkdtemp(prefix=prefix + "-", dir=os.environ.get("ALLWELL_SCRATCH_DIR") or None))


def _name(field: str, t: int, suffix: str = "") -> str:
    return f"ctc_nuc_A01_{field}_t{t:03d}{suffix}.tif"


class _Plate:
    """The CHO frames of the first ``n_t`` timepoints of both sequences, and the runs made on them (cached)."""

    def __init__(self, n_t: int) -> None:
        self.n_t = n_t
        self.root = _workdir(f"cho-{n_t}")
        members = [f"Fluo-N3DH-CHO/{SEQUENCE[f]}/t{t:03d}.tif" for f in FIELDS for t in range(n_t)]
        paths = extract(require("cho"), members, self.root / "source")
        self.source_files: dict[tuple[str, int], Path] = {}
        self.stacks: dict[tuple[str, int], np.ndarray] = {}
        for (f, t), path in zip(((f, t) for f in FIELDS for t in range(n_t)), paths):
            self.source_files[(f, t)] = path
            self.stacks[(f, t)] = tifffile.imread(path)     # the oracle's input, read by tifffile directly
        self._plates: dict[str, Path] = {}
        self._runs: dict[tuple, Path] = {}

    # -- building plates -------------------------------------------------------------------------------------------

    def _convert(self, key: str, folder: Path, schema: str) -> Path:
        dest = self.root / f"plate-{key}"
        il_apply.convert_to_new_destination(folder, dest, filename_schema=schema, filename_sep="_")
        self._plates[key] = dest / "in"
        return dest / "in"

    def form(self, form: str) -> Path:
        """The ``in/`` folder of the dataset built by ``form`` (``multipage`` or ``per_plane``)."""
        if form in self._plates:
            return self._plates[form]
        folder = self.root / f"loose-{form}"
        folder.mkdir()
        if form == "multipage":
            for (f, t), path in self.source_files.items():
                (folder / _name(f, t)).write_bytes(path.read_bytes())
            return self._convert(form, folder, SCHEMA_2D)
        for (f, t), stack in self.stacks.items():
            for k, page in enumerate(stack, start=1):
                tifffile.imwrite(folder / _name(f, t, f"_z{k}"), page)
        return self._convert(form, folder, SCHEMA_Z)

    def oracle(self, key: str, images: dict[tuple[str, int], np.ndarray]) -> Path:
        """A plate of 2-D members, one image per field and timepoint, built from ``images``."""
        if key in self._plates:
            return self._plates[key]
        folder = self.root / f"loose-{key}"
        folder.mkdir()
        for (f, t), image in images.items():
            tifffile.imwrite(folder / _name(f, t), image)
        return self._convert(key, folder, SCHEMA_2D)

    # -- running ---------------------------------------------------------------------------------------------------

    def run(self, plate_in: Path, *z_args: str) -> Path:
        """``process_microscopy.py`` on ``plate_in`` with ``z_args``, as a subprocess; the output directory."""
        key = (str(plate_in), z_args)
        if key not in self._runs:
            out = self.root / f"out-{len(self._runs)}"
            argv = [sys.executable, str(REPO_ROOT / "process_microscopy.py"), "--input_dir", str(plate_in),
                    "--output_dir", str(out), "--segmentation_method", "classical_threshold",
                    "--nuclear_token", "nuc", "--fluor_tokens", "nuc", "--filename_schema", SCHEMA_2D,
                    "--workers", "1", "--no_run_check", *z_args]
            done = subprocess.run(argv, cwd=REPO_ROOT, capture_output=True, text=True, timeout=1800)
            assert done.returncode == 0, f"{' '.join(argv)} exited {done.returncode}:\n{done.stdout[-1500:]}\n{done.stderr[-1500:]}"
            self._runs[key] = out
        return self._runs[key]

    def handling_run(self, form: str, handling: str) -> Path:
        args = ["--z_handling", handling]
        if handling == "plane":
            args += ["--z_plane_index", str(PLANE)]
        return self.run(self.form(form), *args)

    # -- the oracle images -----------------------------------------------------------------------------------------

    def projected(self, handling: str) -> dict[tuple[str, int], np.ndarray]:
        """The 2-D image each handling should leave of each stack, from plain numpy (not ``pipeline.zstack``)."""
        if handling == "max":
            return {k: s.max(axis=0) for k, s in self.stacks.items()}
        if handling == "plane":
            return {k: s[PLANE] for k, s in self.stacks.items()}
        if handling == "mean":
            return {k: (s.astype(np.float64).sum(axis=0) / s.shape[0]).astype(np.float32) for k, s in self.stacks.items()}
        raise AssertionError(handling)

    def sharpest(self) -> dict[tuple[str, int], int]:
        """The plane (0-based) with the highest sharpness score, per field and timepoint."""
        return {k: _sharpest_plane(s) for k, s in self.stacks.items()}


def _sharpest_plane(stack: np.ndarray) -> int:
    """argmax over planes of var(LoG, sigma 3) / var(plane), in float64 (section 8a Q70)."""
    scores = []
    for plane in stack.astype(np.float64):
        variance = plane.var()
        scores.append(ndimage.gaussian_laplace(plane, sigma=3.0).var() / variance if variance > 0 else 0.0)
    return int(np.argmax(scores))


_PLATES: dict[int, _Plate] = {}


def _plate(n_t: int) -> _Plate:
    if n_t not in _PLATES:
        _PLATES[n_t] = _Plate(n_t)
    return _PLATES[n_t]


@pytest.fixture(scope="module")
def short() -> _Plate:
    return _plate(SHORT)


# -- reading a run ------------------------------------------------------------------------------------------------


def _csv_text(out: Path) -> str:
    with gzip.open(out / "measurements_A01.csv.gz", "rt") as handle:
        return handle.read()


def _labels(out: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(out / "A01_out.zip") as z:
        return {n: z.read(n) for n in sorted(z.namelist()) if n.endswith("_labels.tif")}


def _first_difference(got: str, want: str) -> str | None:
    """Where two CSV texts first differ, as a sentence; ``None`` when they are equal."""
    if got == want:
        return None
    got_lines, want_lines = got.splitlines(), want.splitlines()
    for number, (a, b) in enumerate(zip(got_lines, want_lines), start=1):
        if a != b:
            return f"line {number} differs:\n  run:    {a}\n  oracle: {b}"
    return f"one is a prefix of the other: {len(got_lines)} lines against {len(want_lines)}"


def _assert_same_measurement(run: Path, oracle: Path, what: str) -> None:
    difference = _first_difference(_csv_text(run), _csv_text(oracle))
    assert difference is None, f"{what}: the run's per-well CSV is not the oracle's; first {difference}"
    got, want = _labels(run), _labels(oracle)
    assert sorted(got) == sorted(want) and got, f"{what}: the label members are {sorted(got)} against {sorted(want)}"
    assert [n for n in got if got[n] != want[n]] == [], f"{what}: these label masks differ from the oracle's"


def _info(out: Path) -> dict:
    import json

    return json.loads((out / "pipeline_info.json").read_text())


def _recorded_focus_planes(out: Path) -> dict[tuple[str, int], int]:
    fields = _info(out)["field_quality"]["wells"]["A01"]["fields"]
    return {(f["fov"], int(f["timepoint"].lstrip("t"))): f[FOCUS_PLANE_KEY] for f in fields}


# -- the dataset ---------------------------------------------------------------------------------------------------


def test_multipage_files_become_a_stack_dataset(short):
    short.form("multipage")
    folder = short.root / "loose-multipage"
    preview = ilc.scan_folder(folder, filename_schema=SCHEMA_2D, filename_sep="_", probe_pages=True)
    assert preview.summary().endswith("Multi-page TIFs: 5 planes each"), preview.summary()
    with zipfile.ZipFile(short.form("multipage").parent / "in" / "A01.zip") as z:
        members = sorted(z.namelist())
        assert members == sorted(_name(f, t) for f in FIELDS for t in range(SHORT))
        # Zip Loose writes a single-file group as it is: no re-encode, so each member is the source file's bytes.
        for (f, t), path in short.source_files.items():
            assert z.read(_name(f, t)) == path.read_bytes(), (f, t)


def test_per_plane_files_are_stacked_in_plane_order(short):
    archive = short.form("per_plane") / "A01.zip"
    with zipfile.ZipFile(archive) as z:
        assert sorted(z.namelist()) == sorted(_name(f, t) for f in FIELDS for t in range(SHORT))
        for (f, t), stack in short.stacks.items():
            member = z.read(_name(f, t))
            assert zstack.page_count(member) == DEPTH, (f, t)
            for k in range(DEPTH):
                assert np.array_equal(zstack.read_plane(member, k), stack[k]), f"{f} t{t}: page {k} is not source page {k}"
    # Plane order is real: the five planes of a field differ, so a stack in the wrong order fails above.
    assert len({short.stacks[("f0", 0)][k].tobytes() for k in range(DEPTH)}) == DEPTH


# -- what each handling measures -------------------------------------------------------------------------------------


@pytest.mark.parametrize("form", FORMS)
def test_max_run_equals_a_pre_projected_plate(short, form):
    oracle = short.run(short.oracle("max", short.projected("max")))
    _assert_same_measurement(short.handling_run(form, "max"), oracle, f"--z_handling max on the {form} dataset")
    # The fixture can tell a right answer from a wrong one: page 0 (what a run with no handling reads) is not the max.
    page0 = short.run(short.oracle("page0", {k: s[0] for k, s in short.stacks.items()}))
    assert _first_difference(_csv_text(page0), _csv_text(oracle)) is not None


@pytest.mark.parametrize("form", FORMS)
def test_plane_run_equals_a_plate_of_that_plane(short, form):
    oracle = short.run(short.oracle("plane", short.projected("plane")))
    _assert_same_measurement(short.handling_run(form, "plane"), oracle, f"--z_plane_index {PLANE} on the {form} dataset")
    assert _first_difference(_csv_text(oracle), _csv_text(short.run(short.oracle("max", short.projected("max"))))) is not None


@pytest.mark.parametrize("form", FORMS)
def test_mean_run_equals_a_pre_averaged_plate(short, form):
    oracle = short.run(short.oracle("mean", short.projected("mean")))
    _assert_same_measurement(short.handling_run(form, "mean"), oracle, f"--z_handling mean on the {form} dataset")
    assert _first_difference(_csv_text(oracle), _csv_text(short.run(short.oracle("max", short.projected("max"))))) is not None


def _check_best_focus(plate: _Plate, form: str) -> dict[tuple[str, int], int]:
    out = plate.handling_run(form, "best_focus")
    chosen = plate.sharpest()
    recorded = _recorded_focus_planes(out)
    assert recorded == chosen, (
        "the plane recorded per field and timepoint is not the one this file scores sharpest: "
        f"{ {k: (recorded.get(k), chosen[k]) for k in chosen if recorded.get(k) != chosen[k]} } as (recorded, oracle)")
    images = {k: plate.stacks[k][p] for k, p in chosen.items()}
    oracle = plate.run(plate.oracle("best_focus", images))
    _assert_same_measurement(out, oracle, f"--z_handling best_focus on the {form} dataset")
    return chosen


@pytest.mark.parametrize("form", FORMS)
def test_best_focus_picks_the_sharpest_plane_per_field(short, form):
    chosen = _check_best_focus(short, form)
    # Stated, not hidden: all six short-form fields pick plane 0, so this fixture alone cannot reject a best focus
    # chosen once per well, nor one that reads page 0; the full form's test below can, and max/mean/plane do for page 0.
    assert set(chosen.values()) == {0}


@pytest.mark.parametrize("handling", HANDLINGS)
@pytest.mark.parametrize("form", FORMS)
def test_each_run_records_what_it_did(short, form, handling):
    out = short.handling_run(form, handling)
    z = _info(out)["z"]
    assert z["handling"] == handling
    assert z["planes_total"] == DEPTH
    # A run at one plane keeps that plane alone; every other handling considers all five.
    assert z["plane_indices"] == ([PLANE] if handling == "plane" else list(range(DEPTH)))
    assert z["plane_index"] == (PLANE if handling == "plane" else None)
    assert z["fallbacks"] == []
    assert z["page0_wells"] == []
    assert not (out / "errors").exists()
    rows = [line.split(",") for line in _csv_text(out).splitlines()]
    header = rows[0]
    seen = {(r[header.index("fov")], r[header.index("timepoint")]) for r in rows[1:]}
    assert seen == {(f, f"t{t:03d}") for f in FIELDS for t in range(SHORT)}


# -- the full sequence (92 timepoints), by hand: scripts/test.sh tests/test_zstack_public_cho.py -m "" ---------------------


@pytest.mark.slow
@pytest.mark.timeout(3600)
@pytest.mark.parametrize("handling", ["max", "best_focus"])
def test_full_sequence(handling):
    plate = _plate(FULL)
    out = plate.handling_run("multipage", handling)
    z = _info(out)["z"]
    assert (z["handling"], z["planes_total"], z["plane_indices"], z["fallbacks"], z["page0_wells"]) == (
        handling, DEPTH, list(range(DEPTH)), [], [])
    assert not (out / "errors").exists()
    if handling == "max":
        _assert_same_measurement(out, plate.run(plate.oracle("max", plate.projected("max"))), "the full sequence at max")
        return
    chosen = _check_best_focus(plate, "multipage")
    # Here the fixture can reject a best focus chosen once per well, and one that reads page 0: the planes differ.
    assert len(set(chosen.values())) > 1, sorted(set(chosen.values()))
