"""The Image correction *Disable* boxes are on screen whenever a tick would apply, and the pre-run strip names what a
tick leaves uncorrected.

Driven through the real ``AnalyzeTab``: the method is picked in the real combo, the box is clicked, and what a run gets
is read from ``_collect_run_spec`` and the command line ``build_pipeline_args`` makes of it.
"""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QCheckBox, QWidget  # noqa: E402

from core import phone_layout  # noqa: E402
from services import run_journal  # noqa: E402
from services.pipeline_service import build_pipeline_args  # noqa: E402
from tests._analyze_tab import tab  # noqa: E402,F401

COMBINED = "no background subtraction and no flat-field"
PLAIN = "no background subtraction"


@pytest.fixture(autouse=True)
def _isolated_index(tmp_path, monkeypatch):
    monkeypatch.setattr(run_journal, "index_path", lambda: tmp_path / "state" / "idx.json")


def _pick(combo, value: str) -> None:
    combo.setCurrentIndex([combo.itemData(i) for i in range(combo.count())].index(value))


def _tick(box) -> None:
    """Click the box itself, as a user does."""
    (box if isinstance(box, QCheckBox) else box.findChild(QCheckBox)).click()


def _methods(tab, background: str, flatfield: str = "none") -> None:
    _pick(tab._flatfield_cb, flatfield)
    _pick(tab._background_cb, background)


def _flags(tab) -> tuple[bool, bool]:
    spec = tab._collect_run_spec()
    argv = build_pipeline_args(Path("process_microscopy.py"), Path("in"), Path("out"), spec.opts)
    flags = ("--no_tophat_nir" in argv, "--no_tophat_fluor" in argv)
    assert flags == (spec.opts["no_tophat_nir"], spec.opts["no_tophat_fluor"])
    return flags


def _strip(tab) -> str:
    return "" if tab._preflight_banner.isHidden() else tab._preflight_label.text()


@pytest.mark.parametrize("method, radius", [
    ("none", False), ("robust_mesh", True), ("sliding_disk", True), ("top_hat", True), ("fov_median", False),
    ("empty_well", False), ("fft_bandpass", True)])
def test_a_ticked_box_is_on_screen_under_every_method_it_applies_to(tab, method, radius):
    """Ticked under Top-hat, then the method changed in the combo: the box is hidden only for None, where the flag
    skips a step that does not exist."""
    _methods(tab, "top_hat")
    _tick(tab._no_tophat_fluor_cb)
    _methods(tab, method)
    shown = method != "none"
    assert [not b.isHidden() and not r.isHidden() for b, r in zip(
        (tab._no_tophat_nir_cb, tab._no_tophat_fluor_cb), tab._bg_radius_rows)] == [shown, shown]
    assert [not e.isHidden() for e in (tab._tophat_radius_nir_edit, tab._tophat_radius_fluor_edit)] == [radius] * 2
    assert [label.text() for label in tab._bg_radius_labels] == (
        ["Segmentation-channel radius", "Other channels' radius"] if radius
        else ["Segmentation channel", "Other channels"])
    assert (not tab._radius_help_icon.isHidden()) == radius
    assert (not tab._disable_note_lbl.isHidden()) == (method == "empty_well")
    assert tab._no_tophat_fluor_cb.isChecked() and _flags(tab) == (False, True)
    assert _strip(tab) == ("" if method == "none" else
                           f"Disable is ticked. NIR, GFP will be saved and measured with {PLAIN}.")


@pytest.mark.parametrize("flatfield, background, steps", [
    ("empty_well", "empty_well", COMBINED), ("none", "empty_well", PLAIN), ("gaussian", "empty_well", PLAIN),
    ("basic", "empty_well", PLAIN), ("empty_well", "top_hat", PLAIN)])
