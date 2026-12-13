"""Converting an OME-TIFF keeps every Z plane of each image, on both paths, a page at a time.

A stacked source is written one multi-page member per image, page ``z`` being the source's
plane ``z``; ``z_import="max_projection"`` writes the one projected plane; a flat source writes
the same bytes either way, and its markers carry no ``z_import`` key, so a folder an earlier
version left half-converted still resumes. Every fixture plane is filled with a number that
encodes its own coordinates, so a reversed, repeated, dropped or cross-wired plane is a
different number, and a page index computed in a fixed axis order fails the file written in
the other one. The page tests drive the real controller's real page.
"""

from __future__ import annotations

import contextlib
import io
import json
import re
import tracemalloc
import uuid
import warnings
import zipfile
from pathlib import Path

import numpy as np
import pytest

tifffile = pytest.importorskip("tifffile")

from datasets.core import convert_marker as marker  # noqa: E402
from datasets.ome_import import apply  # noqa: E402
from datasets.ome_import.ome_import_compute import (  # noqa: E402
    _MAPPING_FIELDS,
    IN_PROGRESS_MARKER,
    ConversionParams,
    OmeImportError,
    resolved_params,
    resume_state,
    z_planes_phrase,
)
from pipeline.ome_explode import (  # noqa: E402
    _series_page,
    _series_plane,
    _series_stack,
    explode_ome_tiff,
    read_ome_layout,
)

SIDE = 6
CHANNELS = ("DAPI", "GFP")


def _value(frame: int, c: int, z: int) -> int:
    """The number every pixel of source plane ``(frame, c, z)`` holds (frame = position or timepoint)."""
    return frame * 1000 + c * 100 + z


def _describe(value: int) -> str:
    return f"frame {value // 1000} channel {value // 100 % 10} plane {value % 100}"


def _write_multi(path, *, depths=(5, 5), n_t=2, n_c=2):
    """One OME Image per position, axes TCZYX; position ``p`` holds ``depths[p]`` planes.

    The frame number in a pixel is ``pos * 10 + t``, so no two (position, timepoint) share one.
    """
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        for pos, depth in enumerate(depths):
            arr = np.zeros((n_t, n_c, depth, SIDE, SIDE), np.uint16)
            for t in range(n_t):
                for c in range(n_c):
                    for z in range(depth):
                        arr[t, c, z] = _value(pos * 10 + t, c, z)
            tw.write(arr, photometric="minisblack",
                     metadata={"axes": "TCZYX", "Channel": {"Name": list(CHANNELS)}})
    return path


def _write_packed(path, *, axes, n_frames=4, n_c=2, depth=5):
    """One OME Image whose T axis packs *n_frames* frames; page order follows *axes*."""
    sizes = {"T": n_frames, "C": n_c, "Z": depth, "Y": SIDE, "X": SIDE}
    arr = np.zeros([sizes[a] for a in axes], np.uint16)
    for idx in np.ndindex(*arr.shape[:3]):
        coord = dict(zip(axes[:3], idx))
        arr[idx] = _value(coord["T"], coord["C"], coord["Z"])
    tifffile.imwrite(str(path), arr, ome=True, photometric="minisblack",
                     metadata={"axes": axes, "Channel": {"Name": list(CHANNELS)}})
    return path


def _members(archive) -> dict[str, bytes]:
    with zipfile.ZipFile(archive) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def _pages(data: bytes) -> list[np.ndarray]:
    with tifffile.TiffFile(io.BytesIO(data)) as tif:
        return [page.asarray() for page in tif.pages]


def _coordinates(name: str) -> tuple[int, int, int]:
    """``(fov, timepoint, channel)`` a member name stands for."""
    match = re.search(r"_(DAPI|GFP)_[A-H]\d\d_f(\d+)_t(\d+)\.tif$", name)
    assert match, name
    return int(match.group(2)), int(match.group(3)), CHANNELS.index(match.group(1))


def _check_stack(name: str, pages: list[np.ndarray], frame: int, c: int, depth: int) -> None:
    assert len(pages) == depth, f"member {name} holds {len(pages)} planes, expected {depth}"
    for z, page in enumerate(pages):
        want = _value(frame, c, z)
        got = int(page.flat[0])
        assert (page == got).all()
        assert got == want, (
            f"member {name} plane {z} holds the values of channel {got // 100 % 10} "
            f"({_describe(got)}), expected channel {c} ({_describe(want)})")


