"""smFISH tab builder (Qt port).

View-only: classification, zip scanning, image decoding, and the
apply-to-all worker live in ``smfish_controller.py`` and ``smfish_worker.py``.

Public surface (matches the convention used by every other ``tabs/*_tab_view.py``):

* :func:`build_smfish_tab` — construct the UI inside *parent*; stash widget
  refs and tab state on ``ctx.runtime.smfish.*``.
* :func:`smfish_sync_from_app` — repopulate combo boxes from the loaded
  dataset's ``pipeline_info.json``; called when a new dataset opens and
  when the user returns to the smFISH tab.

The original implementation lived in ``review/smfish_tab.py`` as a
``SmfishTab`` QWidget subclass. Phase 15.1 flattened it into this
module to match the architecture of every other tab.
"""

from __future__ import annotations

# Names used only in annotations. Under ``from __future__ import
# annotations`` these are never evaluated, so importing them for real would
# add startup cost and, for several of these, an import cycle.
from review.features.smfish._lut_slider import build_lut_slider, sync_lut_slider
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from review.core.ui_helpers import EmptyReason

import json
import logging

import numpy as np
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QDialog, QLabel, QMessageBox, QVBoxLayout, QWidget,
)

from ui import theme
from ui.dash_mask import LOOK_ONLY_LINESTYLE
from review.features.smfish import controls
from review.features.smfish.controls import selected as _selected
from review.data.image_resolver import resolve_ref_by_fov_tp
from review.data.frame_load import field_chip
from review.domain.z_view import is_look_only, ragged_text
from review.features.smfish import zbar_view
from review.core.z_bar_view import shift_held
from review.features.smfish.controller import (
    SmfishImgRef as _ImgRef,  # noqa: F401 - re-exported for callers
    make_classifier,
    read_image_arrays,
    read_input_view,
    read_labels,
    VolumeFrame,
    read_volume_frame,
    scan_well_zip,
    z_field,
)
from review.features.smfish.worker import apply_global_threshold_async
from review.data.dataset_dims import dataset_is_volume
from review.data.smfish_frames import fov_tp_extractor, whole_cell_totals
from review.domain.viewer_state import extract_well_token, parse_rc
from review.core.channel_state_controller import recalculate_threshold
from review.data.data_loading import load_and_project
from core.safe import swallowed
from ui import buttons
from ui.controls.build import ColumnRows, render_band, render_form, render_rows

logger = logging.getLogger("smfish_tab")


class _WorkerBridge(QObject):
    """Marshal worker-thread status messages back to the GUI thread.

    The worker's daemon thread has no Qt event loop, so anything that
    touches widgets — including ``QTimer.singleShot(0, …)`` — must
    cross threads via a queued ``Signal``. ``status`` / ``done`` update
    the status label; ``progress`` drives the shared status-row progress
    bar; ``after_csv`` carries the post-write callback that refreshes the
    dataset cache, recalculates the threshold, and shows the completion
    message. Without this signal the after-csv work silently dropped on
    the floor (timer created in a thread with no event loop never fires)
    and the UI showed stale counts until the app was restarted.
    """
    status = Signal(str)
    done = Signal(str)
    progress = Signal(int, int)
    after_csv = Signal(object)


_NO_SMFISH_MESSAGE = (
    "No smFISH data was generated during the processing pipeline.\n"
    "Re-run the analysis with smFISH channels enabled to populate this tab."
)

#: Shown when the sidecar could not be read at all. A claim about the *file*,
#: not about the run: the same sentence used to be printed for a missing
#: pipeline_info.json, an unparseable one, and a run that genuinely had no
#: smFISH channel, which sent users to re-run an analysis that was fine.
_NO_SIDECAR_MESSAGE = (
    "Could not read this dataset's pipeline_info.json.\n"
    "The tab needs it to know which channels hold smFISH images — check the "
    "file is present and valid in the results folder."
)


from widgets.canvas import make_canvas

from widgets.page_body import build_page_body
from util.timepoint import label as timepoint_label
from util.well_token import canonical_well_label


def _smfish_empty_reason(ctx) -> EmptyReason | None:
    """This tab's placeholder reason, worst-news-first.

    A run with no smFISH channel can never populate this tab, and that outranks
    "no well selected": asking the user to click a well, and only telling them
    the tab cannot work *after* they do, wastes the one action the placeholder
    asked for. The same precedence the shared refresh applies between "no
    dataset" and everything else, one level down.

    The no-smFISH message is painted on the canvas too, for the case where a
    well *is* selected — the placeholder is not in front of it then.

    The answer comes from the sidecar the loader already parsed, not from
    ``ctx.runtime.smfish.tokens``. That list is this tab's own scratch: the
    builder sets it to ``[]`` and ``smfish_sync_from_app`` fills it in
    afterwards, and the shared refresh runs between the two — so on the first
    open of the tab the reason was computed at the one moment the list is
    guaranteed empty, and a dataset full of spot counts was told its pipeline
    had generated none. Reading the sidecar makes the answer independent of
    build-versus-sync order rather than merely reordering two calls.

    ``ctx.state.channel.smfish_channels`` looks like the obvious shared source
    and is the wrong one: ``recalculate_threshold`` overwrites it with channels
    detected from ``_smfish_count`` columns, so a freshly-processed dataset with
    smFISH images but no counts yet would report "no smFISH data" — which is
    this tab's primary use case, since generating those counts is what it does.
    """
    from review.core.selection_controller import has_plottable_selection
    from review.core.ui_helpers import EmptyReason

    info = ctx.state.dataset.pipeline_info or {}
    if not info:
        title, _, hint = _NO_SIDECAR_MESSAGE.partition("\n")
        return EmptyReason(title, hint)
    if not (info.get("smfish_tokens") or []):
        title, _, hint = _NO_SMFISH_MESSAGE.partition("\n")
        return EmptyReason(title, hint)
    if has_plottable_selection(ctx):
        return None
    return EmptyReason(
        "No well selected.",
        "Click a well on the plate at the left. smFISH shows one well at a time.",
    )


