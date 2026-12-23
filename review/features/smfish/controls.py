"""The smFISH page's controls as specs (``ui.controls``): Channel, FOV, Timepoint and Threshold on its band, and the LUT
range and Show overlays on its Display page.

What each control is is written here once; ``tab_view.build_smfish_tab`` renders the specs into their homes and one
:class:`ui.controls.binding.Binder` (``_smfish_binder``) keeps them on ``SmfishState``. :class:`SmfishStore` is the
only place that knows how a path maps onto it; after a write it runs the page's own handler for that control (the
frame reloads, the preview redraws), handed in by the builder because the handlers are the tab's. The lists the page
offers (the channels the run produced, the FOVs and timepoints of the chosen channel's archive) are state the page
fills when the dataset or the channel changes, and every reader — the scan, the loader, the preview, Apply global
threshold — asks :func:`selected` rather than a widget.

Still built by hand: the Display page's **This frame CDF** command and the status row.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ui import theme
from ui.controls import spec as k
from ui.controls.binding import Binder
from ui.controls.spec import ControlSpec, Option

#: ``path -> options field`` for the lists the page fills.
_LISTS = {"smfish.channel": "channel_options", "smfish.fov": "fov_options", "smfish.timepoint": "tp_options"}
#: ``path -> state field``.
_FIELDS = {"smfish.channel": "channel", "smfish.fov": "fov", "smfish.timepoint": "timepoint",
           "smfish.threshold": "threshold", "smfish.lut_min": "lut_min", "smfish.lut_max": "lut_max",
           "smfish.show_overlays": "show_overlays"}
THRESHOLD_W = 90


def selected(ctx, field: str) -> str:
    """The Channel, FOV or Timepoint (``field`` is ``"channel"``, ``"fov"`` or ``"timepoint"``) the page shows: the
    stored one while it is on offer, else the first on offer, else ``""``."""
    st = ctx.state.smfish
    options = list(getattr(st, {"channel": "channel_options", "fov": "fov_options", "timepoint": "tp_options"}[field]) or ())
    value = getattr(st, field)
    return value if value in options else (options[0] if options else "")


class SmfishStore:
    """The smFISH page's state as paths."""

    def __init__(self, ctx, handlers: dict[str, Callable] | None = None) -> None:
        self.ctx = ctx
        self.handlers = handlers or {}

    @property
    def st(self):
        return self.ctx.state.smfish

    def read(self, path: str) -> Any | None:
        if path in _LISTS:
            return selected(self.ctx, _FIELDS[path])
        if path == "smfish.show_overlays":
            return bool(self.st.show_overlays)
        if path in _FIELDS:
            return str(getattr(self.st, _FIELDS[path]) or "")
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        setattr(self.st, _FIELDS[path], bool(value) if path == "smfish.show_overlays" else str(value or ""))
        handler = self.handlers.get(path)
        if handler is not None:
            handler(self.ctx)


def _off(s: SmfishStore) -> str | None:
    """Why the page's controls are greyed (``SmfishState.controls_off``), or ``None``."""
    return s.st.controls_off or None


#: Why the spot tools are off while the page shows the input image rather than the measured one (§6.4 rule 3).
SPOTS_OFF = "Switch Show to As measured to count spots."


def _unmeasured_off(s: SmfishStore) -> str | None:
    """Why a control that counts or draws spots is greyed while the page shows an unmeasured image, else ``None``."""
    return SPOTS_OFF if s.st.looking_at_input else None


def _spots_off(s: SmfishStore) -> str | None:
    """The same, for a control that is also greyed when the page has no smFISH data (``_off`` first)."""
    return _off(s) or _unmeasured_off(s)


def _options(path: str):
    field = _LISTS[path]
    return lambda s: [Option(v, v) for v in (getattr(s.st, field) or ())]


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="channel", kind=k.CHOICE, label="Channel", place=k.band(), bind="smfish.channel",
                options=_options("smfish.channel"), disabled=_off, registry="_smfish_channel_cb"),
    ControlSpec(id="fov", kind=k.CHOICE, label="FOV", place=k.band(), bind="smfish.fov",
                options=_options("smfish.fov"), disabled=_off, compact=True, registry="_smfish_fov_cb"),
    ControlSpec(id="timepoint", kind=k.CHOICE, label="Timepoint", place=k.band(), bind="smfish.timepoint",
                options=_options("smfish.timepoint"), disabled=_off, compact=True, registry="_smfish_tp_cb"),
    # The box's text, committed on Enter or leaving it: the preview redraws against it, and a box that is not a number
    # keeps the last one that was (``tab_view._smfish_get_threshold``), saying so on the status line.
    ControlSpec(id="threshold", kind=k.TEXT, label="Threshold", place=k.band(), bind="smfish.threshold",
                disabled=_spots_off, max_width=THRESHOLD_W, trailing=True, registry="_smfish_threshold_edit",
                extra={"sample": "1750"}),
    # The band's two commands, in its action zone: Apply global threshold writes the box's value into every well's counts
    # (and persists it for the channel); Refresh redraws the preview.
    ControlSpec(id="apply", kind=k.ACTION, label="Apply global threshold", place=k.band(), button=k.DEFAULT,
                disabled=_unmeasured_off,
                on_press=lambda s: s.handlers["smfish.apply"](s.ctx), registry="_smfish_apply_btn"),
    ControlSpec(id="refresh", kind=k.ACTION, label="Refresh", place=k.band(), button=k.DEFAULT,
                on_press=lambda s: s.handlers["smfish.refresh"](s.ctx), registry="_smfish_refresh_btn"),
    # How the frame is drawn: its LUT range (blank leaves an end to the image) and the overlays.
    ControlSpec(id="lut_min", kind=k.TEXT, label="LUT min", place=k.appearance("Display"), bind="smfish.lut_min",
                disabled=_off, max_width=theme.Metrics.num_field_w, registry="_smfish_lut_min_edit",
                extra={"sample": "10"}),
    ControlSpec(id="lut_max", kind=k.TEXT, label="LUT max", place=k.appearance("Display"), bind="smfish.lut_max",
                disabled=_off, max_width=theme.Metrics.num_field_w, registry="_smfish_lut_max_edit",
                extra={"sample": "900"}),
    # A switch, acting at once, named for what is true when on (ARCHITECTURE.md §8, *Choosing a control*).
    ControlSpec(id="overlays", kind=k.SWITCH, label="Show overlays", place=k.appearance("Display"),
                bind="smfish.show_overlays", disabled=_unmeasured_off, registry="_smfish_overlay_btn"),
)


def binder_for(ctx, handlers: dict[str, Callable] | None = None) -> Binder:
    """The page's one binder (``_smfish_binder``), made on first ask with the page's *handlers* (``path -> fn(ctx)``)."""
    binder = ctx.widgets.get_or_none("_smfish_binder")
    if binder is None:
        binder = ctx.widgets.register("_smfish_binder", Binder(SmfishStore(ctx, handlers)))
    return binder


def placed(*ids: str) -> list[ControlSpec]:
    return [s for s in SPECS if s.id in ids]
