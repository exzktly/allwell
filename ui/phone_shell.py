"""Phone layout: the shell half — the controls, the window, the restyle.

``core/phone_layout.py`` holds the flag and the Qt-free rules; this module is
the Qt half that the main window (``allwell.AllWellApp``) owns. It imports no
pane. Everything it touches inside one is handed to it as a
:class:`PhoneHandles` built by the window, which is the one place that knows
where those widgets live — so a pane that moves a widget breaks one line in
``allwell.py`` rather than a reach somewhere in here.

What phone layout does, and where:

* **Window fits its screen** (:meth:`PhoneShell.fit_window`) — in *both*
  layouts. RealVNC resizes the Windows desktop to the phone's shape; a window
  whose minimum is wider than that desktop hangs off its edge, taking every
  control there with it, including the one that would fix it.
* **One column.** The band's ☰ slides the pane's whole left panel (Review's
  sections and well plate, the Analyze form) out over the page from the left
  edge — ``ui.phone_drawer.RailDrawer`` lends the panels to that drawer and
  gives them back.
* **Chrome that suits a thumb**: the header row goes, the mode bar drops its
  glyphs, desk-only and destructive buttons go, the keyboard hints go; text
  size and the way back to the desktop layout sit behind the band's ⋯. The
  page's own controls go to a strip at the window's *foot*, in thumb reach:
  one "Bar Plots ▾" menu (the section's pages, then every other section),
  **Wells** (the page's plate in a sheet over the live plot) and
  **Controls** (the page's control band in a sheet).
* **Everything that scrolls, scrolls by a drag** (:func:`grab_every_scroll_area`
  and the sweep), except where a drag already means something
  (:func:`drag_scroll_eligible`, ``_DragOwnerGuard``); scroll bars are a
  thumb wide (``theme._touch_qss``).
* **Larger text** (:meth:`PhoneShell.set_text_size`): the size tokens are
  scaled and the stylesheet re-applied — about 6 s on a loaded app, under an
  overlay that swallows the taps made meanwhile — then one explicit pass
  rebuilds what froze a size at construction (:func:`rescale_widgets`), and
  every plot's DPI follows (:func:`scale_canvases`).
"""

from __future__ import annotations

import logging
import re
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QEvent, QObject, QRect, Qt, QTimer
from PySide6.QtGui import QAction, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QApplication, QComboBox, QLabel,
    QLineEdit, QMenu, QToolButton, QVBoxLayout, QWidget,
)
import shiboken6

from core import phone_layout
from core.safe import swallowed
from ui import phone_inspector, phone_window, theme
from ui.metrics import MEASURES_ITSELF
from widgets import form_registry, touch_glyph
from widgets.canvas import PINNED_MIN_HEIGHT
from widgets.list_row import literal_ampersands
from widgets.menu_marks import mark_current
from widgets.control_band import ControlBand
from ui import buttons


def all_live_widgets() -> list:
    """``QApplication.allWidgets()``, without anything that is not a live ``QWidget``.

    ``allWidgets`` hands back C++ pointers, and the binding maps each to whatever Python wrapper already sits at
    that address. A wrapper Python still holds for an object Qt has freed — a ``QStandardItem`` of a combo's model,
    seen on the CI runner — can share its address with a widget allocated later and come back here in the widget's
    place: with no ``parentWidget`` (an ``AttributeError`` out of the whole phone switch), or as a widget wrapper whose
    object is gone. Every walk of the application's widgets in this module goes through here, so none touches one
    (CLAUDE.md §7.10 #7)."""
    return [w for w in QApplication.allWidgets() if isinstance(w, QWidget) and shiboken6.isValid(w)]

_LOG = logging.getLogger(__name__)

#: The smallest window phone layout allows: a phone held upright, after the
#: remote viewer's own chrome, with room for the band and one row of content.
PHONE_MIN_W, PHONE_MIN_H = 320, 400

#: Qt's QWIDGETSIZE_MAX — what lifts a size pin.
_QWIDGETSIZE_MAX = 16_777_215


def _menu_text(name: str) -> str:
    """*name* as button or menu text. Qt reads a single ``&`` as a keyboard mnemonic, drops it and underlines the
    next letter ("Validate & Repair" drew as "Validate ̲Repair"), so every ``&`` of a page or tool name is doubled."""
    return literal_ampersands(name)


def _button_label(name: str) -> str:
    """The page button's text: the page or tool on screen, and the caret that says it opens a menu."""
    return f"{_menu_text(name)} ▾"

#: How long the restyle overlay outlives the restyle. Taps made during the
#: freeze are queued and delivered once the event loop resumes; the overlay
#: must still be there to receive them, or a second tap on the ☰ menu's
#: "Desktop layout" lands on whatever is underneath.
_OVERLAY_LINGER_MS = 400


@dataclass
class PhoneHandles:
    """Where the widgets phone layout rearranges live. Built by the window.

    Every field is optional so a trimmed build (a profile without one of the
    panes) still gets a working phone layout for what it has.
    """

    header: QWidget | None = None
    band: QWidget | None = None
    mode_bar: QWidget | None = None
    #: The window's shell controls (``ui.shell_controls.ShellControls``): the strip's ☰, Wells, Controls and Share are
    #: adopted into its binder. A window with none (a test) gets a set of the phone shell's own.
    shell: object | None = None
    #: Inserted before the mode bar / after it, in the band's layout.
    band_insert_at: int = 0
    #: Shown on the desktop, hidden in phone layout.
    desk_only: list[QWidget] = field(default_factory=list)
    #: The page sub-tab strip host (hidden in phone layout, mirrored by a menu).
    page_tabs_host: QWidget | None = None
    current_page_bar: Callable[[], object] | None = None
    mode: Callable[[], str] = lambda: "review"
    navigator_open: Callable[[], bool] = lambda: False
    set_navigator: Callable[[bool], None] = lambda _open: None
    #: Re-run every mode-dependent sync after a layout change.
    relayout: Callable[[], None] = lambda: None
    dashboards: Callable[[], list] = lambda: []
    #: The ⋯ menu's actions (each optional).
    reload: Callable[[], None] | None = None
    show_help: Callable[[], None] | None = None
    show_log: Callable[[], None] | None = None
    #: The log button's "!" badge, mirrored onto ⋯ while the status bar is gone.
    log_badge: QWidget | None = None
    #: The window's inspector (``widgets.inspector.Inspector``), which the
    #: Controls sheet hosts; ``None`` for a window with no Review pane, whose
    #: shell then keeps one of its own. And what fills it from the page on
    #: screen just before the sheet opens (the page's Appearance tab).
    inspector: Callable[[], object] | None = None
    fill_inspector: Callable[[], None] | None = None
    #: The commands about the open dataset (``ui.dataset_tools.Tool``), which
    #: ⋯ › *Dataset tools* lists; and Manage Remote Servers, whose button is
    #: in the title bar phone layout hides.
    dataset_tools: Callable[[], list] | None = None
    manage_remotes: Callable[[], None] | None = None
    #: The MCP window, whose button is there too.
    open_mcp: Callable[[], None] | None = None
    #: Roots whose page control bands phone layout moves into the Controls
    #: sheet (Review's pages, the Analyze output page). Datasets keeps its own:
    #: its tools put their Run buttons there.
    band_roots: Callable[[], list] = lambda: []
    #: Review's section list, laid out as a grid in the side rail.
    rail_nav: QWidget | None = None
    #: Sections the phone does not offer (desk tools).
    phone_hidden_sections: tuple = ()
    #: The side rail's drawer, sized here to the screen.
    rail_drawer: QWidget | None = None
    #: Analyze's output page: its body layout (turned to two columns in
    #: landscape), the rule between dashboard and log, and the dashboard.
    analyze_body: object | None = None
    analyze_rule: QWidget | None = None
    #: The status line's text ("4 well(s) | 72 nuclei"), shown at the top of
    #: the side rail since the status bar is gone on a phone.
    status_text: Callable[[], str] | None = None
    #: The stack of pages whose ``currentChanged`` is a page change (Review's
    #: notebook): phone layout sweeps for what the new page built at once.
    pages: QWidget | None = None
    #: Panes whose form pages are narrowed to the phone's width in phone layout
    #: (``ui/phone_fit``): Datasets, whose tools are laid out for the desk.
    fit_roots: Callable[[], list] = lambda: []
    #: Datasets' tools, for the page button in Datasets mode: their names, the
    #: one showing, and how to show one. The tool list is otherwise only in ☰.
    tool_names: Callable[[], list] = lambda: []
    current_tool: Callable[[], str] = lambda: ""
    show_tool: Callable[[str], None] = lambda _name: None
    #: Analyze's views in phone layout (Settings, Progress), for the page
    #: button in Analyze mode: their names, the one showing, how to show one.
    page_views: Callable[[], list] = lambda: []
    page_view: Callable[[], str] = lambda: ""
    show_page_view: Callable[[str], None] = lambda _name: None
    #: The well picker of the Review page on screen, as the widgets the Wells
    #: sheet borrows, top to bottom (the rail's plate slot, the All / None
    #: footer under it) — or ``[]`` when the page picks no wells.
    well_picker: Callable[[], list] = lambda: []
    #: How many wells are selected, for the Wells button's label; ``None``
    #: when there is no count to show.
    wells_count: Callable[[], int | None] = lambda: None
    #: The window's Back / Forward (``ui.page_history.PageHistory``): phone
    #: layout makes its own pair of buttons from it.
    history: object | None = None
    #: The splitter that holds Review's pages (and, at the desk, the rail
    #: beside them): on an unfolded foldable the Controls sheet docks in it,
    #: left of the page (``widgets.docked_panel``).
    centre_split: QWidget | None = None


# ── the rescale pass ──────────────────────────────────────────────────────
#: A font size inside a stylesheet. Every one in the app's sources is written
#: from ``theme.Typography`` (``tests/test_font_sizes_come_from_tokens.py``),
#: which is what makes rescaling it exact: a sheet was written at whatever
#: scale was in force when its widget wrote it.
_FONT_SIZE_RE = re.compile(r"(font-size\s*:\s*)(\d+(?:\.\d+)?)(px|pt)")

#: Widgets whose fixed width or height is there to fit their text, and so
#: should grow with it. Containers are absent on purpose: a fixed-width rail or
#: dock is a layout decision, and phone layout lifts those widths itself. A
#: composite control that holds text declares ``_aw_fits_text = True``.
_TEXT_CLASSES = (QLabel, QLineEdit, QAbstractSpinBox, QComboBox, QAbstractButton)

# Dynamic properties, not Python attributes: a PySide wrapper can be collected
# and rebuilt for a live C++ widget, and an attribute stashed on the old
# wrapper goes with it (ARCHITECTURE §7, the FlowLayout watcher).
_P_SHEET_BASE, _P_SHEET_WRITTEN = "_awSheetBase", "_awSheetWritten"
_P_FIXED_BASE, _P_FIXED_WRITTEN = "_awFixedBase", "_awFixedWritten"
_P_FONT_BASE, _P_FONT_WRITTEN = "_awFontBase", "_awFontWritten"
#: A minimum height the widget's own code set, kept while the touch floors'
#: ``min-height`` rules own the minimum (see :func:`remember_code_minimums`; ``_P_CODE_MIN_W`` the same for a width).
_P_CODE_MIN_H = "_awCodeMinH"
#: Qt's own marker for a minimum height a stylesheet rule set. Qt resets the
#: minimum to 0 when the rule goes, whatever the code had set before it.
_QSS_MIN_H = "_q_stylesheet_minh"
_QSS_MIN_W = "_q_stylesheet_minw"
_P_CODE_MIN_W = "_awCodeMinW"

#: The posted events the rescale pass delivers before the widgets that size
#: themselves re-measure: the re-polish the restyle queued, and the layouts it
#: invalidated. Nothing else — no queued call, no timer (see rescale_widgets).
_PASS_EVENTS = (QEvent.PolishRequest, QEvent.Polish, QEvent.LayoutRequest)


def scale_sheet(sheet: str, ratio: float, *, step: float = 1.0) -> str:
    """*sheet* with every font size multiplied by *ratio*, rounded to *step*.

    Scaling up rounds to whole pixels, as a token would. Scaling *back* — to
    recover the size a widget's own sheet was written at — rounds to half a
    pixel, which is the finest step the app's tokens use: ``11 × 1.75`` was
    written as 19, and ``19 ÷ 1.75`` is 10.86, which must come back as 11,
    not stay as a 10.9 the desk never had.
    """
    def _one(m):
        v = round(float(m.group(2)) * ratio / step) * step
        txt = str(int(v)) if v == int(v) else f"{v:g}"
        return f"{m.group(1)}{txt}{m.group(3)}"
    return _FONT_SIZE_RE.sub(_one, sheet)


def _owned(w: QWidget) -> bool:
    """Is *w* inside a widget that sizes its own subtree (``_aw_owns_sizes``)?"""
    p = w.parentWidget()
    while p is not None:
        if getattr(type(p), "_aw_owns_sizes", False):
            return True
        p = p.parentWidget()
    return False


def _rescale_sheet(w: QWidget, prev: float, new: float) -> None:
    sheet = w.styleSheet()
    if not sheet or "font-size" not in sheet:
        return
    base = w.property(_P_SHEET_BASE)
    if base is None or sheet != w.property(_P_SHEET_WRITTEN):
        # Not what this pass last wrote: the widget (re)wrote it itself, from
        # the tokens in force at the time — the previous scale.
        base = scale_sheet(sheet, 1.0 / prev, step=0.5)
    out = scale_sheet(base, new)
    if out != sheet:
        w.setStyleSheet(out)
    w.setProperty(_P_SHEET_BASE, None if new == 1.0 else base)
    w.setProperty(_P_SHEET_WRITTEN, None if new == 1.0 else out)


def _fits_text(w: QWidget) -> bool:
    return isinstance(w, _TEXT_CLASSES) or getattr(type(w), "_aw_fits_text", False)


def _rescale_axis(w: QWidget, axis: str, prev: float, new: float) -> None:
    """Scale one fixed dimension of *w* from the size it had at the desk."""
    lo, hi = ((w.minimumWidth(), w.maximumWidth()) if axis == "w"
              else (w.minimumHeight(), w.maximumHeight()))
    cur = lo if lo == hi and lo > 0 else 0
    p_base, p_written = _P_FIXED_BASE + axis, _P_FIXED_WRITTEN + axis
    base, written = w.property(p_base), w.property(p_written)
    if base is None or written != cur:
        if prev != 1.0 or not cur:
            # Not fixed, or fixed by code while a scale was in force. Such a
            # size is nearly always the desk's: a widget measures itself in
            # its constructor, before the stylesheet has polished it, so off
            # the application font, which no scale touches — or it is a
            # literal. Measured on a window launched in phone layout, dividing
            # every such size by the scale shrank about 300 widgets below
            # their desk size (Analyze's form fields 40 px → 17); leaving
            # them is exact for all of them. The sizes that *are* read off
            # the scale — a glyph measured once shown, a plate's caps — are
            # re-derived by the widget's own ``_aw_rescale``.
            w.setProperty(p_base, None)
            w.setProperty(p_written, None)
            return
        base = cur
    out = round(base * new)
    (w.setFixedWidth if axis == "w" else w.setFixedHeight)(out)
    w.setProperty(p_base, None if new == 1.0 else base)
    w.setProperty(p_written, None if new == 1.0 else out)


def _rescale_fixed(w: QWidget, prev: float, new: float) -> None:
    # A width ``ui.metrics`` holds is measured again in the new type by the widget itself; scaling it here too would
    # treat a width measured in the phone's type as the desk's.
    if not _fits_text(w) or _owned(w) or w.property(MEASURES_ITSELF):
        return
    _rescale_axis(w, "w", prev, new)
    _rescale_axis(w, "h", prev, new)


def _rescale_ceiling(w: QWidget) -> None:
    """A width ceiling set at the desk (``theme.DESK_CEILING``), at the scale and touch floor now in force — unless
    the Controls sheet's form has lifted it while the field sits in the sheet; the form gives it back, on leaving, at
    the scale then in force. A field whose width ``ui.metrics`` also holds is re-fixed at its measure after the pass."""
    px = w.property(theme.DESK_CEILING)
    if px and w.maximumWidth() < _QWIDGETSIZE_MAX:
        w.setMaximumWidth(theme.desk_ceiling(int(px)))


def explicit_fonts() -> dict:
    """Every widget's font that its own code set, captured *before* a restyle.

    ``QApplication.setStyleSheet`` re-polishes every widget, and the re-polish
    replaces a font a widget set on itself with the stylesheet's — a heat map
    legend set to 7 pt comes back at the body size. So the fonts are read
    first and put back afterwards (scaled) by :func:`rescale_widgets`.
    """
    out = {}
    for w in all_live_widgets():
        try:
            if w.testAttribute(Qt.WA_SetFont):
                out[w] = QFont(w.font())
        except RuntimeError:
            swallowed()  # deleted C++ widget still listed by allWidgets
    return out


