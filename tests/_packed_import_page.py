"""What the Convert CZI and Convert ND2 pages share, tested once for both.

The two converters are separate copies of one design (``datasets/czi_import/`` and ``datasets/nd2_import/``), so
each copy needs its own run of every test — deleting one file's copy of a test would leave that converter
unguarded. The tests here are imported by ``tests/test_czi_import_page.py`` and ``tests/test_nd2_import_page.py``,
and pytest collects them in each, against that file's ``importer`` fixture:

``importer.controller_cls``
    The converter's controller class, which builds its real page.
``importer.named(tmp_path, wells=…, channels=…)`` / ``importer.bare(tmp_path, positions=…)``
    A source file whose positions name their wells, and one whose positions are unnamed (the grid fallback's
    reason to exist), written with real bytes by that file's fixture module.
``importer.title`` / ``importer.kind``
    The page's heading and the job kind it queues.

Every case goes through the **real** controller, which builds the real page — a page whose builder raises is a tab
that renders blank and a lane that stays green (CLAUDE.md §7.8 rule 3) — and drives the controls rather than
calling their slots (§7.6).
"""

from __future__ import annotations

import time

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture
def controller(qapp, importer):
    """The real controller, torn down after each test."""
    ctrl = importer.controller_cls(on_open_in_analyze=lambda *_a: None,
                                   on_add_to_queue=lambda *_a: None)
    try:
        yield ctrl
    finally:
        ctrl.shutdown()
        ctrl.page.deleteLater()


def _settle(page, timeout_s: float = 20.0):
    """Spin the event loop until the page's background source scan has landed.

    The page reads its source off the UI thread — a large file on a network share is not a free read, and freezing
    the window for it is the thing that design exists to prevent — so a test that sets a source and reads the
    verdict in the next statement is reading the "Reading…" state. Waiting on the page's own predicate rather than
    on a duration is what keeps that from being either a flake or a fixed delay in every one of these.
    """
    deadline = time.monotonic() + timeout_s
    while page.is_scanning() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.002)
    QApplication.processEvents()
    assert not page.is_scanning(), "the source scan never finished"
    return page


def _all_scans_delivered(page, timeout_s: float = 20.0):
    """Spin until every scan the page ever started has called back.

    Stronger than :func:`_settle`, which only waits for the page to stop considering itself busy — and a *stale*
    scan landing later is exactly the thing that is not covered by that. Without this, the stale-scan test asserted
    before the slow scan had returned at all and passed against a page with no staleness check whatsoever.
    """
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if set(page._scan_bridges) <= page._scan_delivered:
            break
        time.sleep(0.002)
    QApplication.processEvents()
    assert set(page._scan_bridges) <= page._scan_delivered, (
        "a scan never called back")
    return page


def _set_source(page, path, tmp_path):
    page.set_source_path(str(path))
    page.set_destination_path(str(tmp_path / "dest"))
    _settle(page)


def _browse(page, path):
    """What the Browse button does — ``set_path`` plus the changed signal.

    ``set_source_path`` deliberately does not fire it, because that is the Job
    Queue's repopulate path and a spec carries its own destination.
    """
    page._src_field.set_path(str(path))
    page._on_source_changed()
    _settle(page)


def test_the_real_page_builds_and_carries_its_controls(controller, importer):
    """The builder is what the app calls; a stubbed seam underneath it would
    never notice a missing argument or a renamed helper in this function."""
    page = controller.page
    labels = [w.text() for w in page.findChildren(type(page._readout))]

    assert importer.title in labels
    assert page.well_source() == "file"
    assert page._grid_host.isVisibleTo(page) is False


def test_choosing_the_grid_through_the_combo_reveals_the_grid_fields(controller):
    """Driven through ``setCurrentIndex``, so the ``currentIndexChanged``
    connection is part of what is asserted. Calling ``_on_well_source_changed``
    directly would pass against a combo wired to nothing at all."""
    page = controller.page
    index = page._well_source_cb.findData("grid")
    assert index >= 0

    page._well_source_cb.setCurrentIndex(index)

    assert page.well_source() == "grid"
    assert page._grid_host.isVisibleTo(page) is True
    assert page.params().well_source == "grid"


