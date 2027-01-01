"""The Plotting band's *ON threshold* row opens a page of one number spec, built for the inspector (tracker row I7).

The row (``review.core.plotting_band.make_on_cutoff_row``, which ``centre_view`` calls) is built here on the band the
minimal shell gives a Plotting page, exactly as the application builds it, and pressed as a user presses it. Its page
is owned — built when the row is pressed, deleted when it leaves — and holds ``plotting_band.ON_CUTOFF``: the active
channel's ON cutoff, read from the state, written through ``set_on_cutoff``, captioned, ranged and rounded by which cutoff
the selected Property is measured against (*ON spots*, a whole number from −1; *ON threshold*, one decimal place from 0).

The one edit that breaks it: delete the ``set_bounds`` call in ``ui.controls.binding.Binder._refresh_one`` (or move it
after the value). The box then keeps the range and places it was built with, so on a switch to a spot count it still
starts at 0 with one decimal, and the count cutoff's −1 ("every cell") is clamped to 0 ("at least one spot") — the
assertions on ``minimum``, ``decimals`` and ``value`` below fail. Reverting the row to a lent page
(``make_popover_button`` with a hand-built box in it) fails the first test's ownership assertions.
"""

from __future__ import annotations

from tests._summary_text import as_read

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from review.domain import cutoffs  # noqa: E402
from review.core import channel_state_controller as csc  # noqa: E402
from review.core import inspector_panels  # noqa: E402
from review.core import inspector_service as svc  # noqa: E402
from tests._fold_change_page import spec_widget  # noqa: E402
from ui.controls.binding import bound_of  # noqa: E402

SPEC_ID = "plotting_on_cutoff"


def _line_page_with_the_row(qtbot, mini_dataset):
    """Line Graphs on the minimal shell, with the band's ON threshold row built as ``centre_view`` builds it."""
    from review.core.plotting_band import make_on_cutoff_row
    from review.core.ui_helpers import PLOTTING_BAND_KEY
    from tests._minimal_shell import build_page

    ctx, window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    ctx.state.channel.active_metric = "mean_intensity"
    band = ctx.widgets.get(PLOTTING_BAND_KEY)
    band.add_scope("", make_on_cutoff_row(ctx, band), trailing=True)
    QApplication.processEvents()
    return ctx, window, ctx.widgets.get("_plotting_thresh_frac_btn")


def _boxes(window) -> list[QWidget]:
    return [w for w in window.findChildren(QWidget) if w.property("specId") == SPEC_ID]


def _press(ctx, row) -> QWidget:
    assert inspector_panels.press(row), "the ON threshold row did not open its page"
    QApplication.processEvents()
    return svc.inspector(ctx).currentWidget()


def test_the_on_threshold_page_is_owned_and_its_box_writes_the_cutoff(qtbot, mini_dataset, monkeypatch):
    import shiboken6

    ctx, window, row = _line_page_with_the_row(qtbot, mini_dataset)
    panel = inspector_panels.panel_of(row)
    assert panel is not None and panel.tab == "data" and not panel.root
    assert panel.build is not None, "the row's page is lent, not built for the inspector"
    assert _boxes(window) == [], "a box exists before its row was pressed: the page is held, not built on press"

    page = _press(ctx, row)
    box = spec_widget(page, SPEC_ID)
    from widgets.stepper import Stepper
    assert isinstance(box, Stepper), "the ON threshold box is the app's Stepper, as it has always been"
    assert page is panel.content and page.isAncestorOf(box)
    # Read from the state: the active channel's intensity cutoff, captioned and ranged for it.
    assert box.value() == cutoffs.get_thresh_frac_on(ctx)
    assert (box.minimum(), box.maximum(), box.decimals()) == (0.0, 1e9, 1)
    assert bound_of(box).label.text() == "ON threshold"
    assert box.toolTip() == csc.ON_INTENSITY_TIP
    assert as_read(row) == f"ON threshold: {cutoffs.get_thresh_frac_on(ctx):g} {inspector_panels.CHEVRON}"

    # Editing the box writes the cutoff, through the one write path (which picks the cutoff by the Property). The
    # minimal shell has no Cell Gating tab for the real write to go through, so the write is recorded.
    writes = []
    monkeypatch.setattr(csc, "set_on_cutoff", lambda c, value, channel=None: writes.append((c, value, channel)))
    box.setValue(123.0)
    assert writes == [(ctx, 123.0, None)]

    # Leaving the page deletes it: the inspector owned it.
    svc.pop(ctx)
    qtbot.waitUntil(lambda: not shiboken6.isValid(box), timeout=2000)
    assert _boxes(window) == []


def test_a_count_property_recaptions_reranges_and_rounds_the_open_box(qtbot, mini_dataset):
    ctx, _window, row = _line_page_with_the_row(qtbot, mini_dataset)
    panel = inspector_panels.panel_of(row)
    box = spec_widget(_press(ctx, row), SPEC_ID)
    assert (box.minimum(), box.decimals()) == (0.0, 1)

    # A spot-count Property: the refresh ``set_active_metric`` runs.
    ctx.state.channel.active_metric = "smfish_count"
    csc.refresh_thresh_frac_quick_edit(ctx)
    assert bound_of(box).label.text() == "ON spots"
    assert box.minimum() == -1.0 and box.decimals() == 0
    assert box.value() == cutoffs.get_thresh_count_on(ctx) == -1.0, "the count cutoff's -1 was clamped"
    assert box.toolTip() == csc.ON_COUNT_TIP
    assert panel.title == "ON spots" and as_read(row) == f"ON spots: -1 {inspector_panels.CHEVRON}"

    # And back to an intensity Property.
    ctx.state.channel.active_metric = "mean_intensity"
    csc.refresh_thresh_frac_quick_edit(ctx)
    assert bound_of(box).label.text() == "ON threshold"
    assert (box.minimum(), box.decimals()) == (0.0, 1)
    assert box.value() == cutoffs.get_thresh_frac_on(ctx)
    assert panel.title == "ON threshold" and as_read(row).startswith("ON threshold: ")
