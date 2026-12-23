"""V8: in a whole-volume dataset the debris gate's size bound and the size classes judge the cell's volume.

The three volume columns reach the shape pickers by the catalogue alone (V3); what V8 adds is that the size bound and the
size classes read the volume (µm³, or voxels without a calibration) with the unit on every bound, while a 2-D dataset keeps
judging area in pixels with the same numbers, and ``AREA_COLS`` — the nanowell cell area and the population gate's
input — keeps its meaning. The panel test goes through the shipped ``build_qc_gate_controls`` (``test_focus_gate._stub_row``).
"""

from __future__ import annotations

import pandas as pd
import pytest
from PySide6.QtCore import Qt

from review.domain.qc_params import AREA_COLS, SIZE_COLS, QCParams, compute_qc_pass, size_column
from review.domain.size_classes import (
    SizeClass, SizeClassRule, area_column, classify_rows, diameter_text, diameter_um_from_volume,
)


def _volume_table(volumes=(50.0, 500.0), column="volume_um3", area=100.0) -> pd.DataFrame:
    """Two cells with the SAME footprint and different volumes: an area-judged gate treats them alike."""
    return pd.DataFrame({"nucleus_id": [1, 2][:len(volumes)], "shape_area": [area] * len(volumes),
                         "area_px": [area] * len(volumes), column: list(volumes),
                         "centroid_z_um": [3.0] * len(volumes), "centroid_z_index": [2.0] * len(volumes),
                         "z_extent_planes": [4] * len(volumes)})


def test_the_three_columns_reach_the_shape_pickers():
    from pipeline.shape_features import VOLUME_COLUMNS
    from review.data.data_loading import detect_shape_features
    from review.data.metric_labels import column_label

    df = _volume_table()
    found = detect_shape_features(df)
    assert [c for c in found if c in VOLUME_COLUMNS] == ["volume_um3", "centroid_z_um", "centroid_z_index",
                                                         "z_extent_planes"]
    assert [column_label(c) for c in ("volume_um3", "centroid_z_um", "z_extent_planes")] == [
        "Volume (µm³)", "Centroid (Z, µm)", "Z extent (planes)"]
    assert column_label("volume_vox") == "Volume (voxels)"


def test_the_debris_gate_judges_volume_in_a_volume_table():
    df = _volume_table()
    params = QCParams(enabled=True, min_area=100.0, size_unit="µm³")
    assert list(compute_qc_pass(df, params)) == [0, 1], "equal footprints, volumes 50 and 500, min 100 µm³"


def test_the_debris_gate_judges_voxels_when_there_is_no_calibration():
    df = _volume_table(volumes=(50, 500), column="volume_vox")
    assert list(compute_qc_pass(df, QCParams(enabled=True, min_area=100.0, size_unit="voxels"))) == [0, 1]


def test_a_2d_table_is_gated_on_area_as_before():
    df = pd.DataFrame({"shape_area": [50.0, 500.0, 100.0], "area_px": [50.0, 500.0, 100.0]})
    assert size_column(df.columns) == "shape_area"
    assert list(compute_qc_pass(df, QCParams(enabled=True, min_area=100.0, max_area=300.0))) == [0, 0, 1]
    bare = df[["area_px"]]
    assert size_column(bare.columns) == "area_px"
    assert list(compute_qc_pass(bare, QCParams(enabled=True, min_area=100.0))) == [0, 1, 1]
    # And the 2-D size classes judge the same area with the same numbers.
    rule = SizeClassRule.of(("small", "", "99"), ("big", "300", ""))
    assert list(classify_rows(df, rule)) == [0, 1, -1]