def test_the_strip_claims_the_flat_field_is_left_out_only_when_both_read_blank_wells(tab, flatfield, background, steps):
    _methods(tab, background, flatfield)
    _tick(tab._no_tophat_nir_cb)
    assert _flags(tab) == (True, False)
    assert _strip(tab) == f"Disable is ticked. Cells will be outlined from the NIR image with {steps}."
    _tick(tab._no_tophat_fluor_cb)
    assert _flags(tab) == (True, True)
    assert _strip(tab) == (f"Disable is ticked. NIR, GFP will be saved and measured with {steps}. "
                           f"Cells will be outlined from the NIR image with {steps}.")
    _tick(tab._no_tophat_nir_cb)
    assert _strip(tab) == f"Disable is ticked. NIR, GFP will be saved and measured with {steps}."
    _tick(tab._no_tophat_fluor_cb)
    assert _strip(tab) == ""


def test_the_strip_follows_the_channels_and_the_segmentation_method(tab):
    _methods(tab, "empty_well")
    _tick(tab._no_tophat_fluor_cb)
    _tick(tab._no_tophat_nir_cb)
    tab._form_binder.write("analyze.nuclear_token", "DAPI")
    tab._fluor_add_row("RFP")
    tab._fluor_add_row("BF")
    both = ("Disable is ticked. {0} will be saved and measured with no background subtraction. "
            "Cells will be outlined from the DAPI image with no background subtraction.")
    assert _strip(tab) == both.format("DAPI, GFP, RFP, BF")

    # A phase channel is corrected by neither step, ticked or not, so it is not named.
    from widgets.value_combo import ValueCombo
    _pick(tab._fluor_rows[1][0].parentWidget().findChild(ValueCombo), "phase")
    assert _strip(tab) == both.format("DAPI, GFP, BF")
    # Moving the Phase role to a later row changes which one is left out (the earlier row gives it up second).
    _pick(tab._fluor_rows[2][0].parentWidget().findChild(ValueCombo), "phase")
    assert _strip(tab) == both.format("DAPI, GFP, RFP")
    _pick(tab._fluor_rows[1][0].parentWidget().findChild(ValueCombo), "phase")
    assert _strip(tab) == both.format("DAPI, GFP, BF")
    tab._fluor_rows[0][3].click()                                                # remove GFP's row
    assert _strip(tab) == both.format("DAPI, BF")

    # Seeded watershed quantifies the cytoplasm channel too.
    _pick(tab._seg_method_cb, "stardist_seeded_watershed_cell")
    tab._form_binder.write("analyze.cytoplasm_token", "WGA")
    assert _strip(tab) == both.format("DAPI, BF, WGA")

    # Label-free segments the phase channel, which is never corrected: only the saved sentence is left.
    _pick(tab._seg_method_cb, "cellpose_labelfree")
    assert _strip(tab) == ("Disable is ticked. BF will be saved and measured with no background subtraction.")


def test_channels_read_at_run_time_are_not_named_as_if_known(tab):
    _methods(tab, "empty_well")
    _tick(tab._no_tophat_fluor_cb)
    _tick(tab._no_tophat_nir_cb)
    _tick(tab._add_detected_channels_cb)
    assert _strip(tab).startswith(
        "Disable is ticked. NIR, GFP and any channel added from the input will be saved and measured")
    tab._form_binder.write("analyze.auto_detect", True)
    assert _strip(tab) == (
        "Disable is ticked. Every channel found in the input will be saved and measured with no background "
        "subtraction. Cells will be outlined from the segmentation channel's image with no background subtraction.")


def test_a_nanowell_run_applies_no_correction_so_the_strip_says_nothing(tab):
    _methods(tab, "empty_well")
    _tick(tab._no_tophat_fluor_cb)
    assert _strip(tab)
    tab._nanowell_cb.setChecked(True)
    assert _strip(tab) == ""
    tab._nanowell_cb.setChecked(False)
    assert _strip(tab)


def test_loaded_settings_that_carry_a_tick_show_it_ticked(tab):
    """A saved job and a dataset's sidecar both restore through ``_apply_pipeline_info``."""
    tab._apply_pipeline_info({"execution_options": {
        "flatfield": "empty_well", "background": "empty_well", "no_tophat_nir": False, "no_tophat_fluor": True}},
        set_input_path=False)
    assert tab._no_tophat_fluor_cb.isChecked() and not tab._no_tophat_nir_cb.isChecked()
    assert not tab._no_tophat_fluor_cb.isHidden() and not tab._bg_radius_rows[1].isHidden()
    assert _flags(tab) == (False, True)
    assert _strip(tab) == f"Disable is ticked. NIR, GFP will be saved and measured with {COMBINED}."


