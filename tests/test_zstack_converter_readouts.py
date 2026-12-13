"""The converters' readouts state the Z-plane cut, the Z step, and count images (tracker row I10c).

Plans are built by each tool's real ``plan_conversion`` from a real 11-plane source whose acquired Z step is 0.5 um
(never 1.0, so the readout's "1 um" for a stride of 2 is a product and not the acquired step). The pages are driven
through the real controllers of ``test_zstack_converter_form``.
"""

from __future__ import annotations


import numpy as np
import pytest

tifffile = pytest.importorskip("tifffile")

from tests._czi_fixture import plate_metadata_xml, plate_tiles, write_czi  # noqa: E402
from tests._nd2_fixture import write_nd2  # noqa: E402
from tests.test_zstack_converter_form import DEPTH, SIDE, _open, _settle, fmt  # noqa: E402,F401

STEP = 0.5
SHAPES = {
    "kept": (dict(), "11 Z-planes, kept · about 11× the size"),
    "strided": (dict(z_plane_stride=2),
                "11 Z-planes, every 2nd kept (6) · about 6× the size · planes 1 µm apart"),
    "projected": (dict(z_plane_stride=2, z_import="max_projection"),
                  "11 Z-planes, max projection of 6 (every 2nd)"),
    "projected-all": (dict(z_import="max_projection"), "11 Z-planes, max projection"),
    "picked": (dict(z_plane_indices=(1, 2, 3, 4)),
               "11 Z-planes, 4 picked, kept · about 4× the size · planes 0.5 µm apart"),
    "one-plane-pick": (dict(z_plane_indices=(3,)), "11 Z-planes, 1 picked, kept · about 1× the size"),
    "uneven-pick": (dict(z_plane_indices=(0, 1, 4)),
                    "11 Z-planes, 3 picked, kept · about 3× the size · "
                    "no single Z step: the kept planes are not evenly spaced (planes 1 to 2, 5)"),
}


def _nd2_plan(tmp_path, monkeypatch, step=STEP, **cut):
    import pipeline.nd2_read as nd2_read
    from datasets.nd2_import.nd2_import_compute import ConversionParams, plan_conversion, read_source

    real = nd2_read.read_stage_calibration
    monkeypatch.setattr(nd2_read, "read_stage_calibration", lambda path: (*real(path)[:2], step))
    src = write_nd2(tmp_path / "s.nd2", n_pos=2, n_t=1, n_c=1, n_z=DEPTH, well_names=["A01", "A02"],
                    channel_names=["DAPI"], loop_order="PTZ")
    return plan_conversion(read_source(src), ConversionParams(**cut))


def _czi_xml(channels, z_um=STEP):
    if z_um is None:
        return plate_metadata_xml(scene_wells={0: "A01", 1: "A02"}, channels=channels)
    xml = plate_metadata_xml(scene_wells={0: "A01", 1: "A02"}, channels=channels)
    scaling = (f'<Scaling><Items><Distance Id="X"><Value>1.6e-7</Value></Distance>'
               f'<Distance Id="Y"><Value>1.6e-7</Value></Distance>'
               f'<Distance Id="Z"><Value>{z_um * 1e-6}</Value></Distance></Items></Scaling>')
    return xml.replace("</Metadata>", scaling + "</Metadata>")


def _czi_plan(tmp_path, monkeypatch, step=STEP, **cut):
    from datasets.czi_import.czi_import_compute import ConversionParams, plan_conversion
    from pipeline.czi_set import read_czi_set

    tiles = plate_tiles(wells=2, fovs=1, timepoints=1, channels=1, z=DEPTH)
    path = write_czi(tmp_path / "s.czi", tiles, xml=_czi_xml(["GFP"], step))
    params = ConversionParams(**cut)
    return plan_conversion(read_czi_set(path), params)


