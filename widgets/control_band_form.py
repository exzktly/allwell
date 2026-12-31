"""A control band laid out as a form: one column, one control per row.

A :class:`~widgets.control_band.ControlBand` is a row: scope controls flowing
from the left, actions pinned right. That is right for a wide pane and wrong for
a narrow sheet, where a flow wraps wherever a label happens to end and leaves
no edge to scan down. :meth:`ControlBand.setForm` hands the band to
:class:`BandForm`, which moves the *same* widgets — nothing is rebuilt, nothing
is copied, so every connection and every later ``setVisible`` / ``setText`` a
page makes still lands — into a form. The form is the **Data** tab of the
inspector the band is lent to (``widgets/inspector.py``), so it holds what the
Data tab holds and nothing else:

* **Data rows** — every scope control (the band's own definition of scope:
  *what data is shown*), then every *panel row*. One control per row: its
  label in a fixed-width column on the left, the control stretched over the
  rest. A label is found wherever the band's builders put it — the caption
  ``add_scope`` bundled with the control, a ``LabeledComboBox``'s painted
  prefix, a button whose text reads "Name: value" — and moved
  into the column, so the control shows only its value. A self-describing
  control (a checkbox, a segmented control added without a label) spans the
  row. A standalone label in the scope (a hint such as "Plots draw one member
  per selected well.") is a caption at the top of the section, not a row.

  A **panel row** is a button that opens a page of the inspector (its
  ``bandPanel`` property is ``"row"``: Fold change, Fit, Colour & split, every
  page row a spec renders, and the face of a picker whose list is such a page,
  Timepoints). Its button reads "Fold change: vs DMSO ›",
  so in the form it is a row like any other — the label in the column — and
  its button is drawn as the design's list row (``widgets.list_row``): no
  button face, the value at the right in the secondary ink, then ›. The whole
  row takes the press, label included. Its value is drawn at the right edge, so
  its name takes only its own width, up to the label column, and the value has
  the rest; a value still too long is cut with an ellipsis, and then the
  tooltip begins with it whole (:class:`_CutValue`). An item that is a plain widget holding
  nothing but such a button is that button's row (:class:`_HeldRow`): a page
  keeps one where the button moves between it and another place while the app
  runs, so the row is drawn as the button arrives and given back as it leaves.

  Every row has a hairline under it (``ControlSheetRow`` in the application
  sheet), as the design's sheet divides its rows.
  A row whose control carries a heading (:data:`HEADING_PROPERTY`) has it
  above it, in the style of the *Actions* heading, unless the row shown before
  it is under the same one: one heading over each run of shown rows, none over
  a run that is all hidden. A row with no heading of its own that follows a
  titled one reads as part of it, so a page that titles some of its rows
  titles every one that can follow them.
* **Actions** — what is left of the action zone: commands and toggles a page
  keeps in its band. A grid of equal-width buttons, enabled ones first, under
  an *Actions* heading below the rows: the rows are the page's settings, which
  is what the tab is opened for, and a command above them outweighs them.
  A section with nothing shown takes no room.

An action that is the **root of an inspector tab** (``bandPanel`` is
``"root"``: the Display button) is not in the form at all: in the inspector
its panel is the tab beside this one, and a button for it would be a second
way to the same place. It is *parked* — kept, hidden, with the visibility its
page gave it — and goes back to the band's row with the rest.

An icon-only button gets its ``sheetText`` property (or the first clause of its
tooltip) as its text, beside its icon, while it is in the form.

The page keeps owning visibility: a row, a grid cell and a section title follow
the visibility of the widget the page shows and hides (the bundle ``add_scope``
made, or the control itself) through :class:`_Mirror`, so a leaf's controls
coming and going (``ControlBand.show_slot``) reshape the form.

Sizes come from the caller (label column, row height, gap) — this module knows
nothing of phone layout. No All-Well coupling.
"""

from __future__ import annotations

import re

import shiboken6
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFontMetrics, QTextDocument
from PySide6.QtWidgets import (
    QAbstractButton, QBoxLayout, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QSizePolicy, QStyle, QStyleOptionButton, QStyleOptionToolButton,
    QStylePainter, QToolButton, QVBoxLayout, QWidget,
)

