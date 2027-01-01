"""Layout defects a person finds by looking, found by measuring a live window.

``tests/test_every_page_renders.py`` renders every page of the full app, with data,
at a desktop and at a phone's two shapes, and runs :func:`check_window` on each. The
checks are the defects a manual sweep found, written as measurements:

* ``text`` — a label or button whose text is wider (or, wrapped, taller) than the room it
  was given, so the screen shows it cut off;
* ``scroll`` — a scroll area whose content is wider than its viewport with no horizontal
  scroll bar, so the rest cannot be reached;
* ``window`` — a widget that extends past the window's right edge outside any scroll area;
* ``cut off`` — a control inside a scroll area that runs past the area's right edge (or the window's) while the area
  shows no horizontal scroll bar and its content as a whole fits: the control is wider than the row it was given, its
  layout spilled it over the edge, and its end is simply not drawn (:func:`cut_off_controls`);
* ``figure`` — matplotlib text (a title, an axis label, a note) that falls outside its figure;
* ``overlap`` — matplotlib text that overlaps other text (a legend over a panel title);
* ``ticks`` — neighbouring tick labels that run into each other ("10 11 12" drawn as "101112"), or side by side
  stand closer than a word space, which reads the same;
* ``sliver`` — a scrollable area squeezed to a fraction of the window;
* ``table`` — an item view that needs a sideways scroll to show its columns;
* ``sheet`` — the phone's ⚙ Controls sheet with content wider than itself, scroll bar or not;
* ``menu`` — the phone's page button naming a page that is not the one on screen, or showing a name whose
  ampersand Qt read as a keyboard mnemonic ("Validate & Repair" drawn as "Validate ̲Repair");
* ``spec label`` / ``spec value`` / ``spec reason`` — a control rendered from a spec (``ui/controls``) whose label
  is missing or cut off, which shows something other than its bound state, or which is greyed without saying why;
* ``default`` — a dialog whose one primary button is not its default, so Enter goes elsewhere;
* ``caret`` — a button with a menu that draws two arrows, one large and one small: a "▾" in its text *and* the
  menu indicator Qt paints for any button with a menu (:func:`draws_two_carets`).

Each tolerance is calibrated so the **desktop** is clean on a data-filled app: a check that
fires at the desk is a false alarm or a desk defect, and either way gets looked at.
"""

from __future__ import annotations

import html
import re
from typing import NamedTuple

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractItemView, QAbstractScrollArea, QAbstractSpinBox, QComboBox, QHeaderView, QLabel,
    QLineEdit, QScrollArea, QSizePolicy, QSlider, QStyle, QStyleOptionComboBox, QStyleOptionFrame, QWidget,
)

from review.core.tick_fit import neighbours_apart, run_together

#: Pixels of slack before a measurement counts: font rounding, margins, a frame.
TEXT_SLACK_PX = 6
WRAPPED_SLACK_PX = 8
SCROLL_SLACK_PX = 8
#: A table that is 24 px wider than its viewport has a scroll bar for it and loses nothing a reader needs.
TABLE_SLACK_PX = 24
#: A scrollable area shorter than this fraction of the window is a sliver.
SLIVER_FRACTION = 0.30


class Finding(NamedTuple):
    check: str
    widget: str
    detail: str

    def __str__(self) -> str:
        return f"[{self.check}] {self.widget}: {self.detail}"


def _plain(text: str) -> str:
    """The text as drawn: markup removed and ``&&`` read as ``&``, a single ``&`` dropped."""
    text = re.sub(r"<[^>]+>", "", text or "")
    return text.replace("&&", "\0").replace("&", "").replace("\0", "&")


def _rich_plain(text: str) -> str:
    """A rich-text label's text as drawn: line breaks kept, other markup removed and entities read as the characters
    they stand for. A message written through ``html.escape`` (a notice's) carries ``&#x27;`` for each apostrophe, and
    measured as six characters each the Statistics notice read a line longer than it draws."""
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def _label_text(label: QLabel) -> str:
    """The text a label to be measured draws: rich text as :func:`_rich_plain` reads it, plain text as :func:`_plain`."""
    fmt = label.textFormat()
    if fmt == Qt.RichText or (fmt == Qt.AutoText and re.search(r"<[A-Za-z/][^>]*>", label.text() or "")):
        return _rich_plain(label.text())
    return _plain(label.text())


def _drawn(label: QLabel) -> str:
    """The text *label* draws. A ``widgets.elided_label.ElidedLabel`` (an inspector row's caption) paints its literal
    text, an ampersand included; any other label draws its text as Qt does (:func:`_plain`)."""
    from widgets.elided_label import ElidedLabel

    return label.text() if isinstance(label, ElidedLabel) else _plain(label.text())


def _name(w: QWidget) -> str:
    return f"{type(w).__name__}#{w.objectName()}" if w.objectName() else type(w).__name__


def visible_widgets(window: QWidget) -> list[QWidget]:
    out = []
    for w in window.findChildren(QWidget):
        try:
            if w.isVisibleTo(window) and not w.isWindow():
                out.append(w)
        except RuntimeError:
            continue            # deleted while the list was walked
    return out


def _widest_line(fm: QFontMetrics, text: str) -> int:
    return max((fm.horizontalAdvance(line) for line in text.split("\n")), default=0)


#: The dynamic property a widget sets when it shortens its own text on purpose, with an ellipsis, and carries the
#: whole of it in its tooltip (``widgets.elided_label.ElidedLabel``, ``widgets.check_row.CheckRow``): a short row
#: shows less, and a tap or a hover shows all. :func:`clipped_text` reads such a widget as fitted, not clipped. A row
#: too wide for its page is still found on its own (``scroll``, ``sheet``, ``cut off``), so a squeezed caption never
#: hides an overflowing row.
ELIDES = "elidesText"


#: A dynamic property on an item view that scrolls sideways inside itself on purpose: it has more columns than a phone is
#: wide, keeps its header, and the user reaches each column by dragging the table, as in any spreadsheet.
#: :func:`wide_tables` reads it as a table that shows its columns the one way a table of that width can.
SCROLLS_SIDEWAYS = "scrollsSideways"


def _elides_on_purpose(w: QWidget) -> bool:
    # The whole text leads the tooltip; a description may follow it as a second paragraph. A combo marks itself too
    # (``widgets.elided_combo``) but has no ``text()``: :func:`clipped_fields` judges it.
    if isinstance(w, QComboBox) or not hasattr(w, "text"):
        return bool(w.property(ELIDES))
    return bool(w.property(ELIDES)) and w.toolTip().split("\n\n", 1)[0] in (w.text(), _plain(w.text()))


