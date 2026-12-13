"""The public ``tubhiswt-4D`` OME-TIFF set through Convert OME-TIFF, planes kept and planes projected, then T4's oracle (public-data lane, tracker row E3).

``tubhiswt-4D`` is 86 files, ``tubhiswt_C{0,1}_TP{0..42}.ome.tif``, each a 10-plane 512 x 512 ``uint8`` page stack that the
OME-XML of every file ties together (``TiffData`` elements carrying ``FileName`` and ``UUID``).  Measured here, for the
row's first question (does the converter accept a multi-file OME dataset at all):

* The converter is handed **one** file, ``tubhiswt_C0_TP0.ome.tif``, and reads the whole set through it: ``tifffile``
  follows the companions, so it is **one image** ``CTZYX`` of 2 channels, 43 timepoints and 10 planes, with no companion
  missing.  Nothing asks for the other 85 files and nothing converts them as 85 datasets.
* It is a *single-image* file, so its ``T`` axis is the frame sequence.  Left at the page's defaults (``Frame order`` =
  ``single``) the 43 timepoints become 43 **fields** of one timepoint ``t0``; the page offers no suggestion for this
  file.  The test therefore converts it the way a user who knows the file does: one well, ``FOVs per well`` = 1 and
  ``Frame order`` = ``time_in_pos``, which gives one well, one field, 43 timepoints (``t0`` .. ``t42``).
* The OME names neither channel (``Channel`` has no ``Name``), so the converter's channels are ``c0`` and ``c1``.  The
  nuclear channel is therefore chosen by :func:`nuclear_channel`, which reads the names and, finding none, chooses by a
  measurement the test then asserts.  Neither the tracker's "tubulin and histone" nor any name is relied on.
* There is no ``PhysicalSizeZ`` (nor X or Y), so the record's Z step is ``None``.

The kept dataset is run with ``--z_handling max`` and the projected one with no Z flag, through T4's real run
(:func:`tests._zstack_oracle.run_plate`), and the decompressed per-well CSV and every ``_labels`` member must be equal.
That the comparison measures something is held three ways: the per-well CSV holds cells; the kept members are checked
against the source files' own pages one by one (so a dropped or reordered plane fails there too); and the kept plate
run with no Z flag (page 0) must measure something else.
"""
from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

from datasets.ome_import import apply
from datasets.ome_import.ome_import_compute import ConversionParams, plan_conversion, read_layout
from tests._public_data import extract, require, scratch_dir
from tests._zstack_oracle import csv_text, first_difference, label_members, run_plate
from util.acquisition_record import dataset_z, read_record

DEPTH = 10
SIZE = 512
FIRST_FILE = "tubhiswt_C0_TP0.ome.tif"
SHORT, FULL = (0, 1, 2), tuple(range(43))
FILES = [f"tubhiswt-4D/tubhiswt_C{c}_TP{t}.ome.tif" for c in (0, 1) for t in range(43)]
#: How the file is converted so that its ``T`` axis is time: one well, one field per well, time on the inside.
SETTINGS = dict(grid_rows=1, grid_cols=1, fovs_per_well=1, frame_order="time_in_pos", experiment="E")