#: The sections, in the order they are laid out: the page's settings, then its
#: commands.
SECTIONS = ("Data", "Actions")
#: Property a builder sets on an action to say what it is: ``"appearance"``,
#: ``"style"`` and ``"share"`` are what a page gives its band's tab group,
#: ``"tabs"`` the group itself, ``"panel"`` a button that opens an inspector
#: page, ``"action"`` a command.
ROLE_PROPERTY = "bandRole"
#: Property a builder sets on an action whose panel is shown in an inspector:
#: :data:`PANEL_ROOT` when the panel is a tab's first page, :data:`PANEL_ROW`
#: when it is a page reached from a row.
PANEL_PROPERTY = "bandPanel"
PANEL_ROOT = "root"
PANEL_ROW = "row"
#: Property a builder sets on a scope item to file it under a heading of the form (``render_band``'s
#: ``group_titles``). The band's own row draws no heading.
HEADING_PROPERTY = "bandHeading"
#: Property a band's text field carries while it is moved into the form: its row's width is the form's to give, so
#: whoever holds it to a least width of its own (``ui.controls.build._FitPlaceholder``) lets that go meanwhile.
IN_FORM_PROPERTY = "inForm"
#: Given to ``setMinimumWidth`` by a row that asks for no width. A statement to Qt, not a size: 0 means "not set", and
#: the layout then uses the least width of the row's text.
_ASKS_FOR_NONE = 1
#: The band's tab group and what a page gives it. None is shown in the form: the
#: form is a tab of the inspector, whose own tab row chooses the tab there, and
#: the host that shows the form gives Share a permanent place of its own (the
#: foot of a phone).
TAB_ROLES = ("tabs", "appearance", "style", "share")
#: Where :func:`section_of_action` puts an action that is not in the form.
PARKED = "Parked"
#: Property naming the text an icon-only button shows in the form.
SHEET_TEXT_PROPERTY = "sheetText"
#: Most buttons in one grid row.
GRID_COLUMNS = 3
#: A button whose text carries its own label: "Timepoints: 1/3 selected".
_LABELLED_TEXT = re.compile(r"^([^:▾\n]{1,28}): (.+)$", re.S)
#: The fewest characters a combo is let shrink to in a row.
_COMBO_MIN_CHARS = 6
#: Qt's QWIDGETSIZE_MAX — what lifts a width pin.
_QWIDGETSIZE_MAX = 16_777_215


def _ceiling_now(w: QWidget, held: int) -> int:
    """The width ceiling to give *w* back on leaving the form: a desk ceiling (``theme.DESK_CEILING``) at the scale in
    force now, since the type may have changed while the field sat in the form; otherwise the one it had."""
    from ui import theme

    px = w.property(theme.DESK_CEILING)
    return theme.desk_ceiling(int(px)) if px else held


def split_labelled_text(text: str) -> tuple[str, str] | None:
    """``("Timepoints", "1/3 selected")`` for "Timepoints: 1/3 selected", or
    ``None`` for text that carries no label of its own."""
    m = _LABELLED_TEXT.match(text or "")
    return (m.group(1).strip(), m.group(2)) if m else None


def section_of_action(w: QWidget) -> str:
    """Where a widget from the band's action zone goes in the form: a Data
    row, the Actions grid, or — the root of an inspector tab — nowhere."""
    panel = w.property(PANEL_PROPERTY)
    if panel == PANEL_ROOT or w.property(ROLE_PROPERTY) in TAB_ROLES:
        return PARKED
    if panel == PANEL_ROW:
        return "Data"
    return "Actions"


def sheet_text(w: QWidget) -> str:
    """What an icon-only button reads in the form: its ``sheetText``, else the
    first clause of its tooltip ("Show / hide the figure properties panel" ->
    that whole clause is long, which is why builders set ``sheetText``)."""
    named = w.property(SHEET_TEXT_PROPERTY)
    if named:
        return str(named)
    tip = (w.toolTip() or "").strip()
    for stop in (". ", " — ", " (", "\n"):
        tip = tip.split(stop, 1)[0]
    return tip


class _ValueOnly(QObject):
    """Paints a "Label: value" button as just "value" — its label is in the
    row's label column. Only the painting changes: ``text()`` and every later
    ``setText`` the page makes stay whole, so the next paint follows them."""

    def __init__(self, button: QAbstractButton, label: str) -> None:
        super().__init__(button)
        self._prefix = f"{label}: "

    def value(self, text: str) -> str:
        button = self.parent()
        from widgets.summary_button import CHEVRON, has_summary, summary_of

        if isinstance(button, QAbstractButton) and has_summary(button):
            _caption, value = summary_of(button)
            opens = text.rstrip().endswith(CHEVRON)
            return (f"{value} {CHEVRON}" if value else CHEVRON) if opens else value
        if text.startswith(self._prefix):
            return text[len(self._prefix):]
        # "Fit ›": a row that opens a page and has no one value to show.
        bare = self._prefix[:-2]
        if text.startswith(bare + " "):
            return text[len(bare) + 1:]
        return text

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if not isinstance(ev, QEvent) or ev.type() != QEvent.Paint:
            return False
        painter = QStylePainter(obj)
        if isinstance(obj, QToolButton):
            opt = QStyleOptionToolButton()
            obj.initStyleOption(opt)
            opt.text = self.value(obj.text())
            painter.drawComplexControl(QStyle.CC_ToolButton, opt)
        else:
            opt = QStyleOptionButton()
            obj.initStyleOption(opt)
            opt.text = self.value(obj.text())
            painter.drawControl(QStyle.CE_PushButton, opt)
        return True


