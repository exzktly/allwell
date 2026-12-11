"""The Z-stack fixtures (``tests/fixtures/zstack_stacks.py``, ``zstack_plate.py``): each trap is what it says, and
the rendered plate's answers are what a hand table says.

The first five checks read the files back with tifffile alone: a fixture that agreed with the application by
construction could not catch the application being wrong.  One check (``test_the_measure_picks_the_planes_the_
answers_name``) does ask the application's focus measure, to confirm that the plate's focal planes are the ones
it picks.  Qt-free; fast lane.
"""
from __future__ import annotations

import ast
import io
import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

from tests._repo_scan import parse_source
from tests.fixtures import zstack_plate, zstack_stacks as zs
from util import acquisition_record

ROOT = Path(__file__).resolve().parent.parent

_STACK_BUILDERS = {
    "minisblack": lambda p, **kw: zs.minisblack_stack(p, 5, **kw),
    "bare": lambda p, **kw: zs.bare_stack(p, 5, **kw),
    "imagej": lambda p, **kw: zs.imagej_hyperstack(p, 5, **kw),
    "ome": lambda p, **kw: zs.ome_stack(p, 5, **kw),
    "lzw_bare": lambda p, **kw: zs.lzw_bare_stack(p, 5, **kw),
    "rgb_interleaved": lambda p, **kw: zs.rgb_interleaved(p, **kw),
    "rgb_planar": lambda p, **kw: zs.rgb_planar(p, **kw),
    "three_plane": lambda p, **kw: zs.three_plane_stack(p, **kw),
    "four_plane": lambda p, **kw: zs.four_plane_stack(p, **kw),
    "one_page": lambda p, **kw: zs.one_page(p, **kw),
    "one_plane": lambda p, **kw: zs.one_plane_stack(p, **kw),
}


def _channels(arr: np.ndarray, axes: str) -> np.ndarray:
    """The file's planes (or colour channels) as ``(n, H, W)``, whatever its series axes."""
    if axes == "YX":
        return arr[None]
    if axes == "YXS":
        return np.moveaxis(arr, -1, 0)
    return arr


@pytest.mark.parametrize("dtype", zs.DTYPES)
@pytest.mark.parametrize("name", sorted(_STACK_BUILDERS))
def test_each_trap_reads_as_declared(tmp_path, name, dtype):
    sf = _STACK_BUILDERS[name](tmp_path / f"{name}.tif", dtype=dtype)
    with tifffile.TiffFile(sf.path) as tif:
        assert len(tif.pages) == sf.pages, (name, "pages")
        assert tif.series[0].axes == sf.axes_reported, (name, "axes")
        assert tuple(tif.series[0].shape) == sf.shape, (name, "shape")
        assert tif.pages[0].photometric.name == sf.photometric, (name, "photometric")
        assert tif.series[0].dtype == np.dtype(dtype) == np.dtype(sf.dtype), (name, "dtype")
    planes = _channels(tifffile.imread(sf.path), sf.axes_reported)
    cy, cx = zs.centre_pixel()
    for k, (centre, corner) in enumerate(sf.plane_values):
        assert (centre, corner) == (10 * (k + 1), k), (name, k, "declared values")
        assert planes[k][cy, cx] == centre, (name, k, "centre")
        assert planes[k][0, 0] == corner, (name, k, "corner")
    assert len(planes) == len(sf.plane_values)


def test_the_axes_the_traps_are_made_of(tmp_path):
    """A bare file says nothing about its axes (``IYX``); the others say ``ZYX``; a colour image says ``S``."""
    assert zs.bare_stack(tmp_path / "a.tif", 4).axes_reported == "IYX"
    assert zs.lzw_bare_stack(tmp_path / "b.tif", 4).axes_reported == "IYX"
    for sf in (zs.minisblack_stack(tmp_path / "c.tif", 4), zs.imagej_hyperstack(tmp_path / "d.tif", 4),
               zs.ome_stack(tmp_path / "e.tif", 4)):
        assert sf.axes_reported == "ZYX"
    assert zs.rgb_interleaved(tmp_path / "f.tif").axes_reported == "YXS"
    assert zs.rgb_planar(tmp_path / "g.tif").axes_reported == "SYX"


