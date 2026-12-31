"""The Z-plane plan of the three converters: stride and pick, the form's problems, the resume signature and the record.

Qt-free; no full app. ``plane_plan`` is the rule (the pick narrows first, the stride thins within it, the first is
always kept, indices are never renumbered); the converter tests then drive the real exploders on stacked fixtures
whose planes each carry their own number, so a plane read from the wrong place is a different value, and read the
members and ``acquisition.json`` back: the plan is only worth what reaches the archive and the record.
"""

from __future__ import annotations

import importlib
import io
import zipfile

import numpy as np
import pytest
import tifffile

from datasets.core import convert_marker
from pipeline.explode_common import kept_planes_note, plane_plan
from util.acquisition_record import effective_z_step, read_record_file

TOOLS = ("nd2", "czi", "ome")


def test_plane_plan_cases():
    cases = [
        ((11, 1, ()), list(range(11))),
        ((11, 2, ()), [0, 2, 4, 6, 8, 10]),
        ((11, 2, (1, 2, 3, 4)), [1, 3]),
        ((11, 1, (4, 2)), [2, 4]),
        ((11, 3, (10, 5, 0)), [0]),
        ((1, 4, ()), [0]),
    ]
    for args, expected in cases:
        got = plane_plan(*args)
        assert got == expected, f"plane_plan{args} == {got}, expected {expected}"


def test_an_unheld_plane_is_refused_by_number():
    with pytest.raises(ValueError) as excinfo:
        plane_plan(11, 1, (11,))
    text = str(excinfo.value)
    assert text == ("The Z-planes to convert include 12, which this source does not hold. It has planes 1 to 11. "
                    "Clear the selection to convert every plane.")


def test_a_stride_below_one_is_refused():
    with pytest.raises(ValueError, match="stride must be 1 or more; got 0"):
        plane_plan(5, 0, ())


def test_effective_step():
    assert effective_z_step(0.5, [0, 2, 4]) == (1.0, None)
    assert effective_z_step(0.3, [0, 3, 6]) == (0.9, None)          # not 0.8999999999999999
    step, reason = effective_z_step(0.5, [0, 1, 4])
    assert step is None and reason == "the kept planes are not evenly spaced (planes 1 to 2, 5)"
    assert effective_z_step(0.5, [3]) == (None, "one plane kept")
    assert effective_z_step(None, [0, 2]) == (None, "the source states no Z step")
    assert effective_z_step(0.5, None) == (0.5, None)


def test_the_note_names_plane_numbers():
    assert kept_planes_note(11, 1, 0, list(range(11))) == ""
    assert kept_planes_note(11, 1, 0, None) == ""
    assert kept_planes_note(11, 2, 0, [0, 2, 4, 6, 8, 10]) == " (every 2nd of 11: planes 1, 3, 5, 7, 9, 11)"
    assert kept_planes_note(11, 1, 4, [1, 2, 3, 4]) == " (4 of 11 picked: planes 2 to 5)"
    assert kept_planes_note(11, 2, 4, [1, 3]) == " (every 2nd of 4 picked of 11: planes 2, 4)"


# ── the form ────────────────────────────────────────────────────────────────

def _tool(name):
    return importlib.import_module(f"datasets.{name}_import.{name}_import_compute")


@pytest.mark.parametrize("name", TOOLS)
def test_the_form_states_both_problems(name):
    tool = _tool(name)
    stride_sentence = "Keep every nth Z-plane must be a positive whole number, or blank to keep every plane."
    ticked_sentence = "Tick at least one Z-plane to convert."
    assert tool.RawFields(z_import="kept", z_plane_stride="0").problems() == [stride_sentence]
    assert tool.RawFields(z_import="kept", z_plane_stride="x").problems() == [stride_sentence]
    assert tool.RawFields(z_import="kept", z_planes_ticked=False).problems() == [ticked_sentence]
    # A source of one plane offers neither control, so neither can refuse.
    assert tool.RawFields(z_import=None, z_plane_stride="0", z_planes_ticked=False).problems() == []
    params = tool.RawFields(z_import="kept", z_plane_stride="3", z_plane_indices=(1, 4)).to_params()
    assert (params.z_plane_stride, params.z_plane_indices) == (3, (1, 4))
    assert tool.RawFields(z_import="kept").to_params().z_plane_stride == 1


# ── the resume signature ────────────────────────────────────────────────────

def _params(tool, **kw):
    if tool.__name__.startswith("datasets.ome"):
        return tool.ConversionParams(grid_rows=1, grid_cols=2, **kw)
    return tool.ConversionParams(**kw)


