"""The Nanowells Conditions and Layers pages as the design's rows, and that every row still does what its control did.

The user's decisions for the phone sheet: the Conditions page reads as
rows — *Match* with a pop-up of *All conditions* / *Any condition* in place of the sentence "Use the nanowells that
meet … of these conditions", the Saved row with a ⋯ menu holding Save, Rename and Delete, *Add condition* as a row,
Reset and Apply at the foot with Apply the primary — and the Layers page lists its layers as check rows under All /
None and its *Show as* presets as two-line rows pressed as a whole.

Built through the page's real builder (``tests._minimal_shell.build_page``) and opened by pressing the real rows
(``review.core.inspector_panels.press``). Each test asserts what reached the state: the value the old combo wrote,
the subset saved, the layers a preset set. Their geometry is ``test_nanowell_pages_are_inspector_rows.py`` (UI lane).
"""

from __future__ import annotations

from dataclasses import replace

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from review.core import inspector_panels  # noqa: E402
from review.features.nanowell import _subset_controls as sc  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell import subset_compute as ss  # noqa: E402
from tests.test_nanowell_page import _loaded, _write_nanowell_dataset  # noqa: E402


@pytest.fixture
def page(qtbot, tmp_path):
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Nanowells", _write_nanowell_dataset(tmp_path), size=(1500, 900))
    ctx.state.selection.selected_wells = {"A01", "B01"}
    _loaded(qtbot, ctx)
    return ctx


def _conditions(ctx):
    """The Conditions page, opened by pressing its row on the Data page."""
    assert inspector_panels.press(ctx.widgets.get("_nw_subset_edit_btn")), "the Conditions page did not open"
    QApplication.processEvents()
    return ctx.widgets.get("_nw_subset_editor")


def _layers(ctx):
    """The Layers page, opened by pressing its row on the Display page (on the Array view, where it is offered)."""
    nwc.set_view(ctx, "array")
    button = ctx.widgets.get("_nw_layers_btn")
    assert inspector_panels.press(button), "the Layers page did not open"
    QApplication.processEvents()
    return inspector_panels.panel_of(button).content


# ── Conditions ───────────────────────────────────────────────────────────

def test_match_is_a_row_offering_all_or_any_condition_and_writes_the_values_the_old_combo_did(page):
    """Breaks if: ``MATCH_OPTIONS`` carries its labels as its data (``Option("any", "any")`` → ``Option("Any
    condition", ...)``), or the editor puts the sentence back round the combo."""
    st = page.state.feature_slice("nanowell")
    editor = _conditions(page)
    combo = editor.match_cb
    assert [(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())] == [
        ("all", "All conditions"), ("any", "Any condition")]
    texts = [label.text() for label in editor.findChildren(QLabel) if label.isVisibleTo(editor)]
    assert "Match" in texts
    assert not any("nanowells that meet" in t or "of these conditions" in t for t in texts), texts
    editor.add_btn.click()
    editor.add_btn.click()
    combo.setCurrentIndex(combo.findData("any"))
    assert editor.draft.match == "any"
    editor.apply_btn.click()
    assert st.subset.match == "any" and len(st.subset.conditions) == 2
    combo.setCurrentIndex(combo.findData("all"))
    editor.apply_btn.click()
    assert st.subset.match == "all"


def test_the_saved_row_menu_holds_save_rename_and_delete_greyed_with_the_buttons_reasons(page):
    """Breaks if: the menu's entries stop following their spec buttons (``follow`` not run after a refresh: every
    entry stays as built, enabled and with no reason), or an entry stops pressing its button (Save keeps nothing)."""
    st = page.state.feature_slice("nanowell")
    editor = _conditions(page)
    menu = editor.names_btn.menu()
    actions = {a.text(): a for a in menu.actions()}
    assert list(actions) == ["Save", "Rename", "Delete"]
    assert editor.names_btn.parentWidget() is editor.saved_cb.parentWidget(), "the ⋯ menu is not on the Saved row"
    assert menu.toolTipsVisible()
    # Nothing written yet: every entry greyed, saying why exactly as its button did.
    assert not any(a.isEnabled() for a in actions.values())
    assert actions["Save"].toolTip() == sc._SAVE_TIP + "\n\n" + sc.CANNOT_SAVE
    assert actions["Rename"].toolTip() == sc._RENAME_TIP + "\n\n" + sc.CANNOT_RENAME
    assert actions["Delete"].toolTip() == sc._DELETE_TIP + "\n\n" + sc.CANNOT_DELETE
    # The buttons are the binder's records, never on the page.
    assert not any(b.isVisibleTo(editor) for b in (editor.save_btn, editor.rename_btn, editor.delete_btn))
    editor.add_btn.click()
    assert actions["Save"].toolTip() == sc._SAVE_TIP + "\n\n" + sc.APPLY_FIRST
    editor.apply_btn.click()
    editor.name_edit.setText("alpha")
    editor.binder.refresh()
    assert actions["Save"].isEnabled() and actions["Save"].toolTip() == sc._SAVE_TIP
    actions["Save"].trigger()
    assert list(st.saved_subsets) == ["alpha"] and st.saved_subsets["alpha"] == st.subset
    assert actions["Delete"].isEnabled() and not actions["Rename"].isEnabled()
    editor.name_edit.setText("beta")
    editor.binder.refresh()
    assert actions["Rename"].isEnabled()
    actions["Rename"].trigger()
    assert list(st.saved_subsets) == ["beta"]
    actions["Delete"].trigger()
    assert st.saved_subsets == {}


