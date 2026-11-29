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
