"""Batch Export's page-level commands are specs (``review/features/batch_export/controls.py``), built through the real
panel in the minimal shell, in a mode of each kind: Add group adds one, Clear all is greyed — saying why — while there
is none, and Sync from app pulls the replicate sets.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def _button(panel, text):
    from PySide6.QtWidgets import QAbstractButton

    return next(b for b in panel.findChildren(QAbstractButton) if b.text() == text)


@pytest.mark.parametrize("name", ["BatchExportPanel", "BarBatchExportPanel"])
def test_add_group_clear_all_and_sync_from_app_are_bound_to_the_panel(qtbot, name):
    from review.features import batch_export
    from review.features.batch_export.controls import NO_GROUPS
    from tests._minimal_shell import minimal_shell

    ctx, _window = minimal_shell(qtbot)
    panel = getattr(batch_export, name)(ctx, None, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    clear = _button(panel, "Clear all")
    assert not panel._groups
    assert not clear.isEnabled() and clear.toolTip().endswith(NO_GROUPS)
    _button(panel, "Add group").click()
    assert len(panel._groups) == 1 and clear.isEnabled()
    assert _button(panel, "Sync from app").property("variant") == "quiet"
    assert _button(panel, "Export").property("variant") == "primary"


def _panel(qtbot, name="BatchExportPanel"):
    from review.features import batch_export
    from tests._minimal_shell import minimal_shell

    ctx, _window = minimal_shell(qtbot)
    panel = getattr(batch_export, name)(ctx, None, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    return panel


@pytest.mark.parametrize("name", ["BatchExportPanel", "BarBatchExportPanel"])
def test_the_output_form_writes_the_state_the_runner_reads(qtbot, name):
    from review.features.batch_export.state import FORMAT_HINTS

    panel = _panel(qtbot, name)
    out = panel._out
    fmt = panel._fmt_cb
    fmt.setCurrentText("svg")
    assert out.fmt == "svg" and panel._fmt_hint.text() == FORMAT_HINTS["svg"]
    edit = panel._out_dir_edit
    edit.setText("/tmp/somewhere")
    edit.editingFinished.emit()
    assert out.out_dir == "/tmp/somewhere" and panel._resolve_out_dir is not None
    panel._cell_rows_cb.setChecked(True)
    assert out.cell_rows is True and "cells" in panel._ticked_destinations()
    panel._to_files_cb.setChecked(False)
    assert out.to_files is False and "files" not in panel._ticked_destinations()


def test_a_state_set_elsewhere_reaches_the_form_and_greys_what_it_makes_unnecessary(qtbot):
    from review.features.batch_export.controls import NO_FILES_FOR_FORMAT, NO_FILES_FOR_CELLS

    panel = _panel(qtbot)
    panel._out.to_files = False
    panel._cmd_binder.refresh()
    assert not panel._to_files_cb.isChecked()
    assert not panel._fmt_cb.isEnabled() and panel._fmt_cb.toolTip().endswith(NO_FILES_FOR_FORMAT)
    assert not panel._cell_rows_cb.isEnabled() and panel._cell_rows_cb.toolTip().endswith(NO_FILES_FOR_CELLS)


def test_the_destination_boxes_are_locked_for_a_run_and_say_so(qtbot):
    from review.features.batch_export.controls import RUNNING

    panel = _panel(qtbot)
    panel._set_destination_row_enabled(False)
    assert not panel._to_files_cb.isEnabled() and panel._to_files_cb.toolTip().endswith(RUNNING)
    assert panel._fmt_cb.isEnabled(), "the format is not part of the lock"
    panel._set_destination_row_enabled(True)
    assert panel._to_files_cb.isEnabled()
