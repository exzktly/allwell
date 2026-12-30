"""Headless checks for the Convert OME-TIFF page and the Analyze OME redirect."""

from __future__ import annotations


import numpy as np
import pytest

tifffile = pytest.importorskip("tifffile")

from PySide6.QtWidgets import QScrollArea, QWidget  # noqa: E402
from datasets.core.cancellation import CancelledText


def _write_packed(path, *, n_frames, channel_names):
    data = np.zeros((n_frames, len(channel_names), 6, 6), np.uint16)
    tifffile.imwrite(
        str(path), data, ome=True, photometric="minisblack",
        metadata={"axes": "TCYX", "Channel": {"Name": list(channel_names)}},
    )
    return path


def _write_multi(path, *, positions, channel_names):
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        for _ in range(positions):
            arr = np.zeros((1, len(channel_names), 6, 6), np.uint16)
            tw.write(arr, metadata={"axes": "TCYX",
                                    "Channel": {"Name": list(channel_names)}})
    return path


def test_converter_page_readout_and_run_gate(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "plate.ome.tif", n_frames=12,
                      channel_names=("DAPI", "GFP"))
    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page

    # No source yet → Convert disabled, frame-order hidden.
    assert not page._run_btn.isEnabled()

    page._src_field.set_path(str(p))
    page._on_source_changed()  # simulates the field's changed signal
    # Single-image packed → frame-order selector visible, destination auto-filled.
    assert page._frame_order_cb.isVisibleTo(page)
    assert page.destination_path().endswith("plate_dataset")

    # 1×3 grid, 2 FOVs, single timepoint would need 6 frames (have 12) → blocked.
    page._rows_edit.setText("1")
    page._cols_edit.setText("3")
    page._fovs_edit.setText("2")
    _select(page._frame_order_cb, "single")
    page.refresh_readout()
    assert not page._run_btn.isEnabled()

    # positions-within-timepoint splits 12 into 6 positions × 2 timepoints.
    _select(page._frame_order_cb, "pos_in_time")
    page.refresh_readout()
    assert page._run_btn.isEnabled()
    params = page.params()
    assert params.frame_order == "pos_in_time"
    assert params.fovs_per_well == 2
    # The pass/fail line lives in its own label, so a refusal can be red while
    # the neutral "what the file holds" context above it stays muted.
    assert "timepoint(s)" in page._verdict.text()