def test_a_remote_run_carries_the_same_ticks(tab):
    _methods(tab, "empty_well", "empty_well")
    _tick(tab._no_tophat_nir_cb)
    tab._form_binder.write("analyze.remote_name", "cluster")
    spec = tab._collect_run_spec()
    assert spec.remote_name == "cluster" and _flags(tab) == (True, False)


def test_dismissing_the_folder_report_keeps_the_disable_sentence(tab, tmp_path):
    out = tmp_path / "plate" / "out"
    (tmp_path / "plate" / "in").mkdir(parents=True)
    out.mkdir()
    with zipfile.ZipFile(tmp_path / "plate" / "in" / "A01.zip", "w") as archive:
        archive.writestr("Exp_A01_F001_T01_NIR.tif", b"x")
    (out / "pipeline_info.json").write_text(json.dumps({"schema": "well:channel", "separator": "_"}))
    _methods(tab, "empty_well")
    _tick(tab._no_tophat_fluor_cb)
    said = f"Disable is ticked. NIR, GFP will be saved and measured with {PLAIN}."
    assert _strip(tab) == said and tab._preflight_actions.isHidden(), "no folder yet, so nothing to load or dismiss"

    tab._input_edit.setText(str(tmp_path / "plate"))
    assert _strip(tab) == said, "the sentence stays while the folder is read"
    tab._preflight_timer.stop()
    tab.settle_folder_banners()
    assert _strip(tab).startswith(said + " This folder already holds output")
    assert not tab._preflight_actions.isHidden()

    # The same folder, emptied: nothing of its earlier report is left beside the sentence.
    tab._preflight_coverage, tab._preflight_field_quality = "1 of 1 well(s) are complete.", "FIELD QUALITY: x."
    (out / "pipeline_info.json").unlink()
    tab.settle_folder_banners()
    assert _strip(tab) == said and tab._preflight_actions.isHidden()
    (out / "pipeline_info.json").write_text(json.dumps({"schema": "well:channel", "separator": "_"}))
    tab.settle_folder_banners()

    tab._dismiss_preflight()
    assert _strip(tab) == said and tab._preflight_actions.isHidden()
    tab.settle_folder_banners()
    assert _strip(tab) == said
    _tick(tab._no_tophat_fluor_cb)
    assert _strip(tab) == ""


def test_the_strip_is_hidden_during_a_run(tab):
    _methods(tab, "empty_well")
    _tick(tab._no_tophat_fluor_cb)
    tab._running = True
    tab.suspend_preflight()
    _tick(tab._no_tophat_nir_cb)
    assert tab._preflight_banner.isHidden()


def test_on_a_phone_the_boxes_and_the_note_fit_without_sideways_scrolling(tab):
    host = QWidget()
    host.resize(432, 936)
    tab.setParent(host)
    host.show()
    try:
        _methods(tab, "empty_well", "empty_well")
        _tick(tab._no_tophat_nir_cb)
        phone_layout.set_on(True)
        for _ in range(5):
            QApplication.processEvents()
        tab.setGeometry(0, 0, 432, 936)              # placed once phone layout is on, as the shell places the page
        for _ in range(5):
            QApplication.processEvents()
        form = tab._left_sidebar
        view = form.viewport()
        assert view.width() <= 432
        assert form.horizontalScrollBar().maximum() == 0
        for widget in (tab._no_tophat_nir_cb, tab._no_tophat_fluor_cb, tab._disable_note_lbl,
                       *tab._bg_radius_labels, tab._preflight_label):
            left = widget.mapTo(view, widget.rect().topLeft()).x()
            assert widget.isVisible() and 0 <= left and left + widget.width() <= view.width(), widget
            assert widget.width() >= widget.minimumSizeHint().width(), widget
        for label in (tab._disable_note_lbl, tab._preflight_label):
            assert label.height() >= label.heightForWidth(label.width()), label.text()
    finally:
        phone_layout.set_on(False)
        tab.setParent(None)
        host.deleteLater()
