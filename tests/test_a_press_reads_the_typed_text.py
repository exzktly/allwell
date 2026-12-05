"""A command reads what a text field shows, even when the press took no focus from the field.

A text spec commits on Enter or on leaving the field. On macOS a clicked push button takes no focus, so the field is
never left: smFISH's **Apply global threshold** then read the state, still holding the threshold from before the
typing, computed every well's spot counts at it and saved it, while the box showed the typed one. The binder now
writes every text field's uncommitted value into the state before any ACTION spec runs
(``ui.controls.binding.Binder.flush_text``); Cell Browser's **Generate**, a hand-built button, flushes its binder
itself (``cell_browser.controller.apply_filters``).

Each test sets the button to ``Qt.TabFocus`` — what a macOS push button is — types, and clicks with the mouse, so
the field never loses focus and ``editingFinished`` never fires: the sequence a person on a Mac performs.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def _type_into(qtbot, box, text: str) -> None:
    from PySide6.QtTest import QTest

    box.window().show()
    box.window().activateWindow()
    box.setFocus()
    qtbot.wait(10)
    box.selectAll()
    QTest.keyClicks(box, text)


def test_apply_global_threshold_reads_the_typed_threshold_when_the_button_takes_no_focus(qtbot, mini_dataset_smfish,
                                                                                         monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from review.features.smfish import tab_view
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "smFISH", mini_dataset_smfish)
    box, apply = ctx.widgets.get("_smfish_threshold_edit"), ctx.widgets.get("_smfish_apply_btn")
    assert ctx.state.smfish.threshold == "1500"
    apply.setFocusPolicy(Qt.TabFocus)                   # a macOS push button: clicking it leaves the focus where it is
    read: list[float] = []
    monkeypatch.setattr(tab_view, "apply_global_threshold_async",
                        lambda *a, threshold, **k: read.append(threshold))
    monkeypatch.setattr(ctx.runtime.smfish, "out_dir", ctx.runtime.smfish.out_dir or "out", raising=False)

    _type_into(qtbot, box, "1750")
    assert box.hasFocus() and ctx.state.smfish.threshold == "1500"      # typed, not committed: the field is still in use
    QTest.mouseClick(apply, Qt.LeftButton)

    assert read == [1750.0], f"Apply ran at {read} while the box showed {box.text()!r}"
    assert ctx.state.smfish.threshold == "1750"
    assert not box.isModified(), "the flushed text is the state's now; a later restore must be able to replace it"


def test_refresh_reads_the_typed_threshold_when_the_button_takes_no_focus(qtbot, mini_dataset_smfish, monkeypatch):
    import numpy as np
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from review.features.smfish import tab_view
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "smFISH", mini_dataset_smfish)
    box, refresh = ctx.widgets.get("_smfish_threshold_edit"), ctx.widgets.get("_smfish_refresh_btn")
    refresh.setFocusPolicy(Qt.TabFocus)
    # A field on screen, so Refresh has an image to draw the spots over.
    ctx.runtime.smfish.current_log_img = np.linspace(0.0, 3000.0, 64).reshape(8, 8)
    ctx.runtime.smfish.current_labels = np.ones((8, 8), dtype=int)
    read: list[float] = []
    real = tab_view._smfish_get_threshold
    monkeypatch.setattr(tab_view, "_smfish_get_threshold", lambda c: read.append(real(c)) or read[-1])

    _type_into(qtbot, box, "1750")
    QTest.mouseClick(refresh, Qt.LeftButton)

    assert read and set(read) == {1750.0}, f"Refresh drew at {read} while the box showed {box.text()!r}"


def test_generate_applies_the_typed_page_size_when_the_button_takes_no_focus(qtbot, mini_dataset):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Cell Browser", mini_dataset)
    box, generate = ctx.widgets.get("_cell_browser_pagesize_edit"), ctx.widgets.get("_cell_browser_generate_btn")
    st = ctx.runtime.cell_browser.state
    before = st.want_page_size
    assert before != 7
    generate.setFocusPolicy(Qt.TabFocus)

    _type_into(qtbot, box, "7")
    QTest.mouseClick(generate, Qt.LeftButton)

    assert st.page_size == 7, f"Generate applied {st.page_size} per page while the box showed {box.text()!r}"
