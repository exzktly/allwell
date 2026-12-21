"""The Cell Browser's display controls as specs (``ui.controls``): Image (which stage the crops are cut from) and Per
page on its band, Boundaries and Spot counts on its Display page, and *Load next* and *Inspect cell* beside Generate.

*Inspect cell* opens the focused cell in the Cell Inspector (service ``cell_inspector.open``). It is shown only on a
whole-volume dataset with a cell focused, and not at all in a build without the Cell Inspector. It is the gallery's visible
way in: a tile's right-click menu offers the same, but a phone (a remote-desktop viewer) reaches a right-click only by a
gesture nothing on screen announces. On a phone the band is the ⚙ Controls sheet, so the command is there.

The display controls are *staged*: they change nothing on screen until Generate re-composites the gallery, so each is
bound to a ``want_*`` field of ``CellBrowserState`` and :func:`controller.apply_filters` copies them to the settings the
gallery was drawn with (``show_boundaries``, ``use_tophat``, ``label_spot_count``, ``page_size``). A page loaded with
*Load next* is drawn with the applied settings, never a staged one that Generate has not yet applied.

Not specs: the per-channel chips (rebuilt for each dataset's channels), the Brightness page's range rows and colour
swatches, and Generate, the page's primary action (a primary is refused outside a foot row, ``render_actions``).
"""

from __future__ import annotations

from typing import Any

from review.features.image_browser.cell_browser import controller as ctl
from review.features.image_browser.cell_browser.collect import cell_browser_channels
from ui import theme
from widgets.lut_cmaps import resolve_channel_tint
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option
from review.features.image_browser.cell_browser.tiles_compute import CENTRE, PLANES, SIDE, TILE_MODES

SOURCE_TIP = ("Image stage cropped for each cell:\n"
              "• Raw — unprocessed fluorescence.\n"
              "• Corrected — top-hat / background-subtracted image.")
SPOT_TIP = ("Label each cell with the active channel's smFISH spot count "
            "(its <channel>_smfish_count). Sort by that metric to rank cells by count.")
TILES_TIP = "What each cell's tile shows. Applied on Generate."
LOADING = "The next page is loading."
INSPECT_CELL = "Inspect cell"
INSPECT_TIP = "Open the focused cell in the 3-D inspector: its cuts, its surface and its area on each plane."
NOTHING_MORE = "Every cell that matched is already shown."

_FIELDS = {"cell_browser.boundaries": "want_boundaries", "cell_browser.spot_counts": "want_spot_counts",
           "cell_browser.page_size": "want_page_size", "cell_browser.tile_mode": "want_tile_mode"}


def page_size_text(value) -> str:
    return "" if value is None else str(int(value))


def page_size_from_text(text: str) -> int | None:
    """The page size a field's text names (``50``, ``50.0``), or ``None`` for text that names none, which leaves the
    staged size as it was."""
    try:
        return max(1, int(float((text or "").strip())))
    except (TypeError, ValueError):
        return None


class CellBrowserStore:
    """The Cell Browser's staged display settings as paths."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return self.ctx.runtime.cell_browser.state

    def read(self, path: str) -> Any | None:
        if path.startswith(("cell_browser.lut.", "cell_browser.tint.")):
            return self._channel_value(path)
        if path == "cell_browser.source":
            return "corrected" if self.st.want_tophat else "raw"
        field = _FIELDS.get(path)
        if field is None:
            raise KeyError(path)
        return getattr(self.st, field)

    def is_volume(self) -> bool:
        from review.data.volume_mask import is_volume

        return is_volume(self.ctx)

    def _channel_value(self, path: str) -> Any | None:
        """A channel's shared display range (``(low, high)``, ``(None, None)`` for Auto) or its colour as ``#rrggbb``."""
        from PySide6.QtGui import QColor

        kind, _dot, channel = path.removeprefix("cell_browser.").partition(".")
        iv = getattr(self.ctx.state, "image_view", None)
        if kind == "lut":
            lut = iv.get_lut(channel) if iv is not None else None
            return (None, None) if lut is None else (lut[0], lut[1])
        channels = cell_browser_channels(self.ctx)
        index = channels.index(channel) if channel in channels else 0
        return QColor(*_cb_effective_tint(iv, channel, index)).name()

    def write(self, path: str, value) -> None:
        if path.startswith("cell_browser.lut."):
            low, high = value
            _apply_cell_browser_lut(self.ctx, path.rpartition(".")[2], _cb_fmt(low), _cb_fmt(high))
            return
        if path.startswith("cell_browser.tint."):
            from PySide6.QtGui import QColor

            iv = getattr(self.ctx.state, "image_view", None)
            colour = QColor(value)
            if iv is not None and colour.isValid():
                iv.set_tint(path.rpartition(".")[2], (colour.red(), colour.green(), colour.blue()))
            return
        if path == "cell_browser.source":
            self.st.want_tophat = value == "corrected"
            return
        field = _FIELDS.get(path)
        if field is None:
            raise KeyError(path)
        if field == "want_tile_mode":
            if value in TILE_MODES:
                self.st.want_tile_mode = str(value)
            return
        if field == "want_page_size":
            if value is not None:
                self.st.want_page_size = int(value)
            return
        setattr(self.st, field, bool(value))

    def load_next(self) -> None:
        ctl.load_next_page(self.ctx)

    def inspect_cell(self) -> None:
        """Open the focused cell in the Cell Inspector."""
        from review.core.cell_focus import focused_cell

        cell = focused_cell(self.ctx)
        if cell is not None:
            self.ctx.features.query("cell_inspector.open", self.ctx, cell, default=False)


