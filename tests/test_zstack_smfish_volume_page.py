"""V9: the smFISH page in a whole-volume dataset, through the real page builder in the minimal shell (CLAUDE.md §7.8 rule 3).

Four things the page does for a volume dataset, each asserted at the boundary the user (or the worker) sees:

* the title says the plane's spots **and** the frame's two whole-cell totals, as the CSV columns count them;
* a frame that cannot be counted says so in the title, with the reason, rather than reading like a 2-D page;
* the totals are counted once per (frame, threshold), not on every redraw (a LUT drag release or an overlay toggle
  changes neither, and the count is a 3-D connected-component labelling of the whole stack);
* *Apply global threshold*, pressed through the page's own handler, hands the worker ``volume`` as the dataset says.

The frame holds two cells. Cell 1 carries a spot on planes 1-3 (3 voxels, 1 spot); cell 2 carries one on plane 0 only
(1 voxel, 1 spot). The page opens at page 0, so the plane's spots (1) differ from the frame's totals (4 voxels, 2 spots):
a title that counted the plane only, or the totals of the wrong plane, names itself.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from review.core.ui_helpers import refresh_empty_state_pages  # noqa: E402
from tests.test_zstack_smfish import MEMBER, MASK_MEMBER, _tif, _zip  # noqa: E402

H, W, PLANES = 24, 32, 5
THRESHOLD = "5"
VOLUME_BLOCK = {"handling": "volume", "planes_total": PLANES, "plane_indices": list(range(PLANES)), "z_step_um": 0.5}


def _stacks(label_planes: int = PLANES) -> tuple[np.ndarray, np.ndarray]:
    log = np.zeros((PLANES, H, W), np.float32)
    log[1:4, 10, 12] = 9.0                      # cell 1: one spot on three planes
    log[0, 20, 4] = 9.0                         # cell 2: one spot on plane 0
    labels = np.zeros((label_planes, H, W), np.uint16)
    labels[:, 8:16, 10:22] = 1
    labels[:, 18:23, 2:7] = 2
    return log, labels


def _dataset(root: Path, z_block: dict | None, *, label_planes: int = PLANES) -> Path:
    from tests.fixtures.mini_dataset import build_mini_dataset

    out = build_mini_dataset(root / "out", with_smfish=True)
    info = json.loads((out / "pipeline_info.json").read_text())
    info.update({"schema": "experiment:channel:well:fov:timepoint", "fov_index": 3, "tp_index": 4,
                 "available_timepoints": ["24h"], "smfish_tokens": ["mcherry"]})
    if z_block is not None:
        info["z"] = z_block
    (out / "pipeline_info.json").write_text(json.dumps(info))
    log, labels = _stacks(label_planes)
    _zip(root / "in" / "A01.zip", {f"{MEMBER}.tif": _tif(log.astype(np.uint16))})
    _zip(out / "A01_out.zip", {f"{MEMBER}_smfish.tif": _tif(log), MASK_MEMBER: _tif(labels)})
    return out


def _page(qtbot, tmp_path, z_block=VOLUME_BLOCK, **kwargs):
    from review.features.smfish import tab_view
    from tests._minimal_shell import build_page

    out = _dataset(tmp_path, z_block, **kwargs)
    ctx, _window, _frame, _bands = build_page(qtbot, "smFISH", out)
    ctx.state.dataset.in_dir = tmp_path / "in"
    ctx.state.selection.selected_wells = {"A01"}
    ctx.state.smfish.threshold = THRESHOLD
    tab_view.smfish_sync_from_app(ctx)
    refresh_empty_state_pages(ctx.window)
    return ctx


def _title(ctx) -> str:
    from review.features.smfish import tab_view

    tab_view._smfish_redraw(ctx)
    return ctx.runtime.smfish.ax_img.get_title()


def test_a_volume_page_titles_the_plane_and_the_whole_cell_totals(qtbot, tmp_path):
    page = _page(qtbot, tmp_path)
    assert _title(page) == ("Spots above threshold on this plane: 1\n"
                            "Whole cells, in 3-D: 4 voxels, 2 spots (the outlines and circles mark this plane only)")


def test_a_2d_page_keeps_its_one_line_title(qtbot, tmp_path):
    from tests.test_zstack_smfish import MAX_BLOCK, _page as flat_page

    page = flat_page(qtbot, tmp_path, MAX_BLOCK)
    page.state.smfish.threshold = "0"
    assert _title(page) == "Spots above threshold: 96"


def test_a_frame_that_cannot_be_counted_says_so_in_the_title(qtbot, tmp_path):
    page = _page(qtbot, tmp_path, label_planes=4)                 # four label planes against five smFISH planes
    title = _title(page)
    assert title.splitlines()[0].startswith("Spots above threshold on this plane:")
    assert title.splitlines()[1] == (f"Whole cells, in 3-D: not counted, the smFISH stack is {(PLANES, H, W)} "
                                     f"but the labels are {(4, H, W)}")


def test_the_totals_are_counted_once_per_frame_and_threshold(qtbot, tmp_path, monkeypatch):
    from review.features.smfish import tab_view

    calls: list[float] = []
    real = tab_view.whole_cell_totals
    monkeypatch.setattr(tab_view, "whole_cell_totals",
                        lambda image, labels, threshold: calls.append(threshold) or real(image, labels, threshold))
    page = _page(qtbot, tmp_path)               # opening the page draws it (possibly more than once) at the one threshold
    first = _title(page)
    assert calls == [5.0], "however often opening the page redrew, the frame was counted once at this threshold"
    for _ in range(3):                           # a redraw that changes neither the frame nor the threshold
        assert _title(page) == first
    assert calls == [5.0], "three further redraws at the same threshold must not count the 3-D stack again"
    page.state.smfish.threshold = "10"
    assert "0 voxels, 0 spots" in _title(page) and calls == [5.0, 10.0]
    page.state.smfish.threshold = THRESHOLD
    assert _title(page) == first and calls == [5.0, 10.0], "a threshold already counted for this frame is read back"
    tab_view._smfish_load_selected_images(page)  # a frame loaded again is a new frame
    assert _title(page) == first and calls == [5.0, 10.0, 5.0]


@pytest.mark.parametrize(("z_block", "volume"), [(VOLUME_BLOCK, True), ({"handling": "max", "planes_total": PLANES,
                                                                         "plane_indices": list(range(PLANES))}, False)])
def test_apply_global_threshold_hands_the_worker_the_dataset_s_handling(qtbot, tmp_path, monkeypatch, z_block, volume):
    from review.features.smfish import tab_view

    page = _page(qtbot, tmp_path, z_block)
    launched: list[dict] = []
    monkeypatch.setattr(tab_view, "apply_global_threshold_async", lambda **kwargs: launched.append(kwargs))
    tab_view._smfish_apply_pressed(page)
    assert len(launched) == 1 and launched[0]["volume"] is volume
    assert launched[0]["threshold"] == 5.0 and launched[0]["channel"] == "mcherry"