def build_smfish_tab(ctx, parent: QWidget) -> None:
    """Build the smFISH tab inside *parent*.

    State and widget handles are attached to ``ctx.runtime.smfish.*`` (which
    resolves the legacy ``_smfish_*`` prefixed app attributes).
    """
    # Defer matplotlib imports until the tab actually builds. Loading the
    # QtAgg backend at module import time was a measurable chunk of startup.
    from matplotlib.figure import Figure

    # A8 burn-down: Qt widget handles go through the WidgetRegistry
    # (``ctx.widgets``), which stamps ``ctx.runtime.smfish.*`` so legacy readers resolve.
    # The (many) non-widget state fields below stay on the app — a later layer.
    reg = ctx.widgets

    # ── state init ────────────────────────────────────────────────────────
    reg.register("_smfish_frame", parent)
    # Scalar smFISH flags (separator / show_overlays / fit_on_next_redraw) are
    # typed state on ``ctx.state.smfish`` — the slice defaults cover their inits.
    ctx.runtime.smfish.out_dir = None
    ctx.runtime.smfish.fov_tp_extractor = None
    ctx.runtime.smfish.tokens = []
    ctx.runtime.smfish.well_to_zip = {}
    ctx.runtime.smfish.classifier = make_classifier(ctx.state.smfish.separator)
    ctx.runtime.smfish.current_log_img = None
    ctx.runtime.smfish.current_labels = None
    ctx.runtime.smfish.current_sorted_vals = None
    _set_current_volume(ctx, None)
    ctx.runtime.smfish.hover_annot = None
    ctx.runtime.smfish.pan_anchor = None
    ctx.runtime.smfish.cdf_popup = None
    ctx.runtime.smfish.cdf_canvas = None
    ctx.runtime.smfish.cdf_ax = None
    ctx.runtime.smfish.cdf_fig = None
    ctx.runtime.smfish.Figure = Figure

    bridge = _WorkerBridge(parent)
    bridge.status.connect(lambda text: _smfish_set_status(ctx, text))
    bridge.done.connect(lambda text: _smfish_set_status(ctx, text))
    bridge.done.connect(lambda _text: _smfish_hide_progress(ctx))
    bridge.progress.connect(lambda done, total: _smfish_step_progress(ctx, done, total))
    # The bridge lives on the GUI thread, so any callable emitted from
    # the worker thread runs here when the signal is delivered. This is
    # the only safe way to schedule widget-touching work from the
    # apply-global worker daemon.
    bridge.after_csv.connect(lambda cb: cb())
    ctx.runtime.smfish.bridge = bridge

    # ── layout ────────────────────────────────────────────────────────────
    # One control band: the frame selectors and the two LUT bounds are scope,
    # the four buttons are actions. This used to be two rows — selectors on the
    # first, buttons on the second — which is the split the band makes anyway,
    # only sideways instead of stacked.
    ctrl, body = build_page_body(parent, content_margins=(12, 12, 12))
    root = body.layout()

    # Channel, FOV, Timepoint, Threshold, the LUT range and Show overlays are specs (``controls.SPECS``), rendered into
    # their homes here and kept on ``SmfishState`` by one binder. Each write runs the page's own handler for it.
    binder = controls.binder_for(ctx, {
        "smfish.channel": _smfish_on_channel_changed,
        "smfish.fov": _smfish_load_selected_images,
        "smfish.timepoint": _smfish_load_selected_images,
        "smfish.threshold": _smfish_redraw,
        "smfish.lut_min": _smfish_redraw,
        "smfish.lut_max": _smfish_redraw,
        "smfish.show_overlays": _smfish_redraw,
        "smfish.apply": _smfish_apply_pressed,
        "smfish.refresh": _smfish_redraw,
    })
    render_band(ctrl, controls.placed("channel", "fov", "timepoint", "threshold"), binder, registry=reg)

    # How the frame is drawn — its LUT range, the overlays, the frame's CDF — is on the inspector's Display page
    # (ARCHITECTURE.md §8, *The page skeleton*): the band keeps what is shown (channel, field, timepoint, threshold) on one row.
    from review.core.inspector_panels import make_popover_button
    from widgets.form_grid import FormGrid

    display_btn, display_panel, display_lay = make_popover_button("Display", ctrl, ctx=ctx, root=True)
    display_btn.setToolTip("How the frame is drawn: its LUT range, the overlays and the frame's CDF")
    reg.register("_smfish_display_btn", display_btn)
    lut_form = FormGrid(display_panel)
    display_lay.addWidget(lut_form)

    render_form(lut_form, controls.placed("lut_min", "lut_max"), binder, registry=reg)
    # The range as two handles along the frame on screen (design tracker P3); letting go writes both and redraws once.
    def _apply_dragged(lo: float, hi: float) -> None:
        ctx.state.smfish.lut_min, ctx.state.smfish.lut_max = f"{lo:g}", f"{hi:g}"
        _smfish_redraw(ctx)
        binder.refresh()

    display_lay.addWidget(build_lut_slider(ctx, display_panel, _apply_dragged))

    render_band(ctrl, controls.placed("apply", "refresh"), binder, registry=reg)

    # A setting that acts at once: a switch named for what is true when on (ARCHITECTURE.md §8, *Choosing a control*).
    render_rows(ColumnRows(display_panel, display_lay), controls.placed("overlays"), binder, registry=reg)

    # On the page's Display page, not the band (the user's decision, #1375, kept in UX review U14): it opens a view of
    # the frame on screen and changes no analysis, so it sits with the LUT range and overlays it is read beside.
    cdf_btn = reg.register("_smfish_cdf_btn", buttons.default("This frame CDF", display_panel))
    cdf_btn.clicked.connect(lambda _=False: _smfish_open_cdf_popup(ctx))
    display_lay.addWidget(cdf_btn)
    ctrl.add_action(display_btn)
    # The band ends in the tab group, Data | Appearance | Detail | Share, like every page's.
    from review.core.band_fixed_actions import finish_band
    finish_band(ctrl)

    # Status row. Starts blank: an empty selection is the shared placeholder's
    # message now, and this label sits *outside* the empty-state stack, so any
    # selection sentence here would print alongside the placeholder rather than
    # instead of it. The label still carries this tab's own states (the smFISH
    # channel missing, an image that failed to load, Apply-to-All progress).
    status_label = reg.register("_smfish_status_label", QLabel("", parent))
    status_label.setProperty("textRole", "help")
    status_label.setWordWrap(True)
    root.addWidget(status_label)

    # Matplotlib image
    fig_img = reg.register("_smfish_fig_img", Figure(figsize=(6, 5), dpi=100))
    reg.register("_smfish_ax_img", fig_img.add_subplot(111))
    canvas_img = reg.register("_smfish_canvas_img", make_canvas(fig_img))
    # Theme the canvas immediately so it's never a bare white figure before the
    # first refresh paints data. No message with it: the canvas sits behind the
    # empty-state stack,
    # which is what tells the user there is no dataset or no well selected. A
    # sentence painted here would only ever be read through that placeholder.
    _smfish_paint_empty(ctx, "")

    from widgets.mpl_toolbar import MplToolbar
    toolbar = reg.register("_smfish_toolbar", MplToolbar(canvas_img, parent))

    # The canvas and its toolbar swap out together for the no-dataset
    # placeholder: every other plot tab wraps a PlotCard, which carries its own
    # toolbar, so wrapping the canvas alone would leave a live-looking toolbar
    # floating under the placeholder.
    plot_host = QWidget(parent)
    plot_host_l = QVBoxLayout(plot_host)
    plot_host_l.setContentsMargins(0, 0, 0, 0)
    plot_host_l.setSpacing(0)
    plot_host_l.addWidget(canvas_img, 1)
    plot_host_l.addWidget(toolbar)
    # Under the image and its toolbar: which plane of the channel's input the page shows (hidden for a dataset of 2-D images).
    zbar_view.build_z_bar(ctx, ctrl, plot_host_l, parent)
    ctx.state.image_view.add_z_view_listener(_z_view_listener(ctx, plot_host))

    # This tab used to paint its warnings as matplotlib text on the axes — bare
    # muted strings, no glyph and no hint, so they read as a different kind of
    # message from the placeholder every other tab shows. The shared EmptyState
    # is that placeholder, and its reason covers both the states that are about
    # the app rather than about this plot: no dataset, and no well selected. The
    # on-canvas messages below stay where they are — no smFISH channel in the
    # run, an image that failed to load — because those are per-plot causes the
    # placeholder cannot know about.
    from review.core.ui_helpers import wrap_with_empty_state
    # ``_smfish_empty_reason`` puts the worst news first: a run with no smFISH
    # channel can never populate this tab, so saying that outranks asking for a
    # well. Below that it gates on the selection — smFISH is
    # ``single_well_selection``, so a multi-well selection is collapsed to one
    # while this tab is current and zero wells is the only empty case it reaches.
    # That also gives its own "No smFISH/mask pair found…" line its meaning back:
    # an empty selection used to trigger it, reporting a missing image pair for a
    # well the user had never chosen.
    root.addWidget(wrap_with_empty_state(
        ctx.window, plot_host, icon="image",
        reason=_smfish_empty_reason,
    ), 1)

    canvas_img.mpl_connect(
        "motion_notify_event", lambda ev: _smfish_on_img_hover(ctx, ev)
    )
    canvas_img.mpl_connect(
        "scroll_event", lambda ev: _smfish_on_img_scroll(ctx, ev)
    )
    canvas_img.mpl_connect(
        "button_press_event", lambda ev: _smfish_on_img_press(ctx, ev)
    )
    canvas_img.mpl_connect(
        "button_release_event", lambda ev: _smfish_on_img_release(ctx, ev)
    )
    canvas_img.mpl_connect(
        "motion_notify_event", lambda ev: _smfish_on_img_drag(ctx, ev)
    )
    # Seeded from the state, not left at the constructors' defaults: the tab builds lazily, routinely after a dataset
    # (and a saved threshold) is already loaded.
    _smfish_refresh_controls(ctx)


