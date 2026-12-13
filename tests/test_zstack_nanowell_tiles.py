"""The nanowell tile cache decodes a Z stack once and keeps what it needs (tracker row N2).

Five-plane ``uint16`` members written with ``pipeline.zstack.write_stack`` into one archive: the cache reads a member
from the archive once however many reads of it a run asks for, keeps one stored plane in the member's own dtype and a
mean as float32, and sizes its estimate by the reductions it keeps rather than by the planes the members hold.
"""

from __future__ import annotations

import io
import logging
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np
from tifffile import imwrite

from pipeline import nanowell_tiles as tiles
from tests._nanowell_stack import phase_stack
from pipeline.zstack import ZSpec, write_stack

DEPTH, ROWS, COLUMNS = 5, 48, 64
TIMEPOINTS = ("T0", "T1")
FOCUS_PLANE = 1                    # the sharpest plane of every phase member; plane 3 is the one a ``plane`` run names
NAMED_PLANE = 3


def _stack(seed: int) -> np.ndarray:
    """Five ``uint16`` planes of discs, sharp on plane 1 and blurred in proportion to the distance from it (the shared
    ``tests._nanowell_stack.phase_stack``), so the sharpest plane by the run's own focus score is plane 1, the plane a
    ``plane`` run names (3) is another image, and the mean of the planes holds fractions."""
    y, x = np.mgrid[0:ROWS, 0:COLUMNS]
    image = np.full((ROWS, COLUMNS), 1000.0 + 13 * seed, dtype=np.float32)
    for cy, cx in ((14, 16), (30, 40), (12, 50), (36, 14)):
        image[(y - cy) ** 2 + (x - cx) ** 2 < 49] += 2000.0 + 70 * seed
    return phase_stack(image, FOCUS_PLANE, DEPTH).round().astype(np.uint16)


def _members() -> dict[str, np.ndarray]:
    out = {}
    for n, tp in enumerate(TIMEPOINTS):
        out[f"A01_{tp}_f0_phase.tif"] = _stack(2 * n)
        out[f"A01_{tp}_f0_gfp.tif"] = _stack(2 * n + 1)
    return out


def _archive(tmp_path: Path) -> tuple[Path, dict[str, np.ndarray]]:
    members = _members()
    archive = tmp_path / "A01.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as zf:
        for name, stack in members.items():
            buffer = io.BytesIO()
            write_stack(buffer, stack, z_step_um=None)
            zf.writestr(f"inner/{name}", buffer.getvalue())
    return archive, members


def _index() -> dict:
    return {(tp, "F0"): (f"A01_{tp}_f0_phase.tif", [f"A01_{tp}_f0_gfp.tif"]) for tp in TIMEPOINTS}


def _well(tmp_path, **kw):
    archive, members = _archive(tmp_path)
    kw.setdefault("budget", 10 ** 9)
    well = tiles.WellTiles(archive, "A01", list(members), network=False, **kw)
    opens: Counter = Counter()
    real = well.reader.open

    def counting(path):
        opens[Path(path).name] += 1
        return real(path)

    well.reader.open = counting
    return well, members, opens


def test_a_member_serving_two_reads_is_opened_once(tmp_path):
    well, members, opens = _well(tmp_path)
    reads = tiles.TileReads(well, _index(), ZSpec("plane", NAMED_PLANE))
    for tp in TIMEPOINTS:
        geometry = reads.geometry(tp, "F0")
        named = reads.phase(tp, "F0")
        stored = members[f"A01_{tp}_f0_phase.tif"]
        assert np.array_equal(geometry, stored[FOCUS_PLANE])
        assert np.array_equal(named, stored[NAMED_PLANE])
    for tp in TIMEPOINTS:
        name = f"A01_{tp}_f0_phase.tif"
        assert opens[name] == 1, f"{opens[name]} opens of {name}, expected 1"


def test_a_single_plane_read_is_kept_in_the_members_dtype(tmp_path):
    well, members, _ = _well(tmp_path)
    mean_key = ("T0", "A01_T0_f0_gfp.tif", *tiles.tile_read_key(ZSpec("mean"), phase=False, focus_index=None))
    reads = tiles.TileReads(well, _index(), ZSpec("plane", NAMED_PLANE))
    reads.phase("T0", "F0")
    plane_key = ("T0", "A01_T0_f0_phase.tif",
                 *tiles.tile_read_key(ZSpec("plane", NAMED_PLANE), phase=True, focus_index=None))
    kept = well._tiles[plane_key]
    assert kept.dtype == np.uint16
    assert kept.tobytes() == members["A01_T0_f0_phase.tif"][NAMED_PLANE].tobytes()
    assert not (members["A01_T0_f0_gfp.tif"].astype(np.float64).mean(axis=0) % 1 == 0).all()   # the fixture's mean is not whole
    mean_reads = tiles.TileReads(well, _index(), ZSpec("mean"))
    got = mean_reads.channel(0)("T0", "F0")
    assert well._tiles[mean_key].dtype == np.float32
    assert got.dtype == np.float32
    exact = members["A01_T0_f0_gfp.tif"].astype(np.float64).mean(axis=0)
    assert np.allclose(got, exact, atol=1e-2)                          # the mean, not a truncation of it
    assert not np.array_equal(well._tiles[mean_key], well._tiles[mean_key].astype(np.uint16))   # it has fractions


