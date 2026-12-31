"""The Segmentation page's (Review image's) controls as specs (``ui.controls``): the image *Stage* on its Data page and
the three overlay switches on its Display page.

What each control is is written here once; ``panel_view.build_review_image_panel`` renders the specs into their homes
and one :class:`ui.controls.binding.Binder` keeps them on ``ReviewImageState``. :class:`ReviewImageStore` maps a path
onto that state; a write redraws the image through the renderer's own entry points.

Not specs, because the value is no state path or no kind is made for it: the Channel, FOV and Timepoint pickers (the
renderer offers their values from the plate and reads them back by text), the ON threshold stepper, and the zoom and editing tools under the image. The brightness range page and the colour swatches are adopted (:data:`LUT`, :data:`COLORS`).
"""

from __future__ import annotations

from typing import Any

from review.core.lazy import lazy as _lazy
from review.data.volume_mask import is_volume, look_only as _shown_look_only
from review.domain.z_view import BINARY_LOOK_ONLY, STAGE_LOOK_ONLY_TIP, STAGE_NAMES, look_only_reason
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

# Bound lazily: this module is only ever imported by the Segmentation panel, which keeps ``image_browser`` deletable.
_RI_RENDER = "review.features.image_browser.review_image.display_view"
set_review_image_source = _lazy(_RI_RENDER, "set_review_image_source")
refresh_review_image_ctx = _lazy(_RI_RENDER, "refresh_review_image_ctx")
review_image_auto_lut = _lazy(_RI_RENDER, "review_image_auto_lut")
review_image_set_lut = _lazy(_RI_RENDER, "review_image_set_lut")
review_image_set_color = _lazy(_RI_RENDER, "review_image_set_color")
reset_review_image_colors = _lazy(_RI_RENDER, "reset_review_image_colors")
_SIDE_VIEWS = "review.features.image_browser.review_image._side_views_page"
side_views_follow_changed = _lazy(_SIDE_VIEWS, "follow_changed")

#: ``image_source`` value → what the Stage control and its row read.
STAGES = dict(STAGE_NAMES)

STAGE_TIP = (
    "Image stage shown:\n"
    "• Raw — unprocessed fluorescence.\n"
    "• Flat-field — raw with only the selected flat-field applied "
    "(recomputed live), before any background/top-hat. 'basic' flat-field "
    "is approximated from the current well.\n"
    "• Corrected — the saved final image (flat-field + background)."
)
BINARY_TIP = (
    "Binary mask: cells above the active threshold are drawn white,\n"
    "cells below are drawn black, on a black background.\n"
    "Uses the same gating as the bar plots, filtered to the\n"
    "displayed FOV/timepoint."
)
LAYERS_TIP = (
    "Color each excluded cell by the layer that removed it — you\n"
    "deleted it, the debris gate, the crop, the scatter gates, the\n"
    "run's field verdict, or the focus cut. The color key appears\n"
    "under the picture, listing only the layers this field actually\n"
    "has cells for.\n"
    "\n"
    "Inclusion is the AND of all six, so a cell can fail more than one.\n"
    "An outline can only be one color, so it shows the first — hover a\n"
    "cell to read every layer that dropped it. That also means clicking\n"
    "a cell back in CANNOT restore one a verdict column removed —\n"
    "raise the threshold, or turn that layer off, instead.\n"
    "\n"
    "Works in Binary mask mode too."
)

#: The three overlay colours, as ``ReviewImageState`` fields (the ones the drawing reads).
COLOR_PATHS = ("review_image.boundary_color", "review_image.selected_color", "review_image.tint_color")

_FIELDS = ("image_source", "show_outline", "binary_mask", "show_exclusion_layers", "side_follow", "side_views")

#: The tip of the band's *Follow selected cell* box (side views).
FOLLOW_TIP = "Put the crosshair on the cell you select (a click in the Cell Browser, a plot or the table)."