def test_size_class_bounds_print_sphere_diameters():
    # (6 * 113.097 / pi) ** (1/3) = 6.0 µm exactly: a sphere of diameter 6 has volume 36 pi = 113.097 µm³.
    assert diameter_um_from_volume(36.0 * 3.141592653589793) == pytest.approx(6.0)
    c = SizeClass("T", 50.0, 500.0)
    assert diameter_text(c, None, "µm³") == "≈ 4.6–9.8 µm"
    assert diameter_text(SizeClass("T", 113.097, None), 0.5, "µm³") == "≈ ≥ 6.0 µm"
    assert diameter_text(c, 0.5, "voxels") == "", "no scale, no diameter"
    # Not the circle formula: 50 'px' at 0.5 µm/px is ≈ 3.99 µm as a circle, and the volume text must not say that.
    assert diameter_text(c, 0.5, "px") == "≈ 4.0–12.6 µm"
    assert "µm³" in SizeClassRule.of(("a", "10", "20"), ("b", "30", "40"), unit="µm³").text()


def test_size_classes_judge_the_volume_column_of_a_volume_table():
    df = _volume_table(volumes=(50.0, 500.0))
    assert area_column(df.columns) == "volume_um3"
    rule = SizeClassRule.of(("small", "", "100"), ("big", "200", ""), unit="µm³")
    assert list(classify_rows(df, rule)) == [0, 1]
    # A rule typed in pixels is not applied to a volume column: not classified, rather than classified on the wrong thing.
    assert classify_rows(df, SizeClassRule.of(("small", "", "100"), ("big", "200", ""))) is None


def test_the_population_gate_s_area_columns_are_unchanged_and_the_nanowell_cell_table_reads_the_size_columns():
    from review.features.nanowell import collect

    assert AREA_COLS == ("shape_area", "area_px")
    # The nanowell page's size classes judge ``size_column`` of the cell table, so the table it reads for the crops carries
    # the volume columns too (tracker N10); before, they were read as the footprint area only and a µm³ rule never classified.
    assert collect.CELL_AREA_COLUMNS is SIZE_COLS
    assert SIZE_COLS == ("volume_um3", "volume_vox", "shape_area", "area_px")
    # The population gate reads every column a class may be judged on; for a 2-D rule that is the area columns' order.
    assert SIZE_COLS[2:] == AREA_COLS


def test_a_saved_unit_round_trips_and_a_pixel_save_reads_as_pixels():
    p = QCParams(enabled=True, min_area=5.0, size_unit="µm³",
                 size_classes=SizeClassRule.of(("a", "1", "2"), ("b", "3", "4"), unit="µm³"))
    again = QCParams.from_dict(p.to_dict())
    assert again == p and again.size_classes.unit == "µm³"
    old = QCParams.from_dict({"enabled": True, "min_area": 5.0})
    assert old.size_unit is None and "size_unit" not in old.to_dict()
    assert not old.size_bounds_apply("volume_um3") and old.size_bounds_apply("shape_area")


def test_a_pixel_bound_on_a_volume_table_judges_nothing():
    df = _volume_table()
    assert list(compute_qc_pass(df, QCParams(enabled=True, min_area=100.0))) == [1, 1]


def _panel_ctx(qtbot, params, frame):
    from types import SimpleNamespace

    from tests.test_focus_gate import _stub_row

    app = _stub_row(qtbot, {"A01": frame}, params)
    # The status line the panel writes to (``ctx.notify.set_status``), kept so a test can read what it said.
    app.said = []
    app._ctx.notify = SimpleNamespace(set_status=app.said.append)
    # What a load puts in the picker list (channel_state_controller.recalculate_threshold).
    from review.data.data_loading import detect_shape_features

    app._ctx.state.channel.shape_features = detect_shape_features(frame)
    from review.features.qc.tab_view import qc_gate_refresh_widgets

    qc_gate_refresh_widgets(app)        # a load refills the panel once the columns are known
    return app


def _type_into(qtbot, box, text: str) -> None:
    """What a person does to a size-class box: select what is there, type, leave the box."""
    box.selectAll()
    if text:
        qtbot.keyClicks(box, text)
    else:
        qtbot.keyClick(box, Qt.Key_Delete)
    box.editingFinished.emit()