# ── a multi-file OME set is read without a page coming from a closed file ───────

def _write_companion_set(directory, *, depth=3, n_t=2):
    """A master file holding timepoint 0 and ``n_t - 1`` companions, tied by ``TiffData/UUID``.

    Timepoint ``t`` is its own file, plane ``z`` of it filled with ``t * 100 + z``. Returns the master's path.
    """
    names = ["scan.ome.tif"] + [f"scan_{t + 1}.ome.tif" for t in range(1, n_t)]
    ids = [str(uuid.uuid4()) for _ in names]
    ns = "http://www.openmicroscopy.org/Schemas/OME/2016-06"
    tiff_data = "".join(
        f'<TiffData FirstT="{t}" FirstZ="0" FirstC="0" IFD="0" PlaneCount="{depth}">'
        f'<UUID FileName="{names[t]}">urn:uuid:{ids[t]}</UUID></TiffData>' for t in range(n_t))
    master = (f'<?xml version="1.0" encoding="UTF-8"?><OME xmlns="{ns}" UUID="urn:uuid:{ids[0]}">'
              f'<Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYZCT" Type="uint16" '
              f'SizeX="{SIDE}" SizeY="{SIDE}" SizeZ="{depth}" SizeC="1" SizeT="{n_t}">'
              f'<Channel ID="Channel:0:0" SamplesPerPixel="1" Name="DAPI"/>{tiff_data}</Pixels></Image></OME>')
    for t in range(n_t):
        companion = (f'<?xml version="1.0" encoding="UTF-8"?><OME xmlns="{ns}" UUID="urn:uuid:{ids[t]}">'
                     f'<BinaryOnly MetadataFile="{names[0]}" UUID="urn:uuid:{ids[0]}"/></OME>')
        planes = np.stack([np.full((SIDE, SIDE), t * 100 + z, np.uint16) for z in range(depth)])
        tifffile.imwrite(str(directory / names[t]), planes, description=master if t == 0 else companion,
                         metadata=None, photometric="minisblack")
    return directory / names[0]


def _check_companion_members(archive, z_import, depth, n_t):
    members = _members(archive)
    assert len(members) == n_t
    for name, data in members.items():
        t, _tp, _c = _coordinates(name)  # the source timepoints become the well's fields
        pages = _pages(data)
        if z_import == "kept":
            assert [int(p[0, 0]) for p in pages] == [t * 100 + z for z in range(depth)], name
        else:
            assert len(pages) == 1 and (pages[0] == t * 100 + depth - 1).all(), name


@pytest.mark.parametrize("z_import", ["kept", "max_projection"])
def test_a_companion_file_is_opened_once_per_member_and_never_read_closed(tmp_path, monkeypatch, z_import):
    """Each companion is reopened once for its member, not once per page, and the warning never fires.

    The reopen is measured on ``FileHandle.open`` itself, so hiding tifffile's warning would not pass.
    """
    from pipeline import ome_explode

    src = _write_companion_set(tmp_path)
    opens: list[str] = []
    per_member: list[list[str]] = []
    real_open = tifffile.FileHandle.open
    real_held = ome_explode._files_open

    def spy_open(self):
        opens.append(str(self._file))
        return real_open(self)

    @contextlib.contextmanager
    def spy_held(pages):
        before = len(opens)
        try:
            with real_held(pages):
                yield
        finally:
            per_member.append([o for o in opens[before:] if o.endswith(".ome.tif")])  # not the output buffer

    monkeypatch.setattr(tifffile.FileHandle, "open", spy_open)
    monkeypatch.setattr(ome_explode, "_files_open", spy_held)
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message=".*reading array from closed file", category=UserWarning)
        explode_ome_tiff(src, tmp_path / "out", grid_rows=1, grid_cols=1, experiment="E", z_import=z_import)
    _check_companion_members(tmp_path / "out" / "A01.zip", z_import, 3, 2)
    assert len(per_member) == 2
    # The companion (3 pages) is reopened once for its member, not once per page; the master stays open.
    assert sorted(len(o) for o in per_member) == [0, 1], per_member