def _legacy_marker_dest(tmp_path, name, monkeypatch):
    """A folder holding one well and the in-progress marker written before the plane plan existed."""
    tool = _tool(name)
    src = tmp_path / f"src.{'ome.tif' if name == 'ome' else name}"
    src.write_bytes(b"not read: only stat'ed")
    dest = tmp_path / "dataset"
    (dest / "in").mkdir(parents=True)
    with zipfile.ZipFile(dest / "in" / "A01.zip", "w") as zf:
        zf.writestr("a.tif", b"x")
    old = ("z_plane_stride", "z_plane_indices")
    with monkeypatch.context() as m:
        m.setattr(tool, "_MAPPING_FIELDS", tuple(f for f in tool._MAPPING_FIELDS if f not in old))
        tool.write_run_marker(dest, src, _params(tool, z_import="kept"))
    marker = tool.read_run_marker(dest)
    assert not any(key in marker for key in old)
    return tool, src, dest


def test_the_two_new_keys_are_omitted_at_their_defaults():
    assert convert_marker.OMITTED_AT["z_plane_stride"] == (1,)
    assert convert_marker.OMITTED_AT["z_plane_indices"] == ((),)


@pytest.mark.parametrize("name", TOOLS)
def test_default_plane_settings_resume_an_old_marker(tmp_path, monkeypatch, name):
    tool, src, dest = _legacy_marker_dest(tmp_path, name, monkeypatch)
    state = tool.resume_state(dest, src, _params(tool, z_import="kept"))
    assert state.resumable and not state.mismatched, (
        f"{name}: a marker written before the plane plan did not resume a run that keeps every plane")
    written = convert_marker.mapping_signature(src, _params(tool, z_import="kept"), tool._MAPPING_FIELDS)
    assert "z_plane_stride" not in written and "z_plane_indices" not in written


@pytest.mark.parametrize("name", TOOLS)
@pytest.mark.parametrize("change", [{"z_plane_stride": 2}, {"z_plane_indices": (0, 3)}],
                         ids=["stride", "pick"])
def test_a_plane_pick_does_not_resume_an_unpicked_run(tmp_path, monkeypatch, name, change):
    tool, src, dest = _legacy_marker_dest(tmp_path, name, monkeypatch)
    state = tool.resume_state(dest, src, _params(tool, z_import="kept", **change))
    assert not state.resumable, (
        f"{name}: a run keeping only some planes resumed a folder written with every plane ({change})")
    assert state.mismatched


# ── a source of one plane drops what a stacked source's form left behind ────

def test_resolved_params_drops_a_stride_on_a_flat_source():
    from datasets.nd2_import.nd2_import_compute import ConversionParams, resolved_params
    from pipeline.nd2_read import Nd2Layout

    flat = Nd2Layout()
    flat.size_z = 1
    got = resolved_params(ConversionParams(z_plane_stride=3, z_plane_indices=(2,)), flat)
    assert (got.z_plane_stride, got.z_plane_indices) == (1, ())
    deep = Nd2Layout()
    deep.size_z = 5
    got = resolved_params(ConversionParams(z_plane_stride=3, z_plane_indices=(2,)), deep)
    assert (got.z_plane_stride, got.z_plane_indices) == (3, (2,))


# ── ND2 ─────────────────────────────────────────────────────────────────────

def _nd2_pages(data: bytes):
    with tifffile.TiffFile(io.BytesIO(data)) as tif:
        return [p.asarray() for p in tif.pages], (tif.shaped_metadata[0] if tif.is_shaped else {})


def _record_meta(out_in) -> dict:
    return next(iter(read_record_file(out_in / "acquisition.json")["timepoints"].values()))


def _nd2_run(tmp_path, monkeypatch, *, n_z=6, step=0.3, **plan):
    pytest.importorskip("nd2")
    import pipeline.nd2_read as nd2_read
    from pipeline.nd2_explode import explode_nd2
    from tests._nd2_fixture import write_nd2

    src = write_nd2(tmp_path / "Stack.nd2", n_pos=2, n_t=2, n_c=2, n_z=n_z, well_names=["B02", "B02"],
                    channel_names=["DAPI", "GFP"], loop_order="PTZ")
    real = nd2_read.read_stage_calibration

    def with_step(path):
        stages, pixel, _none = real(path)
        return stages, pixel, step

    # The fixture writes no Z calibration; a step of 0.3 um (never 1.0, which a stride-blind record would
    # equal at stride 1) is what the source "states".
    monkeypatch.setattr(nd2_read, "read_stage_calibration", with_step)
    out = tmp_path / "out"
    logs: list[str] = []
    result = explode_nd2(src, out, experiment="E", log_fn=logs.append, **plan)
    return out, result, "".join(logs)