def _z_view_listener(ctx, host: QWidget):
    """The shared Z view changed (a step on this bar, or another viewer's): reload the frame when the page is on screen. A
    page that is not shown reloads when it is next opened (``smfish_sync_from_app``). Holds the page's widget weakly."""
    import weakref

    import shiboken6

    ref = weakref.ref(host)

    def _changed(_view) -> None:
        shown = ref()
        if shown is not None and shiboken6.isValid(shown) and shown.isVisible():
            _smfish_load_selected_images(ctx, refit=False)

    return _changed


# ── public API ────────────────────────────────────────────────────────────


def smfish_sync_from_app(ctx) -> None:
    """Repopulate combo boxes from the loaded dataset's ``pipeline_info.json``.

    Called when a new dataset opens and when the user navigates to the
    smFISH tab; a no-op if the tab hasn't been built yet.
    """
    if ctx.runtime.smfish.channel_cb is None:
        return  # tab not built yet

    ctx.runtime.smfish.frame_cache = None     # the input members found for the last dataset mean nothing for this one

    out_dir = ctx.state.dataset.data_dir or ctx.runtime.smfish.out_dir
    if out_dir is None:
        _smfish_set_status(ctx, "No output loaded.")
        _smfish_paint_empty(
            ctx, "No dataset loaded.\nOpen a results folder to view smFISH images."
        )
        return
    info_path = out_dir / "pipeline_info.json"
    if not info_path.exists():
        ctx.runtime.smfish.out_dir = out_dir
        ctx.runtime.smfish.tokens = []
        ctx.runtime.smfish.well_to_zip = {}
        ctx.runtime.smfish.fov_tp_extractor = None
        _smfish_show_no_smfish_state(ctx, _NO_SIDECAR_MESSAGE)
        return
    try:
        info = json.loads(info_path.read_text())
        ctx.runtime.smfish.tokens = [
            str(t).strip() for t in info.get("smfish_tokens", []) if str(t).strip()
        ]
        ctx.state.smfish.separator = str(info.get("separator", "_"))
        ctx.runtime.smfish.classifier = make_classifier(ctx.state.smfish.separator, info.get("channel_index"))
        ctx.runtime.smfish.fov_tp_extractor = fov_tp_extractor(info, ctx.state.smfish.separator)
    except Exception as exc:
        logger.warning("Could not parse %s: %s", info_path, exc)
        ctx.runtime.smfish.out_dir = out_dir
        ctx.runtime.smfish.tokens = []
        ctx.runtime.smfish.well_to_zip = {}
        ctx.runtime.smfish.fov_tp_extractor = None
        _smfish_show_no_smfish_state(ctx, _NO_SIDECAR_MESSAGE)
        return

    ctx.runtime.smfish.out_dir = out_dir

    if not ctx.runtime.smfish.tokens:
        ctx.runtime.smfish.well_to_zip = {}
        _smfish_show_no_smfish_state(ctx)
        return

    _smfish_set_controls_enabled(ctx, True)

    zips = sorted(out_dir.glob("*_out.zip"))
    ctx.runtime.smfish.well_to_zip = {}
    skipped: list[str] = []
    for z in zips:
        # The filename shape is this module's own (``<WELL>_out.zip``); the
        # token inside it is judged by the shared canonicaliser, so a well is
        # the same thing here as it is to the pipeline that wrote the archive.
        well = canonical_well_label(z.name[: -len("_out.zip")])
        if well is None:
            skipped.append(z.name)
            continue
        ctx.runtime.smfish.well_to_zip[well] = z
    if skipped:
        # A pipeline-written archive always carries a canonical token, so this
        # is a hand-made or hand-renamed file. Name it rather than leaving the
        # well silently absent from the picker.
        logger.warning(
            "smFISH: ignoring %d output archive(s) whose name is not a 96-well "
            "position: %s", len(skipped), ", ".join(sorted(skipped)),
        )

    channels = list(ctx.runtime.smfish.tokens)
    sm = ctx.state.smfish
    sm.channel_options = channels
    sm.channel = channels[0] if channels else ""
    if channels:
        # Prefer a channel that has a saved threshold so the spinbox
        # shows the previously-applied value the moment the tab opens
        # — without this, the combo defaulted to channels[0], and if
        # the user had applied a threshold to a different channel the
        # spinbox showed the hardcoded "1500" default until they
        # manually switched the combo. The saved value still wins
        # later (via apply_saved_to_spinbox below), but the *visible*
        # selection now matches the applied configuration on reopen.
        saved = ctx.runtime.smfish.thresholds_saved or {}
        preferred_idx = 0
        if saved:
            for i, ch in enumerate(channels):
                if str(ch).strip().lower() in saved:
                    preferred_idx = i
                    break
        sm.channel = channels[preferred_idx]
    _smfish_refresh_controls(ctx)
    # Restore the saved threshold for the now-current channel before
    # the FOV / TP combos finish populating; otherwise the first
    # _smfish_redraw uses the stale hardcoded "1500" default.
    try:
        from review.persistence import smfish as _smfish_persist
        _smfish_persist.apply_saved_to_spinbox(ctx)
    except Exception:
        logging.getLogger("review").exception(
            "smFISH threshold restore on channel populate failed"
        )
    _smfish_refresh_fov_tp_values(ctx)


def _smfish_on_channel_changed(ctx) -> None:
    """Channel combo handler: restore the saved threshold for the
    new channel (so the spinbox matches the spot counts already in
    the CSVs), then run the standard FOV/TP refresh."""
    try:
        from review.persistence import smfish as _smfish_persist
        _smfish_persist.apply_saved_to_spinbox(ctx)
    except Exception:
        logging.getLogger("review").exception(
            "smFISH threshold restore on channel change failed"
        )
    _smfish_refresh_fov_tp_values(ctx)


# ── internal helpers ──────────────────────────────────────────────────────


def _smfish_set_status(ctx, text: str) -> None:
    ctx.runtime.smfish.status_label.setText(text)


# Apply global threshold reuses the status-row progress bar that a dataset load drives,
# so the two long operations in the app report themselves the same way. The
# three helpers below are the only place this tab touches that widget, and all
# of them run on the GUI thread — the worker reaches them through
# ``_WorkerBridge.progress`` / ``.done``, never directly.

def _smfish_show_progress(ctx, total: int) -> None:
    bar = ctx.widgets.get_or_none("_progress_bar")
    if bar is None:
        return
    bar.setRange(0, max(1, total))
    bar.setValue(0)
    bar.show()