def test_a_set_with_more_companions_than_the_open_file_limit_converts(tmp_path):
    """Only the files one member reads are held open, so the limit on open files bounds the depth, not the set."""
    resource = pytest.importorskip("resource")
    if not Path("/proc/self/fd").is_dir():
        pytest.skip("counting open files needs /proc")
    n_t = 40
    src = _write_companion_set(tmp_path, depth=1, n_t=n_t)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    in_use = len(list(Path("/proc/self/fd").iterdir()))
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (in_use + 25, hard))
        with warnings.catch_warnings():
            warnings.filterwarnings("error", message=".*reading array from closed file", category=UserWarning)
            explode_ome_tiff(src, tmp_path / "out", grid_rows=1, grid_cols=1, experiment="E",
                             z_import="kept")
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    _check_companion_members(tmp_path / "out" / "A01.zip", "kept", 1, n_t)


# ── both paths keep every plane ────────────────────────────────────────────────

def test_multi_image_kept_planes_match_the_source(tmp_path):
    src = _write_multi(tmp_path / "m.ome.tif")
    result = explode_ome_tiff(src, tmp_path / "out", grid_rows=1, grid_cols=2, experiment="E",
                              z_import="kept")
    assert result.z_planes == 5
    for well, pos in (("A01", 0), ("A02", 1)):
        members = _members(tmp_path / "out" / f"{well}.zip")
        assert len(members) == 4
        for name, data in members.items():
            _fov, t, c = _coordinates(name)
            _check_stack(f"{well} {name}", _pages(data), pos * 10 + t, c, 5)


@pytest.mark.parametrize("axes", ["TCZYX", "TZCYX"], ids=["XYZCT", "XYCZT"])
def test_packed_kept_planes_match_the_source(tmp_path, axes):
    src = _write_packed(tmp_path / "p.ome.tif", axes=axes)
    with tifffile.TiffFile(str(src)) as tf:
        assert str(tf.series[0].axes) == axes
    result = explode_ome_tiff(src, tmp_path / "out", grid_rows=1, grid_cols=1, experiment="E",
                              fovs_per_well=2, frame_order="pos_in_time", z_import="kept")
    assert result.z_planes == 5
    members = _members(tmp_path / "out" / "A01.zip")
    assert len(members) == 8
    for name, data in members.items():
        fov, t, c = _coordinates(name)
        # pos_in_time: the frame is t * positions + position
        _check_stack(name, _pages(data), t * 2 + fov, c, 5)


def test_the_default_keeps_the_planes(tmp_path):
    src = _write_multi(tmp_path / "m.ome.tif")
    explode_ome_tiff(src, tmp_path / "out", grid_rows=1, grid_cols=2, experiment="E")
    assert {len(_pages(d)) for d in _members(tmp_path / "out" / "A01.zip").values()} == {5}


# ── no position is loaded whole ───────────────────────────────────────────────

@pytest.mark.parametrize("z_import", ["kept", "max_projection"])
@pytest.mark.parametrize("path_kind", ["multi", "packed"])
def test_a_position_is_never_loaded_whole(tmp_path, monkeypatch, path_kind, z_import):
    if path_kind == "multi":
        src = _write_multi(tmp_path / "m.ome.tif")
        kwargs = dict(grid_rows=1, grid_cols=2)
    else:
        src = _write_packed(tmp_path / "p.ome.tif", axes="TCZYX")
        kwargs = dict(grid_rows=1, grid_cols=1, fovs_per_well=2, frame_order="pos_in_time")

    def _refuse(*args, **kwargs):
        raise AssertionError("a whole series was read through a whole-array reader")

    # Every way tifffile offers to read a series (or the file) whole.
    monkeypatch.setattr(tifffile.TiffPageSeries, "asarray", _refuse)
    monkeypatch.setattr(tifffile.TiffFile, "asarray", _refuse)
    monkeypatch.setattr(tifffile, "imread", _refuse)
    explode_ome_tiff(src, tmp_path / "out", experiment="E", z_import=z_import, **kwargs)
    assert (tmp_path / "out" / "A01.zip").is_file()