class _Mirror(QObject):
    """Follows the page's show / hide (and enable) of one item and tells the
    form, which re-shapes the row, cell or section it sits in."""

    def __init__(self, item: QWidget, on_change) -> None:
        super().__init__(item)
        self._on_change = on_change

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if isinstance(ev, QEvent) and ev.type() in (
                QEvent.ShowToParent, QEvent.HideToParent, QEvent.EnabledChange,
                QEvent.Resize):
            self._on_change()
        return False


class _HintFit(QObject):
    """Keeps a sheet caption exactly as tall as its text wraps to at the width it has, never below its own minimum.

    A caption's text is often set by its page after the sheet is built, and the sheet's nested layout does not take the
    new height on its own: the label kept the one line it had when the form was built, so the lines after the first
    were cut off. The caption's minimum height is what the layout cannot ignore, so it follows the label's wrapped
    height on every resize, show and paint (a text change repaints). The wrapped height is measured from the font's
    metrics rather than asked of ``QLabel.heightForWidth``, which is floored at the label's current minimum and so
    could never answer a smaller value than the one set last: a caption whose text shrinks, or whose width grows,
    gives its height back. The minimum is changed only when the measure differs, so the filter does not feed itself.
    """

    def __init__(self, label: QLabel) -> None:
        super().__init__(label)
        self._label = label
        self._floor = label.minimumHeight()      # the page's own minimum: the lower bound
        self._busy = False
        label.installEventFilter(self)

    def release(self) -> None:
        self._label.removeEventFilter(self)

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if self._busy or not isinstance(ev, QEvent) or ev.type() not in (QEvent.Resize, QEvent.Paint, QEvent.Show):
            return False
        label = self._label
        if label.width() <= 0:
            return False
        self._busy = True
        try:
            need = max(self._floor, self._wrapped_height())
            if label.minimumHeight() != need:
                label.setMinimumHeight(need)
        finally:
            self._busy = False
        return False

    def _wrapped_height(self) -> int:
        """The height the label's text takes wrapped to its width, with the label's margins and frame."""
        label = self._label
        margins = label.contentsMargins()
        room = max(label.width() - margins.left() - margins.right() - 2 * label.indent() * (label.indent() > 0), 1)
        text = label.text()
        if label.textFormat() == Qt.RichText or (label.textFormat() == Qt.AutoText and re.search(r"<[A-Za-z/]", text)):
            doc = QTextDocument()
            doc.setDefaultFont(label.font())
            doc.setHtml(text)
            doc.setTextWidth(room)
            body = int(doc.size().height() + 0.999)
        else:
            body = QFontMetrics(label.font()).boundingRect(0, 0, room, 100_000, int(Qt.TextWordWrap), text).height()
        return body + margins.top() + margins.bottom()


class _PressThrough(QObject):
    """Makes a whole row press its button: a press that lands on the row's label or margin, which take no press of
    their own, clicks the button the row is for."""

    def __init__(self, row: QWidget, button: QAbstractButton) -> None:
        super().__init__(row)
        self._button = button

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if not isinstance(ev, QEvent) or ev.type() not in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease):
            return False
        if ev.button() != Qt.LeftButton or not (self._button.isEnabled() and self._button.isVisible()):
            return False
        if ev.type() == QEvent.MouseButtonRelease and obj.rect().contains(ev.position().toPoint()):
            self._button.click()
        return True


class _NameWidth(QObject):
    """Holds a list row's name to its own text's width, up to the label column, through every change of type."""

    def __init__(self, cap: QLabel, column: int) -> None:
        super().__init__(cap)
        self._cap, self._column = cap, column
        cap.installEventFilter(self)
        self._fit()

    def _fit(self) -> None:
        from widgets.list_row import text_width

        needed = text_width(self._cap.font(), self._cap.text())
        width = min(self._column, needed)
        # A name that fits is never wrapped: at its exact width a wrapping label broke "Color & split" in two.
        if self._cap.wordWrap() != (needed > self._column):
            self._cap.setWordWrap(needed > self._column)
        if self._cap.maximumWidth() != width or self._cap.minimumWidth() != width:
            self._cap.setFixedWidth(width)

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if isinstance(ev, QEvent) and ev.type() in (QEvent.FontChange, QEvent.StyleChange, QEvent.Polish):
            self._fit()
        return False


