"""The Z bar: which plane of a Z-stack a viewer shows, as ``[Show ▾] [‹] [›] 6 / 11 ━━●━━``.

It is built from :class:`widgets.step_scrubber.StepScrubber`, the parts the Tracking editor's frame bar is built from, and
adds what only Review knows: the four things to *Show* (**As measured**, **One plane**, **Max projection**, **Mean
projection**), the keys, the throttle, and the reasons it is unavailable.

**What the bar says and does** (the tracker's §6.5):

* Stepping or dragging while *Show* is not *One plane* switches it to *One plane*. A step from *As measured* starts from
  the slider's position, which opens at the plane the run measured for a ``plane`` or ``best_focus`` run (the host passes it
  to :meth:`ZBar.set_planes`) and at plane 1 otherwise. Choosing *As measured* greys the slider and keeps its position;
  the chevrons still step. The slider is greyed under the two projections too: no single plane is shown there.
* The ends clamp and disable their chevron. Nothing wraps.
* ``,`` steps back and ``.`` forward, as shortcuts scoped to the page the host installs them on
  (:meth:`ZBar.install_keys`); Shift + wheel over the image scrubs (:meth:`ZBar.scrub_from_wheel`), reading both delta
  axes. The plain wheel is the host's, and zooms.
* A drag or a run of steps is **throttled**: the readout follows at once, in the secondary ink while a choice is waiting
  for its render, and the choice (``viewChosen``, and the shared Z view of ``ImageViewState``) is made once per
  :data:`THROTTLE_MS` and when the slider is released.
* A channel with fewer planes than the chosen one clamps the *displayed* position; the view is left as chosen and the host
  draws :func:`review.domain.z_view.ragged_text` in the image's place.
* :meth:`ZBar.set_unavailable` disables the bar and puts the reason in every tooltip: the bar is never hidden for a frame
  that merely has one plane, or the image would jump (§6.5).

Plane numbers are 1-based on screen, and plane indexes 0-based everywhere else (``pipeline.zstack.plane_number``).

The view is written to ``ctx.state.image_view`` (one view for the three single-frame viewers) unless the host passes
``shared=False``, when the bar keeps its own and the host hears it through ``viewChosen`` and ``on_view``.

On a phone the bar declares its form through ``widgets.form_registry``: the slider moves to a full-width row under the
chevrons when the bar is narrower than one row needs (a phone held upright; held sideways it keeps the chevrons' row), the chevrons are held a thumb wide, and the Show choice leaves the bar (a host offers it in its Controls sheet).
"""

from __future__ import annotations

import logging
import weakref
from collections.abc import Callable

import shiboken6
from PySide6.QtCore import QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QWheelEvent
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QWidget

from pipeline.zstack import plane_number
from review.domain.z_view import ZView
from ui import text_roles, theme
from ui.controls import spec as control_spec
from ui.controls.binding import Binder, MappingStore
from ui.controls.build import build_control
from core import phone_layout
from widgets import form_registry, touch_glyph
from widgets.step_scrubber import WHEEL_NOTCH, StepScrubber, WheelStepper

_logger = logging.getLogger("review")

#: The longest a choice waits while the user is still stepping or dragging, in milliseconds.
THROTTLE_MS = 100

#: The *Show* choices, the words of the tracker's §6.3, and the view kind each one means.
SHOW_OPTIONS = (("As measured", "measured"), ("One plane", "plane"), ("Max projection", "max"), ("Mean projection", "mean"))
#: The Show choice, a control spec like every choice the app hand-builds no combo for. Its value is the view's kind and lives
#: in the bar's own store; the bar reads a user's choice from the store's write.
SHOW = control_spec.ControlSpec(
    id="z_bar_show", kind=control_spec.CHOICE, label="Show", place=control_spec.Placement(control_spec.DETAIL),
    bind="show", options=tuple(control_spec.Option(kind, label) for label, kind in SHOW_OPTIONS),
    label_hidden=("the bar draws the choice bare, [Show \u25be] (tracker \u00a76.5, user ruling Q94): its current entry, such as "
                  "'Max projection', is its own caption, and its accessible name stays 'Show' for a screen reader"))