def clipped_text(window: QWidget) -> list[Finding]:
    found = []
    for w in visible_widgets(window):
        try:
            if _elides_on_purpose(w):
                continue
            if isinstance(w, QLabel) and w.text() and not w.pixmap():
                text = _label_text(w)
                if not text.strip():
                    continue
                fm, room = QFontMetrics(w.font()), w.contentsRect()
                if w.wordWrap():
                    need = fm.boundingRect(0, 0, max(room.width(), 1), 10_000, int(Qt.TextWordWrap), text).height()
                    if need > room.height() + WRAPPED_SLACK_PX:
                        found.append(Finding("text", _name(w), f"wrapped text needs {need}px, has {room.height()}px: {text[:40]!r}"))
                    # A label breaks its text at spaces, after a hyphen or a slash and at a zero-width space (measured:
                    # not after an underscore or a dot): a piece wider than the label is cut off at the label's edge
                    # however many lines the rest takes, and the height above, which Qt computes for the lines it could
                    # make, says nothing of it.
                    pieces = [piece for part in re.split(r"[\s\u200b]+", text) for piece in re.split(r"(?<=[/-])", part)]
                    word = max(pieces, key=lambda piece: fm.horizontalAdvance(piece))
                    if fm.horizontalAdvance(word) > room.width() + TEXT_SLACK_PX:
                        found.append(Finding("text", _name(w), f"word {fm.horizontalAdvance(word)}px wide in {room.width()}px "
                                                               f"and a label breaks only at spaces, hyphens and slashes: {word[:40]!r}"))
                elif room.width() > 0 and _widest_line(fm, text) > room.width() + TEXT_SLACK_PX:
                    found.append(Finding("text", _name(w), f"text {_widest_line(fm, text)}px wide in {room.width()}px: {text[:40]!r}"))
            elif isinstance(w, QAbstractButton) and w.text() and w.width() > 0:
                text = _plain(w.text())
                need = _widest_line(QFontMetrics(w.font()), text) + 8
                if need > w.width() + TEXT_SLACK_PX:
                    found.append(Finding("text", _name(w), f"button text needs {need}px, has {w.width()}px: {text[:40]!r}"))
        except RuntimeError:
            continue
    return found


def _combo_room(w: QComboBox) -> int:
    """The width a combo's style gives its current text: the edit field, inside the frame and left of the arrow."""
    opt = QStyleOptionComboBox()
    opt.initFrom(w)
    opt.editable = w.isEditable()
    opt.currentText = w.currentText()
    rect = w.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, w)
    return rect.width()


def clipped_fields(window: QWidget) -> list[Finding]:
    """Text a field cuts without saying so: a combo's chosen entry, an empty field's placeholder, a table's header.

    :func:`clipped_text` reads labels and buttons; these three draw their text through their own style, which clips
    it at the field's edge with no ellipsis — "Mean Intens", a header reading "oble". A widget that
    shortens its own text on purpose and carries the whole of it in its tooltip (:data:`ELIDES`) is fitted."""
    found = []
    for w in visible_widgets(window):
        try:
            if isinstance(w, QComboBox) and not w.isEditable():
                text = w.currentText()
                if not text.strip() or _elides_on_purpose_combo(w):
                    continue
                need, room = QFontMetrics(w.font()).horizontalAdvance(text), _combo_room(w)
                if room > 0 and need > room + TEXT_SLACK_PX:
                    found.append(Finding("field", _name(w), f"combo text {need}px wide in {room}px: {text[:40]!r}"))
            elif isinstance(w, QLineEdit) and not w.text() and w.placeholderText().strip():
                text = w.placeholderText()
                margins = w.textMargins()
                # The text's rect as the style lays it out, inside the style sheet's padding (``contentsRect`` is
                # not: a 70 px field with 12 px of padding a side wrote "not…" for "not set" and passed), less
                # the line edit's own 2 px a side.
                opt = QStyleOptionFrame()
                opt.initFrom(w)
                opt.lineWidth = w.style().pixelMetric(QStyle.PM_DefaultFrameWidth, opt, w)
                rect = w.style().subElementRect(QStyle.SE_LineEditContents, opt, w)
                room = rect.width() - margins.left() - margins.right() - 4
                need = QFontMetrics(w.font()).horizontalAdvance(text)
                if room > 0 and need > room + TEXT_SLACK_PX:
                    found.append(Finding("field", _name(w), f"placeholder {need}px wide in {room}px: {text[:40]!r}"))
            elif isinstance(w, QHeaderView) and w.orientation() == Qt.Horizontal and not w.isHidden():
                model = w.model()
                if model is None:
                    continue
                for i in range(w.count()):
                    if w.isSectionHidden(i) or w.sectionSize(i) <= 0:
                        continue
                    text = str(model.headerData(i, Qt.Horizontal, Qt.DisplayRole) or "")
                    # Qt's own measure of the section, with the style sheet's padding and weight: the widget's font
                    # alone is the regular weight, and the theme draws headings heavier.
                    need = w.sectionSizeHint(i)
                    if text.strip() and need > w.sectionSize(i) + TEXT_SLACK_PX:
                        found.append(Finding("field", _name(w), f"header {need}px wide in {w.sectionSize(i)}px: "
                                                                f"{text[:40]!r}"))
        except RuntimeError:
            continue
    return found


def _elides_on_purpose_combo(w: QComboBox) -> bool:
    # A combo needs no tooltip to show the whole entry: its open list writes every entry in full.
    return bool(w.property(ELIDES))


def clipped_scroll_content(window: QWidget) -> list[Finding]:
    found = []
    for w in visible_widgets(window):
        try:
            if isinstance(w, QScrollArea) and w.widget() is not None:
                inner, viewport = w.widget(), w.viewport()
                if inner.width() > viewport.width() + SCROLL_SLACK_PX and not w.horizontalScrollBar().isVisibleTo(window):
                    found.append(Finding("scroll", _name(w), f"content {inner.width()}px in a {viewport.width()}px viewport, no horizontal scroll bar"))
        except RuntimeError:
            continue
    return found


def off_window(window: QWidget) -> list[Finding]:
    found, width = [], window.width()
    for w in visible_widgets(window):
        try:
            parent, in_scroll_area = w.parentWidget(), False
            while parent is not None and parent is not window:
                if isinstance(parent, QAbstractScrollArea):
                    in_scroll_area = True
                    break
                parent = parent.parentWidget()
            if in_scroll_area or w.width() <= 4:
                continue
            # Through global coordinates rather than ``mapTo``: a popup that is a window of its own (a toast) is a
            # child of the window but its ``pos()`` is global, so ``mapTo`` added the window's own place on the
            # screen (and its parents' offsets) to it a second time.
            origin = w.mapToGlobal(QPoint(0, 0)) - window.mapToGlobal(QPoint(0, 0))
            right = QRect(origin, w.size()).right()
            if right > width + 2:
                found.append(Finding("window", _name(w), f"right edge {right}px past a {width}px window"))
        except RuntimeError:
            continue
    return found


def _is_control(w: QWidget) -> bool:
    """Something a person reads or presses as one piece: a button, a field, a choice, a slider, a segmented control.
    A scroll bar is a slider of the area that holds it, not a control on the page."""
    from PySide6.QtWidgets import QAbstractSlider, QAbstractSpinBox, QLineEdit, QScrollBar

    from widgets.segmented_control import SegmentedControl

    if isinstance(w, QScrollBar):
        return False
    return isinstance(w, (QAbstractButton, QComboBox, QAbstractSpinBox, QLineEdit, QAbstractSlider, SegmentedControl))


def _scroll_area_of(w: QWidget, window: QWidget) -> QAbstractScrollArea | None:
    """The nearest scroll area holding *w* inside *window*, or ``None``."""
    parent = w.parentWidget()
    while parent is not None and parent is not window:
        if isinstance(parent, QAbstractScrollArea):
            return parent
        parent = parent.parentWidget()
    return None