def _ome_plan(tmp_path, monkeypatch, step=STEP, **cut):
    from datasets.ome_import.ome_import_compute import ConversionParams, plan_conversion
    from pipeline.ome_explode import read_ome_layout

    path = tmp_path / "s.ome.tif"
    meta = {"axes": "TCZYX", "Channel": {"Name": ["DAPI"]}}
    if step is not None:
        meta["PhysicalSizeZ"] = step
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        for _pos in range(2):
            tw.write(np.zeros((1, 1, DEPTH, SIDE, SIDE), np.uint16), photometric="minisblack", metadata=meta)
    return plan_conversion(read_ome_layout(path), ConversionParams(grid_rows=1, grid_cols=2, **cut))


PLANNERS = {"nd2": _nd2_plan, "czi": _czi_plan, "ome": _ome_plan}


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("tool", PLANNERS)
def test_summary_tails(tool, shape, tmp_path, monkeypatch):
    cut, tail = SHAPES[shape]
    summary = PLANNERS[tool](tmp_path, monkeypatch, **cut).summary()
    assert summary.endswith(tail), f"expected {tail!r} at the end of {summary!r}"


@pytest.mark.parametrize("tool", PLANNERS)
def test_a_kept_uncut_stack_with_no_step_says_so(tool, tmp_path, monkeypatch):
    summary = PLANNERS[tool](tmp_path, monkeypatch, step=None).summary()
    assert summary.endswith("11 Z-planes, kept · about 11× the size · Z step not recorded in the source"), summary
    assert summary.count("Z step") == 1
    # A projection has no spacing to state.
    projected = PLANNERS[tool](tmp_path / "p", monkeypatch, step=None, z_import="max_projection").summary() \
        if (tmp_path / "p").mkdir() is None else ""
    assert projected.endswith("11 Z-planes, max projection"), projected


def test_a_source_without_a_step_says_so_once(tmp_path, monkeypatch):
    import pipeline.nd2_read as nd2_read
    from datasets.nd2_import.nd2_import_compute import ConversionParams, plan_conversion, read_source

    src = write_nd2(tmp_path / "s.nd2", n_pos=2, n_t=1, n_c=1, n_z=DEPTH, well_names=["A01", "A02"],
                    channel_names=["DAPI"], loop_order="PTZ")
    monkeypatch.setattr(nd2_read, "read_stage_calibration", lambda path: ([], None, None))
    plan = plan_conversion(read_source(src), ConversionParams(z_plane_stride=2))
    tail = "11 Z-planes, every 2nd kept (6) · about 6× the size · Z step not recorded in the source"
    assert plan.summary().endswith(tail)
    assert plan.summary().count("Z step") == 1


def test_czi_a_one_plane_channel_kept_whole_reaches_the_readout(tmp_path, monkeypatch):
    from datasets.czi_import.czi_import_compute import ConversionParams, plan_conversion
    from pipeline.czi_set import read_czi_set
    from tests._czi_fixture import Tile

    tiles = [Tile(np.full((3, 4), 10 * c + k, "uint16"), c=c, z=k)
             for c, depth in enumerate((DEPTH, 1)) for k in range(depth)]
    path = write_czi(tmp_path / "s.czi", tiles, xml=_czi_xml(["GFP", "BF"]))
    plan = plan_conversion(read_czi_set(path), ConversionParams(z_plane_stride=2))
    assert plan.z_flat_channels == ["BF"]
    assert plan.summary().endswith(
        "11 Z-planes, every 2nd kept (6) · about 6× the size · planes 1 µm apart; BF has one plane and is kept whole")
    # Nothing was cut, so nothing was left whole.
    assert plan_conversion(read_czi_set(path), ConversionParams()).z_flat_channels == []