def test_the_real_panel_names_the_unit_and_stamps_a_typed_bound(qtbot):
    from review.features.qc import controls
    from tests._panel_jobs import wait_for_panel_jobs

    app = _panel_ctx(qtbot, QCParams(enabled=True), _volume_table())
    w = app._qc_gate_widgets
    assert "µm³" in w["min_area"].toolTip() and controls.VOLUME_TIP.format(unit="µm³") == w["min_area"].toolTip()
    labels = [lbl.text() for lbl in app._row.findChildren(type(w["status"])) if lbl.text().startswith("Volume")]
    assert labels == ["Volume (µm³)"]
    w["min_area"].setText("100")
    w["min_area"].editingFinished.emit()
    wait_for_panel_jobs(qtbot, app._ctx)
    params = app._app_state.qc.params
    assert (params.min_area, params.size_unit) == (100.0, "µm³")
    assert list(app._app_state.dataset.cache["A01"]["QC_Pass"]) == [0, 1]


def test_a_pixel_bound_on_a_volume_dataset_stays_editable_with_its_reason_and_judges_nothing(qtbot):
    from review.domain.qc_params import size_unit_reason
    from review.features.qc import controls
    from tests._panel_jobs import wait_for_panel_jobs

    table = _volume_table()
    app = _panel_ctx(qtbot, QCParams(enabled=True, min_area=40.0), table)     # a run's own px bound
    w = app._qc_gate_widgets
    reason = "These bounds were set in pixels for a 2-D run."
    assert size_unit_reason("px") == reason
    for name in ("min_area", "max_area"):
        assert w[name].isEnabled(), "the box is editable: greyed, a pixel bound could only be left or lost"
        assert w[name].toolTip() == f"{reason}\n{controls.VOLUME_TIP.format(unit='µm³')}"
    assert any(reason in line for line in app.said), "the status line says why"
    assert list(compute_qc_pass(table, app._app_state.qc.params)) == [1, 1], "and it judges nothing meanwhile"
    # Typing a value stamps the table's unit, and the cells are judged in it.
    w["min_area"].setText("100")
    w["min_area"].editingFinished.emit()
    wait_for_panel_jobs(qtbot, app._ctx)
    params = app._app_state.qc.params
    assert (params.min_area, params.max_area, params.size_unit) == (100.0, None, "µm³")
    assert list(app._app_state.dataset.cache["A01"]["QC_Pass"]) == [0, 1]
    assert w["min_area"].toolTip() == controls.VOLUME_TIP.format(unit="µm³"), "nothing is stale any more"
    # Clearing it stamps the table's unit as well.
    again = _panel_ctx(qtbot, QCParams(enabled=True, min_area=40.0), table)
    again._qc_gate_widgets["min_area"].setText("")
    again._qc_gate_widgets["min_area"].editingFinished.emit()
    wait_for_panel_jobs(qtbot, again._ctx)
    assert (again._app_state.qc.params.min_area, again._app_state.qc.params.size_unit) == (None, "µm³")
    # A 2-D dataset with the same bound is unaffected.
    flat = _panel_ctx(qtbot, QCParams(enabled=True, min_area=40.0), pd.DataFrame(
        {"nucleus_id": [1, 2], "area_px": [30.0, 90.0]}))
    assert flat._qc_gate_widgets["min_area"].isEnabled()
    assert flat._qc_gate_widgets["min_area"].toolTip() == controls.AREA_TIP
    assert not any(reason in line for line in flat.said)


def test_clearing_one_stale_bound_does_not_leave_the_other_in_pixels_beside_a_volume_unit(qtbot):
    from tests._panel_jobs import wait_for_panel_jobs

    app = _panel_ctx(qtbot, QCParams(enabled=True, min_area=40.0, max_area=5000.0), _volume_table())
    app._qc_gate_widgets["min_area"].setText("")
    app._qc_gate_widgets["min_area"].editingFinished.emit()
    wait_for_panel_jobs(qtbot, app._ctx)
    params = app._app_state.qc.params
    assert (params.min_area, params.max_area, params.size_unit) == (None, None, "µm³"), (
        "5000 px must not become 5000 µm³ because its neighbour was cleared")
    assert any("maximum" in line and "pixels" in line for line in app.said), app.said