def remember_code_minimums() -> None:
    """Record every minimum height and width a widget's own code set, before a restyle.

    The touch floors (``theme._touch_qss``) put a ``min-height`` on buttons,
    fields, combos and check boxes. Qt writes a stylesheet's ``min-height``
    into the widget's minimum and, when the rule goes, resets the minimum to
    0 — not to what the code had set: all 96 Home › Labels cells, pinned at
    26 px, came back from one round trip with no minimum at all. A minimum the
    stylesheet owns (Qt's ``_q_stylesheet_minh``) is not the code's, so an
    earlier record of the code's survives a restyle made inside phone layout
    (a text-size change). :func:`restore_code_minimums` puts them back.

    Widths the same way: the floor a phone gives a button or field one glyph wide (``widgets.touch_glyph``) is a
    ``min-width``, and a separator field fixed at 30 px and a 14 px color dot came back from a round trip with no
    minimum width, free to be squeezed.
    """
    for w in all_live_widgets():
        try:
            for qss, prop, value in ((_QSS_MIN_H, _P_CODE_MIN_H, w.minimumHeight()),
                                     (_QSS_MIN_W, _P_CODE_MIN_W, w.minimumWidth())):
                if w.property(qss):
                    continue
                if value > 0:
                    w.setProperty(prop, value)
                elif w.property(prop) is not None:
                    w.setProperty(prop, None)
        except RuntimeError:
            swallowed()  # deleted C++ widget still listed by allWidgets


def restore_code_minimums() -> None:
    """After a restyle: give back the minimum heights and widths a stylesheet rule took
    and has now let go of (see :func:`remember_code_minimums`)."""
    for w in all_live_widgets():
        try:
            h = w.property(_P_CODE_MIN_H)
            if h is not None and not w.property(_QSS_MIN_H):
                if w.minimumHeight() == 0:
                    w.setMinimumHeight(int(h))
                w.setProperty(_P_CODE_MIN_H, None)
            v = w.property(_P_CODE_MIN_W)
            if v is not None and not w.property(_QSS_MIN_W):
                if w.minimumWidth() == 0:
                    w.setMinimumWidth(int(v))
                w.setProperty(_P_CODE_MIN_W, None)
        except RuntimeError:
            swallowed()  # deleted C++ widget still listed by allWidgets


def _font_size(f: QFont) -> tuple[str, float]:
    return ("pt", f.pointSizeF()) if f.pointSizeF() > 0 else ("px", float(f.pixelSize()))


def _rescale_font(w: QWidget, font: QFont, prev: float, new: float) -> None:
    """Put back the font *w* set on itself, at scale *new*."""
    size = _font_size(font)
    base, written = w.property(_P_FONT_BASE), w.property(_P_FONT_WRITTEN)
    if base is None or tuple(written or ()) != size:
        # Set by the widget's code (or by the stylesheet's re-polish, which
        # marks the font as set too), at the scale in force when it ran: its
        # desk size is that divided by the scale, to the half point or whole
        # pixel. The stylesheet's ``*`` rule gives every widget a size at its
        # polish, so a font that is still there to be read is the
        # stylesheet's or one set later from a token. A run log built in
        # phone layout carries the stylesheet's 31 px; read as a literal, it
        # stayed 31 px at the desk.
        kind, value = size
        value = (round(value / prev * 2) / 2 if kind == "pt"
                 else float(round(value / prev)))
        base = (kind, value)
    kind, value = base
    f = QFont(font)
    if kind == "pt":
        f.setPointSizeF(value * new)
    else:
        f.setPixelSize(max(1, round(value * new)))
    w.setFont(f)
    w.setProperty(_P_FONT_BASE, None if new == 1.0 else list(base))
    w.setProperty(_P_FONT_WRITTEN, None if new == 1.0 else list(_font_size(f)))


def rescale_widgets(prev: float, new: float, widgets=None, fonts=None) -> int:
    """Bring every live widget from UI scale *prev* to *new*. Returns how many
    widgets defined their own ``_aw_rescale``.

    The application stylesheet is the caller's (``theme.qss()``); this is for
    what a widget froze at construction:

    * font sizes in its own stylesheet, rescaled in place — so a sheet that
      encodes state (a mode segment's active fill, a headline's tone) keeps
      it, which a rebuilt-from-scratch sheet would not;
    * a fixed width or height on a widget that holds text, scaled from the
      size it had at the desk — one fixed while a scale was in force is left
      as it is, since it was almost always measured before the stylesheet
      polished the widget, or is a literal (:func:`_rescale_axis`);
    * a font the widget set on itself (*fonts*, from :func:`explicit_fonts`
      taken before the restyle, which wiped them) — one set while a scale was
      in force is read as scaled, since the stylesheet re-polishes every font
      and only a stylesheet's or a token's survives to be read
      (:func:`_rescale_font`);
    * the polish and layout events the restyle queued, and nothing else;
    * and last, ``_aw_rescale()`` for widgets with sizes of their own to
      re-derive — an icon's glyph, a dashboard's stage columns, an empty
      state's glyph and floors, a plate's caps, a plot card's figure pin.

    One explicit pass rather than an event filter per widget: a filter that
    re-sets a sheet on ``StyleChange`` re-fires ``StyleChange`` (why PlotCard
    reverted ``install_qss_refresh``).
    """
    snapshot = list(widgets if widgets is not None else all_live_widgets())
    owners = []
    for w in snapshot:
        try:
            _rescale_sheet(w, prev, new)
            _rescale_fixed(w, prev, new)
            _rescale_ceiling(w)
            if callable(getattr(type(w), "_aw_rescale", None)):
                owners.append(w)
        except RuntimeError:
            swallowed()  # deleted C++ widget still listed by allWidgets
    for w, font in (fonts or {}).items():
        try:
            _rescale_font(w, font, prev, new)
        except RuntimeError:
            swallowed()  # deleted since the fonts were read
    # Let the polish and layout work the restyle queued land first: an owner
    # re-measures off its own font and its children's sizes, which are stale
    # until they have. Those two event types only — never processEvents, and
    # never every posted event. processEvents runs timers, and on Windows it
    # keeps going until the message queue is empty, so a zero-delay timer that
    # re-armed itself held it there for good: the restyle never returned and
    # its busy overlay stayed up (reported: "Resizing for your screen…" for
    # over two minutes). A bare sendPostedEvents() is not safe either: it
    # delivers every queued call — QTimer.singleShot(0, …) callbacks, queued
    # and cross-thread signals, Windows' zero-interval timer events — about
    # 9,400 of them in one switch on a loaded app, each running in the middle
    # of the pass. Nothing queued belongs inside it.
    for kind in _PASS_EVENTS:
        QApplication.sendPostedEvents(None, kind)
    # Innermost first: an owner that measures its children (a plot card's
    # chrome, the mode bar's segments) must see them already re-derived. In
    # the order allWidgets() happens to give, a card measured its header with
    # the phone's icons still in it and kept 21 px too much at the desk.
    for w in sorted(owners, key=_depth, reverse=True):
        try:
            w._aw_rescale()
        except RuntimeError:
            swallowed()  # deleted while the pass ran
    return len(owners)


def _depth(w: QWidget) -> int:
    """How many ancestors *w* has (0 for a window); -1 once it is deleted."""
    n = 0
    try:
        p = w.parentWidget()
        while p is not None:
            n += 1
            p = p.parentWidget()
    except RuntimeError:
        swallowed()  # deleted while the pass ran
        return -1
    return n


# ── plots ─────────────────────────────────────────────────────────────────
def scale_canvas(canvas, factor: float) -> None:
    """Draw *canvas*'s figure as if the screen's DPI were *factor* times larger.

    One lever for everything matplotlib sizes in points — tick labels, titles,
    line widths, markers — which is all of a plot's text: the renderers fix it
    at 8–9 pt (``review/core/plot_style.py``). The figure keeps its pixel size;
    its size in inches shrinks instead, so the same pixels carry bigger type.
    ``_original_dpi`` is set too because it is what matplotlib's Qt canvas
    multiplies by the device pixel ratio when the window changes screen —
    without it, rotating the phone (a resolution change) drops the scale.
    """
    fig = getattr(canvas, "figure", None)
    if fig is None:
        return
    base = getattr(fig, "_aw_dpi_base", None)
    if base is None:
        base = getattr(fig, "_original_dpi", fig.dpi)
        fig._aw_dpi_base = base
    target = base * factor
    if getattr(fig, "_original_dpi", None) == target and getattr(fig, "_aw_dpi_factor", 1.0) == factor:
        return
    fig._original_dpi = target
    fig._aw_dpi_factor = factor
    ratio = getattr(canvas, "device_pixel_ratio", 1.0) or 1.0
    fig.set_dpi(target * ratio)
    from PySide6.QtGui import QResizeEvent
    size = canvas.size()
    # The canvas re-derives the figure's inches from its pixel size on a
    # resize; sending one with the current size is how to ask it to.
    QApplication.sendEvent(canvas, QResizeEvent(size, size))
    canvas.draw_idle()


def _canvases():
    """Every live plot canvas — each declared itself when it was built."""
    return form_registry.declared("canvas")


def scale_canvases(factor: float) -> int:
    """Scale every live plot canvas. Returns how many."""
    canvases = _canvases()
    for c in canvases:
        try:
            scale_canvas(c, factor)
        except RuntimeError:
            swallowed()  # canvas deleted while the list was being walked
    return len(canvases)


#: The kinds of widget ``PhoneShell.adapt`` gives a phone form — the one roster
#: of them. A widget declares its kind where it is built
#: (``widgets.form_registry``); ``adapt`` dispatches on it
#: (``PhoneShell._ADAPTERS``) and :func:`_phone_relevant` watches every widget
#: that has one, so a kind added here is both watched and adapted; a kind that
#: ``_ADAPTERS`` lacks fails ``tests/test_phone_layout.py``.
ADAPTED_KINDS = frozenset(
    ("controls", "toolbar", "stepper", "canvas", "hint", "strip", form_registry.CUSTOM))


def _adapt_kind(w: QWidget) -> str | None:
    """Which kind of phone form ``PhoneShell.adapt`` gives *w*, or ``None`` for a
    widget it leaves alone: the kind the widget declared with
    ``widgets.form_registry`` — a page's controls, a plot toolbar, a stepper, a
    plot canvas, an ⓘ, or a form a view registered for itself."""
    declared = form_registry.kind_of(w)
    return declared if declared in ADAPTED_KINDS else None


def _phone_relevant(w: QWidget) -> bool:
    """Whether phone layout acts on *w* when it is shown: whatever
    :func:`_adapt_kind` names, plus a window of its own (a dialog, a pop-out: its
    phone form, :func:`ui.phone_window.kind`). Everything else is left alone and
    never watched."""
    return _adapt_kind(w) is not None or phone_window.kind(w) is not None


class _RefitOnLayout(QObject):
    """Re-fits a bottom sheet (``Drawer.refit``) whenever the widget it is
    installed on lays out again or changes size."""

    def __init__(self, watched: QWidget, sheet) -> None:
        super().__init__(watched)
        self._sheet = sheet

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if isinstance(ev, QEvent) and ev.type() in (QEvent.LayoutRequest, QEvent.Resize):
            self._sheet.refit()
        return False


class _DragOwnerGuard(QObject):
    """On a viewport that scrolls by a drag: a drag that starts on a plate or
    a slider is left to it — a plate being whatever declared that it owns its
    drag (``widgets.form_registry.declare_drag_owner``), never a class name. Qt asks the viewport before it starts scrolling
    (``QScrollPrepareEvent``); refused, the press reaches the widget under it
    as if no gesture were there. Grabbed without this, a swipe starting on a
    plate neither selected wells nor scrolled.

    A drag that starts inside a smaller scroll area of its own — Analyze's log
    on the Progress page, which itself scrolls — is left to that area too, when
    it scrolls by a drag and has somewhere to go (:func:`_inner_area_owns_drag`).
    Both viewports accept the gesture otherwise, and the outer one wins it: a
    swipe on the log scrolled the page and the log stayed where it was.

    So is a drag that starts on any widget whose class reads mouse moves
    itself (:func:`_handles_own_drag` — a colour picker's square, an Image
    Table chip), and one on a plot, except on a plot page's own scroll area
    (marked by ``_swipe_plot_area``), where a swipe on the plot is how the page
    scrolls. A plot anywhere else — a dialog's — may be one you draw on."""

    def __init__(self, viewport: QWidget) -> None:
        super().__init__(viewport)
        self._viewport = viewport
        self._release = QTimer(self)
        self._release.setSingleShot(True)
        self._release.timeout.connect(self._release_grab)

    def release_soon(self) -> None:
        """Give the viewport's gesture back to Qt once nothing can be inside
        it (:func:`set_drag_scroll` says why it is never done at once)."""
        self._release.start(0)

    def _release_grab(self) -> None:
        from PySide6.QtCore import QThread
        from PySide6.QtWidgets import QScroller
        vp = self._viewport
        if not shiboken6.isValid(vp) or vp.property(_P_DRAG_SCROLL):
            return                      # gone, or scrolling by a drag again: keep the grab
        if QThread.currentThread().loopLevel() > 1:
            # A dialog's own event loop is running, and the click that opened
            # it may be one this viewport's recognizer is still replaying.
            self._release.start(_RELEASE_RETRY_MS)
            return
        QScroller.ungrabGesture(vp)
        vp.setProperty(_P_DRAG_GRABBED, None)
        vp.removeEventFilter(self)
        # Marked before ``deleteLater``: until the deferred delete runs, this
        # guard is still the viewport's child, and a ``set_drag_scroll(vp,
        # True)`` in that window would find it, install no new one, and leave
        # the fresh grab with no guard once this one is gone — and with
        # nothing that could ever release it (``_live_guard``).
        self.setProperty(_P_GUARD_RELEASED, True)
        self.deleteLater()

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if not isinstance(ev, QEvent) or ev.type() != QEvent.ScrollPrepare:
            return False
        if isinstance(obj, QWidget) and not obj.property(_P_DRAG_SCROLL):
            ev.ignore()                 # turned off; the grab is only waiting to be released
            return True
        from PySide6.QtWidgets import QAbstractSlider
        w = obj.childAt(ev.startPos().toPoint()) if isinstance(obj, QWidget) else None
        plots_swipe = isinstance(obj, QWidget) and bool(obj.property(_P_SWIPE_PLOTS))
        while w is not None and w is not obj:
            if _is_canvas(w):
                owns = not plots_swipe
            elif form_registry.owns_drag(w) is not None:
                owns = _plate_owns_drag(w)
            else:
                owns = (isinstance(w, QAbstractSlider) or _handles_own_drag(w)
                        or _inner_area_owns_drag(w))
            if owns:
                ev.ignore()
                return True
            w = w.parentWidget()
        return False


def _is_canvas(w: QWidget) -> bool:
    """A plot canvas: one built through ``widgets.canvas.make_canvas``."""
    return form_registry.kind_of(w) == "canvas"


def _handles_own_drag(w: QWidget) -> bool:
    """*w*'s class reads mouse moves itself — a colour picker's square, an
    Image Table chip you drag to a zone, a table you drag cells out of — so a
    drag on it means something to it. Derived from the class rather than kept
    as a roster, so a widget written tomorrow that handles its own drag is
    covered by having been written. Qt's own classes do not count: a plain
    button or label reads mouse moves only in C++, and gives the drag up."""
    for cls in type(w).__mro__:
        module = getattr(cls, "__module__", "") or ""
        if cls is object or module.startswith(("PySide6", "shiboken6")):
            continue
        if "mouseMoveEvent" in vars(cls):
            return True
    return False


def _inner_area_owns_drag(w: QWidget) -> bool:
    """*w* is a scroll area that scrolls by a drag of its own and has range to
    scroll — so a drag starting in it is its, not the page's around it. One
    with nothing to scroll leaves the drag to the page, so a short log does not
    become a dead spot to swipe the page from. Only vertical range counts: a
    page drag is vertical, so an unwrapped log with long lines and few rows
    must not take it."""
    from PySide6.QtWidgets import QAbstractScrollArea
    # Read from :func:`set_drag_scroll`'s own mark: Qt's ``hasScroller`` and
    # ``grabbedGesture`` both still answer yes after ``ungrabGesture``.
    if not isinstance(w, QAbstractScrollArea) or not w.viewport().property(_P_DRAG_SCROLL):
        return False
    bar = w.verticalScrollBar()
    return bar.maximum() > bar.minimum()


def _plate_owns_drag(w: QWidget) -> bool:
    """A plate keeps a drag that starts on it — unless it is a read-out
    (``setReportOnly``), which selects nothing. Analyze's run dashboard is one,
    and in phone layout it fills most of the Progress page: owning the drag
    there left almost nowhere to scroll the page from. The plate says which
    itself, where it is built and whenever it becomes a read-out
    (``widgets.form_registry.declare_drag_owner``)."""
    return form_registry.owns_drag(w) is True


#: Set on a viewport while :func:`set_drag_scroll` has it scrolling by a drag.
_P_DRAG_SCROLL = "_awDragScroll"

#: Set on a viewport from ``QScroller.grabGesture`` until ``ungrabGesture``:
#: Qt holds a gesture recognizer for it. Outlasts :data:`_P_DRAG_SCROLL` by the
#: time :func:`set_drag_scroll` waits before releasing a grab.
_P_DRAG_GRABBED = "_awDragGrabbed"

#: Set on a ``_DragOwnerGuard`` once it has released its viewport's grab and
#: is waiting to be deleted: it no longer counts as the viewport's guard.
_P_GUARD_RELEASED = "_awGuardReleased"

#: How long a release waits before asking again whether a dialog's event loop
#: is still running (``_DragOwnerGuard._release_grab``).
_RELEASE_RETRY_MS = 200

#: Set on the viewport of a plot page's scroll area (``_swipe_plot_area``): a
#: drag that starts on its plot scrolls the page. Anywhere else a drag that
#: starts on a plot is the plot's — a plot in a dialog may be one you draw on.
_P_SWIPE_PLOTS = "_awSwipePlots"


