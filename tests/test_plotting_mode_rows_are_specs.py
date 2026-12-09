"""The Plotting band's Observations and Points rows open a page that is one spec each, on the band's binder.

Pressed through the real row (CLAUDE.md §7.6): the segmented control on the page writes the state the plots read
(``plot.observations``; the Scatter page's mode through its own hook), the row reads its value from the state — also
when it was changed elsewhere — and the page is built when the row opens and deleted when it leaves.
"""

from __future__ import annotations

from tests._summary_text import as_read  # noqa: E402

import pytest

pytest.importorskip("PySide6")


@pytest.fixture
def band_ctx(qtbot, mini_dataset, monkeypatch):
    from review.core.ui_helpers import PLOTTING_BAND_KEY
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Distribution", mini_dataset)
    monkeypatch.setattr("review.core.plot_orchestrator.redraw_every_scope", lambda c: None)
    return ctx, ctx.widgets.get(PLOTTING_BAND_KEY)


def _switch(page, spec_id):
    from PySide6.QtWidgets import QWidget

    (found,) = [w for w in page.findChildren(QWidget) if w.property("specId") == spec_id]
    return found


def test_the_observations_row_writes_the_state_and_follows_it(band_ctx):
    from review.core import inspector_service as svc
    from review.core.plotting_band import OBSERVATIONS, make_mode_row
    from review.domain.observation import CELLS, NANOWELLS, OBSERVATION_LABELS
    from tests._fold_change_page import open_row

    ctx, band = band_ctx
    row = make_mode_row(ctx, band, OBSERVATIONS, tooltip="x",
                        summary=lambda: OBSERVATION_LABELS[ctx.state.plot.observations])
    band.add_scope("", row)
    ctx.state.plot.observations = CELLS
    page = open_row(ctx, "Observations")
    seg = _switch(page, "plotting_observations")
    assert [seg.segmentText(i) for i in range(seg.count())] == [OBSERVATION_LABELS[CELLS], OBSERVATION_LABELS[NANOWELLS]]
    seg.setCurrentByData(NANOWELLS)
    assert ctx.state.plot.observations == NANOWELLS
    assert as_read(row) == f"Observations: {OBSERVATION_LABELS[NANOWELLS]} ›"

    ctx.state.plot.observations = CELLS                    # changed elsewhere (a restored view)
    ctx.widgets.get("_plotting_binder").refresh()
    assert seg.currentData() == CELLS and as_read(row) == f"Observations: {OBSERVATION_LABELS[CELLS]} ›"
    svc.close(ctx)


def test_the_points_row_writes_through_the_pages_own_hook(band_ctx):
    from review.core.plotting_band import POINTS, POINTS_LABELS, make_mode_row
    from tests._fold_change_page import open_row

    ctx, band = band_ctx
    calls = []
    ctx.runtime.scatter.set_mode = lambda mode: (calls.append(mode), setattr(ctx.state.scatter, "mode", mode))
    ctx.state.scatter.mode = "cells"
    row = make_mode_row(ctx, band, POINTS, tooltip="x", summary=lambda: POINTS_LABELS[ctx.state.scatter.mode])
    band.add_scope("", row)
    seg = _switch(open_row(ctx, "Points"), "plotting_points")
    assert [seg.segmentText(i) for i in range(seg.count())] == ["Each observation", "Per well"]
    seg.setCurrentByData("aggregate")
    assert calls == ["aggregate"] and ctx.state.scatter.mode == "aggregate"
    assert as_read(row) == "Points: Per well ›" and row.text() == "Per well ›"


def test_the_mode_page_is_deleted_when_it_leaves(band_ctx):
    import shiboken6
    from PySide6.QtCore import QCoreApplication, QEvent

    from review.core import inspector_service as svc
    from review.core.plotting_band import OBSERVATIONS, make_mode_row
    from tests._fold_change_page import open_row

    ctx, band = band_ctx
    band.add_scope("", make_mode_row(ctx, band, OBSERVATIONS, tooltip="x", summary=lambda: "Cells"))
    seg = _switch(open_row(ctx, "Observations"), "plotting_observations")
    svc.pop(ctx)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not shiboken6.isValid(seg), "the page was lent, not built for the inspector"
