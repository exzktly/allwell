"""The Nanowells Data, Display, Conditions and Layers pages laid out as the design's inspector rows, on a phone's sheet.

Reported (``_Docs/Markdowns/PHONE_SHEET_TRACKER.md`` P7, P8, P12, P16, P17): the Data and Display pages stacked each
caption above a half-width control; *SUBSET* stood over a caption *Subset*; the *Rim focus* percentage and the
*Smoothing* window were bare number boxes on lines of their own; Array's *Image* and Extremes' *Largest & smallest*
were shown with no caption; the Conditions page wrapped a sentence round its combo; Layers' presets were boxed
buttons with a loose line under each. The design's row is the caption on the left and the control on the right, on
one line, never wider than the row.

Geometry only, so the UI lane (local, never CI): what each row does is
``test_nanowell_conditions_and_layers_rows.py``. Built through the page's real builder in a minimal shell
(``tests._minimal_shell.build_page``), its inspector in a host of a 432 px phone sheet's size, the pages opened by
pressing their real rows (``review.core.inspector_panels.press``).
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton, QAbstractSpinBox, QApplication, QComboBox, QLabel, QLineEdit, QWidget,
)

from review.core import inspector_panels  # noqa: E402
from review.core import inspector_service as svc  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from tests.test_nanowell_page import _loaded, _write_nanowell_dataset  # noqa: E402
from tests.test_nanowell_subset_fits_a_phone import UPRIGHT, _Sheet  # noqa: E402


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch):
    from core import phone_layout
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Nanowells", _write_nanowell_dataset(tmp_path), size=(1500, 900))
    ctx.state.selection.selected_wells = {"A01", "B01"}
    _loaded(qtbot, ctx)
    sheet = _Sheet(qtbot, ctx, UPRIGHT)
    # The application's style sheet, as the app has it: it hides a captioned menu button's own arrow, sizes a list
    # row's text and styles every control measured here.
    from ui import theme
    ctx.window.setStyleSheet(theme.qss())
    sheet.holder.setStyleSheet(theme.qss())
    svc.set_phone_host(ctx, sheet)
    monkeypatch.setattr(phone_layout, "is_on", lambda: True)
    return ctx


def _settle(qtbot):
    QApplication.processEvents()
    qtbot.wait(30)


def _open(ctx, qtbot, tab: str, key: str) -> QWidget:
    assert svc.open_tab(ctx, tab)
    _settle(qtbot)
    panel = ctx.widgets.get(key)
    assert panel.isVisible()
    return panel


def _box(widget: QWidget, host: QWidget):
    top_left = widget.mapTo(host, widget.rect().topLeft())
    return top_left.x(), top_left.y(), top_left.x() + widget.width(), top_left.y() + widget.height()


def _on_one_line(left: QWidget, right: QWidget, host: QWidget) -> bool:
    """*left* ends before *right* starts, and the two overlap down the row."""
    lx0, ly0, lx1, ly1 = _box(left, host)
    rx0, ry0, rx1, ry1 = _box(right, host)
    return lx1 <= rx0 and min(ly1, ry1) - max(ly0, ry0) > 0


def _captions(panel: QWidget) -> list[QLabel]:
    """Every row caption on *panel*: a shown label that names a control (its buddy)."""
    return [label for label in panel.findChildren(QLabel) if label.isVisibleTo(panel) and label.buddy() is not None]


def _caption_of(panel: QWidget, text: str) -> QLabel:
    found = [label for label in _captions(panel) if label.text() == text]
    assert len(found) == 1, (text, [label.text() for label in _captions(panel)])
    return found[0]


def _rows_hold(panel: QWidget) -> None:
    """Every caption is left of its control on one line, whole, and every control within the panel's width."""
    for label in _captions(panel):
        control = label.buddy()
        assert _on_one_line(label, control, panel), f"{label.text()!r} is not beside its control"
        assert not getattr(label, "is_elided", lambda: False)(), f"{label.text()!r} is cut short at {label.width()} px"
        assert _box(control, panel)[2] <= panel.width(), f"{label.text()!r}'s control runs past the page"


def _no_bare_number(panel: QWidget) -> None:
    """No number box stands on a line of its own: something of its row sits to its left on its line."""
    for spin in panel.findChildren(QAbstractSpinBox):
        if not spin.isVisibleTo(panel):
            continue
        row = spin.parentWidget()
        while row is not None and row.objectName() != "InspectorRow":
            row = row.parentWidget()
        assert row is not None, "a number box outside any row"
        # By type, never ``findChildren(QWidget)``, which wraps each combo's popup container (CLAUDE.md §7.10 #6).
        found = [w for kind in (QLabel, QAbstractButton, QComboBox, QAbstractSpinBox, QLineEdit)
                 for w in row.findChildren(kind)]
        beside = [w for w in found
                  if w is not spin and w.isVisibleTo(panel) and not w.isAncestorOf(spin)
                  and not spin.isAncestorOf(w) and w.parentWidget() in (row, spin.parentWidget())
                  and _on_one_line(w, spin, panel)]
        assert beside, f"{spin.accessibleName()!r} is a bare number on a line of its own"


