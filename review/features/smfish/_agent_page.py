"""The smFISH page as one request of an agent's sees it (``_agent_image``, ``_agent_save``).

:class:`AskedPage` stands in for the app's ``ctx``: the dataset and everything else is the app's, and the page's own state, its
figure, the selected well and the Z view are the request's, so nothing the app shows is moved and nothing is left for the next
request. The page's own functions (``tab_view``) then list, load and draw on it. It starts as the page does when it is opened: on
the channel that has a threshold saved, with that threshold in the box.
"""

from __future__ import annotations

import copy
import csv
from dataclasses import replace
from pathlib import Path
from typing import Any

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from agent.protocol import Refused, need
from core.safe import swallowed
from domain.tp_match import tp_close
from review.core.app_runtime import AppRuntime
from review.data.frame_load import norm_token
from review.persistence import smfish as saved
from util.csv_gz import open_csv_text
from util.timepoint import parse_hours
from util.well_token import canonical_well_label

from . import controls, tab_view
from .controller import make_classifier
from .state import SmfishState

#: Every control of the page that holds a value, and the field of ``SmfishImage`` that sets it.
FIELDS = {"channel": "channel", "fov": "fov", "timepoint": "timepoint_h", "threshold": "threshold", "lut_min": "window_low",
          "lut_max": "window_high", "overlays": "overlays"}
#: Inches: the page's figure, and that of its *This frame CDF* window.
_IMAGE_IN, _CDF_IN = (6, 5), (7.2, 3.4)


class _Canvas(FigureCanvasAgg):
    def draw_idle(self, *_args: Any, **_kw: Any) -> None:
        """Drawn once, when it is saved."""


class _Line:
    """The page's status line."""

    text = ""

    def setText(self, text: str) -> None:  # noqa: N802 — Qt naming
        self.text = text


class _Widgets:
    """The page's few widgets that hold something: its binder. Its bar, slider and buttons are not there."""

    def __init__(self, store: dict[str, Any]) -> None:
        self._store = store

    def get_or_none(self, name: str) -> Any:
        return self._store.get(name)

    def register(self, name: str, widget: Any) -> Any:
        self._store[name] = widget
        return widget


class _State:
    def __init__(self, state) -> None:
        self._state, self.smfish = state, SmfishState()
        self.selection = copy.copy(state.selection)
        self.selection.selected_wells = set()
        self.image_view = replace(state.image_view, _z_view_listeners=[])

    def feature_slice(self, name: str) -> Any:
        return self.smfish if name == "smfish" else self._state.feature_slice(name)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._state, name)


class _Runtime:
    def __init__(self, runtime, store: dict[str, Any]) -> None:
        self._runtime, self.smfish = runtime, AppRuntime(store=store).smfish

    def __getattr__(self, name: str) -> Any:
        return getattr(self._runtime, name)


