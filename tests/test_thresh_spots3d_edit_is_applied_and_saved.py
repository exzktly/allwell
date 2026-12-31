"""A typed ThreshSpots3DOn is applied, saved, restored and reloaded — driven through the box a user types into.

The 3-D spot count's cutoff is a bank of its own beside the voxel count's ThreshCountOn. Every test that
touched it before this file asserted the *derivation* (the resolver, the sidecar block, the table's cells) and none of them
pressed the box, so the edit could be wired to nothing — or to the voxel box's handler — and 69 tests stayed green.

Each test builds the shipped Cell Gating tab on a real context with a whole-volume dataset on disk, then goes in by the
control: the box in the table ``_cell_gating_build_channel_controls`` built, the ``editingFinished`` a user's Enter or
focus-out sends, and the file ``pipeline_info.json`` the edit has to reach.
"""

from __future__ import annotations

from core.worker_bridge import stop_runtime_callable
import json
import types

import pytest

from review.domain.gating_state import COUNT_BANK, SPOTS3D_BANK

pytest.importorskip("PySide6")
pytest.importorskip("matplotlib")

CHANNEL = "mcherry"
VOLUME = {"handling": "volume", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "z_step_um": 0.5}


@pytest.fixture
def volume_gating(qtbot, tmp_path, monkeypatch):
    """``(ctx, data_dir)``: a whole-volume dataset with a voxel and a 3-D spot column for ``mcherry``, the tab built over it,
    the popup runner run inline (the thread is not what is measured here) and the redraw fan-out left out."""
    yield from _gating_over(qtbot, tmp_path, monkeypatch, volume=True)


@pytest.fixture
def plane_gating(qtbot, tmp_path, monkeypatch):
    """The same tab over a dataset that is not a whole-volume run (no ``z`` block: the 2-D case)."""
    yield from _gating_over(qtbot, tmp_path, monkeypatch, volume=False)


def _gating_over(qtbot, tmp_path, monkeypatch, *, volume: bool):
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
    if volume:
        info["z"] = dict(VOLUME)
    info_path.write_text(json.dumps(info))

    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, data_dir)
    parent = QWidget()
    qtbot.addWidget(parent)
    build_cell_gating_tab(ctx, parent)
    cell_gating_load_cell_areas(ctx)
    if volume:
        assert CHANNEL in ctx.state.channel.smfish_spots3d_channels, "the fixture must carry the 3-D spot column it is about"
    _cell_gating_build_channel_controls(ctx)

    monkeypatch.setattr(controller, "redraw_app", lambda _ctx: None)
    monkeypatch.setattr(controller, "cell_gating_start_gating_worker", lambda *_a, **_k: None)
    monkeypatch.setattr(
        progress_jobs, "run_in_background",
        lambda _ctx, *, work, on_done, **_kw: on_done(work(lambda *_a, **_k: None)))
    yield ctx, data_dir
    stop_runtime_callable(ctx.runtime, "jobs", "stop")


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


BANKS = [pytest.param(COUNT_BANK, id="voxel-count"), pytest.param(SPOTS3D_BANK, id="spots3d")]


def _other(bank):
    return SPOTS3D_BANK if bank is COUNT_BANK else COUNT_BANK


@pytest.mark.parametrize("bank", BANKS)
def test_a_restored_block_puts_its_cutoff_back_in_the_box_and_drops_one_it_does_not_carry(volume_gating, bank):
    from review.persistence.cell_gating import restore_gating_block

    ctx, _data_dir = volume_gating
    cg = ctx.state.cell_gating
    box = getattr(ctx.runtime.cell_gating, bank.edits_attr)[CHANNEL]
    _type(box, "3")

    restore_gating_block(ctx, {bank.values_attr: {CHANNEL: 5.0}})
    assert getattr(cg, bank.values_attr) == {CHANNEL: 5.0}
    assert box.text() == "5.0", "the restore reaches the box the user reads"
    assert getattr(cg, _other(bank).values_attr) == {}, "and leaves the other count's row empty"

    restore_gating_block(ctx, {})
    assert getattr(cg, bank.values_attr) == {}, "a block without the row clears the one the user typed after"


