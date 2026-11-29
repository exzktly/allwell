"""The widget reaper (``conftest._reap_widgets_the_test_created``) must not leave pyplot holding a dead window.

A figure made through pyplot under the Qt backend is a top-level window that pyplot's registry also holds. When
the reaper deleted that window itself, the registry kept a manager whose toolbar was gone, and the next
``plt.close("all")`` in the same worker — any later test's, or a ``matplotlib.use`` switching backend — raised
``RuntimeError: Internal C++ object (NavigationToolbar2QT) already deleted``. Which test paid depended on which
files a worker was given, so the failure moved between full-lane runs. The two tests here run in this order in
one worker (``--dist loadfile``): the first leaves such a figure, the second closes everything.
"""

from __future__ import annotations

import matplotlib.pyplot as plt


def test_a_test_may_leave_a_pyplot_figure_behind(qapp):
    import widgets.plot_card  # noqa: F401  (importing it selects the Qt backend, as the app does)

    plt.figure()


def test_the_next_test_can_close_every_figure():
    plt.close("all")