def _global_right(w: QWidget) -> int:
    return w.mapToGlobal(QPoint(w.width(), 0)).x()


def cut_off_controls(window: QWidget) -> list[Finding]:
    """A control whose right edge lies past its scroll area's viewport, or past the window, while the area shows no
    horizontal scroll bar.

    ``scroll`` sees an area whose *content* is wider than the viewport; this sees a control that is wider than the row
    the content gave it. A segmented control with four segments (the *Show* row on a plot's Appearance tab: Bars,
    Beeswarm, Violin, Histogram) in a phone's sheet is the shape: the content widget is exactly the viewport's width,
    so ``scroll`` is satisfied, while the row's layout places the control's end past the edge, where it is not drawn.
    An area whose content is itself wider is ``scroll``'s finding, not this one's; a control inside an item view is
    the view's (``table``). Only the outermost control is named: a segmented control cut off is one finding, not one
    per segment."""
    cut: list[QWidget] = []
    window_right = _global_right(window)
    for w in visible_widgets(window):
        try:
            if w.width() <= 4 or not _is_control(w):
                continue
            area = _scroll_area_of(w, window)
            if not isinstance(area, QScrollArea) or area.widget() is None:
                continue
            viewport = area.viewport()
            if area.horizontalScrollBar().isVisibleTo(window):
                continue
            if area.widget().width() > viewport.width() + SCROLL_SLACK_PX:
                continue                          # the content is wider: ``scroll`` names it
            edge = min(_global_right(viewport), window_right)
            if _global_right(w) > edge + SCROLL_SLACK_PX:
                cut.append(w)
        except RuntimeError:
            continue
    found = []
    for w in cut:
        try:
            if any(other is not w and other.isAncestorOf(w) for other in cut):
                continue
            area = _scroll_area_of(w, window)
            room = min(_global_right(area.viewport()), window_right)
            text = _plain(w.text()) if isinstance(w, QAbstractButton) else ""
            found.append(Finding("cut off", _name(w), f"right edge {_global_right(w) - room}px past the edge of "
                                                      f"{_name(area)} with no horizontal scroll bar"
                                                      + (f": {text[:30]!r}" if text else "")))
        except RuntimeError:
            continue
    return found


def _figure_texts(fig) -> list:
    """The text a reader reads off a figure: titles, axis labels, notes, legend entries. Tick labels are
    left out: matplotlib keeps labels for ticks outside the axis limits, and draws nothing there."""
    texts = list(fig.texts)
    for ax in fig.axes:
        texts += [ax.title, ax._left_title, ax._right_title, ax.xaxis.label, ax.yaxis.label] + list(ax.texts)
        legend = ax.get_legend()
        if legend is not None and legend.get_visible():
            # A hidden legend (Line Graphs keeps one only on its top panel) is never drawn, but its entries stay
            # visible: unplaced, they measure at the figure's corner and read as text outside it.
            texts += list(legend.get_texts())
    return [t for t in texts if t.get_visible() and t.get_text().strip()]


def _canvases(window: QWidget):
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

    return [c for c in window.findChildren(FigureCanvasQTAgg) if c.isVisibleTo(window)]


def figure_text_outside(window: QWidget) -> list[Finding]:
    found = []
    for canvas in _canvases(window):
        try:
            canvas.draw()
            renderer, fig = canvas.get_renderer(), canvas.figure
            width, height = fig.bbox.width, fig.bbox.height
            for t in _figure_texts(fig):
                e = t.get_window_extent(renderer)
                if e.x1 > width + 1.5 or e.x0 < -1.5 or e.y1 > height + 1.5 or e.y0 < -1.5:
                    found.append(Finding("figure", "FigureCanvas", f"{t.get_text()[:40]!r} spans {e.x0:.0f}..{e.x1:.0f} of {width:.0f}"))
        except Exception as exc:                      # a figure that cannot be measured is a finding
            found.append(Finding("figure", "FigureCanvas", f"could not be measured: {exc}"))
    return found


def figure_text_overlap(window: QWidget) -> list[Finding]:
    found = []
    for canvas in _canvases(window):
        try:
            canvas.draw()
            renderer = canvas.get_renderer()
            legend_entries = {id(t) for ax in canvas.figure.axes if ax.get_legend() is not None
                              for t in ax.get_legend().get_texts()}   # hidden legends' entries: _figure_texts drops them
            # A legend's own entries sit inside its box by design: the box stands for them.
            boxes = [(t.get_text()[:30], t.get_window_extent(renderer))
                     for t in _figure_texts(canvas.figure) if id(t) not in legend_entries]
            for ax in canvas.figure.axes:
                legend = ax.get_legend()
                if legend is not None and legend.get_visible():
                    boxes.append(("legend", legend.get_window_extent(renderer)))
            for i, (a_text, a) in enumerate(boxes):
                for b_text, b in boxes[i + 1:]:
                    if min(a.x1, b.x1) - max(a.x0, b.x0) > 2 and min(a.y1, b.y1) - max(a.y0, b.y0) > 2:
                        found.append(Finding("overlap", "FigureCanvas", f"{a_text!r} overlaps {b_text!r}"))
        except Exception as exc:
            found.append(Finding("overlap", "FigureCanvas", f"could not be measured: {exc}"))
    return found


def figure_tick_overlap(window: QWidget) -> list[Finding]:
    """Tick labels that run into their neighbours ("10 11 12" drawn as "101112"), or stand closer than a word space
    side by side (``review.core.tick_fit.neighbours_apart``). Only ticks inside the axis
    limits are drawn, so only those are compared."""
    found = []
    for canvas in _canvases(window):
        try:
            canvas.draw()
            renderer = canvas.get_renderer()
            for ax in canvas.figure.axes:
                for axis, lo_hi in ((ax.xaxis, ax.get_xlim()), (ax.yaxis, ax.get_ylim())):
                    lo, hi = sorted(lo_hi)
                    # Each tick with its own labels, one side at a time: ``get_majorticklabels`` lists only the
                    # shown ones, so zipping it with the ticks paired a tick with another's label as soon as one was
                    # hidden, and measured a label outside the limits against one inside.
                    for side in ("label1", "label2"):
                        drawn = [(tick.get_loc(), getattr(tick, side))
                                 for tick in axis.get_major_ticks()
                                 if getattr(tick, side).get_visible() and getattr(tick, side).get_text().strip()
                                 and lo <= tick.get_loc() <= hi]
                        drawn.sort(key=lambda item: item[0])
                        # The same clearance the app fits to (``tick_fit``): side by side, a word space.
                        apart = neighbours_apart(axis, drawn, renderer)
                        boxes = [label.get_window_extent(renderer) for _loc, label in drawn]
                        if any(run_together(a, b, along=axis.axis_name, apart=apart)
                               for a, b in zip(boxes, boxes[1:])):
                            found.append(Finding("ticks", "FigureCanvas",
                                                 "neighbouring tick labels overlap or stand closer than a word space"))
                            break
        except Exception as exc:
            found.append(Finding("ticks", "FigureCanvas", f"could not be measured: {exc}"))
    return found


def _draw_warnings(canvas) -> list[str]:
    """Draw *canvas* and return what matplotlib warned while drawing it. Every warning, not the first of its kind:
    Python's default filter shows a message once per call site, so a second page drawing the same missing glyph would
    otherwise say nothing."""
    import warnings

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        canvas.draw()
    return [str(w.message) for w in caught]