def _smfish_step_progress(ctx, done: int, total: int) -> None:
    bar = ctx.widgets.get_or_none("_progress_bar")
    if bar is None:
        return
    # The worker reports two passes (count, then CSV write) against the same
    # well count, so re-assert the range: the second pass restarts at 0 and a
    # cancelled first pass can leave a stale maximum behind.
    if bar.maximum() != max(1, total):
        bar.setRange(0, max(1, total))
    bar.setValue(done)


def _smfish_hide_progress(ctx) -> None:
    bar = ctx.widgets.get_or_none("_progress_bar")
    if bar is None:
        return
    bar.setValue(0)
    bar.hide()


def _smfish_toggle_overlays(ctx) -> None:
    sm = ctx.state.smfish
    sm.show_overlays = not sm.show_overlays
    _smfish_refresh_controls(ctx)
    _smfish_redraw(ctx)


def _smfish_open_cdf_popup(ctx) -> None:
    if ctx.runtime.smfish.cdf_popup is not None and ctx.runtime.smfish.cdf_popup.isVisible():
        ctx.runtime.smfish.cdf_popup.raise_()
        ctx.runtime.smfish.cdf_popup.activateWindow()
        _smfish_update_cdf_plot(ctx)
        return

    popup = QDialog(ctx.runtime.smfish.frame)
    popup.setWindowTitle("smFISH CDF")
    popup.resize(760, 380)
    vl = QVBoxLayout(popup)
    ctx.runtime.smfish.cdf_fig = ctx.runtime.smfish.Figure(figsize=(7.2, 3.4), dpi=100)
    ctx.runtime.smfish.cdf_ax = ctx.runtime.smfish.cdf_fig.add_subplot(111)
    ctx.runtime.smfish.cdf_canvas = make_canvas(ctx.runtime.smfish.cdf_fig)
    vl.addWidget(ctx.runtime.smfish.cdf_canvas)
    popup.finished.connect(lambda _r: _smfish_close_cdf_popup(ctx))
    ctx.runtime.smfish.cdf_popup = popup
    popup.show()
    _smfish_update_cdf_plot(ctx)


def _smfish_close_cdf_popup(ctx) -> None:
    ctx.runtime.smfish.cdf_popup = None
    ctx.runtime.smfish.cdf_canvas = None
    ctx.runtime.smfish.cdf_ax = None
    ctx.runtime.smfish.cdf_fig = None


def _smfish_update_cdf_plot(ctx) -> None:
    if ctx.runtime.smfish.cdf_ax is None:
        return

    bg_panel = theme.Colors.card
    txt_pri = theme.Colors.text_primary
    txt_mut = theme.Colors.text_secondary
    accent = theme.Colors.accent

    log_img = ctx.runtime.smfish.current_log_img
    labels = ctx.runtime.smfish.current_labels
    thr = _smfish_get_threshold(ctx)
    ax = ctx.runtime.smfish.cdf_ax
    ax.clear()
    ax.set_facecolor(bg_panel)
    if ctx.runtime.smfish.cdf_fig is not None:
        ctx.runtime.smfish.cdf_fig.patch.set_facecolor(bg_panel)

    if ctx.state.smfish.looking_at_input:
        log_img = None
    if log_img is None or labels is None:
        ax.text(0.5, 0.5, controls.SPOTS_OFF if ctx.state.smfish.looking_at_input else "No smFISH image loaded.", transform=ax.transAxes,
                ha="center", va="center", color=txt_mut, fontsize=theme.PlotType.emph)
        if ctx.runtime.smfish.cdf_canvas is not None:
            ctx.runtime.smfish.cdf_canvas.draw_idle()
        return

    candidate_mask = (log_img > 0) & (labels > 0)
    candidate_ys, candidate_xs = np.where(candidate_mask)
    candidate_vals = log_img[candidate_ys, candidate_xs]
    if candidate_vals.size == 0:
        candidate_mask = labels > 0
        candidate_ys, candidate_xs = np.where(candidate_mask)
        candidate_vals = np.abs(log_img[candidate_ys, candidate_xs])

    vals = (
        np.sort(candidate_vals)
        if candidate_vals.size
        else np.array([], dtype=np.float32)
    )
    if vals.size:
        y = np.arange(1, vals.size + 1, dtype=np.float32) / vals.size
        ax.plot(vals, y, color=accent, linewidth=2.0, alpha=0.85)
        ax.fill_between(vals, y, alpha=0.2, color=accent)
    else:
        ax.text(0.5, 0.5, "No candidate values found.", transform=ax.transAxes,
                ha="center", va="center", color=txt_mut, fontsize=theme.PlotType.emph)

    if getattr(ctx.state.plot, "show_threshold_line", False):
        ax.axvline(thr, color="red", linestyle="--", linewidth=2.0, alpha=0.7)
    ax.set_title("CDF of LoG values inside labels", color=txt_pri,
                 fontsize=theme.PlotType.emph, fontweight="bold")
    ax.set_xlabel("LoG value", color=txt_pri, fontsize=theme.PlotType.body)
    ax.set_ylabel("Cumulative probability", color=txt_pri, fontsize=theme.PlotType.body)
    ax.grid(True, alpha=0.2, color=txt_mut)
    ax.tick_params(axis="x", colors=txt_mut, labelsize=theme.PlotType.small)
    ax.tick_params(axis="y", colors=txt_mut, labelsize=theme.PlotType.small)
    for spine in ax.spines.values():
        spine.set_color(txt_mut)
    if ctx.runtime.smfish.cdf_canvas is not None:
        ctx.runtime.smfish.cdf_canvas.draw_idle()


def _smfish_refresh_controls(ctx) -> None:
    """Re-read every control of the page from ``SmfishState`` (``ui.controls.binding.Binder``)."""
    binder = ctx.widgets.get_or_none("_smfish_binder")
    if binder is not None:
        binder.refresh()


#: What a greyed control says when the run has no smFISH data to show.
_NO_DATA_REASON = "This dataset has no smFISH data to show."


def _smfish_set_controls_enabled(ctx, enabled: bool) -> None:
    ctx.state.smfish.controls_off = "" if enabled else _NO_DATA_REASON
    _smfish_refresh_controls(ctx)


def _smfish_paint_empty(ctx, message: str) -> None:
    """Paint *message* centred on the image axes over the theme background.

    For states *within* a loaded dataset — no well selected, no smFISH channel,
    an image that failed to load — matching where the other plot tabs put the
    same kind of message, and keeping the canvas from showing as a bare white
    matplotlib figure. The no-dataset case is not one of these: it belongs to
    the shared ``EmptyState`` placeholder this tab is wrapped in (see
    ``build_smfish_tab``), which is what every other tab shows there.
    """
    if ctx.runtime.smfish.ax_img is None:
        return
    try:
        bg_panel = theme.Colors.card
        txt_mut = theme.Colors.text_secondary
        ctx.runtime.smfish.ax_img.clear()
        ctx.runtime.smfish.ax_img.set_facecolor(bg_panel)
        if ctx.runtime.smfish.fig_img is not None:
            ctx.runtime.smfish.fig_img.patch.set_facecolor(bg_panel)
        ctx.runtime.smfish.ax_img.set_axis_off()
        ctx.runtime.smfish.ax_img.text(
            0.5, 0.5, message,
            transform=ctx.runtime.smfish.ax_img.transAxes,
            ha="center", va="center",
            color=txt_mut,
            fontsize=theme.PlotType.title, wrap=True,
        )
        if ctx.runtime.smfish.canvas_img is not None:
            ctx.runtime.smfish.canvas_img.draw_idle()
    except Exception:
        swallowed()


