"""ControlBand — the one control row every Review tab uses.

A tab's controls divide into two kinds, and mixing them is why no two tabs in
the pane looked alike:

* **Scope** — *what data is shown*: channel, property, timepoint, threshold.
  Left-packed, and it flows: when the pane is narrow the controls wrap onto a
  second line rather than being squeezed until labels overlap the widget beside
  them.
* **Actions** — *how it is shown, and what to do with it*: a ``Display ▾``
  popover, ``Export ▾``, the Properties button. Pinned flush to the right edge.

Nothing is centred, and there is no third zone. Which view is being shown is the
tab bar's job, not the band's.

Why the scope zone is a :class:`~widgets.flow_layout.FlowLayout` and not a
``QHBoxLayout``: a box layout has no wrap, so at narrow widths Qt compresses the
children until a label is drawn over the combo next to it. The flow layout wraps
instead, and label/control pairs added through :meth:`add_scope` are bundled with
``flow_group`` so a label can never be stranded on a different line from the
control it names.

A page whose body is a stack of leaf views — one page, several sub-tabs — still
gets **one** band, shared by every leaf. A leaf claims a :class:`ControlBandSlot`
from the band, adds its own scope groups and actions through the slot exactly as
it would through the band, and :meth:`ControlBand.show_slot` shows one leaf's
contributions while hiding the rest. Without that, a page-level band carrying the
controls common to every leaf plus a per-leaf band under it puts two strips of
chrome above the plot, which is the stacking the band exists to remove.

Two details that are easy to get wrong and are handled here:

* The action zone is aligned to the top. Without that it centres itself against
  a wrapped scope zone and the buttons drift half a row down.
* ``FlowLayout.heightForWidth`` returns ~0 for an empty scope zone, so the band
  would collapse behind its own actions; the host's minimum height is floored to
  the action zone's.

No All-Well coupling — a plain reusable widget.
"""

from __future__ import annotations

import shiboken6
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ui import theme
from widgets import form_registry
from widgets.checkbox_fit import fit_checkbox_width
from widgets.control_band_form import PANEL_PROPERTY, PANEL_ROW
from widgets.flow_layout import FlowLayout, flow_break, flow_group, sync_flow_height


def summary_face(widget: QWidget):
    """The button that summarises a setting in *widget* (``widgets.summary_button``): *widget* itself, or the face of
    a picker built round one (``faceButton``), when a producer gave it a caption and a value. ``None`` otherwise."""
    from PySide6.QtWidgets import QAbstractButton

    from widgets.summary_button import has_summary

    face = widget.faceButton() if callable(getattr(widget, "faceButton", None)) else widget
    return face if isinstance(face, QAbstractButton) and has_summary(face) else None