def test_ome_a_pick_beyond_the_shallow_images_names_every_one_of_them(tmp_path):
    from datasets.ome_import.ome_import_compute import ConversionParams, OmeImportError, plan_conversion
    from pipeline.ome_explode import read_ome_layout
    from tests.test_zstack_ome_convert import _write_multi

    src = _write_multi(tmp_path / "s.ome.tif", depths=(5, 3, 3, 5, 3), n_t=1)
    params = ConversionParams(grid_rows=1, grid_cols=1, fovs_per_well=5, z_plane_indices=(4,))
    with pytest.raises(OmeImportError) as excinfo:
        plan_conversion(read_ome_layout(src), params)
    assert str(excinfo.value) == (
        "The Z-planes to convert include 5, which image 2, image 3 and image 5 do not hold: they have planes 1 "
        "to 3 (the deepest image has 1 to 5). Clear the selection to convert every plane.")


def test_ome_a_pick_beyond_the_deepest_image_is_stated_once(tmp_path):
    from datasets.ome_import.ome_import_compute import ConversionParams, OmeImportError, plan_conversion
    from pipeline.ome_explode import read_ome_layout
    from tests.test_zstack_ome_convert import _write_multi

    src = _write_multi(tmp_path / "s.ome.tif", depths=(5, 3, 3, 5, 3), n_t=1)
    params = ConversionParams(grid_rows=1, grid_cols=1, fovs_per_well=5, z_plane_indices=(5,))
    with pytest.raises(OmeImportError) as excinfo:
        plan_conversion(read_ome_layout(src), params)
    assert str(excinfo.value) == (
        "The Z-planes to convert include 6, which no image in this file holds: the deepest has planes 1 to 5. "
        "Clear the selection to convert every plane.")


def test_ome_a_flat_image_does_not_hide_the_step_of_a_stack(tmp_path):
    from datasets.ome_import.ome_import_compute import ConversionParams, plan_conversion
    from pipeline.ome_explode import read_ome_layout

    path = tmp_path / "mixed.ome.tif"
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        for depth, extra in ((DEPTH, {"PhysicalSizeZ": STEP}), (1, {})):
            tw.write(np.zeros((1, 1, depth, SIDE, SIDE), np.uint16), photometric="minisblack",
                     metadata={"axes": "TCZYX", "Channel": {"Name": ["DAPI"]}, **extra})
    layout = read_ome_layout(path)
    assert layout.z_step_um == STEP
    plan = plan_conversion(layout, ConversionParams(grid_rows=1, grid_cols=1, fovs_per_well=2, z_plane_stride=2))
    assert plan.summary().endswith(
        "11 Z-planes, every 2nd kept (6) · about 6× the size · planes 1 µm apart"), plan.summary()


def test_czi_a_flat_file_does_not_hide_the_step_of_a_stack(tmp_path):
    from datasets.czi_import.czi_import_compute import ConversionParams, plan_conversion
    from datasets.czi_import.metadata_readout import source_metadata_summary
    from pipeline.czi_set import read_czi_set

    def xml(well, z):
        text = plate_metadata_xml(scene_wells={0: well}, channels=["GFP"])
        if z is None:
            return text
        scaling = (f'<Scaling><Items><Distance Id="Z"><Value>{z * 1e-6}</Value></Distance></Items></Scaling>')
        return text.replace("</Metadata>", scaling + "</Metadata>")

    write_czi(tmp_path / "a.czi", plate_tiles(wells=1, fovs=1, timepoints=1, channels=1, z=DEPTH), xml=xml("A01", STEP))
    write_czi(tmp_path / "b.czi", plate_tiles(wells=1, fovs=1, timepoints=1, channels=1, z=1), xml=xml("A02", None))
    source = read_czi_set(tmp_path, z_import="max_projection")
    plan = plan_conversion(source, ConversionParams(z_import="max_projection", use_folder=True))
    assert plan.z_acquired_step_um == STEP
    assert "Z 0.5 µm" in source_metadata_summary(source)


def test_ome_header_states_z(fmt, tmp_path):
    if fmt.name != "ome":
        pytest.skip("the OME page's header")
    page = _open(fmt, tmp_path, DEPTH).page
    assert "2 position(s) · 1 channel(s) · 11 Z-planes" in page._readout.text()


