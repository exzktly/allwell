"""The Analyze form's Image correction and Measurements & filters sections are specs on the typed state (tracker A5).

Driven through the real ``AnalyzeTab``, read at the boundary the run reads (``_collect_run_spec().opts``) and in both
directions: a box set from code reaches the state through its change signal (a preset, a sidecar, a queued job), and
the state written through the binder reaches the box — the half the old mirror never had.
"""

from __future__ import annotations

import pytest
from tests._analyze_tab import tab  # noqa: E402,F401

pytest.importorskip("PySide6")

from analyze import qc_controls as qc  # noqa: E402
from ui.controls.binding import REASON_PROPERTY, bound_of  # noqa: E402


def _boxes(tab):
    """``(box, its spec)`` for every control of the two sections."""
    return [
        (tab._flatfield_cb, qc.FLATFIELD), (tab._background_cb, qc.BACKGROUND),
        (tab._tophat_radius_nir_edit, qc.RADIUS_NIR), (tab._no_tophat_nir_cb, qc.NO_TOPHAT_NIR),
        (tab._tophat_radius_fluor_edit, qc.RADIUS_FLUOR), (tab._no_tophat_fluor_cb, qc.NO_TOPHAT_FLUOR),
        (tab._fft_small_nir_edit, qc.FFT_SMALL_NIR), (tab._fft_small_fluor_edit, qc.FFT_SMALL_FLUOR),
        (tab._mesh_ratio_edit, qc.MESH_RATIO), (tab._mesh_sigma_edit, qc.MESH_SIGMA),
        (tab._background_well_edit, qc.BACKGROUND_WELL), (tab._shape_chips, qc.SHAPE_METRICS),
        (tab._qc_remove_debris_cb, qc.REMOVE_DEBRIS), (tab._qc_min_area_edit, qc.QC_MIN_AREA),
        (tab._qc_max_area_edit, qc.QC_MAX_AREA), (tab._qc_min_solidity_edit, qc.QC_MIN_SOLIDITY),
        (tab._focus_metric_cb, qc.MEASURE_FOCUS), (tab._focus_min_edit, qc.FOCUS_MIN)]


def test_every_box_of_the_two_sections_is_rendered_from_its_spec(tab):
    for box, spec in _boxes(tab):
        bound = bound_of(box)
        assert bound is not None and bound.spec is spec, spec.id
    assert {s.id for s in qc.SPECS} == {spec.id for _box, spec in _boxes(tab)}


def test_a_fresh_form_collects_the_command_lines_corrections_from_the_state(tab):
    opts = tab._collect_run_spec().opts
    assert (opts["flatfield"], opts["background"]) == ("none", "robust_mesh")
    assert (opts["tophat_radius_nir"], opts["tophat_radius_fluor"]) == ("", "")      # blank: the run settles them
    assert (opts["fft_small_nir"], opts["mesh_ratio"], opts["mesh_sigma"]) == ("0", "3.0", "3.0")
    assert (opts["qc_remove_debris"], opts["qc_min_area"], opts["qc_min_solidity"]) == (False, "0", "0")
    assert (opts["measure_focus"], opts["focus_min"]) == (True, "")
    assert opts["shape_features"] == [o.value for o in qc.shape_options(None) if o.value in tab._SHAPE_DEFAULTS]
    assert set(opts["shape_features"]) == {"area", "eccentricity", "solidity", "perimeter"}


def test_a_value_written_to_the_state_is_what_every_box_shows(tab):
    """The state is the one place the run reads: writing it through the binder is what a preset or a queued job does."""
    write = tab._form_binder.write
    write("analyze.flatfield", "gaussian")
    write("analyze.background", "robust_mesh")
    write("analyze.tophat_radius_fluor", "42")
    write("analyze.no_tophat_nir", True)
    write("analyze.mesh_sigma", "2.5")
    write("analyze.qc_max_area", "900")
    write("analyze.shape_features", ["area", "perimeter"])
    assert tab._flatfield_cb.value() == "gaussian" and tab._background_cb.value() == "robust_mesh"
    assert tab._tophat_radius_fluor_edit.text() == "42" and tab._no_tophat_nir_cb.isChecked()
    assert tab._mesh_sigma_edit.text() == "2.5" and tab._qc_max_area_edit.text() == "900"
    assert tab._shape_chips.checkedData() == ["area", "perimeter"]
    opts = tab._collect_run_spec().opts
    assert (opts["flatfield"], opts["background"], opts["mesh_sigma"]) == ("gaussian", "robust_mesh", "2.5")
    assert opts["shape_features"] == ["area", "perimeter"] and opts["no_tophat_nir"] is True


