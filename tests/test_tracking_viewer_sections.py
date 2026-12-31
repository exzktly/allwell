"""The track viewer's folding parts, *Frames*, *Relatives* and *Go to*: folded and opened by pressing their headers."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from tests.test_tracking_viewer import _focus, _focus_viewer, _open, _tab_stops, worker  # noqa: F401 — a fixture

pytest.importorskip("tifffile")

NAMES = ("frames", "relatives", "goto")


@pytest.fixture(autouse=True)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield
    track_store.clear_memo()


@pytest.fixture
def phone():
    from tests.test_tracking_viewer import phone as fixture

    yield from fixture.__wrapped__()


def _press(viewer, name: str) -> None:
    QTest.mouseClick(viewer._sections[name].header(), Qt.LeftButton)


def _parts(ctx, viewer) -> dict:
    """What each section holds, one widget each."""
    return {"frames": [viewer._thumbs[0], viewer._scroll],
            "relatives": [viewer.relative_cards()[0], viewer._relatives_note],
            "goto": [ctx.widgets.get("_tr_viewer_edit_btn"), viewer._open_btn]}       # Pop out may be in the ⋯


def _open_names(viewer) -> list[str]:
    return [n for n in NAMES if viewer._sections[n].isExpanded()]


def test_the_three_sections_start_open_under_their_names_and_each_header_folds_and_opens_its_own(qtbot, tmp_path):
    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    assert [viewer._sections[n].titleText() for n in NAMES] == ["Frames", "Relatives", "Go to"]
    assert [viewer._sections[n].header().accessibleName() for n in NAMES] == ["Frames", "Relatives", "Go to"]
    assert _open_names(viewer) == list(NAMES) and st.film_folded == set()
    assert {viewer._sections[n].property("level") for n in NAMES} == {"group"}       # ranked below the track's heading
    parts = _parts(ctx, viewer)
    assert [(n, k) for n, ws in parts.items() for k, w in enumerate(ws) if not w.isVisibleTo(viewer)] == []
    for name in NAMES:
        _press(viewer, name)
        assert st.film_folded == {name}
        for other, widgets in parts.items():
            assert [w.isVisibleTo(viewer) for w in widgets] == [other != name] * len(widgets), (name, other)
        _press(viewer, name)
        assert st.film_folded == set() and all(w.isVisibleTo(viewer) for ws in parts.values() for w in ws)


@pytest.mark.parametrize("key", [Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter])
def test_a_header_reached_by_tab_is_pressed_by_the_keyboard_and_does_not_start_the_player(qtbot, tmp_path, key):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    header = viewer._sections["frames"].header()
    assert header in _tab_stops(viewer) and header.focusPolicy() == Qt.TabFocus
    header.setFocus(Qt.TabFocusReason)
    QTest.keyClick(header, key)
    assert not viewer._sections["frames"].isExpanded() and not viewer._timer.isActive()
    assert viewer._thumbs[0] not in _tab_stops(viewer)                      # Tab passes over what is folded
    QTest.keyClick(header, key)
    assert viewer._sections["frames"].isExpanded() and viewer._thumbs[0] in _tab_stops(viewer)


def test_holding_a_key_presses_a_header_once_and_another_key_is_the_viewers(qtbot, tmp_path):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    header = viewer._sections["frames"].header()
    QApplication.sendEvent(header, QKeyEvent(QEvent.KeyPress, Qt.Key_Space, Qt.NoModifier, " ", True))
    assert viewer._sections["frames"].isExpanded()                           # a repeat presses nothing
    QTest.keyClick(header, Qt.Key_Right)
    assert viewer.position() == 1                                            # the arrows still step from a header


def test_a_focused_header_shows_a_ring_and_takes_no_more_room_for_it(qtbot, tmp_path):
    from ui import theme

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    viewer.setStyleSheet(theme.qss())
    viewer.show()
    viewer.activateWindow()
    header = viewer._sections["goto"].header()

    def edge():
        return header.grab().toImage().pixelColor(header.width() // 2, 0).name()

    resting, height = edge(), header.sizeHint().height()
    header.setFocus(Qt.TabFocusReason)
    qtbot.waitUntil(header.hasFocus, timeout=2000)
    assert edge() == theme.Colors.accent.lower() != resting
    assert header.sizeHint().height() == height


def test_a_fold_is_kept_through_other_tracks_and_a_track_without_relatives_has_no_section(qtbot, tmp_path):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _press(viewer, "relatives")
    _press(viewer, "goto")
    assert _focus(qtbot, ctx, "A01", 1, frames=12) is viewer                  # neither parent nor daughters
    section = viewer._sections["relatives"]
    assert not section.isVisibleTo(viewer) and section.header() not in _tab_stops(viewer)
    assert _open_names(viewer) == ["frames"]
    _focus(qtbot, ctx, "A01", 7, frames=8)
    assert section.isVisibleTo(viewer) and not section.isExpanded()
    assert not viewer.relative_cards()[0].isVisibleTo(viewer)
    _press(viewer, "relatives")
    assert viewer.relative_cards()[0].isVisibleTo(viewer) and viewer._relatives_note.isVisibleTo(viewer)
    assert _open_names(viewer) == ["frames", "relatives"]


def test_a_fold_is_kept_through_the_pop_out_and_the_phone_layout(qtbot, tmp_path, phone):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _press(viewer, "frames")
    viewer._pop_btn.click()
    assert viewer.popped_out() and _open_names(viewer) == ["relatives", "goto"]
    viewer._popout.close()
    assert not viewer.popped_out() and _open_names(viewer) == ["relatives", "goto"]
    for on in (True, False):
        phone.set_on(on)
        qtbot.wait(50)
        assert _open_names(viewer) == ["relatives", "goto"] and not viewer._thumbs[0].isVisibleTo(viewer)


def test_a_viewer_built_later_starts_as_the_last_was_left_and_the_folds_are_not_saved(qtbot, tmp_path):
    from review.features.tracking.state import TrackingState
    from review.features.tracking.viewer_view import TrackViewer

    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    _press(viewer, "goto")
    st.adopt(TrackingState())                                                # another dataset's settings
    assert st.film_folded == {"goto"} and "film_folded" not in st.to_config()
    again = TrackViewer(ctx.window, ctx)
    qtbot.addWidget(again)
    assert _open_names(again) == ["frames", "relatives"]
    again.hide()


def _on_its_own(qtbot, viewer, width: int = 300):
    """*viewer* on show in a window of the test's, once the switch of layout has settled: a switch takes the viewer back
    from where it was and hides it a few turns of the event loop later, and a hidden widget is not resized."""
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    qtbot.wait(200)
    holder = QWidget()
    qtbot.addWidget(holder)
    lay = QVBoxLayout(holder)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(viewer)
    holder.resize(width, 1400)
    holder.show()
    viewer.show()
    qtbot.wait(100)
    assert viewer.isVisible()
    return holder


def _rows_needed(viewer) -> int:
    return len({t.y() for t in viewer._thumbs})


@pytest.mark.parametrize("phone_on", [False, True])
def test_folded_frames_still_step_and_open_on_the_thumbnails_of_where_the_player_is(qtbot, tmp_path, phone, phone_on):
    ctx, st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    phone.set_on(phone_on)
    holder = _on_its_own(qtbot, viewer)                 # noqa: F841 — kept, or the window and the viewer go
    _press(viewer, "frames")
    _focus(qtbot, ctx, "A01", 1, frames=12)                                   # thumbnails made while folded
    viewer._fwd_btn.click()
    assert viewer.position() == 1 and st.frame == viewer._timepoints[1]
    viewer.set_position(11)
    _press(viewer, "frames")
    last = viewer._thumbs[11]
    viewport = viewer._scroll.viewport()
    assert viewer.isVisible()
    def settled() -> bool:
        if not viewport.rect().contains(last.rect().translated(last.mapTo(viewport, QPoint(0, 0)))):
            return False
        if phone_on:
            return True
        rows = _rows_needed(viewer)                                        # at the desk the sheet takes its rows
        return rows > 1 and viewport.height() >= rows * last.height()

    # The strip is laid out over a few turns of the event loop (about 0.1 s here), so it is waited for.
    qtbot.waitUntil(settled, timeout=3000)
    assert last.property("current") and not last.icon().isNull()


def test_folding_and_opening_starts_no_load_and_the_load_goes_on(qtbot, tmp_path, worker):
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus_viewer(ctx, 1)
    jobs, request = len(worker), viewer._request
    for name in ("frames", "frames", "goto", "goto"):
        _press(viewer, name)
    assert len(worker) == jobs and viewer._request == request


def test_with_all_three_open_nothing_is_wider_than_the_narrowest_inspector(qtbot, tmp_path):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.core.inspector_service import MIN_WIDTH
    from ui import theme

    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 6, frames=4)
    holder = QWidget()
    qtbot.addWidget(holder)
    holder.setStyleSheet(theme.qss())
    lay = QVBoxLayout(holder)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(viewer)
    holder.resize(MIN_WIDTH, 1400)
    holder.show()
    viewer.show()
    qtbot.wait(100)
    assert _open_names(viewer) == list(NAMES)
    assert viewer.minimumSizeHint().width() <= MIN_WIDTH == viewer.width()
    for name in NAMES:
        section = viewer._sections[name]
        over = [w for w in section.body().findChildren(QWidget)
                if w.isVisibleTo(viewer) and not viewer._scroll.isAncestorOf(w)
                and w.mapTo(viewer, w.rect().topRight()).x() >= MIN_WIDTH]
        assert not over, (name, over)


@pytest.mark.parametrize("phone_on", [False, True])
@pytest.mark.parametrize("track", [1, 6])
def test_frames_stepped_while_folded_open_on_the_frame_on_show(qtbot, tmp_path, phone, phone_on, track, monkeypatch):
    from review.features.tracking import viewer_view

    monkeypatch.setattr(viewer_view, "STRIP_ROWS", 1)                        # the desk's sheet scrolls after one row
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", track, frames={1: 12, 6: 4}[track])
    phone.set_on(phone_on)
    holder = _on_its_own(qtbot, viewer)                 # noqa: F841 — kept, or the window and the viewer go
    _press(viewer, "frames")
    viewer.set_position(len(viewer._frames) - 1)
    qtbot.wait(50)
    _press(viewer, "frames")
    qtbot.wait(100)
    last, viewport = viewer._thumbs[-1], viewer._scroll.viewport()
    assert viewport.rect().contains(last.mapTo(viewport, QPoint(last.width() // 2, last.height() // 2)))


def _keys_on_a_switch_in_the_header(qtbot, section) -> list[bool]:
    """Return, Enter and Space pressed on a switch in *section*'s header: whether the section was open after each."""
    from widgets.toggle_switch import ToggleSwitch

    switch = ToggleSwitch()
    section.addHeaderWidget(switch)
    section.show()
    switch.setFocus()
    qtbot.waitUntil(switch.hasFocus, timeout=2000)
    seen = []
    for key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
        QTest.keyClick(switch, key)
        seen.append(section.isExpanded())
    return seen


