"""The 3-D spot count on every surface that lists, plots or cuts it (review findings 3, 4, 7 and the 2-D hiding).

* **Property lists**: in a dataset that is not a whole-volume run the metric ``smFISH Spots (3-D)`` is
  *not listed* by any list; in a volume dataset the voxel count reads ``smFISH Count (voxels)`` in the band's list and in the
  Line / Bar plots' own combos too, and the 3-D spot count is greyed, with its reason, for a channel without its column.
* **The aggregate scatter** reads the metric's own column (the stat string it is composed to must parse back to it) and cuts it
  with its own cutoff.
* **The cutoff**: ``ThreshSpots3DOn`` is a row of its own. A cell's voxels and the spots they form are tallies of
  different things, so each count is judged against its own number whichever the other is set to: through the resolver every
  plot reads, through the quick-edit on the Plotting band, through the sidecar, and through the Cell Gating table's box.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from review.core.channel_state import ChannelState  # noqa: E402
from review.features.scatter.collect import collect_scatter_agg_data  # noqa: E402
from tests.test_scatter_agg_count_cutoff import _ctx as _agg_ctx, _well_df  # noqa: E402
from tests._real_state import app_state, viewer_ctx

SPOTS = "smFISH Spots (3-D)"
VOLUME = {"handling": "volume", "planes_total": 5, "plane_indices": [0, 1, 2, 3, 4], "z_step_um": 0.5}


def _state_ctx(*, volume=True, smfish=("mcherry", "gfp"), spots3d=("mcherry",), active_metric="mean_intensity",
               active_channel="mcherry"):
    channel = ChannelState(smfish_channels=set(smfish), smfish_spots3d_channels=set(spots3d),
                           fluor_channels=["mcherry", "gfp"], active_channel=active_channel, active_metric=active_metric)
    dataset = SimpleNamespace(pipeline_info={"z": dict(VOLUME)} if volume else {}, data_dir="x")
    cell_gating = SimpleNamespace(thresh_frac_on={}, fluor_gates={}, thresh_count_on={}, thresh_spots3d_on={})
    return viewer_ctx(state=app_state(channel=channel, dataset=dataset, cell_gating=cell_gating))


# ── the lists ────────────────────────────────────────────────────────────────────────────────────────────────────────


def _band_labels(ctx, channel="mcherry"):
    from review.core.channel_state_controller import metric_options

    return {o.value: o for o in metric_options(ctx, channel_entry=channel, smfish_channel=channel, include_fraction=True)}


def test_a_2d_dataset_lists_no_3d_spot_metric_anywhere(qtbot):
    from PySide6.QtWidgets import QComboBox

    from review.core.channel_state_controller import populate_metric_combo
    from review.features.batch_export.line_panel import LineBatchExportPanel

    ctx = _state_ctx(volume=False, spots3d=())
    assert SPOTS not in _band_labels(ctx)
    combo = QComboBox()
    qtbot.addWidget(combo)
    populate_metric_combo(ctx, combo, channel_entry="mcherry", smfish_channel="mcherry")
    assert SPOTS not in [combo.itemText(i) for i in range(combo.count())]
    panel = SimpleNamespace(_picks={"x": SimpleNamespace(channel="mcherry", include_fraction=True)}, _ctx=ctx)
    assert SPOTS not in [label for label, _ in LineBatchExportPanel._property_items(panel, "x")]


def test_a_greyed_smfish_count_keeps_its_earlier_words_in_a_2d_dataset():
    from review.core.channel_state_controller import NO_SMFISH_TIP

    assert NO_SMFISH_TIP == "This channel has no smFISH count column."
    ctx = _state_ctx(volume=False, smfish=("mcherry",), spots3d=())
    grey = _band_labels(ctx, "gfp")["smFISH Count"]
    assert not grey.enabled and grey.tip == NO_SMFISH_TIP


def test_a_volume_dataset_lists_the_spot_metric_greyed_for_a_channel_without_its_column():
    from review.core.channel_state_controller import NO_SPOTS3D_TIP

    ctx = _state_ctx()
    assert _band_labels(ctx, "mcherry")[SPOTS].enabled
    grey = _band_labels(ctx, "gfp")[SPOTS]
    assert not grey.enabled and grey.tip == NO_SPOTS3D_TIP


def test_the_line_and_bar_combos_say_voxels_and_still_resolve_the_stored_label(qtbot):
    """``populate_metric_combo`` fills the Line and Bar plots' own Property combos; its items read ``smFISH Count (voxels)``
    while what every reader resolves, the item's data, stays ``smFISH Count``."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QComboBox

    from review.core.channel_state_controller import find_metric_item, metric_combo_label, populate_metric_combo

    ctx = _state_ctx(active_metric="smfish_count")
    combo = QComboBox()
    qtbot.addWidget(combo)
    populate_metric_combo(ctx, combo, channel_entry="mcherry", smfish_channel="mcherry")
    texts = [combo.itemText(i) for i in range(combo.count())]
    assert "smFISH Count (voxels)" in texts and "smFISH Count" not in texts
    assert combo.currentText() == "smFISH Count (voxels)", "the active metric is the one shown, under its new words"
    assert metric_combo_label(combo) == "smFISH Count", "what a reader resolves is the stored label"
    assert find_metric_item(combo, "smFISH Count") == combo.currentIndex()
    populate_metric_combo(ctx, combo, channel_entry="gfp", smfish_channel="gfp")
    flags = combo.itemData(find_metric_item(combo, SPOTS), Qt.UserRole - 1)
    assert flags == int(Qt.ItemFlag.ItemIsSelectable.value), "gfp has no 3-D spot column, so its item is greyed"
    assert combo.itemData(find_metric_item(combo, "smFISH Count"), Qt.UserRole - 1) is None, "gfp does carry the count"


