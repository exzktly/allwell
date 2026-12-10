"""Headless smoke tests for ``ReviewApp``.

Phase 0 of the ``runtime_app`` teardown: the first tests that exercise the
real application object. They are deliberately broad and shallow — they prove
construction, lazy-tab building, tab switching, and the open-dataset golden
path do not raise. Behavioural depth lives in the interaction and
characterization suites.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.qt


def test_construct_app(viewer_app):
    assert viewer_app._notebook is not None
    assert viewer_app._notebook.count() >= 1


def test_drain_builds_all_centre_tabs(viewer_app):
    pending_before = dict(viewer_app._centre_pending_builders)
    assert pending_before, "expected deferred tab builders before drain"

    viewer_app._drain_pending_centre_builders()

    lazy_only = set(viewer_app._centre_lazy_only_titles)
    remaining = set(viewer_app._centre_pending_builders) - lazy_only
    assert not remaining, f"tabs left unbuilt after drain: {sorted(remaining)}"


def test_no_tab_builder_raised_while_draining(viewer_app, caplog):
    """A builder that raises is *caught* — so nothing above notices.

    ``centre_view`` logs the traceback, tells the status bar, and returns. The
    tab is then an empty page, which is indistinguishable from a tab with
    nothing to show, and it is removed from the pending map either way — so
    ``test_drain_builds_all_centre_tabs`` above passes with a tab that is
    completely broken. That is exactly what happened: Response Curves raised on
    every real app construction for as long as it existed, while its own ~130
    tests were green, because every one of them drove the tab's parts through a
    stub ctx and none of them called the builder.

    The fast lane cannot see this at all — it never builds an app — so this is
    the only place the failure can surface.
    """
    import logging
    import re

    # Matched on shape rather than on one exact phrase, so a reworded message
    # from the same site still trips it.
    #
    # **This covers centre pages, not Home's sub-tabs.** Draining the centre
    # does not build the definition editors — those go through
    # ``home/controller`` on an event-loop tick, with a swallow of their own —
    # so widening the pattern does not reach them, which was measured after
    # assuming it did. They are covered instead by
    # ``test_home_page.py::test_every_definition_tab_is_built_after_a_load``:
    # ``built[name] = True`` is stamped only on success, so a raising sub-tab
    # leaves the map short and that test fails. Two guards, two mechanisms, and
    # neither one covers the other's half.
    build_failed = re.compile(r"build.*failed", re.I)

    with caplog.at_level(logging.ERROR, logger="review"):
        viewer_app._drain_pending_centre_builders()

    failures = [r for r in caplog.records if build_failed.search(r.getMessage())]
    assert not failures, "tab builders raised:\n" + "\n".join(
        f"  {r.getMessage()}\n{r.exc_text or ''}" for r in failures)


def test_tab_switch_matrix(viewer_app):
    """Switching to every centre page fires ``_on_tab_change`` without error."""
    viewer_app._drain_pending_centre_builders()
    nb = viewer_app._notebook
    names = [n for n in nb.pageNames() if n]
    assert names, "notebook exposed no named pages"

    for name in names:
        assert nb.setCurrentByName(name), f"could not switch to tab {name!r}"
        assert nb.currentName() == name


def test_open_dataset_golden_path(loaded_app):
    assert sorted(loaded_app._app_state.dataset.well_paths) == ["A01", "A02", "B01", "B02"]
    assert "gfp" in loaded_app._app_state.channel.fluor_channels
    assert "mcherry" in loaded_app._app_state.channel.fluor_channels
    assert loaded_app._app_state.dataset.all_timepoints_cache == [0.0, 24.0, 48.0]
    assert all(not df.empty for df in loaded_app._app_state.dataset.cache.values())


def test_tab_switch_matrix_after_load(loaded_app):
    """Every tab survives a switch with a dataset loaded — exercises the
    per-tab refresh paths in ``_on_tab_change``."""
    nb = loaded_app._notebook
    for name in [n for n in nb.pageNames() if n]:
        assert nb.setCurrentByName(name), f"could not switch to tab {name!r}"


def test_a_failed_redraw_can_find_every_plot_it_must_mark(viewer_app):
    """``review/core/plot_failure.py`` finds a failed tab's plots by its title in ``_tab_frames``.

    A title it cannot resolve marks nothing, silently — the failed plot keeps the drawing from before, which is the
    defect the module exists to remove. So every title a catch site passes must name a page the real app built, and
    the page must hold the canvas that tab draws on. Only the real constructor can say so: the fast-lane tests of
    ``plot_failure`` hand it a map of their own.
    """
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

    from review.domain.fold_change_scopes import registered_scopes

    viewer_app._drain_pending_centre_builders()
    ctx = viewer_app._ctx
    frames = ctx.widgets.get("_tab_frames")
    titles = {t for scope in registered_scopes() for t in scope.tab_names}
    titles |= {"Distribution", "Heat Map", "Scatter Plot", "Nanowells"}      # the sites that name a tab
    missing = sorted(t for t in titles if t not in frames)
    assert missing == [], f"titles a failed redraw would pass that name no page: {missing}"
    found = []
    for title, canvas_name in (("Line Graphs", "_line_canvas"), ("Distribution", "_distribution_canvas"),
                               ("Heat Map", "_heatmap_canvas"), ("Nanowells", "_nw_canvas")):
        canvas = ctx.widgets.get_or_none(canvas_name)
        if canvas is None:
            continue                                     # a page built lazily, or profiled out
        assert canvas in frames[title].findChildren(FigureCanvasQTAgg), f"{canvas_name} is not on the {title} page"
        found.append(title)
    assert len(found) >= 3, f"too few canvases were built to check anything: {found}"


def test_a_long_status_message_does_not_widen_the_window(viewer_app):
    """The status line's least width was its whole text: Image Table's "generated 4 of 4 cell(s). Show scale bar is
    on…" (1,034 px) held the desk window at 1,328 px, wider than a 1280 px screen (``SMALL_SCREEN_FIT_TRACKER.md``
    F21). Wrong implementation: a plain ``QLabel``, or any label whose least width follows its text."""
    from PySide6.QtWidgets import QApplication

    label = viewer_app._status_lbl
    label.setText("Ready.")
    QApplication.processEvents()
    row = label.parentWidget()
    before = row.minimumSizeHint().width()
    label.setText("A status message far longer than any window is wide " * 8)
    QApplication.processEvents()
    assert label.minimumSizeHint().width() < 200
    assert row.minimumSizeHint().width() <= before, "the status row's least width followed its message"
    assert label.toolTip() == label.text(), "the whole message is not readable anywhere"