def test_the_data_page_is_rows_with_the_rim_and_smoothing_numbers_on_their_settings_rows(page, qtbot):
    """Breaks if: ``PageSection`` stacks a caption above its control again (``add_scope`` as a label over the
    widget), the rim's two specs leave their ``rim`` group (the percentage alone on a line), or the Subset's list is
    captioned *Subset* again under its eyebrow."""
    nwc.set_view(page, "distribution")
    panel = _open(page, qtbot, "data", "_nw_data_panel")
    _rows_hold(panel)
    _no_bare_number(panel)
    rim, pct = page.widgets.get("_nw_rim_focus_box"), page.widgets.get("_nw_rim_focus_spin")
    assert _on_one_line(rim, pct, panel), "the Rim focus percentage is not beside its switch"
    assert type(rim).__name__ == "ToggleSwitch" and rim.isTrailing()
    kind, window = page.widgets.get("_nw_moving_kind_cb"), page.widgets.get("_nw_moving_spin")
    assert _on_one_line(kind, window, panel), "the Smoothing window is not beside its kind"
    # One name for the Subset: its eyebrow. Baseline holds two settings, so its row keeps its caption.
    subset = [label.text() for label in panel.findChildren(QLabel)
              if label.isVisibleTo(panel) and label.text().casefold() == "subset"]
    assert subset == ["SUBSET"], subset
    assert _on_one_line(_caption_of(panel, "Baseline"), page.widgets.get("_nw_baseline_cb"), panel)
    assert _on_one_line(_caption_of(panel, "Average over"), page.widgets.get("_nw_baseline_moving_spin"), panel)


@pytest.mark.parametrize("view, name, caption", [
    ("array", "_nw_image_cb", "Image"),
    ("extremes", "_nw_extremes_spin", "Largest & smallest"),
])
def test_array_image_and_extremes_count_are_captioned_on_their_rows(page, qtbot, view, name, caption):
    """Breaks if: the section's row stops setting its caption's buddy to the controls it names (the flow of
    Extremes' five controls then has no caption the checks can find), or ``ElidedLabel`` measures "&" as a mnemonic
    again (the caption asks for less than it draws and is always cut short)."""
    from tests import _layout_checks as lc

    nwc.set_view(page, view)
    panel = _open(page, qtbot, "appearance", "_nw_display_panel")
    _rows_hold(panel)
    _no_bare_number(panel)
    label = _caption_of(panel, caption)
    assert _on_one_line(label, page.widgets.get(name), panel)
    findings = [f for f in lc.spec_labels_clipped(panel, page.widgets.get("_nw_binder")) if repr(caption) in f.detail]
    assert not findings, findings


def test_the_conditions_page_is_rows_with_reset_and_apply_at_its_foot(page, qtbot):
    """Breaks if: the Match combo goes back into its sentence (no *Match* caption), the ⋯ menu leaves the Saved row,
    or Reset and Apply go back beside Add condition."""
    from tests import _layout_checks as lc

    assert inspector_panels.press(page.widgets.get("_nw_subset_edit_btn"))
    editor = page.widgets.get("_nw_subset_editor")
    editor.add_btn.click()
    _settle(qtbot)
    assert editor.width() <= UPRIGHT[0]
    _rows_hold(editor)
    for text, control in (("Match", editor.match_cb), ("Saved", editor.saved_cb), ("Name", editor.name_edit)):
        assert _on_one_line(_caption_of(editor, text), control, editor), text
    assert _on_one_line(editor.saved_cb, editor.names_btn, editor), "the ⋯ menu is not on the Saved line"
    assert not lc.draws_two_carets(editor.names_btn), "the ⋯ menu draws two arrows"
    # Add condition is a row of its own, Clear at its right; Reset and Apply at the foot, Apply at the right.
    assert _on_one_line(editor.add_btn, editor.clear_btn, editor)
    assert editor.add_btn.width() > editor.width() // 2
    assert _box(editor.clear_btn, editor)[2] <= editor.width()
    foot = min(_box(editor.reset_btn, editor)[1], _box(editor.apply_btn, editor)[1])
    assert foot > _box(editor.status, editor)[3] > _box(editor.add_btn, editor)[3]
    assert _on_one_line(editor.reset_btn, editor.apply_btn, editor)
    assert _box(editor.apply_btn, editor)[2] >= editor.width() - editor.apply_btn.width() // 2


def test_the_layers_page_lists_its_layers_and_presets_as_rows(page, qtbot):
    """Breaks if: a preset is a boxed button again (one line tall, its description a loose label under it), or a
    layer's box is drawn at the left of its label."""
    from widgets.check_row import CheckRow
    from widgets.list_row import two_line_painter_of

    nwc.set_view(page, "array")
    button = page.widgets.get("_nw_layers_btn")
    assert inspector_panels.press(button)
    _settle(qtbot)
    content = inspector_panels.panel_of(button).content
    assert content.width() <= UPRIGHT[0]
    row = page.widgets.get("_nw_layer_addresses")
    assert isinstance(row, CheckRow)
    box = row.indicatorRect()
    assert box.right() >= row.width() - box.width() - 2, "the layer's box is not at the row's right"
    presets = [page.widgets.get(f"_nw_preset_{key}") for key in ("map", "qc", "full")]
    for preset in presets:
        painter = two_line_painter_of(preset)
        assert painter is not None and painter.detail, preset.text()
        assert preset.height() >= painter.height_for(preset), f"{preset.text()!r} is shorter than its two lines"
        assert preset.width() >= content.width() - 2, f"{preset.text()!r} does not take its row's width"
    # Each description is its row's second line: a help-text label inside the preset's own row, under the name,
    # never a label of the page's beside or between the rows.
    for preset in presets:
        detail = two_line_painter_of(preset).label
        assert detail is not None and detail.parentWidget() is preset, f"{preset.text()!r}'s description is not in its row"
        assert detail.property("textRole") == "help", "the description is not in the help-text role"
        assert detail.isVisibleTo(content) and detail.y() > 0, f"{preset.text()!r}'s description is not under its name"
    loose = [label.text() for label in content.findChildren(QLabel) if label.isVisibleTo(content)
             and label.parentWidget() not in presets
             and label.text().startswith(("Lattice places", "Montage, tiles", "Raw tiles"))]
    assert not loose, loose
    tops = [_box(p, content)[1] for p in presets]
    assert tops == sorted(tops)
