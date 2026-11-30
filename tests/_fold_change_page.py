"""The Fold change panel's Control and Baseline choices, rendered from their specs for a test.

``fold_change_specs`` lists their entries and reads their values from the state; this renders one spec the way a page
does (``ui.controls.build.render_rows`` on a ``Binder`` over ``FoldChangeStore``) and returns the real combo, so a
test reads what a user would see — the entries, the separator, the chosen row — rather than a list a helper built.
"""

from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QVBoxLayout, QWidget


class _Rows(QWidget):
    """The smallest host with ``add_row``."""

    def __init__(self) -> None:
        super().__init__()
        self._lay = QVBoxLayout(self)

    def add_row(self, caption, *widgets):
        for w in widgets:
            self._lay.addWidget(w)
        return widgets[0]


def _combo(ctx, scope: str, field: str) -> QComboBox:
    from review.core import fold_change_specs as fcs
    from ui.controls.binding import Binder
    from ui.controls.build import render_rows

    spec = fcs.specs_for(scope)[field]
    binder = Binder(fcs.FoldChangeStore(ctx))
    host = _Rows()
    built = render_rows(host, [spec], binder)
    binder.refresh()
    widget = built[spec.id].widget
    widget._test_host = host            # the host owns the widget: keep it alive with it
    widget._test_binder = binder
    return widget


def control_combo(ctx, scope: str = "bar") -> QComboBox:
    """The Control choice for *scope*, filled from the state as the page fills it."""
    return _combo(ctx, scope, "control")


def baseline_combo(ctx, scope: str = "bar") -> QComboBox:
    """The Baseline choice for *scope*, filled from the state as the page fills it."""
    return _combo(ctx, scope, "baseline")


def open_row(ctx, title: str, within=None):
    """Press the band row *title* (whatever page was open is left first), as a user does, and return the page the
    inspector then shows: a page of specs is built when its row opens and deleted when it leaves. *within* is the widget
    to find the row in (the window by default); in the full app every plot page has its own Fold change row."""
    from PySide6.QtWidgets import QToolButton

    from review.core import inspector_panels as panels
    from review.core import inspector_service as svc

    svc.pop(ctx)
    (row,) = [b for b in (within or ctx.window).findChildren(QToolButton)
              if (p := panels.panel_of(b)) is not None and p.title == title]
    assert panels.press(row), f"{title} did not open"
    return svc.inspector(ctx).currentWidget()


def spec_widget(page, spec_id: str):
    """The control of spec *spec_id* on the inspector page *page*."""
    from PySide6.QtWidgets import QWidget

    (found,) = [w for w in page.findChildren(QWidget) if w.property("specId") == spec_id]
    return found
