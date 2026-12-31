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
    assert _strip(tab) == f"Disable is ticked. Nuclei will be found on the NIR image with {steps}."
    _tick(tab._no_tophat_fluor_cb)
    assert _flags(tab) == (True, True)
    assert _strip(tab) == (f"Disable is ticked. NIR, GFP will be saved and measured with {steps}. "
                           f"Nuclei will be found on the NIR image with {steps}.")
    _tick(tab._no_tophat_nir_cb)
    assert _strip(tab) == f"Disable is ticked. NIR, GFP will be saved and measured with {steps}."
    _tick(tab._no_tophat_fluor_cb)
    assert _strip(tab) == ""


def test_the_strip_follows_the_channels_as_the_rows_change(tab):
    _methods(tab, "empty_well")
    _tick(tab._no_tophat_fluor_cb)
    _tick(tab._no_tophat_nir_cb)
    tab._form_binder.write("analyze.nuclear_token", "DAPI")
    tab._fluor_add_row("RFP")
    tab._fluor_add_row("BF")
    both = ("Disable is ticked. {0} will be saved and measured with no background subtraction. "
            "Nuclei will be found on the DAPI image with no background subtraction.")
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



#: The whole sentence for every method, tick combination and channel list. "one" lists DAPI alone (Label-free: the Phase
#: channel alone), "several" DAPI, GFP, WGA (Label-free: BF as Phase, then DAPI). A cytoplasm channel (WGA) and a Cellpose
#: nucleus channel (gfp) are typed for every method: only the method that reads each may name it.
_SENTENCES = {
    ("stardist_nuclei", "one"): ("DAPI", f"Nuclei will be found on the DAPI image with {PLAIN}."),
    ("stardist_nuclei", "several"): ("DAPI, GFP, WGA", f"Nuclei will be found on the DAPI image with {PLAIN}."),
    ("classical_threshold", "one"): ("DAPI", f"Nuclei will be found on the DAPI image with {PLAIN}."),
    ("classical_threshold", "several"): ("DAPI, GFP, WGA", f"Nuclei will be found on the DAPI image with {PLAIN}."),
    ("stardist_seeded_watershed_cell", "one"): (
        "DAPI, WGA", f"Nuclei will be found on the DAPI image with {PLAIN}, and cells grown from them on the WGA image, "
                     "which Disable does not change."),
    ("stardist_seeded_watershed_cell", "several"): (
        "DAPI, GFP, WGA", f"Nuclei will be found on the DAPI image with {PLAIN}, and cells grown from them on the WGA "
                          "image, which Disable does not change."),
    ("cellpose", "one"): ("DAPI", f"Cellpose will outline cells on the DAPI image with {PLAIN}."),
    ("cellpose", "several"): ("DAPI, GFP, WGA", f"Cellpose will outline cells on the DAPI image with {PLAIN}. Disable does "
                                                "not change its nucleus channel, GFP."),
    ("cellpose_labelfree", "one"): ("", ""),
    ("cellpose_labelfree", "several"): ("DAPI", ""),
}


@pytest.mark.parametrize("nir, fluor", [(True, False), (False, True), (True, True)])
@pytest.mark.parametrize("method, channels", list(_SENTENCES))
def test_the_whole_sentence_for_each_method_and_tick(tab, method, channels, nir, fluor):
    from widgets.value_combo import ValueCombo

    _methods(tab, "empty_well")
    _pick(tab._seg_method_cb, method)
    tab._form_binder.write("analyze.cytoplasm_token", "WGA")
    tab._form_binder.write("analyze.cellpose_nuclei_channel", "gfp")
    tab._form_binder.write("analyze.nuclear_token", "DAPI")
    labelfree = method == "cellpose_labelfree"
    first = "BF" if labelfree else "DAPI"
    tab._fluor_rows[0][0].setText(first)
    for name in ({"one": [], "several": ["DAPI"] if labelfree else ["GFP", "WGA"]}[channels]):
        tab._fluor_add_row(name)
    if labelfree:
        _pick(tab._fluor_rows[0][0].parentWidget().findChild(ValueCombo), "phase")
    if nir:
        _tick(tab._no_tophat_nir_cb)
    if fluor:
        _tick(tab._no_tophat_fluor_cb)
    names, segmentation = _SENTENCES[method, channels]
    parts = [f"{names} will be saved and measured with {PLAIN}." if fluor and names else "",
             segmentation if nir else ""]
    said = " ".join(part for part in parts if part)
    assert _strip(tab) == (f"Disable is ticked. {said}" if said else "")