def test_readout_shows_metadata_well_target(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    # 6-position multi-image file: the readout should surface the target the
    # moment the source is picked, before any grid is entered.
    p = _write_multi(tmp_path / "m.ome.tif", positions=6, channel_names=("GFP",))
    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    assert "6 stage position(s)" in page._readout.text()

    # Pinning FOVs turns the budget into an explicit expected-well count.
    page._fovs_edit.setText("2")
    page.refresh_readout()
    assert "3 well(s) at 2 FOV(s)/well" in page._readout.text()


def test_channel_roles_seed_from_names_and_export_tokens(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    p = _write_multi(tmp_path / "m.ome.tif", positions=2,
                     channel_names=("DAPI", "GFP", "RFP"))
    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    # One role row per channel, seeded by the name heuristic.
    assert [name for name, _cb in page._channel_rows] == ["DAPI", "GFP", "RFP"]
    assert page._channels_caption.isVisibleTo(page)
    assert page.channel_tokens_dict() == {
        "nuclear_token": "DAPI", "fluor_tokens": ["GFP", "RFP"]}

    # Override: mark RFP as phase → it is named as the phase channel but stays a
    # member of the fluor list, because Analyze carries the Phase designation as
    # a checkbox on a channel row and the pipeline quantifies it like any other.
    _, rfp_cb = next((n, cb) for n, cb in page._channel_rows if n == "RFP")
    _select(rfp_cb, "phase")
    assert page.channel_tokens_dict() == {
        "nuclear_token": "DAPI", "fluor_tokens": ["GFP", "RFP"], "phase_token": "RFP"}


def test_channel_roles_prefill_analyze_on_open(qapp, tmp_path):
    # The role assignment reaches Analyze: _open_dataset_in_analyze applies the
    # tokens dict to the Analyze form (nuclear token + fluor rows).
    from analyze.tab import AnalyzeTab

    tab = AnalyzeTab()
    tab._apply_pipeline_info({"nuclear_token": "DAPI", "fluor_tokens": ["GFP", "RFP"]})
    assert tab._nuclear_token_edit.text() == "DAPI"
    assert tab._fluor_tokens_list() == ["GFP", "RFP"]


def test_phase_role_handoff_keeps_the_channel_and_ticks_phase(qapp, tmp_path):
    # A channel given the phase role survives the handoff as a row with its Phase
    # box ticked. It used to be dropped from fluor_tokens, which left the Analyze
    # form with no row to carry the flag: the channel vanished and _phase_token()
    # came back empty, silently disabling the phase passthrough.
    from analyze.tab import AnalyzeTab

    tab = AnalyzeTab()
    tab._apply_pipeline_info({
        "nuclear_token": "DAPI", "fluor_tokens": ["GFP", "DIC"], "phase_token": "DIC"})
    assert tab._fluor_tokens_list() == ["GFP", "DIC"]
    assert tab._phase_token() == "DIC"


def test_plate_seeds_and_click_defines_well_order(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController
    from widgets.well_plate_selector import _parse_well_id

    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page

    # A valid grid drives a live (non-dirty) serpentine preview on the plate.
    page._rows_edit.setText("1")
    page._cols_edit.setText("3")
    page.refresh_readout()
    assert page._plate.order() == ["A01", "A02", "A03"]
    assert not page._plate.is_dirty()
    # A preview is a picture of the grid fields, not a second input: it must not
    # reach params, or the grid's own wells become positions 1..n of an order
    # the user is still defining, and every well they then click takes the
    # previous stage position's images.
    assert page.params().well_order == ()

    # "Generate path from grid" seeds an editable (dirty) order.
    page._generate_path()
    assert page._plate.is_dirty()

    # Clicking a fourth, off-grid well appends it → a non-rectangular order.
    row, col = _parse_well_id("H12")
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    # The plate is a WellPlateSelector, so its painted grid child is what
    # handles mouse events.
    grid = page._plate._grid
    center = grid._cell_rect(row, col).center()
    grid.mousePressEvent(QMouseEvent(
        QMouseEvent.Type.MouseButtonPress, QPointF(center), Qt.LeftButton,
        Qt.LeftButton, Qt.NoModifier))
    assert page.params().well_order == ("A01", "A02", "A03", "H12")

    # A later grid edit no longer overwrites the hand-drawn order.
    page._cols_edit.setText("2")
    page.refresh_readout()
    assert page.params().well_order == ("A01", "A02", "A03", "H12")


def test_page_content_is_wrapped_in_a_scroll_area(qapp):
    """Regression guard: the page used to lay every section directly into
    its own top-level QVBoxLayout with no scroll area, so once the status
    section grew (the log filled with lines, the raw log toggled on), a
    plain fixed-height window had no room left for both it and the
    acquisition-order plate map above — the plate got silently squeezed down
    to a fraction of its natural size instead of the page scrolling to
    reach the status section. set_path() etc. must still resolve on widgets
    reparented under the scroll area's inner content widget — Qt's
    layout.addWidget() reparents regardless of constructor parent."""
    from datasets.ome_import.controller import OmeImportController

    ctrl = OmeImportController(on_open_in_analyze=lambda _p: None)
    page = ctrl.page
    outer_scroll = page.layout().itemAt(0).widget()
    assert isinstance(outer_scroll, QScrollArea)
    assert outer_scroll.widgetResizable() is True
    assert page._src_field.parent() is not page  # reparented under the scroll content


def test_plate_is_capped_and_sits_below_the_readout_and_convert_button(qapp):
    """Regression guard: PlateOrderEditor carries QSizePolicy.Expanding with no
    cap of its own, so inside the page's scroll area it grew to fill the full
    available width/height -- pushing the readout and Convert button (the
    page's primary action) far below the fold, unlike every other Datasets
    page, which caps its plate map and puts the action above it."""
    from datasets.ome_import.controller import OmeImportController

    ctrl = OmeImportController(on_open_in_analyze=lambda _p: None)
    page = ctrl.page

    assert page._plate.maximumWidth() == 330
    assert page._plate.maximumHeight() == 210

    column = page.findChild(QWidget, "ToolPageColumn")      # the tool page's column (datasets/core/tool_page.py)
    outer = column.layout()
    widgets = [outer.itemAt(i).widget() for i in range(outer.count())]
    readout_idx = widgets.index(page._readout)
    run_row_idx = widgets.index(page._run_btn.parentWidget())
    plate_idx = widgets.index(page._plate)
    assert readout_idx < plate_idx
    assert run_row_idx < plate_idx


def test_queue_button_round_trips_source_dest_and_params(qapp, tmp_path):
    """Regression guard: Convert OME-TIFF used to have no "Add to queue" button and
    no QueueableController wiring at all — the only Datasets tool the Job
    Queue couldn't drive. collect_spec()/show_job() must round-trip every
    field params() reads, including the click-defined well order, since
    that's exactly the state a queued run needs to reproduce."""
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "plate.ome.tif", n_frames=2, channel_names=("DAPI",))
    added = []
    ctrl = OmeImportController(
        on_open_in_analyze=lambda _p: None,
        on_add_to_queue=lambda kind, spec: added.append((kind, spec)),
    )
    page = ctrl.page

    page.set_source_path(str(p))
    page.set_destination_path(str(tmp_path / "dest"))
    page._plate.set_order(["B02", "B03"])
    page.refresh_readout()
    assert page._queue_btn.isEnabled()

    page._queue_btn.click()
    assert len(added) == 1
    kind, spec = added[0]
    assert kind == "ome_import"
    assert spec["source"] == str(p)
    assert spec["destination"] == str(tmp_path / "dest")
    assert spec["params"]["well_order"] == ["B02", "B03"]

    # A fresh controller's page restores from that exact spec.
    ctrl2 = OmeImportController(on_open_in_analyze=lambda _p: None)
    ctrl2.show_job(spec)
    page2 = ctrl2.page
    assert page2.source_path() == spec["source"]
    assert page2.destination_path() == spec["destination"]
    assert page2.params().well_order == ("B02", "B03")


def test_analyze_redirects_a_raw_ome_tiff(qapp, tmp_path):
    from analyze.tab import AnalyzeTab

    p = _write_packed(tmp_path / "plate.ome.tif", n_frames=4, channel_names=("GFP",))
    tab = AnalyzeTab()
    tab._input_edit.setText(str(p))
    hint = tab._packed_input_hint()
    assert hint is not None and "Convert OME-TIFF" in hint
    # The output/layout labels carry the redirect, not a run plan.
    assert tab._output_lbl.text() == ""
    assert "Convert OME-TIFF" in tab._layout_lbl.text()


def _select(combo, value):
    combo.setCurrentIndex(
        [combo.itemData(i) for i in range(combo.count())].index(value))


def test_conversion_progress_fills_dials_on_the_acquisition_plate(qapp):
    """The page's only progress readout used to be one run-wide bar, with an
    8x12 plate sitting right above it that never changed during a run. The
    plate that defines the visit order is exactly the set of wells being
    written, so it doubles as the progress view — the same thing Subset's
    picker does."""
    from datasets.ome_import.controller import OmeImportController
    from widgets.well_plate_selector import _parse_well_id

    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page
    grid = page._plate._grid

    page.set_well_fraction("A01", 2, 4)
    assert grid._fractions[_parse_well_id("A01")] == 0.5
    page.set_well_fraction("A01", 4, 4)
    assert grid._fractions[_parse_well_id("A01")] == 1.0

    # "Not counted yet" must not render as a definite zero-filled dial.
    page.set_well_fraction("A02", 0, 0)
    assert _parse_well_id("A02") not in grid._fractions

    page.clear_well_fractions()
    assert grid._fractions == {}
    ctrl.shutdown()


def test_progress_bar_is_hidden_until_a_conversion_starts(qapp):
    """An idle bar reading 0% from page load describes a run nobody asked for
    — the same 'reads as a stuck state' problem every other Datasets page's
    status strip was fixed against."""
    from datasets.ome_import.controller import OmeImportController

    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page
    assert page._progress.isHidden()
    page.set_running(True)
    assert not page._progress.isHidden()
    # Stays up afterwards — it is the result, not just the activity.
    page.set_running(False)
    assert not page._progress.isHidden()
    ctrl.shutdown()


def test_the_plate_is_locked_while_a_conversion_runs(qapp):
    """It is the progress display during a run; a click would edit the very
    order being converted."""
    from datasets.ome_import.controller import OmeImportController

    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page
    assert page._plate.isEnabled()
    page.set_running(True)
    assert not page._plate.isEnabled()
    page.set_running(False)
    assert page._plate.isEnabled()
    ctrl.shutdown()


def test_editing_the_order_after_a_run_drops_the_dials(qapp):
    """A dial says how far through *this* order a conversion got, so a
    different order makes it a statement about wells no longer on screen.

    Without this the plate mixes a finished run's fills with a freshly edited
    path: the well the user just removed keeps its full accent disc, because a
    well carrying a fraction is drawn *as* the dial and never reaches the
    depressed branch."""
    from datasets.ome_import.controller import OmeImportController
    from widgets.well_plate_selector import _parse_well_id

    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page
    grid = page._plate._grid

    page._plate.set_order(["A01", "A02", "A03"])
    for well in ("A01", "A02", "A03"):
        page.set_well_fraction(well, 4, 4)
    assert len(grid._fractions) == 3

    # A click removing A02 from the order.
    page._plate.set_order(["A01", "A03"])
    assert grid._fractions == {}
    assert _parse_well_id("A02") not in grid._fractions
    ctrl.shutdown()


def test_a_grid_edit_preview_also_drops_the_dials(qapp):
    """The same applies to the non-dirty serpentine preview a grid edit
    pushes — it is still a different set of wells."""
    from datasets.ome_import.controller import OmeImportController

    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page
    page._plate.set_preview(["A01", "A02"])
    page.set_well_fraction("A01", 1, 1)
    page._plate.set_preview(["A01", "A02", "A03"])
    assert page._plate._grid._fractions == {}
    ctrl.shutdown()


def test_the_acquisition_plate_is_capped_like_every_other_plate(qapp):
    """It sits in a page, not the rail, so it takes the shared caps — an
    uncapped plate grows to the scroll area's full width and pushes the run
    button below the fold, which is why this page used to hardcode 330/210."""
    from datasets.ome_import.controller import OmeImportController
    from widgets.plate_geometry import PLATE_MAX_HEIGHT, PLATE_MAX_WIDTH

    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    plate = ctrl.page._plate
    assert plate.maximumWidth() == PLATE_MAX_WIDTH
    assert plate.maximumHeight() == PLATE_MAX_HEIGHT   # action row hidden
    ctrl.shutdown()


# ── how a finished conversion reports itself ─────────────────────────────────
#
# This page has no dashboard — it reports on the acquisition plate it already
# draws — so a run's verdict used to reach only the raw log, which the shared
# log furniture hides by default. A conversion that failed looked exactly like
# one that had not been started.


def _page_with_source(tmp_path):
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "plate.ome.tif", n_frames=4,
                      channel_names=("DAPI",))
    ctrl = OmeImportController()
    ctrl.page._src_field.set_path(str(p))
    ctrl.page._on_source_changed()
    return ctrl


def test_a_failed_conversion_is_visible_without_opening_the_log(qapp, tmp_path):

    ctrl = _page_with_source(tmp_path)
    page = ctrl.page
    assert not page._outcome_label.isVisibleTo(page)      # nothing has run yet

    ctrl._on_failed("plate.ome.tif is incomplete: 2 planes carry no image data.")

    assert page._outcome_label.isVisibleTo(page)
    assert page._outcome_label.text().startswith("Failed — ")
    assert "no image data" in page._outcome_label.text()
    assert page._outcome_label.property("textTone") == "failure"
    # The raw log stayed shut: the message has to be readable without it.
    assert not page._raw_log_cb.isChecked()


def test_a_failed_conversion_stops_the_indeterminate_progress_bar(qapp, tmp_path):
    ctrl = _page_with_source(tmp_path)
    page = ctrl.page
    page.set_progress(0, 0)                          # what a launch starts with
    assert page._progress.maximum() == 0             # indeterminate: keeps sweeping

    ctrl._on_failed("boom")

    assert page._progress.maximum() == 1
    assert page._progress.value() == 0


def test_a_cancelled_conversion_reads_as_cancelled_not_failed(qapp, tmp_path):

    ctrl = _page_with_source(tmp_path)
    ctrl._on_failed(CancelledText("Cancelled — partial output was left in the destination."))

    text = ctrl.page._outcome_label.text()
    assert ctrl.page._outcome_label.property("textTone") == "attention"
    # The worker's message already carries the state word; it is not said twice.
    assert text == "Cancelled — partial output was left in the destination."


def test_a_successful_conversion_says_so_on_the_page(qapp, tmp_path):

    ctrl = _page_with_source(tmp_path)
    ctrl._on_succeeded(str(tmp_path / "out"), "Wrote 8 image(s) for 4 well(s)")

    assert ctrl.page._outcome_label.isVisibleTo(ctrl.page)
    assert ctrl.page._outcome_label.text() == "Wrote 8 image(s) for 4 well(s)"
    assert ctrl.page._outcome_label.property("textTone") == "success"


def test_a_new_run_drops_the_previous_run_s_verdict(qapp, tmp_path):
    """A second conversion must not begin wearing the first one's failure."""
    ctrl = _page_with_source(tmp_path)
    ctrl._on_failed("boom")
    ctrl.page.clear_outcome()

    assert not ctrl.page._outcome_label.isVisibleTo(ctrl.page)
    assert ctrl.page._outcome_label.text() == ""
    assert not ctrl.page._outcome_label.property("textTone")
    assert ctrl.page._outcome_label.toolTip() == ""


# ── which input is in force, and what happens to the other one ───────────────


def _click(page, well_id):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    from widgets.well_plate_selector import _parse_well_id

    row, col = _parse_well_id(well_id)
    grid = page._plate._grid
    center = grid._cell_rect(row, col).center()
    grid.mousePressEvent(QMouseEvent(
        QMouseEvent.Type.MouseButtonPress, QPointF(center), Qt.LeftButton,
        Qt.LeftButton, Qt.NoModifier))


def test_clicking_a_path_does_not_inherit_the_grids_seed_well(qapp, tmp_path):
    """The reported case: a 1×1 grid at B02, then four clicked wells.

    The grid's preview used to be submitted as the acquisition order and clicks
    appended to it, so this produced five wells starting at B02 — every clicked
    well one stage position later than the user meant.
    """
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "plate.ome.tif", n_frames=4,
                      channel_names=("DAPI",))
    ctrl = OmeImportController()
    page = ctrl.page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    page._rows_edit.setText("1")
    page._cols_edit.setText("1")
    page._origin_edit.setText("B02")
    page.refresh_readout()
    assert page._plate.order() == ["B02"]          # the grid's live preview
    assert page.params().well_order == ()          # …which is not an input

    for well in ("C03", "C04", "D04", "D03"):
        _click(page, well)
    page.refresh_readout()

    assert page.params().well_order == ("C03", "C04", "D04", "D03")
    assert "C03→D03" in page._verdict.text()
    assert "explicit path" in page._verdict.text()