def test_reading_a_stack_holds_one_stack_not_a_position(tmp_path):
    depth, side, n_t, n_c = 10, 256, 3, 2
    path = tmp_path / "big.ome.tif"
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        tw.write(np.zeros((n_t, n_c, depth, side, side), np.uint16), photometric="minisblack",
                 metadata={"axes": "TCZYX"})
    stack_bytes = depth * side * side * 2
    plane_bytes = side * side * 2
    with tifffile.TiffFile(str(path)) as tf:
        series = tf.series[0]
        axes = str(series.axes)
        tracemalloc.start()
        try:
            stack = _series_stack(series, axes, 1, 1)
            _, stack_peak = tracemalloc.get_traced_memory()
            stack_shape = stack.shape
            del stack          # the plane's own peak is measured with the stack gone
            tracemalloc.reset_peak()
            plane = _series_plane(series, axes, 1, 1)
            _, plane_peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
    assert stack_shape == (depth, side, side) and plane.shape == (side, side)
    assert stack_peak <= stack_bytes + 3 * plane_bytes + 64 * 1024, (
        f"_series_stack peaked at {stack_peak / stack_bytes:.2f}x one stack; expected about 1x "
        f"(the position holds {n_t * n_c}x that)")
    assert plane_peak <= 4 * plane_bytes + 64 * 1024, (
        f"_series_plane peaked at {plane_peak / plane_bytes:.1f} planes; expected a few")


def _write_rgb(path, *, planes, n_t=2, depth=3, same=True):
    """Two positions of TZYXS colour pages; page (t, z) holds ``pos*50 + t*10 + z`` in every colour plane
    (``same``) or that number in red and ``+1`` in the others."""
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        for pos in range(planes):
            arr = np.zeros((n_t, depth, SIDE, SIDE, 3), np.uint8)
            for t in range(n_t):
                for z in range(depth):
                    arr[t, z] = pos * 50 + t * 10 + z
                    if not same:
                        arr[t, z, ..., 1:] += 1
            tw.write(arr, photometric="rgb", metadata={"axes": "TZYXS"})
    return path


def test_grey_stored_as_colour_pages_converts_with_the_right_planes(tmp_path):
    """The sample axis is inside a page: counting it as a page axis multiplies the page index by 3."""
    src = _write_rgb(tmp_path / "rgb.ome.tif", planes=2)
    explode_ome_tiff(src, tmp_path / "out", grid_rows=1, grid_cols=2, experiment="E",
                     z_import="kept", timepoint_subset=("t1",))
    for well, pos in (("A01", 0), ("A02", 1)):
        (name, data), = _members(tmp_path / "out" / f"{well}.zip").items()
        assert [int(p.flat[0]) for p in _pages(data)] == [pos * 50 + 10 + z for z in range(3)], name
        assert _pages(data)[0].ndim == 2


def test_a_long_colour_series_reads_the_pages_in_order(tmp_path):
    """Ten timepoints: a sample axis counted as a page axis lands on pages 0, 10, 20, not 0, 1, 2."""
    src = _write_rgb(tmp_path / "rgb.ome.tif", planes=2, n_t=10)
    explode_ome_tiff(src, tmp_path / "out", grid_rows=1, grid_cols=2, experiment="E",
                     z_import="kept", timepoint_subset=("t0",))
    (name, data), = _members(tmp_path / "out" / "A01.zip").items()
    assert [int(p.flat[0]) for p in _pages(data)] == [0, 1, 2], name


def test_colour_pages_that_differ_are_refused_not_read_as_their_first_channel(tmp_path):
    from pipeline.io import ColourImageError

    src = _write_rgb(tmp_path / "rgb.ome.tif", planes=2, same=False)
    for choice in ("kept", "max_projection"):
        with pytest.raises(ColourImageError, match="color image"):
            explode_ome_tiff(src, tmp_path / choice, grid_rows=1, grid_cols=2, experiment="E",
                             z_import=choice)


def test_a_page_the_series_cannot_hold_is_refused(tmp_path):
    src = _write_multi(tmp_path / "m.ome.tif")
    with tifffile.TiffFile(str(src)) as tf:
        series = tf.series[0]
        axes = str(series.axes)
        for bad in ({"T": 2}, {"C": 2}, {"Z": 5}):
            with pytest.raises(ValueError, match="requested from a series that holds"):
                _series_page(series, axes, bad)
    flat = tmp_path / "flat.ome.tif"
    tifffile.imwrite(str(flat), np.zeros((SIDE, SIDE), np.uint16), ome=True)
    with tifffile.TiffFile(str(flat)) as tf:
        with pytest.raises(ValueError, match="no T axis"):
            _series_page(tf.series[0], str(tf.series[0].axes), {"T": 1})


# ── positions of different depth ──────────────────────────────────────────────