def test_the_lzw_file_is_compressed_and_the_z_step_is_carried(tmp_path):
    with tifffile.TiffFile(zs.lzw_bare_stack(tmp_path / "l.tif", 4).path) as tif:
        assert tif.pages[0].compression.name == "LZW"
    with tifffile.TiffFile(zs.imagej_hyperstack(tmp_path / "ij.tif", 4, z_step_um=0.75).path) as tif:
        assert tif.is_imagej and tif.imagej_metadata["spacing"] == 0.75
        assert tif.imagej_metadata["unit"] == "um"
    with tifffile.TiffFile(zs.ome_stack(tmp_path / "o.tif", 4, z_step_um=0.25).path) as tif:
        assert tif.is_ome and 'PhysicalSizeZ="0.25"' in tif.ome_metadata


def test_the_three_plane_stack_is_not_written_as_colour(tmp_path):
    """H1's undecidable-by-shape pair: three planes and a planar colour page have the same ``(3, H, W)``."""
    stack = zs.three_plane_stack(tmp_path / "stack.tif")
    colour = zs.rgb_planar(tmp_path / "colour.tif")
    with tifffile.TiffFile(stack.path) as tif:
        assert (tif.pages[0].photometric.name, len(tif.pages)) == ("MINISBLACK", 3)
        assert tifffile.imread(stack.path).shape == (3, *zs.DEFAULT_SIZE)
    with tifffile.TiffFile(colour.path) as tif:
        assert (tif.pages[0].photometric.name, len(tif.pages)) == ("RGB", 1)
        assert tifffile.imread(colour.path).shape == (3, *zs.DEFAULT_SIZE)
    four = zs.four_plane_stack(tmp_path / "four.tif")
    with tifffile.TiffFile(four.path) as tif:
        assert (tif.pages[0].photometric.name, len(tif.pages)) == ("MINISBLACK", 4)


def test_the_archive_carries_its_junk(tmp_path):
    members = {
        "exp_GFP_A01_f0_t0.tif": zs.stack_array(5),
        "exp_DAPI_A01_f0_t0.tif": zs.stack_array(3),
    }
    junk = zs.archive_junk_names("exp_GFP_A01_f0_t0.tif")
    assert junk == ("exp_folder/", ".DS_Store", "__MACOSX/._exp_GFP_A01_f0_t0.tif", "notes.txt")
    with zipfile.ZipFile(zs.well_archive(tmp_path / "A01.zip", members)) as zf:
        assert sorted(zf.namelist()) == sorted([*members, *junk])
        assert zf.getinfo("exp_folder/").is_dir()
        assert all(i.compress_type == zipfile.ZIP_STORED for i in zf.infolist())
        # ragged depth across channels: the caller's two depths survive
        pages = {n: len(tifffile.TiffFile(io.BytesIO(zf.read(n))).pages) for n in members}
    assert pages == {"exp_GFP_A01_f0_t0.tif": 5, "exp_DAPI_A01_f0_t0.tif": 3}
    with zipfile.ZipFile(zs.well_archive(tmp_path / "clean.zip", members, junk=False,
                                         compression=zipfile.ZIP_DEFLATED)) as zf:
        assert zf.namelist() == list(members)
        assert all(i.compress_type == zipfile.ZIP_DEFLATED for i in zf.infolist())


