"""A run that reads page 0 of a Z-stack says so: per well in the run log and the well record, in ``pipeline_info.json``'s
``z`` block, and in Home > Pipeline Info (Z_STACK_TRACKER row H2).

``main`` runs for real over a small plate (the harness of ``tests/_pipeline_plate``), so the real loader decides what
is a stack. Plate: ``C01`` holds F001 as 2-D images and F002 and F003 with a 3-page DAPI stack, so the first member of
the well and the first group are both 2-D; ``C02`` is all 2-D.
"""

from __future__ import annotations

import json
import logging
import types
import zipfile

import numpy as np
import pytest
from tifffile import imwrite

from tests._pipeline_plate import SCHEMA, run_main, stubbed_segmenter  # noqa: F401 (fixture)

pytest.importorskip("PySide6")


def _frame(seed: int) -> np.ndarray:
    return np.clip(np.random.default_rng(seed).normal(400, 30, (48, 48)), 0, 65535).astype(np.uint16)


def _plate(tmp_path, *, stacks=(("C01", "F002"), ("C01", "F003")), wells=("C01", "C02")):
    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True)
    tif = tmp_path / "frame.tif"
    for well in wells:
        with zipfile.ZipFile(plate / "in" / f"{well}.zip", "w") as zf:
            for fov in ("F001", "F002", "F003"):
                for i, channel in enumerate(("DAPI", "GFP")):
                    if channel == "DAPI" and (well, fov) in stacks:
                        imwrite(str(tif), np.stack([_frame(10 + k) for k in range(3)]), photometric="minisblack")
                    else:
                        imwrite(str(tif), _frame(i))
                    zf.write(tif, f"exp_{channel}_{well}_{fov}_0h.tif")
    return plate


def _info(plate) -> dict:
    return json.loads((plate / "out" / "pipeline_info.json").read_text())


def test_the_run_log_names_the_well_and_the_plane_count(tmp_path, monkeypatch, stubbed_segmenter, caplog):
    plate = _plate(tmp_path)
    with caplog.at_level(logging.INFO):
        run_main(monkeypatch, plate)
    page0 = [r for r in caplog.records if "Z-planes" in r.getMessage()]
    assert [(r.levelno, r.getMessage()) for r in page0] == [(
        logging.WARNING,
        "Well C01: 2 images hold 3 Z-planes each; this run measured plane 1 of each and ignored the rest.")]


def test_pipeline_info_lists_the_page0_wells(tmp_path, monkeypatch, stubbed_segmenter):
    plate = _plate(tmp_path)
    run_main(monkeypatch, plate)
    info = _info(plate)
    assert info.get("z", {}).get("page0_wells", []) == ["C01"]
    assert info["z"]["handling"] is None
    wells = info["run_report"]["wells"]
    assert (wells["C01"]["page0_members"], wells["C01"]["page0_pages"]) == (2, 3)
    assert "page0_members" not in wells["C02"] and "page0_pages" not in wells["C02"]


def test_a_2d_run_writes_no_page0_keys(tmp_path, monkeypatch, stubbed_segmenter):
    plate = _plate(tmp_path, stacks=())
    run_main(monkeypatch, plate)
    info = _info(plate)
    assert "z" not in info
    for rec in info["run_report"]["wells"].values():
        assert sorted(rec) == ["aborted_reason", "failed", "groups_covered", "groups_no_cells", "groups_total",
                               "no_cells", "not_attempted", "well"]


def test_the_count_starts_again_for_each_well(tmp_path, monkeypatch, stubbed_segmenter):
    # C01 is read first and is the stack well; a recorder that is never cleared would charge C02 with it.
    plate = _plate(tmp_path)
    run_main(monkeypatch, plate)
    assert "page0_members" not in _info(plate)["run_report"]["wells"]["C02"]


def test_an_existing_z_block_survives_the_merge(tmp_path, monkeypatch, stubbed_segmenter):
    from pipeline import run_report

    plate = _plate(tmp_path)
    real_finalize = run_report.finalize_run_report
    info_path = plate / "out" / "pipeline_info.json"

    def _seed_then_finalize(output_dir, info_path_, **kw):
        current = json.loads(info_path.read_text())
        current["z"] = {"handling": "max", "planes_total": 3}
        info_path.write_text(json.dumps(current))
        return real_finalize(output_dir, info_path_, **kw)

    import process_microscopy as pm
    monkeypatch.setattr(pm, "finalize_run_report", _seed_then_finalize)
    run_main(monkeypatch, plate)
    assert _info(plate)["z"] == {"handling": "max", "planes_total": 3, "page0_wells": ["C01"]}


def test_review_reads_a_legacy_sidecar_as_handling_none(tmp_path):
    from review.domain.viewer_state import read_pipeline_info

    base = {"schema": "exp_ch_well_fov_tp", "schema_fields": ["experiment", "channel", "well", "fov", "timepoint"],
            "separator": "_", "nuclear_token": "dapi", "fluor_tokens": ["gfp"], "well_index": 2, "channel_index": 1,
            "fov_index": 3, "tp_index": 4}
    (tmp_path / "pipeline_info.json").write_text(json.dumps(base))
    assert read_pipeline_info(tmp_path)[3]["z"] == {"handling": None}
    (tmp_path / "pipeline_info.json").write_text(json.dumps({**base, "z": {"handling": None, "page0_wells": ["C01"]}}))
    assert read_pipeline_info(tmp_path)[3]["z"] == {"handling": None, "page0_wells": ["C01"]}


def _stub_ctx(data_dir):
    ctx = types.SimpleNamespace()
    ctx.state = types.SimpleNamespace(dataset=types.SimpleNamespace(data_dir=data_dir, pipeline_info={}))
    reg: dict = {}

    def _register(name, widget):
        reg[name] = widget
        setattr(ctx, name, widget)
        return widget

    ctx.widgets = types.SimpleNamespace(register=_register, get_or_none=reg.get)
    ctx.runtime = types.SimpleNamespace(pipeline_info=types.SimpleNamespace())
    return ctx


def _rows(tree):
    out = []

    def walk(it):
        for i in range(it.childCount()):
            c = it.child(i)
            out.append((c.text(0), c.text(1)))
            walk(c)
    walk(tree.invisibleRootItem())
    return out


@pytest.mark.parametrize("wells, expected", [
    (["C01", "C02"], [("Measured on", "plane 1 (earlier version) — wells C01, C02")]),
    ([], []),
])
def test_pipeline_info_shows_measured_on(qapp, tmp_path, wells, expected):
    from PySide6.QtWidgets import QWidget
    from review.features.home.pipeline_info.tab_view import build_pipeline_info_subtab

    (tmp_path / "pipeline_info.json").write_text(json.dumps(
        {"schema_version": 2, "nuclear_token": "dapi", "z": {"handling": None, "page0_wells": wells}}))
    ctx = _stub_ctx(tmp_path)
    host = QWidget()
    build_pipeline_info_subtab(ctx, host)
    # Only the curated Acquisition section: the raw dump below it lists the key by its own name.
    assert [r for r in _rows(ctx._pipeline_info_tree) if r[0] == "Measured on"] == expected