def test_the_batch_export_list_says_voxels_in_a_volume_dataset():
    from review.features.batch_export.controls import _property_options

    ctx = _state_ctx()
    panel = SimpleNamespace(_picks={"x": SimpleNamespace(channel="mcherry", include_fraction=False)}, _ctx=ctx)
    from review.features.batch_export.line_panel import LineBatchExportPanel

    panel._property_items = lambda attr: LineBatchExportPanel._property_items(panel, attr)
    shown = {o.value: o.label for o in _property_options("x")(SimpleNamespace(panel=panel))}
    assert shown["smFISH Count"] == "smFISH Count (voxels)" and shown[SPOTS] == SPOTS


def test_a_greyed_spot_metric_in_the_batch_export_list_says_why_it_is_greyed_not_that_there_is_no_count():
    """A channel with a voxel count but no 3-D spot column is greyed for the spots, and the reason is the spots' own."""
    from review.core.channel_state_controller import NO_SPOTS3D_TIP
    from review.features.batch_export.line_panel import LineBatchExportPanel
    from review.features.batch_export.controls import NO_SMFISH, _property_options

    ctx = _state_ctx()
    panel = SimpleNamespace(_picks={"x": SimpleNamespace(channel="gfp", include_fraction=False)}, _ctx=ctx)
    panel._property_items = lambda attr: LineBatchExportPanel._property_items(panel, attr)
    shown = {o.value: o for o in _property_options("x")(SimpleNamespace(panel=panel))}
    assert not shown[SPOTS].enabled and shown[SPOTS].tip == NO_SPOTS3D_TIP
    assert shown["smFISH Count"].enabled, "gfp does carry the count"

    ctx = _state_ctx(smfish=("mcherry",), spots3d=("mcherry",))
    panel = SimpleNamespace(_picks={"x": SimpleNamespace(channel="gfp", include_fraction=False)}, _ctx=ctx)
    panel._property_items = lambda attr: LineBatchExportPanel._property_items(panel, attr)
    shown = {o.value: o for o in _property_options("x")(SimpleNamespace(panel=panel))}
    assert not shown["smFISH Count"].enabled and shown["smFISH Count"].tip == NO_SMFISH


# ── the aggregate scatter ────────────────────────────────────────────────────────────────────────────────────────────


