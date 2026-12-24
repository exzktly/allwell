"""The Playground as one request of an agent's sees it: the page as it is opened, on a state of the request's own.

The page keeps everything on ``ctx.state.playground``. :class:`AskedPage` puts a new one there for as long as the request
works and puts the app's back after it, so a request starts from what the page shows when it is opened and leaves nothing
behind for the next. What the page does is done by the page's own controller; only its two threads are replaced: a
reference field is built here and now, and the segmentation is handed to a job (``_agent_try``).
"""

from __future__ import annotations

import math
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from agent.protocol import Refused, need
from agent.settings import Settings, Source
from domain.tp_match import tp_close
from review.data.frame_load import numeric_token
from review.domain.z_view import ZView
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option
from widgets.lut_selector import LutSelector

from . import controller as ctl
from . import worker
from .controls import SPECS, PlaygroundStore
from .state import PlaygroundState

PAGE = "Playground"
FIELDS = {"channel": "channel", "timepoint": "timepoint_h", "fov": "fov"}
_SIDE_VIEWS = "side views draw cuts through a stack around a picture, and a request draws the picture alone."
WITHHELD = {"side_views": _SIDE_VIEWS, "side_mode": _SIDE_VIEWS}
#: The page's colour map is a picker of its own and no spec. A reversed map has ``_r`` after its name.
COLORMAP = ControlSpec(
    id="colormap", kind=k.CHOICE, label="Colormap", place=k.card("LUT", "range"), bind="playground.cmap_name",
    options=lambda _s: [Option(name + end, name + end) for names in LutSelector.availableLuts().values() for name in names
                        for end in ("", "_r")])
_NOT_LIVE = "it is StarDist's, and seg_live is off, so nothing is segmented."
_ONLY_BINARY = "it is for the binary picture, and binary is off."
_NOT_BINARY = "binary is on, and that picture has no brightness, colors or outlines of its own."
_NO_USE = {
    **dict.fromkeys(("seg_prob", "seg_nms"), (lambda st: not st.seg_live, _NOT_LIVE)),
    **dict.fromkeys(("threshold", "colors"), (lambda st: not st.binary_mask, _ONLY_BINARY)),
    **dict.fromkeys(("lut_min", "lut_max", "colormap", "overlay"), (lambda st: st.binary_mask, _NOT_BINARY))}
_UNITS = {"radius": "In pixels.", "fft_small": "In pixels.", "qc_min": "In square pixels. 0 is no bound.",
          "qc_max": "In square pixels. 0 is no bound.", "bgwell": "One well with no cells in it.",
          "threshold": "In the image's own units."}
#: The longest a reference field may take to read, so that the request ends in time.
REFERENCE_LIMIT_S = 45.0


class _Store(PlaygroundStore):
    """The page's store, which corrects and draws once, after every setting is in, and also holds the colour map."""

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self.frame_options = ctl.frame_options(ctx)

    def redraw(self) -> None:
        return None

    def read(self, path: str):
        return self.st.cmap_name if path == COLORMAP.bind else super().read(path)

    def write(self, path: str, value) -> None:
        if path == COLORMAP.bind:
            self.st.cmap_name = value
        else:
            super().write(path, value)


def _specs() -> list[ControlSpec]:
    """The page's own, each with its unit in its help.

    A stage before *Corrected* greys what it does not show, but Segment works on the corrected image whatever is shown, so
    with live StarDist on a correction is of use at every stage. On the page one sets it first and changes the stage then."""
    out = []
    for spec in (*SPECS, COLORMAP):
        if spec.place.section == "Correction":
            spec = replace(spec, disabled=lambda s, page=spec.disabled: None if s.st.seg_live else page(s))
        out.append(replace(spec, help=" ".join(filter(None, (spec.help, _UNITS.get(spec.id, ""))))))
    return out