class SummaryGroup(QWidget):
    """A summary button on the band: its caption above it in the label role, its value inside it (design tracker
    P12; ARCHITECTURE.md, *The design language*: a band control has its label above it, and no button carries its
    state in its label).

    The caption follows the button's summary (``widgets.summary_button``) as its producer sets it again. A setting
    with no one value to show ("Fit ›") has no caption, its name being the button's text; the line is reserved all the
    same, so the band keeps its one height. The caption also stands down while a host draws the button in a form of
    its own — the phone's Controls sheet draws a summary button as a list row (``listRow``) or as its value beside a
    label column (``sheetValue``), each with the caption in its own column — and comes back when the host gives the
    button back.

    ``faceButton`` hands that host the button, as a picker does, so the sheet lays the group out as the button. The
    group is shown and hidden with the control it holds, so a control its page hides leaves no empty slot."""

    def __init__(self, widget: QWidget, face, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ControlBandGroup")
        self._face = face
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(theme.Spacing.xs)
        self._caption = QLabel(self)
        self._caption.setProperty("textRole", "label")
        self._caption.setMinimumHeight(ControlBand.caption_height())
        column.addWidget(self._caption)
        column.addWidget(widget)
        # One row height for every summary on the band: a picker's face is a push button, a panel's a tool button,
        # and the two are 25 and 28 px tall under the theme, which the band's bottom alignment turned into a caption
        # and a button sitting a few pixels lower than their neighbours'.
        face.setMinimumHeight(max(face.minimumHeight(), ControlBand.ROW_H))
        self._widget = widget
        face.installEventFilter(self)
        if widget is not face:
            widget.installEventFilter(self)
        # A page hides a control it has nothing to offer for; the group goes with it, or the band keeps an empty
        # slot at its left and every control after it starts that much further in.
        self.setHidden(widget.isHidden())
        self.follow()

    def faceButton(self):  # noqa: N802 - the picker's name, which the phone's sheet reads
        return self._face

    def caption(self) -> QLabel:
        """The caption label above the button."""
        return self._caption

    def follow(self) -> None:
        """Read the caption from the button's summary again."""
        from widgets.summary_button import summary_of

        caption, value = summary_of(self._face)
        borrowed = bool(self._face.property("listRow") or self._face.property("sheetValue"))
        text = caption if value and not borrowed else ""
        if self._caption.text() != text:
            self._caption.setText(text)
        self._caption.setHidden(borrowed)

    def eventFilter(self, obj, ev) -> bool:  # noqa: N802 - Qt naming
        kind = ev.type()
        if obj is self._face and kind == QEvent.DynamicPropertyChange:
            self.follow()
        elif obj is self._widget and kind in (QEvent.HideToParent, QEvent.ShowToParent):
            self.setHidden(kind == QEvent.HideToParent)
        return False


#: Sentinel for "this band's page has not chosen a leaf yet" — distinct from
#: ``None``, which is the page explicitly showing no leaf's controls at all.
_NO_SLOT = object()


def _compact_segments(widgets) -> None:
    """Draw every segmented control among *widgets* at the band's row height (``SegmentedControl.setCompact``): at
    a form's height one made its band taller than a band is on every other page."""
    from widgets.segmented_control import SegmentedControl

    for widget in widgets:
        for seg in ([widget] if isinstance(widget, SegmentedControl) else []) + widget.findChildren(SegmentedControl):
            seg.setCompact(True)


def _fit_checkboxes(widgets) -> None:
    """Floor every checkbox's width to what its own style needs for its label.

    Done here rather than at each call site for the reason ``trailing=True``
    lives here: the rule belongs with the control row, not in each builder's
    memory. A ``QCheckBox`` whose style places the label further right than
    ``sizeHint()`` budgeted clips its own text, and the flow layout then packs
    the next control immediately against the cut — reported on macOS for the
    Distribution tab's ``log x`` / ``log y`` boxes. See
    :mod:`widgets.checkbox_fit`; it is a no-op wherever the label already fits,
    which is every case under Fusion.
    """
    for widget in widgets:
        if isinstance(widget, QCheckBox):
            fit_checkbox_width(widget)


class ControlBandSlot(QWidget):
    """One leaf view's contribution to a band shared by several leaves.

    Built by :meth:`ControlBand.slot`. It mirrors the band's own building API, so
    a leaf that used to own a whole band changes only where it gets that object
    from — every ``add_scope`` / ``add_action`` call below reads the same.

    It is also a real widget, and leaves rely on that: they pass their band to
    ``QComboBox(band)`` and friends as a parent for controls that live inside a
    popover rather than in the row. A slot is a child of the band that is never
    put in a layout, so it is never shown and never painted; it exists to own
    those widgets and to remember which of the band's items belong to this leaf.
    """

    def __init__(self, band: "ControlBand", name: str) -> None:
        super().__init__(band)
        self.setObjectName("ControlBandSlot")
        self._band = band
        self._name = name
        self._items: list[QWidget] = []

    @property
    def name(self) -> str:
        return self._name

    def add_scope(self, label: str, *widgets: QWidget) -> QWidget:
        return self._claim(self._band.add_scope(label, *widgets))

    def add_action(self, widget: QWidget) -> QWidget:
        return self._claim(self._band.add_action(widget))

    def _claim(self, item: QWidget) -> QWidget:
        """Record *item* as this leaf's, and hide it if another leaf is current.

        ``QLayout.addWidget`` shows what it is given, and leaves are built
        lazily — the first time each is switched to. Without this, a leaf built
        while a *different* leaf is on screen would drop its controls into the
        visible row and stay there, because the switch that would have hidden
        them already happened.
        """
        self._items.append(item)
        item.setVisible(self._band.is_slot_current(self._name))
        return item

    def items(self) -> list[QWidget]:
        """Everything this leaf put in the band, scope groups and actions."""
        return list(self._items)

    @property
    def band(self) -> "ControlBand":
        return self._band

    def setSlotVisible(self, visible: bool) -> None:  # Qt-ish naming
        """Show or hide everything this leaf put in the band.

        Not ``setVisible`` — that is the slot's own (never-shown) widget
        visibility, and overriding it would hide the controls the moment Qt
        polished the slot itself.
        """
        for item in self._items:
            item.setVisible(visible)



#: The attribute a form page laid out outside its band (``ControlBand.setForm(host=…)``) names that band by.
_FORM_OF = "_aw_form_of"


def band_of(widget: QWidget | None) -> "ControlBand | None":
    """The band *widget* belongs to: the nearest ``ControlBand`` above it, counting a form page laid out outside its
    band (the phone sheet's) as that band's. ``None`` for a widget in no band."""
    node = widget
    while node is not None:
        if isinstance(node, ControlBand):
            return node
        band = getattr(node, _FORM_OF, None)
        if band is not None:
            return band
        node = node.parentWidget()
    return None

def _take_widget(layout, index: int) -> QWidget | None:
    """Take the item at *index* out of *layout* and destroy it, returning its widget.

    ``takeAt`` hands over a layout item the caller now owns. Dropped without being destroyed, the item stays registered
    with its widget, and Qt invalidates the size cache of only the first item registered for a widget: the item the
    widget gets in its next layout is then never invalidated, so a wrapped caption keeps the height-for-width it had
    when it was first measured and the rows below are drawn over its later lines."""
    item = layout.takeAt(index)
    widget = item.widget()
    shiboken6.delete(item)
    return widget


class ControlBand(QWidget):
    """One row: scope controls left (flowing), actions right (flush)."""

    #: Height reserved for one row of controls, whatever that row happens to
    #: hold. Qt sizes each control from its own font and padding, so a row of
    #: ``QPushButton``s measures 24px, of ``LabeledComboBox``es 25, of
    #: ``QToolButton``s 27 and of ``QComboBox``es 28 — which made an unwrapped
    #: band 41, 43, 44 or 49px tall purely from which control a page happened to
    #: put in it, and moved the content under it by the same amount. The band is
    #: chrome shared by every page, so its single-row height is a constant here
    #: rather than an accident of the tallest child.
    ROW_H = 28

    @classmethod
    def caption_height(cls) -> int:
        """The height a scope item's label takes above its control (ARCHITECTURE.md §8, *The page skeleton*: a field's label is outside
        the control, above it): the label role's line, at least."""
        return theme.Typography.small_size + theme.Spacing.xs

    @classmethod
    def line_height(cls) -> int:
        """One line of the band: a label above a control row. Every line is this tall whether or not its items
        have labels, so a band is one height on every page."""
        return cls.caption_height() + theme.Spacing.xs + cls.ROW_H

    @classmethod
    def band_height(cls) -> int:
        """The height of a band showing one row — the same on every page.

        Pages with no controls at all reserve this by adding an empty band, so
        the content below starts at the same y as it does on a page that has
        controls (:mod:`widgets.page_body`).
        """
        return cls.line_height() + 2 * theme.Spacing.sm

    #: The band was given a new size — it wraps to more rows, or fewer, as its width changes. What stands level
    #: with it (the inspector's cap) follows; a signal from the band's own ``resizeEvent``, not an event filter.
    resized = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._slots: dict[str, ControlBandSlot] = {}
        #: The form the band is laid out as (``setForm``), or ``None``.
        self._form = None
        self._form_outside = False
        self._action_rank = None
        #: Actions lent to another host (``lendActions``), with the visibility each had: ``(widget, hidden)``.
        self._lent_actions: list[tuple[QWidget, bool]] = []
        #: While actions are lent: ``(lend, to)``, so an action added meanwhile that *lend* names goes to *to* too.
        self._lending = None
        self._form_items: tuple[list, list] = ([], [])
        #: Which leaf's controls the row is showing. ``_NO_SLOT`` until the page
        #: first selects one, which is what lets a band with no leaves at all
        #: behave exactly as it did before slots existed.
        self._current_slot: str | None | object = _NO_SLOT
        self.setObjectName("ControlBand")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)

        s = theme.Spacing
        root = QHBoxLayout(self)
        # The page inset (``theme.Metrics.page_inset``) is defined here: what sits under the band starts where its text does.
        root.setContentsMargins(theme.Metrics.page_inset, s.sm, theme.Metrics.page_inset, s.sm)
        root.setSpacing(s.md)

        # The host and the label/control groups are pure containers, but
        # theme.qss's blanket ``QWidget`` rule fills every plain widget with the
        # app canvas colour — so without an explicit transparent rule they paint
        # a lighter rectangle over the band's own fill. Both carry a name so
        # that rule can reach them without also reaching the controls inside.
        self._scope_host = QWidget(self)
        self._scope_host.setObjectName("ControlBandScope")
        self._scope = FlowLayout(self._scope_host)
        self._scope.setContentsMargins(0, 0, 0, 0)
        self._scope.setSpacing(s.sm)
        # Labels sit above their controls, so the controls of a line share its bottom edge — a button with no label
        # beside a labelled box sits level with the box, not with its label.
        self._scope.setAlignBottom(True)
        sync_flow_height(self._scope_host)

        self._actions = QHBoxLayout()
        self._actions.setSpacing(s.sm)
        # Level with the first line's controls: below where a label sits, at the top of a wrapped band (not at its
        # bottom, under the last line).
        self._actions.setAlignment(Qt.AlignTop)
        self._actions.setContentsMargins(0, self.caption_height() + s.xs, 0, 0)

        # The scope host takes the slack, which is what pins the actions right.
        #: Scope items pinned to the end of the row — see ``add_scope``.
        self._trailing: list[QWidget] = []
        root.addWidget(self._scope_host, 1, Qt.AlignTop)
        root.addLayout(self._actions)

        # A real minimum, not just a floor inside ``heightForWidth``. A parent
        # layout holding this band asks its ``QWidgetItem`` for the height, and
        # ``QWidgetItem`` asks the *inner* layout — ``wid->layout()->heightForWidth()``
        # — whenever the widget has one, so an override on this class is never
        # consulted and the band would still be sized by its tallest child.
        # ``setMinimumHeight`` is enforced by the widget itself, which every
        # layout respects.
        self.setMinimumHeight(self.band_height())
        form_registry.declare_sheet_form(self)
        form_registry.declare(self, "controls")

    # ── building ────────────────────────────────────────────────────────────
    def add_scope(self, label: str, *widgets: QWidget,
                  trailing: bool = False) -> QWidget:
        """Add a scope control, optionally with a label bound to it.

        The label and its control(s) are added as **one** flow item, so a wrap
        can never separate them. Pass an empty *label* for a self-describing
        control (a menu button that already reads "All 3 timepoints ▾").

        ``trailing=True`` pins the item to the END of the scope zone whatever
        order the tab builds its controls in. Threshold is the case it exists
        for: it is the one scope control that narrows the data rather than
        choosing which data to show, and every tab that has one wants it last —
        but tabs add their controls in whatever order their builder runs, so
        Threshold ended up mid-row with Timepoints after it. A flag keeps the
        rule with the control instead of making each builder remember to call
        it last.
        """
        if not widgets:
            raise ValueError("add_scope needs at least one widget")
        _fit_checkboxes(widgets)
        _compact_segments(widgets)
        face = summary_face(widgets[0]) if not label and len(widgets) == 1 else None
        if face is not None:
            item = SummaryGroup(widgets[0], face, self._scope_host)
            if trailing:
                self._trailing.append(item)
            self._scope.addWidget(item)
            self._restack_trailing()
            return item
        if label:
            # The label above its control(s), in the label role (ARCHITECTURE.md §8, *The page skeleton*); the controls in a row under it.
            item = QWidget(self._scope_host)
            item.setObjectName("ControlBandGroup")
            column = QVBoxLayout(item)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(theme.Spacing.xs)
            cap = QLabel(label, item)
            cap.setProperty("textRole", "label")
            cap.setMinimumHeight(self.caption_height())
            column.addWidget(cap)
            column.addWidget(widgets[0] if len(widgets) == 1 else flow_group(item, *widgets))
        elif len(widgets) == 1:
            item = widgets[0]
            item.setParent(self._scope_host)
        else:
            item = flow_group(self._scope_host, *widgets)
            item.setObjectName("ControlBandGroup")
        if trailing:
            self._trailing.append(item)
        self._scope.addWidget(item)
        self._restack_trailing()
        return item

    def add_break(self) -> QWidget:
        """End the scope zone's line here: the controls added after it start a new line while it is shown
        (``flow_layout.flow_break``). Hide it to let the controls on either side flow together again."""
        brk = flow_break(self._scope_host)
        self._scope.addWidget(brk)
        self._restack_trailing()
        return brk

    def place_trailing(self, item: QWidget, before: QWidget | None) -> None:
        """Put the trailing *item* just before *before* (a break, say, so it ends that row rather than the band), or
        back at the end with ``None``. For a page whose trailing chip belongs to one row on one view only."""
        if before is None:
            self._scope.move_to_end(item)
        else:
            self._scope.move_before(item, before)

    def _restack_trailing(self) -> None:
        """Re-append the pinned items so they stay last as others arrive."""
        for item in self._trailing:
            self._scope.move_to_end(item)

    def add_action(self, widget: QWidget) -> QWidget:
        """Add an action to the right zone, in call order, flush to the edge.

        A button that opens a page of options about *what is plotted* — its
        ``bandPanel`` property is ``"row"``: Fold change, Fit, Colour & split —
        is scope, whatever its builder calls it, and joins the scope zone's
        flow instead: it reads its value there beside the other choices of
        data, it wraps with them rather than taking the plot's row, and the
        right zone is left to the three buttons every page ends in."""
        if widget.property(PANEL_PROPERTY) == PANEL_ROW:
            return self.add_scope("", widget)
        _fit_checkboxes((widget,))
        if self._lending is not None and self._lending[0](widget):
            # Lent while it was being added — a leaf of a shared band built after the band lent its actions: it goes
            # where its siblings are.
            self._lent_actions.append((widget, widget.isHidden()))
            self._lending[1]([widget])
            return widget
        widget.setParent(self)
        self._actions.addWidget(widget)
        if self._action_rank is not None:
            self.order_actions(self._action_rank)     # the fixed buttons stay last
        return widget

    def takeAction(self, widget: QWidget) -> None:
        """Take *widget* out of the action zone, leaving its parent and visibility to the caller."""
        self._actions.removeWidget(widget)

    def actions(self) -> list[QWidget]:
        """The action zone's widgets, in the order they are laid out."""
        if self._form is not None:
            return list(self._form_items[1])
        return [self._actions.itemAt(i).widget() for i in range(self._actions.count())
                if self._actions.itemAt(i).widget() is not None]

    def order_actions(self, rank) -> None:
        """Re-lay the action zone by ``rank(widget)``, lowest first, keeping
        the order actions were added in among equals. The band's fixed buttons
        rank last, so they end the row whichever leaf added them and whenever."""
        self._action_rank = rank
        if self._form is not None:
            return                       # a form lays actions out its own way
        widgets = self.actions()
        ordered = sorted(widgets, key=rank)          # ``sorted`` is stable
        if ordered == widgets:
            return
        for w in widgets:
            self._actions.removeWidget(w)
        for w in ordered:
            hidden = w.isHidden()
            self._actions.addWidget(w)
            w.setHidden(hidden)

    def lendActions(self, lend, to) -> list[QWidget]:
        """Take the action-zone widgets *lend(widget)* is true for out of the row, in their order, and hand them to
        *to(widgets)* for another host to lay out — the window's inspector holds a page's fixed buttons above itself
        while it is open, and the row gets their width. Until :meth:`reclaimActions`, an action added that *lend* names
        goes to *to* as well (a shared band's leaves are built lazily, each adding its own buttons). Each keeps the
        visibility the page gives it meanwhile. Returns the widgets lent, ``[]`` while the band is a form or is already
        lending."""
        if self._form is not None or self._lending is not None:
            return []
        self._lending = (lend, to)
        for w in [w for w in self.actions() if lend(w)]:
            hidden = w.isHidden()
            self._actions.removeWidget(w)
            self._lent_actions.append((w, hidden))
        self.updateGeometry()
        lent = [w for w, _hidden in self._lent_actions]
        to(lent)
        return lent

    def actionsTop(self) -> int:
        """Where the action zone's buttons stand, in the band's coordinates: below the caption line, level with the
        controls (a host holding lent actions stands them there too)."""
        return self._actions.contentsMargins().top() + self.layout().contentsMargins().top()

    def lentActions(self) -> list[QWidget]:
        """The widgets :meth:`lendActions` has lent, in order."""
        return [w for w, _hidden in self._lent_actions]

    def reclaimActions(self) -> None:
        """Put the lent actions back at the end of the action zone, in their order, each with the visibility it has
        now (the page may have shown or hidden one while it was away)."""
        lent, self._lent_actions = self._lent_actions, []
        self._lending = None
        for w, _was_hidden in lent:
            hidden = w.isHidden()
            w.setParent(self)
            self._actions.addWidget(w)
            w.setHidden(hidden)
        if lent and self._action_rank is not None:
            self.order_actions(self._action_rank)
        self.updateGeometry()

    def setStacked(self, on: bool) -> None:
        """Flow the right-hand actions in with the scope controls.

        For a narrow host — phone layout's Controls sheet — where a row of
        actions pinned to the right edge runs off it: stacked, every control
        wraps in one flow, actions last. Moved, not rebuilt, and put back in
        the same order when stacking ends.
        """
        on = bool(on)
        if on == getattr(self, "_stacked", False):
            return
        self._stacked = on
        if on:
            self._moved_actions = []
            while self._actions.count():
                w = _take_widget(self._actions, 0)
                if w is not None:
                    hidden = w.isHidden()   # setParent hides; keep the choice
                    self._moved_actions.append((w, hidden))
                    w.setParent(self._scope_host)
                    self._scope.addWidget(w)
                    w.setHidden(hidden)
        else:
            for w, _hidden in getattr(self, "_moved_actions", []):
                hidden = w.isHidden()
                # By index, through the flow's own ``takeAt``: QLayout's
                # ``removeWidget`` deletes the item the flow still holds.
                for i in range(self._scope.count()):
                    if self._scope.itemAt(i).widget() is w:
                        _take_widget(self._scope, i)
                        break
                w.setParent(self)
                self._actions.addWidget(w)
                w.setHidden(hidden)
            self._moved_actions = []
        self.updateGeometry()

    def setForm(self, on: bool, *, label_width: int = 0, row_height: int = 0,
                gap: int = 0, rebuild=None, host: QWidget | None = None) -> None:
        """Lay the band out as a one-column form, grouped into Data, Display
        and Actions (:mod:`widgets.control_band_form`) — or put the row back.

        For a narrow host that shows the controls as a list to read down —
        phone layout's Controls sheet. The same widgets move; nothing is
        rebuilt, and they go back to the row in their order, trailing items
        last, with whatever visibility the page gave them meanwhile. *rebuild*
        (``BandForm``'s) gives the form a control of its own for an item it
        would otherwise move; that item waits in the band, out of sight.
        *host* is a widget of the caller's to lay the form out in — the phone
        sheet's own page — so the band itself stays where its page put it; the
        caller owns that host and deletes it after the form is undone. Without
        one the form is laid out inside the band.
        """
        from widgets.control_band_form import BandForm
        on = bool(on)
        if on == (self._form is not None):
            return
        root = self.layout()
        if on:
            scope = []
            while self._scope.count():
                w = _take_widget(self._scope, 0)
                if w is not None:
                    scope.append(w)
            actions = []
            while self._actions.count():
                w = _take_widget(self._actions, 0)
                if w is not None:
                    actions.append(w)
            self._form_items = (scope, actions)
            self._form_outside = host is not None
            # The sheet pads its content already; the row's own margins would
            # cost a form row the width a touch stepper needs.
            self._row_margins = root.contentsMargins()
            if host is None:
                root.setContentsMargins(0, 0, 0, 0)
                host = QWidget(self)
                self._scope_host.hide()
                root.addWidget(host, 1)
            host.setObjectName("ControlBandForm")
            setattr(host, _FORM_OF, self)       # what is laid out there is still this band's (``band_of``)
            self._form = BandForm(host, scope, actions, label_width=label_width,
                                  row_height=row_height, gap=gap, rebuild=rebuild)
            self._sync_form_floor()
        else:
            form, self._form = self._form, None
            form.undo()
            scope, actions = self._form_items
            self._form_items = ([], [])
            for w in scope:
                hidden = w.isHidden()
                w.setParent(self._scope_host)
                self._scope.addWidget(w)
                w.setHidden(hidden)
            self._restack_trailing()
            for w in actions:
                hidden = w.isHidden()
                w.setParent(self)
                self._actions.addWidget(w)
                w.setHidden(hidden)
            if not self._form_outside:
                root.removeWidget(form.host)
                form.host.deleteLater()
                root.setContentsMargins(self._row_margins)
            else:
                setattr(form.host, _FORM_OF, None)
            self._form_outside = False
            self.setMinimumHeight(self.band_height())
            self._scope_host.show()
        self.updateGeometry()

    def _sync_form_floor(self) -> None:
        """While a form, hold the band's explicit minimum at the form's height.

        A parent layout sizes this band through its ``QWidgetItem``, which asks
        the band's *own layout* for a height at a width — and as a form that
        layout has no height-for-width and answers -1, so the parent fell back
        to the explicit minimum, which is the row's one-row floor
        (:meth:`band_height`). A sheet that sizes itself to its content never
        noticed; in a column that does not (the docked Controls sheet on an
        unfolded foldable), a form of several rows was 44 px tall and showed a
        clipped heading. Re-measured on every resize and layout change, because
        the form's height follows its width (rows stack) and its rows."""
        if self._form is None or self._form_outside:
            return                  # a form laid out in a host of its own sizes that host, not the band
        want = self._form_height(self.width() or self.sizeHint().width())
        if want != self.minimumHeight():
            self.setMinimumHeight(want)

    def resizeEvent(self, event) -> None:  # Qt naming
        super().resizeEvent(event)
        self._sync_form_floor()
        self.resized.emit()

    def event(self, ev) -> bool:  # Qt naming
        handled = super().event(ev)
        if self._form is not None and ev.type() == QEvent.LayoutRequest:
            self._sync_form_floor()
        return handled

    def form(self):
        """The :class:`~widgets.control_band_form.BandForm` the band is laid
        out as, or ``None`` while it is a row."""
        return self._form

    # ── per-leaf slots ──────────────────────────────────────────────────────
    def slot(self, name: str) -> ControlBandSlot:
        """The :class:`ControlBandSlot` called *name*, created on first ask.

        Controls the whole page shares are added to the band directly and are
        never hidden; controls belonging to one leaf go through that leaf's slot.
        Because the band adds items in call order and the shared controls are
        added when the band is built, a leaf's controls always follow them.
        """
        existing = self._slots.get(name)
        if existing is not None:
            return existing
        created = ControlBandSlot(self, name)
        self._slots[name] = created
        return created

    def show_slot(self, name: str | None) -> None:
        """Show slot *name*'s controls and hide every other slot's.

        Pass ``None`` to hide them all. A name with no slot is not an error: the
        leaf that would own it is built lazily and may not exist yet. The choice
        is remembered either way, so that leaf's controls are hidden on arrival
        if the page has since moved on to another one.
        """
        self._current_slot = name
        for slot_name, slot in self._slots.items():
            slot.setSlotVisible(slot_name == name)

    def slotNameOf(self, widget: QWidget) -> str | None:  # noqa: N802 — Qt naming
        """The name of the slot whose controls include *widget*, or ``None`` for a control the whole band shares.

        A control the band draws inside a wrapper — a summary button under its caption (:class:`SummaryGroup`), a scope
        group — is a control of the slot its wrapper was added to, so *widget* is looked up through its parents up to
        the band. Asked only of the item the slot holds, a timepoint picker answered ``None`` ("the whole band shares
        it") and a Data page it pushed was never dropped when Scatter changed mode.
        """
        node: QWidget | None = widget
        while node is not None and node is not self:
            for name, slot in self._slots.items():
                if any(item is node for item in slot.items()):
                    return name
            node = node.parentWidget()
        return None

    def current_slot(self) -> str | None:
        """The slot the row is showing, or ``None`` if it is showing none."""
        return None if self._current_slot is _NO_SLOT else self._current_slot

    def is_slot_current(self, name: str) -> bool:
        """Whether slot *name*'s controls belong in the row right now."""
        return self._current_slot is _NO_SLOT or self._current_slot == name

    def slot_names(self) -> tuple[str, ...]:
        return tuple(self._slots)

    # ── geometry ────────────────────────────────────────────────────────────
    def scopeItems(self) -> list[QWidget]:  # noqa: N802 - Qt naming, beside ``actions``
        """The scope zone's widgets, in order — the row's, or the form's while the band is one."""
        if self._form is not None:
            return list(self._form_items[0])
        return [self._scope.itemAt(i).widget() for i in range(self._scope.count())
                if self._scope.itemAt(i).widget() is not None]

    @property
    def scope_host(self) -> QWidget:
        """The widget hosting the scope flow — for tests and for hiding the zone."""
        return self._scope_host

    def action_count(self) -> int:
        return self._actions.count()

    def scope_count(self) -> int:
        return self._scope.count()

    def set_flow_spacing(self, px: int) -> None:
        """The gap between the controls of the scope flow; ``-1`` restores the style's own."""
        self._scope.setSpacing(px)

    def _action_height(self) -> int:
        hint = self._actions.sizeHint().height()
        return hint if hint > 0 else 0

    def _chrome_height(self) -> int:
        m = self.layout().contentsMargins()
        return m.top() + m.bottom()

    def _scope_width_for(self, total_width: int) -> int:
        """Width the scope zone gets once margins and the action zone are taken."""
        m = self.layout().contentsMargins()
        taken = m.left() + m.right() + self._actions.sizeHint().width()
        if self._actions.count():
            taken += self.layout().spacing()
        return max(total_width - taken, 1)

    # Qt asks the parent layout for our height at a given width; answer from the
    # flow at the width the scope zone will actually get. Without this the band
    # inherits QWidget's cached size hint, which is computed from whatever width
    # it happened to have when first shown — for a tab built inside a stacked
    # page that is a narrow transient width, and the flow's "everything wrapped
    # onto one column" answer gets pinned as the band's height for good.
    def hasHeightForWidth(self) -> bool:  # Qt naming
        return True

    def heightForWidth(self, width: int) -> int:  # Qt naming
        if self._form is not None:
            return self._form_height(width)
        scope = self._scope.heightForWidth(self._scope_width_for(width))
        return max(scope, self._action_height(), self.line_height()) + self._chrome_height()

    def minimumSizeHint(self):  # Qt naming
        """One row of controls — never shorter than the action zone.

        ``FlowLayout.heightForWidth`` returns ~0 for an empty scope zone, which
        would let the band collapse behind its own buttons. ``ROW_H`` floors it
        further, so a band of short controls (and a band with nothing in it at
        all) still measures :meth:`band_height`.
        """
        hint = super().minimumSizeHint()
        if self._form is not None:
            hint.setHeight(self._form_height(self.width() or hint.width()))
            return hint
        row = self._scope.heightForWidth(1_000_000)   # unwrapped: a single row
        hint.setHeight(
            max(row, self._action_height(), self.line_height()) + self._chrome_height()
        )
        return hint

    def _form_height(self, width: int) -> int:
        """The form's height at *width* — its rows, wrapped labels and grids."""
        m = self.layout().contentsMargins()
        lay = self._form.host.layout()
        inner = max(width - m.left() - m.right(), 1)
        h = (lay.totalHeightForWidth(inner) if lay.hasHeightForWidth()
             else lay.totalSizeHint().height())
        return h + self._chrome_height()

    def sizeHint(self):  # Qt naming
        hint = super().sizeHint()
        width = self.width() or hint.width()
        hint.setHeight(self.heightForWidth(width))
        return hint
