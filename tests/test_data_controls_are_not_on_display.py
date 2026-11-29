"""A control that changes what is computed sits on the inspector's Data side.

Review's inspector splits a page's controls three ways (``review/core/
inspector_panels.py``): **Data** — which cells or wells are counted and the
numbers computed from them, which is the band itself and the band's
``tab="data"`` panels; **Display** — how those numbers are shown, the page's
root Display panel and its rows; **Style** — the figure's export look.

The pages placed controls by feel, and several that change the numbers sat on
Display: the error band's statistic and its replicate unit on four plot pages,
the Bar tab's replicate pooling, the Heat Map's replicate-set average, the cell
scatter's gate filter, and the image stage on two image pages. Each of those is
listed below with the reason it is Data, and each page is built through the
registry's own builder so the check sees the widget where the app puts it.

The wrong implementation each case rejects: the control built back into the
page's Display panel, which is exactly where every one of them used to be.
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QToolButton, QWidget

from review.core import inspector_panels as panels
from review.core import inspector_service as svc
from tests._minimal_shell import build_page

#: page -> ``(widget key, why it is a Data control)``. A key is a widget
#: registry key; ``"sem"`` / ``"fov"`` mean every button of that shared toggle
#: bank the page built; ``"panel:<key>"`` is the row of a page built for the
#: inspector when it opens (``inspector_panels.make_spec_panel``), whose control
#: does not exist until then, so the row's own panel is what is checked.
DATA_CONTROLS: dict[str, list[tuple[str, str]]] = {
    "Bar Plots": [
        ("_bar_pool_reps_btn", "pooling a replicate set's wells changes each column's number"),
        ("sem", "the error band's statistic is computed, not drawn"),
        ("fov", "the replicate unit changes the spread"),
    ],
    "Line Graphs": [("sem", "the error band's statistic"), ("fov", "the replicate unit")],
    "Response Curves": [("sem", "the error bars' statistic"), ("fov", "the replicate unit")],
    "Scatter Plot": [
        ("sem", "the aggregate points' error bars"),
        ("_scatter_apply_gates_btn", "keeps only the gated cells: a subset of the cloud"),
    ],
    "Heat Map": [
        ("_heatmap_repset_avg_cb", "replaces each well's value with its replicate set's average"),
        ("sem", "the statistic of the ± the grid prints"),
        ("fov", "the replicate unit of that ±"),
    ],
    "Cell Browser": [("_cell_browser_source_seg", "which image the crops are cut from")],
    "Segmentation": [("panel:_review_image_stage_btn", "which stage of the image is shown")],
}


def _targets(ctx, key: str) -> list[QWidget]:
    if key == "sem":
        return [b for b in (ctx.runtime.sem.btns or [])]
    if key == "fov":
        return [b for b in (ctx.runtime.fov.btns or [])]
    widget = ctx.widgets.get_or_none(key)
    return [widget] if widget is not None else []


def _panels_by_content(window) -> dict[int, panels.Panel]:
    out = {}
    for button in window.findChildren(QToolButton):
        panel = panels.panel_of(button)
        if panel is not None:
            out[id(panel.content)] = panel
    return out


def _owning_panel(widget: QWidget, by_content: dict[int, panels.Panel]) -> panels.Panel | None:
    """The innermost panel *widget* was built into, or ``None`` for a band control.

    A widget inside a panel is that panel's content's descendant; a panel's
    button is a band control even though the content is parented to it, so the
    walk starts at the widget itself rather than at a panel button."""
    node = widget
    while node is not None:
        panel = by_content.get(id(node))
        if panel is not None:
            return panel
        node = node.parentWidget()
    return None


@pytest.mark.parametrize("name", sorted(DATA_CONTROLS))
def test_a_control_that_changes_the_numbers_is_on_the_data_side(name, qtbot, mini_dataset):
    ctx, window, _frame, _bands = build_page(qtbot, name, mini_dataset)
    by_content = _panels_by_content(window)
    for key, why in DATA_CONTROLS[name]:
        if key.startswith("panel:"):
            row = ctx.widgets.get_or_none(key.split(":", 1)[1])
            panel = panels.panel_of(row) if row is not None else None
            assert panel is not None, f"{name}: built no {key!r} — the roster names a row the page no longer has"
            assert panel.tab == "data", (
                f"{name}: {key!r} opens on the {panel.tab} tab ({panel.title!r}), but it is a Data control — {why}")
            continue
        found = _targets(ctx, key)
        assert found, f"{name}: built no {key!r} — the roster names a control the page no longer has"
        for widget in found:
            panel = _owning_panel(widget, by_content)
            assert panel is None or panel.tab == "data", (
                f"{name}: {key!r} is on the {panel.tab} tab ({panel.title!r}), but it is a Data "
                f"control — {why}")


def test_the_statistics_row_reads_the_toggles_it_holds(qtbot, mini_dataset):
    """Pressing the real Statistics button opens it on the Data tab, and
    pressing the SEM/SD toggle inside it changes what the row reads.

    Wrong implementations: a row whose summary is read once at build time (it
    would keep saying ``SEM``), or a panel left on the Display tab."""
    ctx, window, _frame, _bands = build_page(qtbot, "Line Graphs", mini_dataset)
    rows = [b for b in window.findChildren(QToolButton)
            if (p := panels.panel_of(b)) is not None and p.title == "Statistics"]
    assert len(rows) == 1
    row = rows[0]
    before = bool(ctx.state.plot.use_sem)
    assert row.text().startswith(f"Statistics: {'SEM' if before else 'SD'} · ")
    row.click()
    QApplication.processEvents()
    insp = svc.inspector(ctx)
    assert svc.is_open(ctx) and insp.currentTab() == "data"
    assert insp.currentWidget() is panels.panel_of(row).content
    sem = [b for b in ctx.runtime.sem.btns if panels.panel_of(row).content.isAncestorOf(b)]
    assert len(sem) == 1
    # The SEM / SD choice is a segmented control (design language, #1375): choose the other segment.
    sem[0].setCurrentByData(not before)
    QApplication.processEvents()
    assert bool(ctx.state.plot.use_sem) is not before
    assert row.text().startswith(f"Statistics: {'SD' if before else 'SEM'} · "), row.text()
    svc.close(ctx)