@pytest.mark.parametrize("bank", BANKS)
def test_recalculating_the_channels_pushes_the_slices_cutoff_into_a_stale_box(volume_gating, bank):
    """With no saved block to mirror (the sidecar has none), the recalculation's own reload is what reseeds the boxes
    after the table was rebuilt: a box that still shows what it showed before would be copied back into the slice by the
    next edit's sync and saved over the value the slice holds."""
    from review.core.channel_state_controller import recalculate_threshold

    ctx, data_dir = volume_gating
    assert _saved_block(data_dir) == {}
    getattr(ctx.state.cell_gating, bank.values_attr)[CHANNEL] = 7.0
    getattr(ctx.runtime.cell_gating, bank.edits_attr)[CHANNEL].setText("9")   # a box that disagrees with the slice

    recalculate_threshold(ctx)

    assert getattr(ctx.runtime.cell_gating, bank.edits_attr)[CHANNEL].text() == "7.0"
    assert getattr(ctx.runtime.cell_gating, _other(bank).edits_attr)[CHANNEL].text() == "-1.0"


@pytest.mark.parametrize("bank", BANKS)
def test_a_saved_cutoff_reaches_the_box_through_apply_persisted_state(volume_gating, bank):
    from review.features.home.cell_gating.controller import cell_gating_apply_persisted_state

    ctx, _data_dir = volume_gating
    getattr(ctx.state.cell_gating, bank.values_attr)[CHANNEL] = 4.0
    cell_gating_apply_persisted_state(ctx)
    assert getattr(ctx.runtime.cell_gating, bank.edits_attr)[CHANNEL].text() == "4.0"
    assert getattr(ctx.runtime.cell_gating, _other(bank).edits_attr)[CHANNEL].text() == "-1.0"


@pytest.mark.parametrize("bank", BANKS)
def test_opening_another_dataset_clears_the_previous_datasets_cutoff(volume_gating, bank):
    from review.core.load_controller import _reset_gating_state

    ctx, _data_dir = volume_gating
    cg = ctx.state.cell_gating
    getattr(cg, COUNT_BANK.values_attr)[CHANNEL] = 2.0
    getattr(cg, SPOTS3D_BANK.values_attr)[CHANNEL] = 6.0

    # The reset reads ``ctx.window._app_state`` (the transitional bridge), which the minimal shell's window lacks; the state
    # and the runtime under it are the real ones.
    _reset_gating_state(types.SimpleNamespace(window=types.SimpleNamespace(_app_state=ctx.state), runtime=ctx.runtime))

    assert getattr(cg, bank.values_attr) == {}, "a cutoff left behind would silently cut the next dataset's cells"


def test_the_voxel_box_of_a_volume_dataset_says_voxels_and_a_plane_dataset_keeps_its_spot_words(volume_gating, plane_gating):
    from review.core.channel_state_controller import ON_VOXELS_TIP
    from review.features.home.cell_gating.controller import _COUNT_CELL_TEXT

    volume_ctx, _ = volume_gating
    plane_ctx, _ = plane_gating
    assert (volume_ctx.runtime.cell_gating.thresh_count_edits[CHANNEL].toolTip() == ON_VOXELS_TIP)
    plane_tip = plane_ctx.runtime.cell_gating.thresh_count_edits[CHANNEL].toolTip()
    assert plane_tip == _COUNT_CELL_TEXT["count"][0]
    assert plane_tip.startswith("A cell is ON when its spot count is above this.")
    assert (volume_ctx.runtime.cell_gating.thresh_spots3d_edits[CHANNEL].toolTip()
            == _COUNT_CELL_TEXT["spots3d"][0]), "the 3-D spot box keeps its own words"


