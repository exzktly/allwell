"""A typed ThreshSpots3DOn is applied, saved, restored and reloaded — driven through the box a user types into.

The 3-D spot count's cutoff is a bank of its own beside the voxel count's ThreshCountOn (ruling Q103). Every test that
touched it before this file asserted the *derivation* (the resolver, the sidecar block, the table's cells) and none of them
pressed the box, so the edit could be wired to nothing — or to the voxel box's handler — and 69 tests stayed green.

Each test builds the shipped Cell Gating tab on a real context with a whole-volume dataset on disk, then goes in by the
control: the box in the table ``_cell_gating_build_channel_controls`` built, the ``editingFinished`` a user's Enter or
focus-out sends, and the file ``pipeline_info.json`` the edit has to reach.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("matplotlib")

CHANNEL = "mcherry"
VOLUME = {"handling": "volume", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "z_step_um": 0.5}


@pytest.fixture
def volume_gating(qtbot, tmp_path, monkeypatch):
    """``(ctx, data_dir)``: a whole-volume dataset with a voxel and a 3-D spot column for ``mcherry``, the tab built over it,
    the popup runner run inline (the thread is not what is measured here) and the redraw fan-out left out."""
    import pandas as pd
    from PySide6.QtWidgets import QWidget

    from review.core import progress_jobs
    from review.features.home.cell_gating import controller
    from review.features.home.cell_gating.controller import _cell_gating_build_channel_controls, cell_gating_load_cell_areas
    from review.features.home.cell_gating.tab_view import build_cell_gating_tab
    from tests._minimal_shell import load_dataset, minimal_shell
    from tests.fixtures.mini_dataset import build_mini_dataset

    data_dir = build_mini_dataset(tmp_path / "ds", n_fovs=2, with_smfish=True)
    for csv_path in data_dir.glob("mini_*.csv"):
        frame = pd.read_csv(csv_path)
        frame[f"{CHANNEL}_smfish_spots3d"] = range(len(frame))
        frame.to_csv(csv_path, index=False)
    info_path = data_dir / "pipeline_info.json"
    info = json.loads(info_path.read_text())
    info["z"] = dict(VOLUME)
    info_path.write_text(json.dumps(info))

    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, data_dir)
    parent = QWidget()
    qtbot.addWidget(parent)
    build_cell_gating_tab(ctx, parent)
    cell_gating_load_cell_areas(ctx)
    assert CHANNEL in ctx.state.channel.smfish_spots3d_channels, "the fixture must carry the 3-D spot column it is about"
    _cell_gating_build_channel_controls(ctx)

    monkeypatch.setattr(controller, "redraw_app", lambda _ctx: None)
    monkeypatch.setattr(controller, "cell_gating_start_gating_worker", lambda *_a, **_k: None)
    monkeypatch.setattr(
        progress_jobs, "run_in_background",
        lambda _ctx, *, work, on_done, **_kw: on_done(work(lambda *_a, **_k: None)))
    yield ctx, data_dir
    progress_jobs.stop_jobs(ctx)


def _saved_block(data_dir) -> dict:
    """The sidecar's cutoff rows (the block's Z provenance, which a volume save adds beside them, is not what is measured)."""
    block = json.loads((data_dir / "pipeline_info.json").read_text()).get("cell_gating", {})
    return {key: value for key, value in block.items() if key != "z_setting_at_save"}


def _type(box, text: str) -> None:
    """What a user does: type into the box and leave it."""
    box.setText(text)
    box.editingFinished.emit()


def test_typing_the_spot_cutoff_applies_it_and_saves_it_and_leaves_the_voxel_cutoff_alone(volume_gating):
    from review.core.channel_state_controller import count_cutoff_for_metric, get_thresh_count_on, get_thresh_spots3d_on

    ctx, data_dir = volume_gating
    spots_box = ctx.runtime.cell_gating.thresh_spots3d_edits[CHANNEL]
    voxel_box = ctx.runtime.cell_gating.thresh_count_edits[CHANNEL]
    assert spots_box is not voxel_box

    _type(spots_box, "3")

    assert ctx.state.cell_gating.thresh_spots3d_on == {CHANNEL: 3.0}, "the typed value reached the slice"
    assert get_thresh_spots3d_on(ctx, CHANNEL) == 3.0
    assert count_cutoff_for_metric(ctx, "smfish_spots3d", CHANNEL) == 3.0
    assert _saved_block(data_dir) == {"thresh_spots3d_on": {CHANNEL: 3.0}}, "and the sidecar, and only that row"
    assert get_thresh_count_on(ctx, CHANNEL) == -1.0 and "thresh_count_on" not in _saved_block(data_dir)
    assert voxel_box.text() == "-1.0"


def test_typing_the_voxel_cutoff_leaves_the_spot_cutoff_alone(volume_gating):
    ctx, data_dir = volume_gating
    _type(ctx.runtime.cell_gating.thresh_count_edits[CHANNEL], "8")
    assert _saved_block(data_dir) == {"thresh_count_on": {CHANNEL: 8.0}}
    assert ctx.state.cell_gating.thresh_spots3d_on == {CHANNEL: -1.0}


def test_a_restored_block_puts_its_spot_cutoff_back_in_the_box_and_drops_one_it_does_not_carry(volume_gating):
    from review.core.channel_state_controller import get_thresh_spots3d_on
    from review.persistence.cell_gating import restore_gating_block

    ctx, _data_dir = volume_gating
    box = ctx.runtime.cell_gating.thresh_spots3d_edits[CHANNEL]
    _type(box, "3")

    restore_gating_block(ctx, {"thresh_spots3d_on": {CHANNEL: 5.0}})
    assert ctx.state.cell_gating.thresh_spots3d_on == {CHANNEL: 5.0}
    assert box.text() == "5.0", "the restore reaches the box the user reads"

    restore_gating_block(ctx, {})
    assert ctx.state.cell_gating.thresh_spots3d_on == {}, "a block without the row clears the one the user typed after"
    assert get_thresh_spots3d_on(ctx, CHANNEL) == -1.0


def test_recalculating_the_channels_pushes_the_slices_spot_cutoff_into_a_stale_box(volume_gating):
    """With no saved block to mirror (the sidecar has none), the recalculation's own reload is what reseeds the boxes
    after the table was rebuilt: a box that still shows what it showed before would be copied back into the slice by the
    next edit's sync and saved over the value the slice holds."""
    from review.core.channel_state_controller import recalculate_threshold

    ctx, data_dir = volume_gating
    assert _saved_block(data_dir) == {}
    ctx.state.cell_gating.thresh_spots3d_on[CHANNEL] = 7.0
    box = ctx.runtime.cell_gating.thresh_spots3d_edits[CHANNEL]
    box.setText("9")                       # a box that disagrees with the slice

    recalculate_threshold(ctx)

    assert ctx.runtime.cell_gating.thresh_spots3d_edits[CHANNEL].text() == "7.0"
    assert ctx.runtime.cell_gating.thresh_count_edits[CHANNEL].text() == "-1.0"


def test_a_saved_spot_cutoff_reaches_the_box_through_apply_persisted_state(volume_gating):
    from review.features.home.cell_gating.controller import cell_gating_apply_persisted_state

    ctx, _data_dir = volume_gating
    ctx.state.cell_gating.thresh_spots3d_on[CHANNEL] = 4.0
    cell_gating_apply_persisted_state(ctx)
    assert ctx.runtime.cell_gating.thresh_spots3d_edits[CHANNEL].text() == "4.0"
    assert ctx.runtime.cell_gating.thresh_count_edits[CHANNEL].text() == "-1.0"