def test_per_plane_files_are_unpadded_and_can_be_short(tmp_path):
    files = zs.per_plane_files(tmp_path / "loose", depth=10, missing=(4,))
    names = [p.name for p in files]
    assert names == sorted(names)
    assert names == [f"exp_GFP_A01_f0_t0_z{n}.tif" for n in (1, 10, 2, 3, 5, 6, 7, 8, 9)]
    assert names.index("exp_GFP_A01_f0_t0_z10.tif") < names.index("exp_GFP_A01_f0_t0_z2.tif")
    z10 = tmp_path / "loose" / "exp_GFP_A01_f0_t0_z10.tif"
    with tifffile.TiffFile(z10) as one:
        assert len(one.pages) == 1 and one.series[0].axes == "YX"
    assert tifffile.imread(z10)[zs.centre_pixel()] == 100 and tifffile.imread(z10)[0, 0] == 9
    padded = zs.per_plane_files(tmp_path / "padded", depth=10, pad=True, wells=("A01", "B02"),
                                channels=("DAPI",), fovs=(0, 1), timepoints=(0,))
    assert len(padded) == 2 * 2 * 10
    assert {p.name for p in padded if "_B02_f1_" in p.name} == {f"exp_DAPI_B02_f1_t0_z{n:02d}.tif"
                                                              for n in range(1, 11)}


# --- the plate ----------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return zstack_plate.render_plate(tmp_path_factory.mktemp("plate"))


def test_the_plate_answers_match_a_hand_table(plate):
    """Hand arithmetic, not the fixture's own methods.  A01 f0 t0 has ``z0 = 3``, and nucleus *i* of the plate has
    ``g = 4001 + 7 i``; GFP across the planes is ``g * (1, 3, 7, 4, 2)``."""
    a = plate.field("A01", 0, 0)
    assert (a.z0, a.best_focus_index) == (3, 3)
    assert [n.g_cell for n in a.nuclei] == [4001, 4008, 4015, 4022]
    assert [n.centre for n in a.nuclei] == [(24, 24), (24, 72), (72, 24), (72, 72)]
    # nucleus 0, g = 4001: page 0 -> 1g, plane 2 (index 1) -> 3g, max -> 7g, mean -> 3.4g, best focus f(3)=4 -> 4g
    assert a.gfp_means("page0")[0] == 4001
    assert a.gfp_means("plane")[0] == 12003
    assert a.gfp_means("max")[0] == 28007
    assert a.gfp_means("mean")[0] == pytest.approx(13603.4, rel=1e-12)
    assert a.gfp_means("best_focus")[0] == 16004
    # nucleus 1, g = 4008
    got = [a.gfp_means(h)[1] for h in zstack_plate.HANDLINGS]
    assert got == pytest.approx([4008, 12024, 28056, 13627.2, 16032], rel=1e-12)
    assert a.gfp_means("plane", plane_index=4)[1] == 8016
    # the last field of the plate: well B02 (index 1), field 1, timepoint 1 -> z0 = 3 + (1+1+1) % 2 = 4
    b = plate.field("B02", 1, 1)
    assert b.z0 == 4
    assert [n.g_cell for n in b.nuclei] == [4197, 4204, 4211, 4218]
    got = [b.gfp_means(h)[0] for h in zstack_plate.HANDLINGS]
    assert got == pytest.approx([4197, 12591, 29379, 14269.8, 8394], rel=1e-12)
    with pytest.raises(ValueError):
        a.gfp_means("planes")


def _gfp_stack(plate, well, fov, tp):
    with zipfile.ZipFile(plate.archive(well)) as zf:
        return tifffile.imread(io.BytesIO(zf.read(plate.member_name("GFP", well, fov, tp))))


def test_the_answers_reject_a_wrong_mean(plate):
    """A mean cast back to the integer dtype, and a mean summed in a uint16 accumulator, are both wrong, and the
    answers must be able to say so (the values are chosen so 17 g / 5 is rarely whole and 17 g overflows)."""
    assert 7 * max(n.g_cell for f in plate.fields.values() for n in f.nuclei) <= 65535
    assert 17 * min(n.g_cell for f in plate.fields.values() for n in f.nuclei) > 65535
    for (well, fov, tp), field in plate.fields.items():
        st = _gfp_stack(plate, well, fov, tp)
        centres = [n.centre for n in field.nuclei]
        right = [float(st.astype(np.float32).mean(axis=0)[c]) for c in centres]
        cast = [float(st.mean(axis=0).astype(st.dtype)[c]) for c in centres]
        wrapped = [float((st.sum(axis=0, dtype=np.uint16) / len(st))[c]) for c in centres]
        expected = field.gfp_means("mean")
        key = f"{well} f{fov} t{tp}"
        assert zstack_plate.close(right, expected), key
        assert any(not zstack_plate.close(c, e) for c, e in zip(cast, expected)), f"{key}: a cast mean passes"
        assert any(not zstack_plate.close(c, e) for c, e in zip(wrapped, expected)), f"{key}: a wrapped mean passes"
    assert not zstack_plate.close(13603.0, 13603.4) and zstack_plate.close(13603.4 * (1 + 1e-7), 13603.4)


