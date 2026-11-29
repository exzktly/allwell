"""The Cell Browser's display controls as specs (``ui.controls``): Image (which stage the crops are cut from) and Per
page on its band, Boundaries and Spot counts on its Display page, and *Load next* beside Generate.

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
from ui import theme
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

SOURCE_TIP = ("Image stage cropped for each cell:\n"
              "• Raw — unprocessed fluorescence.\n"
              "• Corrected — top-hat / background-subtracted image.")
SPOT_TIP = ("Label each cell with the active channel's smFISH spot count "
            "(its <channel>_smfish_count). Sort by that metric to rank cells by count.")
LOADING = "The next page is loading."
NOTHING_MORE = "Every cell that matched is already shown."

_FIELDS = {"cell_browser.boundaries": "want_boundaries", "cell_browser.spot_counts": "want_spot_counts",
           "cell_browser.page_size": "want_page_size"}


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
        if path == "cell_browser.source":
            return "corrected" if self.st.want_tophat else "raw"
        field = _FIELDS.get(path)
        if field is None:
            raise KeyError(path)
        return getattr(self.st, field)

    def write(self, path: str, value) -> None:
        if path == "cell_browser.source":
            self.st.want_tophat = value == "corrected"
            return
        field = _FIELDS.get(path)
        if field is None:
            raise KeyError(path)
        if field == "want_page_size":
            if value is not None:
                self.st.want_page_size = int(value)
            return
        setattr(self.st, field, bool(value))

    def load_next(self) -> None:
        ctl.load_next_page(self.ctx)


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
)
