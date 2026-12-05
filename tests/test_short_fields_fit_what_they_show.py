"""A converter's short fields are wide enough for what they show at every text size (#1385 review row F10).

The three converters fixed their short fields at 48 pixels, which holds "auto" at the desk's text size and not at a
larger one: at a UI scale of 1.25 the field had 26 pixels of room for 33 and read "a…". ``widgets.field_fit``
widens a field to what its placeholder and text need, never narrower than the width asked for.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def _room(edit) -> tuple[int, int]:
    from PySide6.QtWidgets import QStyle, QStyleOptionFrame

    opt = QStyleOptionFrame()
    edit.initStyleOption(opt)
    contents = edit.style().subElementRect(QStyle.SE_LineEditContents, opt, edit)
    return contents.width(), edit.fontMetrics().horizontalAdvance(edit.placeholderText())


@pytest.mark.parametrize("page", ["datasets.ome_import.view:OmeImportPage", "datasets.nd2_import.view:Nd2ImportPage",
                                  "datasets.czi_import.view:CziImportPage"])
@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5])
def test_the_workers_field_shows_auto_whole(qapp, page, scale):
    import importlib

    from ui import theme

    module, name = page.split(":")
    before = qapp.styleSheet()
    theme.apply_ui_scale(scale)
    theme.apply_app_stylesheet(qapp, theme.qss())
    try:
        view = getattr(importlib.import_module(module), name)()
        edit = view._workers_edit
        assert edit.placeholderText() == "auto"
        view.show()
        qapp.processEvents()
        room, need = _room(edit)
        assert room >= need, f"at scale {scale} the field has {room} px for 'auto', which needs {need}"
        view.close()
    finally:
        theme.apply_ui_scale(1.0)
        qapp.setStyleSheet(before)
