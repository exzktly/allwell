"""The image tools asked of the real worker process, beside the Image Table and the Cell Browser of the same app.

A person's page draws the same request in the same process, and every image is compared pixel by pixel. Slow lane: it starts
the app once.
"""

from __future__ import annotations

import base64
import hashlib
import io
from pathlib import Path

import pytest
from PIL import Image

from tests._agent_worker import AgentProcess
from tests.fixtures.field_image_dataset import build_field_image_dataset

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]

GRID = {"wells": ["A01", "B02"], "channels": [{"channel": "gfp", "outlines": True}], "fovs": ["2"]}
CELLS = {"channels": [{"channel": "gfp"}], "sort_by": "GFP Mean Intensity", "count": 6}

#: The worker as it is, with ``describe_dataset`` replaced by a person who draws the agent's last grid on the Image Table and its
#: last cells in the Cell Browser: ``apart`` is the largest difference between two pixels of the same image.
_WITH_A_PERSON = """
import sys, time
import numpy as np
import allwell_agent as A
held = {}
def spy(module, name, keep):
    real = getattr(module, name)
    def spied(*args, **kwargs):
        made = real(*args, **kwargs)
        held[name] = keep(args, made)
        return made
    setattr(module, name, spied)
def images(fig):
    return [np.asarray(ax.images[0].get_array())[..., :3].astype(int) for ax in fig.axes if ax.images]
def looked_at(worker, params):
    from PySide6.QtCore import Qt
    from review.data.dataset_dims import dataset_scale
    from review.features.image_browser.cell_browser.worker import CellImageLoader
    from review.features.image_browser.controller import build_image_browser_subtab
    from review.features.image_browser.image_table import build_layout, controller, export
    ctx = worker.app._ctx
    table, view = ctx.state.image_table, ctx.state.image_view
    before = [len(ctx.runtime.image_table.cells or []), table.auto_lut_by_channel, dict(view.lut_by_channel),
              ctx.runtime.cell_browser.state, len(ctx.state.cell_sets.sets)]
    ctx.runtime.centre.build_pending("Image Browser")
    tabs = ctx.runtime.image_browser.subtabs
    for i in range(tabs.count()):
        if tabs.tabText(i) in ("Image Table", "Cell Browser"):
            build_image_browser_subtab(ctx, i)
    table.active_wells = {"A01", "B02"}
    table.pixel_size_um = dataset_scale(ctx)[0]        # a person types it on the page; a request takes the run's
    build_layout.image_table_apply_spec(ctx, held["spec"], render=False)
    controller.image_table_generate(ctx)
    page = images(export._build_export_figure(ctx, cell_max_px=960)[0])
    mine = held["_build_figure"]
    grid = max(int(np.abs(a - b).max()) for a, b in zip(mine, page, strict=True))
    cells, window = held["_sheet"], [held["_draw"]["gfp"][end] for end in ("low", "high")]
    view.set_lut("gfp", *window)
    loader, got = CellImageLoader(ctx), {}
    loader.cell_ready.connect(lambda p: got.__setitem__(p["index"], p["rgb"]), Qt.ConnectionType.DirectConnection)
    loader.load_page([at for at, _rgb in cells], 0, ["gfp"], True, 1, use_tophat=True)
    until = time.monotonic() + 60
    while len(got) < len(cells) and time.monotonic() < until:
        time.sleep(0.05)
    tiles = max(int(np.abs(rgb.astype(int) - got[i].astype(int)).max()) for i, (_at, rgb) in enumerate(cells))
    return {"before": before, "grid": grid, "images": len(page), "tiles": tiles, "cells": len(got),
            "bright": [int(a.max()) for a in page]}
from review.features.agent import _image_page, cell_images, image_grid
real_spec = _image_page._apply_spec
def kept_spec(page, spec, **kw):
    held["spec"] = spec
    return real_spec(page, spec, **kw)
_image_page._apply_spec = kept_spec
spy(image_grid, "_build_figure", lambda args, made: images(made[0]))
spy(cell_images, "_draw", lambda args, made: made)
spy(cell_images, "_sheet", lambda args, made: [(c.at, c.rgb) for c in args[1]])
A.METHODS_HERE["describe_dataset"] = looked_at
sys.exit(A.main())
"""


def _snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*"))
            if p.is_file() and ".aw_parquet" not in p.parts}


def _size(png: str) -> tuple[int, int]:
    return Image.open(io.BytesIO(base64.b64decode(png))).size


def test_the_worker_shows_what_the_image_table_and_the_cell_browser_show(tmp_path):
    root = build_field_image_dataset(tmp_path / "plate", gated=True)
    before = _snapshot(root)
    with AgentProcess(tmp_path, _WITH_A_PERSON) as worker:
        assert {"image_grid", "image_movie", "cell_images", "cell_lists", "save_cell_list"} <= set(worker.hello["methods"])
        assert worker.ask("image_grid", **GRID)["error"]["message"].startswith("No dataset is open.")
        assert worker.ask("open_dataset", path=str(root))["ok"]
        cells = worker.ask("cell_images", **CELLS)["result"]
        grid = worker.ask("image_grid", **GRID)["result"]
        assert list(_size(grid["png"])) == grid["drawn"]["picture"]["size_px"]
        assert list(_size(cells["png"])) == cells["drawn"]["picture"]["size_px"]
        page = worker.ask("describe_dataset")
        assert page["ok"], page["error"]
        page = page["result"]
        assert page["before"] == [0, {}, {}, None, 0], "the requests left nothing on the pages"
        assert (page["images"], page["grid"]) == (4, 0) and (page["cells"], page["tiles"]) == (6, 0) and min(page["bright"]) == 255
        assert worker.ask("image_grid", **GRID)["result"] == grid, "nor does the person's page move the next answer"
        assert worker.ask("cell_images", **CELLS)["result"] == cells

        film = tmp_path / "b02.gif"
        told = worker.ask("image_movie", **{**GRID, "wells": ["B02"]}, destination=str(film))["result"]
        with Image.open(film) as movie:
            assert movie.n_frames == told["frames"] == 2 and told["timepoints_h"] == [24.0, 48.0]
        assert "already there" in worker.ask("image_movie", **GRID, destination=str(film))["error"]["message"]
        assert _snapshot(root) == before, "no request so far wrote into the dataset"

        shown = [{k: c[k] for k in ("well", "fov", "timepoint_h", "cell")} for c in cells["drawn"]["cells"][:2]]
        saved = worker.ask("save_cell_list", name="Brightest", add=shown)["result"]
        assert worker.ask("cell_lists", name="Brightest")["result"]["cells"] == [{**c, "usable": True} for c in sorted(shown, key=str)]
        listed = worker.ask("cell_images", channels=CELLS["channels"], saved_list="Brightest")["result"]["drawn"]
        assert len(listed["cells"]) == 2
        changed = {k for k, v in _snapshot(root).items() if before.get(k) != v}
        assert changed - {"out/provenance.jsonl"} == {"out/cell_sets.json"}
    with AgentProcess(tmp_path) as worker:
        assert worker.ask("open_dataset", path=str(root))["ok"]
        assert [row["name"] for row in worker.ask("cell_lists")["result"]["lists"]] == ["Brightest"]
        assert worker.ask("save_cell_list", restore=saved["before"])["result"]["list"] is None
        assert worker.ask("cell_lists")["result"]["lists"] == []