def test_nd2_keeps_only_the_picked_planes_with_their_indices(tmp_path, monkeypatch):
    from tests._nd2_fixture import plate_value

    out, result, log = _nd2_run(tmp_path, monkeypatch, z_plane_stride=2)
    with zipfile.ZipFile(out / "B02.zip") as zf:
        names = zf.namelist()
        assert len(names) == 8
        for name in names:
            pages, meta = _nd2_pages(zf.read(name))
            assert len(pages) == 3, f"{name} holds {len(pages)} planes, expected 3 (source planes 0, 2, 4)"
            f, t = int(name.split("_f")[1].split("_")[0]), int(name.rsplit("_t", 1)[1].split(".")[0])
            c = ("DAPI", "GFP").index(name.split("_")[1])
            for page, z in zip(pages, (0, 2, 4)):
                assert (page == plate_value(f, t, c, z)).all(), f"{name}: expected source plane {z}"
            assert meta["plane_indices"] == [0, 2, 4]
    assert result.z_planes == 3
    assert "(every 2nd of 6: planes 1, 3, 5)" in log
    record = _record_meta(out)
    assert record["z_plane_indices_kept"] == [0, 2, 4]
    assert record["z_planes"] == 6
    assert record["z_step_acquired_um"] == pytest.approx(0.3)
    assert record["z_step_um"] == pytest.approx(0.6), (
        f"the record states the step between stored planes as {record['z_step_um']}, not 2 x 0.3")
    assert record["z_step_reason"] is None


def test_nd2_a_pick_is_thinned_from_its_first_member(tmp_path, monkeypatch):
    from tests._nd2_fixture import plate_value

    out, _result, _log = _nd2_run(tmp_path, monkeypatch, z_plane_stride=2, z_plane_indices=(1, 2, 3, 4))
    with zipfile.ZipFile(out / "B02.zip") as zf:
        name = next(n for n in zf.namelist() if n.endswith("_DAPI_B02_f0_t0.tif"))
        pages, meta = _nd2_pages(zf.read(name))
    assert [int(p.flat[0]) for p in pages] == [plate_value(0, 0, 0, 1), plate_value(0, 0, 0, 3)]
    assert meta["plane_indices"] == [1, 3]
    assert _record_meta(out)["z_plane_indices_kept"] == [1, 3]


def test_nd2_an_uneven_pick_leaves_the_step_undefined_and_says_why(tmp_path, monkeypatch):
    out, _result, _log = _nd2_run(tmp_path, monkeypatch, z_plane_indices=(0, 1, 4))
    record = _record_meta(out)
    assert record["z_plane_indices_kept"] == [0, 1, 4]
    assert record["z_step_um"] is None
    assert record["z_step_reason"] == "the kept planes are not evenly spaced (planes 1 to 2, 5)"
    assert record["z_step_acquired_um"] == pytest.approx(0.3)


def test_nd2_a_projection_is_the_maximum_of_the_planes_kept(tmp_path, monkeypatch):
    from tests._nd2_fixture import plate_value

    out, _result, _log = _nd2_run(tmp_path, monkeypatch, z_import="max_projection", z_plane_indices=(0, 1, 2))
    with zipfile.ZipFile(out / "B02.zip") as zf:
        name = next(n for n in zf.namelist() if n.endswith("_GFP_B02_f1_t1.tif"))
        pages, _meta = _nd2_pages(zf.read(name))
    assert len(pages) == 1
    assert (pages[0] == plate_value(1, 1, 1, 2)).all(), "the maximum over planes 1 to 3 is plane 3's value"
    record = _record_meta(out)
    assert record["z_plane_indices_kept"] == [0, 1, 2]
    assert record["z_step_um"] == pytest.approx(0.3)      # nothing is stored at a spacing: the source's stands


def test_nd2_every_plane_kept_writes_the_bytes_it_always_did(tmp_path, monkeypatch):
    out, _result, log = _nd2_run(tmp_path, monkeypatch, z_plane_stride=1, z_plane_indices=())
    assert "6 Z-planes kept" in log and "(every" not in log and "(planes" not in log and "picked" not in log
    pages, meta = _nd2_pages(zipfile.ZipFile(out / "B02.zip").read("E_DAPI_B02_f0_t0.tif"))
    assert len(pages) == 6 and "plane_indices" not in meta
    assert _record_meta(out)["z_plane_indices_kept"] is None
    assert _record_meta(out)["z_step_um"] == pytest.approx(0.3)


