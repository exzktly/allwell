"""Playground — the nanowell-array window: what was found, drawn on the image, and the Analyze settings it implies.

A non-modal ``QDialog`` opened by the Playground controller when an array search finishes, reused across
searches like the threshold-curve window beside it. Three things, top to bottom:

* the image that was searched (a well's stitched montage, or the frame on screen) with every lattice site of the
  inferred array ringed — green where a nanowell was found, amber where the image shows the site dark — plus the
  array's outline, the central square and the address origin;
* the Analyze → Nanowells fields as a table: what to enter in each, or blank for the form's default, and why;
* the measurements behind them, and a **Copy** button that puts the whole suggestion on the clipboard.

What is drawn comes from :func:`overlay_marks`, a pure function of the suggestion, so the marks can be tested
without a screen; the painter only turns them into pixels.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QHeaderView, QLabel, QScrollArea,
    QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.build import render_foot
from ui.controls.spec import ControlSpec, Placement
from ui import buttons as ui_buttons
from ui.dialog_store import DialogState
from ui.theme import Colors, Spacing

#: Mark kind -> colour token. Found and dark sites are told apart at a glance; the origin and the square are the
#: two marks addressing hangs on.
MARK_COLOURS = {"found": Colors.success, "dark": Colors.warn, "outline": Colors.text_secondary,
                "square": Colors.accent2, "origin": Colors.accent}
#: The longest side the image is drawn at in the window.
DRAW_SIDE = 640

# Pixel geometry for this module's window and marks. Named rather than written
# inline so each number is stated once beside what it sizes (ARCHITECTURE §8:
# never hardcode a pixel size at a call site).
#: The array window's opening size: the drawn image beside the settings table.
_POPUP_W, _POPUP_H = 1180, 720
#: The array window's outer margin.
_POPUP_MARGIN = Spacing.sm
#: Vertical padding above and below the tab's row of array buttons.
_BUTTON_ROW_PAD_V = Spacing.xs
#: Pen widths: the marks addressing hangs on (the square, the origin, the array
#: outline) are drawn heavier than the per-site found / dark marks.
_PEN_KEY_MARK = 2.0
_PEN_SITE_MARK = 1.2


@dataclass(frozen=True)
class Mark:
    kind: str               # a key of MARK_COLOURS
    x: float                # image pixels, continuous (pixel i covers [i, i + 1))
    y: float
    radius: float


def overlay_marks(suggestion) -> list[Mark]:
    """The marks for *suggestion*, in image pixels: one ring per array site, the outline, square and origin."""
    marks: list[Mark] = []
    r = (suggestion.diameter_px or 0.0) / 2
    if suggestion.roster_px is not None:
        for (x, y), found in zip(suggestion.roster_px, suggestion.roster_found):
            marks.append(Mark("found" if found else "dark", float(x), float(y), r))
    elif suggestion.wells_px is not None:            # wells found, but no array: show what was found
        marks += [Mark("found", float(x), float(y), r) for x, y in suggestion.wells_px]
    if suggestion.radius_px and suggestion.centre_px is not None:
        marks.append(Mark("outline", *suggestion.centre_px, float(suggestion.radius_px)))
    if suggestion.square_px is not None:
        marks.append(Mark("square", *suggestion.square_px, r * 1.25))
    if suggestion.origin_px is not None:
        marks.append(Mark("origin", *suggestion.origin_px, max(r * 0.3, 2.0)))
    return marks


def _grey(image) -> np.ndarray:
    """*image* as contiguous uint8, stretched between its 1st and 99th percentiles (a montage is uint8 already)."""
    arr = np.asarray(image)
    if arr.dtype == np.uint8:
        return np.ascontiguousarray(arr)
    arr = arr.astype(np.float32)
    finite = arr[np.isfinite(arr)]
    low, high = (np.percentile(finite, [1, 99]) if finite.size else (0.0, 1.0))
    scaled = np.clip((np.nan_to_num(arr, nan=low) - low) / max(float(high - low), 1e-6), 0, 1)
    return np.ascontiguousarray((scaled * 255).astype(np.uint8))


def render_overlay(suggestion, side: int = DRAW_SIDE) -> QPixmap:
    """The searched image scaled so its longer side is *side* px, with :func:`overlay_marks` painted on it."""
    grey = _grey(suggestion.image)
    h, w = grey.shape
    zoom = side / max(h, w)
    image = QImage(grey.data, w, h, w, QImage.Format_Grayscale8).copy()
    pixmap = QPixmap.fromImage(image.scaled(max(int(w * zoom), 1), max(int(h * zoom), 1),
                                            Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    for mark in overlay_marks(suggestion):
        pen = QPen(QColor(MARK_COLOURS[mark.kind]))
        pen.setWidthF(_PEN_KEY_MARK if mark.kind in ("square", "origin", "outline") else _PEN_SITE_MARK)
        if mark.kind == "outline":
            pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        cx, cy, r = mark.x * zoom, mark.y * zoom, max(mark.radius * zoom, 1.0)
        if mark.kind == "square":
            painter.drawRect(int(cx - r), int(cy - r), int(2 * r), int(2 * r))
        else:
            if mark.kind == "origin":
                painter.setBrush(QColor(MARK_COLOURS["origin"]))
            painter.drawEllipse(int(cx - r), int(cy - r), int(2 * r), int(2 * r))
            painter.setBrush(Qt.NoBrush)
    painter.end()
    return pixmap


def _legend_html() -> str:
    words = {"found": "nanowell found", "dark": "site shown dark", "square": "central square",
             "origin": "address origin 0.0", "outline": "array outline"}
    return "  ".join(f'<span style="color:{MARK_COLOURS[k]}">●</span> {v}' for k, v in words.items())


def _fill_table(table: QTableWidget, suggestion) -> None:
    table.setRowCount(len(suggestion.fields))
    for row, f in enumerate(suggestion.fields):
        value = QTableWidgetItem(f.value or "(blank)")
        if not f.value:
            value.setForeground(QColor(Colors.text_secondary))
        for col, item in enumerate((QTableWidgetItem(f.label), value, QTableWidgetItem(f.note))):
            item.setToolTip(f.note)
            table.setItem(row, col, item)
    table.resizeRowsToContents()


COPY_TIP = "Put the suggested settings and the measurements behind them on the clipboard as text."
NOTHING_TO_COPY = "No array was found, so there are no settings to copy."

COPY_SPEC = ControlSpec(
    id="copy", kind=k.ACTION, label="Copy settings", place=Placement(k.DIALOG_FOOT), button=k.PRIMARY,
    tooltip=COPY_TIP, disabled=lambda s: None if s.context.get("ok") else NOTHING_TO_COPY,
    on_press=lambda s: QApplication.clipboard().setText(s.dialog._text))


def _build_popup(ctx) -> QDialog:
    popup = QDialog(ctx.window)
    popup.setWindowTitle("Nanowell array")
    popup.resize(_POPUP_W, _POPUP_H)
    outer = QVBoxLayout(popup)
    outer.setContentsMargins(_POPUP_MARGIN, _POPUP_MARGIN, _POPUP_MARGIN, _POPUP_MARGIN)
    popup._status = QLabel("", popup)
    popup._status.setWordWrap(True)
    popup._status.setTextInteractionFlags(Qt.TextSelectableByMouse)
    outer.addWidget(popup._status)
    split = QSplitter(Qt.Horizontal, popup)
    left = QWidget(split)
    ll = QVBoxLayout(left)
    ll.setContentsMargins(0, 0, 0, 0)
    popup._image = QLabel(left)
    popup._image.setAlignment(Qt.AlignTop | Qt.AlignLeft)
    scroll = QScrollArea(left)
    scroll.setWidget(popup._image)
    scroll.setWidgetResizable(False)
    ll.addWidget(scroll, 1)
    legend = QLabel(_legend_html(), left)
    legend.setWordWrap(True)
    ll.addWidget(legend)
    right = QWidget(split)
    rl = QVBoxLayout(right)
    rl.setContentsMargins(0, 0, 0, 0)
    heading = QLabel("Analyze → Nanowells", right)
    heading.setProperty("textRole", "sectionHeading")
    rl.addWidget(heading)
    table = QTableWidget(0, 3, right)
    table.setHorizontalHeaderLabels(["Field", "Enter", "Why"])
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setWordWrap(True)
    header = table.horizontalHeader()
    header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
    header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
    header.setSectionResizeMode(2, QHeaderView.Stretch)
    popup._table = table
    rl.addWidget(table, 3)
    popup._facts = QLabel("", right)
    popup._facts.setWordWrap(True)
    popup._facts.setTextInteractionFlags(Qt.TextSelectableByMouse)
    popup._facts.setAlignment(Qt.AlignTop | Qt.AlignLeft)
    facts_scroll = QScrollArea(right)
    facts_scroll.setWidgetResizable(True)
    facts_scroll.setWidget(popup._facts)
    rl.addWidget(facts_scroll, 2)
    split.addWidget(left)
    split.addWidget(right)
    split.setStretchFactor(0, 1)
    split.setStretchFactor(1, 1)
    outer.addWidget(split, 1)
    popup._text = ""
    # The window's one command, Copy settings, is its primary: the default, so Enter does it. The state holds
    # whether a suggestion was found to copy; the window is reached through the state, not closed over.
    popup.state = DialogState(ok=False).attach(popup)
    popup.binder = Binder(popup.state)
    foot, built = render_foot(popup, (COPY_SPEC,), popup.binder)
    popup._copy = built["copy"].widget
    outer.addWidget(foot)
    popup.binder.refresh()
    popup.finished.connect(lambda _r: setattr(ctx.runtime.playground, "nanowell_popup", None))
    return popup


def show_nanowell_suggestion(ctx, suggestion) -> QDialog:
    """Open (or refill) the window for *suggestion*. A refusal is shown as its reason, with whatever was found."""
    popup = getattr(ctx.runtime.playground, "nanowell_popup", None)
    if popup is None or not popup.isVisible():
        popup = _build_popup(ctx)
        ctx.runtime.playground.nanowell_popup = popup
        popup.show()
    popup._text = suggestion.as_text()
    popup._status.setText(f"Searched {suggestion.source}." if suggestion.ok else
                          f"Searched {suggestion.source}: {suggestion.reason}")
    if suggestion.image is not None and np.asarray(suggestion.image).ndim == 2:
        pixmap = render_overlay(suggestion)
        popup._image.setPixmap(pixmap)
        popup._image.resize(pixmap.size())
    else:
        popup._image.clear()
    _fill_table(popup._table, suggestion)
    lines = [f"<b>{what}</b>: {value}" for what, value in suggestion.facts]
    lines += [f"<i>{note}</i>" for note in suggestion.notes]
    popup._facts.setText("<br>".join(lines))
    popup.state.context["ok"] = bool(suggestion.ok)
    popup.binder.refresh()
    popup.raise_()
    return popup


def build_nanowell_section(ctx, controls: QWidget, layout, row, *, archive_dir, from_archive, from_frame) -> None:
    """The dock's Nanowell array controls: the two sources, and the pixel size a lone frame needs.

    *row* is the dock's own label+cell row builder, so these rows line up with the rest of the dock. The three
    callbacks are the controller's (``playground_nanowell_archive_dir`` / ``_from_archive`` / ``_from_frame``),
    handed in by the tab builder so this module does not import the controller that imports it.
    """
    from PySide6.QtWidgets import QFileDialog, QLineEdit

    note = QLabel("Find the nanowell array in one well and get the settings to type into Analyze → Nanowells.",
                  controls)
    note.setProperty("textRole", "help")
    note.setWordWrap(True)
    layout.addWidget(note)
    from widgets.overflow_row import OverflowRow

    buttons = OverflowRow(controls)            # one line at any width, what does not fit in a ⋯ menu
    buttons.setContentsMargins(0, _BUTTON_ROW_PAD_V, 0, _BUTTON_ROW_PAD_V)
    archive_btn = ui_buttons.default("Well archive…", buttons)
    archive_btn.setToolTip(
        "Choose a raw well archive (<well>.zip, with the dataset's acquisition.json beside it, as in a dataset's in/ "
        "folder). Its tiles at the first timepoint are stitched as a run stitches them, the array is found in the "
        "montage, and the Nanowells settings it implies are shown. Opens on the loaded dataset's archive for the "
        "selected well, when there is one.")
    frame_btn = ui_buttons.default("From this frame", buttons)
    frame_btn.setToolTip(
        "Search the raw frame on screen (a dataset frame, or an image opened with Open image…: one tile or an "
        "already-stitched well) at the pixel size given below.")
    buttons.add(archive_btn)
    buttons.add(frame_btn)
    layout.addWidget(buttons)
    px_tip = ("The frame's pixel size in µm, for From this frame. Every length the search reports — the pitch, the "
              "nanowell diameter — is measured in it, so a wrong one suggests the wrong plate format. A well archive "
              "reads its own from the acquisition record.")
    px_row = row(controls, "Pixel size (µm)", tooltip=px_tip)
    px_edit = QLineEdit("", px_row)
    px_edit.setPlaceholderText("µm / px")
    px_edit.setToolTip(px_tip)
    px_edit.setMaximumWidth(archive_btn.sizeHint().width())
    px_row.layout().addWidget(px_edit)
    px_row.layout().addStretch(1)
    ctx.widgets.register("_playground_nw_archive_btn", archive_btn)
    ctx.widgets.register("_playground_nw_frame_btn", frame_btn)
    ctx.widgets.register("_playground_nw_px_edit", px_edit)

    def _on_archive() -> None:
        folder, current = archive_dir(ctx)
        path, _filt = QFileDialog.getOpenFileName(controls, "Choose a nanowell well archive", current or folder,
                                                  "Well archives (*.zip);;All files (*)")
        if path:
            from_archive(ctx, path)

    archive_btn.clicked.connect(lambda _=False: _on_archive())
    frame_btn.clicked.connect(lambda _=False: from_frame(ctx))
