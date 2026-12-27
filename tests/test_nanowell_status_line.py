"""The Nanowells page's status line (``status_view``, the surfaces work): one chip under the figure per
condition that shapes it — Subset, excluded wells, a Distribution window, Cell Gating, a Resolve walk — each opening
the page that owns it, and no line at all when nothing applies.

Driven through the real page builder in the minimal shell of ``test_nanowell_page.py``: conditions are made the way
the page makes them (a drag on the figure, the band's Exclude, the controller's Subset), the chips are pressed, and
what they read and what the inspector shows is read back.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402

from review.core import inspector_service as svc  # noqa: E402
from review.features.nanowell import _anchor_queue as aq  # noqa: E402
from review.features.nanowell.sections_panel import is_offered  # noqa: E402
from review.features.nanowell import _window_controller as wnc  # noqa: E402
from review.features.nanowell import anchor_queue_compute as aqc  # noqa: E402
from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell import subset_compute as ss  # noqa: E402
from tests.test_nanowell_page import _loaded, page  # noqa: E402,F401
from tests.test_nanowell_window_page import _drag, _first_panel  # noqa: E402


def _shown(ctx) -> dict[str, str]:
    """The chips the line offers, by key, with what each reads: on screen, or in its ⋯ menu for want of room."""
    from review.features.nanowell.status_view import CHIPS

    line = ctx.widgets.get("_nw_status_line")
    in_menu = line.hidden_items()
    return {key: ctx.widgets.get(f"_nw_status_{key}").text() for key in CHIPS
            if ctx.widgets.get(f"_nw_status_{key}").isVisibleTo(ctx.window)
            or ctx.widgets.get(f"_nw_status_{key}") in in_menu}


def test_nothing_applies_and_there_is_no_chip_and_no_line_without_details(page, qtbot):  # noqa: F811
    """Nothing narrows the figure: no chip. On the Distribution the line holds Details alone; on a view without
    Details there is no line at all."""
    _loaded(qtbot, page)
    assert _shown(page) == {}
    line = page.widgets.get("_nw_status_line")
    assert [w for w in line.items() if not w.isHidden()] == [page.widgets.get("_nw_details_btn")]
    nwc.set_view(page, "array")
    assert _shown(page) == {}
    assert not line.isVisibleTo(page.window)


def test_an_excluded_well_has_a_chip_whose_menu_brings_it_back(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    nwc.set_well_excluded(page, "A01", True)
    assert _shown(page) == {"excluded": "Excluded: A01"}
    chip = page.widgets.get("_nw_status_excluded")
    assert chip.menu() is page.widgets.get("_nw_excluded_wells_btn").menu()
    restore = next(a for a in chip.menu().actions() if a.text() == "Restore A01")
    restore.trigger()
    assert page.state.feature_slice("nanowell").excluded_wells == []
    assert _shown(page) == {}


def test_the_subset_chip_opens_the_subset_s_conditions(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    nwc.set_subset(page, ss.Subset((ss.Condition("n0", "ge", 1),)))
    st = page.state.feature_slice("nanowell")
    assert _shown(page) == {"subset": f"Subset: {st.subset.label()} ›"}
    qtbot.mouseClick(page.widgets.get("_nw_status_subset"), Qt.LeftButton)
    from review.core import inspector_panels as panels

    conditions = panels.panel_of(page.widgets.get("_nw_subset_edit_btn")).content
    assert svc.is_showing(page, conditions)


def test_a_window_drawn_opens_its_page_and_clearing_it_leaves_it(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    _drag(page, _first_panel(page), (-0.4, 1.5), (1.4, 4.5))
    st = page.state.feature_slice("nanowell")
    window = wnc.current(st)[0]
    assert _shown(page) == {"window": f"Window: {window.lo:.3g}–{window.hi:.3g} ›"}
    strip = page.widgets.get("_nw_window_label").parentWidget()
    # Drawn just now: its page opens unasked, as the strip appeared, holding the sentence and the fields.
    assert svc.is_showing(page, strip) and page.widgets.get("_nw_window_lo").isVisibleTo(page.window)
    svc.pop(page)
    assert not svc.is_showing(page, strip)
    qtbot.mouseClick(page.widgets.get("_nw_status_window"), Qt.LeftButton)       # the chip opens it again
    assert svc.is_showing(page, strip)
    qtbot.mouseClick(page.widgets.get("_nw_window_clear_btn"), Qt.LeftButton)
    assert _shown(page) == {} and not svc.is_showing(page, strip)


def test_cell_gating_has_a_chip_that_opens_cell_gating(page, qtbot, monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    _loaded(qtbot, page)
    st = page.state.feature_slice("nanowell")
    st.gate = SimpleNamespace(excluded=1204, fields=(), cells=5000, unread=())
    page.widgets.get("_nw_status_refresh")()
    assert _shown(page) == {"gates": "Cell Gating: 1,204 cells left out ›"}
    asked = []
    monkeypatch.setattr(page.features, "query", lambda name, *a, **k: asked.append(name))
    qtbot.mouseClick(page.widgets.get("_nw_status_gates"), Qt.LeftButton)
    assert asked == ["cell_gating.show"]
    nwc.set_view(page, "qc")                                     # QC draws no nanowell's value: gating changes nothing
    assert "gates" not in _shown(page)


def test_a_walk_has_a_chip_and_opens_its_guide_and_ending_it_leaves_the_page(page, qtbot):  # noqa: F811
    _loaded(qtbot, page)
    st = page.state.feature_slice("nanowell")
    queue = aqc.AnchorQueue([aqc.QueueItem("A01", "t_a"), aqc.QueueItem("A01", "t_c")], index=0,
                            data_dir=str(page.state.dataset.data_dir))
    st.anchor_queue = queue
    nwc.set_view(page, aq.current_view(page))
    page.widgets.get("_nw_refresh_controls")()
    assert _shown(page) == {"walk": f"Resolve: {queue.position_text()} ›"}
    guide = page.widgets.get("_nw_resolve_guide")
    assert svc.is_showing(page, guide) and page.widgets.get("_nw_resolve_problem").isVisibleTo(page.window)
    # Back, Skip and Stop stay on the band, in the Well's place, with their keys, and are on the page as well.
    assert is_offered(page, page.widgets.get("_nw_queue_skip_btn"))
    assert not page.widgets.get("_nw_resolve_back_btn").isEnabled()           # nothing before the first timepoint
    qtbot.mouseClick(page.widgets.get("_nw_resolve_skip_btn"), Qt.LeftButton)
    assert queue.index == 1 and page.widgets.get("_nw_resolve_back_btn").isEnabled()
    assert page.widgets.get("_nw_status_walk").text() == f"Resolve: {queue.position_text()} ›"
    # Going to another view ends the walk (``_anchor_queue``): its chip goes and its page is left.
    nwc.set_view(page, "trajectories" if aq.current_view(page) != "trajectories" else "distribution")
    assert aq.active_queue(page) is None
    assert _shown(page) == {} and not svc.is_showing(page, guide)


def test_narrow_the_line_stays_one_line_and_details_stays_on_it(page, qtbot):  # noqa: F811
    """Reported: on a phone the chips (Subset, Excluded, Cell Gating …) stacked two lines deep under the figure over
    the Details line, and took a quarter of the screen from the data. Narrow, the line is one line: the chips that do
    not fit go into its ⋯ menu, and Details, its last item, stays."""
    from PySide6.QtWidgets import QApplication

    _loaded(qtbot, page)
    nwc.set_subset(page, ss.Subset((ss.Condition("n0", "ge", 1),)))
    nwc.set_well_excluded(page, "A01", True)
    assert set(_shown(page)) == {"subset", "excluded"}
    line = page.widgets.get("_nw_status_line")
    details = page.widgets.get("_nw_details_btn")
    line.parentWidget().setFixedWidth(260)
    for _ in range(5):
        QApplication.processEvents()
    line.fit()
    shown = [w for w in [*line.items(), line.more] if not w.isHidden()]
    # One line: every shown item's centre within half an item's height of the first's. Buttons of different heights
    # are centred on the line, a pixel apart under some fonts (CI's DejaVu Sans): a second line is a whole item lower.
    centres = [w.geometry().center().y() for w in shown]
    assert max(centres) - min(centres) < min(w.height() for w in shown) // 2, "the line is on more than one line"
    assert not details.isHidden() and line.hidden_items(), "nothing went into the ⋯ menu at 260 px"
    assert set(_shown(page)) == {"subset", "excluded"}, "a chip that went into the menu was lost"


def test_narrow_the_subset_chip_outlasts_details_and_reads_short(page, qtbot):  # noqa: F811
    """Design review D5: on a phone's strip the Subset chip was the first thing in the ⋯, so a subset that changes
    every view was out of sight. It is the last to leave now — after Excluded, after Details — reading "Subset ›" before
    it goes, and its whole label comes back with the room. Wrong implementations: the chip kept but cut mid-word, the
    short text left on after widening, or a page that reads the short text as the chip's own."""
    from PySide6.QtWidgets import QApplication

    _loaded(qtbot, page)
    nwc.set_subset(page, ss.Subset((ss.Condition("n0", "ge", 1),)))
    nwc.set_well_excluded(page, "A01", True)
    line = page.widgets.get("_nw_status_line")
    chip = page.widgets.get("_nw_status_subset")
    details = page.widgets.get("_nw_details_btn")
    full = chip.text()

    def at(width):
        line.parentWidget().setFixedWidth(width)
        for _ in range(5):
            QApplication.processEvents()
        line.fit()
        for _ in range(5):
            QApplication.processEvents()

    at(200)
    assert not chip.isHidden() and chip.text() == "Subset ›"
    assert details.isHidden() and page.widgets.get("_nw_status_excluded").isHidden()
    page.widgets.get("_nw_status_refresh")()                 # a refresh reads the chip's own text, not the short one
    for _ in range(5):
        QApplication.processEvents()
    assert chip.text() == "Subset ›" and line.own_text(chip) == full
    at(900)
    assert chip.text() == full and not details.isHidden()
