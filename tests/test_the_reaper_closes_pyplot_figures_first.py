"""The widget reaper lets pyplot close a figure before deleting its window (``conftest._reap_widgets_the_test_created``).

A test that draws through ``plt.figure()`` after ``widgets/plot_card.py`` switched matplotlib to QtAgg leaves a Qt
figure window, which the reaper deletes, while pyplot's registry still holds the figure's manager. The next
``matplotlib.use("Agg")`` in the worker then raised ``Internal C++ object (NavigationToolbar2QT) already deleted``
in whichever test came next: twelve failures in one CI fast-lane run of PR #1385, none of them the cause.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def test_a_pyplot_qt_figure_is_closed_before_its_window_is_deleted(qapp):
    import matplotlib
    import shiboken6
    from matplotlib import _pylab_helpers

    import matplotlib.pyplot as plt
    from tests.conftest import _close_pyplot_figures_being_reaped, _cpp_id

    backend = matplotlib.get_backend()
    plt.close("all")
    before = frozenset(a for a in (_cpp_id(w) for w in qapp.topLevelWidgets()) if a is not None)
    try:
        plt.close("all")
        matplotlib.use("QtAgg")     # what importing widgets/plot_card.py does in a worker that had not drawn yet
        fig = plt.figure()
        manager = fig.canvas.manager
        assert getattr(manager, "window", None) is not None, "not a Qt figure window, so this measures nothing"
        _close_pyplot_figures_being_reaped(before)
        assert manager not in _pylab_helpers.Gcf.get_all_fig_managers()
        for widget in list(qapp.topLevelWidgets()):          # what the reaper does next
            addr = _cpp_id(widget)
            if addr is not None and addr not in before:
                shiboken6.delete(widget)
        matplotlib.use("Agg")                                 # raised on the deleted toolbar before
    finally:
        plt.close("all")
        matplotlib.use(backend)