def _agg(thresh_count=None, thresh_spots=None):
    frame = _well_df([10, 20, 30, 40]).assign(w3cy5_smfish_spots3d=[0, 1, 2, 3])
    ctx = _agg_ctx({"A01": frame}, thresh_count_on=thresh_count)
    ctx.state.cell_gating.thresh_spots3d_on = dict(thresh_spots or {})
    return ctx


def _mean(ctx, stat):
    out = collect_scatter_agg_data(ctx, stat, stat, [24.0], well_colors=["#000000"])
    (point,) = out.values()
    return point["x"][0]


def test_the_stat_string_of_the_spot_metric_parses_back_to_its_own_column():
    from review.features.scatter.controller import compose_scatter_agg_stat

    ctx = _agg()
    assert compose_scatter_agg_stat(ctx, "W3CY5", SPOTS) == "smFISH Spots 3D W3CY5"
    assert compose_scatter_agg_stat(ctx, "W3CY5", "smFISH Count") == "smFISH Count W3CY5"
    assert _mean(ctx, compose_scatter_agg_stat(ctx, "W3CY5", SPOTS)) == 1.5, "the mean of the spots3d column, not the voxel column's 25"
    assert _mean(ctx, compose_scatter_agg_stat(ctx, "W3CY5", "smFISH Count")) == 25.0


def test_each_count_axis_is_cut_by_its_own_cutoff_whatever_the_other_is_set_to():
    from review.features.scatter.controller import compose_scatter_agg_stat

    spots = lambda ctx: _mean(ctx, compose_scatter_agg_stat(ctx, "W3CY5", SPOTS))           # noqa: E731
    voxels = lambda ctx: _mean(ctx, compose_scatter_agg_stat(ctx, "W3CY5", "smFISH Count"))  # noqa: E731
    # A voxel cutoff above every spot count must not empty the spot axis; a spot cutoff above every voxel count (none: 40 > 3)
    # is checked the other way round by a spot cutoff the voxel column would pass.
    assert spots(_agg(thresh_count={"w3cy5": 100.0}, thresh_spots={"w3cy5": 1.0})) == 2.5, "cells with more than 1 spot: 2 and 3"
    assert voxels(_agg(thresh_count={"w3cy5": 15.0}, thresh_spots={"w3cy5": 99.0})) == 30.0, "cells over 15 voxels: 20, 30, 40"
    assert spots(_agg(thresh_count={"w3cy5": 100.0})) == 1.5, "the spot cutoff left at its default admits every cell"


def test_the_empty_message_names_the_spot_cutoff_when_it_cut_every_cell():
    from review.features.scatter._messages import agg_empty_message

    ctx = _agg(thresh_spots={"w3cy5": 50.0})
    sink: dict = {}
    collect_scatter_agg_data(ctx, "smFISH Spots 3D W3CY5", "smFISH Spots 3D W3CY5", [24.0], well_colors=["#000000"], cut_sink=sink)
    message = agg_empty_message(ctx, sink)
    assert "ThreshSpots3DOn" in message and "ThreshCountOn" not in message and "3-D spot count > 50 kept 0 of 4" in message


# ── the cutoff ───────────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_resolver_reads_each_counts_own_cutoff():
    from review.domain.cutoffs import on_cutoff_for_column

    ctx = _state_ctx()
    ctx.state.cell_gating.thresh_count_on = {"mcherry": 7.0}
    ctx.state.cell_gating.thresh_spots3d_on = {"mcherry": 2.0}
    assert on_cutoff_for_column(ctx, "mcherry_smfish_count") == 7.0
    assert on_cutoff_for_column(ctx, "mcherry_smfish_spots3d") == 2.0
    ctx.state.cell_gating.thresh_spots3d_on = {}
    assert on_cutoff_for_column(ctx, "mcherry_smfish_spots3d") == -1.0, "its default admits every cell, as the voxel count's does"