def figure_missing_glyphs(window: QWidget) -> list[Finding]:
    """A character the figure's fonts could not draw: matplotlib draws a box in its place and warns "Glyph N (…)
    missing from font(s) …". The per-cell Scatter's "Nanowell ▸ Cell count" drew one on every page that showed it and
    nothing failed, because no check read the warning."""
    found = []
    for canvas in _canvases(window):
        try:
            for message in _draw_warnings(canvas):
                if "missing from font" in message:
                    found.append(Finding("glyph", "FigureCanvas", message.split(" missing")[0]))
        except Exception as exc:
            found.append(Finding("glyph", "FigureCanvas", f"could not be drawn: {exc}"))
    return sorted(set(found))


def figure_layout_collapsed(window: QWidget) -> list[Finding]:
    """Constrained layout gave up: "axes sizes collapsed to zero" — the decorations (titles, labels, colour bars) need
    more room than the figure has, so matplotlib leaves the axes where they were rather than lay them out, and the
    plot's text runs over its panels."""
    found = []
    for canvas in _canvases(window):
        try:
            if any("collapsed to zero" in m for m in _draw_warnings(canvas)):
                found.append(Finding("layout collapsed", "FigureCanvas",
                                     f"constrained layout gave up on a {canvas.width()}x{canvas.height()} canvas"))
        except Exception as exc:
            found.append(Finding("layout collapsed", "FigureCanvas", f"could not be drawn: {exc}"))
    return found


#: The least share of its canvas's width, and of its height, that a figure's largest data axes may take. A plot is
#: the point of its canvas; when the largest one has less than a quarter of either side, the room went to its
#: margins, labels and colour bar. Measured: the Heat Map's plate squeezed on an upright phone took 71 of 406 px
#: (0.17) of the width, and drawn properly 219 of 406 (0.54). The first version of this check compared the axes'
#: own sides with each other at 0.12, and the squeezed plate, at 71 x 588 (0.121), passed it on one run in two.
AXES_SHARE_MIN = 0.25

#: A canvas narrower or shorter than this, in pixels, is a strip (a sparkline, a colour key): its plots are strips too.
AXES_SHARE_MIN_CANVAS_PX = 120


def _axes_draws_data(ax) -> bool:
    """An axes that holds the plot itself, not a colour bar, a legend's axes or an invisible frame."""
    if getattr(ax, "_aw_colorbar", False) or getattr(ax, "_colorbar", None) is not None:   # tagged, or any colour bar
        return False
    if not ax.get_visible() or not ax.axison:
        return False
    return bool(ax.images or ax.lines or ax.collections or ax.patches)


def _room_of(ax, renderer):
    """The box an axes was given, in pixels: as drawn, except that an axes holding a fixed aspect (an image's square
    cells) is judged by the room its layout gave it — a 2 x 24 strip of square cells drawn 26 px tall on a full
    canvas is the image's shape, not a squeeze."""
    if ax.get_aspect() != "auto":
        return ax.get_position(original=True).transformed(ax.figure.transFigure)
    return ax.get_window_extent(renderer)


def figure_axes_squeezed(window: QWidget) -> list[Finding]:
    """A plot squeezed into a sliver of its canvas: the figure's largest data axes takes less than ``AXES_SHARE_MIN``
    of the canvas's width or of its height. The Heat Map's 8 x 12 plate was drawn about 70 px wide on a 406 px
    phone canvas, its colour bar's numbers and label taking the rest, and every text check passed, because the text
    was all on the canvas. A grid of panels is judged per panel: the largest panel's share is multiplied by the
    number of panels along that side (distinct left edges for columns, bottoms for rows), so a 3 x 4 grid's panels,
    each a small share by design, pass while one squeezed plot does not; a panel under half the largest's size that
    way is not counted as a column or row of the grid (a key, a marginal strip). A colour bar is never a panel, and an
    axes holding a fixed aspect is judged by the room its layout gave it, not by its image's shape. It cannot see a
    plot squeezed beside a larger panel of something else (a key axes wider than the plot): the larger one is judged."""
    found = []
    for canvas in _canvases(window):
        try:
            canvas.draw()
            renderer = canvas.get_renderer()
            fig = canvas.figure
            cw, ch = fig.bbox.width, fig.bbox.height
            if min(cw, ch) < AXES_SHARE_MIN_CANVAS_PX:
                continue
            data = [ax for ax in fig.axes if _axes_draws_data(ax)]
            if not data:
                continue
            boxes = [_room_of(ax, renderer) for ax in data]
            # Panels per side: distinct left edges make columns, distinct bottoms make rows (to the pixel), counting
            # only panels at least half the largest's size that way — a key or a marginal strip beside a squeezed
            # plot is not a column of a grid, and counting it multiplied the plot's share past the line.
            w_max, h_max = max(b.width for b in boxes), max(b.height for b in boxes)
            cols = len({round(b.x0) for b in boxes if b.width >= w_max / 2})
            rows = len({round(b.y0) for b in boxes if b.height >= h_max / 2})
            widest = w_max * cols / cw
            tallest = h_max * rows / ch
            if min(widest, tallest) < AXES_SHARE_MIN:
                ax = data[max(range(len(boxes)), key=lambda i: boxes[i].width * boxes[i].height)]
                box = ax.get_window_extent(renderer)
                title = ax.get_title() or ax.get_ylabel() or ax.get_xlabel() or "an axes"
                found.append(Finding("squeezed plot", "FigureCanvas",
                                     f"{title[:40]!r} drawn {box.width:.0f}x{box.height:.0f} px on a "
                                     f"{cw:.0f}x{ch:.0f} canvas"))
        except Exception as exc:
            found.append(Finding("squeezed plot", "FigureCanvas", f"could not be measured: {exc}"))
    return found


def scroll_slivers(window: QWidget) -> list[Finding]:
    found, limit = [], window.height() * SLIVER_FRACTION
    for w in visible_widgets(window):
        try:
            if isinstance(w, QScrollArea) and w.widget() is not None:
                viewport = w.viewport()
                if w.widget().height() > viewport.height() + 8 and 0 < viewport.height() < limit:
                    found.append(Finding("sliver", _name(w), f"a scrollable area {viewport.height()}px tall in a {window.height()}px window"))
        except RuntimeError:
            continue
    return found


def wide_tables(window: QWidget) -> list[Finding]:
    found = []
    for w in visible_widgets(window):
        try:
            if isinstance(w, QAbstractItemView) and not w.property(SCROLLS_SIDEWAYS):
                bar = w.horizontalScrollBar()
                if bar.isVisibleTo(window) and bar.maximum() > TABLE_SLACK_PX:
                    found.append(Finding("table", _name(w), f"needs {bar.maximum()}px of sideways scroll to show its columns"))
        except RuntimeError:
            continue
    return found