def test_retyping_the_same_stale_value_counts_as_committing_it(qtbot):
    from tests._panel_jobs import wait_for_panel_jobs

    app = _panel_ctx(qtbot, QCParams(enabled=True, min_area=40.0, max_area=5000.0), _volume_table())
    box = app._qc_gate_widgets["min_area"]
    box.setText("4")
    box.setText("40")                   # the value in force again, typed afresh
    box.editingFinished.emit()
    wait_for_panel_jobs(qtbot, app._ctx)
    params = app._app_state.qc.params
    assert (params.min_area, params.max_area, params.size_unit) == (40.0, None, "µm³")


def test_a_stale_size_class_rule_stays_editable_and_a_typed_bound_stamps_the_unit(qtbot):
    rule = SizeClassRule.of(("small", "", "99"), ("big", "300", ""))          # saved in pixels
    app = _panel_ctx(qtbot, QCParams(size_classes=rule), _volume_table())
    w = app._qc_gate_widgets
    reason = "These bounds were set in pixels for a 2-D run."
    for key in ("size_min_0", "size_max_0", "size_min_1", "size_max_1"):
        assert w[key].isEnabled() and w[key].toolTip().startswith(reason), key
    assert reason in w["size_classes_status"].text()
    # A label-only edit commits no bound: the rule stays in pixels.
    w["size_label_0"].setText("tiny")
    w["size_label_0"].editingFinished.emit()
    assert app._app_state.qc.params.size_classes.unit_text == "px"
    assert app._app_state.qc.params.size_classes.labels == ("tiny", "big")
    # Retyping a bound's own value commits it: the rule is in µm³ now, and the bound left alone is cleared with it.
    _type_into(qtbot, w["size_max_0"], "99")
    got = app._app_state.qc.params.size_classes
    assert got.unit_text == "µm³"
    assert [(c.min_area, c.max_area) for c in got.classes] == [(None, 99.0), (None, None)], (
        "class 2's 300 px minimum was not touched and is still in pixels: cleared, never carried into µm³")
    assert any("big's minimum" in line for line in app.said), app.said


def test_a_stale_rule_says_only_that_it_classes_no_cell_even_with_a_population_chosen(qtbot):
    rule = SizeClassRule.of(("small", "", "99"), ("big", "300", ""))          # saved in pixels
    app = _panel_ctx(qtbot, QCParams(size_classes=rule, population=1), _volume_table())
    assert app._qc_gate_widgets["size_classes_status"].text() == (
        "These bounds were set in pixels for a 2-D run. They class no cell until a bound is typed in µm³ or cleared.")


def test_editing_solidity_leaves_a_stale_size_bound_stale(qtbot):
    from tests._panel_jobs import wait_for_panel_jobs

    app = _panel_ctx(qtbot, QCParams(enabled=True, min_area=40.0), _volume_table())
    app._qc_gate_widgets["min_solidity"].setText("0.5")
    app._qc_gate_widgets["min_solidity"].editingFinished.emit()
    wait_for_panel_jobs(qtbot, app._ctx)
    params = app._app_state.qc.params
    assert (params.min_solidity, params.min_area, params.size_unit) == (0.5, 40.0, None), (
        "an edit of another bound must not re-stamp the size bound a volume table would then judge")


def test_a_six_digit_rounded_bound_is_not_a_committed_edit_and_keeps_its_exact_value(qtbot):
    from tests._panel_jobs import wait_for_panel_jobs

    # The panel rebuilds every bound from its box text (``:g``), so 1234567 comes back as 1234570.
    app = _panel_ctx(qtbot, QCParams(enabled=True, min_area=40.0, max_area=1234567.0), _volume_table())
    app._qc_gate_widgets["min_solidity"].setText("0.5")
    app._qc_gate_widgets["min_solidity"].editingFinished.emit()
    wait_for_panel_jobs(qtbot, app._ctx)
    params = app._app_state.qc.params
    assert (params.min_solidity, params.min_area, params.max_area, params.size_unit) == (0.5, 40.0, 1234567.0, None)
    assert not any("Cleared" in line for line in app.said), app.said