@pytest.mark.parametrize("opted_in", [False, True])
def test_a_key_that_a_control_in_a_header_ignores_does_not_fold_the_section(qtbot, opted_in):
    from widgets.collapsible_section import CollapsibleSection

    section = CollapsibleSection("Auto-threshold", animated=False)
    qtbot.addWidget(section)
    if opted_in:
        section.takeKeyboard()
    assert _keys_on_a_switch_in_the_header(qtbot, section) == [True, True, True]


def test_a_section_that_did_not_opt_in_keeps_its_header_out_of_the_keyboard(qtbot):
    from widgets.collapsible_section import CollapsibleSection

    section = CollapsibleSection("Auto-threshold", animated=False)
    qtbot.addWidget(section)
    header = section.header()
    assert header.focusPolicy() == Qt.NoFocus and header.property("keyboard") is None
    section.show()
    header.setFocus()                                   # given the focus by hand, it still folds on no key
    qtbot.waitUntil(header.hasFocus, timeout=2000)
    for key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
        QTest.keyClick(header, key)
        assert section.isExpanded()


# The two widths are ones where leaving out the section's margins (312) or the scroll bar (280) changes the answer.
@pytest.mark.parametrize(("rows", "narrow"), [(1, 280), (6, 312)])
def test_page_down_steps_by_the_row_of_the_width_on_show_while_frames_is_folded(qtbot, tmp_path, monkeypatch, rows, narrow):
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from review.features.tracking import viewer_view

    monkeypatch.setattr(viewer_view, "STRIP_ROWS", rows)                  # one row: the open sheet has a scroll bar
    ctx, _st, _ds = _open(qtbot, tmp_path)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)
    holder = QWidget()
    qtbot.addWidget(holder)
    lay = QVBoxLayout(holder)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(viewer)
    holder.resize(640, 1400)
    holder.show()
    viewer.show()
    qtbot.wait(100)
    wide = viewer._per_row()
    _press(viewer, "frames")
    holder.resize(narrow, 1400)
    qtbot.wait(100)
    viewer.set_position(0)
    QTest.keyClick(viewer, Qt.Key_PageDown)
    landed = viewer.position()
    _press(viewer, "frames")

    def first_row() -> int:
        return sum(t.y() == viewer._thumbs[0].y() for t in viewer._thumbs)

    # The strip is laid out over a few turns of the event loop, first without its scroll bar, so it is waited for.
    bar = viewer._scroll.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.isVisible() == (rows == 1) and first_row() < len(viewer._thumbs)
                    and first_row() == viewer._scroll.viewport().width() // (viewer._thumbs[0].width() + viewer_view._STRIP_GAP),
                    timeout=3000)
    shown = first_row()
    assert landed == shown < wide, (landed, shown, wide)
    assert viewer._per_row() == shown