def _members(archive: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(archive) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def _pages(data: bytes) -> np.ndarray:
    import io

    with tifffile.TiffFile(io.BytesIO(data)) as tf:
        return np.stack([page.asarray() for page in tf.pages])


class _Dataset:
    """The 86 files extracted once, the two conversions of the first *times* timepoints, and the runs made on them."""

    def __init__(self, times: tuple[int, ...]) -> None:
        self.times = times
        self.root = scratch_dir(f"tubhiswt-{len(times)}")
        paths = extract(require("tubhiswt"), FILES, self.root / "source")
        self.source = paths[0].parent
        self.first = self.source / FIRST_FILE
        self.params = {mode: ConversionParams(timepoint_subset=tuple(f"t{t}" for t in times), z_import=mode, **SETTINGS)
                       for mode in ("kept", "max_projection")}
        self._converted: dict[str, Path] = {}
        self._runs: dict[str, Path] = {}

    def page(self, channel: int, t: int) -> np.ndarray:
        """The ``(10, 512, 512)`` pages of one source file, read by ``tifffile`` alone (``is_ome=False``: that file's pages only)."""
        return tifffile.imread(self.source / f"tubhiswt_C{channel}_TP{t}.ome.tif", is_ome=False)

    def converted(self, mode: str) -> Path:
        """The dataset folder Convert OME-TIFF wrote for ``mode`` (``kept`` or ``max_projection``)."""
        if mode not in self._converted:
            dest = self.root / mode
            apply.convert(self.first, dest, self.params[mode])
            self._converted[mode] = dest
        return self._converted[mode]

    def run(self, monkeypatch, mode: str, *z_args: str, nuclear: str, fluor: str) -> Path:
        key = f"{mode}|{' '.join(z_args)}|{nuclear}"
        if key not in self._runs:
            out = self.root / f"out-{len(self._runs)}"
            self._runs[key] = run_plate(monkeypatch, self.converted(mode) / "in", out, nuclear=nuclear, fluor=(fluor,),
                                        extra=z_args)
        return self._runs[key]


_DATASETS: dict[tuple[int, ...], _Dataset] = {}


def _dataset(times: tuple[int, ...]) -> _Dataset:
    if times not in _DATASETS:
        _DATASETS[times] = _Dataset(times)
    return _DATASETS[times]


@pytest.fixture
def short() -> _Dataset:
    return _dataset(SHORT)


def nuclear_channel(data: _Dataset) -> tuple[str, str]:
    """``(nuclear token, the other channel's token)``, read from the OME and, where it names nothing, measured.

    The converter's channel names are the OME's ``Channel@Name`` values, or ``c0`` / ``c1`` where the file has none.  If the
    file names one, a name holding ``histone`` (or ``h2b``) is the nuclear channel, and a file that names the channels and
    none of them a histone fails here with the names rather than guessing.  This file names neither (the test asserts it
    below), so the channel chosen is the one whose first timepoint has the lower median pixel: a fluorescence channel on a
    dark background, as against a transmitted-light one.
    """
    layout = read_layout(data.first)
    names = [str(name) for name in layout.raw_channel_names]
    tokens = list(layout.channel_names)
    if any(names):
        histone = [tok for tok, name in zip(tokens, names) if "histone" in name.lower() or "h2b" in name.lower()]
        if not histone:
            pytest.fail(f"the OME names its channels {names} and none of them is a histone")
        return histone[0], next(tok for tok in tokens if tok != histone[0])
    medians = [float(np.median(data.page(c, 0).max(axis=0))) for c in range(len(tokens))]
    nuclear = int(np.argmin(medians))
    return tokens[nuclear], tokens[1 - nuclear]


# -- the dataset ---------------------------------------------------------------------------------------------------


def test_the_multi_file_dataset_converts_as_one_image(short):
    layout = read_layout(short.first)
    # One file stands for the 86: tifffile follows the companions, so the layout is the whole set's.
    assert (layout.single_image, layout.size_c, layout.n_frames, layout.size_z) == (True, 2, 43, DEPTH)
    assert layout.axes_per_series == ["CTZYX"]
    assert layout.total_planes == 2 * 43 * DEPTH and layout.missing_files == []
    assert layout.raw_channel_names == ["", ""] and layout.channel_names == ["c0", "c1"]
    # At the page's defaults the 43 timepoints would be 43 fields of one: the settings this test uses make time the axis.
    plan = plan_conversion(layout, ConversionParams(**SETTINGS))
    assert (plan.n_positions, plan.n_timepoints, plan.fovs_per_well, plan.well_labels) == (1, 43, 1, ["A01"])
    dest = short.converted("kept")
    assert sorted(p.name for p in (dest / "in").iterdir()) == ["A01.zip", "acquisition.json"]
    kept = _members(dest / "in" / "A01.zip")
    projected = _members(short.converted("max_projection") / "in" / "A01.zip")
    expected = sorted(f"E_c{c}_A01_f0_t{t}.tif" for c in (0, 1) for t in SHORT)
    assert sorted(kept) == expected and sorted(projected) == expected
    # Every member is the source file's own pages, in the order the file holds them (OME ``Z`` order), and the projected
    # member is their maximum: a plane dropped, repeated or taken from another channel or timepoint fails here.
    for c in (0, 1):
        for t in SHORT:
            source = short.page(c, t)
            assert source.shape == (DEPTH, SIZE, SIZE)
            name = f"E_c{c}_A01_f0_t{t}.tif"
            assert np.array_equal(_pages(kept[name]), source), f"{name}: the kept planes are not the source file's, in its order"
            assert np.array_equal(_pages(projected[name])[0], source.max(axis=0)), f"{name}: not the maximum of the source"
            assert _pages(projected[name]).shape[0] == 1


def test_the_channel_is_chosen_by_measurement_when_the_ome_names_none(short):
    # The OME names neither channel, so the choice is the measured one, and this pins what it must be for this file: c1 is
    # the dark-background fluorescence channel (it saturates), c0 the transmitted-light one.
    assert nuclear_channel(short) == ("c1", "c0")
    assert short.page(1, 0).max() == 255 and short.page(0, 0).max() < 255


# Three runs of the classical segmenter on 512 x 512 frames: well past the 90 s default.  The timeout is on each case, not
# on the function: a function-level mark is read first and would override the full form's.
@pytest.mark.parametrize("times", [pytest.param(SHORT, marks=pytest.mark.timeout(900), id="short"),
                                   pytest.param(FULL, marks=[pytest.mark.slow, pytest.mark.timeout(7200)], id="full")])
def test_kept_and_projected_runs_agree_byte_for_byte(times, monkeypatch):
    data = _dataset(times)
    nuclear, fluor = nuclear_channel(data)
    kept = data.run(monkeypatch, "kept", "--z_handling", "max", nuclear=nuclear, fluor=fluor)
    projected = data.run(monkeypatch, "max_projection", nuclear=nuclear, fluor=fluor)
    a, b = csv_text(kept, "A01"), csv_text(projected, "A01")
    cells = len(a.splitlines()) - 1
    assert cells >= len(times), f"the plate measured {cells} cells, so there is little to compare"
    assert a == b, f"the per-well CSVs differ: {first_difference(a, b)}"
    for member in ("_labels", "_tophat"):
        left, right = label_members(kept, "A01", marker=member), label_members(projected, "A01", marker=member)
        assert left and sorted(left) == sorted(right), f"the {member} members are not the same set"
        for name in left:
            assert left[name] == right[name], f"{name} differs between the kept and the projected run"
    # And the answer is not page 0: the kept plate with no Z flag reads page 0 and measures something else.
    page0 = data.run(monkeypatch, "kept", nuclear=nuclear, fluor=fluor)
    assert csv_text(page0, "A01") != b, "a run on page 0 measured what the maximum did, so the comparison cannot tell them apart"


def test_the_record_states_the_z_import_and_step(short):
    for mode in ("kept", "max_projection"):
        z = dataset_z(read_record(short.converted(mode)))
        # The OME states no PhysicalSizeZ, so the step is unknown, and the record says "unknown" rather than 0.
        assert (z["z_import"], z["z_planes"], z["z_step_um"], z["agreed"]) == (mode, DEPTH, None, True), (mode, z)
        assert z["kept"] is None and z["kept_differs"] is False
        record = read_record(short.converted(mode))
        assert sorted(record["timepoints"]) == [f"t{t}" for t in SHORT]
        # No plane was cut, so the record carries no acquired step and no reason: the reason is set only when a cut makes the
        # step differ (I5's rule, by I10b's uneven pick).  Tracker row I15 will make a stepless source carry "the source
        # states no Z step" whether or not planes were cut (its row is in the tracker; the code is not yet merged: the
        # converters still write None here), and this line then changes to assert that sentence.
        for name, tp in record["timepoints"].items():
            assert (tp["z_step_acquired_um"], tp["z_step_reason"]) == (None, None), (mode, name)


def test_the_full_form_resolves_its_own_timeout():
    """The 43-timepoint case must keep its 7200 s: a mark on the function would give it the short form's 900 s.

    Read from the parametrization itself, because the lane deselects the slow case before any item could be asked.
    """
    function = test_kept_and_projected_runs_agree_byte_for_byte
    assert not [m for m in getattr(function, "pytestmark", []) if m.name == "timeout"], "a function-level timeout overrides the cases'"
    (parametrize,) = [m for m in function.pytestmark if m.name == "parametrize"]
    seconds = {case.id: [m.args[0] for m in case.marks if m.name == "timeout"] for case in parametrize.args[1]}
    assert seconds == {"short": [900], "full": [7200]}
