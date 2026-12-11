"""Z stacks in the converters' shared code: the stack member writer, the Z choice, and the resume signature.

Qt-free; no full app. The marker tests are the ones that matter: the Z choice decides which archives a
converter writes under the *same filenames*, so a resume across two choices stitches one plate out of two
treatments with nothing on disk to say so.
"""

from __future__ import annotations

import importlib
import io
import zipfile

import numpy as np
import pytest
import tifffile

from datasets.core import convert_marker
from pipeline import zstack
from pipeline.explode_common import (
    Z_IMPORT_CHOICES,
    encode_stack,
    encode_tiff,
    resolve_z_import,
)

TOOLS = ("nd2", "czi", "ome")


def test_encode_stack_of_one_plane_is_byte_identical_to_encode_tiff():
    plane = (np.arange(48, dtype=np.uint16).reshape(6, 8) * 37) % 1000
    expected = encode_tiff(plane)
    assert encode_stack(plane) == expected
    assert encode_stack(plane[None]) == expected


def test_encode_stack_writes_every_plane_in_order():
    stack = np.stack([np.full((5, 7), k * 100 + 7, dtype=np.uint16) for k in range(11)])
    data = encode_stack(stack, z_step_um=0.5)
    path = io.BytesIO(data)
    assert zstack.page_count(path) == 11
    back = zstack.read_stack(io.BytesIO(data))
    assert back.shape == (11, 5, 7)
    for k in range(11):
        assert int(back[k, 0, 0]) == k * 100 + 7, f"plane {k} came back as {int(back[k, 0, 0])}"
    # Not a planar-RGB page: three or four planes are the shape tifffile mis-stores by default.
    three = encode_stack(stack[:3])
    with tifffile.TiffFile(io.BytesIO(three)) as tif:
        assert len(tif.pages) == 3
        assert tif.pages[0].photometric == tifffile.PHOTOMETRIC.MINISBLACK


def test_encode_stack_records_the_original_plane_indices():
    stack = np.stack([np.full((4, 4), k, dtype=np.uint16) for k in range(3)])
    data = encode_stack(stack, z_step_um=1.0, plane_indices=[0, 2, 5])
    with tifffile.TiffFile(io.BytesIO(data)) as tif:
        assert tif.shaped_metadata[0]["plane_indices"] == [0, 2, 5]


def test_resolve_z_import():
    assert resolve_z_import(None, 11) == "kept"
    assert resolve_z_import(None, 1) is None
    assert resolve_z_import(None, 2) == "kept"
    assert resolve_z_import("kept", 1) == "kept"
    assert resolve_z_import("max_projection", 11) == "max_projection"
    assert resolve_z_import("kept", 11) == "kept"
    assert Z_IMPORT_CHOICES == ("kept", "max_projection")
    with pytest.raises(ValueError):
        resolve_z_import("sum", 11)


def test_the_omitted_values_are_the_legacy_ones():
    assert convert_marker.OMITTED_AT["z_import"] == (None, "max_projection")
    assert convert_marker.OMITTED_AT["timepoint_subset"] == ((),)


# ── the resume signature, in each tool ───────────────────────────────────────

def _tool(name):
    return importlib.import_module(f"datasets.{name}_import.{name}_import_compute")


def _params(tool, **kw):
    if tool.__name__.startswith("datasets.ome"):
        return tool.ConversionParams(grid_rows=1, grid_cols=2, **kw)
    return tool.ConversionParams(**kw)


def _legacy_marker_dest(tmp_path, name, monkeypatch):
    """A destination holding one converted well and the in-progress marker the code
    wrote before ``z_import`` existed (the key filtered out of the mapping fields)."""
    tool = _tool(name)
    src = tmp_path / f"src.{'ome.tif' if name == 'ome' else name}"
    src.write_bytes(b"not read: only stat'ed")
    dest = tmp_path / "dataset"
    (dest / "in").mkdir(parents=True)
    with zipfile.ZipFile(dest / "in" / "A01.zip", "w") as zf:
        zf.writestr("a.tif", b"x")
    with monkeypatch.context() as m:
        m.setattr(tool, "_MAPPING_FIELDS",
                  tuple(f for f in tool._MAPPING_FIELDS if f != "z_import"))
        tool.write_run_marker(dest, src, _params(tool))
    assert "z_import" not in tool.read_run_marker(dest)
    return tool, src, dest


@pytest.mark.parametrize("name", TOOLS)
def test_an_old_marker_matches_a_projecting_run(tmp_path, monkeypatch, name):
    tool, src, dest = _legacy_marker_dest(tmp_path, name, monkeypatch)
    state = tool.resume_state(dest, src, _params(tool, z_import="max_projection"))
    assert state.resumable and not state.mismatched, (
        f"{name}: an old marker did not resume a run that projects, which is what it meant")


@pytest.mark.parametrize("name", TOOLS)
def test_an_old_marker_matches_a_two_d_run(tmp_path, monkeypatch, name):
    tool, src, dest = _legacy_marker_dest(tmp_path, name, monkeypatch)
    state = tool.resume_state(dest, src, _params(tool, z_import=None))
    assert state.resumable and not state.mismatched


@pytest.mark.parametrize("name", TOOLS)
def test_a_kept_run_does_not_resume_a_projected_one(tmp_path, monkeypatch, name):
    tool, src, dest = _legacy_marker_dest(tmp_path, name, monkeypatch)
    state = tool.resume_state(dest, src, _params(tool, z_import="kept"))
    assert state.mismatched and not state.resumable, (
        f"{name}: an old (projected) marker resumed a kept run, so half the plate would be "
        "projected and half kept under one set of filenames")


@pytest.mark.parametrize("name", TOOLS)
def test_a_kept_marker_records_the_key_and_refuses_a_projecting_run(tmp_path, name):
    tool = _tool(name)
    src = tmp_path / "src.bin"
    src.write_bytes(b"x")
    dest = tmp_path / "dataset"
    (dest / "in").mkdir(parents=True)
    with zipfile.ZipFile(dest / "in" / "A01.zip", "w") as zf:
        zf.writestr("a.tif", b"x")
    tool.write_run_marker(dest, src, _params(tool, z_import="kept"))
    assert tool.read_run_marker(dest)["z_import"] == "kept"
    assert tool.resume_state(dest, src, _params(tool, z_import="kept")).resumable
    assert tool.resume_state(dest, src, _params(tool, z_import="max_projection")).mismatched