class ReviewImageStore:
    """The Segmentation page's state as paths."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def st(self):
        return self.ctx.state.review_image

    def read(self, path: str) -> Any | None:
        if path == "review_image.lut":
            # The active channel's saved range, as it is: the page formats it (``format_number``, six significant
            # digits), so a float image shows 0.02 and 0.85, not 0 and 1.
            chan = str(self.ctx.state.channel.active_image_channel or "").lower()
            saved = self.ctx.state.image_view.lut_by_channel.get(chan)
            return (None, None) if saved is None else (float(saved[0]), float(saved[1]))
        if path in COLOR_PATHS:
            from PySide6.QtGui import QColor

            return QColor(*getattr(self.st, path.split(".", 1)[1])).name()   # ``#rrggbb``, what a swatch holds
        field = path.split(".", 1)[1]
        if not path.startswith("review_image.") or field not in _FIELDS:
            raise KeyError(path)
        value = getattr(self.st, field)
        return str(value) if field == "image_source" else bool(value)

    def write(self, path: str, value) -> None:
        if path == "review_image.lut":
            low, high = value
            if low is None and high is None:
                review_image_auto_lut(self.ctx)             # Auto: fit the range to the image on screen
            else:
                review_image_set_lut(self.ctx, low, high)
            return
        if path in COLOR_PATHS:
            from PySide6.QtGui import QColor

            colour = QColor(value)
            if colour.isValid():
                review_image_set_color(self.ctx, path.split(".", 1)[1].removesuffix("_color"),
                                       (colour.red(), colour.green(), colour.blue()))
            return
        field = path.split(".", 1)[1]
        if not path.startswith("review_image.") or field not in _FIELDS:
            raise KeyError(path)
        if field == "image_source":
            set_review_image_source(self.ctx, value)       # also drops the stage's stale brightness and redraws
            return
        if field == "side_views":
            raise KeyError(path)                           # read-only: the Side views button owns it
        if field == "side_follow":
            side_views_follow_changed(self.ctx, bool(value))    # the crosshair is put on the focused cell again
            return
        setattr(self.st, field, bool(value))
        self.st.preserve_view_on_refresh = True
        refresh_review_image_ctx(self.ctx)

    def reset_colors(self) -> None:
        """The Reset colors action: boundary, selected and tint back to their defaults."""
        reset_review_image_colors(self.ctx)

    def stage_summary(self) -> str:
        return STAGES.get(str(self.st.image_source), "")


#: The Brightness page's range (``widgets.range_page.RangePage``, adopted): the active channel's display range as
#: ``(low, high)``, ``(None, None)`` for Auto. Not in :data:`SPECS`: the page is built when its row is pressed.
LUT = ControlSpec(id="lut", kind=k.RANGE, label="Brightness", place=k.appearance("Brightness"),
                  bind="review_image.lut", label_hidden="the range page carries the channel's caption and its fields")

#: The Colors page: a swatch for each of the three overlay colours (``widgets.color_mark.ColorButton``, adopted; a press
#: opens the colour page) and Reset colors, which puts the three back. Not in :data:`SPECS`: the page is built when its row
#: is pressed.
COLORS: tuple[ControlSpec, ...] = tuple(
    ControlSpec(id=f"color_{which}", kind=k.TEXT, label=label, place=k.appearance("Colors"),
                bind=f"review_image.{which}_color", tooltip=tip, label_hidden="the row's own word names it")
    for which, label, tip in (
        ("boundary", "Boundary", "Color used for included cell boundaries."),
        ("selected", "Selected", "Color used for the selected cell highlight."),
        ("tint", "Tint", "Tints the grayscale fluorescence image. White (default) "
                         "leaves it pure grayscale; pick a color to multiply each\n"
                         "channel by the chosen RGB.")))
RESET_COLORS = ControlSpec(id="reset_colors", kind=k.ACTION, label="Reset colors", place=k.appearance("Colors"),
                           button=k.DEFAULT, on_press=lambda s: s.reset_colors())

def _look_only(store) -> bool:
    """Whether the shown Z view is a plane or a projection rather than the measured image."""
    return _shown_look_only(store.ctx)


def stage_options(store) -> list[Option]:
    """The Stage's entries: while the view is a plane or a projection only Raw can be chosen, and Flat-field and Corrected
    stay in the list, greyed, with the reason (nothing is hidden). A whole-volume dataset has a corrected image
    for every measured plane, so its Stage is free in every view and nothing is greyed."""
    look_only = _look_only(store) and not is_volume(store.ctx)
    return [Option(key, label, enabled=not (look_only and key != "raw"),
                   tip=STAGE_LOOK_ONLY_TIP if look_only and key != "raw" else "")
            for key, label in STAGES.items()]


def binary_disabled(store) -> str | None:
    """Why the binary render cannot be switched on now, or ``None``."""
    return look_only_reason(BINARY_LOOK_ONLY, volume=is_volume(store.ctx)) if _look_only(store) else None


def side_views_on(store) -> bool:
    """Whether the side views are shown (the box is offered only then)."""
    return bool(store.read("review_image.side_views"))


SPECS: tuple[ControlSpec, ...] = (
    # Which image is shown — like the Channel, FOV and Timepoint beside it — not how it is drawn, so it is a Data page
    # (``Stage: Corrected ›``). The page is titled for it, so the control carries no caption of its own.
    ControlSpec(id="stage", kind=k.SEGMENTED, label="Stage", place=k.data("Stage"), bind="review_image.image_source",
                options=stage_options, tooltip=STAGE_TIP,
                label_hidden="the page is titled Stage"),
    # Three settings of the picture, each acting at once: switches named for what is true when on.
    ControlSpec(id="outline", kind=k.SWITCH, label="Show outlines", place=k.appearance("Overlays"),
                bind="review_image.show_outline"),
    ControlSpec(id="binary", kind=k.SWITCH, label="Show as a binary mask", place=k.appearance("Overlays"),
                bind="review_image.binary_mask", tooltip=BINARY_TIP,
                disabled=binary_disabled),
    # "Why was this cell removed" — the one surface in the app that answers it.
    ControlSpec(id="layers", kind=k.SWITCH, label="Show why cells were removed", place=k.appearance("Overlays"),
                bind="review_image.show_exclusion_layers", tooltip=LAYERS_TIP),
    # Side views: whether the crosshair follows the selected cell. In the band, offered only while the side views are shown.
    ControlSpec(id="side_follow", registry="_review_image_side_follow", kind=k.CHECKBOX, label="Follow selected cell",
                place=k.band(), bind="review_image.side_follow", tooltip=FOLLOW_TIP, visible=side_views_on),
)
