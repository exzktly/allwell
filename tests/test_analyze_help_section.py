"""Analyze reports the form section the user is working in.

The Analyze pane is one tall scrolling form, not a stack of pages, so the help
drawer cannot ask it "which page are you on". ``current_help_section`` answers
from keyboard focus first, then from scroll position — among sections with any
part on screen, the one whose header is nearest the viewport top.

Both fallbacks in that rule are easy to get subtly wrong, and both wrong
versions look fine in a test that only asks for *a* plausible answer:

* "the last header above the viewport top" names a section several screens out
  of sight once the form is scrolled to its end, because the scrollbar's travel
  is the form's height minus one viewport and every remaining header is then
  *below* the top;
* "the first section with any part on screen" names a section by its last few
  pixels — a tall Channel Tokens still clips the top of the viewport long after
  the user has scrolled past everything it says.

So the assertions here name the section they expect, and the reachability test
demands the *whole* map, not a subset of it.

Driven against a real ``AnalyzeTab``: the mapping from a title to a manual
heading is pure and tested in ``test_help_target_routing.py``; what needs a
live widget is the geometry, which is exactly the part that cannot be reasoned
about from the source.
"""

from __future__ import annotations


from services.input_resolution_service import ZProbe
from tests._remotes import add_remote



import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from ui import help_topics

VIEWPORT_H = 700


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    from ui import theme
    before = app.styleSheet()
    app.setStyleSheet(theme.qss())
    yield app
    app.setStyleSheet(before)        # app-wide: left applied, it changed later tests' layout (phone view's 361 px)


@pytest.fixture(scope="module")
def analyze_tab(qapp):
    from analyze.tab import AnalyzeTab

    tab = AnalyzeTab()
    tab.resize(400, VIEWPORT_H)
    tab.show()
    _settle(qapp)
    yield tab
    # Shown and never closed, this window outlived the file: it stayed the visible top-level under the cursor, and a
    # later file's first window got no Enter event from a pointer move (test_a_double_click_leaves_no_button_down).
    import shiboken6
    tab.close()
    shiboken6.delete(tab)


def _settle(app, n: int = 10) -> None:
    for _ in range(n):
        app.processEvents()


def _expand_every_section(qapp, tab) -> None:
    """Open the collapsed sections — a hidden widget cannot take focus, so the
    focus branch is untestable while its section's body is folded."""
    for card in tab._section_cards.values():
        if not card.isExpanded():
            QTest.mouseClick(card.header(), Qt.LeftButton)     # the header a user clicks
    _settle(qapp)


def _focusable_in(section: QWidget) -> QWidget | None:
    for child in section.findChildren(QWidget):
        if child.isVisible() and child.isEnabled() and child.focusPolicy() != Qt.NoFocus:
            return child
    return None


def _clear_focus(qapp, tab) -> None:
    focus = QApplication.focusWidget()
    if focus is not None:
        focus.clearFocus()
    _settle(qapp, 2)


def _scroll(qapp, tab, value: int) -> int:
    bar = tab._left_sidebar.verticalScrollBar()
    bar.setValue(value)
    _settle(qapp, 3)
    return bar.value()


# ── the record the lookup walks ──────────────────────────────────────────────

def test_every_section_is_recorded(analyze_tab):
    assert set(analyze_tab._section_widgets) == set(help_topics.ANALYZE_SECTION_HELP)


def test_sections_are_recorded_in_build_order(analyze_tab):
    titles = list(analyze_tab._section_widgets)
    # The form asks its questions in the order a run needs the answers, and
    # the manual numbers its Analyze headings to match. Remote options closes
    # the form, beside the Run on selector pinned under it.
    assert titles == ["Data", "Filename schema", "Channels", "Z stack", "Segmentation",
                      "Nanowell array", "Track cells", "Image correction", "Measurements & filters",
                      "Auto-threshold", "Run scope", "Advanced", "Remote options"]


# ── focus wins, and reaches every section ────────────────────────────────────

