"""A dialog's skeleton in the design language: a title, cards, and one row of actions at the foot.

The design language (``_Docs/Markdowns/ARCHITECTURE.md`` §8, *The design language*) gives a form page one shape, and a dialog
is a form page in a window of its own, so it takes the same shape:

* :func:`frame` — the dialog's outer column: the margins and gap from :class:`ui.theme.Spacing`, and the title as
  a :class:`ui.page_chrome.PageHeader` (the page-title role, an optional detail line under it).
* :func:`footer` — the foot row: the dialog's one primary action at the right, the buttons beside it to its left, and
  the reason the primary action is disabled at the left edge while it is (:class:`ui.page_chrome.ActionRow`). A
  dialog with no primary action (a *Close* only) gets the same row without one.
* :func:`option_row` — a checkbox with a line of help under it, the row of a "choose what to clear" list.
* :func:`curve_window` — the window every curve (focus distribution, threshold curve, optimizer curve) opens in: the
  title, the figure on a card, and the figure's own toolbar.

A dialog's footer buttons keep the words *Close*, *Cancel*, *Reset*: the ✕ symbol (ARCHITECTURE.md §8, *Revised against the published guidance*) is for the panels and sheets
a page lays over itself, and a dialog is a window of its own (#1375, *Read, not converted*).
"""

from __future__ import annotations

from PySide6.QtWidgets import QAbstractButton, QCheckBox, QDialog, QPushButton, QVBoxLayout, QWidget

from ui import text_roles, theme
from ui.page_chrome import ActionRow, PageHeader
from widgets.canvas import make_canvas
from widgets.card import Card
from widgets.overflow_row import OverflowRow


def frame(dialog: QWidget, title: str, *, detail: str = "", commands: tuple[QWidget, ...] = (),
          margins: bool = True) -> QVBoxLayout:
    """Give *dialog* its outer column and put its title at the top; returns the column for the caller to fill.

    *title* is the page title (``Reset analysis``, ``Add remote server``) — the window's own title bar says the same
    words, so the page says what the dialog is for in the one place the reader looks. *detail* is a line under it in
    the number role (a host and folder, a path). *commands* are quiet buttons at the title's right (Refresh).
    """
    column = QVBoxLayout(dialog)
    pad = theme.Spacing.lg if margins else 0
    column.setContentsMargins(pad, pad, pad, theme.Spacing.md if margins else 0)
    column.setSpacing(theme.Spacing.md)
    header = PageHeader(title, dialog, detail=detail, commands=commands)
    column.addWidget(header)
    dialog.page_header = header          # type: ignore[attr-defined] — read by tests and by a dialog that retitles itself
    return column


def size_within_screen(dialog: QWidget, width: int, height: int) -> None:
    """Resize *dialog* to *width* x *height*, or to what the screen it is on has room for, whichever is smaller.

    A fixed ``resize`` is taller than a laptop's or a small external display's available height, and the window then
    opens with its foot (its Close and Run buttons) below the screen's edge.
    """
    screen = dialog.screen()
    if screen is not None:
        avail = screen.availableGeometry()
        width = min(width, avail.width() - 2 * theme.Spacing.xl)
        height = min(height, avail.height() - 2 * theme.Spacing.xl)
    dialog.resize(width, height)


def fit_to_content(dialog: QWidget, *, width: int | None = None, grow_only: bool = False) -> None:
    """Size *dialog* to the height its content needs at its width (or *width*), bounded by the screen.

    Qt sizes a window from its layout's minimum height at the *hint* width, and a card of wrapped help text needs
    more height than that once the window is any narrower — its rows are then drawn over each other. *grow_only*
    leaves a window that is already tall enough alone (a checklist that fills in after it is shown).
    """
    layout = dialog.layout()
    if layout is None:
        return
    # Remembered, so leaving phone layout can fit the window to its content again at the desk's sizes
    # (:func:`refit_to_content`): fitted while phone layout's larger type was on, its height is the phone's.
    dialog.setProperty(FITS_CONTENT, True)
    layout.activate()
    w = max(width or 0, dialog.sizeHint().width()) if not grow_only else dialog.width()
    h = layout.totalHeightForWidth(w) if layout.hasHeightForWidth() else dialog.sizeHint().height()
    screen = dialog.screen()
    if screen is not None:
        h = min(h, screen.availableGeometry().height() - 2 * theme.Spacing.xl)
    if grow_only and h <= dialog.height():
        return
    dialog.resize(w, max(h, dialog.height()) if grow_only else h)