def test_the_gating_block_writes_and_reads_the_spot_cutoff_apart_from_the_voxel_one():
    from review.domain.gating_state import build_gating_block
    from review.persistence.cell_gating import write_gating_block_to_slice

    block = build_gating_block({}, {}, thresh_count_on={"mcherry": 7.0}, thresh_spots3d_on={"mcherry": 2.0, "gfp": -1.0})
    assert block == {"thresh_count_on": {"mcherry": 7.0}, "thresh_spots3d_on": {"mcherry": 2.0}}, "a default is not written"
    cg = _state_ctx().state.cell_gating
    cg.scatter_gates, cg.gating_choices, cg.thresh_choices, cg.fov_selection = [], None, None, None
    write_gating_block_to_slice(cg, block)
    assert cg.thresh_count_on == {"mcherry": 7.0} and cg.thresh_spots3d_on == {"mcherry": 2.0}
    older = {"thresh_count_on": {"mcherry": 7.0}}
    cg2 = _state_ctx().state.cell_gating
    cg2.scatter_gates, cg2.gating_choices, cg2.thresh_choices, cg2.fov_selection = [], None, None, None
    write_gating_block_to_slice(cg2, older)
    assert cg2.thresh_spots3d_on == {}, "a sidecar from before the column existed has no such row"


def _quick_edit_ctx(active_metric):
    from PySide6.QtWidgets import QLineEdit

    ctx = _state_ctx(active_metric=active_metric)
    ctx.state.cell_gating.thresh_count_on = {"mcherry": 7.0}
    ctx.state.cell_gating.thresh_spots3d_on = {"mcherry": 2.0}
    edits = {"frac": QLineEdit("50.0"), "count": QLineEdit("7.0"), "spots3d": QLineEdit("2.0")}
    called: list[str] = []
    ctx.runtime = SimpleNamespace(cell_gating=SimpleNamespace(
        fluor_gate_edits={}, thresh_frac_edits={"mcherry": edits["frac"]}, thresh_count_edits={"mcherry": edits["count"]},
        thresh_spots3d_edits={"mcherry": edits["spots3d"]}))
    ctx.features = SimpleNamespace(call=lambda name, _ctx: called.append(name))
    return ctx, edits, called


@pytest.mark.parametrize(("metric", "shown", "written", "service"), [
    ("smfish_spots3d", 2.0, "spots3d", "cell_gating.threshold_spots3d_on_changed"),
    ("smfish_count", 7.0, "count", "cell_gating.threshold_count_on_changed"),
])
def test_the_band_quick_edit_shows_and_writes_the_active_counts_own_cutoff(qtbot, metric, shown, written, service):
    from review.core.channel_state_controller import (
        ON_SPOTS3D_TIP, ON_VOXELS_TIP, quick_edit_cutoff, quick_edit_cutoff_tip, set_on_cutoff)

    ctx, edits, called = _quick_edit_ctx(metric)
    for edit in edits.values():
        qtbot.addWidget(edit)
    assert quick_edit_cutoff(ctx, "mcherry") == shown
    assert quick_edit_cutoff_tip(ctx) == (ON_SPOTS3D_TIP if metric == "smfish_spots3d" else ON_VOXELS_TIP)
    set_on_cutoff(ctx, 9, "mcherry")
    assert called == [service]
    assert {name: edit.text() for name, edit in edits.items()} == {
        "frac": "50.0", "count": "9.0" if written == "count" else "7.0", "spots3d": "9.0" if written == "spots3d" else "2.0"}


@pytest.mark.parametrize(("volume", "metric", "caption", "tip"), [
    (True, "smfish_count", "ON voxels", "ON_VOXELS_TIP"),
    (True, "smfish_spots3d", "ON spots", "ON_SPOTS3D_TIP"),
    (False, "smfish_count", "ON spots", "ON_COUNT_TIP"),
])
def test_the_quick_edit_names_what_its_cutoff_counts(volume, metric, caption, tip):
    """In a whole-volume dataset the voxel count's box is captioned and explained as voxels (Cell Gating heads that
    column "voxel count"); the 3-D spot count's is spots; a 2-D dataset keeps its earlier words."""
    from review.core import channel_state_controller as csc

    ctx = _state_ctx(volume=volume, active_metric=metric, spots3d=("mcherry",) if volume else ())
    count = csc.quick_edit_cutoff_is_count(ctx, "mcherry")
    assert count is True
    assert csc.on_cutoff_caption(count, voxels=csc.quick_edit_cutoff_is_voxels(ctx, "mcherry")) == caption
    assert csc.quick_edit_cutoff_tip(ctx, "mcherry") == getattr(csc, tip)
    assert getattr(csc, tip) != (csc.ON_COUNT_TIP if tip != "ON_COUNT_TIP" else csc.ON_VOXELS_TIP)