def test_channels_added_at_run_time_are_said_to_be_added(tab):
    _methods(tab, "empty_well")
    _tick(tab._no_tophat_fluor_cb)
    _tick(tab._add_detected_channels_cb)
    assert _strip(tab) == (f"Disable is ticked. NIR, GFP and any channel added from the input will be saved and "
                           f"measured with {PLAIN}.")


def test_with_no_channel_named_the_added_ones_are_still_a_whole_sentence(tab):
    """Label-free with only its Phase channel listed: nothing listed is corrected, what the input adds is."""
    from widgets.value_combo import ValueCombo

    _methods(tab, "empty_well")
    _pick(tab._seg_method_cb, "cellpose_labelfree")
    _pick(tab._fluor_rows[0][0].parentWidget().findChild(ValueCombo), "phase")
    _tick(tab._no_tophat_fluor_cb)
    _tick(tab._no_tophat_nir_cb)
    assert _strip(tab) == ""
    _tick(tab._add_detected_channels_cb)
    assert _strip(tab) == (f"Disable is ticked. Any channel added from the input will be saved and measured with "
                           f"{PLAIN}.")


@pytest.mark.parametrize("method, segmentation", [
    ("stardist_nuclei", f"Nuclei will be found on the segmentation channel's image with {PLAIN}."),
    ("cellpose", f"Cellpose will outline cells on the segmentation channel's image with {PLAIN}."),
    ("stardist_seeded_watershed_cell",
     f"Nuclei will be found on the segmentation channel's image with {PLAIN}, and cells grown from them on the "
     "cytoplasm channel's image, which Disable does not change."),
    ("cellpose_labelfree", "")])
def test_channels_read_at_run_time_are_not_named_as_if_known(tab, method, segmentation):
    _methods(tab, "empty_well")
    _pick(tab._seg_method_cb, method)
    tab._form_binder.write("analyze.cellpose_nuclei_channel", "GFP")
    _tick(tab._no_tophat_fluor_cb)
    _tick(tab._no_tophat_nir_cb)
    tab._form_binder.write("analyze.auto_detect", True)
    said = f"Every channel found in the input except a Phase channel will be saved and measured with {PLAIN}."
    assert _strip(tab) == " ".join(p for p in ("Disable is ticked.", said, segmentation) if p)


_NOTE = ("Disable beside Segmentation channel applies to the image of that channel that nuclei or cells are found on. "
         "Under seeded watershed only the nuclei are found there: cells are grown from them on the cytoplasm channel's "
         "image, which it does not change. Disable beside Other channels applies to the saved and measured image of "
         "each channel, the segmentation channel's too. A Phase channel is never corrected, whatever is ticked. With "
         "Flat-field correction also From blank well(s), a disabled step leaves out the flat-field too.")


@pytest.mark.parametrize("flatfield, background, shown", [
    ("none", "empty_well", True), ("empty_well", "empty_well", True), ("empty_well", "top_hat", False),
    ("empty_well", "fov_median", False), ("empty_well", "none", False)])
def test_the_note_is_up_only_for_a_blank_well_background_and_says_this(tab, flatfield, background, shown):
    _methods(tab, background, flatfield)
    assert (not tab._disable_note_lbl.isHidden()) == shown
    assert tab._disable_note_lbl.text() == _NOTE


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
    tab._preflight_prior_z, tab._preflight_focus_cut = {"handling": "max"}, True
    (out / "pipeline_info.json").unlink()
    tab.settle_folder_banners()
    assert _strip(tab) == said and tab._preflight_actions.isHidden()
    assert (tab._preflight_prior_z, tab._preflight_focus_cut) == ({}, False)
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