def test_positions_of_different_depth_convert_and_are_stated(tmp_path):
    src = _write_multi(tmp_path / "m.ome.tif", depths=(5, 3))
    layout = read_ome_layout(src)
    assert layout.validation_report("m.ome.tif") == ""
    assert layout.z_depths() == (3, 5)
    assert z_planes_phrase(layout) == "3 to 5 Z-planes"

    logged: list[str] = []
    result = explode_ome_tiff(src, tmp_path / "out", grid_rows=1, grid_cols=2, experiment="E",
                              log_fn=logged.append)
    assert result.z_planes == 5
    for well, depth, pos in (("A01", 5, 0), ("A02", 3, 1)):
        for name, data in _members(tmp_path / "out" / f"{well}.zip").items():
            _fov, t, c = _coordinates(name)
            _check_stack(f"{well} {name}", _pages(data), pos * 10 + t, c, depth)
    assert any("3 to 5 Z-planes kept" in line for line in logged), logged


def test_projection_is_unchanged(tmp_path):
    src = _write_multi(tmp_path / "m.ome.tif", depths=(5, 3))
    result = explode_ome_tiff(src, tmp_path / "out", grid_rows=1, grid_cols=2, experiment="E",
                              z_import="max_projection")
    assert result.z_planes == 1
    for well, depth, pos in (("A01", 5, 0), ("A02", 3, 1)):
        for name, data in _members(tmp_path / "out" / f"{well}.zip").items():
            _fov, t, c = _coordinates(name)
            pages = _pages(data)
            assert len(pages) == 1
            assert (pages[0] == _value(pos * 10 + t, c, depth - 1)).all()


def test_a_flat_ome_is_byte_identical_either_way(tmp_path):
    src = _write_multi(tmp_path / "flat.ome.tif", depths=(1, 1))
    explode_ome_tiff(src, tmp_path / "kept", grid_rows=1, grid_cols=2, experiment="E",
                     z_import="kept")
    explode_ome_tiff(src, tmp_path / "proj", grid_rows=1, grid_cols=2, experiment="E",
                     z_import="max_projection")
    for well in ("A01", "A02"):
        kept = _members(tmp_path / "kept" / f"{well}.zip")
        proj = _members(tmp_path / "proj" / f"{well}.zip")
        assert kept and kept == proj


# ── what the run records, and what the page says about one folder ─────────────

def _params(**kw) -> ConversionParams:
    return ConversionParams(grid_rows=1, grid_cols=2, experiment="E", **kw)


def test_the_marker_records_the_resolved_choice(tmp_path):
    src = _write_multi(tmp_path / "m.ome.tif")
    dest = tmp_path / "dest"
    apply.convert(src, dest, _params())
    done = json.loads((dest / marker.DONE_MARKER).read_text())
    assert done["z_import"] == "kept"
    members = _members(dest / "in" / "A01.zip")
    assert len(members) == 4
    assert {len(_pages(data)) for data in members.values()} == {5}


def test_the_choice_resolves_against_the_deepest_position(tmp_path):
    """A first position of one plane must not make a stacked file read as flat."""
    src = _write_multi(tmp_path / "m.ome.tif", depths=(1, 4))
    assert resolved_params(_params(), read_ome_layout(src)).z_import == "kept"
    dest = tmp_path / "dest"
    apply.convert(src, dest, _params())
    assert json.loads((dest / marker.DONE_MARKER).read_text())["z_import"] == "kept"
    depths = {well: {len(_pages(d)) for d in _members(dest / "in" / f"{well}.zip").values()}
              for well in ("A01", "A02")}
    assert depths == {"A01": {1}, "A02": {4}}


def test_a_missing_source_is_an_ome_import_error(tmp_path):
    with pytest.raises(OmeImportError):
        apply.convert(tmp_path / "does-not-exist.ome.tif", tmp_path / "dest", _params())


def test_a_destination_named_in_is_refused_before_the_source_is_read(tmp_path):
    from datasets.core.dataset_paths import named_in_problem

    dest = tmp_path / "in"
    with pytest.raises(OmeImportError) as exc:
        apply.convert(tmp_path / "does-not-exist.ome.tif", dest, _params())
    # The folder's own refusal, not the unreadable source's.
    assert named_in_problem(dest) in str(exc.value)