BACK_TIP = "Previous plane. Key: ,"
FORWARD_TIP = "Next plane. Key: ."
LOADING_TEXT = "Loading planes…"
ONE_PLANE = "This field has one plane."
NEEDS_IN_FOLDER = "Planes need the dataset's in/ folder."
#: Why *As measured* is not a choice of *Show* for a whole volume (§6.14 rule 1): its entry is left out
#: (:func:`sync_measured_entry`) and its tooltip says so. Segmentation and the Nanowells page share it.
NO_MEASURED_IMAGE = "A whole-volume run has no single measured image; choose a plane or a projection."
#: Why the slider is greyed, in the tooltip of the slider and nowhere else.
SLIDER_GREYED_TIP = "Showing {show}. Step with \u2039 \u203a (keys , and .) to pick a plane."


def update_chip(chip, ctx, frame, *, well: str | None = None, stage: str | None = None) -> None:
    """Say on *chip* what the viewer shows against what the run measured, and hide it when there is nothing to say.

    The words are :func:`review.data.frame_load.field_chip` for the shared view (``ctx.state.image_view.z_view``) and the
    viewer's resolved *frame* (``ZFrame`` / ``PlaygroundZ``: the shown field's quality record, whether the channel is the phase
    channel, the acquisition's numbering of a cut file, and the shown channel's plane count, which a dataset from before the ``z``
    block uses as its total). *stage* is the Stage's name when the viewer is not on its default (``Raw``). A dataset with no Z
    handling has no chip, so a 2-D dataset draws nothing. A block the decode door refuses (a ``plane`` run with no
    ``plane_index``, a whole-volume run) gives no chip and a logged reason, as the frame gives none."""
    from review.data.frame_load import field_chip

    text = field_chip(ctx, ctx.state.image_view.z_view, well=well or "", stage=stage, frame=frame)
    chip.setText(text)
    chip.setVisible(bool(text))


def add_phone_show(ctx, band, bar: "ZBar", *, key: str, shared: bool = True):
    """The Show choice in a page's Controls sheet, for a phone, where the bar has no room for it (§6.7).

    *shared* is the bar's own (``ZBar(shared=False)`` keeps its own view): the item then follows that bar's choices
    (``viewChosen``) and not the view the single-frame viewers share.

    The band has no item that is shown on a phone only, so the choice is a scope control whose form is declared here: hidden
    at the desk, where the bar holds Show, and shown when the shell asks for the phone's form. It drives the bar's own Show
    (so every rule of the bar applies once, to one control) and follows the shared view, whoever changed it. The item is
    registered under *key*; the page runs :func:`sync_phone_show` when the bar's state changes, and the form's apply does. A page built
    while the phone layout is already on is put in its phone form here, once the item is in place: the shell adapts a declared widget
    on its first Show only, and this item is hidden until the bar is shown."""
    from widgets.labeled_combo import unlabelled

    box = unlabelled("Show")
    for text, _kind in SHOW_OPTIONS:
        box.addItem(text)
    item = band.add_scope("Show", box)
    item.hide()
    kinds = [kind for _text, kind in SHOW_OPTIONS]
    bar_ref, item_ref, box_ref = weakref.ref(bar), weakref.ref(item), weakref.ref(box)

    def chosen(index: int) -> None:
        shown_bar = bar_ref()
        if shown_bar is not None and shiboken6.isValid(shown_bar):
            shown_bar.show_combo.setCurrentIndex(index)

    box.currentIndexChanged.connect(chosen)

    def follow(view) -> None:
        shown = box_ref()
        index = kinds.index(view.kind)
        if shown is not None and shiboken6.isValid(shown) and shown.currentIndex() != index:
            blocked = shown.blockSignals(True)
            shown.setCurrentIndex(index)
            shown.blockSignals(blocked)

    def apply(phone: bool) -> None:
        shown = item_ref()
        if shown is not None and shiboken6.isValid(shown):
            shown.setProperty("phoneForm", bool(phone))
            sync_phone_show(shown, bar_ref())     # shown only on a phone and only for a dataset that holds stacks

    ctx.widgets.register(key, item)
    form_registry.register(item, apply)
    apply(phone_layout.is_on())     # the shell adapts a declared widget on its first Show only: a page built after the switch asks now
    if shared:
        follow(ctx.state.image_view.z_view)
        ctx.state.image_view.add_z_view_listener(follow)
    else:
        follow(bar.view())
        bar.viewChosen.connect(follow)
    return item