def test_nd2_the_plan_refuses_a_plane_the_stack_lacks_before_writing(tmp_path):
    pytest.importorskip("nd2")
    from datasets.nd2_import.nd2_import_compute import ConversionParams, Nd2ImportError, plan_conversion
    from pipeline.nd2_explode import explode_nd2
    from datasets.nd2_import.nd2_import_compute import read_source
    from tests._nd2_fixture import write_nd2

    src = write_nd2(tmp_path / "S.nd2", n_pos=2, n_t=1, n_z=6, well_names=["B02", "B02"], loop_order="PTZ")
    layout = read_source(src)
    with pytest.raises(Nd2ImportError) as excinfo:
        plan_conversion(layout, ConversionParams(z_plane_indices=(6,)))
    assert "include 7" in str(excinfo.value) and "planes 1 to 6" in str(excinfo.value)
    with pytest.raises(ValueError, match="include 7"):
        explode_nd2(src, tmp_path / "out", z_plane_indices=(6,))
    assert not (tmp_path / "out" / "B02.zip").exists()
    plan_conversion(layout, ConversionParams(z_plane_stride=2, z_plane_indices=(0, 5)))


# ── CZI ─────────────────────────────────────────────────────────────────────

def _czi_two_channel_source(tmp_path, depths):
    from tests._czi_fixture import Tile, plate_metadata_xml, write_czi
    from tests.test_zstack_acquisition_record import _scaling_xml

    xml = plate_metadata_xml(scene_wells={0: "A01"}, channels=["GFP", "RFP"][:len(depths)])
    xml = xml.replace("</Metadata>", _scaling_xml("3e-7").split("<Metadata>")[1].split("</Metadata>")[0]
                      + "</Metadata>")
    tiles = [Tile(np.full((3, 4), 10 * c + k, "uint16"), c=c, z=k)
             for c, depth in enumerate(depths) for k in range(depth)]
    return write_czi(tmp_path / "stack.czi", tiles, xml=xml)


def test_czi_a_pick_that_empties_a_channel_is_refused(tmp_path):
    from datasets.czi_import.czi_import_compute import ConversionParams, CziImportError, plan_conversion
    from pipeline.czi_explode import explode_czi
    from pipeline.czi_set import read_czi_set

    src = _czi_two_channel_source(tmp_path, [4, 6])
    sentence = "GFP holds planes 1 to 4 only; none of the ticked planes (planes 5 to 6) are in it."
    with pytest.raises(CziImportError) as excinfo:
        plan_conversion(read_czi_set(src), ConversionParams(z_plane_indices=(4, 5)))
    assert str(excinfo.value) == sentence
    with pytest.raises(ValueError) as run:
        explode_czi(src, tmp_path / "out" / "in", workers=1, z_plane_indices=(4, 5))
    assert str(run.value) == sentence
    assert not list((tmp_path / "out").glob("**/*.zip"))
    # A pick GFP does hold is fine, and a stride never empties a channel.
    plan_conversion(read_czi_set(src), ConversionParams(z_plane_indices=(2, 5)))
    plan_conversion(read_czi_set(src), ConversionParams(z_plane_stride=3))


def test_czi_stride_thins_a_stack_and_leaves_a_one_plane_channel_whole(tmp_path):
    from pipeline.czi_explode import explode_czi

    src = _czi_two_channel_source(tmp_path, [4, 1])
    logs: list[str] = []
    result = explode_czi(src, tmp_path / "out" / "in", workers=1, z_plane_stride=2, log_fn=logs.append)
    with zipfile.ZipFile(tmp_path / "out" / "in" / "A01.zip") as zf:
        by_channel = {n.split("_")[1]: zf.read(n) for n in zf.namelist()}
    pages, meta = _nd2_pages(by_channel["GFP"])
    assert [int(p.flat[0]) for p in pages] == [0, 2], "GFP keeps source planes 1 and 3 (values 0 and 2)"
    assert meta["plane_indices"] == [0, 2]
    flat_pages, flat_meta = _nd2_pages(by_channel["RFP"])
    assert len(flat_pages) == 1 and int(flat_pages[0].flat[0]) == 10 and "plane_indices" not in flat_meta
    assert result.z_planes == 2 and result.z_short == {}, "a thinned stack is not a short stack"
    text = "".join(logs)
    assert "(every 2nd of 4: planes 1, 3)" in text and "RFP has one plane and is kept whole" in text
    meta = _record_meta(tmp_path / "out" / "in")
    assert meta["z_plane_indices_kept"] == [0, 2]
    assert meta["z_step_acquired_um"] == pytest.approx(0.3)
    assert meta["z_step_um"] == pytest.approx(0.6)


