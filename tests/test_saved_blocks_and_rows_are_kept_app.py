"""The real application: a gate set after opening a dataset with a bad gate value leaves a copy of the file as it was."""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from review.core import cell_gating_controller  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402


def test_the_real_app_keeps_the_file_before_saving_over_a_bad_gate_value(viewer_app, tmp_path):
    app = viewer_app
    x = build_mini_dataset(tmp_path / "x")
    path = x / "pipeline_info.json"
    info = json.loads(path.read_text())
    info["cell_gating"] = {"thresh_frac_on": {"gfp": "high", "nir": 12.0}}
    path.write_text(json.dumps(info))
    content = path.read_bytes()

    app._load_path(x)
    ctx = app._ctx
    ctx.state.cell_gating.fov_selection = {"2"}
    cell_gating_controller.save_to_pipeline_info(ctx)

    assert (x / "pipeline_info.unreadable-1.json").read_bytes() == content
    assert path.read_bytes() != content