def _can_inspect_focused(s: CellBrowserStore) -> bool:
    """A cell is focused and the open dataset is one the Cell Inspector draws (a whole volume, in a build that has it)."""
    from review.core.cell_focus import focused_cell

    return focused_cell(s.ctx) is not None and bool(
        s.ctx.features.query("cell_inspector.can_inspect", s.ctx, default=False))


def _load_next_disabled(s: CellBrowserStore) -> str | None:
    if s.st.loading_page:
        return LOADING
    return None if s.st.remaining > 0 else NOTHING_MORE


SPECS: tuple[ControlSpec, ...] = (
    # Labelled "Image", not "Source": the sidebar's Source menu already chooses which *cells* are shown. It chooses
    # which image is shown, not how it is drawn, so it is a band control beside Channels — the Data side of the split.
    ControlSpec(id="image", kind=k.SEGMENTED, label="Image", place=k.band(), bind="cell_browser.source",
                options=(Option("raw", "Raw"), Option("corrected", "Corrected")), tooltip=SOURCE_TIP,
                registry="_cell_browser_source_seg"),
    # Which picture of the cell a tile is. A whole-volume dataset only: for 2-D images the choice has one meaning, so it is not
    # offered. Staged with its siblings: tiles change when Generate is pressed.
    ControlSpec(id="tile_mode", kind=k.CHOICE, label="Tiles show", place=k.band(), bind="cell_browser.tile_mode",
                options=(Option(CENTRE, "Centre plane"), Option(PLANES, "Planes strip"), Option(SIDE, "Side view")),
                tooltip=TILES_TIP, visible=lambda s: s.is_volume(), compact=True, registry="_cell_browser_tiles_show"),
    ControlSpec(id="page_size", kind=k.TEXT, label="Per page", place=k.band(), bind="cell_browser.page_size",
                to_text=page_size_text, from_text=page_size_from_text, max_width=theme.Metrics.num_field_w,
                registry="_cell_browser_pagesize_edit"),
    # Staged like the other display controls — applied on Generate — so checkboxes, not switches.
    ControlSpec(id="boundaries", kind=k.CHECKBOX, label="Boundaries", place=k.appearance("Cells"),
                bind="cell_browser.boundaries", registry="_cell_browser_boundary_cb"),
    ControlSpec(id="spot_counts", kind=k.CHECKBOX, label="Spot counts", place=k.appearance("Cells"),
                bind="cell_browser.spot_counts", tooltip=SPOT_TIP, registry="_cell_browser_label_spot_cb"),
    ControlSpec(id="load_next", kind=k.ACTION, label="Load next", place=k.band(), button=k.DEFAULT,
                on_press=lambda s: s.load_next(), disabled=_load_next_disabled,
                registry="_cell_browser_load_more_btn"),
    ControlSpec(id="inspect_cell", kind=k.ACTION, label=INSPECT_CELL, place=k.band(), button=k.DEFAULT,
                on_press=lambda s: s.inspect_cell(), visible=_can_inspect_focused, tooltip=INSPECT_TIP,
                registry="_cell_browser_inspect_btn"),
)


def channel_specs(channel: str) -> tuple[ControlSpec, ControlSpec]:
    """The range and the colour of one channel on the Brightness page: the range page (min, max, Auto, Reset: its own
    component, adopted) over the shared per-channel display LUT, and the swatch over the staged tint."""
    place = k.appearance("Brightness")
    lut = ControlSpec(id=f"cb_lut_{channel}", kind=k.RANGE, label=f"{channel} brightness", place=place,
                      bind=f"cell_browser.lut.{channel}", label_hidden="the range page carries the channel's caption")
    tint = ControlSpec(id=f"cb_tint_{channel}", kind=k.TEXT, label=f"{channel} color", place=place,
                       bind=f"cell_browser.tint.{channel}", tooltip="Display color for this channel. Applied on Generate.",
                       label_hidden="the row's own word, color, names it")
    return lut, tint


# ── the shared LUT and tint the store reads and writes (the page re-reads them through these) ──

def _cb_num(text) -> float | None:
    """Parse a LUT field → float, or None for blank / 'auto' / unparseable."""
    text = (text or "").strip().lower()
    if not text or text == "auto":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _cb_fmt(v) -> str:
    """Format a LUT bound for a field; blank for None."""
    if v is None:
        return ""
    return f"{v:g}"


def _apply_cell_browser_lut(ctx, channel: str, lo_text: str, hi_text: str) -> None:
    """Write a channel's bounds into the shared LUT (or clear → auto).

    Staged only: the gallery re-composites on the next Generate, not on edit."""
    iv = getattr(ctx.state, "image_view", None)
    if iv is None:
        return
    lo, hi = _cb_num(lo_text), _cb_num(hi_text)
    if lo is not None and hi is not None and hi > lo:
        iv.set_lut(channel, lo, hi)
    else:
        iv.lut_by_channel.pop(str(channel).strip().lower(), None)  # back to auto


def _cb_effective_tint(iv, channel: str, index: int):
    """The ``(r, g, b)`` 0–255 colour shown for a channel: override, else the
    default per-index palette colour."""
    override = iv.get_tint(channel) if iv is not None else None
    if override is not None:
        return tuple(int(c) for c in override)
    r, g, b = resolve_channel_tint(channel, index, None)  # 0..1 default
    return (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))