def _smfish_show_no_smfish_state(ctx, message: str = _NO_SMFISH_MESSAGE) -> None:
    """Stand the tab down, saying which of its two blank states this is.

    *message* separates "the run had no smFISH channel" from "the sidecar that
    would say so could not be read". They are different claims — the first is
    about the analysis, the second about a file — and printing the first for
    both sent users to re-run an analysis that was fine.
    """
    # The full guidance is drawn once, centered on the canvas below; keep the
    # status line concise so the same paragraph is not shown twice.
    _smfish_set_status(
        ctx, "smFISH not enabled for this dataset."
        if message is _NO_SMFISH_MESSAGE else "Could not read pipeline_info.json.")
    sm = ctx.state.smfish
    sm.channel_options, sm.fov_options, sm.tp_options = [], [], []
    sm.channel = sm.fov = sm.timepoint = ""
    _smfish_set_controls_enabled(ctx, False)
    ctx.runtime.smfish.well_to_zip = {}
    ctx.runtime.smfish.current_log_img = None
    ctx.runtime.smfish.current_labels = None
    ctx.runtime.smfish.current_sorted_vals = None
    _set_current_volume(ctx, None)
    _smfish_paint_empty(ctx, message)


def _smfish_selected_well_token(ctx) -> str | None:
    sels = sorted(ctx.state.selection.selected_wells, key=parse_rc)
    if len(sels) != 1:
        return None
    tok = extract_well_token(sels[0]) or sels[0]
    return canonical_well_label(tok)


def _smfish_scan_selected_zip(ctx):
    if ctx.runtime.smfish.out_dir is None:
        return {}, {}
    well = _smfish_selected_well_token(ctx)
    channel = _selected(ctx, "channel").strip().lower()
    zip_path = ctx.runtime.smfish.well_to_zip.get(well)
    if not well or not channel or zip_path is None:
        return {}, {}
    return scan_well_zip(
        zip_path=zip_path,
        channel=channel,
        classifier=ctx.runtime.smfish.classifier,
        fov_tp_extractor=ctx.runtime.smfish.fov_tp_extractor,
    )


def list_fov_tp_values(ctx) -> None:
    """Fill the FOV and Timepoint lists with what the selected well has in the selected channel; no image is read."""
    smfish, mask = _smfish_scan_selected_zip(ctx)
    keys = sorted(set(smfish).intersection(mask))
    fovs = sorted({k[0] for k in keys})
    tps = sorted({k[1] for k in keys})

    # A new list starts on its first entry, as the combos always did.
    sm = ctx.state.smfish
    sm.fov_options, sm.tp_options = list(fovs), list(tps)
    sm.fov, sm.timepoint = (fovs[0] if fovs else ""), (tps[0] if tps else "")
    _smfish_refresh_controls(ctx)


def _smfish_refresh_fov_tp_values(ctx) -> None:
    list_fov_tp_values(ctx)
    _smfish_load_selected_images(ctx)


def _smfish_load_selected_images(ctx, *, refit: bool = True) -> None:
    """Load the frame the band selects and draw it. *refit* is whether the view is fitted to the image: a step of the Z bar
    passes ``False`` so the plane changes under the zoom and pan the user set (a first draw is always fitted)."""
    refit = refit or ctx.runtime.smfish.current_log_img is None
    smfish, mask = _smfish_scan_selected_zip(ctx)
    fov_raw = _selected(ctx, "fov").strip()
    tp_raw = _selected(ctx, "timepoint").strip()
    sm_ref = resolve_ref_by_fov_tp(
        smfish,
        fov_raw=fov_raw,
        tp_raw=tp_raw,
        norm_timepoint=lambda value: str(value or "").strip(),
    )
    mk_ref = resolve_ref_by_fov_tp(
        mask,
        fov_raw=fov_raw,
        tp_raw=tp_raw,
        norm_timepoint=lambda value: str(value or "").strip(),
    )
    # Said once, on the canvas where the image would be. The status line under the band used to say the same thing
    # in other words, so the page read its one message twice (UX review U11); it is cleared instead, so it cannot
    # keep the last frame's "Loaded …" beside a canvas saying nothing loaded.
    if sm_ref is None or mk_ref is None:
        _smfish_set_status(ctx, "")
        _smfish_paint_empty(
            ctx, "No smFISH/mask pair found for the current well / FOV / timepoint."
        )
        return
    well = _smfish_selected_well_token(ctx) or "N/A"
    view, z = _smfish_z_of_field(ctx, well, tp_raw, fov_raw)
    looking = z is not None and z.stacks and is_look_only(view)
    _smfish_set_looking_at_input(ctx, looking)
    if looking:
        _smfish_load_input_view(ctx, mk_ref, well, fov_raw, tp_raw, view, z, refit)
        return
    result = read_image_arrays(sm_ref, mk_ref)
    if result is None:
        _smfish_set_status(ctx, "")
        _smfish_paint_empty(ctx, "Failed to load the selected image data.")
        return
    (ctx.runtime.smfish.current_log_img, ctx.runtime.smfish.current_labels,
     ctx.runtime.smfish.current_sorted_vals) = result
    # A whole-volume dataset's counts are of the whole 3-D cell, so the page also holds the frame's whole stacks (read once
    # per frame, counted at each threshold) beside the one plane it draws.
    _set_current_volume(ctx, read_volume_frame(sm_ref, mk_ref) if dataset_is_volume(ctx) else None)
    _smfish_set_status(ctx, _smfish_loaded_text(ctx, well, fov_raw, tp_raw, view, z))
    ctx.state.smfish.fit_on_next_redraw = refit
    _smfish_redraw(ctx)


def _smfish_z_of_field(ctx, well: str, tp_raw: str, fov_raw: str):
    """``(view, z)``: the shared Z view and what the shown field's Z handling comes to (``None`` when the ``z`` block cannot
    be read, in which case the page draws the measured image as before). The bar is put in the state the field allows."""
    from review.core.z_bar_view import NEEDS_IN_FOLDER

    view = ctx.state.image_view.z_view
    try:
        z = z_field(ctx, well, _selected(ctx, "channel").strip().lower(), tp_raw, fov_raw)
    except (ValueError, NotImplementedError) as exc:
        logger.info("smFISH: the Z block cannot be read for well %s, so the measured image is shown: %s", well, exc)
        zbar_view.sync_z_bar(ctx, stacks=False, depth=0, measured_index=None, no_input_reason=NEEDS_IN_FOLDER)
        return view, None
    zbar_view.sync_z_bar(ctx, stacks=z.stacks, depth=z.depth, measured_index=z.measured_index,
                         no_input_reason=NEEDS_IN_FOLDER, numbers=z.numbers, total=z.total)
    return view, z


def _smfish_loaded_text(ctx, well: str, fov_raw: str, tp_raw: str, view, z) -> str:
    """The status line: which frame is loaded and, for a dataset of stacks, the chip's sentence (what is shown against what
    the run measured)."""
    text = f"Loaded {well}, field {fov_raw}, {timepoint_label(tp_raw)}."
    if z is None or not z.stacks:
        return text
    chip = field_chip(ctx, view, well=well, fov=fov_raw, tp=tp_raw, depth=z.depth, frame=z)
    return f"{text} {chip}" if chip else text


def _smfish_set_looking_at_input(ctx, looking: bool) -> None:
    """The page shows the input image (or the measured one again): the spot tools say so and are greyed, or come back."""
    ctx.state.smfish.looking_at_input = bool(looking)
    _smfish_refresh_controls(ctx)
    cdf = ctx.widgets.get_or_none("_smfish_cdf_btn")
    if cdf is not None:
        cdf.setEnabled(not looking)
        cdf.setToolTip(controls.SPOTS_OFF if looking else "")