def test_a_box_set_from_code_reaches_the_state(tab):
    tab._flatfield_cb.setValue("basic")
    tab._tophat_radius_nir_edit.setText("77")
    tab._qc_min_solidity_edit.setText("0.8")
    tab._focus_min_edit.setText("1.5")
    tab._shape_chips.setCheckedData(["area"])
    st = tab._form_state
    assert (st.flatfield, st.tophat_radius_nir, st.qc_min_solidity, st.focus_min) == ("basic", "77", "0.8", "1.5")
    assert st.shape_features == ["area"]


def test_the_rows_each_method_takes_are_the_specs_visible_rule_and_nothing_else_hides_them(tab):
    def hidden() -> dict:
        return {"radius": [r.isHidden() for r in tab._bg_radius_rows],
                "fft": [w.isHidden() for w in tab._fft_small_rows],
                "mesh": [w.isHidden() for w in tab._mesh_param_rows]}

    tab._form_binder.write("analyze.background", "sliding_disk")
    assert hidden() == {"radius": [False, False], "fft": [True, True, True], "mesh": [True, True, True]}
    tab._form_binder.write("analyze.background", "fft_bandpass")
    assert hidden() == {"radius": [False, False], "fft": [False, False, False], "mesh": [True, True, True]}
    tab._form_binder.write("analyze.background", "robust_mesh")
    assert hidden() == {"radius": [False, False], "fft": [True, True, True], "mesh": [False, False, False]}
    tab._form_binder.write("analyze.background", "fov_median")
    # The rows stay for their Disable boxes; only the radius boxes go.
    assert hidden() == {"radius": [False, False], "fft": [True, True, True], "mesh": [True, True, True]}
    assert tab._tophat_radius_nir_edit.isHidden() and tab._tophat_radius_fluor_edit.isHidden()
    tab._form_binder.write("analyze.background", "none")
    assert hidden() == {"radius": [True, True], "fft": [True, True, True], "mesh": [True, True, True]}


def test_the_background_well_is_offered_greyed_with_its_reason_until_a_correction_reads_it(tab):
    box = tab._background_well_edit
    assert tab._background_well_row.isHidden() and not box.isEnabled()
    assert qc.BLANK_WELL_UNUSED in box.toolTip() and box.property(REASON_PROPERTY) == qc.BLANK_WELL_UNUSED
    tab._flatfield_cb.setValue("empty_well")
    assert not tab._background_well_row.isHidden() and box.isEnabled()
    assert box.toolTip().startswith("The empty well(s) a From blank well(s) correction reads")
    assert not tab._background_well_needed_lbl.isHidden()                 # required, and still empty
    box.setText("H12")
    assert tab._background_well_needed_lbl.isHidden()
    assert tab._collect_run_spec().opts["background_well"] == "H12"


def test_the_debris_bounds_and_the_focus_cut_follow_their_check_boxes(tab):
    assert all(row.isHidden() for row in tab._qc_debris_rows)
    tab._qc_remove_debris_cb.setChecked(True)
    assert not any(row.isHidden() for row in tab._qc_debris_rows)
    assert not any(row.isHidden() for row in tab._focus_rows) and tab._focus_dropped_hint.isHidden()
    tab._focus_min_edit.setText("2")
    tab._focus_metric_cb.setChecked(False)
    assert all(row.isHidden() for row in tab._focus_rows)
    assert not tab._focus_dropped_hint.isHidden()                         # a typed cut the run would drop says so
    assert tab._collect_run_spec().opts["focus_min"] == "2" and tab._collect_run_spec().opts["measure_focus"] is False


def test_a_refresh_leaves_each_boxs_tooltip_placeholder_and_width_as_the_spec_set_them(tab):
    tab._form_binder.refresh()
    assert tab._flatfield_cb.toolTip() == qc.FLATFIELD.tooltip
    assert tab._background_cb.toolTip() == qc.BACKGROUND.tooltip
    assert tab._background_well_edit.placeholderText() == "H12, G12 or H01:H12"
    assert tab._focus_min_edit.placeholderText() == "not set" and tab._focus_min_edit.toolTip() == qc.FOCUS_MIN.tooltip
    assert tab._focus_metric_cb.toolTip() == qc.MEASURE_FOCUS.tooltip
    # The form's width pass gives a number box 80 px and lets a wider field take its row.
    assert (tab._tophat_radius_nir_edit.maximumWidth(), tab._qc_min_area_edit.maximumWidth()) == (80, 80)
    assert tab._background_well_edit.maximumWidth() > 160
    assert [tab._flatfield_cb.itemText(i) for i in range(tab._flatfield_cb.count())] == [
        "None", "From blank well(s)", "Self (Gaussian blur)", "Whole plate (BaSiC)"]