def drag_scroll_eligible(area: QWidget) -> bool:
    """Whether phone layout makes *area* scroll by a drag.

    Every scroll area does — the window's, a dialog's, a popover's, a combo
    box's list — except those whose own drag already means something:

    * an editable text box, where a drag places the cursor and selects text
      (a read-only one — a log — scrolls by the drag);
    * an item view that drags its items (reordering, drag and drop) — one
      that only selects scrolls, and a tap still selects (a combo box's list
      included: a drag on it used to pick whichever row it ended on);
    * a graphics view, which has drag modes of its own;
    * an area whose own class, or its viewport's, reads mouse moves itself
      (:func:`_handles_own_drag` — Heat Map's layout table drags cells out).

    A plate, a slider, a plot or any other widget that handles its own drag
    *inside* an area that scrolls keeps the drag through the viewport's guard
    (``_DragOwnerGuard``), not through this rule.
    """
    from PySide6.QtWidgets import (
        QAbstractItemView, QAbstractScrollArea, QGraphicsView, QPlainTextEdit, QTextEdit,
    )
    if not isinstance(area, QAbstractScrollArea) or isinstance(area, QGraphicsView):
        return False
    if isinstance(area, (QTextEdit, QPlainTextEdit)) and not area.isReadOnly():
        return False
    if isinstance(area, QAbstractItemView) and (
            area.dragEnabled() or area.dragDropMode() != QAbstractItemView.NoDragDrop):
        return False
    return not (_handles_own_drag(area) or _handles_own_drag(area.viewport()))


def grab_every_scroll_area(on: bool) -> int:
    """Make every eligible scroll area in the process scroll by a drag (*on*),
    or stop every one that does. Returns how many viewports it changed."""
    from PySide6.QtWidgets import QAbstractScrollArea
    n = 0
    for w in all_live_widgets():
        try:
            if not isinstance(w, QAbstractScrollArea):
                continue
            vp = w.viewport()
            if on and drag_scroll_eligible(w):
                set_drag_scroll(vp, True)
                n += 1
            elif not on and vp.property(_P_DRAG_SCROLL):
                set_drag_scroll(vp, False)
                n += 1
        except RuntimeError:
            swallowed()  # deleted while the list was walked
    return n


def _live_guard(viewport: QWidget) -> "_DragOwnerGuard | None":
    """*viewport*'s guard, or ``None`` — never one that has already released
    its grab and is only waiting for its deferred delete."""
    for guard in viewport.findChildren(_DragOwnerGuard, options=Qt.FindDirectChildrenOnly):
        if not guard.property(_P_GUARD_RELEASED):
            return guard
    return None


def set_drag_scroll(viewport: QWidget, on: bool) -> None:
    """Scroll *viewport*'s area by a left-button drag, or stop. Idempotent.

    **A viewport is grabbed once and never grabbed again while the grab is
    held, and a grab is never released from inside the call that asked.**
    Qt's recognizer holds a press on anything inside the viewport and replays
    it on release, so a button's ``clicked`` — and whatever it opens — runs
    *inside* the gesture manager's walk over its recognizers.
    ``QScroller.grabGesture`` on a viewport already grabbed is an ungrab and a
    new grab, and ``ungrabGesture`` removes the recognizer the walk is standing
    on; when the click's slot returns, Qt steps on from freed memory. That was
    the Windows access violation inside ``app.exec()`` with no Python frame,
    on choosing a folder in phone layout: Browse sits in the page's scroll
    area, its click is such a replay, the system dialog's opening and closing
    each change the focus window, and the sweep that follows a focus change
    (``PhoneShell._sweep(force=True)``) asked for every scroll area again
    while the dialog's loop ran. Linux reads the freed node and carries on,
    so no test crashed; valgrind names it.

    So turning it on grabs only a viewport not yet grabbed (adding a
    recognizer disturbs no walk), and turning it off only marks the viewport:
    its guard refuses every scroll from then on, and releases the grab from a
    timer once no dialog's event loop is running. One case is not covered: a
    slot that pumps ``processEvents`` itself (a batch export) is not a loop
    Qt counts, so a grab turned off during one can still be released under a
    replayed click.
    """
    from PySide6.QtWidgets import QScroller
    viewport.setProperty(_P_DRAG_SCROLL, bool(on))
    guard = _live_guard(viewport)
    if on:
        if not viewport.property(_P_DRAG_GRABBED):
            QScroller.grabGesture(viewport, QScroller.LeftMouseButtonGesture)
            viewport.setProperty(_P_DRAG_GRABBED, True)
        if guard is None:
            guard = _DragOwnerGuard(viewport)
            viewport.installEventFilter(guard)
    elif guard is not None:
        guard.release_soon()


class _FitOnShow(QObject):
    """On a form page under ``fit_roots``: in phone layout, fit it to its
    viewport (``ui/phone_fit``) whenever it is shown or its viewport changes
    width — a Datasets tool page is shown by the pane's own rail, which phone
    layout does not hear about, and turning the phone changes the width."""

    def __init__(self, area: QWidget, on_show=None, target=None) -> None:
        super().__init__(area)
        self._area = area
        #: What is fitted: the area's whole content, or — for the Controls
        #: sheet — the widget *target()* returns, the lent band's form. The band
        #: around it is never fitted: given a phone form of its own and its row
        #: turned, it did not survive going back to its page.
        self._target = target
        self._fitted: QWidget | None = None
        self._fitted_at: int | None = None
        # A page shown is a tool picked — from ☰ as well as the page button —
        # so the bar's label follows.
        self._on_show = on_show
        #: The content widget watched for a panel shown inside it after the fit
        #: (:meth:`_watch_content`), and the one-shot timer that fits it again.
        self._content: QWidget | None = None
        self._again = QTimer(self)
        self._again.setSingleShot(True)
        self._again.setInterval(0)
        self._again.timeout.connect(self._fit_again)

    def _watch_content(self) -> None:
        """Watch the page's content for a layout change: a panel shown inside a
        page already fitted — a tool's run dashboard, hidden until a dataset
        folder is chosen or a run starts — leaves the page's width as it was, so
        no show or resize of the page says it is there, and unfitted it held
        Concatenate, Validate & Repair and Zip Loose Folder 413-431 px wider than
        a 432 px phone."""
        content = self._area.widget()
        if content is None or content is self._content:
            return
        if self._content is not None and shiboken6.isValid(self._content):
            self._content.removeEventFilter(self)
        content.installEventFilter(self)
        self._content = content

    def _fit_again(self) -> None:
        """Fit what was shown since the last fit, if the page no longer fits:
        :func:`ui.phone_fit.fit` acts only on what overflows, so the rows already
        stacked stay as they are."""
        content = self._area.widget()
        if (self._fitted_at is None or content is None or not phone_layout.is_on()
                or not self._area.isVisible()):
            return
        try:
            if content.minimumSizeHint().width() > self._area.viewport().width():
                self._fit()
        except RuntimeError:
            swallowed()  # the page went before the fit ran

    def _fit(self) -> None:
        from ui import phone_fit
        content = self._area.widget()
        if self._target is None:
            self._fitted = None
            if content is not None:
                phone_fit.fit(self._area)
            return
        target = self._target()
        if target is None or content is None:
            return                           # nothing of the target's to fit (a band that is not a form)
        # The room the target has: the viewport less its offset on each side.
        x = target.mapTo(content, target.rect().topLeft()).x() if target is not content else 0
        self._fitted = target
        phone_fit.fit_content(target, self._area.viewport().width() - 2 * max(0, x))

    def _unfit(self) -> None:
        from ui import phone_fit
        fitted, self._fitted = self._fitted, None
        if fitted is not None:
            if shiboken6.isValid(fitted):
                phone_fit.unfit_content(fitted)
        elif self._target is None:
            phone_fit.unfit(self._area)

    def refit(self) -> None:
        if not phone_layout.is_on():
            if self._fitted_at is not None:
                self._unfit()
                self._fitted_at = None
            return
        width = self._area.viewport().width()
        if not self._area.isVisible() or width <= 0 or width == self._fitted_at:
            return
        if self._fitted_at is not None:
            self._unfit()                    # wider than before: stack less
        self._fit()
        self._fitted_at = width
        self._watch_content()

    def refit_now(self) -> None:
        """Fit the area to its viewport now, whatever width it was fitted at:
        the Controls sheet calls it once the controls it was lent are in."""
        if self._fitted_at is not None:
            self.release()
        self.refit()

    def release(self) -> None:
        """Give the content back its form from before the fit — the Controls
        sheet calls it before the controls go back to their page."""
        self._again.stop()
        if self._fitted_at is not None:
            self._unfit()
            self._fitted_at = None

    def eventFilter(self, obj, ev) -> bool:  # Qt naming
        if obj is not self._area:
            # The content: a child shown or resized inside it posts a layout
            # request. Fitted once the event loop turns, so a burst is one fit.
            if isinstance(ev, QEvent) and ev.type() == QEvent.LayoutRequest and self._fitted_at is not None:
                self._again.start()
            return False
        if isinstance(ev, QEvent) and ev.type() in (QEvent.Show, QEvent.Resize):
            try:
                self.refit()
                if ev.type() == QEvent.Show and self._on_show is not None \
                        and phone_layout.is_on():
                    self._on_show()
            except RuntimeError:
                swallowed()  # the page went while it was being fitted
        return False


class _PhoneEventFilter(QObject):
    """While phone layout is on, the things built or shown later get it too:
    a plot its DPI, a window of its own its phone form, a page's control band a
    place in the Controls sheet, a stepper its − / +, a toolbar its absence; and
    an ⓘ answers a tap, since nothing hovers.

    **Installed on those widgets only, never on the application.** It used to
    be an application-wide filter, so every event of every object in the
    process — Qt's own internal windows, animations and tooltips included —
    was handed to Python while phone layout was on. A Windows user hit a native
    access violation on this method's first line, called straight from
    ``app.exec()``: an event for an object already being torn down, wrapped for
    Python. Watching only the widgets :func:`_phone_relevant` names (found by
    ``PhoneShell._sweep``) keeps Python off every other object's events.
    """

    def __init__(self, shell: PhoneShell) -> None:
        super().__init__(shell)
        self._shell = shell

    def eventFilter(self, obj, event) -> bool:  # Qt naming
        t = event.type()
        if t == QEvent.MouseButtonRelease and isinstance(obj, QLabel) \
                and form_registry.kind_of(obj) == "hint" and obj.toolTip():
            from PySide6.QtWidgets import QToolTip
            QToolTip.showText(obj.mapToGlobal(obj.rect().bottomLeft()), obj.toolTip(), obj)
            return True
        if t != QEvent.Show or not isinstance(obj, QWidget):
            return False
        if phone_window.kind(obj) is not None:
            self._shell.fit_popup_window(obj)
        else:
            self._shell.adapt(obj)
        return False


def _is_dock(form) -> bool:
    """Whether a sheet's ``_aw_form`` is a docked column's (``"dock-left"`` / ``"dock-right"``) rather than an
    overlay's (``False`` upright, ``True`` sideways)."""
    return isinstance(form, str) and form.startswith("dock")


def fitted_rect(rect: QRect, avail: QRect) -> QRect:
    """*rect* moved — and shrunk only if it must be — to lie inside *avail*."""
    w = min(rect.width(), avail.width())
    h = min(rect.height(), avail.height())
    x = min(max(rect.x(), avail.x()), avail.x() + avail.width() - w)
    y = min(max(rect.y(), avail.y()), avail.y() + avail.height() - h)
    return QRect(x, y, w, h)


def clamp_to_screen(window: QWidget) -> None:
    """Bring a top-level window inside its screen's available area."""
    screen = window.screen() or QGuiApplication.primaryScreen()
    if screen is None:
        return
    avail = screen.availableGeometry()
    if window.minimumWidth() > avail.width() or window.minimumHeight() > avail.height():
        window.setMinimumSize(min(window.minimumWidth(), avail.width()),
                              min(window.minimumHeight(), avail.height()))
    frame = window.frameGeometry()
    fitted = fitted_rect(frame, avail)
    if fitted != frame:
        # frameGeometry includes the title bar; the client rect is inset by it.
        dx, dy = window.x() - frame.x(), window.y() - frame.y()
        window.setGeometry(fitted.x() + dx, fitted.y() + dy,
                           fitted.width() - (frame.width() - window.width()),
                           fitted.height() - (frame.height() - window.height()))


class _BusyOverlay(QWidget):
    """A sheet over the whole window that says what is happening and eats taps."""

    def __init__(self, parent: QWidget, text: str) -> None:
        super().__init__(parent)
        self.setObjectName("PhoneBusyOverlay")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QVBoxLayout(self)
        label = QLabel(text, self)
        label.setAlignment(Qt.AlignCenter)
        label.setWordWrap(True)
        lay.addWidget(label)
        self.setGeometry(parent.rect())

    def event(self, ev) -> bool:  # Qt naming
        if ev.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
                         QEvent.MouseButtonDblClick, QEvent.TouchBegin,
                         QEvent.TouchEnd, QEvent.Wheel):
            ev.accept()
            return True
        return super().event(ev)


#: Mode-dependent sizes of the phone's top bar, in phone points: a full bar
#: upright, a slimmer one sideways, where height is what the plots lack.
LANDSCAPE_BAR_PT = phone_layout.TOUCH_MIN_PT
#: The ☰ and ⋯ buttons sideways: square, inside the slim bar with 2 pt to spare
#: above and below (``HALF_STEP_PT``). The one touch target below
#: ``TOUCH_MIN_PT``, deliberately — sideways the bar's height is taken from the
#: plots. Upright they are ``TOUCH_ROW_PT`` squares.
LANDSCAPE_BAR_BUTTON_PT = LANDSCAPE_BAR_PT - theme.Spacing.xs
_SIDEWAYS_BAR_REASON = ("sideways, the top bar's height is taken from the plots, so its square ☰, ⋯ and history "
                        "buttons sit a step under the touch floor")
#: The padding either side of each mode's label in the compact mode bar. Upright
#: the bar holds ☰, Back, the three modes and ⋯ across 390 pt: at 12 pt a side
#: Back did not fit, and at 9 the bar was given 242 px of the 252 its labels
#: need, "Datasets" pressed against its edge; 6 leaves every label its room.
MODE_PAD_PT = 6
#: Half the finest step of the spacing scale: the sliver a bar leaves round a
#: button that is one step shorter than it, and the narrow edge of the tab strip.
HALF_STEP_PT = theme.Spacing.xs // 2
#: The ‹ › glyphs in phone layout's bar.
HISTORY_GLYPH_PT = 20
#: The side rail leaves this much of the page showing to its right when the
#: phone is upright — the strip a thumb taps to close it; sideways it is a
#: fixed width, since half a landscape screen of sections would be mostly air.
RAIL_GAP_PT = 56
LANDSCAPE_PANEL_PT = 360
#: The Controls panel sideways: as wide as the phone held upright, so whatever a
#: page's controls fit into upright they fit into here. At 360 pt the Image
#: Table's LUT rows held it 45 px wider than itself.
LANDSCAPE_SHEET_PT = phone_layout.PHONE_REFERENCE_WIDTH_PT
#: The Controls sheet's share of an upright screen: the plot above it stays in
#: view and redraws as its controls change.
SHEET_HEIGHT_SHARE = 0.6
#: Analyze's summary column, sideways: wide enough for the stage rail and the
#: run plate side by side, the plate's size fitted to the column's height by
#: ``analyze/phone_view.AnalyzePhoneView._fit_progress``. The log takes the
#: rest of the width.
LANDSCAPE_SUMMARY_PT = 440
#: A screen at least this wide, in phone points, is *wide*: the side rail is a
#: fixed ``LANDSCAPE_PANEL_PT`` panel rather than the whole width less
#: ``RAIL_GAP_PT``, and Forward sits in the bar beside Back. Any phone on its
#: side is wide (a 19.5:9 phone is 845 pt across), and so is an unfolded
#: foldable held either way (``phone_layout.FOLD_REFERENCE_WIDTH_PT``, 690 pt
#: upright); a phone held upright (360-440 pt) is not. Upright, the bar holds
#: ☰, Back, the three modes and ⋯ in 390 pt, so 600 leaves Forward its room.
WIDE_SCREEN_PT = 600
#: A screen less tall than this, in phone points, is *short*: the bar is the slim
#: ``LANDSCAPE_BAR_PT`` one, its ☰ and ⋯ ``LANDSCAPE_BAR_BUTTON_PT`` squares,
#: because height is what the plots lack. A phone on its side is 360-440 pt
#: tall; an unfolded foldable on its side is 690, which has the height for the
#: full bar and touch targets at the floor.
SHORT_SCREEN_PT = 500
#: The Controls sheet docked at the left of the page on an unfolded foldable
#: (``widgets/docked_panel.py``). The Duo's inner screen is 626 pt across upright,
#: which leaves the plot 326 pt — a phone's width less a margin — and 890
#: sideways, which leaves it 590. The sheet's label column is
#: ``phone_layout.SHEET_LABEL_PT``, so a control has about 170 pt beside it, and
#: a row wider than that stacks (``ui/phone_fit``). Never so wide that the page
#: beside it is narrower than the narrowest phone (``DOCKED_PAGE_MIN_PT``, the
#: 360 dp of the narrowest Android phones): every page is fitted to a phone's
#: width, and none to less. Upright on the Duo the column is 266 pt and the
#: page 360; at 236 pt (a page of 390) the column's two buttons a row — Fold
#: change and Display — needed 353 px of its 330 and scrolled sideways.
DOCKED_SHEET_PT = 300
DOCKED_PAGE_MIN_PT = 360
#: The narrowest screen, across, that offers **Pin**: room for the column at the sideways panel's own width beside the
#: page at its least. Narrower (an iPhone SE on its side, 667 pt) the column would be 307 pt, under the 390 the panel was
#: widened to because controls overflowed at 360, so the panel stays over the page (design review D6).
PIN_MIN_ACROSS_PT = LANDSCAPE_SHEET_PT + DOCKED_PAGE_MIN_PT
#: How often the side rail's status line follows the status bar while out,
#: and the Wells button its count while the Wells sheet is open.
_RAIL_STATUS_MS = 400
#: The least height a plot gets per row of axes in phone layout.
PLOT_ROW_PT = 220