def _smfish_load_input_view(ctx, mk_ref, well: str, fov_raw: str, tp_raw: str, view, z, refit: bool) -> None:
    """Draw the smFISH channel's raw input at *view*, with the mask's outlines dashed. The run's spot counts belong to the
    measured LoG image, so nothing is counted here (the tools are greyed with the reason). A frame that cannot be read at
    the view says why in the image's place and never shows another plane."""
    from review.core.z_bar_view import NEEDS_IN_FOLDER
    from pipeline.zstack import plane_number

    channel = _selected(ctx, "channel").strip().lower()
    notes: dict = {}
    sm = ctx.runtime.smfish
    sm.current_log_img = sm.current_labels = sm.current_sorted_vals = None
    _set_current_volume(ctx, None)
    if z.depth == 0:
        reason = NEEDS_IN_FOLDER
    elif view.kind == "plane" and view.plane_index >= z.depth:
        reason = ragged_text(plane_number(view.plane_index), channel.upper(), z.depth)
    else:
        reason = ""
    image = labels = None
    if not reason:
        try:
            image = read_input_view(ctx, well, channel, tp_raw, fov_raw, view, notes=notes)
        except (ValueError, NotImplementedError) as exc:
            reason = str(exc)
        else:
            labels = read_labels(mk_ref)
            if image is None:
                reason = next(iter(notes.values()), "Failed to load the selected image data.")
            elif labels is None:
                reason = "Failed to load the selected image data."
            elif image.shape != labels.shape:
                reason = (f"The input image is {image.shape} but the mask is {labels.shape}, so the outlines "
                          "cannot be drawn on it.")
    if reason:
        _smfish_set_status(ctx, "")
        _smfish_paint_empty(ctx, reason)
        return
    sm.current_log_img, sm.current_labels = image, labels
    sm.current_sorted_vals = np.array([], dtype=np.float32)
    _smfish_set_status(ctx, _smfish_loaded_text(ctx, well, fov_raw, tp_raw, view, z))
    ctx.state.smfish.fit_on_next_redraw = refit
    _smfish_redraw(ctx)


def _smfish_get_threshold(ctx) -> float:
    """The threshold in the box, or the last one that parsed.

    An unparseable box used to read as ``0.0``, which is not a neutral value
    here: it is the *lowest possible* threshold, so a stray keystroke silently
    counted every spot in every well, and "Apply global threshold" would then
    write those counts across the plate. Falling back to the last value that
    parsed keeps the preview honest while the user is mid-edit, and the status
    line says the box is not a number.
    """
    raw = str(ctx.state.smfish.threshold or "").strip()
    try:
        value = float(raw)
    except ValueError:
        last = ctx.runtime.smfish.last_valid_threshold
        _smfish_set_status(
            ctx, f"Threshold {raw!r} is not a number — still using "
                 f"{0.0 if last is None else last:g}.")
        return 0.0 if last is None else float(last)
    ctx.runtime.smfish.last_valid_threshold = value
    return value


def _set_current_volume(ctx, frame: VolumeFrame | None) -> None:
    """Hold the whole-volume frame the page counts (``None`` for a 2-D dataset or no frame) and forget the totals counted
    for the one before it: they are of a frame, so a new frame must not read them."""
    ctx.runtime.smfish.current_volume = frame
    ctx.runtime.smfish.volume_totals = {}


def _whole_cell_totals_cached(ctx, frame: VolumeFrame, threshold: float) -> tuple[int, int]:
    """The frame's ``(voxels, spots)`` at *threshold*, counted once per (frame, threshold). Counting is a 3-D connected-component
    labelling of the whole stack (seconds for a real frame), and the page redraws on every LUT drag release and overlay toggle,
    none of which changes either number, so the redraw must not pay for it again (CLAUDE.md §5: never block the UI thread)."""
    cache = ctx.runtime.smfish.volume_totals
    if threshold not in cache:
        cache[threshold] = whole_cell_totals(frame.image, frame.labels, threshold)
    return cache[threshold]


def _spots_title(ctx, on_plane: int, threshold: float) -> str:
    """The title over the image: the spots above *threshold* on the drawn image, and, for a whole-volume dataset, the frame's
    two whole-cell totals as the CSV columns count them (voxels above the threshold, and connected spots each counted once),
    with the sentence that the overlay marks the shown plane only. A frame that could not be counted says so instead, with
    the reason, so a volume dataset is never drawn as though it were 2-D."""
    frame = getattr(ctx.runtime.smfish, "current_volume", None)
    if frame is None or not dataset_is_volume(ctx):
        return f"Spots above threshold: {on_plane}"
    if frame.image is None:
        return (f"Spots above threshold on this plane: {on_plane}\n"
                f"Whole cells, in 3-D: not counted, {frame.problem}")
    voxels, spots = _whole_cell_totals_cached(ctx, frame, threshold)
    return (f"Spots above threshold on this plane: {on_plane}\n"
            f"Whole cells, in 3-D: {voxels} voxels, {spots} spots (the outlines and circles mark this plane only)")


def _smfish_redraw(ctx) -> None:
    if ctx.runtime.smfish.current_log_img is None or ctx.runtime.smfish.current_labels is None:
        return
    txt_pri = theme.Colors.text_primary
    thr = _smfish_get_threshold(ctx)
    log_img = ctx.runtime.smfish.current_log_img
    labels = ctx.runtime.smfish.current_labels
    prev_xlim = ctx.runtime.smfish.ax_img.get_xlim()
    prev_ylim = ctx.runtime.smfish.ax_img.get_ylim()
    lut_min_txt = str(ctx.state.smfish.lut_min or "").strip()
    lut_max_txt = str(ctx.state.smfish.lut_max or "").strip()
    try:
        lut_min = float(lut_min_txt) if lut_min_txt else None
    except ValueError:
        lut_min = None
    try:
        lut_max = float(lut_max_txt) if lut_max_txt else None
    except ValueError:
        lut_max = None
    looking = ctx.state.smfish.looking_at_input
    # The input image has no spots: the threshold is the measured LoG image's, so nothing is counted against it.
    ys, xs = (np.array([], dtype=int), np.array([], dtype=int)) if looking else np.where((log_img > thr) & (labels > 0))

    ctx.runtime.smfish.ax_img.clear()
    ctx.runtime.smfish.ax_img.imshow(log_img, cmap="gray", vmin=lut_min, vmax=lut_max)
    sync_lut_slider(ctx)                  # the Display page's slider spans the frame just drawn (design tracker P3)
    # skimage is multi-second to import on cold caches; defer until the
    # first redraw so opening the smFISH tab without analysing data
    # doesn't pay the cost.
    from skimage.segmentation import find_boundaries
    bnd = find_boundaries(labels, mode="outer")
    if looking:
        # Look-only: the outlines belong to the measured image, so they are drawn dashed (a pattern, not a
        # colour) whatever the overlay switch says, and no spot is drawn.
        ctx.runtime.smfish.ax_img.contour(
            bnd.astype(np.uint8), levels=[0.5], colors="red", linewidths=0.5, linestyles=LOOK_ONLY_LINESTYLE
        )
    elif ctx.state.smfish.show_overlays:
        ctx.runtime.smfish.ax_img.contour(
            bnd.astype(np.uint8), levels=[0.5], colors="red", linewidths=0.5
        )
        if xs.size:
            ctx.runtime.smfish.ax_img.scatter(
                xs, ys, s=20, facecolors="none", edgecolors="cyan", linewidths=0.6
            )
    ctx.runtime.smfish.ax_img.set_title(
        controls.SPOTS_OFF if looking else _spots_title(ctx, int(xs.size), thr),
        color=txt_pri, fontsize=theme.PlotType.emph,
    )
    ctx.runtime.smfish.ax_img.set_xticks([])
    ctx.runtime.smfish.ax_img.set_yticks([])
    if ctx.state.smfish.fit_on_next_redraw:
        h, w = log_img.shape[:2]
        ctx.runtime.smfish.ax_img.set_xlim(-0.5, w - 0.5)
        ctx.runtime.smfish.ax_img.set_ylim(h - 0.5, -0.5)
        ctx.state.smfish.fit_on_next_redraw = False
    else:
        ctx.runtime.smfish.ax_img.set_xlim(prev_xlim)
        ctx.runtime.smfish.ax_img.set_ylim(prev_ylim)
    if ctx.runtime.smfish.hover_annot is None:
        ctx.runtime.smfish.hover_annot = ctx.runtime.smfish.ax_img.annotate(
            "",
            xy=(0, 0),
            xytext=(8, 8),
            textcoords="offset points",
            color="white",
            fontsize=theme.PlotType.small,
            bbox=dict(boxstyle="round,pad=0.2", fc="black", ec="white",
                      lw=0.6, alpha=0.8),
        )
        ctx.runtime.smfish.hover_annot.set_visible(False)

    ctx.runtime.smfish.canvas_img.draw_idle()
    _smfish_update_cdf_plot(ctx)