def test_focus_reaches_every_single_section(qapp, analyze_tab):
    """The whole map, not a subset. Scroll position alone can never name the
    short sections packed into the form's last screenful — they are all on
    screen at once there — so if focus did not reach them, the four manual
    subsections this feature exists to open would be unreachable and a
    subset-style assertion would have called that a pass."""
    # Remote options is on screen only while a remote is chosen. Nanowell array
    # is on screen only for a nanowell plate and Image correction only for a
    # standard one, and Track cells is enabled only for a standard plate on a
    # remote, so each plate type is walked and every section must be reached
    # in one of them.
    add_remote(analyze_tab, "gpu-box")
    analyze_tab._remote_cb.setCurrentIndex(analyze_tab._remote_cb.count() - 1)
    # Z stack is on screen only once the input scan has found stacks: hand the form the scan's answer for a plate of
    # five-plane stacks, as the scan does when the input field names one.
    # The scan's own type, so a field the form starts reading is never missing from a hand-made stand-in.
    analyze_tab._on_z_probe_changed(ZProbe(planes=5, sampled=1, mixed=False, z_step_um=None, z_import="kept"))
    reached = {}
    for nanowell in (True, False):
        analyze_tab._nanowell_cb.setChecked(nanowell)
        _expand_every_section(qapp, analyze_tab)
        for title, section in analyze_tab._section_widgets.items():
            if title in reached or section.isHidden():
                continue
            target = _focusable_in(section)
            if target is None:
                # Disabled in this plate type (Track cells on a nanowell plate):
                # a disabled control cannot take focus, so the section is
                # reached in the other pass, and the assertion below still
                # demands every section be reached.
                continue
            target.setFocus()
            _settle(qapp, 2)
            reached[title] = analyze_tab.current_help_section()
    assert reached == {t: t for t in help_topics.ANALYZE_SECTION_HELP}


def test_focus_outranks_scroll_position(qapp, analyze_tab):
    _expand_every_section(qapp, analyze_tab)
    _scroll(qapp, analyze_tab, 0)
    target = _focusable_in(analyze_tab._section_widgets["Advanced"])
    target.setFocus()
    _settle(qapp, 2)
    assert analyze_tab.current_help_section() == "Advanced"


# ── scroll position, when nothing has focus ──────────────────────────────────

def test_top_of_the_form_reports_the_first_section(qapp, analyze_tab):
    _scroll(qapp, analyze_tab, 0)
    _clear_focus(qapp, analyze_tab)
    assert analyze_tab.current_help_section() == "Data"


def test_a_section_scrolled_past_is_not_reported(qapp, analyze_tab):
    """The defect this replaced: at this scroll Filename Schema still clips the
    top of the viewport by a few dozen pixels, and "the first section with any
    part on screen" named it while Channel Tokens filled the screen."""
    _clear_focus(qapp, analyze_tab)
    top = analyze_tab._section_widgets["Segmentation"]
    form = analyze_tab._left_sidebar.widget()
    wanted = top.mapTo(form, top.rect().topLeft()).y()
    # Land part-way into Channel Tokens: its header is above the viewport top,
    # the previous section's tail is still on screen.
    _scroll(qapp, analyze_tab, wanted + 60)
    assert analyze_tab.current_help_section() == "Segmentation"


def test_bottom_of_the_form_reports_the_section_at_the_top_of_the_screen(qapp, analyze_tab):
    """The other defect: at the end of the form every remaining header sits
    below the viewport top, so "the last header above the top" pointed several
    screens back. The answer has to be a section whose header is on screen, or
    whose body covers the top of it — and the nearest such."""
    _clear_focus(qapp, analyze_tab)
    bar = analyze_tab._left_sidebar.verticalScrollBar()
    _scroll(qapp, analyze_tab, bar.maximum())
    title = analyze_tab.current_help_section()
    assert title, "the bottom of the form reported no section at all"

    viewport = analyze_tab._left_sidebar.viewport()

    def _top(name: str) -> int:
        c = analyze_tab._section_widgets[name]
        return c.mapTo(viewport, c.rect().topLeft()).y()

    chosen = analyze_tab._section_widgets[title]
    assert _top(title) + chosen.height() > 0, f"{title} is entirely above the viewport"
    assert _top(title) < viewport.height(), f"{title} is entirely below the viewport"
    on_screen = [
        name for name, c in analyze_tab._section_widgets.items()
        if c.isVisible()
        and _top(name) + c.height() > 0
        and _top(name) < viewport.height()
    ]
    assert title == min(on_screen, key=lambda n: abs(_top(n))), (
        f"{title} is on screen but not the nearest to its top; "
        f"visible: {[(n, _top(n)) for n in on_screen]}"
    )


