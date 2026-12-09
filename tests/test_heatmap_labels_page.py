"""The Heat Map's row and column names are a page you can see.

Double-clicking a tick label renames it; so does **Display › Labels**, which is
the route a user can find by looking and the only one in phone layout. Both end
in ``labels_view.rename_label``. These tests go through the real Heat Map page
(``tests/_minimal_shell.build_page``): they press the row, type into a field of
the page, and assert what reached the layout model.

The page is the inspector's own (``inspector_panels.make_spec_panel``), built
when the row is pressed from text specs generated from the grid
(``labels_view.label_specs``), so its fields are found by their ``specId``.
"""

from __future__ import annotations

from tests._summary_text import as_read

from PySide6.QtWidgets import QLineEdit

from review.core import inspector_panels
from review.core import inspector_service as svc
from review.features.heatmap import labels_view as LBL
from review.features.heatmap.layout_view import _ensure_sidebar_layout
from tests import _panels
from tests._minimal_shell import build_page


def _page(qtbot, mini_dataset):
    ctx, _window, _frame, _bands = build_page(qtbot, "Heat Map", mini_dataset)
    layout = _ensure_sidebar_layout(ctx)
    layout.resize(2, 3)
    return ctx, layout


def _fields(ctx) -> dict[str, QLineEdit]:
    """The open Labels page's fields by spec id."""
    page = _panels.content(ctx.widgets.get("_heatmap_labels_button"))
    return {e.property("specId"): e for e in page.findChildren(QLineEdit) if e.property("specId")}


def _field(ctx, kind: str, idx: int) -> QLineEdit:
    found = _fields(ctx).get(f"hm_label_{kind}_{idx}")
    assert found is not None, f"the Labels page has no field for {kind} {idx}"
    return found


def test_the_display_tab_has_a_labels_row_that_opens_a_field_per_row_and_column(qtbot, mini_dataset):
    ctx, _layout = _page(qtbot, mini_dataset)
    button = ctx.widgets.get("_heatmap_labels_button")
    assert button.text() == "Labels ›"
    button.click()
    assert svc.is_showing(ctx, _panels.content(button))
    assert svc.inspector(ctx).currentTab() == "appearance"
    fields = _fields(ctx)
    assert sorted(fields) == ["hm_label_col_0", "hm_label_col_1", "hm_label_col_2",
                              "hm_label_row_0", "hm_label_row_1"]
    # Each field reads its tick's number underneath, and is empty while the tick carries its own label.
    assert [fields[f"hm_label_col_{i}"].placeholderText() for i in range(3)] == ["1", "2", "3"]
    assert [fields[f"hm_label_row_{i}"].placeholderText() for i in range(2)] == ["1", "2"]
    assert all(f.text() == "" for f in fields.values())


def test_typing_a_name_renames_that_tick_and_marks_it_the_user_s(qtbot, mini_dataset):
    ctx, layout = _page(qtbot, mini_dataset)
    button = ctx.widgets.get("_heatmap_labels_button")
    button.click()
    edit = _field(ctx, "col", 1)
    edit.setText("  10 µM ")
    edit.editingFinished.emit()
    assert layout.col_labels == ["1", "10 µM", "3"]
    assert layout.col_labels_typed == [1]
    assert layout.row_labels in (None, [], ["1", "2"]) and not layout.row_labels_typed
    assert as_read(button) == "Labels: 1 named ›"

    edit = _field(ctx, "row", 1)
    edit.setText("HeLa")
    edit.editingFinished.emit()
    assert layout.row_labels == ["1", "HeLa"] and layout.row_labels_typed == [1]


def test_emptying_a_field_puts_the_grid_s_own_label_back(qtbot, mini_dataset):
    ctx, layout = _page(qtbot, mini_dataset)
    LBL.rename_label(ctx, "row", 0, "Control")
    button = ctx.widgets.get("_heatmap_labels_button")
    button.click()
    edit = _field(ctx, "row", 0)
    assert edit.text() == "Control"
    edit.setText("")
    edit.editingFinished.emit()
    assert layout.row_labels == ["1", "2"]
    assert layout.row_labels_typed == []


def test_leaving_a_field_untouched_writes_nothing(qtbot, mini_dataset):
    ctx, layout = _page(qtbot, mini_dataset)
    button = ctx.widgets.get("_heatmap_labels_button")
    button.click()
    _field(ctx, "col", 0).editingFinished.emit()
    assert not layout.col_labels_typed and not layout.col_labels


