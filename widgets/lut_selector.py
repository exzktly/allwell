"""LutSelector — pick a colour-map (LUT) for review-image display.

A trigger button showing the current LUT's gradient + name, with a reverse-LUT
toggle and a reset button next to it; clicking the trigger hands its host
(``listRequested``) a searchable, categorised list to show as a page (Perceptual / Diverging / Categorical /
Cyclic), each row a `GradientStrip` + monospace name, and a ``n / m`` match-count
in the search header.

LUTs come from matplotlib's colormap registry when available (sampled to colour
stops for the previews); if matplotlib isn't importable a small built-in set is
used so the widget still works.

API
---
* ``LutSelector(parent=None, *, lut="viridis", reversed=False)``
* ``setLut(name, reversed=False)`` / ``lut() -> str`` / ``isReversed() -> bool``
* ``lutChanged(name: str, reversed: bool)`` — emitted when the user picks a LUT,
  toggles reverse, or resets.
* ``availableLuts() -> dict[str, list[str]]`` — the category → [names] registry.

Token-styled; sizes are font-relative.
"""

from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLayout, QPushButton, QScrollArea, QSizePolicy,
    QToolButton, QVBoxLayout, QWidget,
)

from ui import theme
from widgets.gradient_strip import GradientStrip
from widgets.search_input import SearchInput
from widgets import touch_glyph

# Pixel geometry for this module's controls. Named rather than written
# inline so the number is stated once and a reader can see what it sizes
# (ARCHITECTURE §8: never hardcode a pixel size at a call site).
_STRIP_MIN_W = 60
_TRIGGER_STRIP_MIN_W = 16

_CATEGORIES: dict[str, list[str]] = {
    "Perceptual": ["viridis", "plasma", "inferno", "magma", "cividis",
                   "mako", "rocket", "turbo"],
    "Monochrome": ["Greys", "Greens", "Reds", "Blues", "Purples", "Oranges"],
    "Diverging":  ["coolwarm", "RdBu", "PiYG", "PRGn", "BrBG", "Spectral",
                   "RdYlBu"],
    "Categorical": ["tab10", "tab20", "Set1", "Set2", "Set3", "Paired",
                    "Dark2", "Accent"],
    "Cyclic":     ["twilight", "twilight_shifted", "hsv"],
}

# A tiny built-in fallback (used only when matplotlib isn't available, or for a
# name matplotlib doesn't have) — a 3-stop approximation per name.
_FALLBACK_STOPS: dict[str, list[str]] = {
    "viridis":  ["#440154", "#21918c", "#fde725"],
    "plasma":   ["#0d0887", "#cc4778", "#f0f921"],
    "inferno":  ["#000004", "#bc3754", "#fcffa4"],
    "magma":    ["#000004", "#b73779", "#fcfdbf"],
    "cividis":  ["#00204d", "#7c7b78", "#ffea46"],
    "coolwarm": ["#3b4cc0", "#dddddd", "#b40426"],
    "RdBu":     ["#b2182b", "#f7f7f7", "#2166ac"],
    "twilight": ["#e2d9e2", "#3f3a76", "#e2d9e2"],
    "hsv":      ["#ff0000", "#00ff00", "#0000ff"],
    "tab10":    ["#1f77b4", "#ff7f0e", "#2ca02c"],
}
_GENERIC_FALLBACK = [theme.Colors.canvas, theme.Colors.accent, theme.Colors.on_accent]


# The colour-map strip is this fraction of a line high, never under a floor; the picker's list is at least this
# many lines high and this many digits wide, never under its own floors; the name column fits the longest map name.
_STRIP_H_LINES, _STRIP_H_FLOOR = 0.85, 12
_NAME_MIN_W_FLOOR = 80
_LIST_MIN_H_LINES, _LIST_MIN_H_FLOOR = 14, 180
_LIST_MIN_W_DIGITS, _LIST_MIN_W_FLOOR = 24, 260