def test_the_estimate_counts_the_reductions_not_the_planes(tmp_path):
    archive, members = _archive(tmp_path)
    whole = sum(i.file_size for i in zipfile.ZipFile(archive).infolist())
    held = tiles.WellTiles(archive, "A01", list(members), budget=10 ** 9, network=False)
    reads = tiles.TileReads(held, _index(), ZSpec("max"))
    for tp in TIMEPOINTS:
        reads.phase(tp, "F0")
        reads.channel(0)(tp, "F0")
    kept = sum(a.nbytes for a in held._tiles.values())
    tile = ROWS * COLUMNS * 2
    assert held.planes == DEPTH
    assert abs(held.estimate - kept) <= tile, (held.estimate, kept)                # within one tile (a header's bytes)
    # A maximum is kept in the member's own dtype (it is made of the member's integers), a mean is not.
    max_key = ("T0", "A01_T0_f0_gfp.tif", *tiles.tile_read_key(ZSpec("max"), phase=False, focus_index=None))
    assert held._tiles[max_key].dtype == np.uint16
    assert held.estimate < whole / (DEPTH - 1)                           # not the members' whole bytes
    # A budget that holds the reductions twice over and not the whole members: the archive is not copied locally.
    roomy = tiles.WellTiles(archive, "A01", list(members), budget=2 * kept, network=False)
    assert roomy._copy_pays() is False
    assert whole - 2 * kept > 0                                            # the old estimate would have said it paid
    # Under ``plane`` a phase member keeps two reads (the located plane and the named one).
    twice = tiles.WellTiles(archive, "A01", list(members), budget=10 ** 9, network=False,
                            twice=[n for n in members if n.endswith("phase.tif")])
    assert twice.estimate > held.estimate
    assert abs(twice.estimate - held.estimate - kept // 2) <= tile


def test_the_summary_names_the_planes(tmp_path):
    well, _, _ = _well(tmp_path)
    assert f"(each a reduction of {DEPTH} planes)" in well.summary()
    flat = tmp_path / "flat"
    flat.mkdir()
    archive = flat / "A01.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        buffer = io.BytesIO()
        imwrite(buffer, _stack(0)[0])
        zf.writestr("A01_T0_f0_phase.tif", buffer.getvalue())
    two_d = tiles.WellTiles(archive, "A01", ["A01_T0_f0_phase.tif"], budget=10 ** 9, network=False)
    assert two_d.planes == 1 and "reduction of" not in two_d.summary()


def _mixed_archive(tmp_path: Path):
    """An archive whose first member in archive order is a five-plane stack (the GFP channel) and whose other channel
    (PHASE) is 2-D, as a dataset whose channels differ in depth writes them; and the record that says so."""
    archive = tmp_path / "A01.zip"
    sizes = {}
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as zf:
        for channel in ("gfp", "phase"):
            for tp in TIMEPOINTS:
                buffer = io.BytesIO()
                if channel == "gfp":
                    write_stack(buffer, _stack(1), z_step_um=None)
                else:
                    imwrite(buffer, _stack(0)[0])
                name = f"A01_{tp}_f0_{channel}.tif"
                zf.writestr(name, buffer.getvalue())
                sizes[name] = len(buffer.getvalue())
    record = {"timepoints": {tp: {"z_planes": DEPTH, "z_planes_by_channel": {"PHASE": 1, "GFP": DEPTH}}
                             for tp in TIMEPOINTS}}
    return archive, sizes, record


def test_each_channel_is_sized_by_its_own_depth_from_the_record(tmp_path):
    """The first member in archive order is a stack, so a page count taken from it for every member would divide the 2-D
    members by five."""
    from pipeline.nanowell_task import _member_depths_from

    archive, sizes, record = _mixed_archive(tmp_path)
    depths = _member_depths_from(record, _index(), set(TIMEPOINTS), "PHASE", ["GFP"])
    assert depths == {f"A01_{tp}_f0_{ch}.tif": d for tp in TIMEPOINTS for ch, d in (("phase", 1), ("gfp", DEPTH))}
    well = tiles.WellTiles(archive, "A01", list(sizes), budget=10 ** 9, network=False, planes=depths)
    expected = sum(size // (DEPTH if "gfp" in name else 1) for name, size in sizes.items())
    assert well.estimate == expected
    assert well.estimate > sum(size // DEPTH for size in sizes.values())            # the first member does not decide
    assert well.summary().count("(each a reduction of 5 planes)") == 1              # the stacks' depth, not the 2-D members'
    assert "reduction of 1" not in well.summary()


def test_a_member_the_record_does_not_name_is_sized_by_its_header(tmp_path):
    archive, sizes, _ = _mixed_archive(tmp_path)
    well = tiles.WellTiles(archive, "A01", list(sizes), budget=10 ** 9, network=False, planes=None)
    assert well.depths == {name: DEPTH for name in sizes}                          # the first member (a stack) says five
    assert well.estimate == sum(size // DEPTH for size in sizes.values())
    assert well.itemsize == 2


def _archive_of(tmp_path: Path, members) -> tuple[Path, dict]:
    """An archive holding *members* (``(name, array)``, an array of more than two dimensions written as a stack), in
    that order."""
    archive = tmp_path / "A01.zip"
    sizes = {}
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as zf:
        for name, array in members:
            buffer = io.BytesIO()
            if array.ndim > 2:
                write_stack(buffer, array, z_step_um=None)
            else:
                imwrite(buffer, array)
            zf.writestr(name, buffer.getvalue())
            sizes[name] = len(buffer.getvalue())
    return archive, sizes


def test_a_well_is_sized_by_its_widest_channel_not_by_its_first_member(tmp_path):
    """An 8-bit 2-D brightfield first in the archive beside 16-bit fluorescence stacks: the first member's header alone
    says one byte a pixel; one member of each channel says two."""
    phase = (_stack(0)[0] // 256).astype(np.uint8)
    archive, sizes = _archive_of(tmp_path, [("A01_T0_f0_phase.tif", phase), ("A01_T0_f0_gfp.tif", _stack(1))])
    assert phase.dtype == np.uint8 and _stack(1).dtype == np.uint16
    alone = tiles.WellTiles(archive, "A01", list(sizes), budget=10 ** 9, network=False)
    probed = tiles.WellTiles(archive, "A01", list(sizes), budget=10 ** 9, network=False,
                             probes=["A01_T0_f0_phase.tif", "A01_T0_f0_gfp.tif"])
    assert (alone.itemsize, probed.itemsize) == (1, 2)
    assert probed.planes == 1                                   # the page count is still the first member's


def test_the_summary_names_the_range_when_stacks_differ_in_depth(tmp_path):
    """Two stacked channels of 5 and 11 planes beside a 2-D one first in the archive."""
    deep = np.stack([_stack(1)[0]] * 11)
    archive, sizes = _archive_of(tmp_path, [("A01_T0_f0_phase.tif", _stack(0)[0]), ("A01_T0_f0_gfp.tif", _stack(1)),
                                            ("A01_T0_f0_rfp.tif", deep)])
    planes = {"A01_T0_f0_phase.tif": 1, "A01_T0_f0_gfp.tif": DEPTH, "A01_T0_f0_rfp.tif": 11}
    well = tiles.WellTiles(archive, "A01", list(sizes), budget=10 ** 9, network=False, planes=planes)
    assert f"(each a reduction of {DEPTH} to 11 planes)" in well.summary()


def test_a_stack_named_by_the_record_is_summarised_when_a_two_d_member_comes_first(tmp_path):
    archive, sizes = _archive_of(tmp_path, [("A01_T0_f0_phase.tif", _stack(0)[0]), ("A01_T0_f0_gfp.tif", _stack(1))])
    well = tiles.WellTiles(archive, "A01", list(sizes), budget=10 ** 9, network=False,
                           planes={"A01_T0_f0_phase.tif": 1, "A01_T0_f0_gfp.tif": DEPTH})
    assert f"(each a reduction of {DEPTH} planes)" in well.summary()


def test_a_first_member_that_is_not_a_tiff_is_warned_about_and_counted_as_single_planes(tmp_path, caplog):
    archive = tmp_path / "A01.zip"
    junk = b"not a tiff at all"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("A01_T0_f0_phase.tif", junk)
    with caplog.at_level(logging.WARNING, logger="process_microscopy"):
        well = tiles.WellTiles(archive, "A01", ["A01_T0_f0_phase.tif"], budget=10 ** 9, network=False)
    assert [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING] == [
        "A01.zip: A01_T0_f0_phase.tif could not be read as a stack to size the tile cache; its tiles are counted as "
        "single planes"]
    assert well.planes == 1 and well.estimate == len(junk) and well.itemsize == 2