def test_a_six_digit_rounded_rule_bound_stays_exact_on_a_label_only_edit(qtbot):
    rule = SizeClassRule.of(("small", "", "1234567"), ("big", "300", ""))          # saved in pixels
    app = _panel_ctx(qtbot, QCParams(size_classes=rule), _volume_table())
    w = app._qc_gate_widgets
    w["size_label_0"].setText("tiny")
    w["size_label_0"].editingFinished.emit()
    got = app._app_state.qc.params.size_classes
    assert got.unit_text == "px" and got.labels == ("tiny", "big")
    assert [(c.min_area, c.max_area) for c in got.classes] == [(None, 1234567.0), (300.0, None)]


def test_a_label_only_edit_does_not_restamp_a_rule_and_a_bound_edit_does():
    current = QCParams(size_classes=SizeClassRule.of(("a", "1", "2"), ("b", "3", "4")))
    renamed = current.with_updates(size_classes=SizeClassRule.of(("T cells", "1", "2"), ("b", "3", "4")))
    assert renamed.with_size_unit(current, "µm³").size_classes.unit_text == "px"
    moved = current.with_updates(size_classes=SizeClassRule.of(("a", "1", "2"), ("b", "3", "5")))
    again, cleared = moved.restamp_size_unit(current, "µm³")
    assert again.size_classes.unit_text == "µm³"
    assert [(c.min_area, c.max_area) for c in again.size_classes.classes] == [(None, None), (None, 5.0)], (
        "only the committed bound survives the move to a new unit")
    assert len(cleared) == 3


def test_the_gate_restamps_only_a_committed_size_bound():
    current = QCParams(enabled=True, min_area=40.0, max_area=5000.0)
    assert current.with_updates(min_solidity=0.5).with_size_unit(current, "µm³").size_unit is None
    typed = current.with_updates(min_area=60.0)
    out, cleared = typed.restamp_size_unit(current, "µm³")
    assert (out.min_area, out.max_area, out.size_unit) == (60.0, None, "µm³") and cleared == ["the gate's maximum (set in pixels for a 2-D run)"]
    same, _ = current.restamp_size_unit(current, "µm³", touched={"max_area"})
    assert (same.min_area, same.max_area, same.size_unit) == (None, 5000.0, "µm³")
    unchanged = QCParams(enabled=True, min_area=40.0, size_unit="µm³")
    assert unchanged.with_updates(min_area=50.0).restamp_size_unit(unchanged, "µm³")[1] == []


def test_a_range_names_its_unit_or_fails_loudly():
    c = SizeClass("T", 50.0, 500.0)
    assert c.range_text("µm³") == "50–500 µm³" and SizeClass("T", 7.0, None).range_text("voxels") == "≥ 7 voxels"
    with pytest.raises(TypeError):
        c.range_text()


def test_diameters_read_the_same_for_open_ranges_in_both_units():
    low, high = SizeClass("L", 113.097, None), SizeClass("H", None, 113.097)
    assert diameter_text(low, None, "µm³") == "≈ ≥ 6.0 µm" and diameter_text(high, None, "µm³") == "≈ ≤ 6.0 µm"
    assert diameter_text(SizeClass("L", 28.274, None), 1.0, "px") == "≈ ≥ 6.0 µm"
    assert diameter_text(SizeClass("L"), 1.0, "px") == "" and diameter_text(SizeClass("L"), None, "µm³") == ""


def _status(rule, params, unit, pixels=()):
    from review.features.qc.size_class_view import status_text

    return status_text(rule, params, list(pixels), nanowell=False, unit=unit)[0]


def test_the_size_class_sentence_weighs_the_gate_only_in_its_own_unit_and_names_the_unit():
    rule = SizeClassRule.of(("small", "", "100"), ("big", "200", ""), unit="µm³")
    pixel_gate = QCParams(enabled=True, min_area=150.0, max_area=900.0)            # set in pixels
    assert "debris gate" not in _status(rule, pixel_gate, "µm³"), "a pixel bound clips no volume range"
    assert "keeps volumes 150–900 µm³" in _status(
        rule, QCParams(enabled=True, min_area=150.0, max_area=900.0, size_unit="µm³"), "µm³")
    px_rule = SizeClassRule.of(("small", "", "100"), ("big", "200", ""))
    assert "keeps areas 150–900 px" in _status(px_rule, pixel_gate, "px")
    assert "debris gate" not in _status(px_rule, pixel_gate, "µm³"), "a pixel rule on a volume table is not judged"
    assert "debris gate" not in _status(
        px_rule, QCParams(enabled=True, min_area=150.0, max_area=900.0, size_unit="µm³"), "µm³")
    assert "area ranges" in _status(SizeClassRule(), QCParams(), "px")
    assert "size ranges" in _status(SizeClassRule(), QCParams(), "µm³") and "area ranges" not in _status(
        SizeClassRule(), QCParams(), "voxels")