def test_czi_a_projection_is_over_the_planes_kept(tmp_path):
    from pipeline.czi_explode import explode_czi

    src = _czi_two_channel_source(tmp_path, [4, 1])
    explode_czi(src, tmp_path / "out" / "in", workers=1, z_import="max_projection", z_plane_indices=(0, 1))
    with zipfile.ZipFile(tmp_path / "out" / "in" / "A01.zip") as zf:
        gfp = next(n for n in zf.namelist() if "_GFP_" in n)
        pages, _meta = _nd2_pages(zf.read(gfp))
    assert len(pages) == 1 and int(pages[0].flat[0]) == 1, "the maximum of planes 1 and 2 (values 0, 1) is 1"
    assert _record_meta(tmp_path / "out" / "in")["z_plane_indices_kept"] == [0, 1]


# ── OME ─────────────────────────────────────────────────────────────────────

def test_ome_each_position_is_thinned_for_its_own_depth(tmp_path):
    from pipeline.ome_explode import explode_ome_tiff
    from tests.test_zstack_ome_convert import _value, _write_multi

    src = _write_multi(tmp_path / "s.ome.tif", depths=(5, 4), n_t=1)
    out = tmp_path / "out"
    explode_ome_tiff(src, out, grid_rows=1, grid_cols=1, fovs_per_well=2, experiment="E", z_plane_stride=2)
    with zipfile.ZipFile(out / "A01.zip") as zf:
        deep, deep_meta = _nd2_pages(zf.read("E_DAPI_A01_f0_t0.tif"))
        shallow, shallow_meta = _nd2_pages(zf.read("E_DAPI_A01_f1_t0.tif"))
    assert [int(p.flat[0]) for p in deep] == [_value(0, 0, z) for z in (0, 2, 4)]
    assert [int(p.flat[0]) for p in shallow] == [_value(10, 0, z) for z in (0, 2)]
    assert deep_meta["plane_indices"] == [0, 2, 4] and shallow_meta["plane_indices"] == [0, 2]


def test_ome_a_pick_a_stacked_position_lacks_is_refused_naming_the_image(tmp_path):
    from datasets.ome_import.ome_import_compute import ConversionParams, OmeImportError, plan_conversion
    from pipeline.ome_explode import explode_ome_tiff, read_ome_layout
    from tests.test_zstack_ome_convert import _write_multi

    src = _write_multi(tmp_path / "s.ome.tif", depths=(5, 3), n_t=1)
    sentence = ("The Z-planes to convert include 5, which image 2 does not hold: it has planes 1 to 3 "
                "(the deepest image has 1 to 5). Clear the selection to convert every plane.")
    params = ConversionParams(grid_rows=1, grid_cols=1, fovs_per_well=2, z_plane_indices=(4,))
    with pytest.raises(OmeImportError) as excinfo:
        plan_conversion(read_ome_layout(src), params)
    assert str(excinfo.value) == sentence
    with pytest.raises(ValueError) as run:
        explode_ome_tiff(src, tmp_path / "out", grid_rows=1, grid_cols=1, experiment="e", fovs_per_well=2, z_plane_indices=(4,))
    assert str(run.value) == sentence
    assert not (tmp_path / "out" / "A01.zip").exists()


def _ome_record(tmp_path, monkeypatch, depths, *, step=0.3, **kw):
    """Run an OME conversion of positions with these *depths*; return ``(timepoint record, log)``.

    The fixture's XML states no Z step, so ``tile_source`` is wrapped to state *step* (never 1.0 um) and each
    position's own depth, as a calibrated file would.
    """
    import dataclasses

    import pipeline.ome_acquisition as ome_acquisition
    from pipeline.ome_explode import explode_ome_tiff
    from tests.test_zstack_ome_convert import _write_multi

    real = ome_acquisition.tile_source
    monkeypatch.setattr(ome_acquisition, "tile_source", lambda sources, image, the_t: dataclasses.replace(
        real(sources, image, the_t), z_step_um=step, z_planes=depths[image]))
    src = _write_multi(tmp_path / "s.ome.tif", depths=depths, n_t=1)
    out = tmp_path / "out"
    logs: list[str] = []
    explode_ome_tiff(src, out, grid_rows=1, grid_cols=1, fovs_per_well=len(depths), experiment="E",
                     log_fn=logs.append, **kw)
    return _record_meta(out), "".join(logs)