def _cmap_stops(name: str, n: int = 24) -> list[QColor]:
    """Colour stops for *name*, sampled from matplotlib if available."""
    try:
        import matplotlib  # noqa: F401
        from widgets.lut_cmaps import lut_cmap
        cmap = lut_cmap(name)  # black→colour for the mono LUTs (Reds/Greens/…)
        out = []
        for i in range(n):
            r, g, b, _a = cmap(i / (n - 1))
            out.append(QColor(round(r * 255), round(g * 255), round(b * 255)))
        return out
    except Exception:
        fb = _FALLBACK_STOPS.get(name, _GENERIC_FALLBACK)
        return [QColor(c) for c in fb]


def _all_lut_names() -> list[str]:
    seen, out = set(), []
    for names in _CATEGORIES.values():
        for n in names:
            if n not in seen:
                seen.add(n)
                out.append(n)
    return out


class _LutRow(QWidget):
    """One row in the picker: a gradient strip + a monospace name; click → pick."""

    clicked = Signal(str)

    def __init__(self, name: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._name = name
        self.setObjectName("LutRow")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(theme.Spacing.sm, theme.Spacing.xs,
                               theme.Spacing.sm, theme.Spacing.xs)
        lay.setSpacing(theme.Spacing.sm)
        strip = GradientStrip(_cmap_stops(name))
        strip.setFixedHeight(max(_STRIP_H_FLOOR, round(self.fontMetrics().height() * _STRIP_H_LINES)))
        strip.setMinimumWidth(_STRIP_MIN_W)
        strip.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        lbl = QLabel(name, self)
        lbl.setProperty("textRole", "number")
        lbl.setMinimumWidth(max(_NAME_MIN_W_FLOOR, self.fontMetrics().horizontalAdvance("twilight_shifted")))
        lay.addWidget(strip, 1)
        lay.addWidget(lbl, 0)

    def name(self) -> str:
        return self._name

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self._name)
        super().mousePressEvent(event)