def test_add_condition_is_a_row_and_apply_is_the_primary_at_the_foot(page):
    """Breaks if: *Add condition* stops adding (its row's button not connected), or Apply is built as a default
    button again."""
    st = page.state.feature_slice("nanowell")
    editor = _conditions(page)
    editor.add_btn.click()
    assert len(editor.rows) == 1 and st.subset == ss.Subset()         # written, not drawn until Apply
    assert editor.apply_btn.property("variant") == "primary"
    assert editor.reset_btn.property("variant") == "default"
    editor.apply_btn.click()
    assert st.subset.conditions == (ss.Condition(ss.START, "ge", 1),)
    editor.clear_btn.click()
    editor.apply_btn.click()
    assert st.subset == ss.Subset()


# ── Layers ──────────────────────────────────────────────────────

def test_the_layers_are_check_rows_under_all_and_none_each_writing_its_layer(page):
    """Breaks if: the page builds its layers with ``build_control`` again (a check box each, no All / None), or All
    stops writing through each row (the state keeps its layers)."""
    from widgets.check_row import CheckList, CheckRow

    st = page.state.feature_slice("nanowell")
    content = _layers(page)
    lists = content.findChildren(CheckList)
    assert len(lists) == 1
    rows = lists[0].rows()
    assert all(isinstance(r, CheckRow) for r in rows)
    assert page.widgets.get("_nw_layer_addresses") in rows
    lists[0].none_button.click()
    assert not st.layers.nanowells and not st.layers.addresses and not st.layers.values
    lists[0].all_button.click()
    assert st.layers.nanowells and st.layers.addresses and st.layers.values and st.layers.cells
    page.widgets.get("_nw_layer_values").click()
    assert not st.layers.values


def test_all_or_none_on_the_layers_redraws_the_array_once(page, monkeypatch):
    """One press of *All* or *None* is one change of the layers: the Array view is drawn once and the page's controls
    refreshed as often as for one layer pressed, however many layers it turns. ``CheckList.setAll`` ticked each row in turn and each tick went
    through ``set_layer``, which saves, refreshes the controls and redraws — one synchronous Array redraw per layer
    (four for *None* on the fixture's layers).

    Name the wrong implementation that still passes: rows set with their signals blocked and nothing written (the
    redraw count is 0 and the state keeps its layers, both read here); or one redraw while only the first layer is
    written (every layer's state is read)."""
    from widgets.check_row import CheckList

    st = page.state.feature_slice("nanowell")
    content = _layers(page)
    (checks,) = content.findChildren(CheckList)
    draws, refreshes = [], []
    real_redraw = nwc.redraw
    monkeypatch.setattr(nwc, "redraw", lambda ctx, *a, **kw: (draws.append(1), real_redraw(ctx, *a, **kw))[1])
    refresh = page.widgets.get("_nw_refresh_controls")
    page.widgets.register("_nw_refresh_controls", lambda *a, **kw: (refreshes.append(1), refresh(*a, **kw))[1])
    switchable = [r for r in checks.rows() if r.isEnabled() and not r.isHidden()]
    on_before = [r.text() for r in switchable if r.isChecked()]
    assert len(on_before) >= 2, f"the fixture turns on too few layers to tell one redraw from several: {on_before}"

    # One row pressed, the cost of one change: what a single layer's write draws and refreshes.
    page.widgets.get("_nw_layer_record").click()
    page.widgets.get("_nw_layer_record").click()
    one = (len(draws) // 2, len(refreshes) // 2)
    assert one[0] == 1, f"one layer pressed drew the Array {one[0]} times"
    draws.clear()
    refreshes.clear()

    checks.none_button.click()
    assert (len(draws), len(refreshes)) == one, \
        f"None over {len(on_before)} layers drew the Array {len(draws)} times and refreshed the controls " \
        f"{len(refreshes)} times, against {one} for one layer"
    assert not any(getattr(st.layers, key) for key in ("nanowells", "addresses", "values", "cells", "record",
                                                       "notes"))
    assert not any(r.isChecked() for r in switchable)

    draws.clear()
    refreshes.clear()
    checks.all_button.click()
    assert (len(draws), len(refreshes)) == one, \
        f"All over {len(switchable)} layers drew the Array {len(draws)} times and refreshed the controls " \
        f"{len(refreshes)} times, against {one} for one layer"
    assert all(getattr(st.layers, key) for key in ("nanowells", "addresses", "values", "cells", "record", "notes"))
    assert all(r.isChecked() for r in switchable)

    draws.clear()
    checks.all_button.click()             # nothing left to turn: no write, no redraw
    assert draws == []


@pytest.mark.parametrize("key", ["map", "qc", "full"])
def test_a_preset_row_pressed_anywhere_sets_the_layers_its_button_did(page, key):
    """Pressed on its second line — the description — the row applies its preset, as the button did.

    Breaks if: the preset's ``on_press`` is dropped from ``preset_spec``, or the row's painter swallows the press
    (``eventFilter`` returning True for a mouse press), or the row is only as tall as one line (the press lands
    below it)."""
    from review.features.nanowell.state import ArrayLayers
    from widgets.list_row import two_line_painter_of

    st = page.state.feature_slice("nanowell")
    _layers(page)
    row = page.widgets.get(f"_nw_preset_{key}")
    painter = two_line_painter_of(row)
    assert painter is not None and painter.detail
    notes = st.layers.notes
    other = "full" if key != "full" else "map"
    nwc.apply_array_preset(page, other)
    assert st.layers != replace(ArrayLayers.preset(key), notes=notes)          # the press has something to change
    row = page.widgets.get(f"_nw_preset_{key}")                                 # the page's widget as it is now
    QTest.mouseClick(row, Qt.LeftButton, pos=QPoint(row.width() // 2, row.height() - row.height() // 4))
    assert st.layers == replace(ArrayLayers.preset(key), notes=notes)
