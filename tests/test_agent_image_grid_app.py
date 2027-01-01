"""The image tools asked of the real worker process, beside the Image Table and the Cell Browser of the same app.

A person's page draws the same request in the same process, and every image is compared pixel by pixel. Slow lane: it starts
the app once.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from tests._agent_worker import AgentProcess
from tests.fixtures.field_image_dataset import build_field_image_dataset

pytestmark = [pytest.mark.slow, pytest.mark.timeout(300)]

GRID = {"wells": ["A01", "B02"], "channels": [{"channel": "gfp", "outlines": True}], "fovs": ["2"], "timepoints_h": [24, 48]}
CELLS = {"sort_by": "GFP Mean Intensity", "count": 6}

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
    build_layout.image_table_apply_spec(ctx, held["spec"], render=False)
    controller.image_table_generate(ctx)
    page = images(export._build_export_figure(ctx, cell_max_px=960)[0])
    mine = held["_build_figure"]
    grid = max(int(np.abs(a - b).max()) for a, b in zip(mine, page, strict=True))
    cells = held["_sheet"]
    from review.features.image_browser.cell_browser.controller import read_channels
    start = ctx.runtime.cell_browser.state          # what Generate takes from a page that nothing was set on
    loader, got = CellImageLoader(ctx), {}
    loader.cell_ready.connect(lambda p: got.__setitem__(p["index"], p["rgb"]), Qt.ConnectionType.DirectConnection)
    loader.load_page([at for at, _rgb in cells], 0, read_channels(ctx), start.want_boundaries, 1, use_tophat=start.want_tophat)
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
spy(cell_images, "_sheet", lambda args, made: [(c.at, c.rgb) for c in args[1]])
A.METHODS_HERE["describe_dataset"] = looked_at
sys.exit(A.main())
"""


#: The same for a dataset whose Image Table was saved: the person opens it, exports its movie and its figure, and changes nothing.
_AT_THE_SAVED_PAGE = """
import io, sys
import allwell_agent as A
from review.features.agent import image_grid
held = {}
def drawn(made):
    fig, kwargs = made
    out = io.BytesIO()
    fig.savefig(out, format="png", dpi=80, **{k: v for k, v in kwargs.items() if k != "_dpi"})
    return out.getvalue()
real = image_grid._build_figure
def kept(*args, **kwargs):
    made = real(*args, **kwargs)
    held.setdefault("grid", drawn(made))
    return made
image_grid._build_figure = kept
def looked_at(worker, params):
    from review.features.image_browser.controller import build_image_browser_subtab
    from review.features.image_browser.image_table import _movie, build_layout, builder_view, controller, export
    from review.core.view_state_controller import apply_pending_tab_state
    ctx = worker.app._ctx
    waiting = "Image Table" in ctx.runtime.view_state.pending
    ctx.runtime.centre.build_pending("Image Browser")
    tabs = ctx.runtime.image_browser.subtabs
    build_image_browser_subtab(ctx, next(i for i in range(tabs.count()) if tabs.tabText(i) == "Image Table"))
    apply_pending_tab_state(ctx, "Image Table")
    build_layout.image_table_apply_spec(ctx, builder_view.builder_spec(ctx), render=False)
    from dataclasses import replace
    _movie.render_movie(ctx, "theirs/m.tif", replace(_movie.movie_options(ctx), fmt="tif"), ffmpeg=None)
    controller.image_table_generate(ctx)
    export._export_opts(ctx)["transparent_bg"] = False        # the one thing a request sets otherwise: white behind the picture
    page = drawn(export._build_export_figure(ctx, cell_max_px=960))
    return {"waiting": waiting, "same": page == held["grid"], "bytes": len(page)}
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
        after = worker.ask("image_grid", **GRID)["result"]
        assert after["png"] == grid["png"] and after["drawn"]["from_the_saved_page"], "it is now the page as the person has it"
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
        listed = worker.ask("cell_images", saved_list="Brightest")["result"]["drawn"]
        assert len(listed["cells"]) == 2
        changed = {k for k, v in _snapshot(root).items() if before.get(k) != v}
        assert changed - {"out/provenance.jsonl"} == {"out/cell_sets.json"}
    with AgentProcess(tmp_path) as worker:
        assert worker.ask("open_dataset", path=str(root))["ok"]
        assert [row["name"] for row in worker.ask("cell_lists")["result"]["lists"]] == ["Brightest"]
        assert worker.ask("save_cell_list", restore=saved["before"])["result"]["list"] is None
        assert worker.ask("cell_lists")["result"]["lists"] == []


def test_with_nothing_asked_the_worker_shows_the_image_table_as_it_was_saved(tmp_path):
    """Every saved value is another than the page starts with: wells, times, field, layout, channel, window, colors, outlines,
    crop, names in the images, pixel size, scale bar, fonts, and the movie's speed."""
    import tifffile

    root = build_field_image_dataset(tmp_path / "plate")
    gfp = {"channel": "gfp", "render": "corrected", "boundary": True, "colormap": "Magenta", "lut_min": 150.0, "lut_max": 900.0}
    page = {"row_dims": ["channel"], "col_dims": ["well"], "channel_opts": {"GFP": gfp}, "active_wells": ["A01", "B02"],
            "active_timepoints": ["24h", "48h"], "fixed_vals": {"fov": "2", "timepoint": "24h"}, "rows": 1, "cols": 2,
            "crop": [5, 10, 85, 130], "label_mode": "identity", "label_color": "Yellow", "pixel_size_um": 0.5, "scale_bar_um": 20.0,
            "label_font_pt": 20, "cell_gap": 9, "movie_fps": 7, "movie_show_time": False}
    (root / "out" / "persistence.json").write_text(json.dumps({"view_state": {"schema_version": 1, "tabs": {"Image Table": page}}}))
    for name in ("theirs", "mine"):
        (tmp_path / name).mkdir()
    with AgentProcess(tmp_path, _AT_THE_SAVED_PAGE) as worker:
        assert worker.ask("open_dataset", path=str(root))["ok"]
        drawn = worker.ask("image_grid")["result"]["drawn"]
        assert drawn["windows"]["GFP"]["set_by"] == "the saved page" and drawn["columns"] == [{"well": "A01"}, {"well": "B02"}]
        film = worker.ask("image_movie", destination=str(tmp_path / "mine" / "m.tif"))["result"]
        said = worker.ask("describe_dataset")
        assert said["ok"], said["error"]
        assert said["result"]["waiting"] is True, "a request leaves the saved page for the person who opens it"
        assert said["result"]["same"] is True and said["result"]["bytes"] > 10_000
        mine, theirs = (tifffile.imread(tmp_path / name / "m.tif") for name in ("mine", "theirs"))
        assert film["frames_per_second"] == 7 and mine.shape == (2, 80, 249, 3)
        np.testing.assert_array_equal(mine, theirs)
        assert worker.ask("image_grid")["result"]["drawn"] == drawn, "nor does the person's page move the next answer"
