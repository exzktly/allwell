"""The two public archives, and what the application's focus score does on the CHO stacks (the public-data lane).

Two kinds of test live here. The archive checks read the archives with ``zipfile`` and ``tifffile`` directly, never
the app's readers, so a failure means the dataset (or the cache) is not what the recorded sizes and checksums say it is.
The best-focus test reads the same archive and then scores each frame with ``pipeline.zstack.best_focus_index``, so
its failure means the score no longer picks the sharpest plane on real data (or the data changed): look at the
score first when the archive checks still pass.
Each test asks ``tests/_public_data.require`` for its archive: a cache hit touches no network, a miss fetches it
once, and a refused fetch skips the test with the reason (or fails it under ``ALLWELL_PUBLIC_DATA_REQUIRED=1``).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile

import pytest
import tifffile

from tests._public_data import extract, require


def _numbered(names, folder):
    """The ``t###.tif`` members directly under *folder*, sorted."""
    pattern = re.compile(rf"^{re.escape(folder)}/t\d{{3}}\.tif$")
    return sorted(n for n in names if pattern.match(n))


def test_the_cho_archive_is_the_one_section_4a_describes(tmp_path):
    archive = require("cho")
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
    for sequence in ("01", "02"):
        found = _numbered(names, f"Fluo-N3DH-CHO/{sequence}")
        assert [n.rsplit("/", 1)[1] for n in found] == [f"t{i:03d}.tif" for i in range(92)], sequence
    for sequence in ("01", "02"):
        seg = [n for n in names if re.match(rf"^Fluo-N3DH-CHO/{sequence}_ST/SEG/man_seg\d+\.tif$", n)]
        assert len(seg) == 92, f"{sequence}_ST/SEG holds {len(seg)} silver-truth stacks, the dataset's record says 92"

    (first,) = extract(archive, ["Fluo-N3DH-CHO/01/t000.tif"], tmp_path)
    with tifffile.TiffFile(first) as tif:
        assert len(tif.pages) == 5
        page = tif.pages[0]
        assert page.shape == (443, 512)
        assert str(page.dtype) == "uint8"
        assert page.compression == tifffile.TIFF.COMPRESSION.LZW
        assert tif.series[0].axes == "IYX", "a bare multi-page TIF carries no Z axis: that is what H1/S1 must resolve"


def test_the_tubhiswt_archive_is_the_one_section_4a_describes(tmp_path):
    archive = require("tubhiswt")
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
    members = [n for n in names if n.endswith(".ome.tif")]
    assert len(members) == 86
    expected = {f"tubhiswt-4D/tubhiswt_C{c}_TP{t}.ome.tif" for c in (0, 1) for t in range(43)}
    assert set(members) == expected

    (first,) = extract(archive, ["tubhiswt-4D/tubhiswt_C0_TP0.ome.tif"], tmp_path)
    with tifffile.TiffFile(first) as tif:
        assert len(tif.pages) == 10
        assert tif.pages[0].shape == (512, 512)
        assert str(tif.pages[0].dtype) == "uint8"
        # Read the XML, not tif.series: with one of 86 files extracted the series would report the others missing.
        (pixels,) = [e for e in ET.fromstring(tif.ome_metadata).iter() if e.tag.endswith("}Pixels")]
    sizes = {k: pixels.get(k) for k in ("SizeC", "SizeT", "SizeZ", "SizeX", "SizeY")}
    assert sizes == {"SizeC": "2", "SizeT": "43", "SizeZ": "10", "SizeX": "512", "SizeY": "512"}


def test_extract_takes_only_the_members_it_is_asked_for(tmp_path):
    archive = require("tubhiswt")
    (only,) = extract(archive, ["tubhiswt-4D/tubhiswt_C1_TP42.ome.tif"], tmp_path)
    assert [p.name for p in tmp_path.rglob("*") if p.is_file()] == [only.name] == ["tubhiswt_C1_TP42.ome.tif"]
    with pytest.raises(KeyError):
        extract(archive, ["tubhiswt-4D/no-such-member.ome.tif"], tmp_path)


def _cho_focus_frames(floor):
    """The 20 CHO frames (sequences 01 and 02, t000-t009) as float stacks with ``floor`` grey levels removed."""
    import numpy as np

    archive = require("cho")
    members = [f"Fluo-N3DH-CHO/{seq}/t{t:03d}.tif" for seq in ("01", "02") for t in range(10)]
    with zipfile.ZipFile(archive) as z:
        for name in members:
            with z.open(name) as handle, tifffile.TiffFile(handle) as tif:
                stack = tif.asarray().astype(np.float64)
            yield name, np.clip(stack - floor, 0, None)


@pytest.mark.parametrize("floor", [0, 5])
def test_best_focus_picks_the_sharpest_cho_plane_with_the_floor_kept_and_removed(floor):
    """Plane 0 is the one the cell-outline measure rates sharpest; the old variance score picked the dim last plane 9 of 10 times."""
    from pipeline import zstack

    picks = [zstack.best_focus_index(stack, list(range(stack.shape[0]))) for _, stack in _cho_focus_frames(floor)]
    assert len(picks) == 20
    assert sum(p == 0 for p in picks) >= 19, picks