def test_a_hand_drawn_path_greys_out_the_grid_controls(qapp, tmp_path):
    """The user's complaint: fields that still accept input and are ignored."""
    from datasets.ome_import.controller import OmeImportController

    page = OmeImportController().page
    page._rows_edit.setText("2")
    page._cols_edit.setText("2")
    page.refresh_readout()
    assert page._rows_edit.isEnabled()
    assert not page._grid_note.isVisibleTo(page)

    _click(page, "C03")
    page.refresh_readout()

    for w in (page._rows_edit, page._cols_edit, page._origin_edit,
              page._direction_cb):
        assert not w.isEnabled()
    assert page._grid_note.isVisibleTo(page)
    # FOVs and frame order describe the file, not the ordering — still live.
    assert page._fovs_edit.isEnabled()


def test_clearing_the_path_hands_the_grid_back(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    page = OmeImportController().page
    page._rows_edit.setText("2")
    page._cols_edit.setText("2")
    page.refresh_readout()
    _click(page, "C03")
    page.refresh_readout()
    assert not page._rows_edit.isEnabled()

    page._plate.clear()
    page.refresh_readout()

    assert page._rows_edit.isEnabled()
    assert not page._grid_note.isVisibleTo(page)
    assert page.params().well_order == ()
    assert page._plate.order() == ["A01", "A02", "B02", "B01"]   # grid again


def test_a_malformed_count_blocks_the_run_and_names_the_field(qapp, tmp_path):
    """`_as_int`-or-zero made "two", "1.5" and "0" mean the same silent auto."""
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "plate.ome.tif", n_frames=4,
                      channel_names=("DAPI",))
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    page._rows_edit.setText("1")
    page._cols_edit.setText("4")
    page.refresh_readout()
    assert page._run_btn.isEnabled()

    for text, field, expected in (
        ("abc", "_workers_edit", "Workers must be a whole number"),
        ("0", "_fovs_edit", "FOVs per well must be 1 or more"),
        ("two", "_rows_edit", "Rows must be a whole number"),
    ):
        getattr(page, field).setText(text)
        page.refresh_readout()
        assert not page._run_btn.isEnabled(), (field, text)
        assert not page._queue_btn.isEnabled(), (field, text)
        assert expected in page._verdict.text(), (field, text)
        assert page._verdict.property("textTone") == "attention"
        getattr(page, field).setText("")


def test_a_refused_plan_is_red_and_a_good_one_is_not(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "plate.ome.tif", n_frames=4,
                      channel_names=("DAPI",))
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    page._rows_edit.setText("1")
    page._cols_edit.setText("4")
    page.refresh_readout()
    assert (page._verdict.property("textRole") == "help" and not page._verdict.property("textTone"))
    assert page._verdict.text()

    page._cols_edit.setText("3")        # 4 frames don't divide into 3 wells
    page.refresh_readout()
    assert page._verdict.property("textTone") == "failure"
    assert page._verdict.text() and not page._verdict.text().startswith(("⚠", "✓"))


def test_a_destination_that_already_holds_wells_blocks_the_run(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "plate.ome.tif", n_frames=4,
                      channel_names=("DAPI",))
    dest = tmp_path / "out_dataset"
    (dest / "in").mkdir(parents=True)
    (dest / "in" / "A01.zip").write_bytes(b"PK\x05\x06" + b"\0" * 18)

    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    page._rows_edit.setText("1")
    page._cols_edit.setText("4")
    page.set_destination_path(str(dest))
    page.refresh_readout()

    # A conversion overwrites the wells it writes and keeps the rest, which
    # would leave one folder holding two different plates.
    assert not page._run_btn.isEnabled()


def test_a_run_locks_every_input_that_would_redraw_the_plate(qapp, tmp_path):
    """A grid edit mid-run used to re-seed the preview, so the plate showed
    wells that were not being written and lost the dials for the ones that
    were, while the conversion carried on against the order it started with."""
    from datasets.ome_import.controller import OmeImportController

    page = OmeImportController().page
    page._rows_edit.setText("2")
    page._cols_edit.setText("2")
    page.refresh_readout()
    page.set_running(True)
    page.set_well_fraction("A01", 1, 2)
    assert page._plate._grid._fractions

    # Enumerated, not listed. A hand-written roster cannot fail when a control
    # is added, and one was: "Use this" arrived a PR later, outside the lock,
    # and clearing the plate through it wiped every dial mid-run.
    from PySide6.QtWidgets import QComboBox, QLineEdit, QPushButton

    live = []
    for kind in (QComboBox, QLineEdit, QPushButton):
        live += [w for w in page.findChildren(kind)
                 if w.isEnabled() and w.isVisibleTo(page)]
    # Convert and Queue are gated on their own, Open appears only afterwards,
    # and the log's Clear empties a display rather than an input. A PathField's
    # box is read-only and stays readable on purpose while a run goes (it locks
    # its Browse button instead) — that is the one piece of context someone
    # watching a long run most wants to check.
    # The page's "More about this page" toggle shows help text and changes nothing the run reads.
    allowed = {page._run_btn, page._queue_btn, page._open_btn, page.findChild(QPushButton, "ToolPageMore")}
    unlocked = [
        w for w in live
        if w not in allowed
        and not (isinstance(w, QLineEdit) and w.isReadOnly())
        and not (isinstance(w, QPushButton) and w.text().strip() == "Clear")
    ]
    assert not unlocked, (
        "these edit the run's inputs and stayed live: "
        + ", ".join(sorted(w.text() or w.objectName() or type(w).__name__
                           for w in unlocked)))
    for w in (page._rows_edit, page._cols_edit, page._origin_edit, page._direction_cb, page._snake_cb,
              page._fovs_edit, page._seed_btn,
              page._clear_path_btn, page._workers_edit, page._plate,
              page._suggest_btn):
        assert not w.isEnabled(), w

    page._cols_edit.setText("3")        # the keystroke that used to do it
    page.refresh_readout()
    assert page._plate.order() == ["A01", "A02", "B02", "B01"]
    assert page._plate._grid._fractions