def stale_page_menu(window: QWidget, shell) -> list[Finding]:
    """The phone's page button: in Review it names the page whose tab is current, and in any mode its text keeps
    every ampersand of the name it shows (a single ``&`` is a mnemonic to Qt and is not drawn)."""
    try:
        button = shell.page_button
        if not button.isVisibleTo(window):
            return []
        found = []
        raw = button.text()
        if re.search(r"(?<!&)&(?!&)", raw):
            found.append(Finding("menu", "page button", f"{raw!r} has an ampersand Qt will read as a mnemonic"))
        bar = shell._current_page_bar()
        if bar is not None and window._review.currentMode() == "review":
            shown, current = _plain(raw).replace("▾", "").strip(), bar.tabText(bar.currentIndex())
            if shown != current:
                found.append(Finding("menu", "page button", f"says {shown!r} while {current!r} is on screen"))
        return found
    except (RuntimeError, AttributeError):
        return []


def sideways_sheet(window: QWidget, shell) -> list[Finding]:
    """The phone's ⚙ Controls sheet open with content wider than itself. The generic ``scroll`` check passes it,
    because the sheet does offer a sideways scroll bar — but a sheet of controls read down a phone is broken when it
    has to be dragged sideways to reach the end of a row, and ten pages' sheets were (Nanowells Extremes held 841 px
    of content in a 414 px sheet) while the tour opened the sheet on one page only."""
    try:
        sheet = getattr(shell, "_sheet", None)
        if sheet is None or not sheet.isOpen() or not sheet.isVisible():
            return []
        found = []
        for area in sheet.findChildren(QScrollArea):
            inner = area.widget()
            if area.isVisible() and inner is not None:
                need, room = inner.minimumSizeHint().width(), area.viewport().width()
                if need > room + SCROLL_SLACK_PX:
                    found.append(Finding("sheet", _name(area), f"the Controls sheet's content needs {need}px of its "
                                                               f"{room}px: it scrolls sideways"))
        return found
    except RuntimeError:
        return []


#: Appended to a button's own style sheet to switch its menu indicator off, so a render with and without it can be
#: compared. Both classes, because a QPushButton with a menu draws one too.
_NO_INDICATOR_QSS = ("QToolButton::menu-indicator, QPushButton::menu-indicator "
                     "{ image: none; width: 0px; height: 0px; }")


def draws_menu_indicator(button: QAbstractButton) -> bool:
    """Whether *button* paints a menu indicator, measured rather than inferred.

    Whether the arrow is drawn depends on the button's class, its popup mode, a ``hasMenu`` property the theme
    styles, a ``::menu-indicator`` rule in its own style sheet or any ancestor's, and the application sheet — reading
    any one of those is how every previous fix missed a site. So render the button, switch the indicator off in its
    own style sheet, render it again, and compare the pixels: they differ exactly when an indicator was drawn.
    """
    if getattr(button, "menu", None) is None or button.menu() is None:
        return False
    # Both renders follow a style-sheet change, so both are repolished: a button grabbed before its first polish
    # (the first page a window shows) differs from any repolished render whether or not it has an indicator.
    sheet = button.styleSheet()
    try:
        button.setStyleSheet(f"{sheet}\n/* measuring the menu indicator */")
        before = button.grab().toImage()
        button.setStyleSheet(f"{sheet}\n{_NO_INDICATOR_QSS}")
        after = button.grab().toImage()
    finally:
        button.setStyleSheet(sheet)
    return before != after


def draws_two_carets(button: QAbstractButton) -> bool:
    """A "▾" in *button*'s text beside the menu indicator Qt draws for it — two arrows, one large and one small."""
    return "▾" in (button.text() or "") and draws_menu_indicator(button)


def double_carets(window: QWidget) -> list[Finding]:
    found = []
    for w in visible_widgets(window):
        if isinstance(w, QAbstractButton) and draws_two_carets(w):
            found.append(Finding("caret", _name(w), f"{w.text()[:40]!r} has a ▾ in its text and a menu indicator"))
    return found


# ── the design language's measured checks (``_Docs/Markdowns/ARCHITECTURE.md`` §8, *The design language*) ──

def one_primary(window: QWidget) -> list[Finding]:
    """At most one visible primary button on the page: the one action that produces its result."""
    primaries = [w for w in visible_widgets(window)
                 if isinstance(w, QAbstractButton) and w.property("variant") == "primary"]
    if len(primaries) <= 1:
        return []
    return [Finding("primary", "page", f"{len(primaries)} primary buttons: "
                    + ", ".join(repr(_plain(b.text())[:24]) for b in primaries))]


def _bands(window: QWidget):
    from widgets.control_band import ControlBand

    return [w for w in visible_widgets(window) if isinstance(w, ControlBand)]


def band_is_one_row(window: QWidget) -> list[Finding]:
    """At the desk, a page's control band is one row high at the window's width."""
    found = []
    for band in _bands(window):
        # What the band asks for at its width, not the height it was given: a layout can stretch a one-row band.
        needs = band.heightForWidth(band.width())
        if band.form() is None and needs > band.band_height() + 1:
            found.append(Finding("band rows", _name(band),
                                 f"needs {needs} px at {band.width()} px wide, one row is {band.band_height()}"))
    return found


def labels_outside_controls(window: QWidget) -> list[Finding]:
    """No visible combo box draws its own label inside it ("Channel: GFP")."""
    found = []
    for w in visible_widgets(window):
        label = getattr(w, "label", None)
        if (isinstance(w, QComboBox) and callable(label) and isinstance(label(), str) and label()
                and getattr(w, "_label_shown", False)):
            found.append(Finding("label inside", _name(w), f"{label()!r} is painted inside the box"))
    return found


def no_empty_band(window: QWidget) -> list[Finding]:
    """A page with no band controls shows no band strip."""
    found = []
    for band in _bands(window):
        items = [w for w in band.scope_host.findChildren(QWidget) if w.isVisibleTo(band)]
        if band.form() is None and not items and band.action_count() == 0:
            found.append(Finding("empty band", _name(band), "a band strip with no controls in it"))
    return found


# ── the control specs' promises, read off the rendered widgets (``ui/controls``) ──

def _spec_controls(window: QWidget, binder=None):
    """``(widget, bound)`` for every visible control rendered from a spec: those of *binder* when given — a test in
    the fast lane passes its page's, because walking a window's every child wraps each combo box's popup container,
    a top-level the widget reaper then deletes a second time (CLAUDE.md §7.10 #6) — else every one in *window*."""
    from ui.controls.binding import bound_of

    if binder is not None:
        return [(b.widget, b) for b in binder.controls() if b.widget.isVisibleTo(window)]
    out = []
    for w in visible_widgets(window):
        bound = bound_of(w)
        if bound is not None:
            out.append((w, bound))
    return out


def _caption_of(widget: QWidget, bound) -> QLabel | None:
    """The label drawn for *widget*'s spec: the one its home recorded, else a label in the item round it whose text
    is the spec's label (a band item, an inspector row)."""
    if isinstance(bound.label, QLabel):
        return bound.label
    want = bound.label_text()
    for host in (bound.item, widget.parentWidget()):
        if host is None:
            continue
        for label in host.findChildren(QLabel):
            if _drawn(label) == want:
                return label
    # A form's label column (``widgets.form_grid.FormGrid``): the caption is the label whose buddy — Qt's own link from
    # a label to the field it names — is the control or the field holding it, wherever the form placed it.
    node = widget.parentWidget()
    for _ in range(6):
        if node is None:
            break
        for label in node.findChildren(QLabel):
            buddy = label.buddy()
            if buddy is not None and (buddy is widget or buddy.isAncestorOf(widget)) and _drawn(label) == want:
                return label
        node = node.parentWidget()
    return None


