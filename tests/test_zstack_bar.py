"""The Z bar and the scrubber it is built from: the ends clamp, a step enters One plane, the keys are page-scoped,
Shift+wheel scrubs on either delta axis, a run of steps is throttled, and Tracking's frame bar still steps.

The bar is driven through its own controls (keys, wheel events, the combo, the chevrons) and its answer is read where the
rest of the application reads it: ``ctx.state.image_view.z_view`` and the ``viewChosen`` signal. The ctx carries a real
``AppState``, so the shared view is the real one.
"""

from __future__ import annotations

import types
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

from review.core import z_bar_view
from review.core.app_state import AppState
from review.core.z_bar_view import ZBar
from review.domain.z_view import ZView, ragged_text

ROOT = Path(__file__).resolve().parents[1]


def _ctx() -> types.SimpleNamespace:
    return types.SimpleNamespace(state=AppState())


class _Page(QWidget):
    """A page holding a bar and a button that can take the keyboard focus."""

    def __init__(self, qtbot, bar: ZBar | None = None):
        super().__init__()
        qtbot.addWidget(self)
        lay = QVBoxLayout(self)
        self.focus_button = QPushButton("focus", self)
        lay.addWidget(self.focus_button)
        if bar is not None:
            lay.addWidget(bar)
        self.resize(640, 120)

    def show_and_focus(self, qtbot) -> None:
        self.show()
        qtbot.waitExposed(self)
        self.activateWindow()
        self.focus_button.setFocus()
        qtbot.waitUntil(lambda: QApplication.focusWidget() is self.focus_button)


def _bar(qtbot, ctx=None, *, count=11, measured_index=None, **kw):
    ctx = ctx or _ctx()
    bar = ZBar(ctx, **kw)
    bar.set_planes(count, measured_index=measured_index)
    page = _Page(qtbot, bar)
    bar.install_keys(page)
    page.show_and_focus(qtbot)
    return ctx, bar, page


def _wheel(widget, x: int, y: int, modifiers=Qt.NoModifier) -> QWheelEvent:
    ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(x, y), Qt.NoButton, modifiers,
                     Qt.NoScrollPhase, False)
    QApplication.sendEvent(widget, ev)
    return ev


def _shown(bar: ZBar) -> str:
    return bar.scrubber.readout.text()


# ── the ends clamp ──────────────────────────────────────────────────────────────────────────────────────────

def test_the_ends_clamp_and_disable_the_chevron(qtbot):
    ctx, bar, page = _bar(qtbot, count=11)
    sc = bar.scrubber
    assert (_shown(bar), sc.back_button.isEnabled(), sc.forward_button.isEnabled()) == ("1 / 11", False, True)
    QTest.keyClick(page.focus_button, Qt.Key_Comma)                  # a step back at the first plane is nothing
    bar.flush()
    assert ctx.state.image_view.z_view == ZView.MEASURED and bar.view() == ZView.MEASURED
    assert _shown(bar) == "1 / 11"
    for _ in range(10):
        QTest.keyClick(page.focus_button, Qt.Key_Period)
    bar.flush()
    assert (_shown(bar), sc.back_button.isEnabled(), sc.forward_button.isEnabled()) == ("11 / 11", True, False)
    QTest.keyClick(page.focus_button, Qt.Key_Period)                 # past the last plane: no wrap to the first
    bar.flush()
    assert ctx.state.image_view.z_view == ZView("plane", 10) and _shown(bar) == "11 / 11"


# ── Show and the step ───────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("measured_index, after_period", [(None, 1), (3, 4)])
def test_a_step_switches_show_to_one_plane(qtbot, measured_index, after_period):
    """A default (max) run opens at plane 1 and ``.`` reads ``2 / 11``; a ``plane`` run measured at index 3 opens at
    its own plane and ``.`` is plane 5 of 11. A bar that always starts at plane 1, or always at the measured plane,
    fails one of the two."""
    ctx, bar, page = _bar(qtbot, measured_index=measured_index)
    assert bar.show_combo.currentText() == "As measured"
    assert _shown(bar) == f"{(measured_index or 0) + 1} / 11"
    QTest.keyClick(page.focus_button, Qt.Key_Period)
    bar.flush()
    assert _shown(bar) == f"{after_period + 1} / 11"
    assert bar.show_combo.currentText() == "One plane"
    assert ctx.state.image_view.z_view == ZView("plane", after_period)