# ── the layout the file already knows ────────────────────────────────────────


def _plate_scan(path, rows, cols, fovs, *, serpentine=True):
    """An OME-TIFF carrying real plate stage coordinates in its Plane elements."""
    pitch, fov = 9000.0, 600.0
    coords = []
    for r in range(rows):
        line = list(range(cols))
        if serpentine and r % 2:
            line.reverse()
        for c in line:
            for f in range(fovs):
                coords.append((c * pitch + (f % 2) * fov, r * pitch + (f // 2) * fov))
    planes = "".join(
        f'<Plane TheT="{i}" TheC="0" TheZ="0" PositionX="{x}" PositionY="{y}"/>'
        for i, (x, y) in enumerate(coords))
    mapping = "".join(
        f'<TiffData FirstT="{i}" FirstC="0" FirstZ="0" IFD="{i}" PlaneCount="1"/>'
        for i in range(len(coords)))
    xml = (
        '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
        '<Image ID="Image:0" Name="scan"><Pixels ID="Pixels:0" '
        'DimensionOrder="XYZCT" Type="uint16" SizeX="6" SizeY="6" SizeC="1" '
        f'SizeZ="1" SizeT="{len(coords)}">'
        '<Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>'
        f'{planes}{mapping}</Pixels></Image></OME>')
    tifffile.imwrite(str(path), np.zeros((len(coords), 6, 6), np.uint16),
                    description=xml, metadata=None, photometric="minisblack")
    return path


def _shaped_scan(path, cells, *, fovs=1):
    """An OME-TIFF whose stage coordinates visit exactly *cells*, in that order.

    Unlike `_plate_scan` the shape need not be a rectangle: an L, a diagonal, a
    plate with rows left out. The point of the fixture is that real experiments
    skip wells and the page has to read them.
    """
    pitch, fov = 9000.0, 600.0
    coords = [
        (c * pitch + (f % 2) * fov, r * pitch + (f // 2) * fov)
        for r, c in cells for f in range(fovs)
    ]
    planes = "".join(
        f'<Plane TheT="{i}" TheC="0" TheZ="0" PositionX="{x}" PositionY="{y}"/>'
        for i, (x, y) in enumerate(coords))
    mapping = "".join(
        f'<TiffData FirstT="{i}" FirstC="0" FirstZ="0" IFD="{i}" PlaneCount="1"/>'
        for i in range(len(coords)))
    xml = (
        '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
        '<Image ID="Image:0" Name="scan"><Pixels ID="Pixels:0" '
        'DimensionOrder="XYZCT" Type="uint16" SizeX="6" SizeY="6" SizeC="1" '
        f'SizeZ="1" SizeT="{len(coords)}">'
        '<Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>'
        f'{planes}{mapping}</Pixels></Image></OME>')
    tifffile.imwrite(str(path), np.zeros((len(coords), 6, 6), np.uint16),
                     description=xml, metadata=None, photometric="minisblack")
    return path


def test_the_page_offers_the_layout_the_file_describes(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "scan.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    assert not page._suggest_row.isVisibleTo(page)

    page._src_field.set_path(str(p))
    page._on_source_changed()

    assert page._suggest_row.isVisibleTo(page)
    assert "2×3 wells × 4 FOV(s)" in page._suggest_label.text()
    # Applied on sight, because the form still held only its defaults: a file
    # that describes itself should not need the same answers typed back in.
    assert (page._rows_edit.text(), page._cols_edit.text()) == ("2", "3")
    assert page._fovs_edit.text() == "4"


def test_an_answered_form_is_never_overwritten_by_the_file(qapp, tmp_path):
    """The metadata beats the defaults it replaces and loses to anything typed
    on purpose — including a grid that happens to disagree with the file."""
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "scan.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    page._rows_edit.setText("3")
    page._cols_edit.setText("8")
    page._src_field.set_path(str(p))
    page._on_source_changed()

    assert (page._rows_edit.text(), page._cols_edit.text()) == ("3", "8")
    assert page._suggest_row.isVisibleTo(page)      # still offered
    page._apply_suggestion()                        # …and applied when asked
    assert (page._rows_edit.text(), page._cols_edit.text()) == ("2", "3")


def test_applying_the_suggestion_fills_the_ordering_controls(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "scan.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    page._origin_edit.setText("B02")
    page._apply_suggestion()

    assert (page._rows_edit.text(), page._cols_edit.text()) == ("2", "3")
    assert page._fovs_edit.text() == "4"
    assert page._direction_cb.currentData() == "row"
    # Pressing the button is asking for the file's answer, and these
    # coordinates are stated in the plate's own frame — so the origin it names
    # replaces the typed one, and the block is placed where the file says.
    # (Nothing is overwritten *without* being asked: see
    # test_an_answered_form_is_never_overwritten_by_the_file.)
    assert page._origin_edit.text() == "A01"
    assert page._plate.order() == ["A01", "A02", "A03", "B03", "B02", "B01"]
    assert "6 well(s) A01→B01" in page._verdict.text()


def test_no_layout_is_offered_when_the_file_has_no_stage_coordinates(qapp, tmp_path):
    """The row stays, but as an explanation rather than an offer — see
    test_a_file_with_no_stage_coordinates_says_so."""
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "bare.ome.tif", n_frames=6,
                      channel_names=("DAPI",))
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    assert page._suggestion is None
    assert not page._suggest_btn.isVisibleTo(page)


def test_the_stage_path_is_drawn_under_the_plate_and_anchored_at_the_origin(
        qapp, tmp_path):
    """The plate can only say which well a position belongs to. Every field of
    view inside one well is that same cell, so the route through them — and how
    far off-centre they sit — has nowhere else on the page to appear."""
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "scan.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    assert not page._path_view.isVisibleTo(page)

    page._src_field.set_path(str(p))
    page._on_source_changed()

    assert page._path_view.isVisibleTo(page)
    assert page._path_caption.isVisibleTo(page)
    points = page._path_view._points
    assert len(points) == 24                      # one dot per image, not per well
    assert points[0] == (0.0, 0.0)                # anchored at A01 by default
    # The four fields of the first well are a fraction of a cell apart.
    assert 0 < points[1][0] - points[0][0] < 0.25

    page._origin_edit.setText("B02")
    page.refresh_readout()
    assert page._path_view._points[0] == (1.0, 1.0)


def test_fit_whole_path_does_what_double_clicking_the_path_does(qapp, tmp_path):
    """A double click on the stage path fits the whole run again; the button
    under the path is the route a user can see. It appears with the path and
    is enabled only while the path is zoomed in."""
    from PySide6.QtCore import QPointF

    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "scan.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    fit = page._path_fit_btn
    assert fit.text() == "Fit whole path" and not fit.isVisibleTo(page)

    page._src_field.set_path(str(p))
    page._on_source_changed()
    assert fit.isVisibleTo(page) and not fit.isEnabled()

    view = page._path_view
    view.setZoom(3.0, QPointF(10.0, 10.0))
    view._pan = QPointF(25.0, -8.0)
    assert view._zoom == 3.0 and fit.isEnabled()
    fit.click()
    assert view._zoom == 1.0 and view._pan == QPointF(0.0, 0.0)
    assert not fit.isEnabled()


def _plate_timelapse(path, rows, cols, fovs, cycles, *, wobble=0.31):
    """A plate scan imaged *cycles* times, with the stage wobble a real one has.

    Bit-identical repeats would be answered correctly by comparing coordinates
    for equality, which is not what a microscope writes and not what the page
    has to survive.
    """
    pitch, fov = 9000.0, 600.0
    once = [
        (c * pitch + (f % 2) * fov, r * pitch + (f // 2) * fov)
        for r in range(rows)
        for c in (range(cols) if r % 2 == 0 else range(cols - 1, -1, -1))
        for f in range(fovs)
    ]
    coords = [
        (x + wobble * ((t % 3) - 1), y - wobble * 0.7 * (t % 2))
        for t in range(cycles) for x, y in once
    ]
    planes = "".join(
        f'<Plane TheT="{i}" TheC="0" TheZ="0" PositionX="{x}" PositionY="{y}"/>'
        for i, (x, y) in enumerate(coords))
    mapping = "".join(
        f'<TiffData FirstT="{i}" FirstC="0" FirstZ="0" IFD="{i}" PlaneCount="1"/>'
        for i in range(len(coords)))
    xml = (
        '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
        '<Image ID="Image:0" Name="lapse"><Pixels ID="Pixels:0" '
        'DimensionOrder="XYZCT" Type="uint16" SizeX="6" SizeY="6" SizeC="1" '
        f'SizeZ="1" SizeT="{len(coords)}">'
        '<Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>'
        f'{planes}{mapping}</Pixels></Image></OME>')
    tifffile.imwrite(str(path), np.zeros((len(coords), 6, 6), np.uint16),
                     description=xml, metadata=None, photometric="minisblack")
    return path, len(once)


def test_the_page_draws_one_cycle_of_a_timelapse_and_says_so(qapp, tmp_path):
    """Drawing all four cycles is one map drawn four times over: every dot
    lands on a dot and the numbering runs to four times the map's real length.
    The caption has to name the shortfall, because a picture showing a quarter
    of the file's coordinates and saying nothing is the silent substitution."""
    from datasets.ome_import.controller import OmeImportController

    p, per_cycle = _plate_timelapse(tmp_path / "lapse.ome.tif", 2, 3, 4, 4)
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    assert len(page._path_view._points) == per_cycle
    caption = page._path_caption.text()
    assert f"{per_cycle * 4} coordinates" in caption
    assert "one cycle" in caption
    # And the form is filled with the fields of one cycle, not the visits.
    assert "2×3 wells × 4 FOV(s)" in page._suggest_label.text()
    assert "4 timepoint(s)" in page._suggest_label.text()


def test_a_run_with_no_repeats_says_nothing_about_cycles(qapp, tmp_path):
    """The caption earns its words: nothing was left out, so there is nothing
    to explain, and a line saying so on every file is noise."""
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "once.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    assert len(page._path_view._points) == 24
    assert "one cycle" not in page._path_caption.text()


def test_mirroring_moves_the_plate_order_and_the_drawing_together(qapp, tmp_path):
    """A stage whose X decreases across the plate describes the same block
    visited from the other end. The checkbox has to reach the wells a run would
    write, not only the picture — a drawing that flips while the order stays put
    is a map that disagrees with the conversion beside it."""
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "scan.ome.tif", 2, 3, 1, serpentine=False)
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    assert page._mirror_row.isVisibleTo(page)
    straight_order = list(page._plate.order())
    straight_path = list(page._path_view._points)
    assert straight_order[:3] == ["A01", "A02", "A03"]

    page._flip_x_cb.setChecked(True)

    assert list(page._plate.order())[:3] == ["A03", "A02", "A01"]
    flipped_path = page._path_view._points
    assert flipped_path[0] == (2.0, 0.0)              # starts at the far well
    assert flipped_path[-1][0] < flipped_path[0][0]   # and runs the other way

    page._flip_x_cb.setChecked(False)
    assert list(page._plate.order()) == straight_order
    assert page._path_view._points == straight_path


def test_mirroring_does_not_overwrite_a_grid_the_user_typed(qapp, tmp_path):
    """The form is the user's the moment they answer it. The drawing still
    flips — that is what was asked for — and the two disagreeing on screen is
    the honest picture of a grid that no longer matches the coordinates.

    A serpentine scan, so the file's answer is the grid fields rather than an
    explicit path: an explicit order is the file's under this page's rules even
    when a grid has been typed beside it, and re-offering *that* mirrored is
    right."""
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "scan.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    assert (page._rows_edit.text(), page._cols_edit.text()) == ("2", "3")

    page._rows_edit.setText("1")
    page._cols_edit.setText("6")
    page.refresh_readout()

    page._flip_x_cb.setChecked(True)
    assert (page._rows_edit.text(), page._cols_edit.text()) == ("1", "6")
    # The drawing did flip: anchored where the user's Origin says, it now runs
    # off the left of the plate, which is the visible disagreement.
    points = page._path_view._points
    assert points[0][0] == 0.0
    assert min(x for x, _ in points) < 0


def test_the_mirror_control_appears_only_with_coordinates_to_mirror(qapp, tmp_path):
    """A live control over an empty box invites the user to answer a question
    the file never asked."""
    from datasets.ome_import.controller import OmeImportController

    page = OmeImportController().page
    assert not page._mirror_row.isVisibleTo(page)

    p = _write_packed(tmp_path / "bare.ome.tif", n_frames=6,
                      channel_names=("DAPI",))
    page._src_field.set_path(str(p))
    page._on_source_changed()
    assert not page._mirror_row.isVisibleTo(page)     # no stage coordinates


def test_the_snake_can_be_turned_off(qapp, tmp_path):
    """The grid could only ever generate a snake, so a raster — every line swept
    the same way — could only be had by clicking wells one at a time. Read as a
    snake it labels every second line backwards, with the well count still
    right, which is a silent well-mapping error."""
    from datasets.ome_import.controller import OmeImportController

    page = OmeImportController().page
    page._rows_edit.setText("2")
    page._cols_edit.setText("3")
    page.refresh_readout()
    assert page._snake_cb.isChecked()
    assert page._plate.order() == ["A01", "A02", "A03", "B03", "B02", "B01"]

    page._snake_cb.setChecked(False)
    assert page._plate.order() == ["A01", "A02", "A03", "B01", "B02", "B03"]
    # And it reaches the settings a run would use, not only the preview.
    assert page.raw_fields().to_params().serpentine is False


def test_a_raster_file_fills_the_grid_and_unticks_the_snake(qapp, tmp_path):
    """What the file says now lands in the controls rather than being handed
    over as an explicit path: a raster is a grid the user can still edit."""
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "raster.ome.tif", 2, 3, 4, serpentine=False)
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    assert (page._rows_edit.text(), page._cols_edit.text()) == ("2", "3")
    assert page._snake_cb.isChecked() is False
    assert not page._plate.is_dirty()          # the grid says it, not a path
    assert "no snake" in page._suggest_label.text()


def test_a_scattered_selection_of_wells_is_mapped_from_the_stated_unit(
        qapp, tmp_path):
    """Any selection at all, when the file says what its coordinates mean. The
    wells here share no row and no column and none is next to another, so there
    is no adjacent pair anywhere to learn a pitch from — the whole run reads as
    three neighbouring wells without the unit, and exactly as imaged with it."""
    from datasets.ome_import.controller import OmeImportController

    pitch = 9000.0
    cells = [(1, 1), (3, 6), (6, 10)]                    # B02, D07, G11
    coords = [(c * pitch, r * pitch) for r, c in cells]
    planes = "".join(
        f'<Plane TheT="{i}" TheC="0" TheZ="0" PositionX="{x}" PositionY="{y}" '
        # "um", not "µm": a TIFF description is 7-bit ASCII, so a real file
        # writes the micro sign as an XML entity or spells it out. Both reach
        # the parser as the same unit — `test_ome_explode` covers the entity.
        'PositionXUnit="um" PositionYUnit="um"/>'
        for i, (x, y) in enumerate(coords))
    mapping = "".join(
        f'<TiffData FirstT="{i}" FirstC="0" FirstZ="0" IFD="{i}" PlaneCount="1"/>'
        for i in range(len(coords)))
    xml = ('<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
           '<Image ID="Image:0" Name="scatter"><Pixels ID="Pixels:0" '
           'DimensionOrder="XYZCT" Type="uint16" SizeX="4" SizeY="4" SizeC="1" '
           f'SizeZ="1" SizeT="{len(coords)}">'
           '<Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>'
           f'{planes}{mapping}</Pixels></Image></OME>')
    p = tmp_path / "scatter.ome.tif"
    tifffile.imwrite(str(p), np.zeros((len(coords), 4, 4), np.uint16),
                     description=xml, metadata=None, photometric="minisblack")

    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    # The wells themselves, with nothing typed. A known unit makes the
    # coordinates plate-referenced arithmetic — A01 at the origin, every centre
    # a whole number of pitches out — so `absolute_origin` places the block as
    # well as shaping it, and the Origin box is filled to match.
    assert page._plate.order() == ["B02", "D07", "G11"]
    assert page._origin_edit.text() == "B02"
    assert page._run_btn.isEnabled()

    # And the Origin stays the user's to override, as for any inferred order.
    page._origin_edit.setText("A01")
    page.refresh_readout()
    assert page._plate.order() == ["A01", "C06", "F10"]


def test_a_finished_well_does_not_look_like_an_unstarted_one(qapp, tmp_path):
    """The dial paints its done wedge in the well's own state colour, and a
    well on the acquisition path is already lit in that same accent — so at
    100% the two converged and a well that had just been written looked exactly
    like one that had not been started. Measured on the rendered plate rather
    than on the fraction the widget holds: what went wrong was the colour, and
    every value inside the widget was correct throughout."""
    from PySide6.QtGui import QPixmap

    from datasets.ome_import.controller import OmeImportController

    page = OmeImportController().page
    page._plate.setFixedSize(660, 420)
    page._plate.set_order(["A01", "A02", "A03", "A04"])
    page._plate.show()
    qapp.processEvents()

    page.set_well_fraction("A02", 1, 2)          # halfway
    page.set_well_fraction("A03", 4, 4)          # finished

    def body(col):
        pixmap = QPixmap(page._plate.size())
        page._plate.render(pixmap)
        rect = page._plate.cellRect(0, col)
        # Clear of the visit number drawn at the centre.
        return pixmap.toImage().pixelColor(
            int(rect.center().x() + rect.width() * 0.28),
            int(rect.center().y()))

    unstarted, half, done = body(0), body(1), body(2)
    assert done != unstarted
    # Green, not a slightly different blue: the two used to differ by four
    # points per channel, which is not a difference anyone can see.
    assert done.green() > done.blue() and done.green() > done.red()
    assert half.blue() > half.green()            # still in progress, still blue

    # A second run must not open on a plate still green from the first.
    page.clear_well_fractions()
    assert body(2).blue() > body(2).green()


def test_the_stage_path_follows_a_hand_drawn_first_well(qapp, tmp_path):
    """The anchor is wherever position 1 will actually land, which a clicked
    path decides for itself."""
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "scan.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    _click(page, "D05")
    page.refresh_readout()
    assert page._path_view._points[0] == (4.0, 3.0)      # column 5, row D


def test_no_path_is_drawn_when_the_file_has_no_coordinates(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "bare.ome.tif", n_frames=6,
                      channel_names=("DAPI",))
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    assert not page._path_view.isVisibleTo(page)
    assert not page._path_caption.isVisibleTo(page)


def test_the_stage_inference_runs_once_per_file_not_once_per_keystroke(
        qapp, tmp_path, monkeypatch):
    """Every box on this page recomputes the readout as it is typed in, and the
    inference is a function of the *file*. Left to re-derive itself it ran twice
    per character — on a 96-well timelapse that is 190 ms of UI thread each."""
    import datasets.ome_import.view as view_module
    from datasets.ome_import.controller import OmeImportController

    calls = []
    real = view_module.infer_layout
    monkeypatch.setattr(view_module, "infer_layout",
                        lambda layout: (calls.append(1), real(layout))[1])

    p = _plate_scan(tmp_path / "scan.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    assert len(calls) == 1

    for text in ("A", "A0", "A03"):
        page._origin_edit.setText(text)
    page._rows_edit.setText("2")
    page._workers_edit.setText("4")
    _click(page, "D05")
    assert len(calls) == 1, "the inference re-ran for a change the file didn't make"
    # …and the drawing still followed every one of those edits.
    assert page._path_view._points[0] == (4.0, 3.0)


def test_the_readout_says_a_run_will_be_resumed(qapp, tmp_path):
    from datasets.ome_import.controller import OmeImportController
    from datasets.ome_import.ome_import_compute import write_run_marker

    p = _write_packed(tmp_path / "plate.ome.tif", n_frames=6,
                      channel_names=("DAPI",))
    dest = tmp_path / "out"
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    page._rows_edit.setText("1")
    page._cols_edit.setText("6")
    page.set_destination_path(str(dest))
    page.refresh_readout()
    assert "Resuming" not in page._readout.text()
    assert page._run_btn.isEnabled()

    # A previous attempt on the same settings left two wells and its marker.
    write_run_marker(dest, p, page.params())
    (dest / "in").mkdir(parents=True, exist_ok=True)
    for well in ("A01", "A02"):
        (dest / "in" / f"{well}.zip").write_bytes(b"PK\x05\x06" + b"\0" * 18)
    page.refresh_readout()

    assert "Resuming an interrupted run: 2 well(s)" in page._readout.text()
    assert page._run_btn.isEnabled()      # a resume is a run, not a refusal

    # Change the grid and the same folder becomes a refusal, not a resume.
    page._cols_edit.setText("3")
    page._rows_edit.setText("2")
    page.refresh_readout()
    assert not page._run_btn.isEnabled()


def test_a_plate_referenced_file_needs_nothing_typed(qapp, tmp_path):
    """The whole point: pick the file, and the page already knows which wells
    were imaged — because the coordinates are stated in the plate's frame."""
    from datasets.ome_import.controller import OmeImportController

    pitch, fov = 9000.0, 600.0
    coords = [(c * pitch + (f % 2) * fov, r * pitch + (f // 2) * fov)
              for r in (2, 3) for c in (3, 4, 5) for f in range(4)]
    planes = "".join(
        f'<Plane TheT="{i}" TheC="0" TheZ="0" PositionX="{x}" PositionY="{y}"/>'
        for i, (x, y) in enumerate(coords))
    mapping = "".join(
        f'<TiffData FirstT="{i}" FirstC="0" FirstZ="0" IFD="{i}" PlaneCount="1"/>'
        for i in range(len(coords)))
    xml = ('<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
           '<Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYZCT" '
           'Type="uint16" SizeX="6" SizeY="6" SizeC="1" SizeZ="1" '
           f'SizeT="{len(coords)}">'
           '<Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>'
           f'{planes}{mapping}</Pixels></Image></OME>')
    p = tmp_path / "plate.ome.tif"
    tifffile.imwrite(str(p), np.zeros((len(coords), 6, 6), np.uint16),
                     description=xml, metadata=None, photometric="minisblack")

    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    assert page._origin_edit.text() == "C04"
    assert page._fovs_edit.text() == "4"
    assert page._plate.order() == ["C04", "C05", "C06", "D04", "D05", "D06"]
    assert "6 well(s) C04→D06" in page._verdict.text()
    assert "starting at C04" in page._suggest_label.text()


def test_a_wrong_starting_well_can_still_be_corrected_by_hand(qapp, tmp_path):
    """The place is the one thing the coordinates can get wrong in a way only
    the user can see — a scope-framed file that happens to look plate-framed —
    so Origin has to stay live over the file's own order and re-place it, not
    be greyed out as a hand-drawn path would grey it."""
    from datasets.ome_import.controller import OmeImportController

    # An L: the grid fields cannot express it whichever way they sweep, so the
    # file hands over an explicit order — the state in which the grid controls
    # used to go dead. (A raster reaches the page as a grid with Snake
    # unticked, so it no longer exercises this.)
    p = _shaped_scan(tmp_path / "scan.ome.tif",
                     [(0, 0), (0, 1), (0, 2), (1, 0), (2, 0)], fovs=4)
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    assert page._plate.is_dirty()                 # the file supplied an order
    assert page._origin_edit.isEnabled()
    assert page._file_order_note.isVisibleTo(page)

    page._origin_edit.setText("F07")
    page.refresh_readout()

    assert page._plate.order()[0] == "F07"
    assert "F07" in page._verdict.text()
    assert page._run_btn.isEnabled()

    # A click still takes the order over, and *then* the grid controls go dead.
    _click(page, "H12")
    page.refresh_readout()
    assert not page._order_from_file
    assert not page._origin_edit.isEnabled()
    assert page._grid_note.isVisibleTo(page)


def test_a_file_with_no_stage_coordinates_says_so(qapp, tmp_path):
    """Otherwise a file the layout cannot be read from looks exactly like one
    the feature forgot to look at: nothing appears, the grid stays 1x1, and the
    only well lit on the plate is A01."""
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "bare.ome.tif", n_frames=98,
                      channel_names=("DAPI",))
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    assert page._suggest_row.isVisibleTo(page)
    assert "no stage coordinates" in page._suggest_label.text()
    assert not page._suggest_btn.isVisibleTo(page)     # nothing to apply
    # …and the refusal that follows names the splits that would work.
    page._rows_edit.setText("3")
    page._cols_edit.setText("4")
    page.refresh_readout()
    assert "can only split as" in page._verdict.text()


def test_a_file_with_no_coordinates_reports_what_it_does_carry(qapp, tmp_path):
    """"No stage coordinates found" and "looked in the wrong place" are the
    same sentence to a user. The page names the metadata the file does hold and
    puts a sample of its keys in the log, which is the one thing that can be
    sent back when a file still yields no layout."""
    from datasets.ome_import.controller import OmeImportController

    p = _write_packed(tmp_path / "bare.ome.tif", n_frames=6,
                      channel_names=("DAPI",))
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    label = page._suggest_label.text()
    assert "no stage coordinates" in label
    assert "Metadata it does carry:" in label
    assert "ome_xml_chars" in label
    assert "no key/value metadata" in page.log_text()


def test_the_stage_path_view_is_laid_out_with_a_real_size(qapp, tmp_path):
    """It reported visible, held its 24 points, and measured 0x0 — so the second
    drawing under the plate never appeared, for any file."""
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "scan.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    page.resize(1100, 1000)
    page.show()
    qapp.processEvents()
    page._src_field.set_path(str(p))
    page._on_source_changed()
    qapp.processEvents()

    assert page._path_view._points
    assert page._path_view.height() > 0
    assert page._path_view.width() > 0
    # …and the same box as the plate it sits under, so the cells line up.
    assert page._path_view.height() == page._plate.height()
    page.hide()


def test_a_block_too_big_for_a_plate_says_why_the_grid_stayed_empty(qapp, tmp_path):
    """`place` refuses a block that runs off the plate, so `suggest_layout`
    returns nothing and the form stays as it was — while the path, which needs
    no placement, still draws and overflows. Silence there is the worst of the
    three states: something clearly happened and nothing accounts for it."""
    from datasets.ome_import.controller import OmeImportController

    # What a pitch mistaken for the field spacing produces: a 20x20 "plate".
    coords = [(c * 600.0, r * 600.0) for r in range(20) for c in range(20)]
    planes = "".join(
        f'<Plane TheT="{i}" TheC="0" TheZ="0" PositionX="{x}" PositionY="{y}"/>'
        for i, (x, y) in enumerate(coords))
    mapping = "".join(
        f'<TiffData FirstT="{i}" FirstC="0" FirstZ="0" IFD="{i}" PlaneCount="1"/>'
        for i in range(len(coords)))
    xml = ('<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
           '<Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYZCT" '
           'Type="uint16" SizeX="4" SizeY="4" SizeC="1" SizeZ="1" '
           f'SizeT="{len(coords)}">'
           '<Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>'
           f'{planes}{mapping}</Pixels></Image></OME>')
    p = tmp_path / "toobig.ome.tif"
    tifffile.imwrite(str(p), np.zeros((len(coords), 4, 4), np.uint16),
                     description=xml, metadata=None, photometric="minisblack")

    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    label = page._suggest_label.text()
    assert "20×20" in label
    assert "not a 96-well plate" in label
    assert "fields of view" in label
    assert not page._suggest_btn.isVisibleTo(page)      # nothing to apply
    assert (page._rows_edit.text(), page._cols_edit.text()) == ("1", "1")
    # The path still draws, scaled to fit, and its caption says the scale changed.
    assert page._path_view._points
    assert page._path_view.isFitted()
    assert "no longer a well" in page._path_caption.text()


def test_an_l_shaped_scan_is_read_and_offered_as_a_path(qapp, tmp_path):
    """A scan that is not a filled rectangle is still a scan. The grid fields
    cannot describe an L, but the plate can — this page has taken arbitrary
    orders since it grew a clickable one — so the shape is read and handed over
    as the order itself rather than thrown away with the fields per well and the
    visit order that were never in doubt."""
    from datasets.ome_import.controller import OmeImportController

    coords = [(0.0, 0.0), (9000.0, 0.0), (18000.0, 0.0), (0.0, 9000.0)]  # an L
    planes = "".join(
        f'<Plane TheT="{i}" TheC="0" TheZ="0" PositionX="{x}" PositionY="{y}"/>'
        for i, (x, y) in enumerate(coords))
    mapping = "".join(
        f'<TiffData FirstT="{i}" FirstC="0" FirstZ="0" IFD="{i}" PlaneCount="1"/>'
        for i in range(len(coords)))
    xml = ('<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
           '<Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYZCT" '
           'Type="uint16" SizeX="4" SizeY="4" SizeC="1" SizeZ="1" '
           f'SizeT="{len(coords)}">'
           '<Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>'
           f'{planes}{mapping}</Pixels></Image></OME>')
    p = tmp_path / "ragged.ome.tif"
    tifffile.imwrite(str(p), np.zeros((len(coords), 4, 4), np.uint16),
                     description=xml, metadata=None, photometric="minisblack")

    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    assert page._suggest_row.isVisibleTo(page)
    label = page._suggest_label.text()
    # The extent and the well count both, since for a sparse shape they differ
    # and naming only the extent claims wells the run never imaged.
    assert "4 wells in a 2×3 block" in label
    assert "as an explicit path" in label
    assert page._suggest_btn.isVisibleTo(page)
    # And the offer is the L itself, in visit order.
    assert page._plate.order() == ["A01", "A02", "A03", "B01"]


def test_a_scan_with_uneven_fields_per_well_is_still_refused(qapp, tmp_path):
    """The refusal that remains, and why it is not the one above: no single
    FOVs-per-well setting can describe wells holding different numbers of
    fields, so there is nothing to offer — but the file plainly holds positions
    and must not look like one that holds none."""
    from datasets.ome_import.controller import OmeImportController

    # A01 gets two fields, A02 one.
    coords = [(0.0, 0.0), (600.0, 0.0), (9000.0, 0.0)]
    planes = "".join(
        f'<Plane TheT="{i}" TheC="0" TheZ="0" PositionX="{x}" PositionY="{y}"/>'
        for i, (x, y) in enumerate(coords))
    mapping = "".join(
        f'<TiffData FirstT="{i}" FirstC="0" FirstZ="0" IFD="{i}" PlaneCount="1"/>'
        for i in range(len(coords)))
    xml = ('<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
           '<Image ID="Image:0"><Pixels ID="Pixels:0" DimensionOrder="XYZCT" '
           'Type="uint16" SizeX="4" SizeY="4" SizeC="1" SizeZ="1" '
           f'SizeT="{len(coords)}">'
           '<Channel ID="Channel:0:0" Name="DAPI" SamplesPerPixel="1"/>'
           f'{planes}{mapping}</Pixels></Image></OME>')
    p = tmp_path / "uneven.ome.tif"
    tifffile.imwrite(str(p), np.zeros((len(coords), 4, 4), np.uint16),
                     description=xml, metadata=None, photometric="minisblack")

    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()

    label = page._suggest_label.text()
    assert "3 stage position(s)" in label
    assert "different numbers of fields" in label
    assert "wells skipped is fine" in label     # names what it is *not*
    assert not page._suggest_btn.isVisibleTo(page)


def test_every_outcome_of_reading_a_file_says_something(qapp, tmp_path):
    """Four ways this can end, and the page has to account for all of them:
    a layout to offer, a block too big to be a plate, coordinates that describe
    no grid, and no coordinates at all. Silence in any of them reads as the
    feature having forgotten to look."""
    from datasets.ome_import.controller import OmeImportController

    p = _plate_scan(tmp_path / "good.ome.tif", 2, 3, 4)
    page = OmeImportController().page
    page._src_field.set_path(str(p))
    page._on_source_changed()
    assert page._suggest_row.isVisibleTo(page)
    assert "Read from the file:" in page._suggest_label.text()
    assert page._suggest_btn.isVisibleTo(page)      # this one has something to apply

    bare = _write_packed(tmp_path / "bare.ome.tif", n_frames=6,
                         channel_names=("DAPI",))
    page2 = OmeImportController().page
    page2._src_field.set_path(str(bare))
    page2._on_source_changed()
    assert page2._suggest_row.isVisibleTo(page2)
    assert "no stage coordinates" in page2._suggest_label.text()


def _stride_page(qapp, tmp_path, *, timepoints=6, delta_s=None):
    """A multi-image OME-TIFF on a page with a 1x2 grid entered."""
    from datasets.ome_import.controller import OmeImportController

    path = tmp_path / "plate.ome.tif"
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        for _pos in range(2):
            arr = np.zeros((timepoints, 2, 6, 6), np.uint16)
            meta = {"axes": "TCYX", "Channel": {"Name": ["DAPI", "GFP"]}}
            if delta_s is not None:
                meta["Plane"] = [{"DeltaT": float(delta_s[t]), "DeltaTUnit": "s"}
                                 for t in range(timepoints) for _c in range(2)]
            tw.write(arr, photometric="minisblack", metadata=meta)
    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page
    page._src_field.set_path(str(path))
    page._on_source_changed()
    page._rows_edit.setText("1")
    page._cols_edit.setText("2")
    page.refresh_readout()
    return ctrl, page


def test_typing_a_stride_into_the_ome_box_reaches_the_params(qapp, tmp_path):
    """Driven through the widget, not through ``RawFields``: a box wired to
    nothing looks identical to one wired correctly until something reads it."""
    ctrl, page = _stride_page(qapp, tmp_path)
    try:
        assert page.params().timepoint_stride == 1, "blank must mean every one"
        page._stride_edit.setText("3")
        assert page.params().timepoint_stride == 3
        page._stride_edit.setText("")
        assert page.params().timepoint_stride == 1
    finally:
        ctrl.shutdown()
        page.deleteLater()


def test_the_ome_readout_says_how_many_timepoints_a_stride_keeps(qapp, tmp_path):
    ctrl, page = _stride_page(qapp, tmp_path, timepoints=6)
    try:
        page._stride_edit.setText("3")
        page.refresh_readout()
        assert "2 of 6 timepoint(s) (t0, t3)" in page._verdict.text(), \
            page._verdict.text()
    finally:
        ctrl.shutdown()
        page.deleteLater()


def test_a_zero_stride_is_refused_with_a_reason_the_ome_page_can_show(
        qapp, tmp_path):
    ctrl, page = _stride_page(qapp, tmp_path)
    try:
        page._stride_edit.setText("0")
        problems = page.raw_fields().problems()
        assert any("Keep every nth timepoint" in p for p in problems), problems
    finally:
        ctrl.shutdown()
        page.deleteLater()


def test_the_ome_page_warns_when_the_timepoints_lost_their_elapsed_times(
        qapp, tmp_path):
    """The file records no DeltaT at all, so the dataset reaches Review with no
    time axis. The page says so before the run, not only in the log after it."""
    ctrl, page = _stride_page(qapp, tmp_path, timepoints=3)
    try:
        assert "named by position" in page._verdict.text(), page._verdict.text()
    finally:
        ctrl.shutdown()
        page.deleteLater()


def test_the_ome_page_says_nothing_extra_when_the_times_are_usable(
        qapp, tmp_path):
    ctrl, page = _stride_page(qapp, tmp_path, timepoints=3,
                              delta_s=[0.0, 4 * 3600.0, 8 * 3600.0])
    try:
        text = page._verdict.text()
        assert "named by position" not in text, text
        assert "3 timepoint(s)" in text, text
    finally:
        ctrl.shutdown()
        page.deleteLater()


def test_the_stride_round_trips_through_a_queued_job(qapp, tmp_path):
    """``collect_spec`` → ``show_job`` is the Job Queue's edit session. Into a
    **second, untouched** controller: wiping the first page with the defaults
    would leave the old value sitting in the box and compare a value that was
    never reset."""
    from datasets.ome_import.controller import OmeImportController

    ctrl, page = _stride_page(qapp, tmp_path, timepoints=6)
    other = OmeImportController(on_open_in_analyze=lambda *_a: None)
    try:
        page._stride_edit.setText("3")
        spec = ctrl.collect_spec()
        assert spec["params"]["timepoint_stride"] == 3

        assert other.collect_spec() != spec        # it really is untouched
        other.show_job(spec)
        assert other.collect_spec() == spec
        assert other.page._stride_edit.text() == "3"
    finally:
        for c in (ctrl, other):
            c.shutdown()
            c.page.deleteLater()


def test_the_timepoints_are_listed_when_a_grid_field_is_refused(qapp, tmp_path):
    """The Convert CZI report, on its sibling: a stack of positions names its own timepoints, and they were listed
    only once the whole plan succeeded — so a grid field the page refuses left the picker empty while the user fixed
    it. Listed from the read now. (A single packed image's timepoints are frames the grid splits, so only a plan can
    count those, and that case is unchanged.)"""
    from datasets.ome_import.controller import OmeImportController

    path = tmp_path / "m.ome.tif"
    with tifffile.TiffWriter(str(path), ome=True) as tw:
        for _ in range(2):
            tw.write(np.zeros((3, 1, 6, 6), np.uint16),
                     metadata={"axes": "TCYX", "Channel": {"Name": ["GFP"]}})
    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page
    page._rows_edit.setText("x")                     # a grid field the page refuses
    page._src_field.set_path(str(path))
    page._on_source_changed()
    assert not page._run_btn.isEnabled()
    assert page._timepoint_pick.source_tokens() == ["t0", "t1", "t2"]


def test_the_readout_and_the_plan_follow_the_selected_wells(qapp, tmp_path):
    """The readout said "4 well(s)" above a run that would write one. The plate offers only wells the grid has, so a well
    it lacks reaches the plan from elsewhere; the plan refuses it, as the CZI and ND2 plans do, and not the started run."""
    import dataclasses

    from datasets.ome_import.controller import OmeImportController
    from datasets.ome_import.ome_import_compute import OmeImportError, plan_conversion
    from pipeline.ome_explode import read_ome_layout

    source = _write_packed(tmp_path / "plate.ome.tif", n_frames=4, channel_names=("DAPI",))
    ctrl = OmeImportController(on_open_in_analyze=lambda *_a: None)
    page = ctrl.page
    page._src_field.set_path(str(source))
    page._on_source_changed()
    page._rows_edit.setText("2")
    page._cols_edit.setText("2")
    page._subset_plate.setSelectedWellIds(["A02"])
    assert "1 of 4 well(s) A01→B01 (from the grid), selected ×" in page._verdict.text()
    layout, params = read_ome_layout(source), page.params()
    assert plan_conversion(layout, params).selected_wells == ["A02"]
    with pytest.raises(OmeImportError, match="The wells to convert include H12, which this source does not hold"):
        plan_conversion(layout, dataclasses.replace(params, well_subset=("A02", "H12")))
    page._subset_plate.setSelectedWellIds([])
    assert "4 well(s) A01→B01 (from the grid) ×" in page._verdict.text()
    assert "selected" not in page._verdict.text() and plan_conversion(layout, page.params()).selected_wells == []
    ctrl.shutdown()