class _CutValue(QObject):
    """While a list row is too narrow for its value, the tooltip begins with the button's whole text, ahead of what it
    said before, and the button says the cut is on purpose (``elidesText``). :meth:`release` gives both back."""

    def __init__(self, button: QAbstractButton) -> None:
        super().__init__(button)
        self._button = button
        self._tip = self._shown = button.toolTip()          # the page's own tooltip, and the one set here
        self._mark = button.property("elidesText")
        button.installEventFilter(self)         # the row's first resize and paint make the first check

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if not isinstance(ev, QEvent):
            return False
        if ev.type() == QEvent.ToolTipChange and obj.toolTip() != self._shown:
            self._tip = obj.toolTip()                       # the page rewrote it
            self._check()
        elif ev.type() in (QEvent.Resize, QEvent.Paint, QEvent.FontChange, QEvent.StyleChange):
            self._check()                                   # a paint follows a changed value and a ring of focus
        return False

    def _check(self) -> None:
        from widgets.list_row import painter_of
        from widgets.summary_button import plain_text

        button = self._button
        cut = painter_of(button) is not None and painter_of(button).value_cut(button)
        tip = "\n\n".join(t for t in (plain_text(button.text()), self._tip) if t) if cut else self._tip
        self._shown = tip
        if button.toolTip() != tip:
            button.setToolTip(tip)
        button.setProperty("elidesText", True if cut else self._mark)

    def release(self) -> None:
        self._button.removeEventFilter(self)
        self._button.setToolTip(self._tip)
        self._button.setProperty("elidesText", self._mark)
        self.deleteLater()


class _HeldRow(QObject):
    """The row of an item that is a plain widget holding a panel row's button: the row reads as the button's row for
    as long as the button is in the item. The page may take the button out while the form stands (the Plotting pages'
    *Observations* stands on their tab row at the desk and in this slot in phone layout and in Split View), and every
    change made to the button is then taken back, so it is where it goes as it was."""

    def __init__(self, form: "BandForm", row: QWidget, item: QWidget) -> None:
        super().__init__(row)
        self._form, self._row, self._item = form, row, item
        self._button: QAbstractButton | None = None
        self._undo: list = []
        item.installEventFilter(self)
        self._follow()

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if isinstance(ev, QEvent) and ev.type() in (QEvent.ChildAdded, QEvent.ChildRemoved):
            self._follow()
        return False

    def _follow(self) -> None:
        if not (shiboken6.isValid(self._item) and shiboken6.isValid(self._row)):
            return                              # the form is going with its host
        button = _held_row_button(self._item)
        if button is self._button:
            return
        self._drop()
        if button is None:
            return
        self._button = button
        presser = _PressThrough(self._row, button)          # the whole row opens the page
        self._row.installEventFilter(presser)
        from widgets.list_row import ring_the_row

        self._undo.append(lambda p=presser: (self._row.removeEventFilter(p), p.deleteLater()))
        self._undo.append(ring_the_row(self._row, button))
        title = self._form._label_from_button(button, self._undo)
        if title:
            cap = self._form._caption(title, self._row)
            _NameWidth(cap, self._form._label_width)
            self._row.layout().insertWidget(0, cap, 0, Qt.AlignVCenter)
            self._undo.append(lambda c=cap: (c.hide(), c.deleteLater()))
        self._form._stretch(button, self._undo)

    def _drop(self) -> None:
        undo, self._undo, self._button = self._undo, [], None
        for fn in reversed(undo):
            fn()

    def release(self) -> None:
        self._item.removeEventFilter(self)
        self._drop()


def _held_widgets(item: QWidget) -> list[QWidget]:
    return item.findChildren(QWidget, options=Qt.FindDirectChildrenOnly)


def _held_row_button(item: QWidget) -> QAbstractButton | None:
    """The panel row's button *item* holds, when it holds that and nothing else."""
    held = _held_widgets(item)
    if len(held) == 1 and isinstance(held[0], QAbstractButton) and held[0].property(PANEL_PROPERTY) == PANEL_ROW:
        return held[0]
    return None


def _can_hold_a_row(item: QWidget) -> bool:
    """Whether *item* is a plain widget that holds a panel row's button and nothing else — or nothing at the moment,
    its button being elsewhere."""
    if type(item) is not QWidget or not isinstance(item.layout(), QBoxLayout):
        return False
    return not _held_widgets(item) or _held_row_button(item) is not None


