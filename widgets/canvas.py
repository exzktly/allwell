"""The one place a matplotlib Qt canvas is built.

A plot canvas has a different *form* in another layout — its DPI, its height per
row of axes, how a swipe on it behaves — so every canvas declares itself to
``widgets.form_registry`` where it is built, and whoever applies a layout's form
finds it by that declaration rather than by recognising its type. Building a
canvas anywhere else is refused by ``tests/test_phone_mode_stays_in_views.py``.

The matplotlib Qt backend is imported inside :func:`make_canvas`, not at module
level: loading it was a measurable part of application start-up, and a tab
builds its canvas only when it is first shown.

**A deferred draw does nothing once the canvas is gone.** ``draw_idle`` queues
the real draw with ``QTimer.singleShot(0, self._draw_idle)``, a call with no
receiver object, so Qt delivers it even when the canvas has been deleted in the
meantime — a window closed in the same turn as a tab that drew into its canvas
(Heat Map draws its empty state while it is built, and it is the Plotting
sub-tab built with the window). Unchecked, the queued call raises ``RuntimeError:
Internal C++ object already deleted`` from inside Qt's event loop, and an
interpreter that keeps that exception (pytest does) keeps its frames, its
canvas and through it the whole window alive. :func:`make_canvas` gives each
canvas a deferred draw that first checks the canvas still exists, and holds it
weakly so the queued call keeps nothing alive either.
"""

from __future__ import annotations

import functools
import weakref

import shiboken6
from PySide6.QtWidgets import QWidget

from widgets import form_registry


def make_canvas(figure, parent: QWidget | None = None):
    """A ``FigureCanvasQTAgg`` for *figure*, parented to *parent* when given,
    declared as kind ``"canvas"``."""
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

    canvas = FigureCanvasQTAgg(figure)
    if parent is not None:
        canvas.setParent(parent)
    form_registry.declare(canvas, "canvas")
    # ``draw_idle`` queues ``self._draw_idle`` by attribute, so an instance
    # attribute is what it queues (module docstring).
    canvas._draw_idle = functools.partial(_draw_if_alive, weakref.ref(canvas))
    return canvas


#: The property holding the height, in logical pixels, a page has pinned its canvas to (:func:`pin_min_height`).
PINNED_MIN_HEIGHT = "_awPinnedMinH"


def pin_min_height(canvas, pixels: int) -> None:
    """Make *canvas* at least *pixels* tall, and say so, so that phone layout keeps it.

    Phone layout gives every canvas at least a height per row of axes (``PhoneShell.size_canvas``) from the minimum
    it first saw, and gives it again when phone layout is switched on, when the canvas is shown and when a draw finds
    the figure's rows changed. A page that sets
    ``setMinimumHeight`` itself, after that first look, was overwritten by the next resize with the first look's
    value plus the rows' share: the Tracking page's stacked Divisions and Motility figures, drawn for 15 and 23 inches
    of height, were squeezed into 990 px at a quarter of that. A height set here is the floor phone layout builds on;
    :func:`release_min_height` lets it go."""
    canvas.setProperty(PINNED_MIN_HEIGHT, int(pixels))
    canvas.setMinimumHeight(int(pixels))


def release_min_height(canvas) -> None:
    """Let go of a height :func:`pin_min_height` set; phone layout then sizes the canvas from its rows again."""
    canvas.setProperty(PINNED_MIN_HEIGHT, None)
    canvas.setMinimumHeight(0)


def scroll_host(canvas, parent: QWidget | None = None):
    """A vertically scrolling frame that holds *canvas*, hidden, and remembered on it for :func:`set_hosted_visible`.

    For a plot whose own floor (``pin_min_height``, or phone layout's height per row of axes) can be taller than the room its
    page leaves it: a sideways phone leaves a figure 250 px of a 432 px screen, and a figure squeezed into that is drawn
    unreadably small, while a figure held at its floor makes the page ask for more height than the screen has. In a scroll
    area the page's least height no longer includes the figure's, the figure keeps its floor, and the rest is a scroll away.
    It fills the room it is given, so at the desk, where the floor is lower than the room, nothing scrolls."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QScrollArea

    host = QScrollArea(parent)
    host.setWidgetResizable(True)
    host.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    host.setWidget(canvas)
    host.hide()
    canvas._scroll_host = host
    return host


def set_hosted_visible(canvas, on: bool) -> None:
    """Show or hide a canvas built with :func:`scroll_host` (its frame, which carries the canvas), or a bare one."""
    host = getattr(canvas, "_scroll_host", None)
    if host is not None and shiboken6.isValid(host):
        host.setVisible(on)
    else:
        canvas.setVisible(on)


def _draw_if_alive(canvas_ref) -> None:
    """The queued half of ``draw_idle``, skipped once the canvas is deleted."""
    canvas = canvas_ref()
    if canvas is None or not shiboken6.isValid(canvas):
        return
    type(canvas)._draw_idle(canvas)