def test_a_flat_conversion_interrupted_before_this_work_resumes_through_apply(tmp_path):
    src = _write_multi(tmp_path / "flat.ome.tif", depths=(1, 1))
    dest = tmp_path / "dest"
    params = _params()
    apply.convert(src, dest, params)
    kept_archive = dest / "in" / "A01.zip"
    kept_bytes = kept_archive.read_bytes()
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    legacy = marker.mapping_signature(src, params, _MAPPING_FIELDS)
    legacy.pop("z_import", None)
    assert "z_import" not in legacy
    (dest / IN_PROGRESS_MARKER).write_text(json.dumps(legacy))

    logged: list[str] = []
    summary = apply.convert(src, dest, params, log=logged.append)

    assert "1 kept from an interrupted run" in summary
    assert kept_archive.read_bytes() == kept_bytes
    assert (dest / "in" / "A02.zip").is_file()
    assert any("Resuming: 1 of 2 well(s)" in line for line in logged)


def test_a_kept_run_does_not_finish_a_projected_one(tmp_path):
    src = _write_multi(tmp_path / "m.ome.tif")
    dest = tmp_path / "dest"
    apply.convert(src, dest, _params(z_import="max_projection"))
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    legacy = marker.mapping_signature(src, _params(z_import="max_projection"), _MAPPING_FIELDS)
    (dest / IN_PROGRESS_MARKER).write_text(json.dumps(legacy))
    layout = read_ome_layout(src)
    assert resume_state(dest, src, resolved_params(_params(), layout)).resumable is False
    with pytest.raises(OmeImportError):
        apply.convert(src, dest, _params())


# ── the page agrees with the run about one folder ─────────────────────────────

@pytest.fixture
def page(qapp):
    from datasets.ome_import.controller import OmeImportController

    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None,
                               on_add_to_queue=lambda *_a: None)
    try:
        yield ctrl.page
    finally:
        ctrl.shutdown()
        ctrl.page.deleteLater()


def _drive(page, src: Path, dest: Path) -> None:
    page._src_field.set_path(str(src))
    page._on_source_changed()
    page._rows_edit.setText("1")
    page._cols_edit.setText("2")
    page.set_destination_path(str(dest))
    page.refresh_readout()


def _interrupt(page, src: Path, dest: Path) -> None:
    """Convert both wells with the page's own settings, then leave one well and a run marker."""
    params = page.params()
    apply.convert(src, dest, params)
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    (dest / IN_PROGRESS_MARKER).write_text(json.dumps(marker.mapping_signature(
        src, resolved_params(params, read_ome_layout(src)), _MAPPING_FIELDS)))


def test_the_page_states_the_depth_in_its_readout(page, tmp_path):
    src = _write_multi(tmp_path / "m.ome.tif", depths=(5, 3))
    _drive(page, src, tmp_path / "dest")
    assert "2 stage position(s)" in page._readout.text()
    assert "3 to 5 Z-planes" in page._readout.text()
    flat = _write_multi(tmp_path / "flat.ome.tif", depths=(1, 1))
    _drive(page, flat, tmp_path / "dest2")
    assert "Z-plane" not in page._readout.text()


def test_the_page_hint_and_the_destination_rule_agree_on_an_interrupted_stacked_run(page, tmp_path):
    src = _write_multi(tmp_path / "m.ome.tif")
    dest = tmp_path / "dest"
    _drive(page, src, tmp_path / "scratch")
    _interrupt(page, src, dest)
    page.set_destination_path(str(dest))
    page.refresh_readout()

    assert "Resuming an interrupted run" in page._readout.text() + page._verdict.text()
    shown = page._dest_field._hint.text()
    assert shown == "", f"the destination field shows a refusal of the folder the run resumes: {shown!r}"
    assert page._run_btn.isEnabled()


def test_a_stacked_source_is_not_used_to_resolve_the_next_one(page, tmp_path):
    stacked = _write_multi(tmp_path / "stacked.ome.tif")
    flat = _write_multi(tmp_path / "flat.ome.tif", depths=(1, 1))
    dest = tmp_path / "dest"
    _drive(page, flat, tmp_path / "scratch")
    params = page.params()
    apply.convert(flat, dest, params)
    (dest / "in" / "A02.zip").unlink()
    (dest / marker.DONE_MARKER).unlink()
    legacy = marker.mapping_signature(flat, params, _MAPPING_FIELDS)
    assert "z_import" not in legacy
    (dest / IN_PROGRESS_MARKER).write_text(json.dumps(legacy))

    _drive(page, stacked, dest)
    page._src_field.set_path(str(flat))
    page._on_source_changed()
    page.set_destination_path(str(dest))
    page.refresh_readout()

    assert page._dest_field._hint.text() == ""
    assert "Resuming an interrupted run" in page._readout.text() + page._verdict.text()
    assert page._run_btn.isEnabled()