def test_an_unnamed_plate_on_the_file_source_refuses_and_says_where_to_go(
        controller, importer, tmp_path):
    page = controller.page
    _set_source(page, importer.bare(tmp_path), tmp_path)

    assert "Switch the well source to the plate grid" in page._verdict.text()
    assert not page._run_btn.isEnabled()
    assert not page._queue_btn.isEnabled()


def test_the_grid_fields_turn_an_unnamed_plate_into_a_runnable_plan(
        controller, importer, tmp_path):
    page = controller.page
    _set_source(page, importer.bare(tmp_path, positions=4), tmp_path)
    page._well_source_cb.setCurrentIndex(page._well_source_cb.findData("grid"))
    page._rows_edit.setText("2")
    page._cols_edit.setText("2")
    _settle(page)

    assert "A01→B01" in page._verdict.text()   # 2×2 serpentine ends at B01
    assert "from the plate grid" in page._verdict.text()
    assert page._run_btn.isEnabled()


def test_a_grid_that_does_not_divide_the_file_blocks_the_run(controller, importer,
                                                             tmp_path):
    page = controller.page
    _set_source(page, importer.bare(tmp_path, positions=5), tmp_path)
    page._well_source_cb.setCurrentIndex(page._well_source_cb.findData("grid"))
    page._rows_edit.setText("2")
    page._cols_edit.setText("2")
    _settle(page)

    assert "not divisible by the well grid" in page._verdict.text()
    assert not page._run_btn.isEnabled()


def test_the_plate_shows_the_mapping_before_the_run(controller, importer, tmp_path):
    """The page's whole answer to "did it read my wells right?". Asserted as
    the wells themselves, not as a count: a plate showing *two* wells that are
    the wrong two would satisfy any count."""
    page = controller.page
    _set_source(page, importer.named(tmp_path, wells=("H11", "B05")), tmp_path)

    assert sorted(page._dashboard._fraction) == ["B05", "H11"]


def test_channel_roles_are_seeded_from_the_names_and_handed_to_analyze(
        controller, importer, tmp_path):
    page = controller.page
    _set_source(page, importer.named(tmp_path, channels=("DAPI", "GFP")), tmp_path)

    assert [name for name, _cb in page._channel_rows] == ["DAPI", "GFP"]
    # DAPI seeds as the nuclear channel, which takes it *out* of
    # ``fluor_tokens`` (``util.channel_roles.channel_tokens_from_roles``: the
    # nuclear channel leaves, a phase one stays). A phase-less plate carries no
    # phase token at all. Asserted as the exact dict Analyze receives rather
    # than as "a dict was produced", which an empty one also satisfies.
    assert page.channel_tokens_dict() == {"nuclear_token": "DAPI",
                                          "fluor_tokens": ["GFP"]}


def test_changing_a_role_changes_what_analyze_is_handed(controller, importer, tmp_path):
    page = controller.page
    _set_source(page, importer.named(tmp_path, channels=("DAPI", "GFP")), tmp_path)
    _name, combo = page._channel_rows[1]

    combo.setCurrentIndex(combo.findData("phase"))

    assert page.channel_tokens_dict()["phase_token"] == "GFP"


def test_queueing_sends_this_tool_s_own_kind(qapp, importer, tmp_path):
    sent: list[tuple[str, dict]] = []
    ctrl = importer.controller_cls(on_add_to_queue=lambda kind, spec:
                                   sent.append((kind, spec)))
    try:
        ctrl.page.queueRequested.emit()
        assert [kind for kind, _spec in sent] == [importer.kind]
    finally:
        ctrl.shutdown()
        ctrl.page.deleteLater()


def test_a_launch_with_no_destination_still_reports_the_job_as_finished(
        controller, importer, tmp_path):
    """The queue is waiting on ``jobFinished`` and nothing else will send one;
    without it the whole queue stops behind this job for the session."""
    finished: list[tuple[bool, str, str]] = []
    controller.jobFinished.connect(lambda *args: finished.append(args))
    controller.page.set_source_path(str(importer.named(tmp_path)))

    controller._on_run()

    assert finished == [(False, "No destination folder selected.", "")]
    assert controller.page._dashboard.outcome() == "failed"