def test_choosing_as_measured_greys_the_slider_and_keeps_its_position(qtbot):
    ctx, bar, page = _bar(qtbot)
    for _ in range(4):
        QTest.keyClick(page.focus_button, Qt.Key_Period)
    bar.flush()
    assert _shown(bar) == "5 / 11" and bar.scrubber.slider.isEnabled()
    bar.show_combo.setCurrentIndex(bar.show_combo.findText("As measured"))
    assert ctx.state.image_view.z_view == ZView.MEASURED
    assert not bar.scrubber.slider.isEnabled() and _shown(bar) == "5 / 11"
    assert bar.scrubber.forward_button.isEnabled()                    # the chevrons still step
    QTest.keyClick(page.focus_button, Qt.Key_Period)
    bar.flush()
    assert ctx.state.image_view.z_view == ZView("plane", 5) and _shown(bar) == "6 / 11"


def test_a_projection_greys_the_slider_and_is_the_view(qtbot):
    ctx, bar, _page = _bar(qtbot)
    bar.show_combo.setCurrentIndex(bar.show_combo.findText("Max projection"))
    assert ctx.state.image_view.z_view == ZView("max") and not bar.scrubber.slider.isEnabled()
    bar.show_combo.setCurrentIndex(bar.show_combo.findText("Mean projection"))
    assert ctx.state.image_view.z_view == ZView("mean")


def test_another_viewer_choosing_a_plane_moves_this_bar_and_a_dataset_swap_resets_it(qtbot):
    ctx, bar, _page = _bar(qtbot)
    ctx.state.image_view.set_z_view(ZView("plane", 6))
    assert (bar.show_combo.currentText(), _shown(bar)) == ("One plane", "7 / 11")
    ctx.state.image_view.reset_for_new_dataset()              # announces nothing: the host's next field tells the bar
    bar.set_planes(11, measured_index=2)
    assert (_shown(bar), bar.show_combo.currentText(), bar.view()) == ("3 / 11", "As measured", ZView.MEASURED)


def test_a_bar_built_after_a_view_was_chosen_opens_on_it(qtbot):
    ctx = _ctx()
    ctx.state.image_view.set_z_view(ZView("plane", 8))
    _ctx_, bar, _page = _bar(qtbot, ctx)
    assert (bar.show_combo.currentText(), _shown(bar)) == ("One plane", "9 / 11")


def test_a_page_local_bar_does_not_touch_the_shared_view(qtbot):
    heard: list[ZView] = []
    ctx, bar, page = _bar(qtbot, shared=False, on_view=heard.append)
    QTest.keyClick(page.focus_button, Qt.Key_Period)
    bar.flush()
    assert heard == [ZView("plane", 1)] and ctx.state.image_view.z_view == ZView.MEASURED


# ── keys, wheel, throttle ───────────────────────────────────────────────────────────────────────────────────

def test_the_keys_step_only_on_their_page(qtbot):
    ctx, bar, page = _bar(qtbot)
    other = _Page(qtbot)                                              # a second page, no keys installed on it
    other.show_and_focus(qtbot)
    QTest.keyClick(other.focus_button, Qt.Key_Period)
    bar.flush()
    assert ctx.state.image_view.z_view == ZView.MEASURED and _shown(bar) == "1 / 11"
    page.show_and_focus(qtbot)
    QTest.keyClick(page.focus_button, Qt.Key_Period)
    bar.flush()
    assert ctx.state.image_view.z_view == ZView("plane", 1)


@pytest.mark.parametrize("x, y", [(120, 0), (0, 120)])
def test_shift_wheel_reads_both_axes(qtbot, x, y):
    ctx, bar, _page = _bar(qtbot)
    ev = _wheel(bar, x, y, Qt.ShiftModifier)
    assert bar.scrub_from_wheel(ev) is True
    bar.flush()
    assert ctx.state.image_view.z_view == ZView("plane", 1)
    ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(-x, -y), Qt.NoButton, Qt.ShiftModifier,
                     Qt.NoScrollPhase, False)
    assert bar.scrub_from_wheel(ev) is True
    bar.flush()
    assert ctx.state.image_view.z_view == ZView("plane", 0)


def test_a_wheel_without_shift_is_left_to_the_host(qtbot):
    ctx, bar, _page = _bar(qtbot)
    ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.NoModifier,
                     Qt.NoScrollPhase, False)
    assert bar.scrub_from_wheel(ev) is False
    bar.flush()
    assert ctx.state.image_view.z_view == ZView.MEASURED


def test_the_wheel_over_the_slider_is_one_plane_a_notch(qtbot):
    """QSlider's own wheel moves three single-steps a notch; the bar takes one plane."""
    ctx, bar, _page = _bar(qtbot)
    bar.show_combo.setCurrentIndex(bar.show_combo.findText("One plane"))
    _wheel(bar.scrubber.slider, 0, 120)
    bar.flush()
    assert ctx.state.image_view.z_view == ZView("plane", 1)
    _wheel(bar.scrubber.slider, -120, 0)
    bar.flush()
    assert ctx.state.image_view.z_view == ZView("plane", 2)