def build_bar(ctx, key: str, parent: QWidget, *, page: QWidget | None = None, layout=None, band=None,
              phone_key: str | None = None, shared: bool = True, on_view: Callable[[ZView], None] | None = None,
              margins: tuple[int, int, int, int] | None = None, stack_when_narrow: bool = False) -> "ZBar":
    """The Z bar every viewer builds, registered under *key* and hidden until a field shows the dataset holds stacks:
    ``,`` and ``.`` step it while the keyboard focus is in *page* (default *parent*), it is added to *layout* when one is
    given (a host that places it later, as the Playground does, adds it itself), and *Show* is offered in the phone's
    Controls sheet through *band* under *phone_key* when both are given (:func:`add_phone_show`). *margins* is the bar's
    content margins (default: the page inset at each side, the secondary gap above). *stack_when_narrow* puts the slider on a row
    of its own whenever the bar is too narrow for one row, at the desk as on a phone (a host whose column is narrower than a
    one-row bar: the track viewer in the 350 px inspector). The one construction (§10.18 A21);
    Shift + wheel over the image is :meth:`ZBar.scrub_from_wheel` (a Qt wheel event) or :func:`scrub_from_scroll` (a
    matplotlib one)."""
    bar = ctx.widgets.register(key, ZBar(ctx, parent, shared=shared, on_view=on_view,
                                       stack_when_narrow=stack_when_narrow))
    bar.setContentsMargins(*(margins if margins is not None
                             else (theme.Metrics.page_inset, theme.Spacing.xs, theme.Metrics.page_inset, 0)))
    bar.hide()
    bar.install_keys(page if page is not None else parent)
    if layout is not None:
        layout.addWidget(bar)
    if band is not None and phone_key is not None:
        add_phone_show(ctx, band, bar, key=phone_key, shared=shared)
    return bar


def shift_held(event) -> bool:
    """Whether a matplotlib scroll *event* was made with Shift held (``event.key``, else the Qt event behind it)."""
    if str(getattr(event, "key", None) or "").lower() == "shift":
        return True
    gui = getattr(event, "guiEvent", None)
    return bool(gui is not None and hasattr(gui, "modifiers") and gui.modifiers() & Qt.ShiftModifier)


def scrub_from_scroll(bar: "ZBar", event) -> bool:
    """Shift + wheel over a matplotlib figure: one plane a notch through *bar* (which clamps at the ends and ignores the wheel
    while it is unavailable). The wheel event the bar reads is the Qt one behind *event* when there is one, otherwise one made
    from the matplotlib step, and only when Shift is held. ``True`` when the bar took the event. The one scrub every
    matplotlib page shares (§10.18 A21)."""
    gui = getattr(event, "guiEvent", None)
    if not (gui is not None and hasattr(gui, "angleDelta") and hasattr(gui, "modifiers")):
        if not shift_held(event):
            return False
        up = getattr(event, "button", "") == "up" or float(getattr(event, "step", 0) or 0) > 0
        gui = QWheelEvent(QPointF(0, 0), QPointF(0, 0), QPoint(0, 0), QPoint(0, WHEEL_NOTCH if up else -WHEEL_NOTCH),
                          Qt.NoButton, Qt.ShiftModifier, Qt.NoScrollPhase, False)
    return bar.scrub_from_wheel(gui)


def sync_measured_entry(bar, phone_item, *, reason: str, hidden: bool = False) -> None:
    """Whether *As measured* is a choice of *Show*: with a *reason* it is not, in the bar's combo and in the phone's. The entry is
    greyed with the reason as its tooltip and, with *hidden*, also left out of the list (a whole-volume dataset has no single
    measured image, so it is not offered at all); an empty *reason* offers it again. The one place a page takes it from."""
    combos = [bar.show_combo]
    if phone_item is not None and shiboken6.isValid(phone_item):
        combos += phone_item.findChildren(QComboBox)
    # Greyed through the combo's own item data (the flags a QStandardItemModel keeps at ``UserRole - 1``), never through a
    # ``model().item()`` wrapper (``ui/controls/build.py``'s choice adapter says why).
    on = int((Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled).value)
    off = int(Qt.ItemFlag.ItemIsSelectable.value)
    for combo in combos:
        if combo.count() == 0:
            continue
        combo.setItemData(0, off if reason else on, Qt.UserRole - 1)
        combo.setItemData(0, reason, Qt.ToolTipRole)
        view = combo.view()
        if view is not None and hasattr(view, "setRowHidden"):
            view.setRowHidden(0, bool(reason and hidden))