def _is_multi_select_button(w) -> bool:
    from widgets.multi_select import MultiSelectButton

    return isinstance(w, MultiSelectButton)


def _summary_label_problem(w, want: str, window: QWidget) -> str | None:
    """For a button that summarises its setting (``widgets.summary_button``): ``None`` when it is no such button,
    ``""`` when its label is shown whole, else what is wrong. Its caption is drawn by its host — above it on the band
    (``widgets.control_band.SummaryGroup``), in a column of its own on a list row or in the phone's sheet — and its
    text is its name only when it has no value."""
    from widgets.control_band import SummaryGroup
    from widgets.summary_button import has_summary, summary_of

    face = w.faceButton() if callable(getattr(w, "faceButton", None)) else w
    if not isinstance(face, QAbstractButton) or not has_summary(face):
        return None
    caption, value = summary_of(face)
    if " ".join(want.split()) != " ".join(caption.split()):
        return f"its summary's caption {caption!r} is not its label {want!r}"
    if not value or face.property("listRow") or face.property("sheetValue"):
        return ""          # its name is its text, or its host draws the caption in a column of its own
    group = w.parentWidget()
    if not isinstance(group, SummaryGroup):
        return ""          # not on a band: its host draws the summary (a list row on an inspector page)
    label = group.caption()
    if not label.isVisibleTo(window) or _drawn(label) != caption:
        return f"no caption {caption!r} is shown above {_plain(face.text())!r}"
    if _widest_line(label.fontMetrics(), _drawn(label)) > label.contentsRect().width() + TEXT_SLACK_PX:
        return f"its caption {caption!r} is cut short"
    return ""


def spec_labels_clipped(window: QWidget, binder=None) -> list[Finding]:
    """Every spec-rendered control's label is on screen and whole: a checkbox's and a switch's in its own text, a
    button's and a page row's as its text, every other kind's in a label beside or above it — unless the spec writes
    down why it has none (``ControlSpec.label_hidden``)."""
    found = []
    for w, bound in _spec_controls(window, binder):
        spec = bound.spec
        if spec.label_hidden:
            continue
        want = bound.label_text()
        # A button names itself in its face; so does a multi-select button, a widget round one ("Timepoints: 2 of 5").
        if isinstance(w, QAbstractButton) or _is_multi_select_button(w):
            problem = _summary_label_problem(w, want, window)
            if problem is not None:
                if problem:
                    found.append(Finding("spec label", _name(w), problem))
                continue
            text = _plain(w.text())
            # A command on a captioned row (``extra["row_caption"]``: *Order*, then *Reset*) reads its label across the
            # row: the caption must be shown, and whole, beside a button reading its own short text.
            caption = spec.extra.get("row_caption")
            if caption and text == spec.extra.get("row_button"):
                label = _caption_of(w, bound)
                if label is None or not label.isVisibleTo(window) or _drawn(label) != caption:
                    found.append(Finding("spec label", _name(w), f"no caption {caption!r} is shown beside {text!r}"))
                elif _widest_line(label.fontMetrics(), _drawn(label)) > label.contentsRect().width() + TEXT_SLACK_PX:
                    found.append(Finding("spec label", _name(w), f"its caption {caption!r} is cut short"))
                continue
            # A word-wrapping checkbox breaks its text onto lines (``WrapCheckBox``): compared word for word.
            if " ".join(want.split()) not in " ".join(text.split()):
                found.append(Finding("spec label", _name(w), f"{want!r} is not in its text {text!r}"))
            continue
        label = _caption_of(w, bound)
        if label is None or not label.isVisibleTo(window):
            found.append(Finding("spec label", _name(w), f"no label {want!r} is shown with it"))
            continue
        need = _widest_line(label.fontMetrics(), _drawn(label))
        if not label.wordWrap() and need > label.contentsRect().width() + TEXT_SLACK_PX:
            found.append(Finding("spec label", _name(w),
                                 f"its label {want!r} needs {need} px, has {label.contentsRect().width()}"))
    return found


def spec_values_wrong(window: QWidget, binder=None) -> list[Finding]:
    """Every spec-rendered control shows its bound state's value: a switch's knob (not its checked flag), a choice's
    entry, a number, a page row's summary. A value of ``None`` — or ``""`` on a choice with nothing on offer — is
    "nothing chosen" and is not compared."""
    found = []
    for w, bound in _spec_controls(window, binder):
        expected = bound.expected()
        if expected is None:
            continue
        shown = bound.adapter.shown()
        if shown is None and expected == "":
            continue                    # a choice with nothing on offer, and nothing chosen
        if shown != expected:
            found.append(Finding("spec value", _name(w), f"shows {shown!r}, its state {bound.spec.bind or 'summary'} "
                                                          f"is {expected!r}"))
    return found


def spec_disabled_without_reason(window: QWidget, binder=None) -> list[Finding]:
    """A spec-rendered control greyed on its own account (not by a greyed parent) says why, in its tooltip."""
    from ui.controls.binding import REASON_PROPERTY

    found = []
    for w, _bound in _spec_controls(window, binder):
        if not w.testAttribute(Qt.WA_ForceDisabled):
            continue
        reason = str(w.property(REASON_PROPERTY) or "")
        if not reason or reason not in (w.toolTip() or ""):
            found.append(Finding("spec reason", _name(w), "greyed with no reason shown"))
    return found


def dialog_primary_is_default(window: QWidget, binder=None) -> list[Finding]:
    """In a dialog, the one visible primary button is the default, so Enter does it."""
    from PySide6.QtWidgets import QDialog, QPushButton

    if not isinstance(window, QDialog):
        return []
    primaries = [w for w in visible_widgets(window)
                 if isinstance(w, QPushButton) and w.property("variant") == "primary"]
    return [Finding("default", _name(b), f"the primary {_plain(b.text())!r} is not the dialog's default")
            for b in primaries if len(primaries) == 1 and not b.isDefault()]


SPEC_CHECKS = (spec_labels_clipped, spec_values_wrong, spec_disabled_without_reason, dialog_primary_is_default)


#: A button property: the button is one picture card of a gallery (the Tracking viewer's relatives, each a thumbnail
#: with its caption), not a command of a row of actions. A gallery wraps onto a second line when its cards do not fit
#: one, as the filmstrip's thumbnails do at a desk; what :func:`wrapped_buttons` holds to one line is a row of commands.
GALLERY_CARD = "galleryCard"