def test_every_title_the_scroll_rule_can_report_is_mapped(qapp, analyze_tab):
    """Walk the whole scrollbar and check nothing it reports falls off the map.
    The set it can reach is deliberately *not* asserted to be the whole map —
    the form's last screenful shows several sections at once, and geometry
    cannot separate them. That is what the focus branch above is for."""
    _clear_focus(qapp, analyze_tab)
    bar = analyze_tab._left_sidebar.verticalScrollBar()
    seen = set()
    for value in range(bar.minimum(), bar.maximum() + 1, 40):
        _scroll(qapp, analyze_tab, value)
        title = analyze_tab.current_help_section()
        if title:
            seen.add(title)
    assert seen, "scrolling the form reported no section at all"
    unmapped = sorted(seen - set(help_topics.ANALYZE_SECTION_HELP))
    assert not unmapped, f"reported titles with no help topic: {unmapped}"


def test_a_collapsed_sidebar_reports_nothing(qapp, analyze_tab):
    """Ctrl+B hides the whole form; the drawer should fall back to the Analyze
    overview rather than report whatever was last on screen."""
    _clear_focus(qapp, analyze_tab)
    analyze_tab._left_sidebar.hide()
    _settle(qapp, 2)
    try:
        assert analyze_tab.current_help_section() == ""
    finally:
        analyze_tab._left_sidebar.show()
        _settle(qapp, 2)


def test_the_resume_and_preflight_banners_head_the_form_above_data(analyze_tab):
    """Reported: the Folders section appeared above the sidebar's banners, which it should not. The page's title
    row comes first (the design language's Analyze page, #1375), then the banners (resume and preflight,
    one holder), then Data — still the first section."""
    holder = analyze_tab._preflight_banner.parentWidget()
    assert holder is analyze_tab._resume_banner.parentWidget()
    form = holder.parentWidget().layout()

    def row(widget):
        while widget.parentWidget() is not holder.parentWidget():
            widget = widget.parentWidget()
        return form.indexOf(widget)

    assert row(analyze_tab._open_pinfo_btn) == 0               # the title row, "New run"
    assert row(holder) == 1
    assert row(analyze_tab._section_widgets["Data"]) > row(holder)
    assert row(analyze_tab._section_widgets["Data"]) < row(analyze_tab._section_widgets["Filename schema"])


def test_copy_from_a_run_sits_in_the_title_row_above_the_folder(analyze_tab):
    """Asked for: the shortcut that fills the form from a previous run ("Copy from a run…") above the folder
    selection, since it sets the input folder. The design language puts it in the page's title row, a quiet
    command beside "New run" and Presets (#1375) — which is above the banners too, where the earlier
    request had it just under them; the prototype's order is the later decision."""
    holder = analyze_tab._preflight_banner.parentWidget()
    form = holder.parentWidget().layout()

    def row(widget):
        while widget.parentWidget() is not holder.parentWidget():
            widget = widget.parentWidget()
        return form.indexOf(widget)

    assert row(analyze_tab._open_pinfo_btn) < row(holder) < row(analyze_tab._section_widgets["Data"])
    assert analyze_tab._open_pinfo_btn.text() == "Copy from a run…"
    assert analyze_tab._open_pinfo_btn.property("variant") == "quiet"