def test_the_gfp_disc_covers_every_mask(plate):
    """The GFP value is flat only inside its disc, so a nuclear mask that reaches past ``GFP_RADIUS`` makes a cell's
    mean inexact.  Segment the most blurred DAPI plane (page 0 of a ``z0 = 4`` field), the maximum and the mean with
    the pipeline's classical segmenter and require every labelled pixel to lie within the disc of its nucleus."""
    from process_microscopy import _segment_classical

    yy, xx = np.mgrid[0:plate.size, 0:plate.size]
    checked = 0
    for (well, fov, tp), field in plate.fields.items():
        with zipfile.ZipFile(plate.archive(well)) as zf:
            dapi = tifffile.imread(io.BytesIO(zf.read(plate.member_name("DAPI", well, fov, tp))))
        images = {"page0": dapi[0], "max": dapi.max(axis=0), "mean": dapi.mean(axis=0)}
        for name, img in images.items():
            lab = _segment_classical(img.astype(np.float32))
            assert len(np.unique(lab[lab > 0])) == 4, (well, fov, tp, name)
            dist = np.min([np.hypot(yy - cy, xx - cx) for cy, cx in (n.centre for n in field.nuclei)], axis=0)
            reach = float(dist[lab > 0].max())
            assert reach <= zstack_plate.GFP_RADIUS, (
                f"{well} f{fov} t{tp} {name}: a mask reaches {reach:.1f} px, past the GFP disc of "
                f"{zstack_plate.GFP_RADIUS} px")
            checked += 1
    assert checked == 3 * len(plate.fields)


def test_the_plate_answers_differ_by_handling(plate):
    handlings = ("page0", "plane", "max", "mean", "best_focus")
    for (well, fov, tp), field in plate.fields.items():
        for n in range(4):
            numbers = [field.gfp_means(h)[n] for h in handlings]
            assert len(set(numbers)) == 5, f"{well} f{fov} t{tp} nucleus {n}: {dict(zip(handlings, numbers))}"
    for well in plate.wells:
        for tp in range(plate.timepoints):
            a, b = (plate.field(well, f, tp).best_focus_index for f in (0, 1))
            assert a != b, f"{well}: fields f0 and f1 at t{tp} have the same best-focus index {a}"
        for fov in range(plate.fovs):
            a, b = (plate.field(well, fov, t).best_focus_index for t in (0, 1))
            assert abs(a - b) == 1, f"{well} f{fov}: t0 and t1 best focus {a} and {b} are not one plane apart"
    # the plate also needs a phase channel whose own plane is neither DAPI's nor the other field's
    for well in plate.wells:
        assert plate.field(well, 0, 0).bf_plane != plate.field(well, 1, 0).bf_plane