def wrapped_buttons(window: QWidget) -> list[Finding]:
    """Action buttons of one row spread over more than one line: two or more push or tool buttons with text (not check
    boxes, radio buttons, list rows, a segmented control's segments or a glyph such as a number field's ▴) in one row
    that can wrap — a flow, or a box layout phone layout stacked — whose centres lie more than half a button's height
    apart. A column of buttons laid out one under another on purpose is not a row. A row of actions stays on one line, what does not fit going into a ⋯ menu
    (``widgets.overflow_row.OverflowRow``): a row that wraps or stacks no longer reads as one row of choices."""
    from PySide6.QtWidgets import QCheckBox, QRadioButton

    from PySide6.QtWidgets import QBoxLayout, QLayout

    from widgets.flow_layout import FlowLayout

    def row_layout(w):
        """The row *w* sits in, when that row can wrap or has been stacked: a flow, or a box layout phone layout turned
        top to bottom. A column of buttons laid out one under another on purpose is no row."""
        parent = w.parentWidget()
        lay = parent.layout() if parent is not None else None
        if lay is None:
            return None
        for candidate in [lay, *lay.findChildren(QLayout)]:
            if candidate.indexOf(w) < 0:
                continue
            if isinstance(candidate, FlowLayout):
                return candidate
            if isinstance(candidate, QBoxLayout) and candidate.property("_awPhoneStacked"):
                return candidate
            return None
        return None

    groups: dict[int, list[QAbstractButton]] = {}
    for w in visible_widgets(window):
        if not isinstance(w, QAbstractButton) or isinstance(w, (QCheckBox, QRadioButton)):
            continue
        # A list row, a segment, and a glyph button of a compound control (a number field's ▴ / ▾) are no commands.
        if w.property("listRow") or w.objectName().startswith("Segment") or len(w.text().strip()) <= 1:
            continue
        if w.property(GALLERY_CARD):
            continue                       # a picture among others in a gallery, which wraps as a contact sheet does
        lay = row_layout(w)
        if lay is not None:
            groups.setdefault(id(lay), []).append(w)
    found = []
    for buttons in groups.values():
        if len(buttons) < 2:
            continue
        centres = sorted(b.mapTo(window, b.rect().center()).y() for b in buttons)
        lines = 1 + sum(1 for a, b in zip(centres, centres[1:]) if b - a >= min(x.height() for x in buttons) // 2)
        if lines > 1:
            ordered = sorted(buttons, key=lambda b: (b.mapTo(window, QPoint(0, 0)).y(), b.mapTo(window, QPoint(0, 0)).x()))
            found.append(Finding("wrapped buttons", _name(buttons[0].parentWidget()),
                                 f"{len(buttons)} buttons on {lines} lines: {[b.text() for b in ordered]}"))
    return found


def squeezed_chrome(window: QWidget) -> list[Finding]:
    """A control of the window's own chrome — the top bar and the foot strip phone layout puts round every page, the
    Review / Analyze / Datasets bar among them — given less width than its least (its minimum size hint): its label is
    pressed against its edges or cut. Sideways the page slots joined the top bar and left the mode bar 243 px of the 252
    its labels need, "Datasets" against its edge, and no check saw it: nothing in it lies past an edge or in a scroll
    area. The chrome is the bar that holds the mode bar and the strip named ``PhoneStrip``. A control whose width was
    fixed on purpose is not squeezed: the layout gave it what it was told to have."""
    from widgets.mode_bar import ModeBar

    hosts = []
    for bar in window.findChildren(ModeBar):
        if bar.isVisibleTo(window) and bar.parentWidget() is not None:
            hosts.append(bar.parentWidget())
    hosts += [w for w in window.findChildren(QWidget, "PhoneStrip") if w.isVisibleTo(window)]
    found = []
    for host in hosts:
        lay = host.layout()
        if lay is None:
            continue
        for w in host.findChildren(QWidget):
            if not w.isVisibleTo(window) or w.parentWidget() is not host:
                continue
            if not (isinstance(w, (QAbstractButton, ModeBar))):
                continue
            if w.minimumWidth() == w.maximumWidth():
                continue        # its width was set on purpose (sideways ☰ and ⋯ are 44 pt squares), not squeezed
            least = w.minimumSizeHint().width()
            if least > 0 and w.width() < least:
                text = _plain(w.text()) if isinstance(w, QAbstractButton) else ""
                found.append(Finding("squeezed", _name(w), f"{w.width()}px of the {least}px its content needs"
                                                           + (f": {text[:30]!r}" if text else "")))
    return found


#: Pixels a widget may fall under its least size before :func:`laid_out_under_least` counts it: layout rounding.
UNDER_LEAST_SLACK_PX = 4


def _least_size(w: QWidget) -> tuple[int, int]:
    """The least width and height a layout promises *w*: its explicit minimum where set, else its minimum size hint
    (none along an axis whose policy is ``Ignored``), and never more than its maximum, which a page sets to cap a
    widget on purpose (Progress caps its plate)."""
    pol = w.sizePolicy()
    hint = w.minimumSizeHint()
    mw = w.minimumWidth() or (0 if pol.horizontalPolicy() == QSizePolicy.Ignored else hint.width())
    mh = w.minimumHeight() or (0 if pol.verticalPolicy() == QSizePolicy.Ignored else hint.height())
    return min(mw, w.maximumWidth()), min(mh, w.maximumHeight())


def _under_least(w: QWidget) -> tuple[int, int]:
    mw, mh = _least_size(w)
    return mw - w.width(), mh - w.height()


def laid_out_under_least(window: QWidget) -> list[Finding]:
    """A widget its parent's layout gave less room than its least size: what does not fit is drawn on top of what
    lies beside it, or cut. Qt does this whenever a page's least size is more than the window has — a layout never
    scrolls — and nothing else here sees it: the text is not past an edge, no scroll area is involved, and every
    widget is "visible". Found on a 16:9 tablet in phone layout, where Analyze ▸ Progress drew its counts and plate
    under its colour key with every other check silent.

    One finding per squeezed branch, at its outermost widget, naming the deepest squeezed widgets inside it — usually
    what holds the branch's minimum up. Widgets placed by a splitter or a scroll area, not a layout, are not judged
    themselves; what their layouts place inside them is."""
    found: list[Finding] = []

    def squeezed(c: QWidget) -> bool:
        dw, dh = _under_least(c)
        return dw > UNDER_LEAST_SLACK_PX or dh > UNDER_LEAST_SLACK_PX

    def managed(c: QWidget) -> bool:
        p = c.parentWidget()
        lay = p.layout() if p is not None else None
        return lay is not None and lay.indexOf(c) >= 0

    def shown(c) -> bool:
        return (isinstance(c, QWidget) and not c.isWindow() and c.isVisibleTo(window)
                and c.width() > 0 and c.height() > 0)

    def deepest(top: QWidget) -> list[QWidget]:
        out = []

        def walk(w: QWidget) -> bool:
            any_inside = False
            for c in w.children():
                if shown(c) and walk(c):
                    any_inside = True
            if any_inside:
                return True
            if w is not top and managed(w) and squeezed(w):
                out.append(w)
                return True
            return False

        walk(top)
        return out

    def walk(w: QWidget) -> None:
        for c in w.children():
            if not shown(c):
                continue
            if managed(c) and squeezed(c):
                mw, mh = _least_size(c)
                inner = deepest(c)
                detail = f"{c.width()}×{c.height()} px of the {mw}×{mh} its content needs"
                if inner:
                    detail += "; inside: " + ", ".join(
                        f"{_name(i)} {i.height()} of {_least_size(i)[1]} px tall" for i in inner[:3])
                found.append(Finding("under least", _name(c), detail))
                continue                    # its own descendants are this one finding
            walk(c)

    walk(window)
    return found


#: Pressable controls a thumb must be able to hit: each is measured, at the size it is drawn, against the touch floor.
_PRESSABLE = (QAbstractButton, QComboBox, QAbstractSpinBox, QSlider, QLineEdit)


def small_touch_targets(window: QWidget) -> list[Finding]:
    """On a phone, a control a thumb presses that is drawn smaller than the touch floor (``phone_layout.TOUCH_MIN_PT``
    at the screen's unit) in either direction — a spin box's arrows, a zoom − / +, a folder button, a pencil or ×
    icon, a ↑ / ↓, a slider (UX review U16). Measured, because whether a control reaches the floor is decided in
    several places — the touch style sheet, a fixed size its builder set, an icon size, the layout that squeezed it —
    and reading any one of them does not answer it. A spin box's arrows are judged separately: each is half its
    height. A control that carries ``phone_layout.BELOW_TOUCH_FLOOR`` with a reason is below the floor on purpose
    (the sideways top bar's buttons) and passes. Only a phone's window is measured (``check_window``), and a control inside a row that takes the press
    for it (a Controls sheet row that opens a page) is the row's size, not its own."""
    from core import phone_layout
    from ui import theme

    unit = theme.touch_unit()
    if not unit:
        return []
    floor = round(phone_layout.TOUCH_MIN_PT * unit) - 1           # a pixel of rounding either way
    found = []
    for w in window.findChildren(QWidget):
        if not isinstance(w, _PRESSABLE) or not w.isVisibleTo(window) or not w.isEnabled():
            continue
        if w.window() is not window or w.width() <= 0 or w.height() <= 0:
            continue
        if _pressed_by_its_row(w) or isinstance(w.parentWidget(), (QAbstractSpinBox, QComboBox)):
            continue                                                # a box's own editor is the box's size
        if w.property(phone_layout.BELOW_TOUCH_FLOOR):
            continue                                                # below the floor on purpose, with its reason
        short = []
        if w.height() < floor:
            short.append(f"{w.height()} px tall")
        if w.width() < floor:
            short.append(f"{w.width()} px wide")
        arrow = _spin_arrow(w)
        if arrow is not None and arrow.width() > 0 and min(arrow.width(), arrow.height()) < floor:
            short.append(f"arrows {arrow.width()} x {arrow.height()} px")
        if short:
            text = _plain(w.text())[:30] if isinstance(w, QAbstractButton) else ""
            found.append(Finding("touch target", _name(w), ", ".join(short) + f" (floor {floor + 1} px)"
                                 + (f": {text!r}" if text else "")))
    return found


def _spin_arrow(w: QWidget):
    """The up arrow of a spin box *w* as its style lays it out (both arrows are the same size), or ``None``."""
    if not isinstance(w, QAbstractSpinBox) or w.buttonSymbols() == QAbstractSpinBox.NoButtons:
        return None
    from PySide6.QtWidgets import QStyle, QStyleOptionSpinBox

    option = QStyleOptionSpinBox()
    w.initStyleOption(option)
    return w.style().subControlRect(QStyle.CC_SpinBox, option, QStyle.SC_SpinBoxUp, w)


def _pressed_by_its_row(w: QWidget) -> bool:
    """Whether a row round *w* takes the press for it: a Controls sheet row that opens a page
    (``control_band_form._PressThrough``, on a button whose ``bandPanel`` is ``"row"``), or a wrapped check box or
    radio, whose label toggles it."""
    from widgets.control_band_form import PANEL_PROPERTY, PANEL_ROW
    from widgets.wrap_checkbox import WrapCheckBox
    from widgets.wrap_radio import WrapRadioRow

    if isinstance(w.parentWidget(), (WrapCheckBox, WrapRadioRow)):
        return True                                     # the wrapped label beside the box takes the press for it
    if w.property(PANEL_PROPERTY) != PANEL_ROW:
        return False
    parent = w.parentWidget()
    return parent is not None and parent.objectName() == "ControlSheetRow"


CHECKS = (clipped_text, clipped_fields, clipped_scroll_content, cut_off_controls, off_window, figure_text_outside, figure_text_overlap,
          figure_tick_overlap, figure_missing_glyphs, figure_layout_collapsed, figure_axes_squeezed, scroll_slivers, wide_tables, double_carets,
          one_primary, labels_outside_controls, no_empty_band, wrapped_buttons, squeezed_chrome, laid_out_under_least,
          *SPEC_CHECKS)

#: The design language's checks: a finding of one of these is held by ``DESIGN_PENDING`` in
#: ``tests/test_every_page_renders.py`` until its tracker row converts the page.
DESIGN_CHECKS = {"primary", "band rows", "label inside", "empty band"}


#: How far in a page's first text may start and still be read as a margin. The drift U20 found ran 0–25 px; text
#: further in sits beside a canvas or a table that starts the page (Nanowells' QC view: a button at 873 px).
PAGE_INSET_REACH = 40


def page_inset(window: QWidget) -> list[Finding]:
    """At the desk, a Review page whose content does not start ``theme.Metrics.page_inset`` in from the page's left
    edge (UX review U20): pages started their first line at 0, 12, 16 or 24 px, so the eye found a different margin
    on every page. Measured on what a reader reads — a label with text, a button, a field, a combo — not on a canvas,
    a table or a scroll area, which may run to the edge. *window* without the Review centre (Analyze, Datasets) has
    nothing to measure."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLabel, QLineEdit, QTabBar

    from ui import theme

    notebook = window.findChild(QWidget, "CentreTabs")
    page = getattr(notebook, "currentWidget", lambda: None)() if notebook is not None else None
    if page is None or not notebook.isVisibleTo(window):
        return []
    origin = page.mapTo(window, QPoint()).x()
    xs = []
    for w in page.findChildren(QWidget):
        if not isinstance(w, (QLabel, QAbstractButton, QComboBox, QLineEdit, QAbstractSpinBox)):
            continue
        if isinstance(w.parentWidget(), QTabBar) or not w.isVisibleTo(window) or w.width() <= 0 or w.height() <= 0:
            continue
        if isinstance(w, (QLabel, QAbstractButton)) and not w.text():
            continue                                    # a picture (a thumbnail, an image label) is not a line of text
        if isinstance(w.parentWidget(), (QAbstractSpinBox, QComboBox)):
            continue                                    # a box's own editor sits inside the box
        if isinstance(w, QLabel) and w.alignment() & Qt.AlignHCenter:
            # A centred line (an empty state's message across the page) sets no margin: its box may start anywhere
            # and its text starts wherever centring puts it. With the band in its row the band's first control was
            # always further left, so these were never the ones measured; with the band in the inspector they are.
            continue
        xs.append((w.mapTo(window, QPoint()).x() + w.contentsMargins().left() - origin, w))   # where its text starts
    if not xs:
        return []
    x, first = min(xs, key=lambda t: t[0])
    want = theme.Metrics.page_inset
    if abs(x - want) <= 1 or x > PAGE_INSET_REACH:
        return []                                   # past a margin's reach the page's left is a picture, not a margin
    text = _plain(first.text())[:30] if hasattr(first, "text") and callable(first.text) else ""
    return [Finding("page inset", _name(first), f"content starts {x} px in, not {want}" + (f": {text!r}" if text else ""))]


def check_window(window: QWidget, shell=None) -> list[Finding]:
    """Every finding on *window* as it stands. *shell* is the phone shell, or ``None`` at the desk."""
    found = [f for check in CHECKS for f in check(window)]
    if shell is not None:
        found += small_touch_targets(window)
        found += stale_page_menu(window, shell)
        found += sideways_sheet(window, shell)
    else:
        found += band_is_one_row(window)
        found += page_inset(window)
    return found
