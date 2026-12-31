"""Home > Pipeline info names what a run did to Z.

``pipeline_info_z_rows`` is driven with the blocks the run's own writer makes (``z_block_for_run``, so the fixture
carries every key a real sidecar does), and the tree is built through the real ``build_pipeline_info_subtab``.
"""

from __future__ import annotations

import json
import types

import pytest

from pipeline.zstack_record import z_block_for_run
from review.domain.z_view import pipeline_info_z_rows
from ui.text_roles import NOT_RECORDED
from review.core.dataset_state import DatasetState  # noqa: E402
from tests._real_state import real  # noqa: E402


def _block(handling=None, *, total=11, step=None, rng=None, every=None, plane=None, page0=()):
    block = z_block_for_run({"z_handling": handling, "z_range_index": rng, "z_step_every": every,
                             "z_plane_index": plane}, planes_total=total, z_step_um=step)
    block["page0_wells"] = list(page0)
    return block


def _record(z_import, z_planes=11, step=None):
    from util.acquisition_record import new_record, new_timepoint

    record = new_record()
    record["timepoints"]["0h"] = {**new_timepoint(), "z_import": z_import, "z_planes": z_planes, "z_step_um": step}
    record["tiles"] = [{"well": "A01", "field": "F001", "timepoint": "0h", "mosaic_xy_px": [0, 0],
                        "stage_xy_um": [0.0, 0.0]}]
    return record


def _values(rows):
    return dict(rows)


@pytest.mark.parametrize("case, block, record, expected", [
    # Planes 3, 5, 7, 9 of 11 (indices 2, 4, 6, 8): the stride case. Numbers, never the stored indices.
    ("stride", _block("max", rng="2:8", every=2), None,
     {"Z planes": 11, "Measured on": "Max projection · planes 3 to 9, every 2nd", "Z step": None}),
    ("every plane", _block("mean"), None,
     {"Z planes": 11, "Measured on": "Mean projection", "Z step": None}),
    ("best focus", _block("best_focus", rng="0:4"), None,
     {"Z planes": 11, "Measured on": "Best-focus plane · planes 1 to 5", "Z step": None}),
    # Index 5 is plane 6 as a person reads it.
    ("one plane", _block("plane", plane=5), None,
     {"Z planes": 11, "Measured on": "One plane (plane 6)", "Z step": None}),
    ("with a step", _block("max", step=0.5), None,
     {"Z planes": 11, "Measured on": "Max projection", "Z step": "0.5 µm"}),
    # The run recorded no step; Pipeline info reports what the run recorded, so the acquisition's step is not borrowed.
    ("step only in the acquisition", _block("max"), _record("kept", step=0.25),
     {"Z planes": 11, "Measured on": "Max projection", "Z step": None}),
    # A whole-volume run: the Analyze card's words are not invented for it yet, but the row names it.
    ("volume", _block("volume"), None,
     {"Z planes": 11, "Measured on": "Whole volume (3-D)", "Z step": None}),
    # Stacks the converter collapsed: the run saw 2-D images, so it has no block; the acquisition record says why.
    ("import projection", None, _record("max_projection"),
     {"Z planes": 11, "Measured on": "max projection at import (11 planes)", "Z step": None}),
    # Converted by a run that has no block and an import record that did not project: nothing is claimed.
    ("import kept, no block", None, _record("kept"),
     {"Z planes": None, "Measured on": None, "Z step": None}),
    # A dataset written before the block existed: nothing recorded, and above all never "1".
    ("legacy", None, None,
     {"Z planes": None, "Measured on": None, "Z step": None}),
    # A plate that held stacks and whose run recorded no handling measured page 0 of each.
    ("stacks, no handling", {"handling": None, "planes_total": 11}, None,
     {"Z planes": 11, "Measured on": "Plane 1 (earlier version)", "Z step": None}),
    ("legacy with its handling None", {"handling": None}, None,
     {"Z planes": None, "Measured on": None, "Z step": None}),
    # Every well was kept at page 0 by an earlier version.
    ("page 0", _block(None, total=3, page0=["C01", "C02"]), None,
     {"Z planes": 3, "Measured on": "Plane 1 (earlier version)", "Z step": None}),
])
def test_z_rows(case, block, record, expected):
    rows = pipeline_info_z_rows(block, record)
    assert [name for name, _ in rows] == ["Z planes", "Measured on", "Z step"]
    assert _values(rows) == expected


