"""Faceted placement for the rendered Image Table grid.

Turns the flat rows×cols selector grid into a faceted *small-multiples* layout
that mirrors the builder's nesting: cells that share an outer row/column
dimension value are grouped with tight spacing, groups are separated by a gap,
and each dimension's values are labelled **once** on the top (columns) and left
(rows) axes instead of repeating a full title under every cell. The leftmost
strip carries the outer/group label as a vertical axis (JMP-style facet strip).

Pure-ish: :func:`plan_facets` computes only indices + label text from
``row_dims``/``col_dims`` and the cells' current combo values (no widgets), so it
is unit-testable; :func:`render_facet_chrome` turns a plan into the label widgets
and inter-group spacers. The controller places each cell widget at
``plan.grid_row_of[r]`` / ``plan.grid_col_of[c]``.
"""

from __future__ import annotations

from ui import theme
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QLabel

from review.domain.viewer_state import parse_rc
from review.features.image_browser.image_table.image_compose import OVERLAY_CHAN

import logging
from util.timepoint import label as timepoint_label

_logger = logging.getLogger(__name__)

# ``well_row`` / ``well_col`` are the plate (96-well) virtual dims. They carry no
# render-model cell key of their own — the plate layout composes them into ``well``
# — so they map here to ``well`` and :func:`_cv` derives their per-cell value back
# from that well. Being in this dict is what keeps ``plan_facets`` from filtering
# them out, so the A–H / 1–12 axis headers get laid down.
_DIM_CB = {"well": "well", "channel": "chan",
           "timepoint": "tp", "fov": "fov",
           "well_row": "well", "well_col": "well"}
_DIM_LABEL = {"well": "Well", "channel": "Channel",
              "timepoint": "Timepoint", "fov": "FOV",
              "well_row": "Row", "well_col": "Column"}
_GROUP_GAP = 18          # px gap between facet groups (the non-uniform spacing)
#: Each rendered cell's margin on every side, in px: the host widget the
#: controller builds around a cell's image (``controller._render_cell``'s
#: caller), and what phone layout's fit (``_phone_fit``) spends per column.
CELL_MARGIN_PX = 2
#: The gap between a tile's image and its caption, inside the figure's own grid.
CELL_GAP_PX = 2

# Scoped label styling — muted per-value labels, a subtle strip behind the
# outer/group labels so they read as facet bands. Font sizes come from state
# (Properties sidebar), so the QSS is built per-render from the plan.
_LABEL_PT = 11           # default per-value axis-label font size (px)
_GROUP_PT = 11           # default facet-group band-label font size (px)


def _on_screen(px: int) -> int:
    """A label size from the Properties sidebar, as drawn on screen: times the UI
    scale, like every other font in the window. At the desk that is 1, so the
    number is the user's own; in phone layout the labels grow with the rest of
    the text instead of staying desk-sized among it. The export renderer reads
    the plan's unscaled sizes, so a saved figure is unaffected."""
    return max(1, round(px * theme.ui_scale()))


def _inner_qss(pt: int) -> str:
    return f"color:{theme.Colors.text_secondary}; font-size:{_on_screen(pt)}px;"


def _group_qss(pt: int) -> str:
    return (f"color:{theme.Colors.text_primary}; font-size:{_on_screen(pt)}px;"
            f" font-weight:600; background:{theme.Colors.control};"
            " border-radius:5px; padding:2px 6px;")


def _corner_qss(pt: int) -> str:
    return f"color:{theme.Colors.text_secondary}; font-size:{_on_screen(max(8, pt - 1))}px;"


def _cv(cell, dim: str) -> str:
    if dim in ("well_row", "well_col"):
        # Derived from the composed well token, so the plate axes label as A–H / 1–12
        # even though the cell only stores the resolved ``well`` (e.g. "B05").
        r, c = parse_rc((cell.get("well") or "").strip())
        if dim == "well_row":
            return r or ""
        return str(int(c)) if c else ""
    return (cell.get(_DIM_CB.get(dim, "")) or "").strip()