def test_the_intensity_quick_edit_is_never_captioned_voxels():
    from review.core import channel_state_controller as csc

    ctx = _state_ctx(volume=True, active_metric="mean_intensity")
    assert csc.quick_edit_cutoff_is_voxels(ctx, "mcherry") is False
    assert csc.on_cutoff_caption(False, voxels=csc.quick_edit_cutoff_is_voxels(ctx, "mcherry")) == "ON threshold"


def test_a_channel_without_the_spot_column_keeps_the_intensity_cutoff_in_the_quick_edit():
    from review.core.channel_state_controller import quick_edit_cutoff_is_count

    ctx = _state_ctx(active_metric="smfish_spots3d")
    assert quick_edit_cutoff_is_count(ctx, "mcherry") is True
    assert quick_edit_cutoff_is_count(ctx, "gfp") is False, "gfp has a count column but no 3-D spot column to cut"


# ── the Cell Gating table ────────────────────────────────────────────────────────────────────────────────────────────


def _gating_table(qtbot, *, volume):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.home.cell_gating.controller import _cell_gating_build_channel_controls

    inner, thresh_inner = QWidget(), QWidget()
    QVBoxLayout(inner)
    QVBoxLayout(thresh_inner)
    qtbot.addWidget(inner)
    qtbot.addWidget(thresh_inner)
    ctx = _state_ctx(volume=volume)
    ctx.state.channel.ratio_metrics = []
    ctx.runtime = SimpleNamespace(cell_gating=SimpleNamespace(
        inner=inner, thresh_inner=thresh_inner,
        fluor_gate_edits={}, thresh_frac_edits={}, thresh_count_edits={}, thresh_spots3d_edits={}))
    _cell_gating_build_channel_controls(ctx)
    return ctx


def test_a_volume_dataset_gets_a_spot_cutoff_box_for_the_channel_that_has_the_column(qtbot):
    from review.features.home.cell_gating.controller import _cell_gating_sync_gate_state

    ctx = _gating_table(qtbot, volume=True)
    edits = ctx.runtime.cell_gating.thresh_spots3d_edits
    assert set(edits) == {"mcherry"}, "gfp has a count column but no 3-D spot column"
    assert set(ctx.runtime.cell_gating.thresh_count_edits) == {"mcherry", "gfp"}
    assert edits["mcherry"].text() == "-1.0" and ctx.state.cell_gating.thresh_spots3d_on == {"mcherry": -1.0}
    edits["mcherry"].setText("3")
    _cell_gating_sync_gate_state(ctx)
    assert ctx.state.cell_gating.thresh_spots3d_on == {"mcherry": 3.0}
    assert ctx.state.cell_gating.thresh_count_on == {"mcherry": -1.0, "gfp": -1.0}, "the voxel cutoff is not the spot cutoff"


def test_a_2d_dataset_has_no_spot_cutoff_box_or_column(qtbot):
    from review.features.home.cell_gating.gating_compute import gate_table_headers

    ctx = _gating_table(qtbot, volume=False)
    assert ctx.runtime.cell_gating.thresh_spots3d_edits == {}
    assert len(gate_table_headers("on")) == 2 and len(gate_table_headers("on", volume=True)) == 3
    assert gate_table_headers("on", volume=True)[1][0] == "ON >\n(ThreshCountOn, voxel count)"
    assert gate_table_headers("on", volume=True)[2][0] == "ON >\n(ThreshSpots3DOn, 3-D spot count)"
