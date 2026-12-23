"""V8: in a whole-volume dataset the debris gate's size bound and the size classes judge the cell's volume.

The three volume columns reach the shape pickers by the catalogue alone (V3); what V8 adds is that the size bound and the
size classes read the volume (µm³, or voxels without a calibration) with the unit on every bound, while a 2-D dataset keeps
judging area in pixels with the same numbers, and ``AREA_COLS`` — the nanowell cell area and the population gate's
input — keeps its meaning. The panel test goes through the shipped ``build_qc_gate_controls`` (``test_focus_gate._stub_row``).
"""

from __future__ import annotations

import pandas as pd
import pytest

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


def test_nanowell_and_population_gate_area_columns_are_unchanged():
    from review.features.nanowell import collect

    assert AREA_COLS == ("shape_area", "area_px")
    assert collect.CELL_AREA_COLUMNS is AREA_COLS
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
    from tests.test_focus_gate import _stub_row

    app = _stub_row(qtbot, {"A01": frame}, params)
    # What a load puts in the picker list (channel_state_controller.recalculate_threshold).
    from review.data.data_loading import detect_shape_features

    app._ctx.state.channel.shape_features = detect_shape_features(frame)
    from review.features.qc.tab_view import qc_gate_refresh_widgets

    qc_gate_refresh_widgets(app)        # a load refills the panel once the columns are known
    return app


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


def test_a_pixel_bound_on_a_volume_dataset_is_disabled_with_its_reason(qtbot):
    from review.features.qc import controls

    app = _panel_ctx(qtbot, QCParams(enabled=True, min_area=40.0), _volume_table())     # a run's own px bound
    box = app._qc_gate_widgets["min_area"]
    assert not box.isEnabled()
    assert controls.SIZE_UNIT_REASON == "These bounds were set in pixels for a 2-D run."
    assert controls.SIZE_UNIT_REASON in box.toolTip()
    # A 2-D dataset with the same bound is unaffected.
    flat = _panel_ctx(qtbot, QCParams(enabled=True, min_area=40.0), pd.DataFrame(
        {"nucleus_id": [1, 2], "area_px": [30.0, 90.0]}))
    assert flat._qc_gate_widgets["min_area"].isEnabled()
    assert controls.AREA_TIP in flat._qc_gate_widgets["min_area"].toolTip()


def test_centroid_z_is_not_a_default_multivariate_feature():
    """Multivariate has no default feature set at all: its ticked columns start empty (``MultivariateState.feature_cols``),
    so no centroid — the XY ones included — is selected by default; the Z ones are offered like them."""
    from review.features.multivariate.state import MultivariateState

    assert list(MultivariateState().feature_cols) == []