class LutSelector(QWidget):
    lutChanged = Signal(str, bool)   # (name, reversed)
    #: The trigger was pressed: the searchable list, for the host to show as a
    #: page (an inspector). The selector opens no surface of its own.
    listRequested = Signal(QWidget)
    #: A map was picked from the list (also when it is the one already set).
    listPicked = Signal()

    def __init__(self, parent: QWidget | None = None, *,
                 lut: str = "viridis", reversed: bool = False,
                 default: str = "viridis") -> None:
        super().__init__(parent)
        self.setObjectName("LutSelector")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._default = default
        self._lut = lut if lut in _all_lut_names() else "viridis"
        self._reversed = bool(reversed)
        self._rows: list[_LutRow] = []
        self._cat_headers: list[QLabel] = []

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(theme.Spacing.xs)

        # trigger: gradient + name (a flat button), then reverse + reset
        self._trigger = QPushButton(self)
        self._trigger.setObjectName("LutTrigger")
        self._trigger.setCursor(Qt.PointingHandCursor)
        tl = QHBoxLayout(self._trigger)
        # A push button's own minimum is its text's, and this one has none: its minimum is its layout's (the strip's
        # least and the whole name), or a row short of room squeezes the name under the reverse and reset buttons.
        tl.setSizeConstraint(QLayout.SetMinimumSize)
        tl.setContentsMargins(theme.Spacing.xs, 0, theme.Spacing.xs, 0)
        tl.setSpacing(theme.Spacing.sm)
        self._trigger_strip = GradientStrip(_cmap_stops(self._lut), reversed=self._reversed)
        self._trigger_strip.setFixedHeight(
            max(_STRIP_H_FLOOR, round(self.fontMetrics().height() * _STRIP_H_LINES)))
        # The strip yields space first so the name label is never squeezed to zero
        # (which let the gradient cover the name at narrow widths).
        self._trigger_strip.setMinimumWidth(_TRIGGER_STRIP_MIN_W)
        self._trigger_strip.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._trigger_name = QLabel(self._lut, self._trigger)
        self._trigger_name.setProperty("textRole", "number")
        # Protect the name from shrinking below its text so it's always readable.
        self._trigger_name.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Preferred)
        tl.addWidget(self._trigger_strip, 1)
        tl.addWidget(self._trigger_name, 0)
        self._trigger.clicked.connect(self._open_list)
        lay.addWidget(self._trigger, 1)

        self._reverse_btn = QToolButton(self)
        self._reverse_btn.setObjectName("LutReverse")
        touch_glyph.mark(self._reverse_btn)
        from widgets import icons
        self._reverse_btn.setIcon(icons.make_icon("arrow-left-right", 14))
        self._reverse_btn.setCheckable(True)
        self._reverse_btn.setChecked(self._reversed)
        self._reverse_btn.setCursor(Qt.PointingHandCursor)
        self._reverse_btn.setToolTip("Reverse LUT")
        self._reverse_btn.toggled.connect(self._on_reverse_toggled)
        lay.addWidget(self._reverse_btn)

        self._reset_btn = QToolButton(self)
        self._reset_btn.setObjectName("LutReset")
        self._reset_btn.setText("Reset")
        self._reset_btn.setCursor(Qt.PointingHandCursor)
        self._reset_btn.setToolTip(f"Reset to {self._default}")
        self._reset_btn.clicked.connect(lambda: self.setLut(self._default, False))
        lay.addWidget(self._reset_btn)

        self._list: QWidget | None = None

    # ── API ──────────────────────────────────────────────────────────────
    def setLut(self, name: str, reversed: bool = False) -> None:
        if name not in _all_lut_names():
            name = self._lut
        changed = (name != self._lut or bool(reversed) != self._reversed)
        self._lut = name
        self._reversed = bool(reversed)
        self._trigger_strip.setStops(_cmap_stops(self._lut))
        self._trigger_strip.setReversed(self._reversed)
        self._trigger_name.setText(self._lut)
        self._reverse_btn.blockSignals(True)
        self._reverse_btn.setChecked(self._reversed)
        self._reverse_btn.blockSignals(False)
        if changed:
            self.lutChanged.emit(self._lut, self._reversed)

    def lut(self) -> str:
        return self._lut

    def bindingAdapter(self):  # Qt naming
        """``(getter, setter, signal)`` for ``ui.controls.build.adopt``: the map as its name with the trailing ``_r`` of
        a reversed one (``viridis_r``), set by that name, and the selector's own change of map."""
        def get() -> str:
            return f"{self._lut}_r" if self._reversed else self._lut

        def set_(value) -> None:
            name = str(value or "")
            reverse = name.endswith("_r")
            self.setLut(name[:-2] if reverse else name, reverse)

        return get, set_, self.lutChanged

    def isReversed(self) -> bool:
        return self._reversed

    @staticmethod
    def availableLuts() -> dict[str, list[str]]:
        return {k: list(v) for k, v in _CATEGORIES.items()}

    # ── internals ────────────────────────────────────────────────────────
    def _on_reverse_toggled(self, on: bool) -> None:
        if on != self._reversed:
            self.setLut(self._lut, on)

    def listWidget(self) -> QWidget:
        """The searchable list of colour maps, built on first use. It is this
        selector's child, hidden, until a host shows it."""
        if self._list is None:
            self._list = self._build_list()
            self._list.hide()
        return self._list

    def _open_list(self) -> None:
        content = self.listWidget()
        # ensure the search box is cleared each open
        self._search.setText("")
        self._apply_filter("")
        self.listRequested.emit(content)

    def _build_list(self) -> QWidget:
        content = QWidget(self)
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(theme.Spacing.sm)
        self._search = SearchInput(placeholder="Filter LUTs…", hint="")
        self._search.textChanged.connect(self._apply_filter)
        v.addWidget(self._search)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setMinimumHeight(max(_LIST_MIN_H_FLOOR, round(self.fontMetrics().height() * _LIST_MIN_H_LINES)))
        scroll.setMinimumWidth(
            max(_LIST_MIN_W_FLOOR, round(self.fontMetrics().horizontalAdvance("0") * _LIST_MIN_W_DIGITS)))
        inner = QWidget()
        iv = QVBoxLayout(inner)
        iv.setContentsMargins(0, 0, 0, 0)
        iv.setSpacing(theme.Spacing.xs)
        for cat, names in _CATEGORIES.items():
            hdr = QLabel(cat.upper())
            hdr.setProperty("textRole", "label")
            hdr.setProperty("lutCategory", True)
            iv.addWidget(hdr)
            self._cat_headers.append(hdr)
            for nm in names:
                row = _LutRow(nm)
                row.clicked.connect(self._pick)
                iv.addWidget(row)
                self._rows.append(row)
        iv.addStretch(1)
        scroll.setWidget(inner)
        v.addWidget(scroll, 1)
        return content

    def _apply_filter(self, text: str) -> None:
        q = (text or "").strip().lower()
        total = len(self._rows)
        shown = 0
        # row visibility
        for row in self._rows:
            vis = (q in row.name().lower()) if q else True
            row.setVisible(vis)
            if vis:
                shown += 1
        # category headers: hide a header if none of its rows are visible
        cat_names = list(_CATEGORIES.items())
        row_idx = 0
        for (cat, names), hdr in zip(cat_names, self._cat_headers):
            any_vis = False
            for _nm in names:
                if self._rows[row_idx].isVisible():
                    any_vis = True
                row_idx += 1
            hdr.setVisible(any_vis)
        self._search.setHintText(f"{shown} / {total}")

    def _pick(self, name: str) -> None:
        self.setLut(name, self._reversed)
        self.listPicked.emit()       # the host leaves the list's page

    # ── style ────────────────────────────────────────────────────────────