#: Set on a window :func:`fit_to_content` has sized, so it can be sized to its content again.
FITS_CONTENT = "_awFitsContent"


def refit_to_content(dialog: QWidget) -> bool:
    """Size *dialog* to its content again, at its own width, if it is a window :func:`fit_to_content` sized; ``True``
    if it was. The phone shell calls it after leaving phone layout: a dialog whose rows arrived while phone layout was
    on grew to their height at the phone's type size, and that height is not the desk's (the Storage dialog came back
    888 px tall where its content at the desk needs far less)."""
    layout = dialog.layout()
    if not dialog.property(FITS_CONTENT) or layout is None:
        return False
    # Its width is the window's own (the code's, or the person's): only the height follows the content.
    layout.activate()
    w = dialog.width()
    h = layout.totalHeightForWidth(w) if layout.hasHeightForWidth() else layout.totalSizeHint().height()
    screen = dialog.screen()
    if screen is not None:
        h = min(h, screen.availableGeometry().height() - 2 * theme.Spacing.xl)
    dialog.resize(w, max(h, dialog.minimumHeight()))
    return True


def footer(parent: QWidget, primary: QPushButton | None = None, *others: QWidget) -> QWidget:
    """The foot row: *others* from the left of the right-hand group, *primary* last.

    Returns an :class:`ActionRow` when there is a primary action (so its disabled reason can be set with
    ``setDisabledReason``), else a right-aligned :class:`~widgets.overflow_row.OverflowRow` of *others*: on one line
    at any width, what does not fit in its ⋯ menu, as every other row of buttons is. With no primary, the last of
    *others* is the dialog's way out (Close, Cancel) and never leaves the row — on a phone the window adds no Close
    of its own when the foot has one, so a Close in the ⋯ would leave the way out inside a menu — and a destructive
    button (``variant`` ``"destructive"``) is the first to leave it.
    """
    if primary is not None:
        # The primary is what Enter does (#1385 review row E2). Without a default, Qt gives Enter to the first
        # auto-default button in the focus chain — in Add remote server, *Test SSH* inside the form.
        primary.setDefault(True)
        return ActionRow(primary, parent, others=others)

    row = OverflowRow(parent, right=True)
    row.setObjectName("ActionRow")
    for i, other in enumerate(others):
        button = isinstance(other, QAbstractButton)
        last = i == len(others) - 1
        row.add(other, keep=not button or last,
                overflow_first=button and not last and other.property("variant") == "destructive")
    return row


def option_row(parent: QWidget, box: QCheckBox, detail: str, *, tone: str | None = None) -> QWidget:
    """A checkbox with *detail* in the help role under it, indented to the checkbox's label."""
    row = QWidget(parent)
    lay = QVBoxLayout(row)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    box.setParent(row)
    lay.addWidget(box)
    note = text_roles.help_text(detail, row)
    note.setContentsMargins(theme.Spacing.lg + theme.Spacing.sm, 0, 0, 0)
    if tone:
        text_roles.set_role(note, text_roles.HELP, tone=tone)
    lay.addWidget(note)
    row.detail_label = note              # type: ignore[attr-defined] — read by tests
    return row


def curve_window(parent: QWidget | None, title: str, *, help: str = ""):  # noqa: A002 — the word a reader uses
    """A non-modal window for one matplotlib figure: ``(dialog, figure, canvas)``.

    The title is the page title, the figure sits on a card (its own background is the card's, so it reads as part of
    it) and the figure's toolbar is under it, where the Save button the figure's notes mention lives. The caller
    shows it and wires what it needs.
    """
    from matplotlib.figure import Figure

    # heavy: would load matplotlib, matplotlib.backends, numpy
    from widgets.mpl_toolbar import MplToolbar

    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(820, 520)
    column = frame(dialog, title)
    if help:
        note = text_roles.help_text(help, dialog)
        column.addWidget(note)
    card = Card(parent=dialog)
    fig = Figure(figsize=(7.8, 4.4), dpi=100)
    canvas = make_canvas(fig)
    card.body().addWidget(canvas, 1)
    column.addWidget(card, 1)
    column.addWidget(MplToolbar(canvas, dialog))
    return dialog, fig, canvas