def _smfish_on_img_hover(ctx, event) -> None:
    if ctx.runtime.smfish.current_log_img is None or event.inaxes != ctx.runtime.smfish.ax_img:
        if ctx.runtime.smfish.hover_annot is not None and ctx.runtime.smfish.hover_annot.get_visible():
            ctx.runtime.smfish.hover_annot.set_visible(False)
            ctx.runtime.smfish.canvas_img.draw_idle()
        return
    if event.xdata is None or event.ydata is None or ctx.runtime.smfish.hover_annot is None:
        return
    x = int(round(event.xdata))
    y = int(round(event.ydata))
    h, w = ctx.runtime.smfish.current_log_img.shape[:2]
    if not (0 <= x < w and 0 <= y < h):
        ctx.runtime.smfish.hover_annot.set_visible(False)
        ctx.runtime.smfish.canvas_img.draw_idle()
        return
    if ctx.runtime.smfish.current_labels is None or int(ctx.runtime.smfish.current_labels[y, x]) <= 0:
        ctx.runtime.smfish.hover_annot.set_visible(False)
        ctx.runtime.smfish.canvas_img.draw_idle()
        return
    px = float(ctx.runtime.smfish.current_log_img[y, x])
    ctx.runtime.smfish.hover_annot.xy = (x, y)
    ctx.runtime.smfish.hover_annot.set_text(f"({x}, {y}) = {px:.3f}")
    ctx.runtime.smfish.hover_annot.set_visible(True)
    ctx.runtime.smfish.canvas_img.draw_idle()


def _smfish_on_img_scroll(ctx, event) -> None:
    if shift_held(event):
        zbar_view.scrub_from_scroll(ctx, event)     # Shift + wheel steps a plane a notch; the plain wheel zooms
        return
    if event.inaxes != ctx.runtime.smfish.ax_img or event.xdata is None or event.ydata is None:
        return
    scale = 1 / 1.2 if event.button == "up" else 1.2
    xlim = ctx.runtime.smfish.ax_img.get_xlim()
    ylim = ctx.runtime.smfish.ax_img.get_ylim()
    new_w = (xlim[1] - xlim[0]) * scale
    new_h = (ylim[1] - ylim[0]) * scale
    relx = (event.xdata - xlim[0]) / (xlim[1] - xlim[0]) if xlim[1] != xlim[0] else 0.5
    rely = (event.ydata - ylim[0]) / (ylim[1] - ylim[0]) if ylim[1] != ylim[0] else 0.5
    ctx.runtime.smfish.ax_img.set_xlim(
        event.xdata - new_w * relx, event.xdata + new_w * (1 - relx)
    )
    ctx.runtime.smfish.ax_img.set_ylim(
        event.ydata - new_h * rely, event.ydata + new_h * (1 - rely)
    )
    ctx.runtime.smfish.canvas_img.draw_idle()


def _smfish_on_img_press(ctx, event) -> None:
    if (event.inaxes != ctx.runtime.smfish.ax_img or event.button != 1
            or event.xdata is None or event.ydata is None):
        return
    ctx.runtime.smfish.pan_anchor = (
        event.xdata, event.ydata,
        ctx.runtime.smfish.ax_img.get_xlim(), ctx.runtime.smfish.ax_img.get_ylim(),
    )


def _smfish_on_img_release(ctx, _event) -> None:
    ctx.runtime.smfish.pan_anchor = None


def _smfish_on_img_drag(ctx, event) -> None:
    if (ctx.runtime.smfish.pan_anchor is None or event.inaxes != ctx.runtime.smfish.ax_img
            or event.xdata is None or event.ydata is None):
        return
    x0, y0, xlim0, ylim0 = ctx.runtime.smfish.pan_anchor
    dx = event.xdata - x0
    dy = event.ydata - y0
    ctx.runtime.smfish.ax_img.set_xlim(xlim0[0] - dx, xlim0[1] - dx)
    ctx.runtime.smfish.ax_img.set_ylim(ylim0[0] - dy, ylim0[1] - dy)
    ctx.runtime.smfish.canvas_img.draw_idle()


def _smfish_apply_pressed(ctx) -> None:
    """The band's *Apply global threshold*: counts belong to the measured image, so it does nothing while the page shows the
    input (the button is greyed with the reason; this is for a press that reached it anyway)."""
    if ctx.state.smfish.looking_at_input:
        _smfish_set_status(ctx, controls.SPOTS_OFF)
        return
    _smfish_apply_to_all(ctx)


