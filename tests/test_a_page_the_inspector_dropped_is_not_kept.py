"""A page the inspector has dropped, and the widgets that registered a form, are freed rather than kept for the process.

Two module-level ``WeakKeyDictionary`` maps held their own keys through their values, which makes a weak key strong:

* ``review.core.inspector_service._pushed_by`` mapped each page to the control that pushed it. The control's panel
  reaches the page it opens (and the window's context, event bus and workers behind it), so every page ever pushed kept
  the whole window's Python side alive. Measured over the 30 pages of ``test_a_spec_page_fits_once_its_row_is_pressed``
  at the desk, a worker's resident memory went from 706 MB to 533 MB with the value held weakly.
* ``widgets.form_registry._custom`` mapped a widget to the callable ``register`` was given. A bound method of the widget
  itself was already held weakly; a Qt method of the widget itself (``btn.setVisible``, as the inspector's band buttons
  register) held the key directly, and one of a different widget whose Python attributes reach this one closed the loop
  one step removed.

Name the wrong implementation that still passes: a test that asserted the dictionary's contents would pass with a strong
value, so each case measures what a user's session pays — that the page, or the widget, is collected once nothing but the
registry names it.
"""

from __future__ import annotations

import gc
import weakref

import pytest
import shiboken6

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QToolButton, QWidget  # noqa: E402

from tests._screens import DESK, FakeScreen, pump  # noqa: E402


def _collected(ref: weakref.ReferenceType) -> bool:
    for _ in range(3):
        gc.collect()
    return ref() is None


def test_a_widget_whose_registered_callable_belongs_to_another_widget_is_collected(qtbot):
    from widgets import form_registry

    other = QToolButton()
    widget = QWidget()
    other.reaches = widget   # the other widget's own Python attribute reaches this one, as a panel reaches its page
    form_registry.register(widget, other.setVisible)

    apply = form_registry.custom_apply(widget)
    assert apply is not None
    apply(False)
    assert other.isHidden(), "the registered Qt method was not the one called"

    ref = weakref.ref(widget)
    del widget, other, apply
    assert _collected(ref), "the registry's value kept the widget it is keyed on alive"


def test_a_widget_that_registered_its_own_qt_method_is_collected(qtbot):
    """The inspector's band buttons register ``btn.setVisible``: a wrap that only handled another widget's method
    would still keep every such button alive."""
    from widgets import form_registry

    widget = QToolButton()
    form_registry.register(widget, widget.setVisible)
    apply = form_registry.custom_apply(widget)
    assert apply is not None
    apply(False)
    assert widget.isHidden(), "the registered Qt method was not the one called"

    ref = weakref.ref(widget)
    del widget, apply
    assert _collected(ref), "the registry's value kept the widget that registered its own method alive"


def test_a_registered_qt_method_is_gone_when_its_widget_is(qtbot):
    from widgets import form_registry

    other = QToolButton()
    widget = QWidget()
    form_registry.register(widget, other.setVisible)
    assert form_registry.custom_apply(widget) is not None
    shiboken6.delete(other)
    del other
    gc.collect()
    assert form_registry.custom_apply(widget) is None


def test_a_window_whose_row_opened_a_page_is_collected_once_it_is_closed(qtbot, tmp_path, qapp):
    """Through the real entry point: the row's press builds the page (``make_spec_panel``) and the inspector pushes it
    with the row as its anchor, which is the call that filled ``_pushed_by``. The window is then deleted, as a test or a
    closed dataset deletes it, and its context must go with it."""
    from review.core import inspector_panels
    from review.core import inspector_service as svc
    from tests.test_a_spec_page_fits_once_its_row_is_pressed import CASES

    case, build, find_row = next(c for c in CASES if c[0].startswith("Distribution"))
    with FakeScreen(DESK):
        ctx = build(qtbot, tmp_path)
        ctx.window.resize(DESK.width(), DESK.height())
        ctx.window.show()
        pump(qapp, 20, 100)
        row = find_row(ctx)
        assert inspector_panels.press(row), f"{case}: the row did not open its page"
        pump(qapp, 10, 50)
        assert svc.inspector(ctx).currentWidget() is not None, f"{case}: the inspector shows no page"
        ref = weakref.ref(ctx)
        window = ctx.window
        window.close()
        shiboken6.delete(window)
        pump(qapp, 10, 50)
        del ctx, row, window
        assert _collected(ref), f"{case}: the closed window's context is still held (by the registry of who pushed a page?)"