def test_progress_states_images(fmt, tmp_path):
    page = _open(fmt, tmp_path, DEPTH).page
    page.set_progress(1240, 5280)
    if fmt.name == "ome":
        text = page._progress.format()
    else:
        text = page._dashboard._status.text()
    assert text == "1,240 of 5,280 images", text
    assert "plane" not in text


def test_ome_a_failed_run_does_not_keep_the_image_count(fmt, tmp_path):
    if fmt.name != "ome":
        pytest.skip("the OME page's progress bar")
    page = _open(fmt, tmp_path, DEPTH).page
    page.set_progress(1240, 5280)
    assert page._progress.format() == "1,240 of 5,280 images"
    page.set_outcome("failed", "boom")
    assert page._progress.format() == "%p%"


def test_czi_metadata_readout_states_the_step(tmp_path):
    from datasets.czi_import.metadata_readout import source_metadata_summary
    from pipeline.czi_set import read_czi_set

    plain = plate_metadata_xml(scene_wells={0: "A01", 1: "A02"}, channels=["GFP"])
    stack = plate_tiles(wells=2, fovs=1, timepoints=1, channels=1, z=DEPTH)
    flat = plate_tiles(wells=2, fovs=1, timepoints=1, channels=1, z=1)
    cases = {"stepped": (stack, _czi_xml(["GFP"])), "unknown": (stack, plain), "flat": (flat, plain)}
    text = {}
    for name, (tiles, xml) in cases.items():
        (tmp_path / name).mkdir()
        text[name] = source_metadata_summary(read_czi_set(write_czi(tmp_path / name / "s.czi", tiles, xml=xml)))
    assert "Y 0.16 µm/px, Z 0.5 µm. Positions" in text["stepped"]
    assert "Y unknown, Z step unknown. Positions" in text["unknown"]
    assert "Z" not in text["flat"].split(". Positions")[0]


def test_the_recorded_readout_states_the_record_s_step(tmp_path):
    from datasets.czi_import.metadata_readout import recorded_metadata_summary
    from pipeline.converter_record import TileSource, build_record
    from util.acquisition_record import write_record

    source = TileSource(None, (0.16, 0.16), (4, 6), z_step_um=1.0, z_planes=6, z_import="kept")
    write_record(tmp_path, build_record("s.czi", {("A01", "f0", "0h"): source}))
    text = recorded_metadata_summary(tmp_path)
    assert "Z step: 1 µm." in text


def test_no_identifier_or_log_calls_an_image_a_plane():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    banned = re.compile(r"planes_per_well|\bplanes_in\b|planes/s|planes_written|\btotal_planes\b")
    # By site, not by pattern: OmeLayout.total_planes counts the planes the OME metadata declares, which are
    # pages of the file and not images written.
    declared_pages = {
        "total_planes: int = 0         # image planes the metadata declares, all series",
        'f"{self.first_missing_plane} of {self.total_planes}.")',
        'f"{subject}: its OME metadata declares {self.total_planes} image "',
        "total_planes = sum(len(s.pages) for s in series)",
        "total_planes=total_planes,",
    }
    offenders = []
    for rel in ("pipeline/nd2_explode.py", "pipeline/czi_explode.py", "pipeline/ome_explode.py",
                "datasets/core/packed_convert.py", "pipeline/explode_common.py"):
        for number, line in enumerate((root / rel).read_text().splitlines(), 1):
            if banned.search(line) and not (rel == "pipeline/ome_explode.py" and line.strip() in declared_pages):
                offenders.append(f"{rel}:{number}: {line.strip()}")
    assert not offenders, offenders


def test_logs_say_images_per_second(tmp_path, monkeypatch):
    from pipeline.nd2_explode import explode_nd2

    src = write_nd2(tmp_path / "s.nd2", n_pos=2, n_t=1, n_c=1, n_z=3, well_names=["A01", "A02"],
                    channel_names=["DAPI"], loop_order="PTZ")
    logs: list[str] = []
    explode_nd2(src, tmp_path / "out", experiment="E", log_fn=logs.append)
    text = "".join(logs)
    assert "images/s" in text and "planes/s" not in text
