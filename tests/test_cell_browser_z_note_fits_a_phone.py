"""The Cell Browser's count label holds the Z note's whole sentence at the widths of a phone and the unfolded Duo.

The label reads ``Showing 2 / 2 cells`` over ``Tiles show the measured image (…)`` (the sentence
``review.domain.z_view.tiles_note`` words). It is a wrapping label, but it sits in the control band's flow, which sized it
at one line: the page-render test measured it 26 px high where its text needed 78 on the Duo's unfolded screens. The test
drives the page's real builder (``build_cell_browser_tab``) and the controller's own ``_update_count`` in the minimal
shell, narrows the host, and asks the label whether its box holds the text it wraps to, in whatever font this runs in.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

Z_BLOCK = {"handling": "max", "planes_total": 11, "plane_indices": list(range(11))}

#: Widths the page is hosted at: an upright phone, the Duo's folded and unfolded screens' pages, a narrow pane.
WIDTHS = (300, 432, 520, 699, 939)


@pytest.fixture
def tab(qtbot, mini_dataset):
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from review.features.image_browser.cell_browser.tab_view import build_cell_browser_tab
    from tests._minimal_shell import load_dataset, minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    load_dataset(ctx, mini_dataset)
    frame = QWidget()
    QHBoxLayout(frame)
    window.setCentralWidget(frame)
    build_cell_browser_tab(ctx, frame)
    ctx.state.dataset.pipeline_info = {**(ctx.state.dataset.pipeline_info or {}), "z": Z_BLOCK}
    return ctx, frame, window


@pytest.mark.parametrize("width", WIDTHS)
def test_the_z_note_is_held_whole_at_a_narrow_width(tab, qtbot, width):
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtCore import Qt

    from review.domain.z_view import tiles_note
    from widgets.control_band import band_of
    from review.features.image_browser.cell_browser import controller

    ctx, _frame, window = tab
    window.resize(width, 700)
    window.show()
    label = ctx.widgets.get("_cell_browser_count_label")
    band_of(label).setForm(True, label_width=110, row_height=40, gap=8)      # the phone's Controls sheet
    controller._update_count(ctx)
    note = tiles_note(Z_BLOCK)
    assert note and note in label.text()
    qtbot.waitUntil(lambda: label.isVisible(), timeout=2000)
    qtbot.wait(50)
    fm = QFontMetrics(label.font())
    needed = fm.boundingRect(0, 0, max(label.width(), 1), 100000, Qt.TextWordWrap, label.text()).height()
    assert label.height() >= needed, (
        f"wrapped text needs {needed}px, has {label.height()}px at a page {width}px wide (label {label.width()}px)")
