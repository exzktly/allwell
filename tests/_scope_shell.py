"""The frame-scope popovers' tests' ground: a real context on the minimal shell, so the inspector can open the page.

A scope's row is built with ``make_spec_panel``: its page is built when the row is pressed and deleted when it leaves, so
a test opens it as a user does and reads the widgets the open page holds. ``show``, ``hide`` and ``content`` are the three
things a test does to the row (the same names ``tests/_panels`` gives a lent page).
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter, QWidget

from review.core import inspector_panels, inspector_service


class _Combo:
    """The Segmentation control row's FOV or timepoint list, as the scope reads it: its current text."""

    def __init__(self, text) -> None:
        self._text = text

    def currentText(self):
        return self._text


def shell_ctx(qtbot, *, well="A01", fov="1", tp="0", wells=("A01", "B02", "C03"), fovs=("1", "2"),
              tps=(0.0, 24.0), selected=()):
    """A production context on the minimal shell, holding a dataset of *wells* and a Segmentation row on *well* / *fov* /
    *tp*, with the splitter the desk inspector docks beside (``app_shell_view``) so a page can open.
    ``ctx.statuses`` collects what is said on the status line."""
    from tests._minimal_shell import minimal_shell

    ctx, window = minimal_shell(qtbot)
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    split = QSplitter(Qt.Horizontal)
    split.addWidget(QWidget())
    window.setCentralWidget(split)
    window._h_pane = split
    window.resize(1200, 800)
    window.show()
    ds = ctx.state.dataset
    ds.well_paths = {w: f"/tmp/{w}.csv" for w in wells}
    ds.all_fovs_cache, ds.all_timepoints_cache = list(fovs), list(tps)
    ctx.state.preview.selected_well = well
    ctx.state.selection.selected_wells = set(selected)
    ctx.runtime.review_image.fov_menu = _Combo(fov)
    ctx.runtime.review_image.tp_cb = _Combo(tp)
    statuses: list[str] = []
    ctx.notify.set_status = statuses.append
    object.__setattr__(ctx, "statuses", statuses)
    return ctx


def _panel(btn):
    return inspector_panels.panel_of(btn)


def show(btn) -> None:
    """Press the row unless its page is on show."""
    if not _panel(btn).shown:
        assert inspector_panels.press(btn), "the scope's page did not open"


def content(btn):
    """The open page (opening it first), as the inspector holds it."""
    show(btn)
    return _panel(btn).content


def hide(btn) -> None:
    """Leave the page, as a user does: the pending change is applied."""
    inspector_service.pop(_panel(btn).ctx)
