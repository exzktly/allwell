"""The Analyze form's Nanowells section is control specs on the typed state (tracker A4).

Driven through the real ``AnalyzeTab`` and read at the boundary the run reads (``_collect_run_spec().opts``), in both
directions: a box set from code reaches the state through its change signal (a sidecar, a preset, a queued job), and a
state written through the binder reaches the box and everything the mode shows and hides.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from analyze import nanowell_controls as nc  # noqa: E402
from analyze.domain.nanowell_fields import (  # noqa: E402
    CUSTOM_FORMAT, DEFAULTS, PLACEHOLDERS, REGISTRATION_FROM_KEY, SCAN_CHOICES,
)
from ui.controls.binding import bound_of  # noqa: E402


@pytest.fixture
def tab(qtbot, monkeypatch):
    import analyze.run_footer
    from analyze.tab import AnalyzeTab

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    t = AnalyzeTab(parent=None)
    qtbot.addWidget(t)
    return t


def _write(tab, key, value):
    tab._form_binder.write(nc.nanowell_path(key), value)


def _field_boxes(tab):
    return [getattr(tab, attr) for _key, _label, attr, _tip in nc.FIELDS + nc.CUSTOM_FIELDS + nc.GRID_FIELDS]


def test_every_box_of_the_section_is_rendered_from_its_spec(tab):
    pairs = [
        (tab._plate_type_seg, nc.PLATE_TYPE), (tab._nanowell_cb, nc.NANOWELL_MODE),
        (tab._nanowell_format_cb, nc.PLATE_FORMAT), (tab._nanowell_geometry_cb, nc.GEOMETRY),
        (tab._nanowell_model_cb, nc.CELLPOSE_MODEL), (tab._nanowell_segment_on_cb, nc.SEGMENT_ON),
        (tab._nanowell_segment_scope_cb, nc.SEGMENT_SCOPE), (tab._nanowell_resize_cb, nc.RESIZE),
        (tab._nanowell_fluor_background_cb, nc.FLUOR_BACKGROUND), (tab._nanowell_scan_cb, nc.SCAN_ORDER),
        (tab._nanowell_registration_edit, nc.REGISTRATION), (tab._nanowell_registration_btn, nc.REGISTRATION_BROWSE),
        (tab._nanowell_preview_btn, nc.TEST_DETECTION)]
    for box, spec in pairs:
        assert bound_of(box).spec is spec, spec.id
    for key, _label, attr, _tip in nc.FIELDS + nc.CUSTOM_FIELDS + nc.GRID_FIELDS:
        assert bound_of(getattr(tab, attr)).spec is nc.FIELD_SPECS[key], key
    assert {s.id for s in nc.SPECS} == ({spec.id for _box, spec in pairs} | {s.id for s in nc.FIELD_SPECS.values()})


def test_a_fresh_form_holds_the_defaults_in_the_state_and_shows_them(tab):
    values = tab._form_state.nanowell
    assert values == nc.default_values()
    assert values["nanowell_cell_diameter_um"] == "19.5" and values["nanowell_scan"] == SCAN_CHOICES[0]
    assert tab._nanowell_cell_diameter_edit.text() == "19.5"
    assert tab._nanowell_format_cb.currentData() == "100um" and tab._nanowell_model_cb.currentData() == "cpsam"
    opts = tab._collect_run_spec().opts
    assert opts["nanowell_format"] == "" and opts["nanowell_cell_diameter_um"] == "19.5"      # the mode is off
    assert opts["nanowell_scan"] == SCAN_CHOICES[0] and opts["nanowell_resize"] == "cell"


def test_plate_type_is_the_modes_state_through_both_of_its_controls(tab):
    assert tab._form_state.nanowell_on is False and tab._nanowell_section.isHidden()
    tab._plate_type_seg.setCurrentIndex(1)                              # a click on Nanowell array
    assert tab._form_state.nanowell_on is True and tab._nanowell_cb.isChecked()
    assert tab._collect_run_spec().opts["nanowell_format"] == "100um"
    assert not tab._nanowell_section.isHidden()
    assert tab._seg_method_cb.currentData() == "cellpose_labelfree" and not tab._seg_method_cb.isEnabled()
    tab._nanowell_cb.setChecked(False)                                  # what a restore does
    assert tab._form_state.nanowell_on is False and tab._plate_type_seg.currentData() is False
    assert tab._nanowell_section.isHidden() and tab._seg_method_cb.isEnabled()
    tab._form_binder.write("analyze.nanowell_on", True)                 # what the state's owner does
    assert tab._plate_type_seg.currentData() is True and tab._nanowell_cb.isChecked()
    assert not tab._nanowell_section.isHidden() and not tab._seg_method_cb.isEnabled()


def test_every_box_is_greyed_while_the_mode_is_off_and_live_while_it_is_on(tab):
    boxes = [tab._nanowell_format_cb, tab._nanowell_geometry_cb, tab._nanowell_model_cb, tab._nanowell_segment_on_cb,
             tab._nanowell_segment_scope_cb, tab._nanowell_resize_cb, tab._nanowell_fluor_background_cb,
             tab._nanowell_scan_cb, tab._nanowell_registration_edit, tab._nanowell_registration_btn,
             tab._nanowell_preview_btn, *_field_boxes(tab)]
    assert not any(box.isEnabled() for box in boxes)
    tab._form_binder.write("analyze.nanowell_on", True)
    assert all(box.isEnabled() for box in boxes)


def test_the_cell_diameter_says_why_it_is_greyed_with_resize_none(tab):
    tab._form_binder.write("analyze.nanowell_on", True)
    edit = tab._nanowell_cell_diameter_edit
    assert edit.isEnabled() and edit.toolTip() == ""
    tab._nanowell_resize_cb.setCurrentIndex(tab._nanowell_resize_cb.findData("none"))
    assert tab._form_state.nanowell["nanowell_resize"] == "none"
    assert not edit.isEnabled() and edit.toolTip() == nc.CELL_DIAMETER_UNUSED
    _write(tab, "nanowell_resize", "cell")
    assert edit.isEnabled() and edit.toolTip() == ""


def test_a_value_written_to_the_state_is_what_every_box_shows_and_the_run_collects(tab):
    tab._form_binder.write("analyze.nanowell_on", True)
    _write(tab, "nanowell_format", "50um")
    _write(tab, "nanowell_geometry", "infer")
    _write(tab, "nanowell_cellpose_model", "cyto3")
    _write(tab, "nanowell_segment_scope", "tile")
    _write(tab, "nanowell_scan", "bottom-right-column-serpentine")
    _write(tab, "nanowell_flow_threshold", "0.9")
    _write(tab, "nanowell_grid", "5x5")
    _write(tab, REGISTRATION_FROM_KEY, "/earlier/out")
    assert tab._nanowell_format_cb.currentData() == "50um" and tab._nanowell_geometry_cb.currentData() == "infer"
    assert tab._nanowell_model_cb.currentData() == "cyto3" and tab._nanowell_segment_scope_cb.currentData() == "tile"
    assert tab._nanowell_scan_cb.currentData() == "bottom-right-column-serpentine"
    assert tab._nanowell_flow_thr_edit.text() == "0.9" and tab._nanowell_grid_edit.text() == "5x5"
    assert tab._nanowell_registration_edit.text() == "/earlier/out"
    opts = tab._collect_run_spec().opts
    assert (opts["nanowell_format"], opts["nanowell_geometry"], opts["nanowell_cellpose_model"]) == (
        "50um", "infer", "cyto3")
    assert (opts["nanowell_segment_scope"], opts["nanowell_scan"]) == ("tile", "bottom-right-column-serpentine")
    assert (opts["nanowell_flow_threshold"], opts["nanowell_grid"], opts[REGISTRATION_FROM_KEY]) == (
        "0.9", "5x5", "/earlier/out")


def test_a_box_set_from_code_reaches_the_state(tab):
    tab._nanowell_margin_edit.setText("1.5")
    tab._nanowell_segment_on_cb.setCurrentIndex(tab._nanowell_segment_on_cb.findData("raw"))
    tab._nanowell_registration_edit.setText("/other/out")
    values = tab._form_state.nanowell
    assert (values["nanowell_margin_um"], values["nanowell_segment_on"], values[REGISTRATION_FROM_KEY]) == (
        "1.5", "raw", "/other/out")


def test_the_custom_format_rows_are_offered_by_the_plate_format_alone(tab):
    assert all(row.isHidden() for row in tab._nanowell_custom_rows)
    _write(tab, "nanowell_format", CUSTOM_FORMAT)
    assert not any(row.isHidden() for row in tab._nanowell_custom_rows)
    tab._nanowell_format_cb.setCurrentIndex(0)
    assert all(row.isHidden() for row in tab._nanowell_custom_rows)


def test_a_refresh_leaves_each_boxs_tooltip_and_placeholder_as_the_spec_set_them(tab):
    # With the mode off a box is greyed, and its tooltip ends with why (``nc.MODE_OFF``); with it on, it is the spec's.
    tab._form_binder.write("analyze.nanowell_on", False)
    assert tab._nanowell_format_cb.toolTip() == f"{nc.PLATE_FORMAT.tooltip}\n\n{nc.MODE_OFF}"
    tab._form_binder.write("analyze.nanowell_on", True)
    tab._form_binder.refresh()
    assert tab._nanowell_format_cb.toolTip() == nc.PLATE_FORMAT.tooltip
    assert tab._nanowell_preview_btn.toolTip() == nc.TEST_DETECTION.tooltip
    assert tab._nanowell_cb.toolTip() == "Process each well at each timepoint as a tiled array of nanowells."
    key = "nanowell_flow_threshold"
    assert tab._nanowell_flow_thr_edit.placeholderText() == (PLACEHOLDERS.get(key) or DEFAULTS[key] or "default")
    assert tab._nanowell_empty_well_edit.placeholderText() == "none: no confluence"
    assert tab._nanowell_registration_edit.placeholderText() == "(the output folder's own)"
    # The scan order names its current choice in its tooltip, and follows it.
    assert tab._nanowell_scan_cb.toolTip() == nc.scan_label(SCAN_CHOICES[0])
    _write(tab, "nanowell_scan", "top-right-row")
    assert tab._nanowell_scan_cb.toolTip() == "Top-right corner, by row"


def test_browse_and_test_detection_are_specs_that_press_their_commands(tab, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    tab._form_binder.write("analyze.nanowell_on", True)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: "/picked/out"))
    tab._nanowell_registration_btn.click()
    assert tab._form_state.nanowell[REGISTRATION_FROM_KEY] == "/picked/out"
    assert tab._nanowell_registration_edit.text() == "/picked/out"
    pressed = []
    monkeypatch.setattr(type(tab), "_on_nanowell_preview", lambda self: pressed.append(True))
    tab._nanowell_preview_btn.click()
    assert pressed == [True]


def test_a_restore_that_names_a_nanowell_run_switches_the_mode_on_and_sets_every_box(tab):
    tab._apply_nanowell_settings({"nanowell_format": "50um", "nanowell_flow_threshold": 0.8, "nanowell_scan": "top-left-column"})
    values = tab._form_state.nanowell
    assert tab._form_state.nanowell_on is True and tab._plate_type_seg.currentData() is True
    assert (values["nanowell_format"], values["nanowell_flow_threshold"], values["nanowell_scan"]) == (
        "50um", "0.8", "top-left-column")
    assert values["nanowell_cell_diameter_um"] == ""               # a run that stated none used the pipeline's default
    tab._apply_nanowell_settings({"nanowell_format": None})
    assert tab._form_state.nanowell_on is False and tab._nanowell_section.isHidden()
    # A dataset that was no nanowell run states nothing, so a box the form prefills goes back to what it prefills.
    assert tab._form_state.nanowell["nanowell_cell_diameter_um"] == "19.5"


def test_every_box_greyed_by_the_mode_says_to_turn_it_on(tab):
    from ui.controls.binding import REASON_PROPERTY

    reason = "Turn on Nanowells mode to set this"
    boxes = [tab._nanowell_format_cb, tab._nanowell_geometry_cb, tab._nanowell_model_cb, tab._nanowell_scan_cb,
             tab._nanowell_registration_edit, tab._nanowell_registration_btn, tab._nanowell_preview_btn,
             *_field_boxes(tab)]
    for box in boxes:
        assert not box.isEnabled() and box.property(REASON_PROPERTY) == reason and box.toolTip().endswith(reason)
    tab._form_binder.write("analyze.nanowell_on", True)
    for box in boxes:
        assert box.isEnabled() and box.property(REASON_PROPERTY) == "" and reason not in box.toolTip()