def test_the_rendered_files_hold_what_the_answers_say(plate):
    """Read the written archives back with tifffile and numpy only."""
    seen = set()
    for well in plate.wells:
        with zipfile.ZipFile(plate.archive(well)) as zf:
            assert all(i.compress_type == zipfile.ZIP_STORED for i in zf.infolist())
            assert len(zf.namelist()) == 3 * plate.fovs * plate.timepoints  # no junk in the plate
            for fov in range(plate.fovs):
                for tp in range(plate.timepoints):
                    f = plate.field(well, fov, tp)
                    read = {ch: tifffile.imread(io.BytesIO(zf.read(plate.member_name(ch, well, fov, tp))))
                            for ch in ("DAPI", "GFP", "BF")}
                    assert {ch: v.shape[0] for ch, v in read.items()} == plate.depths
                    for n, nuc in enumerate(f.nuclei):
                        cy, cx = nuc.centre
                        # GFP at the nucleus is g * f(k) on every plane
                        assert list(read["GFP"][:, cy, cx]) == [nuc.g_cell * x for x in zstack_plate.GFP_PROFILE]
                    # DAPI is brightest at its centre where it is sharpest
                    cy, cx = f.nuclei[0].centre
                    assert int(np.argmax(read["DAPI"][:, cy, cx])) == f.z0
                    # BF has the most edge energy at its own plane
                    energy = [float(sum(np.abs(g).sum() for g in np.gradient(p.astype(float))))
                              for p in read["BF"]]
                    assert int(np.argmax(energy)) == f.bf_plane
                    seen.add((well, fov, tp))
    assert seen == set(plate.fields)


def test_the_plate_record_is_valid_and_lists_every_field(plate):
    record = acquisition_record.read_record(plate.root)
    assert record is not None
    assert {(t["well"], t["field"], t["timepoint"]) for t in record["tiles"]} == {
        (w, f"f{f}", f"t{t}") for (w, f, t) in plate.fields}
    assert sorted(record["timepoints"]) == ["t0", "t1"]
    for meta in record["timepoints"].values():
        assert meta["pixel_size_um"] == {"x": 0.65, "y": 0.65}
        assert meta["tile_size_px"] == {"x": 96, "y": 96}
        # a Z key the record's writer defines is filled with what the plate holds
        for key, value in (("z_import", "kept"), ("z_planes", 5), ("z_step_um", 0.5)):
            if key in acquisition_record.new_timepoint():
                assert meta[key] == value, key


def test_the_measure_picks_the_planes_the_answers_name(plate):
    """The one place the application is asked: its focus measure must agree with the planes the plate is built
    around, or a run's best-focus plane could never equal ``best_focus_index``."""
    from pipeline import zstack

    for well in plate.wells:
        with zipfile.ZipFile(plate.archive(well)) as zf:
            for (w, fov, tp), f in plate.fields.items():
                if w != well:
                    continue
                for ch, expected in (("DAPI", f.best_focus_index), ("BF", f.bf_plane)):
                    stack = tifffile.imread(io.BytesIO(zf.read(plate.member_name(ch, w, fov, tp))))
                    # The BF member is a phase channel, which the application scores with the phase rule.
                    assert zstack.best_focus_index(stack, range(stack.shape[0]), phase=(ch == "BF")) == expected, (w, fov, tp, ch)


def test_the_plate_refuses_a_shape_its_answers_do_not_hold_for(tmp_path):
    with pytest.raises(ValueError):
        zstack_plate.render_plate(tmp_path / "a", depths={"DAPI": 4, "GFP": 5, "BF": 3})
    with pytest.raises(ValueError):
        zstack_plate.render_plate(tmp_path / "b", fovs=3)
    with pytest.raises(ValueError):
        zstack_plate.render_plate(tmp_path / "c", depths={"DAPI": 5, "GFP": 4, "BF": 3})


def test_the_fixtures_import_no_app_code():
    forbidden = {"pipeline", "review", "analyze", "datasets", "services", "process_microscopy", "widgets", "ui", "core"}
    for name in ("zstack_stacks", "zstack_plate"):
        tree = parse_source(ROOT / "tests" / "fixtures" / f"{name}.py")
        imported = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported += [(a.name, a.name) for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported += [(node.module, f"{node.module}.{a.name}") for a in node.names]
        for module, full in imported:
            assert module.split(".")[0] not in forbidden, f"{name} imports {full}"
            if module.split(".")[0] == "util":
                assert full == "util.acquisition_record", f"{name} imports {full}; only the record writer is allowed"
