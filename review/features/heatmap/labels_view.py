"""The Heat Map's row and column names: the **Labels** page of the Appearance tab.

A tick label on the heat map can be renamed by double-clicking it. A double
click is a shortcut nobody finds by looking, and phone layout has none, so the
same rename is a row of the Appearance tab: **Labels** opens a page with one field
per row and per column of the grid, and a field left empty puts the grid's own
label back. Both routes end in :func:`rename_label`.

The page is the inspector's own (``inspector_panels.make_spec_panel``): built
when the row is pressed and deleted when it leaves. Its fields are text specs
(:func:`label_specs`) generated from the grid as it stands when the page is
built, bound on the page's binder (``_heatmap_binder``) to the paths
``heatmap.label.<row|col>.<i>``, which ``controls.HeatmapStore`` reads as the
user's name for that tick and writes through :func:`rename_label`. Every rename
refreshes that binder, so a double-click rename shows in an open page; a grid
whose size changes while the page is open has the page built again where it
stands (:func:`refresh_labels_page`, run after every refresh of the binder).
"""

from __future__ import annotations

import shiboken6
from PySide6.QtWidgets import QFormLayout, QLabel, QVBoxLayout, QWidget

from review.core import inspector_panels
from ui.controls import spec as k
from ui.controls.spec import ControlSpec
from review.features.heatmap.layout_view import (
    _ensure_sidebar_layout, _persist_and_redraw, refresh_heatmap_layout_panel,
    sidebar_layout_or_none,
)

#: The Display row's title, and its page's.
LABELS_TITLE = "Labels"

#: The path prefix the Labels page's fields bind, read and written by ``controls.HeatmapStore``.
LABEL_PATH = "heatmap.label"


def label_specs(kind: str, count: int) -> tuple[ControlSpec, ...]:
    """The Labels page's fields for one axis (*kind* ``"row"`` or ``"col"``) of a grid *count* ticks long: one text
    field per tick, captioned and filled underneath with the tick's number, which an empty field restores."""
    return tuple(ControlSpec(id=f"hm_label_{kind}_{i}", kind=k.TEXT, label=str(i + 1), place=k.appearance("Labels"),
                             bind=f"{LABEL_PATH}.{kind}.{i}", placeholder=str(i + 1))
                 for i in range(count))


def label_path(path: str) -> tuple[str, int] | None:
    """``("row", 0)`` for ``heatmap.label.row.0``; ``None`` for any other path."""
    if not path.startswith(LABEL_PATH + "."):
        return None
    kind, idx = path[len(LABEL_PATH) + 1:].split(".")
    return kind, int(idx)

#: The line at the top of the page.
NOTE = ("Name a row or a column; leave a field empty for the grid's own label. "
        "Double-clicking a label on the heat map renames it too.")

#: What the open page is registered under: ``(page, layout)``, and the ``(rows, cols)`` it was built for.
_PAGE_KEY = "_heatmap_labels_page"
_BUILT_FOR_KEY = "_heatmap_labels_built_for"


def _layout(ctx):
    return _ensure_sidebar_layout(ctx)


def _sidebar_or_none(ctx):
    """The Sidebar layout when it exists. Read, never made: ``_ensure_sidebar_layout`` makes the layout it creates
    the active one, which a read on every refresh of the page's controls must not do."""
    return sidebar_layout_or_none(ctx)


def label_text(ctx, kind: str, idx: int) -> str:
    """The name tick *idx* of that axis carries now (its number when unnamed). A read, so never made
    (:func:`_sidebar_or_none`)."""
    layout = _sidebar_or_none(ctx)
    if layout is None:
        return str(idx + 1)
    labels = list((layout.row_labels if kind == "row" else layout.col_labels) or [])
    return labels[idx] if 0 <= idx < len(labels) else str(idx + 1)


def field_text(ctx, kind: str, idx: int) -> str:
    """What the page's field for tick *idx* shows: the name the tick carries, or nothing for an unnamed tick, so
    what the user typed and what the grid supplies can be told apart (the field reads its number underneath)."""
    layout = _sidebar_or_none(ctx)
    if layout is None:
        return ""
    labels = list((layout.row_labels if kind == "row" else layout.col_labels) or [])
    typed = set((layout.row_labels_typed if kind == "row" else layout.col_labels_typed) or [])
    current = labels[idx] if 0 <= idx < len(labels) else str(idx + 1)
    return current if idx in typed or current != str(idx + 1) else ""


def commit_field(ctx, kind: str, idx: int, text) -> None:
    """A field of the page finished with *text*: rename the tick, unless the text is what it carries already (focus
    left a field nobody changed)."""
    text = str(text or "").strip()
    if (text or str(idx + 1)) == label_text(ctx, kind, idx):
        return
    rename_label(ctx, kind, idx, text)