def test_the_mixed_pixel_size_sentence_is_about_pixels_and_voxels_not_micrometres_cubed():
    rule = SizeClassRule.of(("small", "", "100"), ("big", "200", ""))
    assert "so a pixel range is a different cell size" in _status(rule, QCParams(), "px", (0.5, 1.0))
    voxel_rule = SizeClassRule.of(("small", "", "100"), ("big", "200", ""), unit="voxels")
    assert "so a voxel range is a different cell size" in _status(voxel_rule, QCParams(), "voxels", (0.5, 1.0))
    volume_rule = SizeClassRule.of(("small", "", "100"), ("big", "200", ""), unit="µm³")
    assert "pixel sizes" not in _status(volume_rule, QCParams(), "µm³", (0.5, 1.0)), "a µm³ range is the same size anywhere"


def _nanowell_cells(columns: dict) -> pd.DataFrame:
    n = len(next(iter(columns.values())))
    return pd.DataFrame({"well": ["A01"] * n, "timepoint": ["0"] * n, "nw_q": [0.0] * n, "nw_r": [0.0] * n, **columns})


def test_the_nanowell_counts_judge_a_class_only_on_a_column_of_its_own_unit():
    from review.features.nanowell import size_class_compute as sc

    volume = _nanowell_cells({"volume_um3": [50.0, 500.0], "area_px": [100.0, 100.0]})
    in_volume = SizeClassRule.of(("small", "", "100"), ("big", "200", ""), unit="µm³")
    counts = sc.well_counts("A01", volume, [True, True], in_volume)
    assert counts is not None and list(counts[["size_1", "size_2"]].iloc[0]) == [1, 1]
    in_pixels = SizeClassRule.of(("small", "", "100"), ("big", "200", ""))
    assert sc.well_counts("A01", volume, [True, True], in_pixels) is None, "pixels against µm³: not classified"
    flat = _nanowell_cells({"area_px": [50.0, 500.0]})
    assert sc.well_counts("A01", flat, [True, True], in_volume) is None, "µm³ against pixels: not classified"
    assert list(sc.well_counts("A01", flat, [True, True], in_pixels)[["size_1", "size_2"]].iloc[0]) == [1, 1]


# ── the whole path: a narrowed read of a volume well, through the shipped projectors ──────────────────────────

WELL = "A01"


@pytest.fixture
def volume_ctx(tmp_path):
    """A real context holding one volume well on disk (equal footprints, volumes 50 and 500), read narrowly."""
    pytest.importorskip("pyarrow.parquet")
    from review.core.app_runtime import AppRuntime
    from review.core.app_state import AppState
    from review.core.event_bus import EventBus
    from review.core.widget_registry import WidgetRegistry
    from review.data import data_loading as dl
    from review.data.well_repository import WellRepository
    from review.features.registry import attach_feature_state, build_feature_registry
    from review.viewer_context import ViewerContext

    build_feature_registry()
    state = AppState()
    attach_feature_state(state)
    frame = pd.DataFrame({"well": [WELL] * 4, "fov": ["1"] * 4, "timepoint": ["0"] * 4, "timepoint_hours": [0.0] * 4,
                          "filename": ["A01_f1.tif"] * 4, "nucleus_id": ["1", "2", "3", "4"],
                          "area_px": [100.0] * 4, "shape_area": [100.0] * 4, "volume_um3": [50.0, 500.0, 50.0, 500.0],
                          "gfp_mean_intensity": [10.0, 20.0, 30.0, 40.0]})
    path = tmp_path / f"{WELL}.csv"
    frame.to_csv(path, index=False)
    state.dataset.data_dir = tmp_path
    state.dataset.well_paths = {WELL: path}
    state.dataset.pipeline_info = {}
    state.dataset.fov_integrity = {}
    state.channel.shape_features = dl.detect_shape_features(frame)
    store: dict = {}
    ctx = ViewerContext(state=state, bus=EventBus(), widgets=WidgetRegistry(None, store=store),
                        runtime=AppRuntime(None, store=store))
    state.repo = WellRepository(ctx)
    dl.read_well_frame(path)                  # fills the Parquet cache, so the read below is the narrow one
    return ctx