#: How often, in ms, phone layout checks for widgets built since its last
#: sweep. A sweep that finds nothing new reads one mark per widget (about 6 ms
#: with 4,300 widgets); a forced one, which looks at every widget, about 25 ms.
_SWEEP_MS = 300

#: Dynamic property marking a widget the phone filter is installed on.
_P_WATCHED = "_awPhoneWatched"
#: Dynamic property marking a widget a sweep has already looked at.
_P_SEEN = "_awPhoneSeen"

#: The phone Share slot's label: worded in the bar (sideways), its glyph alone in
#: the upright strip, where the page button needs the room.
SHARE_TEXT = "Share ▾"
SHARE_GLYPH = "⇪"
#: The Controls slot's name: its word beside the gear sideways, its tooltip and accessible name upright, where it
#: is the gear alone.
CONTROLS_TEXT = "Controls"


def _rows_of(fig) -> int:
    """The most rows of axes *fig*'s grids lay out: what a phone's plot is made tall enough for."""
    rows = 1
    for ax in fig.axes:
        spec = ax.get_subplotspec()
        if spec is not None:
            rows = max(rows, spec.get_gridspec().nrows)
    return rows


class PhoneShell(QObject):
    """Owns phone layout's controls and drives the switch both ways."""

    def __init__(self, window: QWidget, handles: PhoneHandles, *,
                 settings: Callable[[], object] | None = None) -> None:
        super().__init__(window)
        self._win = window
        # Phone layout rearranges this window itself; it never takes the
        # phone form every other window of the app takes (ui/phone_window.py).
        window.setProperty(phone_window.MAIN_WINDOW_PROP, True)
        self._h = handles
        from ui.shell_controls import ShellControls

        self._chrome = handles.shell if handles.shell is not None else ShellControls()
        self._settings = settings
        self._filter = _PhoneEventFilter(self)
        self._desk_state: dict | None = None
        self._text_size = phone_layout.DEFAULT_TEXT_SIZE
        self._applying = False
        self._banner = None
        self._banner_dismissed_for: bool | None = None
        self._screen = None
        #: Widgets this layout hid that were showing, so leaving shows exactly
        #: those again (a band a page had hidden for its own reasons stays so).
        self._hid: list[QWidget] = []
        self._sheet = None
        self._sheet_band = None
        self._own_inspector = None
        self._wired_inspector = None
        self._landscape: bool | None = None
        #: Whether Forward is in the bar (a wide screen) rather than in ⋯.
        self._forward_in_bar = False
        #: On an unfolded foldable, whether the docked Controls column is
        #: wanted: ⚙ Controls hides and shows it, and it follows the page.
        self._dock_wanted = True
        #: On a phone held sideways, whether the inspector is pinned: a column docked right of the page rather than
        #: a panel over it (the inspector's Pin, ``is_pinned_dock``). Saved, so it holds from launch to launch.
        self._pinned = False
        self._build_controls()
        self._load_settings()
        self._listen_for_declarations()

    # ── declarations ──────────────────────────────────────────────────────
    def _listen_for_declarations(self) -> None:
        """Hear every widget that declares a form (``widgets.form_registry``).
        The listener holds the shell weakly and leaves the registry when the
        shell is gone, so a window torn down does not keep a listener alive."""
        ref = weakref.ref(self)

        def _listener(widget: QWidget, kind: str) -> None:
            shell = ref()
            if shell is None or not shiboken6.isValid(shell):
                form_registry.remove_listener(_listener)
                return
            shell._on_declared(widget, kind)

        # No ``destroyed`` connection: a Python callback run while Qt tears the
        # shell down inside a garbage collection crashed a test worker natively.
        # The listener leaves the registry the next time it is called instead.
        form_registry.add_listener(_listener)

    def _on_declared(self, widget: QWidget, _kind: str) -> None:
        """A widget declared its form — from inside its constructor, so it is
        not finished: only watch it. It is adapted on its first Show, as a
        widget built after the switch always was."""
        if not phone_layout.is_on():
            return
        if form_registry.adapts_on_register(widget):      # a finished widget that may never be shown: adapt it now
            self.adapt(widget, True)
        if widget.property(_P_WATCHED):
            return
        widget.setProperty(_P_SEEN, True)
        widget.installEventFilter(self._filter)
        widget.setProperty(_P_WATCHED, True)

    # ── settings ──────────────────────────────────────────────────────────
    def _store(self):
        return self._settings() if self._settings is not None else None

    def _load_settings(self) -> None:
        s = self._store()
        if s is None:
            return
        try:
            self._text_size = phone_layout.parse_text_size(
                s.value(phone_layout.KEY_TEXT_SIZE, phone_layout.DEFAULT_TEXT_SIZE))
            self._pinned = phone_layout.parse_bool(s.value(phone_layout.KEY_INSPECTOR_PINNED, False))
        except Exception:
            swallowed()

    def _save(self, key: str, value) -> None:
        s = self._store()
        if s is None:
            return
        try:
            s.setValue(key, value)
        except Exception:
            swallowed()

    def saved_preference(self) -> bool:
        s = self._store()
        if s is None:
            return False
        try:
            return phone_layout.parse_bool(s.value(phone_layout.KEY_ON, False))
        except Exception:
            swallowed()
            return False

    # ── sizes ─────────────────────────────────────────────────────────────
    def unit(self) -> float:
        """Logical px per phone point on this window's screen."""
        screen = self._win.screen() or QGuiApplication.primaryScreen()
        g = screen.geometry() if screen is not None else QRect(0, 0, 1640, 980)
        return phone_layout.phone_unit(g.width(), g.height())

    def pt(self, points: float) -> int:
        return phone_layout.touch_px(self.unit(), points)

    def is_landscape(self) -> bool:
        a = self._avail()
        return a.width() > a.height()

    def screen_points(self) -> tuple[float, float]:
        """The screen's available width and height, in phone points."""
        a, u = self._avail(), self.unit()
        return a.width() / u, a.height() / u

    def is_wide(self) -> bool:
        """At least ``WIDE_SCREEN_PT`` across: a phone on its side, or an
        unfolded foldable either way."""
        return self.screen_points()[0] >= WIDE_SCREEN_PT

    def is_docked(self) -> bool:
        """The Controls sheet is a column docked beside the page (``widgets/docked_panel``) rather than an overlay,
        and stays open from page to page: on a foldable's inner screen, opened (left of the page), and on a phone held
        sideways with the inspector pinned (right of it, :meth:`is_pinned_dock`)."""
        return self._unfolded_dock() or self.is_pinned_dock()

    def _unfolded_dock(self) -> bool:
        a = self._avail()
        return (phone_layout.is_on() and self._h.centre_split is not None
                and phone_layout.is_unfolded(a.width(), a.height()))

    def pin_offered(self) -> bool:
        """Whether the inspector offers **Pin**: phone layout on a phone held sideways — the shape whose Controls
        sheet is a panel over the right of the page, and has the width for a column beside it — with a page to dock
        beside. Upright the sheet rises from the foot over half the plot, and an unfolded foldable docks already. A
        phone too narrow for the column at the panel's own width beside the page (``PIN_MIN_ACROSS_PT``) offers none."""
        return (phone_layout.is_on() and self._h.centre_split is not None and self.is_landscape()
                and not self._unfolded_dock() and self.screen_points()[0] >= PIN_MIN_ACROSS_PT)

    def is_pinned_dock(self) -> bool:
        """Pinned, on a screen that offers Pin: the inspector is a column docked right of the page."""
        return self._pinned and self.pin_offered()

    def is_pinned(self) -> bool:
        return self._pinned

    def set_pinned(self, pinned: bool) -> None:
        """**Pin**: dock the inspector right of the page, or put it back over the page, keeping whatever it shows —
        the sheet is moved, never closed, because closing gives every page it holds back to its owner. Saved."""
        pinned = bool(pinned)
        insp = self._wired_inspector
        if pinned != self._pinned:
            self._pinned = pinned
            self._save(phone_layout.KEY_INSPECTOR_PINNED, pinned)
            self._dock_wanted = True
            sheet = self._sheet
            if sheet is not None and sheet.isOpen() and self.pin_offered():
                self._move_sheet()
        if insp is not None:
            insp.setPinned(self._pinned)

    def _move_sheet(self) -> None:
        """Build the sheet for the present shape and move the inspector into it, the open one's content staying
        lent: its ``closed`` (which gives everything back) is cut before it goes."""
        old = self._sheet
        try:
            old.closed.disconnect()
        except (RuntimeError, TypeError):
            swallowed()  # nothing connected
        sheet = self._ensure_sheet()
        if sheet is old:
            return
        insp = self._inspector()
        phone_inspector.mount(sheet._aw_mount, insp)
        sheet.open()
        fit = getattr(sheet, "_aw_fit", None)
        if fit is not None:
            fit.refit_now()
        self._offer_pin()
        self._chrome.note(controls_open=True)

    def _offer_pin(self) -> None:
        insp = self._wired_inspector
        if insp is not None:
            insp.setPinOffered(self.pin_offered())
            insp.setPinned(self._pinned)

    def _dock_side(self) -> str:
        return "right" if self.is_pinned_dock() else "left"

    def _docked_width(self) -> int:
        """The docked Controls column's width: ``DOCKED_SHEET_PT`` on a foldable, ``LANDSCAPE_SHEET_PT`` pinned on a
        phone — as wide as its panel over the page was — less what the page beside it needs to keep
        ``DOCKED_PAGE_MIN_PT``."""
        across = self.screen_points()[0]
        wanted = LANDSCAPE_SHEET_PT if self.is_pinned_dock() else DOCKED_SHEET_PT
        split = self._h.centre_split
        # The splitter's handle sits between the column and the page, and
        # comes out of the column: the page keeps all of its minimum.
        handle = split.handleWidth() if split is not None else 0
        return max(1, self.pt(max(0.0, min(wanted, across - DOCKED_PAGE_MIN_PT))) - handle)

    def is_short(self) -> bool:
        """Held sideways and less than ``SHORT_SCREEN_PT`` tall: a phone on its
        side, not an unfolded foldable on its side."""
        return self.is_landscape() and self.screen_points()[1] < SHORT_SCREEN_PT

    def text_size(self) -> str:
        """The stored choice: ``"S"``, ``"M"`` or ``"L"``."""
        return self._text_size

    def text_scale(self) -> float:
        """The factor the type tokens take on this screen at the chosen size."""
        return phone_layout.type_scale(self.unit(), self._text_size,
                                       theme.desk_body_size())

    def plot_factor(self) -> float:
        """How much plots raise their DPI in phone layout: enough that a
        matplotlib point is a phone point (``phone_layout.plot_dpi_factor``)."""
        return phone_layout.plot_dpi_factor(self.unit()) if phone_layout.is_on() else 1.0

    def set_text_size(self, size: str) -> None:
        self._text_size = phone_layout.parse_text_size(size)
        self._save(phone_layout.KEY_TEXT_SIZE, self._text_size)
        if phone_layout.is_on():
            self._restyle_in_place()
            scale_canvases(self.plot_factor())
            self._apply_sizes()
            self.refresh()

    def _restyle_in_place(self) -> None:
        """Restyle while phone layout stays on (a text-size change, the phone
        turning). Like the switch itself, the widgets with a phone *form* give
        it up for the restyle and take it back after, so the rescale pass only
        ever sees desk-shaped widgets: a touch-mode Stepper's width is its
        own, and a pass that scaled it lost the caller's pin — a band's
        stepper came back to the desk 227 px wide instead of 96."""
        self._adapt_all(False)
        try:
            self._restyle(self.text_scale(), self.unit())
        finally:
            self._adapt_all(True)
            self._refit_windows()

    # ── controls ──────────────────────────────────────────────────────────
    def _build_controls(self) -> None:
        from widgets.icon_button import IconButton

        # Desktop: one of the small icon buttons at the band's right end, just
        # before help, in every mode (allwell mounts it). The right end is in
        # reach on a narrow screen because the window always fits its screen
        # (fit_window), and a phone-shaped screen also gets the banner, whose
        # Switch says in words what this glyph does.
        # Keeps IconButton's own object name: the shared icon-button style is
        # keyed on it, and a name of its own drew it as a filled tile among the
        # flat icons beside it.
        self.desk_button = IconButton("smartphone")
        self.desk_button.setToolTip(
            "Phone layout: touch-sized controls, larger text and "
            "plots, for using All-Well from a phone over remote desktop.")
        self.desk_button.clicked.connect(lambda: self.set_on(True))

        # ☰ slides the pane's whole left panel — Review's sections and well
        # plate, the Analyze form — out over the page from the left; ✕ while
        # it is out.
        self.menu_button = buttons.tool_button()
        self.menu_button.setObjectName("PhoneMenuButton")
        self.menu_button.setText("☰")
        self.menu_button.setCheckable(True)

        # Back beside ☰ — and Forward with it sideways; upright the bar has no
        # room for both at a touch size, and Forward is in ⋯ (``_fill_menu``).
        history = self._h.history
        self.back_button = history.make_button("back") if history is not None else None
        self.forward_button = history.make_button("forward") if history is not None else None

        self.page_button = buttons.tool_button()
        self.page_button.setObjectName("PhonePageButton")
        self.page_button.setPopupMode(QToolButton.InstantPopup)
        self._page_menu = QMenu(self.page_button)
        self._page_menu.aboutToShow.connect(self._fill_page_menu)
        self.page_button.setMenu(self._page_menu)

        # The page's own controls (channel, property, fold change, display,
        # threshold, …) live in a sheet behind this, so the plot gets the screen.
        self.controls_button = buttons.tool_button()
        self.controls_button.setObjectName("PhoneControlsButton")
        touch_glyph.mark(self.controls_button)
        # The drawn gear beside the word (ARCHITECTURE.md §8, *Seven rules*, rule 7: icons from the drawn set), not the "⚙" character.
        from widgets import icons as _icons
        self.controls_button.setText(CONTROLS_TEXT)
        self.controls_button.setIcon(_icons.make_icon("sliders", 16, dpr=self.controls_button.devicePixelRatioF() or 1.0))
        self.controls_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        # It keeps its name while its sheet is open, and shows that it is by
        # being checked: closing is the sheet's own Close, and this again.
        self.controls_button.setCheckable(True)

        # The well picker, one tap from the page: the page's plate and its
        # All / None slide up in a sheet of their own, with the plot left in
        # view above them, so a well tapped is a bar drawn where the eye is.
        self.wells_button = buttons.tool_button()
        self.wells_button.setObjectName("PhoneWellsButton")
        self.wells_button.setText("Wells")
        self.wells_button.setCheckable(True)

        # Share, the fourth permanent slot: it opens the menu of commands the
        # page's own Share button holds (save the figure, copy it, save its
        # data). The button has no menu of its own — the menu is the page's —
        # so the one arrow is the caret in its label (CLAUDE.md §7.12).
        self.share_button = buttons.tool_button()
        self.share_button.setObjectName("PhoneShareButton")
        touch_glyph.mark(self.share_button)
        self.share_button.setText(SHARE_TEXT)
        self.share_button.setAccessibleName("Share")
        # ☰, Wells and Controls are the shell's valued toggles and Share one of its commands: adopted into the shell
        # binder (``ui/shell_controls.py``), which writes a press through the actions below and shows the state the
        # strip reports with ``_note_state`` — no button is checked by hand.
        chrome = self._chrome
        chrome.on("navigator", self._want_navigator)
        chrome.on("wells", self._want_wells)
        chrome.on("controls", self._want_controls)
        chrome.on("share", self.open_share)
        for key, button in (("navigator", self.menu_button), ("wells", self.wells_button),
                            ("controls", self.controls_button), ("share", self.share_button)):
            chrome.adopt(key, button)

        #: A page's status row lent to the strip (``_lend_strip_row``), and where it came from: its page, the
        #: page's layout, its index there.
        self._strip_row: QWidget | None = None
        self._strip_row_home: tuple = (None, None, -1)

        # The bar has room for ☰, the three modes and ⋯ and no more, so the
        # page menu, Wells, Controls and Share take a strip of their own at the
        # *foot* of the window — the part of a phone a thumb reaches without
        # shifting its grip, and the edge the two sheets rise from — upright
        # and sideways alike (``_place_page_controls``).
        from PySide6.QtWidgets import QHBoxLayout
        self._strip = QWidget()
        self._strip.setObjectName("PhoneStrip")
        self._strip.setAttribute(Qt.WA_StyledBackground, True)
        # No stretch item: a spacer is an item of the layout, so it cost the strip a touch gap of its own on each
        # side, and upright "Response Curves ▾" was 14 px short of its name. The page button takes the room left over
        # instead (``_place_page_controls``).
        QHBoxLayout(self._strip)

        # ⋯: text size, reload, help, the app log, and the way back to the
        # desk — one flat menu, no submenus.
        self.options_button = buttons.tool_button()
        self.options_button.setObjectName("PhoneOptionsButton")
        buttons.set_icon(self.options_button, "more-horizontal")
        self.options_button.setToolTip("More")
        self.options_button.setPopupMode(QToolButton.InstantPopup)
        self._menu = QMenu(self.options_button)
        self._menu.aboutToShow.connect(self._fill_menu)
        self.options_button.setMenu(self._menu)
        from widgets.notice_badge import NoticeBadge
        self._options_badge = NoticeBadge(self.options_button)

        band = self._h.band
        layout = band.layout() if band is not None else None
        if layout is not None:
            at = self._h.band_insert_at
            layout.insertWidget(at, self.menu_button)
            for i, b in enumerate(self._history_buttons()):
                layout.insertWidget(at + 1 + i, b)
            layout.addWidget(self.options_button)
            host = band.parentWidget()
            host_lay = host.layout() if host is not None else None
            if host_lay is not None:
                host_lay.addWidget(self._strip)
        self._place_page_controls(landscape=False)
        changed = getattr(self._h.log_badge, "changed", None)
        if changed is not None:
            changed.connect(self._sync_log_badge)
        # The status line ("4 well(s) | 72 nuclei") at the top of the side
        # rail: the status bar is gone on a phone, and the rail is where the
        # wells it counts are picked — so it follows them while the rail is out.
        self._rail_status = QLabel()
        self._rail_status.setObjectName("PhoneRailStatus")
        self._rail_status.hide()
        # A page's controls can appear after the page change that refresh()
        # follows: a lazily built tab (Image Browser) builds its body only once
        # it is shown, so at the notebook's currentChanged it has no controls
        # yet and ⚙ Controls stayed hidden. adapt() sees the controls arrive and
        # asks for one more refresh, coalesced to the next turn of the loop.
        self._refresh_soon = QTimer(self)
        self._refresh_soon.setSingleShot(True)
        self._refresh_soon.setInterval(0)
        self._refresh_soon.timeout.connect(self._refresh_when_settled)
        # Widgets built while phone layout is on are found by a sweep rather
        # than an application-wide event filter (see _PhoneEventFilter): every
        # _SWEEP_MS it looks for widgets no sweep has seen and adapts and
        # watches them; a window gaining focus (a dialog opening) and a page
        # change (page_changed) sweep at once.
        self._sweep_timer = QTimer(self)
        self._sweep_timer.setInterval(_SWEEP_MS)
        self._sweep_timer.timeout.connect(lambda: self._sweep(force=False))
        self._focus_hooked = False
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(_RAIL_STATUS_MS)
        self._status_timer.timeout.connect(self._sync_rail_status)
        self._wells_timer = QTimer(self)
        self._wells_timer.setInterval(_RAIL_STATUS_MS)
        self._wells_timer.timeout.connect(self._sync_wells_label)
        self._wells_sheet = None
        #: What the open Wells sheet borrowed: (widget, its parent, its index
        #: in the parent's layout), so each goes back exactly where it was.
        self._wells_lent: list[tuple] = []
        drawer = self._h.rail_drawer
        holder = drawer.contentWidget() if drawer is not None else None
        if holder is not None and holder.layout() is not None:
            holder.layout().insertWidget(0, self._rail_status)
            drawer.opened.connect(self._on_rail_opened)
            drawer.closed.connect(self._status_timer.stop)
        for w in self._phone_only():
            w.hide()
        changed = getattr(self._h.pages, "currentChanged", None)
        if changed is not None:
            changed.connect(lambda *_a: self.page_changed())

    def _on_rail_opened(self) -> None:
        self._sync_rail_status()
        self._status_timer.start()

    def _sync_rail_status(self) -> None:
        fn = self._h.status_text
        text = fn() if fn is not None else ""
        show = phone_layout.is_on() and self._h.mode() == "review" and bool(text)
        self._rail_status.setText(text)
        self._rail_status.setVisible(show)

    def _history_buttons(self) -> list[QWidget]:
        return [b for b in (self.back_button, self.forward_button) if b is not None]

    def _phone_only(self) -> list[QWidget]:
        return [self.menu_button, *self._history_buttons(), self.page_button,
                self.wells_button, self.controls_button, self.share_button,
                self.options_button, self._strip]

    def _place_page_controls(self, *, landscape: bool) -> None:
        """The page menu, Wells, Controls and Share: in the strip at the
        window's foot, upright and sideways. Sideways they had joined the bar,
        which then squeezed Review / Analyze / Datasets below their labels'
        width, and left a page's status row alone on a line of its own at the
        foot; in the strip, that row follows them (``_lend_strip_row``)."""
        strip_lay = self._strip.layout()
        strip_lay.insertWidget(0, self.page_button, 1)
        for i, b in enumerate((self.wells_button, self.controls_button, self.share_button)):
            strip_lay.insertWidget(1 + i, b)
        # Upright the strip holds four slots on a screen ~430 px wide, and a page
        # named "Response Curves" needs ~150 px of it: measured, a worded Share
        # squeezed the page button to ~105 px. Upright, Share is its glyph alone
        # (its name in the tooltip and accessible name); sideways, where the strip is long,
        # it is worded.
        self.share_button.setText(SHARE_TEXT if landscape else SHARE_GLYPH)
        # Controls likewise: its drawn gear alone upright, where the page button needs the room — measured, the
        # gear and the word left "Response Curves ▾" 130 px of the 147 it needs — and the gear and the word
        # sideways. Its name is its tooltip and accessible name either way.
        self.controls_button.setText(CONTROLS_TEXT if landscape else "")
        self.controls_button.setToolButtonStyle(
            Qt.ToolButtonTextBesideIcon if landscape else Qt.ToolButtonIconOnly)
        self.controls_button.setAccessibleName(CONTROLS_TEXT)

    def strip_buttons(self) -> list[QWidget]:
        """The four permanent slots, in order: page, Wells, Controls, Share."""
        return [self.page_button, self.wells_button, self.controls_button, self.share_button]

    def _current_share(self) -> QToolButton | None:
        """The Share button of the page on screen — the one in its band (or in
        the block of controls it declared) that its builder gave the
        ``share`` role — or ``None`` on a page with nothing to share."""
        band = self._current_band()
        if band is None:
            return None
        # While the Controls sheet is open the band's items are in its form, which has a page of its own.
        form = band.form() if hasattr(band, "form") else None
        found = band.findChildren(QToolButton) + (form.host.findChildren(QToolButton) if form is not None else [])
        for b in found:
            if (b.property("bandRole") == "share" and not b.isHidden() and b.isEnabled()
                    and not b.property("bandPlaceholder") and b.menu() is not None):
                return b
        return None

    def open_share(self) -> None:
        """Pop the page's Share menu up from the strip's Share button. One
        surface: the sheets close first."""
        share = self._current_share()
        if share is None:
            return
        self.close_sheets(now=True)
        menu = share.menu()
        at = self.share_button.mapToGlobal(self.share_button.rect().topRight())
        size = menu.sizeHint()
        from PySide6.QtCore import QPoint
        menu.popup(QPoint(at.x() - size.width(), at.y() - size.height()))

    def _sync_log_badge(self) -> None:
        """Mirror the log button's "!" onto ⋯, where the App log item is: the
        button lives in the status bar, which phone layout hides. Driven by
        the badge's ``changed`` signal — its Show and Hide events never
        arrive while the status bar is hidden, which is the whole time."""
        badge = self._h.log_badge
        tone = badge.tone() if (phone_layout.is_on() and badge is not None) else None
        if tone:
            self._options_badge.notify(tone)
        else:
            self._options_badge.clear()

    # ── the switch ────────────────────────────────────────────────────────
    def is_on(self) -> bool:
        return phone_layout.is_on()

    def set_on(self, on: bool, *, restyle: bool = True) -> None:
        """Enter or leave phone layout. *restyle* False skips the restyle
        (startup has already built everything at the right size)."""
        on = bool(on)
        if on == phone_layout.is_on() or self._applying:
            return
        self._save(phone_layout.KEY_ON, on)
        self._hide_banner()
        if not on:
            self.close_sheets(now=True)
        if on:
            self._remember_desk_window()
        phone_layout.set_on(on)
        self._apply_chrome(on)
        if on:
            self._h.set_navigator(False)
        else:
            self._restore_navigator()
        # Steppers take their phone form *after* the restyle has
        # scaled their desk sizes, and give it up *before* the restyle scales
        # them back — so the rescale pass only ever sees desk-shaped widgets.
        unfitted = []
        if not on:
            unfitted = self._unfit_windows()
            self._adapt_all(False)
            # Before the restyle, which records the minimums code set: these are phone layout's, not the code's.
            self._hold_slots_whole(release=True)
        if restyle:
            self._restyle(self.text_scale() if on else 1.0, self.unit() if on else None)
        elif on:
            theme.set_touch_unit(self.unit())
            # Launched in phone layout: the window is built but not yet shown,
            # so not yet polished, and the minimum heights its code set are
            # still readable — the touch floors take them at the first show.
            remember_code_minimums()
        if on:
            self._adapt_all(True)
        self._apply_sizes()
        # After the restyle: the mode bar takes its natural width, which is
        # only known once its labels are at their new size.
        self._h.relayout()
        scale_canvases(self.plot_factor())
        self._set_watching(on)
        self._apply_window(on)
        if not on:
            self._refit_to_content(unfitted)            # at the desk's sizes, now the restyle is done
        self._sync_log_badge()
        self.refresh()

    def _hide(self, w: QWidget | None) -> None:
        if w is not None and not w.isHidden():
            w.hide()
            self._hid.append(w)

    def _apply_chrome(self, on: bool) -> None:
        if on:
            self._hide(self._h.header)
            # The way back is ⋯ › Desktop layout; this one only goes in.
            self._hide(self.desk_button)
            for w in self._h.desk_only:
                self._hide(w)
            self._hide(self._h.page_tabs_host)
        else:
            for w in self._hid:
                try:
                    w.show()
                except RuntimeError:
                    swallowed()  # gone with a page torn down meanwhile
            self._hid = []
        bar = self._h.mode_bar
        if bar is not None and hasattr(bar, "setCompact"):
            bar.setCompact(on, pad=self.pt(MODE_PAD_PT))
        self._options_badge.setInset(self.pt(HALF_STEP_PT) if on else 0)
        for w in self._phone_only():
            w.setVisible(on)
        for d in self._h.dashboards():
            d.setStacked(on)
        nav = self._h.rail_nav
        if nav is not None:
            for key in self._h.phone_hidden_sections:
                row = getattr(nav, "_rows", {}).get(key)
                if row is not None:
                    if on:
                        self._hide(row)
            nav.setColumns(2 if on else 1)

    # ── adapting individual widgets ───────────────────────────────────────
    def _band_managed(self, band: QWidget) -> bool:
        """Whether *band* sits inside one of the roots whose pages' controls
        phone layout lends (``PhoneHandles.band_roots``) — *band* itself
        included, so a lent band's home page can be asked about too."""
        roots = [r for r in self._h.band_roots() if r is not None]
        if any(band is r for r in roots):
            return True
        p = band.parentWidget()
        while p is not None:
            if any(p is r for r in roots):
                return True
            p = p.parentWidget()
        return False

    def adapt(self, w: QWidget, on: bool | None = None) -> None:
        """Give one widget its phone (or desk) form — on entering and leaving
        phone layout for those that exist, and on Show for those built later.
        *on* defaults to whether phone layout is on; a restyle made inside
        phone layout passes False to take the form off for its duration."""
        on = phone_layout.is_on() if on is None else bool(on)
        kind = _adapt_kind(w)
        if kind is not None:
            getattr(self, self._ADAPTERS[kind])(w, on)

    #: ``adapt``'s dispatch: one method per kind in :data:`ADAPTED_KINDS`.
    _ADAPTERS = {"controls": "_adapt_controls", "toolbar": "_adapt_toolbar",
                 "stepper": "_adapt_stepper",
                 "canvas": "_adapt_canvas", "hint": "_adapt_hint",
                 "strip": "_adapt_strip", form_registry.CUSTOM: "_adapt_custom"}

    @staticmethod
    def _adapt_hint(w: QWidget, on: bool) -> None:
        """An ⓘ answers a tap with its text, since nothing hovers on a phone.
        The tap itself is read by :class:`_PhoneEventFilter`, which this kind
        gets installed on; there is nothing to set on the widget."""

    def _adapt_canvas(self, w: QWidget, on: bool) -> None:
        """A plot is drawn at the phone's DPI and tall enough for its rows of
        axes. Leaving phone layout is `scale_canvases` and `_size_canvases`."""
        if on:
            scale_canvas(w, self.plot_factor())
            self.size_canvas(w, True)
            self._follow_rows(w)

    @staticmethod
    def _adapt_custom(w: QWidget, on: bool) -> None:
        """A widget whose view registered a form of its own
        (``form_registry.register``) is handed the mode."""
        apply = form_registry.custom_apply(w)
        if apply is not None:
            apply(on)

    def _adapt_strip(self, w: QWidget, on: bool) -> None:
        """A page's status row joins the bottom strip while its page is on screen (:meth:`_lend_strip_row`, run by
        :meth:`refresh`); leaving phone layout gives it back to its page."""
        if on:
            self._refresh_soon.start()
        elif w is self._strip_row:
            self._give_strip_row_back()

    def _lend_strip_row(self, review: bool) -> None:
        """Put the strip row of the page on screen (``form_registry`` kind ``strip``) at the end of the bottom strip,
        after the slots, and give back one whose page has gone. *review* is whether the mode on screen lends one:
        Review (a page's status row) or Analyze (its run controls). On its own line under the figure the Nanowells
        status row had left Details alone above the strip, the rest of the line empty; Analyze's run bar was a second
        bar above the strip, holding two buttons at its right end. In the strip
        each takes the room the slots leave, and a status row's buttons that do not fit are in its own ⋯
        (``widgets.overflow_row``, *may_empty*)."""
        lent = self._strip_row
        if lent is not None:
            try:
                home = self._strip_row_home[0]
                if review and phone_layout.is_on() and home.isVisible():
                    return                                     # its page is still the one on screen
            except RuntimeError:
                swallowed()  # its page is gone
            self._give_strip_row_back()
        if not (review and phone_layout.is_on()):
            return
        for w in form_registry.declared("strip"):
            home = w.parentWidget()
            if home is None or not home.isVisible():
                continue
            lay = home.layout()
            at = lay.indexOf(w) if lay is not None else -1
            if at < 0:
                continue
            self._strip_row, self._strip_row_home = w, (home, lay, at)
            self._strip.layout().addWidget(w, 0)
            # Its buttons as tall as the strip's slots, so the line reads as one row of slots.
            for b in w.findChildren(QAbstractButton):
                b.setFixedHeight(self.pt(phone_layout.TOUCH_MIN_PT))
            return

    def _hold_slots_whole(self, *, release: bool = False) -> None:
        """Hold Wells, Controls and Share at their content's width. The touch style sheet's floor is an explicit
        minimum (``widgets.touch_glyph``), under Controls' gear and Share's ⇪ with their padding, and a box layout short
        of room takes width equally from every item that can give some: a status row lent to the strip
        (``_lend_strip_row``), which can give up all but its ⋯, still took 3 px each from the two slots before its own.
        Set after each polish, since a style sheet's minimum replaces one set in code, and after Wells' count is
        rewritten; *release* gives the three their own minimums back as phone layout ends."""
        for b in (self.wells_button, self.controls_button, self.share_button):
            b.setMinimumWidth(0)
            if not release:
                b.setMinimumWidth(b.sizeHint().width())

    def _give_strip_row_back(self) -> None:
        """Put the lent status row back where its page built it."""
        w, (_home, lay, at) = self._strip_row, self._strip_row_home
        self._strip_row, self._strip_row_home = None, (None, None, -1)
        try:
            # Only from the strip: its page may already have taken it elsewhere. Leaving phone layout, Analyze's phone
            # view puts its run row back in the desk form before the shell gets here, and giving it "back" to the
            # pane's foot would have taken it out of the form again.
            if w is not None and lay is not None and w.parentWidget() is self._strip:
                self._strip.layout().removeWidget(w)
                for b in w.findChildren(QAbstractButton):
                    b.setMinimumHeight(0)
                    b.setMaximumHeight(16_777_215)                  # Qt's QWIDGETSIZE_MAX: its own height again
                lay.insertWidget(at, w)
        except RuntimeError:
            swallowed()  # the page, or the row, is gone

    def _adapt_controls(self, w: QWidget, on: bool) -> None:
        """A page's controls go to the Controls sheet: hidden in the page."""
        if on and w is not self._sheet_band and self._band_managed(w):
            self._hide(w)
            self._refresh_soon.start()

    def _adapt_toolbar(self, w: QWidget, on: bool) -> None:
        """Its pan and zoom are modes a mouse drag over VNC fights with; the
        plot is for reading on a phone, and Reset is in Controls."""
        if on:
            self._hide(w)

    @staticmethod
    def _adapt_stepper(w: QWidget, on: bool) -> None:
        """A stepper takes its touch form (− / + beside the field)."""
        if hasattr(w, "setTouchMode") and w.isTouchMode() != on:
            w.setTouchMode(on)

    def _set_watching(self, on: bool) -> None:
        """Start or stop finding and watching the widgets phone layout adapts."""
        app = QApplication.instance()
        if on:
            self._sweep(force=True)
            self._sweep_timer.start()
            if app is not None and not self._focus_hooked:
                app.focusWindowChanged.connect(self._on_focus_window)
                self._focus_hooked = True
            return
        self._sweep_timer.stop()
        if app is not None and self._focus_hooked:
            app.focusWindowChanged.disconnect(self._on_focus_window)
            self._focus_hooked = False
        for w in all_live_widgets():
            try:
                if w.property(_P_WATCHED):
                    w.removeEventFilter(self._filter)
                    w.setProperty(_P_WATCHED, None)
                if w.property(_P_SEEN):
                    w.setProperty(_P_SEEN, None)
            except RuntimeError:
                swallowed()  # deleted while the list was walked

    def page_changed(self) -> None:
        """The page on screen changed: watch and adapt what it built at once,
        rather than at the next tick of the sweep — a page built lazily showed
        its desk control band, toolbar and plot for up to 300 ms — and once
        more on the next turn of the loop, for a page that builds its body
        only once it is shown. Then sync the band to the new page."""
        if not phone_layout.is_on():
            return
        self._sweep(force=False)
        self._refresh_soon.start()
        self.refresh()

    def _on_focus_window(self, *_a) -> None:
        if phone_layout.is_on():
            self._sweep(force=True)

    def _sweep(self, *, force: bool) -> None:
        """Watch and adapt what phone layout cares about that is not watched yet.

        Three things are looked at, none of them by walking every widget in
        Python. The **top-level windows** (a dialog, a pop-out, a menu, a combo
        box's popup — Qt builds some of these and no All-Well code runs when it
        does, which is why they cannot declare themselves); the **scroll areas**
        under each, found by one C++ ``findChildren`` (every scroll area scrolls
        by a drag, and 64 places build one, so declaring them would be a
        forgotten-site waiting to happen); and the **declared** widgets the
        listener has not watched, which are the ones built while phone layout was
        off.

        Only what no sweep has looked at before is acted on, unless *force*: a
        re-shown widget is already watched. New is a mark on the widget itself
        (``_awPhoneSeen``), not a count and not an address — a canvas deleted and
        another built between two ticks leaves the count unchanged, and the
        allocator hands the new widget the old one's address as often as not."""
        if not phone_layout.is_on():
            return
        from PySide6.QtWidgets import QAbstractScrollArea
        candidates: list[QWidget] = []
        for top in QApplication.topLevelWidgets():
            # A dialog the operating system draws is left wholly alone — no
            # mark, no filter, no clamp: there is no Qt window of it to fit
            # (``phone_window.is_native_dialog``). The crash on choosing a
            # folder was the page's scroll area grabbed twice
            # (``set_drag_scroll``), not this dialog.
            if phone_window.is_native_dialog(top):
                continue
            candidates.append(top)
            candidates.extend(top.findChildren(QAbstractScrollArea))
        candidates.extend(form_registry.declared())
        for w in dict.fromkeys(candidates):
            try:
                if not force and w.property(_P_SEEN):
                    continue
                w.setProperty(_P_SEEN, True)
                # Every scroll area built after the switch — a page built
                # lazily, a dialog, a popover, a combo box's list — scrolls by
                # a drag like the ones that were there at the switch.
                if isinstance(w, QAbstractScrollArea) and drag_scroll_eligible(w):
                    set_drag_scroll(w.viewport(), True)
                if w.property(_P_WATCHED) or not _phone_relevant(w):
                    continue
                w.installEventFilter(self._filter)
                w.setProperty(_P_WATCHED, True)
                if not w.isVisible():
                    continue        # its Show will reach the filter
                if phone_window.kind(w) is not None:
                    self.fit_popup_window(w)
                else:
                    self.adapt(w)
            except RuntimeError:
                swallowed()  # deleted while the list was walked

    def _adapt_all(self, on: bool) -> None:
        for w in form_registry.declared():
            try:
                self.adapt(w, on)
            except RuntimeError:
                swallowed()  # deleted while the list was walked
        self._grab_scrolling(on)

    def _grab_scrolling(self, on: bool) -> None:
        """Let a drag scroll everything that scrolls, the way a thumb expects.

        Over VNC a touch-drag arrives as a left-button mouse drag, which a Qt
        scroll area ignores. So every scroll area in the process that
        :func:`drag_scroll_eligible` allows takes Qt's drag-to-scroll on the
        switch — the side rail, the sheets, the pages, the logs, the
        Properties panel, a dialog's lists — and the sweep gives it to every
        one built later (``_sweep``). Leaving phone layout gives back every
        one, whoever grabbed it. A press on a control inside still reaches the
        control, and a drag that starts on a plate, a slider, a plot off the
        plot pages or a smaller area that scrolls itself is left to it
        (``_DragOwnerGuard``).
        """
        grab_every_scroll_area(on)
        if not on:
            self._fit_pages()

    def _fit_pages(self) -> None:
        """Watch every form page under ``fit_roots`` and fit the ones showing
        (``_FitOnShow``). Run on every ``refresh`` and on leaving phone layout,
        where each watcher gives its page back its desk form."""
        from PySide6.QtWidgets import QScrollArea
        for root in self._h.fit_roots():
            if root is None:
                continue
            for area in root.findChildren(QScrollArea):
                try:
                    watcher = area.findChild(_FitOnShow, options=Qt.FindDirectChildrenOnly)
                    if watcher is None:
                        if not phone_layout.is_on():
                            continue
                        watcher = _FitOnShow(area, on_show=self._refresh_tool_label)
                        area.installEventFilter(watcher)
                    watcher.refit()
                except RuntimeError:
                    swallowed()  # deleted while the list was walked

    def _restore_navigator(self) -> None:
        state = self._desk_state or {}
        self._h.set_navigator(state.get("navigator_open", True))

    # ── restyle ───────────────────────────────────────────────────────────
    def _restyle(self, factor: float, unit: float | None) -> None:
        """Re-apply the stylesheet at *factor* type scale and touch *unit*."""
        if abs(factor - theme.ui_scale()) < 1e-6 and unit == theme.touch_unit():
            return
        app = QApplication.instance()
        overlay = _BusyOverlay(self._win, "Resizing for your screen…\n"
                                          "This takes a few seconds.")
        overlay.show()
        overlay.raise_()
        overlay.repaint()
        self._applying = True
        try:
            # A switch, for anything waiting on one to finish: the rescale
            # pass below lets Qt deliver pending events, and timers with them.
            with phone_layout.switching():
                prev = theme.ui_scale()
                fonts = explicit_fonts()
                remember_code_minimums()
                theme.apply_ui_scale(factor)
                theme.set_touch_unit(unit)
                if app is not None:
                    app.setStyleSheet(theme.qss())
                rescale_widgets(prev, factor, [w for w in all_live_widgets()
                                               if w is not overlay and w.parentWidget() is not overlay], fonts)
                # Once the pass is done, so it saw every widget as the new
                # stylesheet left it.
                restore_code_minimums()
        finally:
            self._applying = False
            QTimer.singleShot(_OVERLAY_LINGER_MS, overlay.deleteLater)

    def _apply_sizes(self) -> None:
        """Pin the touch-sized parts of phone layout, and the desk's back."""
        band = self._h.band
        on = phone_layout.is_on()
        land = self.is_landscape()
        short, wide = self.is_short(), self.is_wide()
        self._landscape = land if on else None
        self._forward_in_bar = on and wide
        self._place_page_controls(landscape=on and land)
        if on:
            strip_lay = self._strip.layout()
            # A narrow edge, not a touch gap: upright, four slots share ~430 px, and 8 pt each side left
            # "Response Curves ▾" elided to "Respo…ves".
            strip_lay.setContentsMargins(self.pt(HALF_STEP_PT), self.pt(theme.Spacing.xs),
                                         self.pt(HALF_STEP_PT), self.pt(theme.Spacing.xs))
            # Each slot is at least the touch floor in both directions (theme._touch_qss), so the gap between them
            # does no touch work: the finest step, which leaves a long page name its room beside Wells, Controls
            # and Share ("Dimension reduction ▾" was squeezed 15 px at the touch gap).
            strip_lay.setSpacing(self.pt(theme.Spacing.xs))
            self._strip.setFixedHeight(self.pt(phone_layout.TOP_BAR_PT))
            for b in self.strip_buttons():
                b.setFixedHeight(self.pt(phone_layout.TOUCH_MIN_PT))
        self._size_canvases(on)
        if band is not None and band.layout() is not None:
            if on:
                bar = self.pt(LANDSCAPE_BAR_PT if short else phone_layout.TOP_BAR_PT)
                side = self.pt(LANDSCAPE_BAR_BUTTON_PT if short else phone_layout.TOUCH_ROW_PT)
                for b in (self.menu_button, self.options_button):
                    b.setFixedSize(side, side)
                # Back at the touch floor upright, beside ☰; Forward joins it
                # on a wide screen, where the one bar is long enough for both.
                step = self.pt(LANDSCAPE_BAR_BUTTON_PT if short else phone_layout.TOUCH_MIN_PT)
                for b in self._history_buttons():
                    b.setFixedSize(step, step)
                    b.setIconPixels(round(self.pt(HISTORY_GLYPH_PT) / theme.ui_scale()))
                below = _SIDEWAYS_BAR_REASON if short else None
                for b in (self.menu_button, self.options_button, *self._history_buttons()):
                    b.setProperty(phone_layout.BELOW_TOUCH_FLOOR, below)
                if self.forward_button is not None:
                    self.forward_button.setVisible(wide)
                band.setFixedHeight(bar)
                band.layout().setContentsMargins(self.pt(theme.Spacing.xs), 0, self.pt(theme.Spacing.xs), 0)
                band.layout().setSpacing(self.pt(phone_layout.TOUCH_GAP_PT))
            else:
                from widgets.mode_bar import tab_bar_height
                needed = tab_bar_height()
                lay = band.layout()
                for i in range(lay.count()):
                    w = lay.itemAt(i).widget()
                    if w is not None and not w.isHidden():
                        needed = max(needed, w.sizeHint().height())
                band.setFixedHeight(needed)
                band.layout().setContentsMargins(0, 0, theme.Spacing.md, 0)
                band.layout().setSpacing(theme.Spacing.sm)
        drawer = self._h.rail_drawer
        if drawer is not None and on:
            drawer._width_hint = (lambda: self.pt(LANDSCAPE_PANEL_PT)) if wide else (
                lambda: max(1, drawer._host.width() - self.pt(RAIL_GAP_PT)))
            drawer._backdrop._alpha = 0.5
        self._apply_analyze_columns(on and land)

    def _size_canvases(self, on: bool) -> None:
        """Give each plot at least 220 pt of height per row of axes.

        Sideways, a three-panel figure squeezed into the screen's height drew
        axes eight times wider than tall. The plot pages scroll, so a taller
        canvas is a scroll away rather than a squashed one.
        """
        for c in _canvases():
            try:
                self.size_canvas(c, on)
            except RuntimeError:
                swallowed()  # canvas deleted while the list was walked

    def _follow_rows(self, c) -> None:
        """Size *c* again whenever a draw finds its figure's rows of axes changed: a page that lays its panels out
        again after showing (Spatial stacking four wells on a phone held upright) kept the height of the old grid,
        and each map was drawn a few pixels tall. Connected once per canvas; only phone layout acts on it."""
        if c.property("_awFollowsRows"):
            return
        c.setProperty("_awFollowsRows", True)

        def resize(canvas=c) -> None:
            try:
                if phone_layout.is_on() and _rows_of(canvas.figure) != canvas.property("_awRows"):
                    self.size_canvas(canvas, True)
            except RuntimeError:
                swallowed()  # the canvas was deleted before the turn came

        def on_draw(_event, canvas=c) -> None:
            # Once the draw is over, never inside it: resizing the canvas while it paints re-enters Qt's layout, and
            # a phone tour run crashed there (exit 139, and a layout item read back as another object).
            if phone_layout.is_on() and _rows_of(canvas.figure) != canvas.property("_awRows"):
                QTimer.singleShot(0, resize)

        c.mpl_connect("draw_event", on_draw)

    def size_canvas(self, c, on: bool) -> None:
        base = c.property("_awMinH")
        pinned = int(c.property(PINNED_MIN_HEIGHT) or 0)      # a height the page set (widgets.canvas.pin_min_height)
        if on:
            if base is None:
                base = 0 if pinned else c.minimumHeight()      # the pin is not the code's own minimum
                c.setProperty("_awMinH", base)
            rows = _rows_of(c.figure)
            c.setProperty("_awRows", rows)
            c.setMinimumHeight(max(int(base), pinned, rows * self.pt(PLOT_ROW_PT)))
        elif base is not None:
            c.setMinimumHeight(max(int(base), pinned))
            c.setProperty("_awMinH", None)
        self._swipe_plot_area(c, on)

    def _swipe_plot_area(self, c, on: bool) -> None:
        """A swipe on a plot scrolls the page it is on.

        A plot page is taller than the phone (each panel is ``PLOT_ROW_PT``
        tall), and over VNC its scroll bar is a few pixels wide; a touch-drag
        arrives as a left-button mouse drag, which a scroll area ignores. So the
        scroll area holding the plot takes Qt's drag-to-scroll — only one on a
        page phone layout manages (``band_roots``), so a plot elsewhere (a
        dialog, the Properties preview) is left alone. A tap on the plot still
        reaches it: the gesture holds the press until it can tell a tap from a
        drag. Run for every canvas on the switch, on Show and by the sweep, so
        a plot built later gets it too.
        """
        from PySide6.QtWidgets import QScrollArea
        area = c.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is None or not self._band_managed(area):
            return
        area.viewport().setProperty(_P_SWIPE_PLOTS, bool(on))
        set_drag_scroll(area.viewport(), on)

    def _apply_analyze_columns(self, two: bool) -> None:
        """Sideways, Analyze is two columns: the run summary and plate on the
        left, the log on the right; upright, one above the other."""
        from PySide6.QtWidgets import QBoxLayout
        body = self._h.analyze_body
        if not isinstance(body, QBoxLayout):
            return
        body.setDirection(QBoxLayout.LeftToRight if two else QBoxLayout.TopToBottom)
        if self._h.analyze_rule is not None:
            self._h.analyze_rule.setVisible(not two)
        for d in self._h.dashboards():
            cap = self.pt(LANDSCAPE_SUMMARY_PT) if two else None
            # Recorded as well as applied: the cap leaves the log the rest of the row, so Analyze's Progress view lifts
            # it while the log is closed (``phone_layout.SIDEWAYS_SUMMARY_CAP``).
            d.setProperty(phone_layout.SIDEWAYS_SUMMARY_CAP, cap)
            d.setMaximumWidth(cap if cap is not None else _QWIDGETSIZE_MAX)
            # Sideways the column is short, so the stage rail sits beside the
            # plate; the plate's size is then fitted to what the column leaves
            # (analyze/phone_view.py), by width and height together.
            if hasattr(d, "setRailBeside"):
                d.setRailBeside(two)
            # Its width is then a share of the row, up to the cap, rather than
            # its size hint, which follows the fitted plate and would only
            # ever shrink it. Upright it takes its hint, the log the rest.
            body.setStretchFactor(d, 1 if two else 0)

    # ── window ────────────────────────────────────────────────────────────
    def _avail(self) -> QRect:
        screen = self._win.screen() or QGuiApplication.primaryScreen()
        return screen.availableGeometry() if screen is not None else QRect(0, 0, 1640, 980)

    def _dpr(self) -> float:
        """The window's screen's device pixel ratio: ``phone_layout`` names the
        iPhone Duo by its device pixels, and ``_avail`` is logical."""
        screen = self._win.screen() or QGuiApplication.primaryScreen()
        return float(screen.devicePixelRatio()) if screen is not None else 1.0

    def _remember_desk_window(self) -> None:
        avail = self._avail()
        desk_screen = not phone_layout.is_phone_shaped(avail.width(), avail.height(), self._dpr())
        self._desk_state = {
            "navigator_open": self._h.navigator_open(),
            # A geometry captured on a phone-shaped desktop is a phone's, and
            # restoring it at the desk would be the bug this avoids.
            "geometry": self._win.normalGeometry() if desk_screen else None,
            "maximized": self._win.isMaximized(),
        }

    def _apply_window(self, on: bool) -> None:
        if on:
            self.fit_window()
            self._win.showMaximized()
            return
        state = self._desk_state or {}
        if not state.get("maximized"):
            self._win.showNormal()
            geom = state.get("geometry")
            if geom is not None:
                self._win.setGeometry(geom)
        self.fit_window()

    # ── windows of their own (ui/phone_window.py) ─────────────────────────
    def fit_popup_window(self, w: QWidget) -> None:
        """Fit a window the app opened — a dialog, a pop-out — to the phone:
        the phone form :mod:`ui.phone_window` gives it (the screen covered, the
        content scrolling by a drag, its buttons and a Close at its foot), or
        for Qt's own small dialogs only a place inside the screen."""
        if not phone_window.kind(w):
            return
        screen = w.screen() or self._win.screen() or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else self._avail()
        area = phone_window.fit(w, avail, self.unit())
        if area is None:
            clamp_to_screen(w)
        elif drag_scroll_eligible(area):
            set_drag_scroll(area.viewport(), True)

    def _refit_windows(self) -> None:
        """Place every window that has a phone form again — the phone turned,
        or the text size changed what its content needs."""
        for w in phone_window.fitted_windows():
            try:
                if w.isVisible():
                    self.fit_popup_window(w)
            except RuntimeError:
                swallowed()  # closed and deleted while the list was walked

    def _unfit_windows(self) -> list[QWidget]:
        """Give every window its desk form back, inside the screen. Returns the windows given it."""
        done = []
        for w in phone_window.fitted_windows():
            try:
                scroll = phone_window.form_of(w).scroll
                set_drag_scroll(scroll.viewport(), False)
                phone_window.unfit(w)
                done.append(w)
                if w.isVisible():
                    clamp_to_screen(w)
            except RuntimeError:
                swallowed()  # closed and deleted while the list was walked
        return done

    @staticmethod
    def _refit_to_content(windows: list[QWidget]) -> None:
        """After the restyle back to the desk's sizes: a window that sizes itself to its content is sized to it again,
        since the size it was given back may be one it grew to under phone layout's larger type. On the next turn of
        the event loop, each with its window as the call's context: the widgets the desk layout took back are shown by
        a queued call (Qt's, on reparenting), and until then the layout measures only its margins."""
        from ui import dialog_chrome

        def refit(w: QWidget) -> None:
            try:
                if dialog_chrome.refit_to_content(w) and w.isVisible():
                    clamp_to_screen(w)
            except RuntimeError:
                swallowed()  # closed and deleted before the turn came

        for w in windows:
            if shiboken6.isValid(w):
                QTimer.singleShot(0, w, lambda w=w: refit(w))

    def desk_minimum(self) -> tuple[int, int]:
        return (PHONE_MIN_W, PHONE_MIN_H) if phone_layout.is_on() else (
            phone_layout.DESK_MIN_W, phone_layout.DESK_MIN_H)

    def fit_window(self) -> None:
        """Keep the window's minimum and frame inside the screen, in any layout."""
        avail = self._avail()
        want_w, want_h = self.desk_minimum()
        self._win.setMinimumSize(min(want_w, avail.width()), min(want_h, avail.height()))
        if not (self._win.isMaximized() or self._win.isFullScreen()):
            clamp_to_screen(self._win)
        self._maybe_offer(avail)

    def watch_screen(self) -> None:
        """Re-fit on every screen change. Call once the window has a handle."""
        handle = self._win.windowHandle()
        if handle is None:
            return
        handle.screenChanged.connect(self._on_screen_changed)
        self._on_screen_changed(handle.screen())

    def _on_screen_changed(self, screen) -> None:
        if self._screen is not None:
            try:
                self._screen.availableGeometryChanged.disconnect(self._on_geometry_changed)
            except (RuntimeError, TypeError):
                swallowed()  # already disconnected, or the screen is gone
        self._screen = screen
        if screen is not None:
            screen.availableGeometryChanged.connect(self._on_geometry_changed)
        self.fit_window()

    def _on_geometry_changed(self, _rect) -> None:
        self.fit_window()
        if not phone_layout.is_on() or self._applying:
            return
        # The phone turned (VNC resized the desktop under a maximized window),
        # or a new resolution changed what a phone point is.
        self.close_sheets(now=True)
        self._restyle_in_place()
        scale_canvases(self.plot_factor())
        self._apply_sizes()
        self.refresh()

    # ── the offer ─────────────────────────────────────────────────────────
    def _maybe_offer(self, avail: QRect) -> None:
        """Offer the other layout when the screen's shape says it would fit
        better. Never switch: the user may be mid-tap."""
        w, h = avail.width(), avail.height()
        # Offered on a phone-shaped screen; kept, once on, on a near-square one
        # too (``phone_layout.keeps_phone_layout``).
        dpr = self._dpr()
        phone_shaped = (phone_layout.keeps_phone_layout(w, h, dpr) if phone_layout.is_on()
                        else phone_layout.is_phone_shaped(w, h, dpr))
        mismatch = phone_shaped != phone_layout.is_on()
        if not mismatch or self._banner_dismissed_for == phone_shaped:
            self._hide_banner()
            return
        self._show_banner(to_phone=phone_shaped)

    def _show_banner(self, *, to_phone: bool) -> None:
        host = self._banner_host()
        if host is None:
            return
        from widgets.context_banner import ContextBanner
        text = ("This screen looks like a phone. Switch to phone layout?"
                if to_phone else
                "This screen looks like a desktop. Switch back to the desktop layout?")
        if self._banner is None:
            self._banner = ContextBanner(text, "Switch", None, cancel_text="Not now")
            self._banner.setObjectName("PhoneLayoutOffer")
            self._banner.confirmed.connect(self._on_banner_confirmed)
            self._banner.cancelled.connect(self._on_banner_cancelled)
            host.insertWidget(1, self._banner)
        self._banner.setText(text)
        self._banner._aw_to_phone = to_phone
        self._banner.show()

    def _banner_host(self):
        central = self._win.centralWidget() if hasattr(self._win, "centralWidget") else None
        return central.layout() if central is not None else None

    def _hide_banner(self) -> None:
        if self._banner is not None:
            self._banner.hide()

    def _on_banner_confirmed(self) -> None:
        to_phone = bool(getattr(self._banner, "_aw_to_phone", True))
        self._hide_banner()
        self.set_on(to_phone)

    def _on_banner_cancelled(self) -> None:
        self._banner_dismissed_for = bool(getattr(self._banner, "_aw_to_phone", True))
        self._hide_banner()

    # ── the Controls sheet ────────────────────────────────────────────────
    def _current_band(self) -> QWidget | None:
        """The controls of the Review page on screen: its control band, if that
        has controls, or else a block the page declared as controls (the
        Image Table's builder and action strip, whose band is empty)."""
        marked = None
        for w in form_registry.declared("controls"):
            # A band lent to a sheet is judged by the page it was lent from: it
            # is that page's while the page is on screen, and no page's after.
            lent = w is self._sheet_band
            home = self._sheet_home if lent else w.parentWidget()
            if home is None or not self._band_managed(home if lent else w):
                continue
            if not home.isVisible() and not (lent and not self.is_docked()):
                continue
            if not isinstance(w, ControlBand):
                marked = w
            elif lent or (w.scope_count() + w.action_count()) > 0:
                # Lent, its controls are in the sheet's form rather than its
                # own row, so it counts none — and it was lent for having some.
                return w
        return marked

    def _ensure_sheet(self):
        """The Controls sheet, built for the screen's present shape: docked
        on an unfolded foldable, an overlay otherwise."""
        land = self.is_landscape()
        form = ("dock-" + self._dock_side()) if self.is_docked() else land
        if self._sheet is not None and getattr(self._sheet, "_aw_form", None) == form:
            return self._sheet
        if self._sheet is not None:
            self._sheet.closeNow()
            phone_inspector.unmount(self._inspector())   # it outlives the sheet
            self._sheet.deleteLater()
        self._sheet = self._build_sheet(land, self._give_band_back, docked=_is_dock(form),
                                        inspector=self._inspector(), side=self._dock_side())
        self._sheet._aw_form = form
        return self._sheet

    def _inspector(self):
        """The inspector the Controls sheet hosts: the window's, or one of the
        shell's own where the window has none."""
        fn = self._h.inspector
        insp = fn() if fn is not None else None
        if insp is None:
            if self._own_inspector is None:
                self._own_inspector = phone_inspector.own_inspector()
            insp = self._own_inspector
        if insp is not self._wired_inspector:
            self._wired_inspector = insp
            insp.closeRequested.connect(self._on_inspector_close)
            insp.sizeWanted.connect(self._on_inspector_resized)
            insp.contentResized.connect(self._on_inspector_resized)
            insp.pageChanged.connect(self._on_inspector_page)
            insp.pinToggled.connect(self.set_pinned)
        return insp

    def _on_inspector_close(self) -> None:
        if phone_layout.is_on():
            if self.is_pinned_dock():
                # Its ✕ closes a pinned column until ⚙ Controls opens it again, rather than until the next page.
                self._dock_wanted = False
            self.close_controls()

    def _on_inspector_resized(self, *_a) -> None:
        sheet = self._sheet
        if (sheet is not None and sheet.isOpen() and phone_layout.is_on()
                and getattr(sheet, "_aw_form", None) is False):     # the bottom sheet
            sheet.refit()

    def _on_inspector_page(self, *_a) -> None:
        if phone_layout.is_on() and self._sheet is not None and self._sheet.isOpen():
            self._sweep(force=False)      # a pushed page's own scroll area

    def _ensure_wells_sheet(self):
        """The Wells sheet, built for the screen's present shape."""
        land = self.is_landscape()
        sheet = self._wells_sheet
        if sheet is not None and getattr(sheet, "_aw_land", None) == land:
            return sheet
        if sheet is not None:
            sheet.closeNow()
            sheet.deleteLater()
        self._wells_sheet = self._build_sheet(land, self._give_wells_back)
        self._wells_sheet.setProperty("phoneWellsSheet", True)
        return self._wells_sheet

    def _foot_strip(self) -> int:
        """How much of the window's foot the strip holds, while it shows: a
        bottom sheet rises from above it, so the button that opened the sheet
        — which then shows as pressed — stays where the thumb left it."""
        strip = self._strip
        if not strip.isVisibleTo(self._win):
            return 0
        return max(0, self._win.height() - strip.mapTo(self._win, strip.rect().topLeft()).y())

    def _build_sheet(self, land: bool, on_closed, *, docked: bool = False, inspector=None, side: str = "left"):
        """A sheet phone layout lends a page's widgets to: a bottom drawer
        upright, rising from above the strip, as tall as what it holds up to
        ``SHEET_HEIGHT_SHARE`` of the window; a right-hand panel sideways; and
        *docked*, a column at *side* of the page (``widgets.docked_panel.DockedPanel``): left on an unfolded
        foldable, right on a phone held sideways with the inspector pinned."""
        from PySide6.QtWidgets import QScrollArea
        from widgets.drawer import Drawer
        band = self._h.band

        def _below_band() -> int:
            return band.mapTo(self._win, band.rect().bottomLeft()).y() + 1 if band else 0

        def _content_height() -> int:
            # As tall as what it holds, up to its share of the window: a sheet
            # taller than its controls is dead space where the plot could be.
            if inspector is not None:
                return phone_inspector.sheet_height(
                    inspector, self._win.width(), self._win.height(),
                    self._win.height() - self._foot_strip(), SHEET_HEIGHT_SHARE, self.pt(theme.Spacing.sm))
            holder = getattr(sheet, "_aw_holder", None)
            lay = holder.layout() if holder is not None else None
            want = (lay.totalHeightForWidth(self._win.width()) if lay is not None
                    and lay.hasHeightForWidth() else
                    holder.sizeHint().height() if holder is not None else 0)
            head = getattr(sheet, "_aw_head", None)
            if head is not None:
                want += head.sizeHint().height()
            return min(int(self._win.height() * SHEET_HEIGHT_SHARE), want + self.pt(theme.Spacing.sm))

        # No scrim: the plot above the sheet redraws as its controls change,
        # and a dimmed plot is one the user cannot judge the change by.
        if docked:
            from widgets.docked_panel import DockedPanel
            sheet = DockedPanel(self._h.centre_split, self._docked_width, side=side)
        elif land:
            sheet = Drawer(self._win, edge="right", width_hint=lambda: self.pt(LANDSCAPE_SHEET_PT),
                           margin=0, top_inset=_below_band, scrim=0.0)
        else:
            sheet = Drawer(self._win, edge="bottom", height_hint=_content_height,
                           margin=0, bottom_inset=self._foot_strip, scrim=0.0)
        sheet.setProperty("phoneSheet", True)
        if inspector is not None:
            return self._finish_inspector_sheet(sheet, inspector, land, on_closed)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        holder = QWidget()
        lay = QVBoxLayout(holder)
        sm = self.pt(theme.Spacing.sm)
        lay.setContentsMargins(sm, sm, sm, sm)
        lay.addStretch(1)
        scroll.setWidget(holder)
        # One way to close a panel, in one place: a button reading Close at
        # its top right, as the inspector's header has.
        from PySide6.QtWidgets import QHBoxLayout
        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)
        head = QWidget(body)
        head_lay = QHBoxLayout(head)
        head_lay.setContentsMargins(sm, sm, sm, 0)
        title = QLabel("", head)
        title.setProperty("textRole", "sectionHeading")      # ``role`` matched no stylesheet rule (design tracker P24)
        head_lay.addWidget(title, 1)
        # Close is the ✕ symbol at the sheet's top right (ARCHITECTURE.md §8, *Revised against the published guidance*), at the touch size.
        close = buttons.icon_button("x", "Close", head)
        close.setObjectName("PhoneSheetClose")
        side = self.pt(phone_layout.TOUCH_MIN_PT)
        close.setMinimumSize(side, side)
        close.clicked.connect(lambda _=False: sheet.close())
        head_lay.addWidget(close)
        body_lay.addWidget(head)
        body_lay.addWidget(scroll, 1)
        sheet.setContentWidget(body)
        sheet._aw_land = land
        sheet._aw_holder = holder
        sheet._aw_head = head
        sheet._aw_title = title
        sheet._aw_close = close
        # Fitted like a Datasets page (``ui/phone_fit``): a form row holds its
        # label beside a group of controls kept on one line, and several were
        # wider than the sheet — Nanowells QC's four "Problem:" buttons in one
        # row held its sheet 769 px wide in a 414 px viewport — so the sheet
        # scrolled sideways. The fit stacks what overflows; it is undone before
        # the controls go back to their page (``_give_band_back``).
        def _form_host() -> QWidget | None:
            # A control band is fitted through its form, never itself (the
            # fit would give the band a phone form of its own on top of the
            # form, and turn its row); a page's own block of controls (the
            # Image Table's shelf) is stacked by the sheet already, and is
            # fitted as it stands.
            band = self._sheet_band
            if band is None:
                return None
            if hasattr(band, "form"):
                form = band.form()
                return form.host if form is not None else None
            return band

        fit = _FitOnShow(scroll, target=_form_host)
        scroll.installEventFilter(fit)
        sheet._aw_fit = fit
        if not land and not docked:
            # The height is measured off the controls the sheet holds, and they
            # are lent in still at their page width: measured at ``open`` the
            # sheet came up about a third short, with the threshold row and the
            # Properties button below its fold. So it re-sizes whenever its
            # content lays out again — after the lend settles, and whenever a
            # control in it grows or shrinks.
            holder.installEventFilter(_RefitOnLayout(holder, sheet))
        sheet.closed.connect(on_closed)
        return sheet

    def _finish_inspector_sheet(self, sheet, inspector, land: bool, on_closed):
        """The Controls sheet: the inspector is its content, and the page's
        band — the inspector's Data tab — is what is fitted to its width."""
        mount = phone_inspector.new_mount()
        sheet.setContentWidget(mount)
        sheet._aw_land = land
        sheet._aw_mount = mount
        slot = inspector.tabSlot("data")
        sheet._aw_holder = slot.widget()

        def _form_host() -> QWidget | None:
            # A control band is fitted through its form, never itself (the fit
            # would give the band a phone form of its own on top of the form,
            # and turn its row); a page's own block of controls (the Image
            # Table's shelf) is stacked by the sheet already, and is fitted as
            # it stands.
            band = self._sheet_band
            if band is None:
                return None
            if hasattr(band, "form"):
                form = band.form()
                return form.host if form is not None else None
            return band

        fit = getattr(inspector, "_aw_phone_fit", None)
        if fit is None:
            # Fitted like a Datasets page (``ui/phone_fit``): a form row holds
            # its label beside a group of controls kept on one line, and
            # several were wider than the sheet, so the sheet scrolled
            # sideways. One fit per inspector, which outlives its sheets.
            fit = _FitOnShow(slot, target=_form_host)
            slot.installEventFilter(fit)
            inspector._aw_phone_fit = fit
        sheet._aw_fit = fit
        sheet.closed.connect(on_closed)
        return sheet

    def toggle_controls(self) -> None:
        is_open = self._sheet is not None and self._sheet.isOpen()
        if self.is_docked():
            # Docked, the button hides and shows the column, and the choice
            # holds from page to page (``refresh``).
            self._dock_wanted = not is_open
        if is_open:
            self.close_controls()
        else:
            self.open_controls()

    def open_controls(self, *, need_band: bool = True) -> bool:
        """Open the Controls sheet on the page on screen. ``False`` when it
        did not open: the page has no controls and *need_band* asked for some
        (a page pushed by a feature opens it with ``need_band=False``)."""
        band = self._current_band()
        if band is None and need_band:
            return False
        if band is None:
            return self._open_sheet_without_band()
        docked = self.is_docked()
        if self._sheet is not None and self._sheet.isOpen():
            if self._sheet_band is band and getattr(self._sheet, "_aw_form", None) == (
                    "dock-" + self._dock_side() if docked else self.is_landscape()):
                return True
            self.close_controls(now=True)   # another page's, or another shape's
        if not docked:
            self.close_wells(now=True)      # one sheet at a time
        sheet = self._ensure_sheet()
        insp = self._inspector()
        phone_inspector.mount(sheet._aw_mount, insp)
        self._sheet_band = band
        self._sheet_home = band.parentWidget()
        # A control band is read down as a form — one control per row, label column, Data / Display / Actions — laid
        # out in a page of the sheet's own, which the inspector owns as its Data tab and deletes when the sheet
        # closes; the band stays where its page put it. A control the band rendered from a spec is built again for
        # the sheet, on the page's binder (``ui/controls/sheet``); a hand-built item moves into the form and back
        # (``_give_band_back`` undoes the form before the page goes). A page's own block of controls (declared as
        # ``controls``) has no form: it is lent as the Data tab and takes its own stacked form.
        if hasattr(band, "setForm"):
            from ui.controls.sheet import rebuild_for_sheet

            page = QWidget()
            band.setForm(True, label_width=self.pt(phone_layout.SHEET_LABEL_PT),
                         row_height=self.pt(phone_layout.TOUCH_ROW_PT),
                         gap=self.pt(phone_layout.TOUCH_GAP_PT), rebuild=rebuild_for_sheet, host=page)
            insp.setTabWidget("data", page, owned=True)
        else:
            # Lent as the inspector's Data tab: the inspector reads the block's place before it moves and puts it
            # back there.
            insp.setTabWidget("data", band)
            band.setStacked(True)
            band.show()
        self._fill_inspector()
        insp.showTab("data")
        self._offer_pin()
        scope = getattr(band, "_scope", None)       # a ControlBand's flow
        if scope is not None:
            scope.setSpacing(self.pt(phone_layout.TOUCH_GAP_PT))
        self._sweep(force=False)    # the sheet's own scroll area, if new
        sheet.open()
        fit = getattr(sheet, "_aw_fit", None)
        if fit is not None:
            fit.refit_now()
        self._chrome.note(controls_open=True)
        return True

    def _fill_inspector(self) -> None:
        fn = self._h.fill_inspector
        if fn is not None:
            try:
                fn()
            except RuntimeError:
                swallowed()  # a page torn down while it was asked

    def _open_sheet_without_band(self) -> bool:
        """The sheet for a page with no controls of its own, opened because a
        feature has a page or a detail to show in it."""
        if self._sheet is not None and self._sheet.isOpen():
            return True
        if not self.is_docked():
            self.close_wells(now=True)
        sheet = self._ensure_sheet()
        phone_inspector.mount(sheet._aw_mount, self._inspector())
        self._fill_inspector()
        self._offer_pin()
        sheet.open()
        self._chrome.note(controls_open=True)
        return True

    def inspector_is_open(self) -> bool:
        return self._sheet is not None and self._sheet.isOpen()

    def open_inspector(self) -> bool:
        """The window's inspector service opening its phone host."""
        return self.inspector_is_open() or self.open_controls(need_band=False)

    def close_inspector(self) -> None:
        self.close_controls()

    def close_controls(self, *, now: bool = False) -> None:
        if self._sheet is None:
            return
        if now:
            self._sheet.closeNow()
        elif self._sheet.isOpen():
            self._sheet.close()

    def close_sheets(self, *, now: bool = False) -> None:
        """Close the Controls and Wells sheets, giving back what they hold."""
        self.close_controls(now=now)
        self.close_wells(now=now)

    # ── the Wells sheet ───────────────────────────────────────────────────
    def _well_picker(self) -> list:
        fn = self._h.well_picker
        try:
            return [w for w in (fn() if fn is not None else []) if w is not None]
        except RuntimeError:
            swallowed()  # a page torn down while it was asked
            return []

    def toggle_wells(self) -> None:
        if self._wells_sheet is not None and self._wells_sheet.isOpen():
            self.close_wells()
        else:
            self.open_wells()

    def open_wells(self) -> None:
        """Lend the page's well picker to the Wells sheet and slide it up.

        At the desk the plate sits in the rail beside the plot. On a phone the
        rail is a drawer over the plot, below the dataset and nine section
        tiles, so picking wells was ☰, a scroll, the taps, ✕ — and the plot
        they change was hidden the whole time. The sheet holds the plate and
        its All / None and nothing else, rises from the foot with no scrim,
        and leaves the plot in view above it."""
        picker = self._well_picker()
        if not picker:
            return
        if not self.is_docked():
            self.close_controls(now=True)  # one sheet at a time; a docked column stays

        if self._h.navigator_open():
            self._h.set_navigator(False)
        sheet = self._ensure_wells_sheet()
        lay = sheet._aw_holder.layout()
        # Every place is read before anything moves: the footer sits under
        # the slot, and read after the slot had gone its index was one short,
        # so it came back above the plate.
        self._wells_lent = []
        for w in picker:
            parent = w.parentWidget()
            home = parent.layout() if parent is not None else None
            self._wells_lent.append((w, parent, home.indexOf(w) if home is not None else -1))
        for i, w in enumerate(picker):
            lay.insertWidget(i, w)
            w.show()
        self._sweep(force=False)    # the sheet's own scroll area, if new
        sheet.open()
        sheet._aw_title.setText("Wells")
        self._sync_wells_label()
        self._wells_timer.start()
        self.refresh()

    def close_wells(self, *, now: bool = False) -> None:
        sheet = self._wells_sheet
        if sheet is None:
            return
        if now:
            sheet.closeNow()
        elif sheet.isOpen():
            sheet.close()

    def _give_wells_back(self) -> None:
        """Every widget the Wells sheet borrowed goes back to its place."""
        self._wells_timer.stop()
        lent, self._wells_lent = self._wells_lent, []
        # Lowest index first, so each insert lands where it was read.
        for w, parent, index in sorted(lent, key=lambda e: e[2]):
            try:
                lay = parent.layout() if parent is not None else None
                if lay is not None:
                    lay.insertWidget(max(0, index), w)
                else:
                    w.setParent(parent)
            except RuntimeError:
                swallowed()  # the rail went while its plate was out
        self._sync_wells_label()

    def _sync_wells_label(self) -> None:
        """"Wells · 4" — the count is what the plot shows, so it is worth a
        glance from the foot of the screen — checked while the sheet is open."""
        sheet = self._wells_sheet
        self._chrome.note(wells_open=sheet is not None and sheet.isOpen())
        fn = self._h.wells_count
        try:
            n = fn() if fn is not None else None
        except RuntimeError:
            swallowed()  # read while the dataset was being swapped
            n = None
        text = f"Wells · {n}" if n else "Wells"
        if text != self.wells_button.text():
            self.wells_button.setText(text)
            if phone_layout.is_on():
                self._hold_slots_whole()            # a digit more or fewer: the slot's width follows its text

    def _give_band_back(self) -> None:
        band, self._sheet_band = self._sheet_band, None
        self._chrome.note(controls_open=False)
        insp = self._wired_inspector
        if band is None:
            if insp is not None:
                insp.giveBackAll()
            return
        # Each step has its own guard: the band can be gone (its page went while the controls were out), and that must
        # not stop the inspector's pages and widgets from going home, which are the inspector's and still alive.
        try:
            fit = getattr(self._sheet, "_aw_fit", None) if self._sheet is not None else None
            if fit is not None:
                fit.release()        # before the form is undone: the fit marked its rows
        except RuntimeError:
            swallowed()  # the sheet went too
        try:
            if hasattr(band, "setForm"):
                band.setForm(False)
            else:
                band.setStacked(False)
            scope = getattr(band, "_scope", None)
            if scope is not None:
                scope.setSpacing(-1)
        except RuntimeError:
            swallowed()  # the band is gone
        # Every page and every tab's widget goes home, the band to the
        # index the inspector read when it was lent.
        try:
            if insp is not None:
                insp.giveBackAll()
        except RuntimeError:
            swallowed()  # the inspector's own page went
        try:
            if phone_layout.is_on():
                band.hide()          # already in self._hid from entering
            else:
                band.show()
        except RuntimeError:
            swallowed()  # the band is gone

    # ── menus and the drawer ──────────────────────────────────────────────
    def refresh(self) -> None:
        """Sync the band's phone controls with the current mode and drawer."""
        if not phone_layout.is_on():
            return
        open_ = self._h.navigator_open()
        self._chrome.note(navigator_open=bool(open_))
        buttons.set_icon(self.menu_button, "x" if open_ else "menu")
        self.menu_button.setToolTip("Close the menu" if open_ else "Menu")
        review = self._h.mode() == "review"
        tools = self._h.mode() == "datasets" and bool(self._h.tool_names())
        views = self._h.mode() == "analyze" and bool(self._h.page_views())
        # Analyze's form is its page in phone layout, so ☰ has nothing to
        # show there.
        self.menu_button.setVisible(not views)
        bar = self._current_page_bar()
        # In Review the page button lists the section's own pages and nothing
        # else, so a section without pages has none: changing section is ☰'s.
        self.page_button.setVisible((review and bar is not None) or tools or views)
        if views:
            self.page_button.setText(_button_label(self._h.page_view()))
        elif tools:
            self.page_button.setText(_button_label(self._h.current_tool()))
        elif bar is not None:
            self.page_button.setText(_button_label(bar.tabText(bar.currentIndex())))
        # In Review the four slots are permanent: one a page cannot use is
        # disabled, never removed, so each is where the thumb last found it.
        wells_open = self._wells_sheet is not None and self._wells_sheet.isOpen()
        controls_open = self._sheet is not None and self._sheet.isOpen()
        # What each can do is the shell state's (``ShellState.*_usable``); its binder greys the button and says why.
        self._chrome.note(wells_usable=bool(wells_open or self._well_picker()),
                          controls_usable=bool(controls_open or self._current_band() is not None),
                          share_usable=self._current_share() is not None)
        for button in (self.wells_button, self.controls_button, self.share_button):
            button.setVisible(review)
        if review and bar is None:
            # A section with no pages of its own: the slot stays, naming the
            # section, with nothing to pick.
            self.page_button.setVisible(True)
            self.page_button.setText(self._current_section_label())
        self.page_button.setEnabled(not review or bar is not None)
        self._sync_wells_label()
        self._strip.setVisible((review or tools or views)
                               and any(b.isVisibleTo(self._strip) for b in self.strip_buttons()))
        self._lend_strip_row(review or views)
        self._hold_slots_whole()
        if not review:
            self.close_sheets()
        else:
            self._sync_dock()
        self._fit_pages()

    def _sync_dock(self) -> None:
        """On an unfolded foldable, keep the page on screen's controls in the
        docked column — lent when the page changes, the column opened when the
        screen became one — unless ⚙ Controls hid it."""
        if not self.is_docked():
            if _is_dock(getattr(self._sheet, "_aw_form", None)) and self._sheet.isOpen():
                self.close_controls(now=True)     # the phone folded
            return
        band = self._current_band()
        if band is None:
            # A page with no controls: the column goes, the last page's
            # controls back to it, and returns with the next page that has some.
            self.close_controls(now=True)
        elif self._dock_wanted:
            self.open_controls()

    def _refresh_when_settled(self) -> None:
        self._sweep(force=False)
        # Never re-armed during a switch — every switch ends with a refresh of
        # its own, and a timer restarting itself is what can hold an event loop.
        if not phone_layout.is_switching():
            self.refresh()

    def _current_page_bar(self):
        fn = self._h.current_page_bar
        bar = fn() if fn is not None else None
        return bar if bar is not None and bar.count() > 0 else None

    def _want_navigator(self, open_: bool) -> None:
        """☰ chose *open_*: toggle the left panel when it is not already so."""
        if bool(open_) != bool(self._h.navigator_open()):
            self._on_menu_clicked()

    def _want_wells(self, open_: bool) -> None:
        if bool(open_) != bool(self._wells_sheet is not None and self._wells_sheet.isOpen()):
            self.toggle_wells()

    def _want_controls(self, open_: bool) -> None:
        if bool(open_) != bool(self._sheet is not None and self._sheet.isOpen()):
            self.toggle_controls()

    def _on_menu_clicked(self) -> None:
        self.close_sheets()
        self._h.set_navigator(not self._h.navigator_open())
        self.refresh()

    def close_drawer(self) -> None:
        """Close the left panel — after a section is picked in it, say."""
        if phone_layout.is_on() and self._h.navigator_open():
            self._h.set_navigator(False)
            self.refresh()

    def _fill_page_menu(self) -> None:
        self._page_menu.clear()
        if self._h.mode() == "datasets":
            self._fill_tool_menu()
            return
        if self._h.mode() == "analyze":
            self._fill_named_menu(self._h.page_views(), self._h.page_view(),
                                  self._pick_page_view)
            return
        # Review: this section's pages, and only those. Changing section is
        # ☰'s job — the menu once listed every other section under a "Go to"
        # heading too, and two buttons offering the same sections read as one
        # control duplicated rather than as two with different jobs.
        bar = self._current_page_bar()
        if bar is not None:
            self._menu_caption(self._current_section_label())
            for i in range(bar.count()):
                # The page on screen is marked, not ticked: a command, not a setting (``widgets.menu_marks``).
                act = mark_current(QAction(self._page_menu), _menu_text(bar.tabText(i)),
                                   i == bar.currentIndex())
                act.setEnabled(bar.isTabEnabled(i))
                act.triggered.connect(lambda _c=False, b=bar, idx=i: self._pick_page(b, idx))
                self._page_menu.addAction(act)

    def _menu_caption(self, text: str) -> None:
        """A heading in the page menu, drawn like the rail's group captions
        rather than as an item: a disabled action reads as one that cannot be
        picked, and Qt's own section text is not drawn under the app's style."""
        from PySide6.QtWidgets import QWidgetAction
        act = QWidgetAction(self._page_menu)
        label = QLabel(text.upper())
        label.setObjectName("PhoneMenuCaption")
        act.setDefaultWidget(label)
        act.setEnabled(False)
        self._page_menu.addAction(act)

    def _sections(self) -> list[tuple[str, str]]:
        """Review's sections a user can pick now, as the rail offers them."""
        nav = self._h.rail_nav
        shown = getattr(nav, "shownItems", None)
        return shown() if callable(shown) else []

    def _current_section(self) -> str | None:
        nav = self._h.rail_nav
        key = getattr(nav, "currentKey", None)
        return key() if callable(key) else None

    def _current_section_label(self) -> str:
        current = self._current_section()
        return next((label for k, label in self._sections() if k == current), current or "")

    def _fill_tool_menu(self) -> None:
        """Datasets mode: the page button lists the tools, as ☰ does."""
        self._fill_named_menu(self._h.tool_names(), self._h.current_tool(),
                              self._pick_tool)

    def _fill_named_menu(self, names, current: str, pick) -> None:
        for name in names:
            act = mark_current(QAction(self._page_menu), _menu_text(name), name == current)
            act.triggered.connect(lambda _c=False, n=name: pick(n))
            self._page_menu.addAction(act)

    def _pick_page_view(self, name: str) -> None:
        self._h.show_page_view(name)
        self.refresh()

    def _refresh_tool_label(self) -> None:
        if self._h.mode() == "datasets" and self.page_button.isVisible():
            self.page_button.setText(_button_label(self._h.current_tool()))

    def _pick_tool(self, name: str) -> None:
        self._h.show_tool(name)
        self.refresh()

    def _pick_page(self, bar, idx: int) -> None:
        bar.setCurrentIndex(idx)
        self.close_sheets(now=True)
        self.page_changed()

    def _add_text_sizes(self, menu) -> list:
        """The ⋯ menu's first three entries: *Text size: Small / Medium / Large*, plain commands with the size in
        use marked (``widgets.menu_marks``) — not a row of buttons inside the menu. The size is applied once the menu
        has closed, from the event loop's top level, for the reason :meth:`_leave_from_menu` gives."""
        from widgets.owned_action import owned_action
        actions = []
        for size in phone_layout.TEXT_SIZES:
            act = mark_current(owned_action(menu, ""), f"Text size: {phone_layout.TEXT_SIZE_LABEL[size]}",
                               size == self._text_size)
            act.triggered.connect(lambda _c=False, s=size: (self._menu.close(),
                                                            QTimer.singleShot(0, lambda: self.set_text_size(s))))
            actions.append(act)
        return actions

    def _leave_from_menu(self) -> None:
        """**Desktop layout**, from the ⋯ menu: close the menu, then leave phone layout once the menu and the button
        that opened it have finished with the tap — as the menu's Text size buttons already do.

        Leaving re-applies the application stylesheet and re-polishes and re-lays out every widget
        (:func:`rescale_widgets`). Run from the action's ``triggered``, that happened inside the menu's own event
        loop, itself inside the ⋯ button's press, with the menu still open and being restyled under its own
        handler. Reported on Windows, where the main thread's stack is 1 MB against Linux's 8 MB: a fatal stack
        overflow under ``rescale_widgets``, from this action. The recursion was inside Qt, where the boot log shows
        no frames, and it did not reproduce on Linux's offscreen platform even at 1 MB; leaving from the event loop's
        top level gives the restyle the whole stack and an idle menu."""
        self._menu.close()
        QTimer.singleShot(0, lambda: self.set_on(False))

    def open_dataset_tools(self) -> None:
        """⋯ › *Dataset tools*: the commands about the open dataset as a
        full-screen list. The two resets ask first and do nothing until
        confirmed (``ui/dataset_tools.py``)."""
        from ui import dataset_tools
        tools = self._h.dataset_tools() if self._h.dataset_tools is not None else []
        if not tools:
            return
        self.close_sheets(now=True)
        dataset_tools.open_list(self._win, list(tools))

    def _fill_menu(self) -> None:
        from widgets.owned_action import owned_action
        m = self._menu
        m.clear()
        self._add_text_sizes(m)
        m.addSeparator()
        if self._h.reload is not None and self._h.mode() == "review":
            owned_action(m, "Reload dataset").triggered.connect(self._h.reload)
        if self._h.show_help is not None:
            owned_action(m, "Help").triggered.connect(self._h.show_help)
        if self._h.show_log is not None:
            lit = self._h.log_badge is not None and self._h.log_badge.tone() is not None
            owned_action(m, "App log  •" if lit else "App log").triggered.connect(
                self._h.show_log)
        history = self._h.history
        if history is not None and not self._forward_in_bar:
            # On a narrow screen the bar has Back only; Forward is here,
            # disabled when there is nowhere to go forward to.
            fwd = owned_action(m, "Forward ›")
            fwd.setEnabled(history.can_forward())
            fwd.triggered.connect(history.forward)
        if self._h.manage_remotes is not None:
            owned_action(m, "Manage remote servers…").triggered.connect(self._h.manage_remotes)
        if self._h.open_mcp is not None:
            owned_action(m, "MCP…").triggered.connect(self._h.open_mcp)
        if self._h.dataset_tools is not None and self._h.mode() == "review":
            owned_action(m, "Dataset tools…").triggered.connect(self.open_dataset_tools)
        m.addSeparator()
        owned_action(m, "Desktop layout").triggered.connect(self._leave_from_menu)