def test_page0_covering_every_well_with_results_reads_plane_1_whatever_the_handling():
    # merge_z_block writes handling=max with page0_wells = every well when an earlier-version folder is re-run
    # without Redo it: every well was kept at page 0, so the row says so and the planes used are 1 of 3.
    block = _block("max", total=3, page0=["C01", "C02"])
    rows = _values(pipeline_info_z_rows(block, None, None, ["C01", "C02"]))
    assert rows["Measured on"] == "Plane 1 (earlier version)"
    assert rows["Z planes"] == 3
    # A listed well with no results does not matter; the wells with results are what is decided against.
    rows = _values(pipeline_info_z_rows(block, None, None, ["C01"]))
    assert rows["Measured on"] == "Plane 1 (earlier version)"


def test_page0_covering_only_some_wells_reads_the_handling():
    block = _block("max", total=3, page0=["C01"])
    rows = _values(pipeline_info_z_rows(block, None, None, ["C01", "C02"]))
    assert rows["Measured on"] == "Max projection; 1 well on plane 1 (earlier version)"
    # Wells not given: coverage is undecidable, and a handling that was recorded is reported as recorded.
    assert _values(pipeline_info_z_rows(block, None))["Measured on"] == "Max projection"


def test_import_projection_is_read_from_the_timepoint_not_the_top_level():
    # The record holds z_import per timepoint; a key at the top level is not where the converter writes it.
    top_level = {"z_import": "max_projection", "z_planes": 11, "timepoints": {}}
    assert _values(pipeline_info_z_rows(None, top_level))["Measured on"] is None


def test_located_on_row_only_with_the_rule():
    from pipeline.nanowell_tiles import GEOMETRY_IMAGE_KEY, GEOMETRY_PAGE0, GEOMETRY_PHASE_BEST_FOCUS

    block = _block("max")
    rule = {GEOMETRY_IMAGE_KEY: GEOMETRY_PHASE_BEST_FOCUS}
    names = lambda grids: [n for n, _ in pipeline_info_z_rows(block, None, grids)]          # noqa: E731
    assert names([{"status": "ok"}, rule]) == ["Z planes", "Measured on", "Z step", "Nanowells located on"]
    assert _values(pipeline_info_z_rows(block, None, [rule]))["Nanowells located on"] == \
        "each tile's best-focus phase plane"
    # A block with no rule key (a folder made before the rule was recorded), the page-0 rule, and no grids at all.
    assert "Nanowells located on" not in names([{"status": "ok"}])
    assert "Nanowells located on" not in names([{GEOMETRY_IMAGE_KEY: GEOMETRY_PAGE0}])
    assert "Nanowells located on" not in names(None)


def _stub_ctx(data_dir):
    ctx = types.SimpleNamespace()
    ctx.state = types.SimpleNamespace(dataset=real(DatasetState, data_dir=data_dir, pipeline_info={}))
    reg: dict = {}

    def _register(name, widget):
        reg[name] = widget
        setattr(ctx, name, widget)
        return widget

    ctx.widgets = types.SimpleNamespace(register=_register, get_or_none=reg.get)
    ctx.runtime = types.SimpleNamespace(pipeline_info=types.SimpleNamespace())
    return ctx


def _acquisition_items(ctx):
    tree = ctx._pipeline_info_tree
    node = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount()) if tree.topLevelItem(i).text(0) == "Acquisition")
    return {node.child(i).text(0): node.child(i) for i in range(node.childCount())}


def _build(tmp_path, wells=()):
    from PySide6.QtWidgets import QWidget
    from review.features.home.pipeline_info.tab_view import build_pipeline_info_subtab

    ctx = _stub_ctx(tmp_path / "out")
    ctx.state.dataset.well_paths = {w: None for w in wells}
    host = QWidget()
    build_pipeline_info_subtab(ctx, host)
    return ctx, host


def test_the_tree_shows_not_recorded_for_a_legacy_dataset(qapp, tmp_path):
    from tests._page_datasets import image_plate
    from PySide6.QtGui import QColor
    from ui import theme
    from ui.text_roles import UNSET_INK

    image_plate(tmp_path)          # two wells, 2-D, a sidecar with no z block
    ctx, _host = _build(tmp_path)
    items = _acquisition_items(ctx)
    for name in ("Z planes", "Measured on", "Z step"):
        assert items[name].text(1) == NOT_RECORDED, name
        assert items[name].foreground(1).color() == QColor(getattr(theme.Colors, UNSET_INK)), name