class AskedPage:
    """``ctx`` for the page's own functions."""

    def __init__(self, ctx) -> None:
        self._ctx = ctx
        store: dict[str, Any] = {}
        self.widgets, self.state, self.runtime = _Widgets(store), _State(ctx.state), _Runtime(ctx.runtime, store)
        page, own = self, self.runtime.smfish
        own.channel_cb = True               # what the page asks to know that it is built
        own.status_label = _Line()
        own.classifier = make_classifier(self.state.smfish.separator, (ctx.state.dataset.pipeline_info or {}).get("channel_index"))
        own.well_to_zip = {}
        own.thresholds_saved = dict(ctx.runtime.smfish.thresholds_saved or {})
        own.fig_img, own.ax_img, own.canvas_img = _figure(_IMAGE_IN)
        own.cdf_fig, own.cdf_ax, own.cdf_canvas = _figure(_CDF_IN)
        controls.binder_for(page)
        tab_view.smfish_sync_from_app(page)
        if not self.state.smfish.channel_options:
            raise Refused(self.painted())

    def __getattr__(self, name: str) -> Any:
        return getattr(self._ctx, name)

    def painted(self) -> str:
        """The sentence the page shows in the image's place."""
        return " ".join(" ".join(t.get_text() for t in self.runtime.smfish.ax_img.texts).split())

    def said(self) -> str:
        """The page's status line: the frame, and for a dataset of stacks what is shown of it against what the run measured."""
        return self.runtime.smfish.status_label.text

    # ── where ──────────────────────────────────────────────────────────────

    def choose_channel(self, channel: str | None) -> str:
        """The page's channel, or *channel*, with the threshold the page has for it in the box."""
        page, sm = self, self.state.smfish
        if channel is not None:
            names = {c.lower(): c for c in sm.channel_options}
            sm.channel = names[need(channel.strip().lower(), list(names), "smFISH channel")]
            saved.apply_saved_to_spinbox(page)
        return sm.channel

    def go_to(self, well: str, fov: str | None, timepoint_h: float | None) -> None:
        """The well, and a field and timepoint of it that has both images: those asked for, else the page's first."""
        page, sm, zips = self, self.state.smfish, self.runtime.smfish.well_to_zip
        need(well, sorted(self.state.dataset.well_paths), "well")
        need(canonical_well_label(well), sorted(zips), "well with saved images")
        self.state.selection.selected_wells = {well}
        tab_view.list_fov_tp_values(page)
        if not sm.fov_options:
            raise Refused(f"{well} has no saved {sm.channel} image with a label map beside it, so there is nothing to show or count.")
        if fov is not None:
            named = {norm_token(f): f for f in sm.fov_options}
            sm.fov = named[need(norm_token(fov), list(named), f"field of {well}")]
        if timepoint_h is not None:
            hours = {t: parse_hours(t) for t in sm.tp_options}
            hit = next((t for t, h in hours.items() if h is not None and tp_close(h, timepoint_h)), None)
            sm.timepoint = hit or need(timepoint_h, [h for h in hours.values() if h is not None], f"timepoint of {well}")

    def refuse_another_channels_image(self) -> None:
        """Refuse where the scan of a well's archive finds a filtered image that another smFISH channel made. The scan takes a
        channel's own (``review.data.zip_members.classify_member``), so this is a check that a count is never given under another
        channel's name."""
        page, sm = self, self.state.smfish
        chosen, others = sm.channel.lower(), {c.lower() for c in sm.channel_options} - {sm.channel.lower()}
        at = int((self.state.dataset.pipeline_info or {}).get("channel_index", -1))
        images, _masks = tab_view._smfish_scan_selected_zip(page)
        for ref in images.values():
            parts = Path(ref.zip_member).stem.lower().split(sm.separator)
            named = {parts[at]} if 0 <= at < len(parts) else set(parts)
            theirs = others & named
            if theirs and chosen not in named:
                raise Refused(
                    f"This dataset has more than one smFISH channel, and for {sm.channel} All-Well finds the filtered images of "
                    f"{min(theirs)}. The smFISH page would show and count those as {sm.channel}, so this is refused. Tell the person: "
                    f"spot counts of {sm.channel} saved from that page are {min(theirs)}'s too.")

    # ── the threshold ──────────────────────────────────────────────────────

    def saved_threshold(self) -> float | None:
        page = self
        return saved.get_saved_threshold(page, self.state.smfish.channel)

    def threshold_from(self) -> str:
        """Where the number in the box came from, when the request gave none."""
        if self.saved_threshold() is not None:
            if self._no_table_counts_the_channel():
                return "saved with the dataset: its tables hold no spot counts of this channel"
            return "saved with the dataset: Apply global threshold last counted with it"
        if self.state.smfish.threshold == SmfishState().threshold:
            return "the number the page starts with: no threshold has been saved for this channel"
        return "another channel's, which the page leaves in its box: none has been saved for this one"

    def _no_table_counts_the_channel(self) -> bool:
        """Whether every well's table was read and none has the channel's count column. Only headers are read, so nothing is
        known of the rows of a table that has it: a run writes the rows it processes with no count."""
        column = f"{self.state.smfish.channel.lower()}_smfish_count"
        for table in self.state.dataset.well_paths.values():
            try:
                if column in table_header(Path(table)):
                    return False
            except (OSError, EOFError, UnicodeError, csv.Error):
                swallowed(f"reading the header of {table}")
                return False
        return True


def table_header(path: Path) -> list[str]:
    """The column names of a well's table, in lower case."""
    with open_csv_text(path) as table:
        return [name.lower() for name in next(csv.reader(table), [])]


def _figure(size: tuple[float, float]) -> tuple:
    figure = Figure(figsize=size, dpi=100)
    canvas = _Canvas(figure)
    return figure, figure.add_subplot(111), canvas