def _smfish_apply_to_all(ctx) -> None:
    if ctx.runtime.smfish.out_dir is None:
        _smfish_set_status(ctx, "No output loaded.")
        return
    # Re-entrancy guard (audit E18): a double-click otherwise launched two
    # workers writing the same per-well CSVs, and the second launch's
    # ``cancel_event.clear()`` discarded a cancel meant for the first. Reject a
    # second concurrent run; the flag is cleared in ``_done`` on any exit.
    if ctx.runtime.smfish.apply_running:
        _smfish_set_status(ctx, "“Apply global threshold” is already running.")
        return
    channel = _selected(ctx, "channel").strip().lower()
    thr = _smfish_get_threshold(ctx)
    frame = ctx.runtime.smfish.frame
    # The dataset this run belongs to, captured before the worker starts.
    # ``save_threshold`` resolves ``pipeline_info.json`` from whatever
    # ``ctx.state.dataset.data_dir`` says at the moment it is called, and
    # ``_after_csv`` runs after a plate-length pass — long enough for the user
    # to have opened a different dataset. The worker already refuses to write
    # CSVs into a swapped dataset, but it calls ``after_csv_cb`` either way (the
    # wells it did write still have to be picked up), so without this the
    # threshold from the abandoned run lands in the *new* plate's sidecar.
    launch_dir = getattr(ctx.state.dataset, "data_dir", None)

    def _after_csv(shortfall: int = 0) -> None:
        # Runs on the GUI thread via _WorkerBridge.after_csv — see the
        # bridge docstring for why this can't be invoked directly from
        # the worker. Safe to touch widgets and call the refresh chain
        # synchronously.
        current_dir = getattr(ctx.state.dataset, "data_dir", None)
        if current_dir != launch_dir:
            logging.getLogger("review").warning(
                "smFISH threshold not persisted: the run started against %s "
                "but the loaded dataset is now %s. Writing it would stamp one "
                "plate's threshold into another plate's pipeline_info.json.",
                launch_dir, current_dir,
            )
        else:
            try:
                from review.persistence import smfish as _smfish_persist
                _smfish_persist.save_threshold(ctx, channel, thr)
            except Exception:
                logging.getLogger("review").exception(
                    "smFISH threshold persistence failed"
                )

        def _finish() -> None:
            _smfish_refresh_app_cache(ctx)
            if shortfall:
                # The modal is the loudest thing the user sees, so it must not be
                # the one artifact that still says the run finished cleanly. The
                # status line carries the counts; this says which kind of outcome
                # it was and where to look.
                QMessageBox.warning(
                    frame, "smFISH",
                    f"Apply global threshold did not finish: {shortfall} well(s) were not "
                    "written and still hold their previous counts. The log names "
                    "which wells and why.",
                )
                return
            QMessageBox.information(frame, "smFISH", "Apply global threshold finished.")

        _count_edited_cells_then(ctx, _finish)

    # Cancel event used by load_controller / app shutdown to abort
    # the in-flight smFISH run before it overwrites CSVs from a
    # different dataset.
    import threading as _threading
    if ctx.runtime.smfish.cancel_event is None:
        ctx.runtime.smfish.cancel_event = _threading.Event()
    else:
        ctx.runtime.smfish.cancel_event.clear()

    def _done(msg: str) -> None:
        # Clear the busy flag on every terminal path (success / cancel / error)
        # then hand off to the GUI-thread bridge slot (audit E18).
        ctx.runtime.smfish.apply_running = False
        ctx.runtime.smfish.bridge.done.emit(msg)

    ctx.runtime.smfish.apply_running = True
    # Determinate bar over the wells about to be processed, shown before the
    # worker starts so the click has immediate feedback even if the first well
    # takes seconds to decode. Hidden again by the ``done`` bridge signal, which
    # fires on success, cancel, and failure alike.
    _smfish_show_progress(ctx, len(ctx.runtime.smfish.well_to_zip))
    # well_to_csv is the same map the app's loader populated, so the
    # writer hits the exact files the rest of the app reads from — no
    # silent glob mismatches on datasets whose CSVs are named e.g.
    # "<well>.csv" with no underscore prefix.
    apply_global_threshold_async(
        out_dir=ctx.runtime.smfish.out_dir,
        well_to_zip=ctx.runtime.smfish.well_to_zip,
        channel=channel,
        threshold=thr,
        classifier=ctx.runtime.smfish.classifier,
        fov_tp_extractor=ctx.runtime.smfish.fov_tp_extractor,
        status_cb=ctx.runtime.smfish.bridge.status.emit,
        done_cb=_done,
        # Same reason as after_csv below: the worker thread has no event loop,
        # so the bar can only be touched from the GUI thread the bridge's
        # queued signal delivers on.
        progress_cb=ctx.runtime.smfish.bridge.progress.emit,
        # Route the after-csv callback through the bridge so it runs on
        # the GUI thread, not the worker daemon thread. Calling _after_csv
        # directly here would leave QTimer.singleShot + widget access in
        # the worker thread where they silently no-op.
        after_csv_cb=lambda shortfall=0: ctx.runtime.smfish.bridge.after_csv.emit(
            lambda: _after_csv(shortfall)),
        cancel_event=ctx.runtime.smfish.cancel_event,
        expected_data_dir=ctx.runtime.smfish.out_dir,
        well_to_csv=dict(ctx.state.dataset.well_paths),
        volume=dataset_is_volume(ctx),
    )


def _count_edited_cells_then(ctx, then) -> None:
    """Run *then* once the spot counts of the cells a Track editor edited follow the threshold just saved.

    The counts of a reshaped or drawn cell are not in the run's CSV (an edit never rewrites it); the Tracking feature
    counts them in the effective outline at the saved threshold and holds them beside the corrections. That work reads
    images, so it is done on a worker (``mask_source.prepare_edits``) and *then* runs on the window's thread, ahead of the
    cache refresh that would otherwise do it where it is called. A dataset with no saved correction, or a build without
    the Tracking feature, has no such well: *then* runs at once, as it always did. A failed preparation is logged and
    *then* still runs (the refresh counts them where it runs)."""
    from PySide6.QtCore import QCoreApplication

    from core.worker_bridge import run_off_thread
    from review.data import mask_source

    wells = mask_source.edited_wells(ctx, list(ctx.state.dataset.well_paths))
    if not wells:
        then()
        return
    if QCoreApplication.instance() is None:
        mask_source.prepare_edits(ctx, wells)
        then()
        return
    held: list = ctx.runtime.smfish.prepare_bridges
    if held is None:
        held = []
        ctx.runtime.smfish.prepare_bridges = held
    holder: list = []

    def _land() -> None:
        if holder and holder[0] in held:
            held.remove(holder[0])
        then()

    def _failed(message: str) -> None:
        logging.getLogger("review").error(
            "smFISH: the spot counts of the edited cells could not be made for the new threshold: %s", message)
        _land()

    bridge = run_off_thread(lambda: mask_source.prepare_edits(ctx, wells), on_done=lambda _n: _land(),
                            on_failed=_failed)
    holder.append(bridge)
    held.append(bridge)


def _smfish_refresh_app_cache(ctx) -> None:
    replaced = False
    for label in list(ctx.state.dataset.well_paths):
        if label in ctx.state.dataset.cache:
            # Re-read through ``load_and_project``, the one way a frame enters
            # the row cache, so the held well carries every verdict layer again
            # — gating, curation, QC, crop, field and focus — exactly as a well
            # the cache had evicted does when it is next read. Storing the bare
            # parse here left held wells unprojected while evicted ones were not.
            load_and_project(ctx, label)
            replaced = True
    if replaced:
        # A replaced frame invalidates a memoized aggregation of that well
        # exactly as hard as an edited column does. Guarded on something
        # actually having been replaced, so a refresh that found nothing cached
        # does not tick the counter for free.
        ctx.state.dataset.note_rows_changed()
    recalculate_threshold(ctx)
    # The per-well DataFrames now carry new smfish_count values; the
    # stats cache keys do not include CSV content, so without an
    # explicit invalidation every line / bar / scatter aggregate keeps
    # returning the pre-apply numbers.
    from review.core.selection_controller import invalidate_stats_cache
    from review.core.plot_orchestrator import redraw_app
    invalidate_stats_cache(ctx)
    redraw_app(ctx)
    # Refresh the Review CSV table so the smfish_count column on the
    # active well reflects the new counts. The plot redraw above does
    # not touch the Review CSV widget — it lives outside the plot fan-out.
    # A8 D4: invoke the ctx-native ``refresh_review_csv`` via the live callback
    # the Review CSV tab builder stamps on ``ctx.runtime.review`` — avoids both
    # the context's app-escape-hatch field and a cross-feature deferred import
    # into image_browser (the deletability guardrail bans those). ``None`` until
    # the Review CSV tab has been built, in which case there is nothing to refresh.
    refresh_review_csv = ctx.runtime.review.refresh_csv
    if callable(refresh_review_csv):
        try:
            refresh_review_csv()
        except Exception:
            logging.getLogger("review").exception(
                "Review CSV refresh after Apply global threshold failed"
            )