def test_ome_uniform_depth_stride_is_recorded_with_its_effective_step(tmp_path, monkeypatch):
    meta, log = _ome_record(tmp_path, monkeypatch, (5, 5), z_plane_stride=2)
    assert meta["z_plane_indices_kept"] == [0, 2, 4]
    assert meta["z_step_acquired_um"] == pytest.approx(0.3)
    assert meta["z_step_um"] == pytest.approx(0.6) and meta["z_step_reason"] is None
    assert "(every 2nd of 5: planes 1, 3, 5)" in log


def test_ome_ragged_stride_records_the_deepest_positions_cut(tmp_path, monkeypatch):
    meta, _log = _ome_record(tmp_path, monkeypatch, (5, 4), z_plane_stride=2)
    assert meta["z_plane_indices_kept"] == [0, 2, 4], "a cut must never be recorded as every plane"
    assert meta["z_step_um"] == pytest.approx(0.6) and meta["z_step_reason"] is None


def test_ome_ragged_pick_records_the_cut_not_the_shallow_positions_none(tmp_path, monkeypatch):
    meta, _log = _ome_record(tmp_path, monkeypatch, (5, 3), z_plane_indices=(0, 1, 2))
    assert meta["z_plane_indices_kept"] == [0, 1, 2]
    assert meta["z_step_um"] == pytest.approx(0.3) and meta["z_step_reason"] is None


def test_ome_ragged_projection_records_the_planes_projected(tmp_path, monkeypatch):
    meta, _log = _ome_record(tmp_path, monkeypatch, (5, 4), z_plane_stride=2, z_import="max_projection")
    assert meta["z_import"] == "max_projection"
    assert meta["z_plane_indices_kept"] == [0, 2, 4]
    assert meta["z_step_um"] == pytest.approx(0.3) and meta["z_step_reason"] is None


# ── what is read, and what is counted ───────────────────────────────────────

def test_nd2_reads_only_the_kept_frames(tmp_path, monkeypatch):
    pytest.importorskip("nd2")
    from pipeline.nd2_read import Nd2Reader

    seen: list[int] = []
    real = Nd2Reader._read_z_plane

    def spy(self, position, t, z, channel):
        seen.append(z)
        return real(self, position, t, z, channel)

    monkeypatch.setattr(Nd2Reader, "_read_z_plane", spy)
    _nd2_run(tmp_path, monkeypatch, z_plane_stride=2)
    assert seen and set(seen) == {0, 2, 4}, f"read Z indices {sorted(set(seen))}, expected only 0, 2, 4"


def test_czi_records_the_depth_of_each_channel_after_the_cut(tmp_path):
    from pipeline.czi_explode import explode_czi

    src = _czi_two_channel_source(tmp_path, [4, 1])
    result = explode_czi(src, tmp_path / "out" / "in", workers=1, z_plane_stride=2)
    assert result.z_planes_by_channel == {"GFP": 2, "RFP": 1}


def test_czi_a_short_thinned_stack_is_counted_against_the_planes_kept(tmp_path):
    from pipeline.czi_explode import explode_czi
    from tests._czi_fixture import Tile, plate_metadata_xml, write_czi

    # GFP is 4 deep but lacks plane 3 (index 2): stride 2 expects planes 1 and 3, and only plane 1 exists.
    tiles = [Tile(np.full((3, 4), k, "uint16"), c=0, z=k) for k in (0, 1, 3)]
    src = write_czi(tmp_path / "gap.czi", tiles,
                    xml=plate_metadata_xml(scene_wells={0: "A01"}, channels=["GFP"]))
    # the layout's depth for GFP is 4 (its deepest index + 1)
    logs: list[str] = []
    result = explode_czi(src, tmp_path / "out" / "in", workers=1, z_plane_stride=2, log_fn=logs.append)
    text = "".join(logs)
    assert "holds 1 of the 2 planes kept (of 4)" in text, text
    assert "holds 1 of 4 Z-planes" not in text
    assert result.z_short == {"A01": 1}
    assert result.gap_notes["A01"][0].endswith("plane 1 only, of the 2 kept (of 4)")