def _narrow_included(ctx) -> pd.DataFrame:
    from review.data.narrow_rows import narrow_rows

    ctx.state.dataset.cache.clear()
    frame = narrow_rows(ctx, WELL, {"gfp_mean_intensity"})
    assert WELL not in ctx.state.dataset.cache, "the read was not the narrow one; this measures nothing"
    return frame


def test_a_narrowed_read_of_a_volume_well_is_gated_on_its_volume(volume_ctx):
    from review.data.data_loading import df_included_mask

    volume_ctx.state.qc.params = QCParams(enabled=True, min_area=100.0, size_unit="µm³")
    frame = _narrow_included(volume_ctx)
    assert "volume_um3" in frame.columns, "the gate's declaration must bring the volume column into the narrow read"
    assert list(df_included_mask(frame)) == [False, True, False, True], "equal footprints, volumes 50 and 500"


def test_a_narrowed_read_of_a_volume_well_is_classified_on_its_volume(volume_ctx):
    from review.data.data_loading import df_included_mask

    rule = SizeClassRule.of(("small", "", "100"), ("big", "200", ""), unit="µm³")
    volume_ctx.state.qc.params = QCParams(size_classes=rule, population=1)
    frame = _narrow_included(volume_ctx)
    assert list(frame["shape_class_share::small"]) == [1.0, 0.0, 1.0, 0.0]
    assert list(frame["Population_Pass"]) == [0, 1, 0, 1]
    assert list(df_included_mask(frame)) == [False, True, False, True]


def test_a_class_set_in_pixels_restricts_nothing_on_a_volume_well_and_the_footer_says_why(volume_ctx):
    from types import SimpleNamespace

    from review.core.population_band import population_line
    from review.data.data_loading import df_included_mask
    from review.data.population_gate import _chosen

    rule = SizeClassRule.of(("small", "", "100"), ("big", "200", ""))            # pixels, on a volume table
    volume_ctx.state.qc.params = QCParams(size_classes=rule, population=1)
    assert _chosen(volume_ctx) is None, "a rule in another unit is incomplete as far as the population goes"
    frame = _narrow_included(volume_ctx)
    assert "Population_Pass" not in frame.columns
    assert list(df_included_mask(frame)) == [True] * 4, "left in force it classified nothing and excluded every cell"
    line = population_line(SimpleNamespace(
        state=volume_ctx.state, features=SimpleNamespace(query=lambda name, ctx, default=None: ctx.state.qc.params)))
    assert line == ("Population: big is chosen but not applied — the size classes were set in pixels for a 2-D run, "
                    "so every cell is drawn")


def test_the_population_footer_prints_a_volume_range_in_its_own_unit(volume_ctx):
    from types import SimpleNamespace

    from review.core.population_band import population_line

    rule = SizeClassRule.of(("small", "", "100"), ("big", "200", ""), unit="µm³")
    volume_ctx.state.qc.params = QCParams(size_classes=rule, population=1)
    line = population_line(SimpleNamespace(
        state=volume_ctx.state, features=SimpleNamespace(query=lambda name, ctx, default=None: ctx.state.qc.params)))
    assert line.startswith("Population: big only (≥ 200 µm³; small and cells in neither class left out)"), line


def test_centroid_z_is_not_a_default_multivariate_feature():
    """Multivariate has no default feature set at all: its ticked columns start empty (``MultivariateState.feature_cols``),
    so no centroid — the XY ones included — is selected by default; the Z ones are offered like them."""
    from review.features.multivariate.state import MultivariateState

    assert list(MultivariateState().feature_cols) == []