def rename_label(ctx, kind: str, idx: int, text: str) -> None:
    """Name row or column *idx* *text*; an empty *text* restores its number.

    Records that the name is the user's, which is what makes it outrank the one
    the sample map would compose for the same tick. Without it the rename is a
    control that runs, writes, redraws, and shows the user something else — and
    on an annotated plate that is every rename. An emptied name clears the mark
    along with the name: the tick is back to the grid's own label, which the
    sample map may speak for again.
    """
    layout = _layout(ctx)
    text = str(text).strip()
    count = layout.rows if kind == "row" else layout.cols
    if not 0 <= idx < count:
        return
    labels = list((layout.row_labels if kind == "row" else layout.col_labels) or [])
    while len(labels) < count:                  # pad a list shorter than the grid
        labels.append(str(len(labels) + 1))
    labels[idx] = text or str(idx + 1)
    if kind == "row":
        layout.row_labels = labels
    else:
        layout.col_labels = labels
    layout.mark_label_typed(kind, idx, bool(text))
    _persist_and_redraw(ctx)
    # Re-renders the Layout grid and refreshes the page's binder (``layout_view._refresh_controls``), which holds the
    # Labels page's fields: a rename made by a double click shows in a page that is open.
    refresh_heatmap_layout_panel(ctx)
    button = ctx.widgets.get_or_none("_heatmap_labels_button")
    if button is not None:
        inspector_panels.refresh(button)


def summary(ctx) -> str:
    """``3 named`` when the user has named ticks, else nothing.

    Read, never made (:func:`_sidebar_or_none`): the band re-reads every row's summary on each refresh — each time
    the inspector leaves a page, among others — and a read through ``_ensure_sidebar_layout`` switched the page off
    the layout the user had chosen onto an empty grid."""
    layout = _sidebar_or_none(ctx)
    if layout is None:
        return ""
    named = len(layout.row_labels_typed or []) + len(layout.col_labels_typed or [])
    return f"{named} named" if named else ""


class _FormRows:
    """The rows host of ``render_rows`` over one form: the tick's number in the label column, its field beside it."""

    def __init__(self, parent: QWidget, form: QFormLayout) -> None:
        self._parent, self._form = parent, form

    def add_row(self, caption: str, *widgets: QWidget) -> QWidget:
        (field,) = widgets
        label = QLabel(caption, self._parent)
        label.setBuddy(field)
        self._form.addRow(label, field)
        return label


def _build_page(ctx, page: QWidget, lay: QVBoxLayout) -> None:
    """The page: the note, then a field per row and per column of the grid as it stands, rendered from
    :func:`label_specs` on the page's binder."""
    from ui.controls.build import render_rows

    binder = ctx.widgets.get("_heatmap_binder")
    layout = _layout(ctx)
    note = QLabel(NOTE, page)
    note.setProperty("textRole", "help")
    note.setWordWrap(True)
    lay.addWidget(note)
    for kind, heading, count in (("row", "Rows", layout.rows), ("col", "Columns", layout.cols)):
        head = QLabel(heading, page)
        head.setProperty("textRole", "label")
        lay.addWidget(head)
        block = QWidget(page)
        form = QFormLayout(block)
        form.setContentsMargins(0, 0, 0, 0)
        render_rows(_FormRows(block, form), label_specs(kind, count), binder)
        lay.addWidget(block)
    # Registered before the refresh below, which runs :func:`refresh_labels_page` and must find the page current.
    ctx.widgets.register(_PAGE_KEY, (page, lay))
    ctx.widgets.register(_BUILT_FOR_KEY, (layout.rows, layout.cols))
    binder.refresh()


def refresh_labels_page(ctx) -> None:
    """The grid's size changed: a Labels page that is open has a field per row and column of the old grid, so it is
    built again where it stands (a page pushed over it stays on top). A closed page is built from the grid each time
    its row is pressed, so has nothing to refresh."""
    built = ctx.widgets.get_or_none(_PAGE_KEY)
    if built is None or not (shiboken6.isValid(built[0]) and shiboken6.isValid(built[1])):
        return
    layout = _sidebar_or_none(ctx)
    if layout is None or ctx.widgets.get_or_none(_BUILT_FOR_KEY) == (layout.rows, layout.cols):
        return
    page, lay = built
    while lay.count():
        item = lay.takeAt(0)
        widget = item.widget()
        if widget is not None:
            shiboken6.delete(widget)
    _build_page(ctx, page, lay)
    lay.addStretch(1)                           # as ``inspector_panels`` ends a page it builds


def build_labels_row(ctx, parent: QWidget) -> QWidget:
    """The Appearance tab's **Labels** row; pressing it builds the page of fields."""
    button = inspector_panels.make_spec_panel(
        LABELS_TITLE, parent, lambda page, lay: _build_page(ctx, page, lay), ctx=ctx, tab="appearance",
        summary=lambda: summary(ctx))
    button.setToolTip("Name the heat map's rows and columns")
    ctx.widgets.register("_heatmap_labels_button", button)
    ctx.widgets.get("_heatmap_binder").after_refresh(lambda: refresh_labels_page(ctx))
    return inspector_panels.as_display_row(button)
