"""A control sits near what it belongs to, not at the far edge of a wide page (UX review U22).

Sample Map's *Apply quick replicates* was pushed to the right of a 1,280 px page by a stretch before it, about 500 px
from the three fields it reads. Batch Export's Timepoints rows put each label at the row's left and its box at the
row's right edge (``widgets.check_row``), and the list spanned the form, ~750 px. Convert OME-TIFF's short fields sat
at the form's far edge (``tests/test_labelled_field_and_form_grid.py`` holds that one). Each built through its real
builder at a desk's width.
"""

from __future__ import annotations

from PySide6.QtWidgets import QVBoxLayout, QWidget

from ui import theme


def test_apply_quick_replicates_follows_its_fields(shell_ctx, qtbot):
    from review.features.home.sample_map.tab_view import build_sample_map_subtab

    ctx, _window = shell_ctx
    frame = QWidget()
    QVBoxLayout(frame)
    qtbot.addWidget(frame)
    frame.setFixedSize(1280, 900)
    build_sample_map_subtab(ctx, frame)
    frame.show()
    qtbot.waitExposed(frame)
    qtbot.wait(50)
    order = ctx.widgets.get("_rep_quick_iter_order_var")
    apply = ctx.widgets.get("_rep_quick_apply")
    row = order.parentWidget()
    while row is not None and row is not apply.parentWidget():
        row = row.parentWidget()
    assert row is not None, "the button and the fields share a row"
    order_right = order.mapTo(row, order.rect().topRight()).x()
    apply_left = apply.mapTo(row, apply.rect().topLeft()).x()
    gap = apply_left - order_right
    assert 0 < gap <= theme.Spacing.xl, f"Apply starts {gap} px after the Order field"


def test_a_timepoint_s_box_stays_near_its_label_in_batch_export(qtbot):
    from review.features import batch_export
    from tests._minimal_shell import minimal_shell

    ctx, _window = minimal_shell(qtbot)
    panel = batch_export.BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    panel._set_timepoints(["0", "24", "48"])
    panel.resize(1240, 1400)
    panel.show()
    qtbot.waitExposed(panel)
    qtbot.wait(50)
    row = panel._tp_lb.boxes()[0]
    assert row.isVisible()
    assert row.indicatorRect().right() < theme.Metrics.dock_w, \
        f"the box is {row.indicatorRect().right()} px from its label's start"