def test_steps_are_throttled(qtbot):
    ctx, bar, page = _bar(qtbot)
    chosen: list[ZView] = []
    bar.viewChosen.connect(chosen.append)
    for _ in range(10):
        QTest.keyClick(page.focus_button, Qt.Key_Period)
    assert _shown(bar) == "11 / 11", "the readout follows every step at once"
    assert chosen == [] and ctx.state.image_view.z_view == ZView.MEASURED, "the choice waits for the throttle"
    qtbot.waitUntil(lambda: bool(chosen), timeout=2000)
    qtbot.wait(2 * z_bar_view.THROTTLE_MS)
    assert chosen == [ZView("plane", 10)]
    assert ctx.state.image_view.z_view == ZView("plane", 10)


def test_a_held_key_commits_while_it_is_held(qtbot):
    """A throttle commits during continuous stepping; a debounce would wait for it to stop."""
    ctx, bar, page = _bar(qtbot, count=21)
    chosen: list[ZView] = []
    bar.viewChosen.connect(chosen.append)
    for _ in range(8):                                                # 8 steps, 40 ms apart: 320 ms of stepping
        QTest.keyClick(page.focus_button, Qt.Key_Period)
        qtbot.wait(40)
    assert len(chosen) >= 2, chosen
    assert chosen[-1] != chosen[0] and chosen[-1].plane_index > chosen[0].plane_index
    qtbot.wait(2 * z_bar_view.THROTTLE_MS)
    assert chosen[-1] == ZView("plane", 8) and ctx.state.image_view.z_view == ZView("plane", 8)


def test_releasing_the_slider_chooses_at_once(qtbot):
    ctx, bar, _page = _bar(qtbot)
    bar.show_combo.setCurrentIndex(bar.show_combo.findText("One plane"))
    bar.scrubber.slider.setValue(6)                                   # a drag in progress: the choice waits
    assert ctx.state.image_view.z_view == ZView("plane", 0)
    bar.scrubber.slider.sliderReleased.emit()
    assert ctx.state.image_view.z_view == ZView("plane", 6)


def test_set_view_shows_and_chooses(qtbot):
    heard: list[ZView] = []
    ctx, bar, _page = _bar(qtbot, shared=False, on_view=heard.append)
    bar.set_view(ZView("plane", 4))
    assert (_shown(bar), bar.show_combo.currentText(), heard) == ("5 / 11", "One plane", [ZView("plane", 4)])
    bar.set_view(ZView("mean"))
    assert (bar.show_combo.currentText(), heard[-1]) == ("Mean projection", ZView("mean"))


def test_the_slider_wheel_follows_qsliders_signs(qtbot):
    """Vertical up is forward, horizontal is the other way (-x), natural scrolling (inverted) flips, one plane a notch."""
    ctx, bar, _page = _bar(qtbot, count=11)
    bar.show_combo.setCurrentIndex(bar.show_combo.findText("One plane"))
    bar.set_view(ZView("plane", 5))

    def notch(x, y, inverted=False):
        ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(x, y), Qt.NoButton, Qt.NoModifier,
                         Qt.NoScrollPhase, inverted)
        QApplication.sendEvent(bar.scrubber.slider, ev)
        bar.flush()
        return ctx.state.image_view.z_view.plane_index

    assert notch(0, 120) == 6
    assert notch(0, -120) == 5
    assert notch(120, 0) == 4
    assert notch(-120, 0) == 5
    assert notch(0, 120, True) == 4


def test_an_unavailable_bar_keeps_its_reason_when_another_viewer_changes_the_view(qtbot):
    for later in (ZView("max"), ZView("plane", 3)):
        ctx, bar, _page = _bar(qtbot)
        bar.set_unavailable(z_bar_view.ONE_PLANE)
        ctx.state.image_view.set_z_view(later)
        for w in (bar, bar.show_combo, bar.scrubber.back_button, bar.scrubber.forward_button, bar.scrubber.slider):
            assert w.toolTip() == z_bar_view.ONE_PLANE, (later, w)
        assert not bar.isEnabled()
        bar.set_planes(11)
        assert bar.scrubber.back_button.toolTip().startswith("Previous plane") and bar.show_combo.toolTip() == ""


def test_the_readout_is_in_the_secondary_ink_until_its_choice_is_made(qtbot):
    _ctx_, bar, page = _bar(qtbot)
    QTest.keyClick(page.focus_button, Qt.Key_Period)
    assert bar.scrubber.readout.property("unset") is True
    bar.flush()
    assert not bar.scrubber.readout.property("unset")
    bar.set_loading(True)
    assert bar.scrubber.readout.property("unset") is True and not bar._loading_label.isHidden()
    assert bar._loading_label.text() == "Loading planes…"
    bar.set_loading(False)
    assert not bar.scrubber.readout.property("unset") and bar._loading_label.isHidden()