def test_the_tree_reads_the_run_the_acquisition_record_and_the_grids(qapp, tmp_path):
    from tests._page_datasets import image_plate
    from pipeline.nanowell_tiles import GEOMETRY_IMAGE_KEY, GEOMETRY_PHASE_BEST_FOCUS

    image_plate(tmp_path)
    out = tmp_path / "out"
    info = json.loads((out / "pipeline_info.json").read_text())
    info["z"] = _block("max", rng="2:8", every=2, step=0.5)
    (out / "pipeline_info.json").write_text(json.dumps(info))
    (tmp_path / "in" / "acquisition.json").write_text(json.dumps(_record("kept", step=0.5)))
    (out / "nanowells").mkdir()
    (out / "nanowells" / "A01_grid.json").write_text(json.dumps(
        {"timepoints": {"0h": {GEOMETRY_IMAGE_KEY: GEOMETRY_PHASE_BEST_FOCUS}}}))
    ctx, _host = _build(tmp_path)
    shown = {name: item.text(1) for name, item in _acquisition_items(ctx).items()}
    assert {k: shown[k] for k in ("Z planes", "Measured on", "Z step", "Nanowells located on")} == {
        "Z planes": "11", "Measured on": "Max projection · planes 3 to 9, every 2nd", "Z step": "0.5 µm",
        "Nanowells located on": "each tile's best-focus phase plane"}



def test_a_two_d_run_with_no_handling_reads_no_grid_file(qapp, tmp_path, monkeypatch):
    from tests._page_datasets import image_plate
    from review.features.home.pipeline_info import pipeline_info_compute as compute

    image_plate(tmp_path)          # no z block, hence no handling
    out = tmp_path / "out"
    (out / "nanowells").mkdir()
    (out / "nanowells" / "A01_grid.json").write_text("{}")
    reads = []
    real = compute.grid_blocks
    monkeypatch.setattr(compute, "grid_blocks", lambda ctx: reads.append(1) or real(ctx))
    _build(tmp_path)
    assert reads == []


def test_the_tree_reads_page0_against_the_dataset_s_wells(qapp, tmp_path):
    from tests._page_datasets import image_plate

    image_plate(tmp_path)
    out = tmp_path / "out"
    info = json.loads((out / "pipeline_info.json").read_text())
    info["z"] = _block("max", total=3, page0=["A01", "A02", "B01", "B02"])
    (out / "pipeline_info.json").write_text(json.dumps(info))
    ctx, _host = _build(tmp_path, wells=("A01", "B01"))
    shown = {name: item.text(1) for name, item in _acquisition_items(ctx).items()}
    assert shown["Measured on"] == "Plane 1 (earlier version)"
    ctx, _host = _build(tmp_path, wells=("A01", "B01", "C01"))      # a well with results that was not kept at page 0
    shown = {name: item.text(1) for name, item in _acquisition_items(ctx).items()}
    assert shown["Measured on"] == "Max projection; 2 wells on plane 1 (earlier version)"
    assert "Planes used" not in shown


def test_a_handling_only_in_the_execution_options_reads_as_it_does_on_home():
    from review.features.home.collect import _measured_on_row

    block = {"planes_total": 11}
    execution = {"z_handling": "plane", "z_plane_index": 5}
    assert dict(pipeline_info_z_rows(block, None, execution=execution))["Measured on"] == "One plane (plane 6)"
    assert _measured_on_row({"z": block}, execution)["value"] == "One plane (plane 6)"


def test_the_tree_reads_a_handling_recorded_only_in_the_execution_options(qapp, tmp_path):
    from tests._page_datasets import image_plate

    image_plate(tmp_path)
    out = tmp_path / "out"
    info = json.loads((out / "pipeline_info.json").read_text())
    info["z"] = {"planes_total": 11}
    info["execution_options"] = {**(info.get("execution_options") or {}), "z_handling": "plane", "z_plane_index": 5}
    (out / "pipeline_info.json").write_text(json.dumps(info))
    ctx, _host = _build(tmp_path)
    shown = {name: item.text(1) for name, item in _acquisition_items(ctx).items()}
    assert shown["Measured on"] == "One plane (plane 6)"