class BandForm:
    """The form one band is laid out as while it is in a narrow sheet. Built by
    ``ControlBand.setForm(True)``, undone by :meth:`undo`."""

    def __init__(self, host: QWidget, scope: list[QWidget], actions: list[QWidget], *,
                 label_width: int, row_height: int, gap: int, rebuild=None) -> None:
        self.host = host
        #: ``rebuild(item) -> (widget, label) | None``: a fresh control for *item*, made for the form, or ``None`` to
        #: move *item* itself. The host passes it (phone layout's sheet builds a control rendered from a spec anew on
        #: its page's binder); this module knows nothing of what it builds.
        self._rebuild = rebuild
        self._label_width = label_width
        self._row_height = row_height
        self._gap = gap
        self._undo: list = []          # callables, run in reverse by undo()
        self._mirrors: list[_Mirror] = []
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(gap)
        self._sections: dict[str, dict] = {}
        self._headings: dict[QWidget, QLabel] = {}      # by the Data row each stands above
        for name in SECTIONS:
            self._sections[name] = self._section(name)
        # The tabs above the form already say "Data"; a second heading is noise.
        self._sections["Data"]["title"].hide()
        #: Holds the actions that are not in the form (a tab's root button).
        self._park = QWidget(host)
        self._park.hide()
        self._parked: list[QWidget] = []
        for item in scope:
            self._add_scope(item)
        for item in actions:
            where = section_of_action(item)
            if where == PARKED:
                hidden = item.isHidden()
                item.setParent(self._park)
                item.setHidden(hidden)      # setParent hides; the page's choice is kept
                self._parked.append(item)
            elif where == "Data":
                self._add_scope(item)
            else:
                self._sections[where]["buttons"].append(item)
                self._adopt_button(item)
        self._watch(host)               # a new width may want fewer columns
        self._pack("Actions")
        self.sync()

    # ── building ────────────────────────────────────────────────────────────
    def _section(self, name: str) -> dict:
        box = QWidget(self.host)
        box.setObjectName("ControlSheetSection")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(self._gap)
        title = QLabel(name.upper(), box)
        title.setObjectName("ControlSheetSectionTitle")
        lay.addWidget(title)
        captions = QVBoxLayout()
        captions.setSpacing(0)
        lay.addLayout(captions)
        if name == "Data":
            body = QVBoxLayout()
            body.setSpacing(self._gap)
        else:
            body = QGridLayout()
            body.setHorizontalSpacing(self._gap)
            body.setVerticalSpacing(self._gap)
        lay.addLayout(body)
        self.host.layout().addWidget(box)
        return {"box": box, "title": title, "captions": captions, "body": body,
                "rows": [], "buttons": [], "hints": []}

    def _watch(self, item: QWidget) -> None:
        mirror = _Mirror(item, self.sync)
        item.installEventFilter(mirror)
        self._mirrors.append(mirror)

    def _add_scope(self, item: QWidget) -> None:
        from widgets.flow_layout import FLOW_BREAK

        if item.property(FLOW_BREAK):        # a row's line break: a form is one row per control already
            return
        sec = self._sections["Data"]
        hidden = item.isHidden()
        if isinstance(item, QLabel):        # a hint: a caption, not a row
            wrap, floor = item.wordWrap(), item.minimumHeight()
            item.setWordWrap(True)
            fit = _HintFit(item)
            item.setProperty("sheetHint", True)
            self._repolish(item)
            sec["captions"].addWidget(item)
            item.setHidden(hidden)
            sec["hints"].append(item)
            self._undo.append(lambda i=item, w=wrap, f=fit, m=floor: (
                f.release(), i.setMinimumHeight(m), i.setWordWrap(w), i.setProperty("sheetHint", None),
                self._repolish(i)))
            self._watch(item)
            return
        fresh = self._rebuild(item) if self._rebuild is not None else None
        if fresh is not None:
            self._add_rebuilt(item, *fresh)
            return
        label = self._take_label(item)
        row = self._row(sec)
        rl = row.layout()
        holds = _can_hold_a_row(item)
        if not label:
            self._seat_group(item)
        # A summary's button may sit in the band's caption group (``widgets.control_band.SummaryGroup``), which hands
        # it over as its face: the row is pressed through to the button either way.
        face = item.faceButton() if callable(getattr(item, "faceButton", None)) else item
        if isinstance(face, QAbstractButton) and face.property(PANEL_PROPERTY) == PANEL_ROW:
            presser = _PressThrough(row, face)      # the whole row opens the page
            row.installEventFilter(presser)
            from widgets.list_row import ring_the_row

            self._undo.append(ring_the_row(row, face))
        if isinstance(label, QLabel):       # the page's own caption, moved
            self._seat_caption(label, row, rl)
        elif label:
            cap = self._caption(label, row)
            if isinstance(face, QAbstractButton) and face.property(PANEL_PROPERTY) == PANEL_ROW:
                _NameWidth(cap, self._label_width)
            rl.addWidget(cap, 0, Qt.AlignVCenter)
        self._stretch(item)
        if item.layout() is not None and not holds:      # a held button is dressed, and undressed, by ``_HeldRow``
            for child in item.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
                if not isinstance(child, QLabel):
                    self._stretch(child)
        self._let_combos_shrink(item)
        self._let_fields_shrink(item)
        rl.addWidget(item, 1)
        item.setHidden(hidden)
        sec["body"].addWidget(row)
        sec["rows"].append((row, item))
        self._watch(item)
        if holds:
            self._undo.append(_HeldRow(self, row, item).release)

    def _seat_group(self, item: QWidget) -> None:
        """A band group — several fields the page keeps together, each with its label above it (``render_band``'s
        ``LabelledField`` parts) — stacked one field to a line, each label in the sheet's label column beside its
        field, so a sheet sets every label one way. Left as the band had them, a group's labels stood above its
        fields among rows whose labels stood beside theirs, and a field the desk band holds under a ceiling stayed
        that narrow ("DAPI …" in a column 110 px wide)."""
        from widgets.labelled_field import LabelledField

        lay = item.layout()
        parts = [c for c in item.findChildren(LabelledField, options=Qt.FindDirectChildrenOnly)]
        if not isinstance(lay, QBoxLayout) or len(parts) < 2:
            return
        direction, spacing = lay.direction(), lay.spacing()
        lay.setDirection(QBoxLayout.TopToBottom)
        lay.setSpacing(self._gap)
        self._undo.append(lambda lo=lay, d=direction, sp=spacing: (lo.setDirection(d), lo.setSpacing(sp)))
        for part in parts:
            part.setLabelBeside(self._label_width, self._gap)
            part.label().setProperty("sheetLabel", True)
            self._repolish(part.label())
            self._stretch(part.control())
            self._undo.append(lambda p=part: (p.setLabelBeside(None), p.label().setProperty("sheetLabel", None),
                                              self._repolish(p.label())))

    def _add_rebuilt(self, item: QWidget, widget: QWidget, label: str) -> None:
        """A row holding a control built for the form: *item* stays the band's, parked out of sight, and the row
        follows its visibility (the page shows and hides *item* as before, and :meth:`sync` mirrors it)."""
        sec = self._sections["Data"]
        hidden = item.isHidden()
        item.setParent(self._park)
        item.setHidden(hidden)          # setParent hides; the page's choice is kept
        row = self._row(sec)
        rl = row.layout()
        if label:
            rl.addWidget(self._caption(label, row), 0, Qt.AlignVCenter)
        widget.setParent(row)
        self._stretch(widget)
        self._let_combos_shrink(widget)
        rl.addWidget(widget, 1)
        sec["body"].addWidget(row)
        sec["rows"].append((row, item))
        self._watch(item)

    def _caption(self, text: str, row: QWidget) -> QLabel:
        """A row's name, in the label column."""
        cap = QLabel(text, row)
        cap.setObjectName("ControlSheetLabel")
        cap.setWordWrap(True)
        cap.setFixedWidth(self._label_width)
        return cap

    def _row(self, sec: dict) -> QWidget:
        """An empty row of *sec*: a touch row tall, its hairline under it."""
        row = QWidget(sec["box"])
        row.setObjectName("ControlSheetRow")
        row.setAttribute(Qt.WA_StyledBackground, True)      # the hairline is a style-sheet border
        row.setMinimumHeight(self._row_height)
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(self._gap)
        return row

    def _seat_caption(self, cap: QLabel, row: QWidget, rl: QHBoxLayout) -> None:
        """Move a page's own caption label into the row's label column — the
        label itself, so a page that rewrites it ("ON threshold" -> "ON spots")
        is still read."""
        group = cap.parentWidget()
        glay = group.layout()
        index = glay.indexOf(cap)
        wrap, lo, hi = cap.wordWrap(), cap.minimumWidth(), cap.maximumWidth()
        hidden = cap.isHidden()
        glay.removeWidget(cap)
        cap.setParent(row)
        cap.setWordWrap(True)
        cap.setFixedWidth(self._label_width)
        cap.setProperty("sheetLabel", True)
        self._repolish(cap)
        rl.addWidget(cap, 0, Qt.AlignVCenter)
        cap.setHidden(hidden)

        def _home(c=cap, g=group, gl=glay, i=index, w=wrap, a=lo, b=hi):
            h = c.isHidden()
            c.setParent(g)
            gl.insertWidget(i, c)
            c.setHidden(h)
            c.setWordWrap(w)
            c.setMinimumWidth(a)
            c.setMaximumWidth(b)
            c.setProperty("sheetLabel", None)
            self._repolish(c)
        self._undo.append(_home)

    def _take_label(self, item: QWidget) -> str | QLabel:
        """The item's label, moved out of the item: a bundled caption moved
        into the label column (returned as the label itself), a combo's painted
        prefix dropped, a button painted as its value only. ``""`` for an item
        that describes itself."""
        face = getattr(item, "faceButton", None)
        if callable(face):
            # A widget round one face button (a multi-select picker): the face reads "Label: value", as a button does.
            return self._label_from_button(face())
        lay = item.layout()
        if isinstance(lay, QBoxLayout):
            first = lay.itemAt(0).widget() if lay.count() else None
            # The caption ``add_scope`` bundled, or one a page bundled itself
            # (a row that starts with a label and holds a control after it), or
            # the label a ``LabelledField`` sets above its control.
            if isinstance(first, QLabel) and lay.count() > 1 and first.text():
                stretches = [lay.stretch(i) for i in range(lay.count())]
                for i in range(1, lay.count()):
                    lay.setStretch(i, 1)
                self._undo.append(lambda lo=lay, s=stretches: [
                    lo.setStretch(i, v) for i, v in enumerate(s) if i < lo.count()])
                return first
            return ""
        if hasattr(item, "setLabelShown") and hasattr(item, "label") and item.label():
            item.setLabelShown(False)
            self._undo.append(lambda i=item: i.setLabelShown(True))
            return item.label()
        if isinstance(item, QAbstractButton) and not isinstance(item, QCheckBox):
            return self._label_from_button(item)
        return ""

    def _label_from_button(self, item: QAbstractButton, undo: list | None = None) -> str:
        """A "Label: value" button's label, the button painted as its value only (``""`` when it has none). *undo*
        takes the change back (the form's own list unless given)."""
        undo = self._undo if undo is None else undo
        if item.property(PANEL_PROPERTY) == PANEL_ROW:
            # A row that opens a page: its title in the label column, the button drawn as a list row — its value
            # at the right in the secondary ink, then › — which every later ``setText`` the page makes still feeds.
            from widgets.list_row import make_list_row, undo_list_row
            from widgets.summary_button import summary_of

            title, _value = summary_of(item)
            if not title:
                return ""
            policy, least = item.sizePolicy(), item.minimumWidth()
            make_list_row(item, caption=False, hairline=False)
            # The row cuts its own value short, so it asks for no width: a button's least width is its text's, and a
            # long value held the whole form wider than the inspector, with every row's › past its edge.
            item.setMinimumWidth(_ASKS_FOR_NONE)
            undo.append(lambda i=item, p=policy, w=least: (
                undo_list_row(i), i.setSizePolicy(p), i.setMinimumWidth(w)))
            undo.append(_CutValue(item).release)
            return title
        from widgets.summary_button import has_summary, summary_of

        parts = summary_of(item) if has_summary(item) else split_labelled_text(item.text())
        if parts is not None:
            painter = _ValueOnly(item, parts[0])
            item.installEventFilter(painter)
            item.setProperty("sheetValue", True)
            self._repolish(item)
            item.update()
            undo.append(lambda i=item, f=painter: (
                i.removeEventFilter(f), f.deleteLater(),
                i.setProperty("sheetValue", None), self._repolish(i), i.update()))
            # A button's text doubles a literal "&" (a lone one marks a shortcut letter); the form's label is a
            # QLabel, which would show both.
            return parts[0].replace("&&", "&")
        return ""

    def _stretch(self, w: QWidget, undo: list | None = None) -> None:
        """Let *w* fill the row's control column: expanding, and with any width
        limit lifted — a pin (a touch stepper pins its width) or a ceiling the
        desk band keeps a field under — every one given back after. Every
        control of the form starts and ends where the column does. *undo* gives it back (the form's own list unless
        given)."""
        undo = self._undo if undo is None else undo
        policy = w.sizePolicy()
        w.setSizePolicy(QSizePolicy.Expanding, policy.verticalPolicy())
        undo.append(lambda i=w, p=policy: i.setSizePolicy(p))
        hi = w.maximumWidth()
        if hi < _QWIDGETSIZE_MAX:
            lo = w.minimumWidth()
            if lo == hi:
                w.setMinimumWidth(0)
            w.setMaximumWidth(_QWIDGETSIZE_MAX)
            undo.append(lambda i=w, a=lo, b=hi: (i.setMaximumWidth(_ceiling_now(i, b)), i.setMinimumWidth(a)))

    def _let_combos_shrink(self, item: QWidget) -> None:
        """A combo sized to its longest entry holds a narrow row wider than the
        sheet; in a row it shrinks to a few characters and elides instead.
        Every combo in the form reads alike: the application's sheet draws them all."""
        combos = [item] if isinstance(item, QComboBox) else item.findChildren(QComboBox)
        for c in combos:
            pol, n = c.sizeAdjustPolicy(), c.minimumContentsLength()
            c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            c.setMinimumContentsLength(_COMBO_MIN_CHARS)
            self._undo.append(lambda c=c, p=pol, n=n: (
                c.setSizeAdjustPolicy(p), c.setMinimumContentsLength(n)))

    def _let_fields_shrink(self, item: QWidget) -> None:
        """A text field held as wide as its placeholder held the whole form wider than the inspector; in a row it
        takes the column and Qt cuts the placeholder short with an ellipsis."""
        fields = [item] if isinstance(item, QLineEdit) else item.findChildren(QLineEdit)
        for field in fields:
            field.setProperty(IN_FORM_PROPERTY, True)
            self._undo.append(lambda i=field: i.setProperty(IN_FORM_PROPERTY, None))

    def _adopt_button(self, w: QWidget) -> None:
        # Fills its cell both ways, so every cell in a row is one size; the
        # grid's rows are at least a touch row tall (``_pack``).
        policy = w.sizePolicy()
        w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._undo.append(lambda i=w, p=policy: i.setSizePolicy(p))
        if isinstance(w, QToolButton) and not w.text():
            style = w.toolButtonStyle()
            w.setText(sheet_text(w))
            w.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            self._undo.append(lambda i=w, s=style: (i.setText(""), i.setToolButtonStyle(s)))
        if isinstance(w, QToolButton) and w.objectName() == "IconButton":
            # A flat icon button (``IconButton``, the Properties toggle) is
            # transparent, which would leave it the one cell in the grid
            # without a button's fill and edge. In the sheet it carries
            # ``sheetButton``, which the phone sheet draws as a button like its
            # neighbours; the band gets its own look back when the form is undone.
            w.setProperty("sheetButton", True)
            self._repolish(w)
            self._undo.append(lambda i=w: (i.setProperty("sheetButton", None), self._repolish(i)))
        self._watch(w)

    @staticmethod
    def _repolish(w: QWidget) -> None:
        w.style().unpolish(w)
        w.style().polish(w)

    # ── following the page ──────────────────────────────────────────────────
    def _pack(self, name: str) -> None:
        """Lay a button section out as equal-width cells, shown buttons only,
        enabled first: a button that cannot be pressed now is not left between
        two that can."""
        sec = self._sections[name]
        grid: QGridLayout = sec["body"]
        shown = [w for w in sec["buttons"] if not w.isHidden()]
        shown.sort(key=lambda w: not w.isEnabled())
        cols = self._columns(shown)
        if sec.get("packed") == (cols, [id(w) for w in shown]):
            return                      # already laid out like this
        sec["packed"] = (cols, [id(w) for w in shown])
        for w in sec["buttons"]:
            hidden = w.isHidden()
            grid.removeWidget(w)
            w.setParent(sec["box"])
            w.setHidden(hidden)
        for c in range(GRID_COLUMNS):
            grid.setColumnStretch(c, 1 if c < cols else 0)
        for i, w in enumerate(shown):
            grid.addWidget(w, i // cols, i % cols)
        rows = (len(shown) + cols - 1) // cols
        for r in range(max(rows, grid.rowCount())):
            # An emptied row keeps no height: a grid reserves a minimum even
            # for a row with nothing left in it.
            grid.setRowMinimumHeight(r, self._row_height if r < rows else 0)

    def _columns(self, shown: list[QWidget]) -> int:
        """Up to ``GRID_COLUMNS`` equal cells a row — two rows of two rather
        than three and one — and fewer when the widest button would not fit
        its cell at the form's width, so a long label never pushes the grid
        wider than the sheet."""
        n = len(shown)
        cols = 2 if n == 4 else max(1, min(GRID_COLUMNS, n))
        width = self.host.width()
        if width > 0 and shown:
            widest = max(w.sizeHint().width() for w in shown)
            while cols > 1 and cols * widest + (cols - 1) * self._gap > width:
                cols -= 1
        return cols

    def sync(self) -> None:
        """Match every row and section title to what the page shows now."""
        if self._packing:
            return
        self._packing = True
        try:
            for name, sec in self._sections.items():
                for row, item in sec["rows"]:
                    row.setVisible(not item.isHidden())
                if name == "Data":
                    self._sync_headings()
                else:
                    self._pack(name)
                any_shown = (any(not i.isHidden() for _r, i in sec["rows"])
                             or any(not w.isHidden() for w in sec["buttons"])
                             or any(not h.isHidden() for h in sec["hints"]))
                sec["box"].setVisible(any_shown)
        finally:
            self._packing = False

    _packing = False

    def _sync_headings(self) -> None:
        """Stand each heading above the first shown row of its run, and hide it where its rows are."""
        sec = self._sections["Data"]
        above = ""                  # the heading the last shown row is under
        for row, item in sec["rows"]:
            title = item.property(HEADING_PROPERTY) or ""
            starts = False
            if not item.isHidden():
                starts, above = bool(title) and title != above, title
            head = self._headings.get(row)
            if head is None and starts:
                head = self._headings[row] = QLabel(title.upper(), sec["box"])
                head.setObjectName("ControlSheetSectionTitle")
                sec["body"].insertWidget(sec["body"].indexOf(row), head)
            if head is not None:
                head.setVisible(starts)

    def rows(self, section: str) -> list[tuple[QWidget, QWidget]]:
        """``(row, item)`` for every Data row — for tests and the shell."""
        return list(self._sections[section]["rows"])

    def section_box(self, section: str) -> QWidget:
        return self._sections[section]["box"]

    def buttons(self, section: str) -> list[QWidget]:
        return list(self._sections[section]["buttons"])

    def parked(self) -> list[QWidget]:
        """The actions kept out of the form: the roots of inspector tabs."""
        return list(self._parked)

    def hints(self) -> list[QLabel]:
        return list(self._sections["Data"]["hints"])

    # ── undoing ─────────────────────────────────────────────────────────────
    def undo(self) -> None:
        """Take every adjustment back. The caller moves the widgets home."""
        for m in self._mirrors:
            parent = m.parent()
            if parent is not None:
                parent.removeEventFilter(m)
            m.deleteLater()
        self._mirrors = []
        for fn in reversed(self._undo):
            fn()
        self._undo = []