class AskedPage:
    """The page on a state of its own. Everything but :attr:`settings` is used inside :meth:`open`."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.state = PlaygroundState(seg_live=True)     # what a press on Segment ticks
        self.view = ZView.MEASURED
        self._frame: dict = {"frame_key": None, "raw_id": None}
        store = _Store(ctx)

        def no_use(spec: ControlSpec) -> str:
            unused, why = _NO_USE.get(spec.id, (None, ""))
            return why if unused is not None and unused(ctx.state.playground) else ""

        self.settings = Settings(PAGE, lambda: [Source(_specs, store, no_use=no_use)], FIELDS, WITHHELD, where="here")

    @contextmanager
    def open(self) -> Iterator[AskedPage]:
        """The app with this page's state in place of its own."""
        ctx, win, runtime = self.ctx, self.ctx.window, self.ctx.runtime.playground
        theirs, their_frame = ctx.state.playground, {name: getattr(runtime, name) for name in self._frame}
        their_view = ctx.state.image_view.z_view
        picker = getattr(win, "_playground_cmap_cb", None)
        self._put(self.state, self._frame, self.view)
        if picker is not None:
            win._playground_cmap_cb = None      # the page reads its colour map off this, and the request has its own
        try:
            yield self
        finally:
            self._frame = {name: getattr(runtime, name) for name in self._frame}
            self._put(theirs, their_frame, their_view)
            if picker is not None:
                win._playground_cmap_cb = picker
            ctl.refresh_controls(ctx)

    def _put(self, state: PlaygroundState, frame: dict, view: ZView) -> None:
        self.ctx.state.playground = state
        self.ctx.state.image_view.z_view = view     # not set_z_view: no other page has to follow a request
        for name, value in frame.items():
            setattr(self.ctx.runtime.playground, name, value)

    # ── the frame ──────────────────────────────────────────────────────────

    def place(self, params) -> str:
        """Go to the frame *params* names, or to the one the page opens on. Answers the page's words for it."""
        ctx, st = self.ctx, self.state
        named = {"well": params.well, "fov": params.fov, "timepoint_h": params.timepoint_h, "channel": params.channel}
        if params.image is not None:
            if given := [name for name, value in named.items() if value is not None]:
                raise Refused(f"image is one file and names the whole frame. Leave out {', '.join(given)}.")
            if not Path(params.image).is_file():
                raise Refused(f"There is no file {params.image}. image takes one image file, such as a TIFF: an image inside an "
                              "archive, or a folder of them, cannot be opened this way.")
            st.loose_image_path = params.image
        else:
            self.go_to(**named)
        ctl.settle_opening_correction(ctx)
        raw, label, key = ctl._resolve_frame(ctx)
        if raw is None:
            raise Refused(label)
        # The threshold belongs to a frame: the page clears it when it meets a new one, which this no longer is.
        ctx.runtime.playground.frame_key = key
        return label

    def go_to(self, **named) -> None:
        """A frame of the dataset, by the parts of it that are *named* and the page's own for the others."""
        ctx, st = self.ctx, self.state
        ctl.playground_repopulate_dropdowns(ctx)
        st.well = ctl.opening_well(ctx)
        offered = ctl.frame_options(ctx)
        if named.get("well") is not None:
            st.well = need(named.get("well"), sorted(ctx.state.dataset.well_paths), "well")
        if named.get("channel") is not None:
            # The page's menu has each channel again as "GFP (binary)", which here is the same image and no channel of a run.
            shown = {channel.lower(): channel for channel in offered["channel"] if not channel.endswith(" (binary)")}
            st.channel = shown[need(named["channel"].lower(), list(shown), "channel")]
        if named.get("fov") is not None:
            st.fov = need(named.get("fov"), offered["fov"], "field")
        if named.get("timepoint_h") is not None:
            hours = {token: numeric_token(token) for token in offered["timepoint"]}
            hit = next((t for t, h in hours.items() if h is not None and tp_close(h, named.get("timepoint_h"))), None)
            st.timepoint = hit or need(named.get("timepoint_h"), [h for h in hours.values() if h is not None], "timepoint")

    # ── the settings ───────────────────────────────────────────────────────

    def set(self, given: dict) -> None:
        """Put *given* in force, or refuse: what the page would say under a box it did not take is a refusal here."""
        self.settings.apply(given)
        st = self.state
        if st.seg_param_error:
            raise Refused(f"{st.seg_param_error.split(' — ')[0]}, or auto for the model's own.")
        for name, text, value in (("seg_prob", st.seg_prob_text, st.seg_prob_thresh), ("seg_nms", st.seg_nms_text, st.seg_nms_thresh)):
            if value is None and text.strip().lower() not in ("", "auto"):
                raise Refused(f"{name} takes a number from 0 to 1, or auto, not {text!r}.")
        for name, text in (("lut_min", st.lut_min_text), ("lut_max", st.lut_max_text)):
            if _limit(text) is None and text.strip().lower() not in ("", "auto"):
                raise Refused(f"{name} takes a number, or auto, not {text!r}.")
        low, high = _limit(st.lut_min_text), _limit(st.lut_max_text)
        if low is not None and high is not None and high <= low:
            raise Refused(f"lut_max must be above lut_min, and {high:g} is not above {low:g}.")
        for name, value in (("radius", st.radius), ("mesh_ratio", st.mesh_ratio), ("mesh_sigma", st.mesh_sigma)):
            if value <= 0:
                raise Refused(f"{name} must be above 0, not {value:g}.")
        for name, value in (("fft_small", st.fft_small), ("qc_min", st.qc_min_area), ("qc_max", st.qc_max_area)):
            if value < 0:
                raise Refused(f"{name} cannot be below 0, and is {value:g}.")

    def in_force(self) -> dict:
        """Every setting that has a use as the page is now, with its value."""
        return {name: setting.said() for name, setting in self.settings.offered().items() if not setting.why_not()}

    # ── what the page does on threads ──────────────────────────────────────

    def build_references(self) -> None:
        """Build the fields the page's corrections take from a reference well. The page draws without one that cannot be
        built, and says so beside the picture; a request that asked for the correction is refused."""
        ctx, st = self.ctx, self.state
        loose, channel = bool(st.loose_image_path), (st.channel or "").lower()
        for stage in dict.fromkeys((st.source, "corrected") if st.seg_live else (st.source,)):
            ff_mode, bg_method, refusal = ctl._effective_correction_modes(ctx, loose=loose, stage=stage)
            if refusal:
                raise Refused(f"{refusal}. An image file alone has no well to take a reference from.")
            if not ctl._needs_reference(ff_mode, bg_method):
                continue
            if not st.background_well:
                raise Refused("empty_well and basic are made from the images of one well. Name it with bgwell.")
            field = ctl._reference_fields_for(ctx, ff_mode=ff_mode, bg_method=bg_method, chan=channel)
            if field.pending:
                built = worker.build_reference_fields(ctx, st.background_well, channel, flatfield_mode=ff_mode,
                                                      background_method=bg_method, report=_within(REFERENCE_LIMIT_S))
                ctl.file_reference_fields(st, st.background_well, channel,
                                          *ctl._reference_keys(st.background_well, channel, ff_mode, bg_method), *built)
                field = ctl._reference_fields_for(ctx, ff_mode=ff_mode, bg_method=bg_method, chan=channel)
            if field.refusal:
                raise Refused(f"{field.refusal}.")


def _limit(text: str) -> float | None:
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _within(limit_s: float):
    began = time.monotonic()

    def report(done: int, total: int) -> None:
        if time.monotonic() - began > limit_s and done < total:
            raise Refused(f"Reading the reference well took too long: {done} of {total} images in {limit_s:g} s. Try another "
                          "correction here, or this one on the page itself.")
    return report