def _rebuild_as(ctx, volume: bool):
    from review.features.home.cell_gating.controller import _cell_gating_build_channel_controls

    info = dict(ctx.state.dataset.pipeline_info or {})
    if volume:
        info["z"] = dict(VOLUME)
    else:
        info.pop("z", None)
    ctx.state.dataset.pipeline_info = info
    _cell_gating_build_channel_controls(ctx)


def test_a_cached_voxel_box_takes_the_volume_tip_when_the_dataset_becomes_a_volume(plane_gating):
    from review.core.channel_state_controller import ON_VOXELS_TIP

    ctx, _ = plane_gating
    box = ctx.runtime.cell_gating.thresh_count_edits[CHANNEL]
    assert box.toolTip() != ON_VOXELS_TIP
    _rebuild_as(ctx, volume=True)
    assert ctx.runtime.cell_gating.thresh_count_edits[CHANNEL] is box, "the cached box is reused"
    assert box.toolTip() == ON_VOXELS_TIP


def test_a_cached_voxel_box_takes_the_spot_tip_back_when_the_dataset_stops_being_a_volume(volume_gating):
    from review.core.channel_state_controller import ON_VOXELS_TIP
    from review.features.home.cell_gating.controller import _COUNT_CELL_TEXT

    ctx, _ = volume_gating
    box = ctx.runtime.cell_gating.thresh_count_edits[CHANNEL]
    assert box.toolTip() == ON_VOXELS_TIP
    _rebuild_as(ctx, volume=False)
    assert ctx.runtime.cell_gating.thresh_count_edits[CHANNEL] is box, "the cached box is reused"
    assert box.toolTip() == _COUNT_CELL_TEXT["count"][0]


def test_a_dead_spots3d_box_is_dropped_when_the_dataset_stops_being_a_volume(volume_gating):
    """The 2-D CSVs here still carry the spots3d column (so the channel state says it supports the metric), and only the
    dataset's not being a volume run says the box has no place: the sweep must ask that, not only the channel."""
    ctx, _ = volume_gating
    assert ctx.state.channel.smfish_spots3d_channels, "the channel state still claims the column"
    assert CHANNEL in ctx.runtime.cell_gating.thresh_spots3d_edits
    _rebuild_as(ctx, volume=False)
    assert CHANNEL not in ctx.runtime.cell_gating.thresh_spots3d_edits
    assert CHANNEL in ctx.runtime.cell_gating.thresh_count_edits


# ── the table's columns, the edit's route and the words, each held to the bank it belongs to ──────────────────────────────


def _grid_of(ctx):
    from PySide6.QtWidgets import QGridLayout

    return ctx.runtime.cell_gating.thresh_inner.findChildren(QGridLayout)[0]


def _edit_maps(ctx) -> dict:
    cg = ctx.runtime.cell_gating
    return {"frac": cg.thresh_frac_edits, COUNT_BANK.kind: cg.thresh_count_edits, SPOTS3D_BANK.kind: cg.thresh_spots3d_edits}


@pytest.mark.parametrize("which, columns", [
    ("volume_gating", {1: "ThreshFracOn, per-cell MFI", 2: "ThreshCountOn, voxel count", 3: "ThreshSpots3DOn, 3-D spot count"}),
    ("plane_gating", {1: "ThreshFracOn, per-cell MFI", 2: "ThreshCountOn, spot count"}),
], ids=["volume", "plane"])
def test_each_threshold_box_sits_under_the_header_that_names_its_bank(request, which, columns):
    """Row 0 holds the header, the rows under it the boxes: the header's words must name the bank whose edit map holds the
    widget beneath it. Walks the real table, so a header loop and a box loop that drift apart (the boxes reversed, or
    starting one column over) is what fails."""
    ctx, _ = request.getfixturevalue(which)
    grid = _grid_of(ctx)
    maps = _edit_maps(ctx)
    kind_of_column = {1: "frac", 2: COUNT_BANK.kind, 3: SPOTS3D_BANK.kind}
    assert grid.columnCount() > max(columns) and (3 in columns or grid.itemAtPosition(0, 3) is None), "no column beyond the headers"
    for column, words in columns.items():
        header = grid.itemAtPosition(0, column).widget().text()
        assert f"({words})" in header, f"column {column} is headed {header!r}"
        edit_map = maps[kind_of_column[column]]
        boxes = [grid.itemAtPosition(row, column).widget() for row in range(1, grid.rowCount())
                 if grid.itemAtPosition(row, column) is not None]
        real = [box for box in boxes if box in edit_map.values()]
        assert real, f"column {column} ({words}) holds no box of its bank"
        for other_kind, other_map in maps.items():
            if other_kind != kind_of_column[column]:
                assert not any(box in other_map.values() for box in boxes), f"column {column} holds a box of bank {other_kind}"