def _fmt(ctx, dim: str, val: str) -> str:
    if not val:
        return ""
    if dim == "timepoint":
        return timepoint_label(val)
    if dim == "fov":
        return f"FOV:{val}"
    if dim == "channel":
        if val == OVERLAY_CHAN:
            # Overlay collapses the channel axis to one blended entry — label it
            # with the merged channel set (e.g. "GFP+DAPI overlay") instead of the
            # sentinel token.
            from review.features.image_browser.image_table.grid_layout import (
                _axis_dim_values,
            )
            chans = _axis_dim_values(ctx, "channel", collapse_overlay=False)
            joined = "+".join(str(c).upper() for c in chans)
            return f"{joined} overlay" if joined else "overlay"
        from review.data.nanowell_images import display_token

        return display_token(val)
    if dim == "well":
        # Show the well's custom label (Home → Well Labels) instead
        # of its A01-style position when one is defined — matching every plot tab.
        from review.domain.selections_model import well_display_label
        return well_display_label(ctx, str(val))
    return str(val)


class _VLabel(QLabel):
    """A QLabel that paints its text rotated 90° — the left vertical facet axis."""

    def sizeHint(self):
        return super().sizeHint().transposed()

    def minimumSizeHint(self):
        return super().minimumSizeHint().transposed()

    def paintEvent(self, _e):
        p = QPainter(self)
        # Rotate −90° about the centre so the text reads bottom-to-top (the
        # conventional vertical facet-axis orientation).
        p.translate(self.width() / 2.0, self.height() / 2.0)
        p.rotate(-90)
        r = QRect(-self.height() // 2, -self.width() // 2, self.height(), self.width())
        p.drawText(r, int(Qt.AlignCenter), self.text())
        p.end()


class FacetPlan:
    """Placement + labelling derived from the layout's nesting."""

    __slots__ = ("grid_row_of", "grid_col_of", "spacer_rows", "spacer_cols",
                 "top", "left", "corner", "first_row", "first_col", "bottom_row",
                 "bottom_col", "row_gap", "col_gap", "label_pt", "group_pt")

    def __init__(self) -> None:
        self.grid_row_of: list[int] = []
        self.grid_col_of: list[int] = []
        self.spacer_rows: list[int] = []
        self.spacer_cols: list[int] = []
        # (text, grid_row, grid_col, row_span, col_span, is_group)
        self.top: list[tuple[str, int, int, int, int, bool]] = []
        self.left: list[tuple[str, int, int, int, int, bool]] = []
        self.corner: str = ""
        self.first_row = 0
        self.first_col = 0
        # One past the last grid row / column the plan occupies — the extents a
        # renderer needs to size a grid that includes the label and spacer slots.
        self.bottom_row = 0
        self.bottom_col = 0
        self.row_gap = _GROUP_GAP
        self.col_gap = _GROUP_GAP
        self.label_pt = _LABEL_PT
        self.group_pt = _GROUP_PT


def _slots(vals, depth: int, base: int):
    """Grid index of each logical item, inserting a spacer slot between groups
    (items whose outer prefix — all dims but the innermost — changes)."""
    grid_of: list[int] = []
    spacers: list[int] = []
    g = base
    for i in range(len(vals)):
        if i > 0 and depth >= 2 and vals[i][:-1] != vals[i - 1][:-1]:
            spacers.append(g)
            g += 1
        grid_of.append(g)
        g += 1
    return grid_of, spacers, g


def _group_spans(vals, grid_of):
    """Contiguous outer-prefix groups → (prefix_value, grid_start, grid_end)."""
    spans = []
    i = 0
    n = len(vals)
    while i < n:
        j = i
        while j + 1 < n and vals[j + 1][:-1] == vals[i][:-1]:
            j += 1
        spans.append((vals[i][:-1], grid_of[i], grid_of[j]))
        i = j + 1
    return spans


def _axis_vals(cells, index: int, dims, *, along_rows: bool):
    """The axis values for one row (or column), read from the first cell that
    has them rather than from cell 0.

    A deliberately blank cell — plate mode leaves one wherever the plate has no
    such well — used to delete that whole band's axis label, because the label
    was read from position 0 and nowhere else.
    """
    n = len(cells) if not along_rows else len(cells[0] if cells else [])
    for k in range(n):
        cell = cells[index][k] if along_rows else cells[k][index]
        vals = tuple(_cv(cell, d) for d in dims)
        if any(v for v in vals):
            return vals
    cell = cells[index][0] if along_rows else cells[0][index]
    return tuple(_cv(cell, d) for d in dims)


def _disagreeing_columns(cells, col_dims, col_vals) -> set[int]:
    """Which columns the single header strip is not true of.

    There is one column-header strip for the whole grid, and in the wrapped
    ("banded") layout the columns of the second band mean something different
    from the columns of the first — six timepoints wrapped at three put T4–T6
    directly beneath a header that reads T1–T3. Labelling those anyway is worse
    than not labelling them: a reader has no way to tell a stale header from a
    true one.

    Per column, not per grid. The first version answered one all-or-nothing
    question about the whole layout, so a single right-click per-cell override
    — a supported feature — silently removed *every* column label on an
    otherwise perfectly ordinary grid.
    """
    bad: set[int] = set()
    for r in range(1, len(cells)):
        row = cells[r]
        for c in range(len(col_vals)):
            if c >= len(row) or row[c] is None:
                continue
            vals = tuple(_cv(row[c], d) for d in col_dims)
            if not any(v for v in vals):
                continue
            if vals != col_vals[c]:
                bad.add(c)
    return bad


def plan_facets(ctx, cells) -> FacetPlan | None:
    """Compute the faceted placement, or None when there's nothing to lay out."""
    st = ctx.state.image_table
    row_dims = [d for d in (getattr(st, "row_dims", None) or []) if d in _DIM_CB]
    col_dims = [d for d in (getattr(st, "col_dims", None) or []) if d in _DIM_CB]
    nrows = len(cells)
    ncols = len(cells[0]) if cells and cells[0] else 0
    if not nrows or not ncols:
        return None

    tl, rl = len(col_dims), len(row_dims)
    row_vals = [_axis_vals(cells, r, row_dims, along_rows=True) for r in range(nrows)]
    col_vals = [_axis_vals(cells, c, col_dims, along_rows=False) for c in range(ncols)]

    grid_row_of, spacer_rows, next_row = _slots(row_vals, rl, tl)
    grid_col_of, spacer_cols, next_col = _slots(col_vals, tl, rl)

    plan = FacetPlan()
    plan.grid_row_of, plan.grid_col_of = grid_row_of, grid_col_of
    plan.spacer_rows, plan.spacer_cols = spacer_rows, spacer_cols
    plan.first_row, plan.first_col = tl, rl
    plan.bottom_row, plan.bottom_col = next_row, next_col
    plan.row_gap = max(0, int(getattr(st, "row_group_gap", _GROUP_GAP)))
    plan.col_gap = max(0, int(getattr(st, "col_group_gap", _GROUP_GAP)))
    plan.label_pt = max(6, int(getattr(st, "label_font_pt", _LABEL_PT)))
    plan.group_pt = max(6, int(getattr(st, "group_font_pt", _GROUP_PT)))

    # Column axis (top): inner value per column, outer group spanning its
    # columns — but only when the strip is true of every row. See
    # ``_disagreeing_columns``.
    stale_cols = _disagreeing_columns(cells, col_dims, col_vals) if tl >= 1 else set()
    if stale_cols:
        _logger.warning(
            "Image Table: %d column(s) hold different values in different rows "
            "of this layout, so one header strip cannot describe them — those "
            "labels are omitted rather than shown stale.", len(stale_cols),
        )
    if tl >= 1:
        for c in range(ncols):
            if c in stale_cols:
                continue
            plan.top.append((_fmt(ctx, col_dims[-1], col_vals[c][-1]),
                             tl - 1, grid_col_of[c], 1, 1, False))
    if tl >= 2:
        # Per span, not per grid — the same correction the inner labels needed.
        # Dropping every group prefix because one column disagrees reproduces
        # the all-or-nothing defect one level up, and a group whose columns all
        # agree is describable whatever its neighbours do.
        for prefix, gs, ge in _group_spans(col_vals, grid_col_of):
            span_cols = {c for c in range(ncols) if gs <= grid_col_of[c] <= ge}
            if span_cols & stale_cols:
                continue
            plan.top.append((_fmt(ctx, col_dims[0], prefix[0]),
                             0, gs, 1, ge - gs + 1, True))

    # Row axis (left): inner value per row, outer group as a vertical strip.
    if rl >= 1:
        for r in range(nrows):
            plan.left.append((_fmt(ctx, row_dims[-1], row_vals[r][-1]),
                              grid_row_of[r], rl - 1, 1, 1, False))
    if rl >= 2:
        for prefix, gs, ge in _group_spans(row_vals, grid_row_of):
            plan.left.append((_fmt(ctx, row_dims[0], prefix[0]),
                              gs, 0, ge - gs + 1, 1, True))

    # Corner: the dimensions pinned off both axes (constant for every cell). In
    # plate mode ``well`` varies per cell (composed from the row/col axes), so it's
    # not a fixed corner value even though the literal "well" dim isn't on an axis.
    plate = bool({"well_row", "well_col"} & (set(row_dims) | set(col_dims)))
    # A grid of nothing but nanowell frames shows whole wells, so a field held
    # fixed names nothing the reader sees.
    from review.data.nanowell_images import is_nanowell_frame

    whole_wells = all(is_nanowell_frame(cell.get("chan")) for row in cells for cell in row if cell.get("chan"))
    fixed = []
    for dim in ("well", "timepoint", "fov"):
        if plate and dim == "well":
            continue
        if whole_wells and dim == "fov":
            continue
        if dim not in row_dims and dim not in col_dims:
            v = _cv(cells[0][0], dim)
            if v:
                fixed.append(_fmt(ctx, dim, v))
    plan.corner = "  ·  ".join(fixed)
    return plan


def _left_label(text: str, is_group: bool, plan: FacetPlan) -> QLabel:
    """A row label as the grid shows it: a vertical facet band for a group, a
    muted per-value label otherwise."""
    if is_group:
        lbl = _VLabel(text)
        lbl.setStyleSheet(_group_qss(plan.group_pt))
    else:
        lbl = QLabel(text)
        lbl.setStyleSheet(_inner_qss(plan.label_pt))
    lbl.setAlignment(Qt.AlignCenter)
    return lbl


def _corner_label(plan: FacetPlan) -> QLabel:
    """The corner over the row labels: the values the layout holds fixed."""
    c = QLabel(plan.corner)
    c.setStyleSheet(_corner_qss(plan.label_pt))
    c.setAlignment(Qt.AlignCenter)
    return c


def label_columns_width(plan: FacetPlan, spacing: int) -> int:
    """The width the row-label columns of *plan* take in a grid whose
    horizontal spacing is *spacing*, each column's spacing included.

    Measured off the labels :func:`render_facet_chrome` builds — the same
    factories, so their fonts, padding and rotation — rather than estimated
    beside them: a grid sizes a column to its widest label's size hint, and
    that hint is what is summed here. The corner spans the label columns, so
    they are at least as wide as it is.
    """
    widths: dict[int, int] = {}
    for text, _gr, gc, _rs, _cs, is_group in plan.left:
        if not text:
            continue
        lbl = _left_label(text, is_group, plan)
        lbl.ensurePolished()
        widths[gc] = max(widths.get(gc, 0), lbl.sizeHint().width())
        lbl.deleteLater()
    total = sum(w + spacing for w in widths.values())
    if plan.corner:
        c = _corner_label(plan)
        c.ensurePolished()
        total = max(total, c.sizeHint().width() + spacing)
        c.deleteLater()
    return total


def render_facet_chrome(grid, plan: FacetPlan) -> None:
    """Add the axis labels + inter-group spacers described by *plan* to *grid*."""
    inner_qss, group_qss = _inner_qss(plan.label_pt), _group_qss(plan.group_pt)
    for text, gr, gc, rs, cs, is_group in plan.top:
        if not text:
            continue
        lbl = QLabel(text)
        lbl.setAlignment(Qt.AlignCenter | Qt.AlignBottom)
        lbl.setStyleSheet(group_qss if is_group else inner_qss)
        grid.addWidget(lbl, gr, gc, rs, cs)

    for text, gr, gc, rs, cs, is_group in plan.left:
        if not text:
            continue
        grid.addWidget(_left_label(text, is_group, plan), gr, gc, rs, cs)

    if plan.corner and plan.first_row and plan.first_col:
        grid.addWidget(_corner_label(plan), 0, 0, plan.first_row, plan.first_col)

    for sr in plan.spacer_rows:
        grid.setRowMinimumHeight(sr, plan.row_gap)
    for sc in plan.spacer_cols:
        grid.setColumnMinimumWidth(sc, plan.col_gap)
