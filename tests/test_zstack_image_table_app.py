"""R6 on a real Image Table: builds a ReviewApp (``image_table_app``); run it alone with ``-m ""``.

The two paths the stub-ctx tests cannot reach: Generate taking the snapshot of the Plane chip that the rest of the table
reads, and a saved layout restored through ``apply_image_table`` with its clamp note surviving the status line.
"""
from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("PySide6")

pytestmark = pytest.mark.qt

Z_BLOCK = {"handling": "max", "planes_total": 3, "plane_indices": [0, 1, 2], "page0_wells": []}


def _stack_dataset(app, depth: int = 3):
    ctx = app._ctx
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "z": {**Z_BLOCK, "planes_total": depth}}
    return ctx


def test_generate_snapshots_the_plane_the_grid_is_drawn_at(image_table_app, monkeypatch):
    from review.features.image_browser.image_table import controller as C
    from review.features.image_browser.image_table import image_compose as IC
    from review.domain.z_view import ZView

    ctx = _stack_dataset(image_table_app)
    monkeypatch.setattr(C, "_load_array", lambda *a, **k: np.full((16, 16), 5.0, np.float32))
    C.image_table_apply_dims_preset(ctx, ["well", "channel"], ["timepoint"])
    ctx.state.image_table.fixed_vals["plane"] = "plane:1"
    assert ctx.state.image_table.drawn_plane is None
    C.image_table_generate(ctx)
    assert ctx.state.image_table.drawn_plane == "plane:1"
    ctx.state.image_table.fixed_vals["plane"] = "plane:2"          # the chip moves; nothing regenerates
    assert IC.pinned_z_view(ctx) == ZView("plane", 1)
    C.image_table_generate(ctx)
    assert IC.pinned_z_view(ctx) == ZView("plane", 2)


def test_a_restored_plane_deeper_than_the_dataset_is_clamped_and_still_said_after_the_load(image_table_app, monkeypatch):
    from review.features.image_browser.image_table import controller as C
    from review.features.image_browser.image_table import view_state_io as V

    ctx = _stack_dataset(image_table_app, depth=3)
    monkeypatch.setattr(C, "_load_array", lambda *a, **k: np.full((16, 16), 5.0, np.float32))
    ctx.state.image_table.fixed_vals["plane"] = "plane:3"
    saved = V.snapshot_image_table(ctx)
    assert saved["fixed_vals"]["plane"] == "plane:3"
    said: list[str] = []
    monkeypatch.setattr(ctx.notify, "set_status", said.append)
    ctx.state.image_table.fixed_vals = {}
    V.apply_image_table(ctx, saved)
    assert ctx.state.image_table.fixed_vals["plane"] == "plane:2"
    assert said and said[-1] == "Image Table: Plane 4 is not in this stack (3 planes). Using 3."
    # The load's own "Loaded n wells" replaces that line; the Generate that follows says it again.
    said.clear()
    C.image_table_apply_dims_preset(ctx, ["well", "channel"], ["timepoint"])
    C.image_table_generate(ctx)
    assert said[-1].endswith(" Plane 4 is not in this stack (3 planes). Using 3.")