@pytest.mark.parametrize("bank", BANKS)
def test_an_edit_of_each_banks_box_reaches_that_banks_own_service(volume_gating, monkeypatch, bank):
    """The route from a box to its handler is the bank's ``changed_service``, whatever the bank is; a hand-written
    kind -> handler map is what a further bank would have to be added to (a KeyError on its first edit)."""
    ctx, _ = volume_gating
    called: list[str] = []
    real_call = ctx.features.call
    monkeypatch.setattr(ctx.features, "call", lambda name, *a, **k: (called.append(name), real_call(name, *a, **k))[1],
                        raising=False)
    _type(getattr(ctx.runtime.cell_gating, bank.edits_attr)[CHANNEL], "4")
    assert called == [bank.changed_service]


def test_a_volume_banks_words_come_from_that_bank_not_from_the_voxel_count(volume_gating, monkeypatch):
    """Make the 3-D spot bank count voxels too (a stand-in for a further volume bank): its box and its header then carry
    its own quick-edit words (``ON_SPOTS3D_TIP``), not ThreshCountOn's ``ON_VOXELS_TIP``."""
    import dataclasses

    from review.core.channel_state_controller import ON_SPOTS3D_TIP, ON_VOXELS_TIP
    from review.features.home.cell_gating import gating_compute

    ctx, _ = volume_gating
    stand_in = dataclasses.replace(SPOTS3D_BANK, volume_quantity="voxel count")
    monkeypatch.setattr(gating_compute, "COUNT_CUTOFF_BANKS", (COUNT_BANK, stand_in))
    _rebuild_as(ctx, volume=True)
    assert ctx.runtime.cell_gating.thresh_spots3d_edits[CHANNEL].toolTip() == ON_SPOTS3D_TIP != ON_VOXELS_TIP
    assert gating_compute.gate_table_headers("on", volume=True)[2][1] == ON_SPOTS3D_TIP


def test_the_count_header_in_a_volume_dataset_says_voxels_in_its_tooltip_too():
    from review.core.channel_state_controller import ON_VOXELS_TIP
    from review.features.home.cell_gating.gating_compute import _COUNT_HEADER_TIPS, gate_table_headers

    header, tip = gate_table_headers("on", volume=True)[1]
    assert header == "ON >\n(ThreshCountOn, voxel count)" and tip == ON_VOXELS_TIP
    assert "carrying no spots" not in tip
    assert gate_table_headers("on")[1][1] == _COUNT_HEADER_TIPS["count"], "a plane dataset keeps its spot words"


def test_every_count_banks_words_are_written():
    """Each place that names a count bank's words by hand holds exactly the count banks' kinds."""
    from review.core.channel_state_controller import _QUICK_EDIT_COUNT_TIPS
    from review.domain.gating_state import COUNT_CUTOFF_BANKS
    from review.features.home.cell_gating.controller import _COUNT_CELL_TEXT
    from review.features.home.cell_gating.gating_compute import _COUNT_HEADER_TIPS

    kinds = {bank.kind for bank in COUNT_CUTOFF_BANKS}
    assert set(_COUNT_CELL_TEXT) == set(_COUNT_HEADER_TIPS) == set(_QUICK_EDIT_COUNT_TIPS) == kinds