def sync_phone_show(item, bar) -> None:
    """The phone's *Show* item follows the bar: offered only on a phone and only while the bar is shown (a dataset with
    stacks), and disabled with the bar's own reason where the bar is unavailable."""
    if item is None or bar is None or not shiboken6.isValid(item) or not shiboken6.isValid(bar):
        return
    item.setVisible(bool(item.property("phoneForm")) and not bar.isHidden())
    reason = bar.unavailable_reason()
    item.setEnabled(not reason)
    item.setToolTip(reason)


class ZBar(QWidget):
    """See the module docstring."""

    #: The chosen :class:`~review.domain.z_view.ZView`, at most once per :data:`THROTTLE_MS` of continuous stepping.
    viewChosen = Signal(object)

    def __init__(self, ctx, parent: QWidget | None = None, *, shared: bool = True,
                 on_view: Callable[[ZView], None] | None = None, stack_when_narrow: bool = False) -> None:
        super().__init__(parent)
        self._ctx, self._shared, self._on_view = ctx, bool(shared), on_view
        self._view = ctx.state.image_view.z_view if self._shared else ZView.MEASURED
        self._committed = self._view
        self._pending: ZView | None = None
        self._count = 0
        self._numbers: tuple[int, ...] | None = None    # the acquisition's number of each page, when the file holds a cut
        self._total: int | None = None                  # the acquired stack's plane count, when it is not the file's
        self._pos = 0                                   # the slider's position, kept whatever Show says
        self._field: tuple | None = None                # what set_planes last saw, to tell a new field from a refresh
        self._loading = False
        self._reason = ""
        self._wheel = WheelStepper()
        self._shortcuts: list[QShortcut] = []

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.sm)
        self._store = MappingStore({"show": self._view.kind}, on_write=self._on_show_written)
        self._binder = Binder(self._store)
        self.show_combo, adapter = build_control(SHOW, self, store=self._store)
        self._binder.attach(SHOW, self.show_combo, adapter)
        self._binder.refresh()
        self.show_combo.setAccessibleName("Show")
        self.show_combo.setFixedHeight(theme.Metrics.control_h)
        lay.addWidget(self.show_combo)
        self.scrubber = StepScrubber(self, back_tip=BACK_TIP, forward_tip=FORWARD_TIP)
        self.scrubber.set_slider_max_width(theme.Metrics.form_column_w)
        self._stack_narrow = bool(stack_when_narrow)
        self.scrubber.set_stacked(self._stack_narrow)
        lay.addWidget(self.scrubber, 1)
        self._loading_label = text_roles.help_text(LOADING_TEXT, self)
        self._loading_label.hide()
        lay.addWidget(self._loading_label)

        self.scrubber.stepRequested.connect(self._step)
        self.scrubber.positionChosen.connect(self._on_dragged)
        self.scrubber.slider.sliderReleased.connect(self.flush)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(THROTTLE_MS)
        self._timer.timeout.connect(self._commit)
        if self._shared:
            ref = weakref.ref(self)

            def _heard(view: ZView) -> None:
                bar = ref()
                if bar is not None and shiboken6.isValid(bar):
                    bar._on_state_view(view)

            ctx.state.image_view.add_z_view_listener(_heard)
        self._adopt(self._view)
        form_registry.register(self, self._apply_phone)

    # ── what the host tells the bar ─────────────────────────────────────────────────────────────────────────

    def view(self) -> ZView:
        """The view the bar shows now (a choice still waiting out the throttle included)."""
        return self._view

    def set_planes(self, count: int, *, measured_index: int | None = None, numbers: tuple[int, ...] | None = None,
                   total: int | None = None) -> None:
        """The shown channel holds *count* planes for this field; *measured_index* is the plane a ``plane`` or
        ``best_focus`` run measured it on (0-based), ``None`` for a projection run or a dataset from before the work.

        *numbers* and *total* are the readout's numbering when the file holds only some of the acquired planes (a cut
        dataset): the acquisition's own number of each of the *count* pages, and the acquired stack's plane count, so the
        first page of a file holding source planes 3 to 9 of 11 reads ``3 / 11``. Without them the pages are numbered from 1
        and the total is *count*.

        Under *As measured* the slider opens at the measured plane (plane 1 with none) whenever the field or the count
        changes, and otherwise keeps the position the user left it at. Under *One plane* the slider is the view's plane,
        clamped for display to the channel's depth."""
        self._clear_unavailable()
        if self._shared and self._pending is None:
            # A dataset swap resets the shared view without announcing it (``ImageViewState.reset_for_new_dataset``);
            # the host's next field is where the bar finds out.
            self._on_state_view(self._ctx.state.image_view.z_view)
        self._count = max(int(count), 0)
        self._numbers = tuple(numbers) if numbers is not None and len(numbers) == self._count else None
        self._total = int(total) if total and self._numbers is not None else None
        field = (self._count, measured_index)
        if self._view.kind == "plane":
            self._pos = self._view.plane_index
        elif self._view.kind == "measured" and field != self._field:
            self._pos = measured_index if measured_index is not None else 0
        self._field = field
        self._refresh()

    def sync(self, *, stacks: bool, depth: int, measured_index: int | None = None, numbers: tuple[int, ...] | None = None,
             total: int | None = None, no_input_reason: str = NEEDS_IN_FOLDER) -> None:
        """Put the bar in the state the shown field allows: gone for a dataset of 2-D images (*stacks* false), disabled with
        *no_input_reason* where the field's input is not there (*depth* 0), disabled with :data:`ONE_PLANE` for a field of one
        plane, and otherwise holding *depth* planes, numbered by *numbers* and *total* (a cut file), opened at the page
        *measured_index*. The one sync every viewer's bar goes through (§10.18 A20).

        A one-plane field is told ``set_planes(1)`` first, so the bar hears a dataset swap's reset of the shared view
        (``set_unavailable`` does not look at it)."""
        self.setVisible(bool(stacks))
        if not stacks:
            return
        if depth == 0:
            self.set_unavailable(no_input_reason)
        elif depth == 1:
            self.set_planes(1)
            self.set_unavailable(ONE_PLANE)
        else:
            self.set_planes(depth, measured_index=measured_index, numbers=numbers, total=total)

    def set_unavailable(self, reason: str) -> None:
        """Disable the bar and put *reason* in the tooltip of each of its parts (the bar stays in place, §6.5)."""
        self._clear_unavailable()
        self._reason = reason
        self.setEnabled(False)
        self._apply_reason()

    def unavailable_reason(self) -> str:
        return self._reason

    def set_loading(self, loading: bool) -> None:
        """The host is decoding planes. The sentence ``Loading planes…`` shows while it is, and the readout is in the
        secondary ink until the image has landed. The host calls this with ``True`` once per field, not per step."""
        self._loading = bool(loading)
        self._loading_label.setVisible(self._loading)
        self._ink()

    def install_keys(self, page: QWidget) -> None:
        """``,`` steps back and ``.`` forward whenever the keyboard focus is in *page* (and not on any other page).
        A text field the focus is in keeps its commas."""
        for key, delta in ((",", -1), (".", 1)):
            shortcut = QShortcut(QKeySequence(key), page)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda d=delta: self._step_if_usable(d))
            self._shortcuts.append(shortcut)

    def scrub_from_wheel(self, event) -> bool:
        """Shift + wheel over the image scrubs a plane per notch, and the call says it handled the event. ``False`` for a
        wheel without Shift (the host zooms) and while the bar is unavailable."""
        if not event.modifiers() & Qt.ShiftModifier or not self._usable():
            return False
        steps = self._wheel.feed(event)
        for _ in range(abs(steps)):
            self._step(1 if steps > 0 else -1)
        event.accept()
        return True

    def set_view(self, view: ZView) -> None:
        """Choose *view* from outside the bar (a host's Controls sheet, a page-local bar's owner): the bar shows it and the
        choice is made at once, as a Show choice is."""
        self._choose(view)
        self.flush()

    def flush(self) -> None:
        """Make a waiting choice now (the slider was released, or Show was chosen)."""
        self._timer.stop()
        self._commit()

    # ── what the user does ──────────────────────────────────────────────────────────────────────────────────

    def _usable(self) -> bool:
        return not self._reason and self.isEnabled() and self._count > 0

    def _step_if_usable(self, delta: int) -> None:
        if self._usable():
            self._step(delta)

    def _step(self, delta: int) -> None:
        """One plane on from the slider's position; the ends clamp, so a step that would leave the range is nothing."""
        position = self._shown_position()
        target = position + delta
        if self._count and 0 <= target < self._count:
            self._choose(ZView("plane", target))

    def _on_dragged(self, index: int) -> None:
        self._choose(ZView("plane", int(index)))

    def _choose(self, view: ZView) -> None:
        """Take *view* now (the readout, the combo and the slider) and let the host hear it after the throttle."""
        if view.kind == "plane":
            self._pos = view.plane_index
        self._adopt(view)
        self._pending = view
        self._ink()
        if not self._timer.isActive():
            self._timer.start()

    def _on_show_written(self, _path: str, kind: str) -> None:
        """The user chose a *Show* entry."""
        view = ZView("plane", self._shown_position()) if kind == "plane" else ZView(kind)
        self._choose(view)
        self.flush()

    # ── the shared view ─────────────────────────────────────────────────────────────────────────────────────

    def _commit(self) -> None:
        view, self._pending = self._pending, None
        if view is not None and view != self._committed:
            self._committed = view
            if self._shared:
                self._ctx.state.image_view.set_z_view(view)
            self.viewChosen.emit(view)
            if self._on_view is not None:
                self._on_view(view)
        self._ink()

    def _on_state_view(self, view: ZView) -> None:
        """Another bar chose a view, or a dataset swap reset it: follow it, without announcing it again."""
        if self._pending is not None:
            return                                        # the user is mid-step: their choice is the newer
        if view == self._view:
            self._committed = view
            return
        if view.kind == "measured":
            self._field = None                            # the next field opens at its own measured plane
        self._committed = view
        self._adopt(view)

    # ── showing it ──────────────────────────────────────────────────────────────────────────────────────────

    def _adopt(self, view: ZView) -> None:
        """Make the combo, the slider and the readout say *view*, announcing nothing."""
        self._view = view
        if view.kind == "plane":
            self._pos = view.plane_index
        self._store.values["show"] = view.kind
        self._binder.refresh()
        self._refresh()

    def _shown_position(self) -> int:
        """The slider's position, held inside the channel's depth."""
        return max(min(self._pos, self._count - 1), 0)

    def _refresh(self) -> None:
        count = self._count
        position = self._shown_position() if count else -1
        # A cut file whose acquired count is unknown reads the plane number alone: ``count`` is the planes held, not a total.
        shown_total = self._total or (None if self._numbers is not None else count)
        number = self._numbers[position] if self._numbers is not None and count else plane_number(position) if count else 0
        text = (f"{number} / {shown_total}" if shown_total else f"{number}") if count else ""
        widest = f"{shown_total} / {shown_total}" if shown_total else str(max(self._numbers or (count,)))
        self.scrubber.set_position(position, count, text, widest=widest)
        on_plane = self._view.kind == "plane"
        label = self.show_combo.currentText()
        self.scrubber.set_slider_enabled(on_plane, SLIDER_GREYED_TIP.format(show=label))
        self._apply_reason()
        self._ink()

    def _ink(self) -> None:
        """The readout is in the secondary ink while a choice waits for its image (the throttle, or a decode)."""
        waiting = self._pending is not None or self._loading
        label = self.scrubber.readout
        if bool(label.property("unset")) != waiting:
            label.setProperty("unset", waiting)               # the ink an unset value takes: ``text_roles.UNSET_INK``
            label.style().unpolish(label)
            label.style().polish(label)

    def _reason_parts(self) -> tuple[QWidget, ...]:
        sc = self.scrubber
        return (self, self.show_combo, sc, sc.back_button, sc.forward_button, sc.slider, sc.readout)

    def _apply_reason(self) -> None:
        """While unavailable, the reason is every part's tooltip, whatever else was just written to them."""
        if self._reason:
            for w in self._reason_parts():
                w.setToolTip(self._reason)

    def _clear_unavailable(self) -> None:
        if not self._reason:
            return
        self._reason = ""
        for w in self._reason_parts():
            w.setToolTip("")
        sc = self.scrubber
        sc.back_button.setToolTip(BACK_TIP)
        sc.forward_button.setToolTip(FORWARD_TIP)
        self.setEnabled(True)
        self._refresh()

    # ── phone ───────────────────────────────────────────────────────────────────────────────────────────────

    def _apply_phone(self, phone: bool) -> None:
        """The phone's form: the slider on a full-width row of its own while the bar is too narrow for one row, the chevrons a thumb wide, Show out of the bar."""
        self.scrubber.set_stacked(phone or self._stack_narrow)
        self.scrubber.set_slider_max_width(None if phone else theme.Metrics.form_column_w)
        for button in (self.scrubber.back_button, self.scrubber.forward_button):
            touch_glyph.mark(button)
        self.show_combo.setVisible(not phone)