# ── standalone visual test ──────────────────────────────────────────────────
if __name__ == "__main__":
    from PySide6.QtWidgets import QApplication, QFormLayout, QVBoxLayout, QWidget as _QW

    app = QApplication.instance() or QApplication(_sys.argv)
    app.setStyleSheet(theme.qss())

    root = _QW()
    root.setWindowTitle("LutSelector — demo")
    pad = theme.Spacing.lg
    outer = QVBoxLayout(root)
    outer.setContentsMargins(pad, pad, pad, pad)
    outer.setSpacing(theme.Spacing.md)
    title = QLabel("LutSelector")
    title.setProperty("textRole", "pageTitle")
    outer.addWidget(title)

    form = QFormLayout()
    form.setSpacing(theme.Spacing.md)
    lut = LutSelector(lut="viridis")
    lut2 = LutSelector(lut="coolwarm", reversed=True, default="coolwarm")
    form.addRow("Channel GFP LUT:", lut)
    form.addRow("Channel RFP LUT:", lut2)
    outer.addLayout(form)

    echo = QLabel("(pick a LUT / toggle reverse)")
    echo.setProperty("textRole", "label")
    outer.addWidget(echo)
    lut.lutChanged.connect(lambda n, rv: echo.setText(f"GFP LUT → {n}{' (reversed)' if rv else ''}"))
    lut2.lutChanged.connect(lambda n, rv: echo.setText(f"RFP LUT → {n}{' (reversed)' if rv else ''}"))
    outer.addStretch(1)

    root.resize(460, 220)
    root.show()
    _sys.exit(app.exec())


def qss() -> str:
    c, r, t = theme.Colors, theme.Radii, theme.Typography
    return f"""
    #LutSelector {{ background: transparent; }}
    QPushButton#LutTrigger {{
        background-color: {c.control};
        border: 1px solid {c.field_edge};
        border-radius: {r.sm}px;
        padding: 2px 4px;
        text-align: left;
    }}
    QPushButton#LutTrigger:hover {{ border-color: {c.text_secondary}; }}
    QPushButton#LutTrigger QLabel[textRole="number"] {{
        color: {c.text_secondary};
        font-family: {t.family_mono};
        font-size: {t.small_size}px;
    }}
    QToolButton#LutReverse, QToolButton#LutReset {{
        background-color: {c.control};
        border: 1px solid {c.button_edge};
        border-radius: {r.sm}px;
        color: {c.text_secondary};
        padding: 3px 8px;
        font-size: {t.small_size}px;
    }}
    QToolButton#LutReverse:hover, QToolButton#LutReset:hover {{
        background-color: {c.hover}; color: {c.text_primary};
    }}
    QToolButton#LutReverse:checked {{
        background-color: {c.selected}; border-color: {c.accent}; color: {c.text_primary};
    }}
    #LutRow {{ background: transparent; border-radius: {r.xs}px; }}
    #LutRow:hover {{ background-color: {c.hover}; }}
    #LutRow QLabel[textRole="number"] {{ color: {c.text_secondary}; font-family: {t.family_mono}; font-size: {t.small_size}px; }}
    QLabel[textRole="label"][lutCategory="true"] {{ color: {c.text_secondary}; padding-top: {theme.Spacing.xs}px; }}
    """
