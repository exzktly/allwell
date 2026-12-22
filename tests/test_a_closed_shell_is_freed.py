"""A closed minimal shell with a feature built in it is freed — in the fast lane.

``tests/test_a_closed_review_app_is_freed.py`` holds the full app to this, and
builds a ``ReviewApp`` to do it, so it runs in the manually dispatched slow
lane. Row Q4 of the remediation plan (deleted when its last row closed; ``git log --
_Docs/Markdowns/IMPLEMENTATION_REMEDIATION_PLAN.md`` recovers it) asks for
the half that can be asserted without one to run on every push. The roots Q1
found were all of one kind — a widget with no parent, or a callable the Qt side
keeps, holding a closure over the context — and a feature built into the
minimal shell (``tests/_minimal_shell.py``) can carry either. So: build the
feature, close the window, and require that the window is collected and that no
top-level widget is left behind.

The Playground is the feature mounted here because it is the one whose tests
run on the shell. Like the slow-lane file, this avoids ``qtbot``, which would
hold the window that is being measured.
"""

from __future__ import annotations

import gc
import weakref

from tests._minimal_shell import load_dataset, minimal_shell


class _NoBot:
    """Stands in for ``qtbot``, whose registry would keep the window alive."""

    def addWidget(self, _widget) -> None:
        return None


def _flush(qapp) -> None:
    from PySide6.QtCore import QCoreApplication, QEvent

    for _ in range(5):
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        qapp.processEvents()


def _address(widget) -> int:
    import shiboken6

    return shiboken6.getCppPointer(widget)[0]


def _predates(widget, before: set) -> bool:
    """Whether *widget*, or a widget it hangs from, existed before the shell was built.

    By C++ address over every widget, not by the Python ``id`` of the top-level ones. A combo box an earlier test
    in the same process left alive creates its drop-down container — a new top-level window — the first time
    anything asks it for its view; under xdist that happened inside this test, and the container read as left
    behind by a shell that never created its combo (a ``QComboBoxPrivateContainer`` whose parent is a
    ``QComboBox``). The shell's own widgets are all created after the baseline, so a leak of theirs still counts.
    """
    while widget is not None:
        if _address(widget) in before:
            return True
        widget = widget.parentWidget()
    return False


def _describe(widget) -> str:
    """Enough to tell which widget outlived the shell from a CI log alone: the Python type can be a base class
    (a ``QFrame`` for any Qt-private frame subclass), so the Qt class, name, parent and window type say more."""
    parent = widget.parent()
    return (f"{type(widget).__name__}<{widget.metaObject().className()}> name={widget.objectName()!r} "
            f"parent={type(parent).__name__ if parent is not None else None}"
            f"<{parent.metaObject().className() if parent is not None else ''}> "
            f"flags={int(widget.windowFlags()):#x} visible={widget.isVisible()}")


def _leftovers(qapp, mini_dataset, during_build=None, builder=None):
    """Build the shell with the Playground (or *builder*, called with the context and the frame), close it, and return
    ``(what outlived it, a weakref to it)``."""
    from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget

    from review.features.image_browser.playground.tab_view import build_playground_tab

    builder = builder or build_playground_tab

    # Settle what earlier tests in this process left queued before taking the
    # baseline: under xdist a worker runs many files back to back.
    _flush(qapp)
    before = {_address(w) for w in QApplication.allWidgets()}
    ctx, window = minimal_shell(_NoBot())
    load_dataset(ctx, mini_dataset)
    frame = QWidget()
    QHBoxLayout(frame)
    window.setCentralWidget(frame)
    builder(ctx, frame)
    if during_build is not None:
        during_build()
    qapp.processEvents()

    ref = weakref.ref(window)
    window.close()
    window.deleteLater()
    del ctx, window, frame
    _flush(qapp)
    gc.collect()
    _flush(qapp)
    gc.collect()
    return [_describe(w) for w in QApplication.topLevelWidgets() if not _predates(w, before)], ref


def test_a_closed_shell_with_the_playground_is_collected(qapp, mini_dataset):
    left, ref = _leftovers(qapp, mini_dataset)
    assert left == [], f"top-level widgets outlived the shell: {left}"
    assert ref() is None, "a closed shell with the Playground built is still alive"


def test_a_closed_shell_with_the_segmentation_page_and_its_side_views_is_collected(qapp, mini_dataset):
    """The Segmentation page registers the side views' phone-form callable in ``widgets.form_registry``, keyed weakly on
    its note; a callable closing over the note or the context keeps the closed shell alive for the process."""
    from review.features.preview.panel_view import build_review_image_panel

    def build(ctx, frame):
        build_review_image_panel(ctx, frame)
        assert ctx.widgets.get("_review_image_side_canvas") is not None      # the side views really were built

    left, ref = _leftovers(qapp, mini_dataset, builder=build)
    assert ref() is None, "a closed shell with the Segmentation page (side views built) is still alive"
    assert left == [], f"top-level widgets outlived the shell: {left}"


def test_a_popup_an_earlier_widget_creates_meanwhile_is_not_this_shell_s(qapp, mini_dataset):
    """What failed under xdist: a combo box an earlier test left alive created its drop-down container while
    this shell was up. That container is a new top-level window, and it is not this shell's."""
    from PySide6.QtWidgets import QComboBox, QWidget

    earlier = QWidget()
    combo = QComboBox(earlier)
    try:
        left, _ref = _leftovers(qapp, mini_dataset, during_build=combo.view)
        assert left == []
    finally:
        earlier.deleteLater()
        _flush(qapp)


def test_a_window_the_shell_leaks_is_still_caught(qapp, mini_dataset):
    """The baseline excludes only what predates the shell: a window made while it was up, and kept, still counts."""
    from PySide6.QtWidgets import QWidget

    kept = []
    try:
        left, _ref = _leftovers(qapp, mini_dataset, during_build=lambda: kept.append(QWidget()))
        assert [d.split(" ")[0] for d in left] == ["QWidget<QWidget>"]
    finally:
        for widget in kept:
            widget.deleteLater()
        _flush(qapp)


def test_a_closed_shell_with_the_3d_view_window_open_is_collected(qapp, mini_dataset):
    """The 3-D view's window hangs from the shell's window and connects to the app's focus signal and ``widgets.form_registry``;
    none of those may keep the closed shell alive while the window is still open when it closes."""
    from review.features.preview.panel_view import build_review_image_panel
    from review.features.view_3d import controller
    from review.features.view_3d.window_view import View3dWindow

    def build(ctx, frame):
        build_review_image_panel(ctx, frame)
        win = View3dWindow(ctx.window, ctx, on_check=controller.check, on_pick=controller.picked,
                           on_channel=controller.set_channel,
                           on_stage=controller.restage, passing=False)
        ctx.state.view_3d.window = win
        win.destroyed.connect(lambda *_a, closed=win: controller._forget(ctx, closed))
        win.set_channels(controller.channels(ctx), "")
        win.show()

    left, ref = _leftovers(qapp, mini_dataset, builder=build)
    assert ref() is None, "a closed shell with the 3-D view's window open is still alive"
    assert left == [], f"top-level widgets outlived the shell: {left}"