# ── the readout does not move the slider ────────────────────────────────────────────────────────────────────

def test_the_readout_width_is_pinned_to_the_widest(qtbot):
    ctx, bar, page = _bar(qtbot, count=11)
    sc = bar.scrubber
    widest = sc.readout.fontMetrics().horizontalAdvance("88 / 88")
    assert sc.readout.minimumWidth() >= widest, "pinned to the widest text, measured in the font in use"
    for _ in range(8):
        QTest.keyClick(page.focus_button, Qt.Key_Period)
    bar.flush()
    qtbot.wait(20)
    assert _shown(bar) == "9 / 11"
    before = sc.slider.geometry().left()
    QTest.keyClick(page.focus_button, Qt.Key_Period)
    bar.flush()
    qtbot.wait(20)
    assert _shown(bar) == "10 / 11"
    assert sc.slider.geometry().left() == before


# ── ragged depth, availability ──────────────────────────────────────────────────────────────────────────────

def test_a_shallower_channel_clamps_the_readout_and_leaves_the_view(qtbot):
    ctx, bar, _page = _bar(qtbot)
    ctx.state.image_view.set_z_view(ZView("plane", 8))
    assert _shown(bar) == "9 / 11"
    bar.set_planes(7)
    assert _shown(bar) == "7 / 7" and not bar.scrubber.forward_button.isEnabled()
    assert ctx.state.image_view.z_view == ZView("plane", 8), "the view is the user's; the host draws the placeholder"
    assert ragged_text(9, "GFP", 7) == "(no plane 9 · GFP has 7)"


def test_unavailable_says_why(qtbot):
    ctx, bar, page = _bar(qtbot)
    for reason in (z_bar_view.ONE_PLANE, z_bar_view.NEEDS_IN_FOLDER):
        bar.set_unavailable(reason)
        assert reason in ("This field has one plane.", "Planes need the dataset's in/ folder.")
        assert not bar.isEnabled() and bar.unavailable_reason() == reason
        for w in (bar, bar.show_combo, bar.scrubber.back_button, bar.scrubber.forward_button, bar.scrubber.slider):
            assert w.toolTip() == reason
        QTest.keyClick(page.focus_button, Qt.Key_Period)               # a disabled bar does not step
        bar.flush()
        assert ctx.state.image_view.z_view == ZView.MEASURED
    bar.set_planes(11)
    assert bar.isEnabled() and bar.show_combo.toolTip() == "" and bar.scrubber.back_button.toolTip().startswith("Previous plane")


# ── Tracking's frame bar is built on the same parts ─────────────────────────────────────────────────────────

def test_tracking_frame_bar_keeps_the_sliders_own_wheel(qtbot):
    """What the frame slider did with a wheel notch before the scrubber: three frames, Qt's signs. Measured on the
    pre-extraction code at frame 5 of 12."""
    from review.features.tracking.editor_frame_bar_view import FrameBar

    def after(x, y, inverted=False):
        fb = FrameBar()
        qtbot.addWidget(fb)
        fb.resize(500, 40)
        fb.show()
        fb.set_position(5, 12, "05h00m")
        chosen: list[int] = []
        fb.positionChosen.connect(chosen.append)
        ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(x, y), Qt.NoButton, Qt.NoModifier,
                         Qt.NoScrollPhase, inverted)
        QApplication.sendEvent(fb.slider, ev)
        return chosen

    assert after(0, 120) == [8]
    assert after(120, 0) == [2]
    assert after(-120, 0) == [8]
    assert after(0, 120, True) == [2]
    assert after(0, 40) == [6]


def test_tracking_frame_bar_still_steps(qtbot):
    from review.features.tracking.editor_frame_bar_view import FrameBar, readout_words

    fb = FrameBar()
    qtbot.addWidget(fb)
    assert fb.back_button is fb.scrubber.back_button and fb.slider is fb.scrubber.slider
    steps, chosen = [], []
    fb.stepRequested.connect(steps.append)
    fb.positionChosen.connect(chosen.append)
    fb.set_position(0, 12, "00h00m")
    assert (fb.back_button.isEnabled(), fb.forward_button.isEnabled()) == (False, True)
    fb.forward_button.click()
    fb.set_position(11, 12, "11h00m")
    assert (fb.back_button.isEnabled(), fb.forward_button.isEnabled()) == (True, False)
    fb.back_button.click()
    fb.slider.setValue(4)
    assert steps == [1, -1] and chosen == [4]
    assert fb.readout_text() == readout_words(11, 12, "11h00m")


def test_the_frame_bar_keeps_no_readout_pinning_of_its_own():
    """The digit-pinning moved into the scrubber; a copy left in Tracking would be two of them."""
    text = (ROOT / "review/features/tracking/editor_frame_bar_view.py").read_text()
    assert "re.sub" not in text