def test_the_double_click_and_the_page_rename_through_the_same_function(qtbot, mini_dataset, monkeypatch):
    """The gesture is a shortcut to the page: what the dialog returns goes to
    ``rename_label``, with the tick the click landed on."""
    import types

    from PySide6.QtWidgets import QInputDialog

    from review.features.heatmap import tab_view as TV

    ctx, layout = _page(qtbot, mini_dataset)
    box = types.SimpleNamespace(contains=lambda x, y: True)
    tick = types.SimpleNamespace(get_window_extent=lambda renderer=None: box)
    ax = types.SimpleNamespace(get_xticklabels=lambda: [], get_yticklabels=lambda: [tick, tick])
    canvas = types.SimpleNamespace(get_renderer=lambda: None)
    real = ctx.widgets.get_or_none
    monkeypatch.setattr(type(ctx.widgets), "get_or_none",
                        lambda self, key: {"_heatmap_ax": ax, "_heatmap_canvas": canvas}.get(key)
                        or real(key))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("Row A", True)))
    TV._on_label_double_click(ctx, types.SimpleNamespace(dblclick=True, x=1, y=1))
    assert layout.row_labels == ["Row A", "2"] and layout.row_labels_typed == [0]


def test_the_labels_page_is_the_inspector_s_own_and_renames_through_its_specs(qtbot, mini_dataset):
    """Pressing the real row builds the page for the inspector, which owns it and deletes it when it leaves. Typing a
    name in a row's field and finishing the edit renames that tick in the layout; emptying the field puts its number
    back; a rename made the way a double click makes it (``rename_label``) shows in the open page, without erasing a
    field the user is still typing in.

    The edit that breaks it: building the row in ``labels_view.build_labels_row`` with
    ``inspector_panels.make_popover_button`` (a page lent and given back) in place of ``make_spec_panel``. The page is
    then lent to the inspector, holds no spec field, and outlives its leaving."""
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtTest import QTest

    ctx, layout = _page(qtbot, mini_dataset)
    button = ctx.widgets.get("_heatmap_labels_button")
    assert inspector_panels.press(button), "the Labels row did not open its page"
    insp = svc.inspector(ctx)
    page = insp.currentWidget()
    assert page is _panels.content(button)
    assert inspector_panels.panel_of(button).build is not None, "the Labels page is lent to the inspector, not built for it"

    edit = _field(ctx, "row", 0)
    QTest.keyClicks(edit, "HeLa")
    assert edit.isModified()
    LBL.rename_label(ctx, "col", 2, "DMSO")                 # what the double click on column 3's tick ends in
    assert _field(ctx, "col", 2).text() == "DMSO", "a double-click rename is not shown in the open page"
    assert edit.text() == "HeLa", "the refresh erased a field being typed in"
    edit.editingFinished.emit()
    assert layout.row_labels == ["HeLa", "2"] and layout.row_labels_typed == [0]
    assert layout.col_labels == ["1", "2", "DMSO"] and layout.col_labels_typed == [2]
    assert as_read(button) == "Labels: 2 named ›"

    edit.setText("")
    edit.editingFinished.emit()
    assert layout.row_labels == ["1", "2"] and layout.row_labels_typed == []
    assert edit.text() == "" and edit.placeholderText() == "1"

    svc.pop(ctx)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(page), "the Labels page outlived its leaving"


def test_a_grid_resized_while_the_page_is_open_has_the_page_built_again_where_it_stands(qtbot, mini_dataset):
    """The fields are made from the grid when the page is built, so a resize while it is open builds it again: a
    field per row of the new grid, each once on the binder, and a page pushed over it stays on top (popping it and
    pressing the row would close that page)."""
    from PySide6.QtWidgets import QLabel

    ctx, layout = _page(qtbot, mini_dataset)
    button = ctx.widgets.get("_heatmap_labels_button")
    assert inspector_panels.press(button)
    insp = svc.inspector(ctx)
    page = insp.currentWidget()
    over = QLabel("a page over it")
    assert svc.push(ctx, "heatmap/over", "over", over, tab="appearance")

    binder = ctx.widgets.get("_heatmap_binder")
    binder.write("heatmap.grid_rows", 4)
    assert layout.rows == 4
    assert insp.currentWidget() is over, "the page on top was closed"
    assert sorted(k for k in _fields(ctx) if k.startswith("hm_label_row_")) == [f"hm_label_row_{i}" for i in range(4)]
    ids = [b.spec.id for b in binder.controls()]
    assert all(ids.count(f"hm_label_row_{i}") == 1 for i in range(4)), "a deleted field is still on the binder"
    svc.pop(ctx)
    assert insp.currentWidget() is page
