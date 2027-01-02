"""Live UI view-state persistence — ``view_state`` section of ``persistence.json``.

Captures the user's *view* (active tab, selected wells, active channel /
metric, fold-change scopes, per-plot-tab combos) so reopening a dataset
lands them where they left off. Per-tab combo restore is deferred: the
state is stashed on ``app._view_state_pending`` at load time and popped
into the live widgets the first time each tab becomes active (some tabs
build lazily on first visit).

Save triggers: app close and dataset switch. No continuous autosave —
view changes happen interactively and a save-per-keystroke would burn I/O
for no user benefit.
"""

from __future__ import annotations

import copy

from review.domain.control_ref import ControlRef
from review.domain.line_colors import LINE_COLOR_MODES
from review.domain.response_colors import RESPONSE_COLOR_MODES

import logging
import math

from review.persistence._doc import Dropped
from review.persistence import _doc, member_names
from review.core import fold_change_scopes, view_failed_load as failed_load
from review.core.channel_state_controller import set_active_channel, sync_metric_combos
from review.domain.ratio_models import is_ratio_key
from core.safe import swallow, swallowed
from review.domain.significance import SIGNIFICANCE_LABEL_MODES
from review.domain.time_rescale import coerce_factor, coerce_offset
from review.domain.state_defaults import restore_defaults

_logger = logging.getLogger("review")

# Current on-disk view_state schema. Bump when the shape of the dict below
# changes incompatibly, and register a step in ``_MIGRATIONS`` that upgrades the
# prior version to this one (audit X7) — otherwise a bump silently discards
# every user's saved view. ``snapshot`` stamps this value.
SCHEMA_VERSION = 1

# ``{n: fn}`` where ``fn(state_at_v_n) -> state_at_v_{n+1}``. Empty while only v1
# exists; each future bump adds one step so ``_migrate`` can walk an old saved
# doc forward instead of dropping it.
_MIGRATIONS: dict = {}


def _migrate(state: dict, from_version) -> dict | None:
    """Upgrade a saved ``view_state`` dict to :data:`SCHEMA_VERSION`.

    Returns the migrated dict (with ``schema_version`` stamped), or ``None`` when
    the saved version cannot be reached — an unknown intermediate step, or a doc
    written by a *newer* app than this one (which we can't safely downgrade). The
    caller surfaces that as a discard. A missing / ``None`` version is treated as
    the original, pre-versioning schema (== v1).
    """
    version = from_version if isinstance(from_version, int) else 1
    work = dict(state)
    while version < SCHEMA_VERSION:
        step = _MIGRATIONS.get(version)
        if step is None:
            return None
        work = step(work)
        version += 1
    if version != SCHEMA_VERSION:
        return None  # doc is newer than we understand — don't guess.
    work["schema_version"] = SCHEMA_VERSION
    return work

# Plot sub-tab names that live inside the "Plotting" parent stack — the
# **fallback**, for a context with no feature registry to ask. The live answer
# comes from :func:`_plot_subtabs`, because a hand-written list of leaves is a
# list that stops being complete: Response Curves was added to Plotting and not
# to this tuple, so ``_activate_tab`` sent its name to the *outer* notebook,
# which has no page by that name — Restore applied a saved plot's settings and
# never navigated to it, and a session that quit on that tab reopened elsewhere.
_PLOT_SUBTABS = (
    "Line Graphs", "Bar Plots", "Scatter Plot", "Distribution", "Heat Map",
)


def _plot_subtabs(ctx) -> tuple[str, ...]:
    """The leaves that live inside the Plotting stack, from the registry.

    ``features.sub_leaves("Plotting")`` is the same source ``core/centre_view``
    builds the stack from, so the router and the stack cannot disagree about
    what is in it — including for a profile that ships a subset. Falls back to
    the literal above when there is no registry to ask (a headless context, a
    unit test with a stub window), which is the behaviour every caller had
    before and is right for every leaf that existed when it was written.
    """
    # getattr: written for a caller that passes no context, or a partial one.
    features = getattr(ctx, "features", None)
    sub_leaves = getattr(features, "sub_leaves", None)
    if callable(sub_leaves):
        with swallow("view_state: reading the Plotting leaves from the registry"):
            names = tuple(sub_leaves("Plotting") or ())
            if names:
                return names
    return _PLOT_SUBTABS

# Image-review sub-tab names that live inside the "Image Browser" parent
# QTabWidget. The snapshot records the leaf (via _current_leaf_tab), so restore
# must route the leaf back through the rail entry + sub-tab selection.
_IMAGE_BROWSER_SUBTABS = (
    "Segmentation", "Image Table", "Cell Browser", "Playground",
)


# ── snapshot ───────────────────────────────────────────────────────────────

def _nondefault_export_prefs(ctx) -> dict:
    """Only the export-style prefs the user actually changed.

    Persisting the *full* dict (defaults included) froze the old default into
    ``persistence.json``: a later app version that changed a default would be
    silently overridden by the stale saved value for users who never touched
    it (audit X8). Saving only the diff lets unset keys track future defaults —
    on restore they merge onto the fresh ``DEFAULT_EXPORT_STYLE_PREFS`` copy the
    app is constructed with.
    """
    # heavy: would load PySide6, matplotlib, matplotlib.backends
    from review.core.plot_style import DEFAULT_EXPORT_STYLE_PREFS
    cur = ctx.state.export_prefs.style_prefs or {}
    return {
        k: v for k, v in cur.items()
        if k not in DEFAULT_EXPORT_STYLE_PREFS or v != DEFAULT_EXPORT_STYLE_PREFS[k]
    }


def snapshot(ctx) -> dict:
    """Build a JSON-serialisable view-state dict from current app state."""
    return {
        "schema_version": SCHEMA_VERSION,
        member_names.MARK: True,
        # X14: union back the wells that were saved for datasets/plates not
        # currently loaded (stashed on restore), so a subset-load-then-save does
        # not irreversibly prune wells the current dataset simply doesn't contain.
        "selected_wells": sorted(
            set(ctx.state.selection.selected_wells or [])
            | (ctx.runtime.view_state.absent_wells or set())
        ),
        # Rep-set visibility (which groups are shown on the plots) + solo wells —
        # in group/replicate mode this, not ``selected_wells``, is what drives the
        # plate and the plot, so a plot saved in that mode restores what was shown.
        "selection_visibility": {
            "hidden_ids": [
                str(s.get("id")) for s in (ctx.state.selection.selections or [])
                if s.get("id") is not None and s.get("hidden")
            ],
            "solo_wells": sorted(
                set(ctx.state.selection.active_solo_wells or [])
                | (ctx.runtime.view_state.absent_solo or set())
            ),
        },
        "active_centre_tab": _current_leaf_tab(ctx),
        "active_channel": _channel_key(ctx.state.channel),
        "active_metric": str(ctx.state.channel.active_metric or ""),
        "use_sem": bool(ctx.state.plot.use_sem),
        # Which error bar every plot draws, and whether it draws one: chosen on one page and read by all of them
        # (``plot_state.error_bar_settings``), so they are the view's and not the Bar page's.
        "err_kind": str(ctx.state.plot.bar_err_kind or "sem"),
        "show_mode": str(ctx.state.plot.bar_show_mode or "mean_spread"),
        "use_fov_replicates": bool(ctx.state.plot.use_fov_replicates),
        "show_threshold_line": bool(ctx.state.plot.show_threshold_line),
        "show_significance": bool(ctx.state.plot.show_significance),
        # What the brackets say — stars, the p-value, or both. Captured beside
        # the toggle that draws them for the same reason the value-label format
        # is captured beside its toggle: a saved plot whose brackets quoted
        # their p-values must not come back showing bare asterisks.
        "significance_label_mode": str(
            ctx.state.plot.significance_label_mode or "stars"),
        # The value-label overlay, both halves. Captured for the same reason
        # the threshold marker is: a saved plot whose bars carried their
        # numbers must not come back bare, and one whose numbers were pinned to
        # a format must not come back in a different one.
        "show_value_labels": bool(ctx.state.plot.show_value_labels),
        "value_label_format": str(ctx.state.plot.value_label_format or ""),
        # The Line-graph colour mode. In the top-level plot block rather than a
        # per-tab one because the Line tab has no such block — its draw order is
        # captured here too — unlike the Bar mode, which rides in the bar block
        # beside the rest of that tab's settings. Validated against
        # LINE_COLOR_MODES on the way back in.
        "line_color_mode": str(ctx.state.plot.line_color_mode),
        # The Response Curves colour mode, here for the same reason as the line
        # one: that tab's own block holds the axis, series and timepoint
        # choices, and a colour mode is a statement about the whole figure
        # rather than about which variable is on x. Validated against
        # RESPONSE_COLOR_MODES on the way back in.
        "response_color_mode": str(ctx.state.plot.response_color_mode),
        # The time-axis label correction, both halves. Captured because it
        # changes what every time axis in a restored view reads, and a saved
        # plot whose axis said 4, 8, 12 must not come back saying 1, 2, 3 with
        # no explanation. Saved as two keys rather than one because they are two
        # independent statements about the plate; an older file carrying only
        # ``time_scale`` restores to a zero offset, which is that file's truth.
        "time_scale": float(ctx.state.plot.time_scale),
        "time_offset": float(ctx.state.plot.time_offset),
        # Per-panel legend-trace visibility, the user's Line-graph draw order (the
        # Bar draw order rides in the per-tab block), and the cross-tab focus
        # timepoint — all shape the rendered plot but were previously uncaptured.
        "legend_visible": {
            str(k): bool(v)
            for k, v in (ctx.state.plot.legend_visible or {}).items()
        },
        "line_order_rsets": [str(x) for x in (ctx.state.plot.line_order_rsets or [])],
        "line_order_wells": [str(x) for x in (ctx.state.plot.line_order_wells or [])],
        "focus_timepoint": ctx.state.plot.focus_timepoint,
        # The three sample-variable band settings, in the cross-tab block
        # because that is what they are — every plot pools through
        # ``plot_replicate_sets``, so *Group by* decides what a member is on
        # every page at once, and *Colour by* / *Split by* decorate every bar
        # figure. Captured for the reason ``pool_replicates`` beside them is:
        # **Group by changes what a bar means.** A saved figure grouped by dose
        # that restores ungrouped comes back with different members, different
        # means and a different n, under the same title and with nothing on it
        # saying so — which is the substitution §7 forbids, arrived at through
        # a gap in the snapshot rather than through a bug in the plot.
        # Stored as the variable ids, which is what the state holds; a file
        # whose variable has since been deleted restores to no grouping,
        # exactly as ``refresh_group_by_combo`` and ``plot_replicate_sets``
        # already agree to do for a live selection that goes stale.
        "group_by_variable": str(ctx.state.plot.group_by_variable or ""),
        # Which of its values a plate click has hidden. Without it a restored
        # view draws every dose under a plate the user had trimmed.
        "group_by_hidden_values": sorted(
            ctx.state.plot.group_by_hidden_values or ()),
        "colour_by_variable": str(ctx.state.plot.colour_by_variable or ""),
        "split_by_variable": str(ctx.state.plot.split_by_variable or ""),
        "sub_split_by_variable": str(ctx.state.plot.sub_split_by_variable or ""),
        "fold_change": _snapshot_fold_change(ctx),
        "export_style_prefs": _nondefault_export_prefs(ctx),
        "export_axis_prefs": _snapshot_axis_prefs(ctx),
        "tabs": _snapshot_tabs(ctx),
    }


def _snapshot_axis_prefs(ctx) -> dict:
    """The ``export_axis_prefs`` block: per-figure axis and mark preferences.

    Keys produced by ``plot_style.figure_pref_key``'s fallback are dropped
    rather than written. That fallback spells the key ``fig:<id(fig)>``, a
    memory address — stable within a session and different in the next one, so
    such an entry can never match on reload. Writing it saves nothing and
    accumulates: every session added another dead block to the file, and
    ``figure_prefs`` creates one on *read*, so simply opening a tab grew it.
    A figure that lands here has a real bug behind it (its registry name is
    missing from ``_FIG_PREF_KEY_MAP``), which is why the fallback also warns.
    """
    return {
        str(k): copy.deepcopy(v)
        for k, v in (ctx.state.export_prefs.axis_prefs or {}).items()
        if isinstance(v, dict) and not str(k).startswith("fig:")
    }


def _snapshot_fold_change(ctx) -> dict:
    """The ``fold_change`` block: everything the normalization needs to come back.

    Split out of :func:`snapshot` so it can be exercised against a bare
    ``PlotState`` — the whole-app snapshot needs a built window, which put the
    only round-trip test for this block in the slow lane and left the per-member
    mapping with no fast-lane coverage at all.
    """
    plot = ctx.state.plot
    return {
        "vs_control_on": bool(plot.fc_vs_control_on),
        # The authoritative form: an object, because a string cannot say
        # whether a name means a well or a replicate set and group names
        # are unrestricted free text. ``control_label`` is still written
        # beside it, carrying the plain token, so a rolled-back build finds
        # something it understands rather than nothing.
        "control": (plot.fc_control.to_storage()
                    if plot.fc_control is not None else None),
        "control_label": (plot.fc_control.display_name
                          if plot.fc_control is not None else ""),
        "control_mode": str(plot.fc_control_mode or "single"),
        "control_render": str(plot.fc_control_render or "self"),
        # Written verbatim and unfiltered — entries for members that are not
        # currently plotted are exactly what the retain-don't-drop contract is
        # about, and filtering here would quietly enforce the opposite across a
        # save/load cycle.
        "control_map": {
            str(k): v.to_storage()
            for k, v in (plot.fc_control_map or {}).items()
            if v is not None
        },
        "vs_t0_on": bool(plot.fc_vs_t0_on),
        "baseline_tp": str(plot.fc_baseline_tp or ""),
        "op_ctrl": str(plot.fc_op_ctrl or "ratio"),
        "op_t0": str(plot.fc_op_t0 or "ratio"),
        "order": str(plot.fc_order or "ctrl_first"),
    }


def _current_leaf_tab(ctx) -> str:
    # heavy: would load PySide6
    from review.core.tab_controller import current_centre_tab
    try:
        return str(current_centre_tab(ctx) or "")
    except Exception:
        return ""


def _snapshot_tabs(ctx) -> dict[str, dict]:
    """Capture per-tab combo state for tabs we know how to round-trip.

    Tab files aren't modified — we read from the widget references the
    build functions already stash on ``app``. Lazily-built tabs the user
    never visited this session don't expose those widgets, so we layer
    any leftover entries from ``_view_state_pending`` underneath the
    live snapshot — that's the state we restored at load time and never
    overwrote, so it's still authoritative.
    """
    tabs: dict[str, dict] = {}
    pending = ctx.runtime.view_state.pending or {}
    for name, slc in pending.items():
        if isinstance(slc, dict) and slc:
            tabs[str(name)] = dict(slc)
    # Feature-owned view-state (e.g. Image Table). Each feature declares a
    # ``view_state_io`` hook returning a ``(snapshot, apply)`` pair; we fan out
    # so this module never names the feature. A profiled-out / binary-stripped
    # feature isn't in the registry, so its block simply isn't captured — an
    # existing block from another build survives untouched in ``pending``.
    for d in ctx.features.with_hook("view_state_io"):
        try:
            snapshot, _apply = d.view_state_io()
            blk = snapshot(ctx)
        except Exception:
            _logger.debug("view_state: %s snapshot failed", d.name, exc_info=True)
            continue
        if blk:
            tabs[d.name] = blk
    return tabs


# ── restore ────────────────────────────────────────────────────────────────

def _apply_fold_change(ctx, fc) -> None:
    """Read the ``fold_change`` block back onto ``ctx.state.plot``.

    Every key is guarded, and every enum falls back to its default rather than
    raising: this runs inside :func:`restore`, where an exception costs the
    user the *entire* view state, so a block written by a different build
    should cost its own settings and nothing else.
    """
    if not isinstance(fc, dict) or not fc:
        return
    plot = ctx.state.plot
    if "vs_control_on" in fc:
        plot.fc_vs_control_on = bool(fc.get("vs_control_on"))
    # ``control`` wins when present. A document written before it existed
    # carries only ``control_label``, which is read as a legacy reference and
    # resolved by the precedence it was saved under; the next save writes the
    # concrete form, so the ambiguity is retired once per document rather than
    # living forever.
    if "control" in fc and fc.get("control") is not None:
        plot.fc_control = ControlRef.from_storage(fc.get("control"))
    elif "control_label" in fc:
        plot.fc_control = ControlRef.legacy(fc.get("control_label"))
    if "control_mode" in fc:
        mode_in = str(fc.get("control_mode") or "single")
        plot.fc_control_mode = (
            mode_in if mode_in in ("single", "per_member") else "single")
    if "control_render" in fc:
        render_in = str(fc.get("control_render") or "self")
        plot.fc_control_render = (
            render_in if render_in in ("self", "hidden") else "self")
    raw_map = fc.get("control_map")
    if isinstance(raw_map, dict):
        restored: dict = {}
        for key, raw_ref in raw_map.items():
            ref = ControlRef.from_storage(raw_ref)
            if ref is not None:
                restored[str(key)] = ref
        plot.fc_control_map = restored
    if "vs_t0_on" in fc:
        plot.fc_vs_t0_on = bool(fc.get("vs_t0_on"))
    if "baseline_tp" in fc:
        plot.fc_baseline_tp = str(fc.get("baseline_tp") or "")
    # Legacy single-op snapshot: fan out to both axes via the ``fc_op``
    # property setter so old saved state restores cleanly.
    if "op" in fc:
        op_in = str(fc.get("op") or "ratio")
        plot.fc_op = op_in if op_in in ("ratio", "subtract") else "ratio"
    if "op_ctrl" in fc:
        op_in = str(fc.get("op_ctrl") or "ratio")
        plot.fc_op_ctrl = op_in if op_in in ("ratio", "subtract") else "ratio"
    if "op_t0" in fc:
        op_in = str(fc.get("op_t0") or "ratio")
        plot.fc_op_t0 = op_in if op_in in ("ratio", "subtract") else "ratio"
    if "order" in fc:
        o_in = str(fc.get("order") or "ctrl_first")
        plot.fc_order = o_in if o_in in ("ctrl_first", "t0_first") else "ctrl_first"


def _restore_selected_wells(ctx, state: dict, failed: list[str]) -> None:
    wells = state.get("selected_wells") or []
    if not isinstance(wells, list):
        return
    saved = {str(w) for w in wells if isinstance(w, str)}
    current = set(ctx.state.dataset.well_paths or {})
    valid = saved & current
    # X14: remember wells saved for datasets/plates not currently loaded so
    # ``snapshot`` can re-persist them — a subset load must not prune them.
    ctx.runtime.view_state.absent_wells = saved - current
    # A view saved with nothing selected takes the selection off (Heat Map outlines it); one whose wells are all
    # elsewhere, or that does not say, leaves it.
    if valid or state.get("selected_wells") == []:
        # heavy: would load PySide6
        from review.core.selection_controller import set_selected_wells
        try:
            set_selected_wells(ctx, valid, commit=False)
        except Exception:
            failed.append("selected wells")
            _logger.debug("view_state: set_selected_wells failed", exc_info=True)


def _restore_what_a_member_is(ctx, state: dict) -> None:
    """The choices every plot reads and :func:`snapshot` does not hold: *Observations*, its nanowell *Metric* and whether a
    group's wells are pooled. Only a state that says what they are has them applied: a saved plot's record
    (``saved_plots/collect.py``, ``features/agent/draw.py``), which must not take them from whatever the window shows.
    A saved view says nothing about them."""
    plot = ctx.state.plot
    if isinstance(state.get("pool_replicates"), bool):
        plot.bar_pool_replicates = state["pool_replicates"]
    if state.get("nanowell_metric"):
        plot.nanowell_metric = str(state["nanowell_metric"])
    if state.get("observations") in ("cells", "nanowells"):
        # heavy: would load PySide6, matplotlib, matplotlib.backends
        from review.core.observation_band import refresh_current

        plot.observations = state["observations"]
        # The page may already be the current one, so no page change shows its controls the choice.
        refresh_current(ctx)


def _restore_error_bars(ctx, state: dict) -> dict[str, dict]:
    """The error bars' kind, and whether they are drawn, for every plot at once; returns the pages' blocks, which then say
    nothing about them. A bar page's block has them too, and is all that an older state has: left there they would wait
    for that page to be opened, so the plot restored would be drawn without them, and a choice made meanwhile undone."""
    plot = ctx.state.plot
    blocks = state.get("tabs")
    tabs = {str(k): dict(v) for k, v in blocks.items() if isinstance(v, dict)} if isinstance(blocks, dict) else {}
    said = {key: block.pop(key) for block in tabs.values() for key in ("bar_err_kind", "bar_show_mode") if key in block}
    kind = state.get("err_kind", said.get("bar_err_kind"))
    if kind in ("none", "sem", "sd", "ci95"):
        plot.bar_err_kind = kind
    mode = state.get("show_mode", said.get("bar_show_mode"))
    if mode in ("mean", "mean_spread", "all_pts"):
        plot.bar_show_mode = mode
    return tabs


def _of(kind):
    return lambda value: isinstance(value, kind)


def _factor(value) -> bool:
    if isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


_NAME_LISTS = ("selected_wells", "line_order_rsets", "line_order_wells", "group_by_hidden_values")
#: What a restore calls a setting it cannot read, where that is not its key in words.
_GAP_NAMES = {"use_sem": "error-bar mode", "err_kind": "error-bar kind", "show_mode": "error-bar display",
              "show_threshold_line": "threshold line", "line_color_mode": "line colors",
              "response_color_mode": "response curve colors", "show_value_labels": "value labels",
              "value_label_format": "value-label format", "show_significance": "significance marks",
              "legend_visible": "legend visibility", "line_order_rsets": "draw order", "line_order_wells": "draw order",
              "use_fov_replicates": "FOV replicates", "selection_visibility": "group visibility",
              "active_centre_tab": "page", "active_channel": "channel", "active_metric": "metric", "tabs": "page settings",
              "export_style_prefs": "figure style", "export_axis_prefs": "axis settings"}

#: What each key :func:`snapshot` writes must hold for :func:`restore` to take it; ``null`` is a key that is not there.
#: :func:`usable_view` is the one gate, so what a load reports as unreadable is what is left out.
VIEW_VALUES = {
    **dict.fromkeys(("active_centre_tab", "active_channel", "active_metric", "err_kind", "show_mode",
                     "value_label_format", "group_by_variable", "colour_by_variable", "split_by_variable",
                     "sub_split_by_variable"), _of(str)),
    **dict.fromkeys(("use_sem", "use_fov_replicates", "show_threshold_line", "show_significance",
                     "show_value_labels"), _of((bool, int))),
    **dict.fromkeys(_NAME_LISTS,
                    lambda value: isinstance(value, list) and all(isinstance(item, str) for item in value)),
    **dict.fromkeys(("selection_visibility", "legend_visible", "tabs", "fold_change", "export_style_prefs"), _of(dict)),
    "export_axis_prefs": lambda value: isinstance(value, dict) and all(isinstance(v, dict) for v in value.values()),
    "line_color_mode": lambda value: isinstance(value, str) and value in LINE_COLOR_MODES,
    "response_color_mode": lambda value: isinstance(value, str) and value in RESPONSE_COLOR_MODES,
    "significance_label_mode": lambda value: isinstance(value, str) and value in SIGNIFICANCE_LABEL_MODES,
    **dict.fromkeys(("time_scale", "time_offset", "focus_timepoint"), _factor),
}


def usable_view(view: dict, lost: list | None = None) -> dict:
    """*view* without the values that cannot be read, each of which is given to *lost*. The usable names of a list and
    the usable figures of the axis preferences are kept."""
    lost = [] if lost is None else lost
    out = {}
    for key, value in view.items():
        if value is None and key != "focus_timepoint":
            continue
        if value is not None and key in VIEW_VALUES and not VIEW_VALUES[key](value):
            lost.append(key)
            if key in _NAME_LISTS and isinstance(value, list):
                value = [item for item in value if isinstance(item, str)]
                if not value:
                    continue
            # ``restore`` reports a focus it cannot take itself, so that one is left for it.
            elif key != "focus_timepoint" and not (key == "export_axis_prefs" and isinstance(value, dict)):
                continue
        out[key] = value
    return out


def _gap_names(lost: list) -> list[str]:
    """What a restore calls the keys in *lost*, each once. It names the focused timepoint itself."""
    return list(dict.fromkeys(_GAP_NAMES.get(key, key.replace("_", " ")) for key in lost if key != "focus_timepoint"))


def view_losses(view: dict) -> Dropped | None:
    """What of a saved view cannot be read, for the load's report."""
    lost: list = []
    usable_view(view, lost)
    total = sum(view.get(key) is not None for key in VIEW_VALUES)
    return Dropped(len(lost), total, "value") if lost else None


def restore(ctx, state: dict, *, prefer_home: bool = False, replay: bool = False) -> list[str]:
    """Apply *state* in two phases — cross-cutting now, per-tab deferred.

    Per-tab combo values are stashed on ``ctx.runtime.view_state.pending`` and
    flushed by ``apply_pending_tab_state`` when each tab becomes active.

    *prefer_home* asks for the Home page instead of the snapshot's own
    ``active_centre_tab``. It is for the arrival of a dataset and nothing else;
    every other caller wants the tab the snapshot names, because it is
    re-applying a view the user asked to see rather than opening a folder.

    *replay* is for a caller redrawing a saved view that nobody asked to restore (an export drawing a record again):
    what could not be applied is returned and logged, and not put on screen as something restored.

    Returns the names of the settings that could **not** be restored, in the
    order they were attempted, and empty when everything applied.

    Every block here is applied independently and a failure in one must not
    cost the others: a saved view referring to a channel this dataset does not
    have should still bring back the wells, the draw order and the tab. But
    that means a restore can half-succeed, and it used to do so silently —
    fourteen handlers logged at DEBUG and the function returned ``None``, so a
    caller could not tell a complete restore from one that applied four blocks
    of fourteen. The user asked to see a particular figure, got a different one,
    and nothing said why. :func:`report_restore_gaps` is the other half of
    that: the shortfall is stated on the status line and in the app log, not
    only in a debug breadcrumb.
    """
    failed: list[str] = []
    if not isinstance(state, dict):
        return failed
    lost: list[str] = []
    state = member_names.for_view(ctx, usable_view(state, lost))
    failed.extend(_gap_names(lost))

    # Cross-cutting state — apply eagerly.

    _restore_selected_wells(ctx, state, failed)
    # Rep-set visibility (group mode) — re-apply each selection's hidden flag and
    # the solo-well set so a plot saved in replicate mode restores the groups it
    # was showing. Matched by selection id; absent (older saved plots) → skipped.
    vis = state.get("selection_visibility")
    if isinstance(vis, dict):
        hidden_ids = {str(x) for x in (vis.get("hidden_ids") or [])}
        for sel in (ctx.state.selection.selections or []):
            if sel.get("id") is not None:
                sel["hidden"] = str(sel.get("id")) in hidden_ids
        solo = vis.get("solo_wells")
        if isinstance(solo, list):
            wp = set(ctx.state.dataset.well_paths or {})
            saved_solo = {str(w) for w in solo}
            # X14: preserve solo wells belonging to other datasets (see above).
            ctx.runtime.view_state.absent_solo = saved_solo - wp
            ctx.state.selection.active_solo_wells = saved_solo & wp
        try:
            ctx.coordinator.refresh_sidebar_map()
        except Exception:
            failed.append("group visibility")
            swallowed()

    _restore_what_a_member_is(ctx, state)
    tabs = _restore_error_bars(ctx, state)
    if "use_sem" in state:
        try:
            ctx.state.plot.use_sem = bool(state["use_sem"])
        except Exception:
            failed.append("error-bar mode")
            swallowed()  # was: pass (silent except)

    if "show_threshold_line" in state:
        try:
            ctx.state.plot.show_threshold_line = bool(state["show_threshold_line"])
        except Exception:
            failed.append("threshold line")
            swallowed()

    if str(state.get("line_color_mode")) in LINE_COLOR_MODES:
        try:
            ctx.state.plot.line_color_mode = str(state["line_color_mode"])
        except Exception:
            failed.append("line colors")
            swallowed()

    if str(state.get("response_color_mode")) in RESPONSE_COLOR_MODES:
        try:
            ctx.state.plot.response_color_mode = str(state["response_color_mode"])
        except Exception:
            failed.append("response curve colors")
            swallowed()

    if "show_value_labels" in state:
        try:
            ctx.state.plot.show_value_labels = bool(state["show_value_labels"])
        except Exception:
            failed.append("value labels")
            swallowed()

    if "value_label_format" in state:
        try:
            ctx.state.plot.value_label_format = str(state["value_label_format"] or "")
        except Exception:
            failed.append("value-label format")
            swallowed()

    if "show_significance" in state:
        try:
            ctx.state.plot.show_significance = bool(state["show_significance"])
        except Exception:
            failed.append("significance marks")
            swallowed()

    if "significance_label_mode" in state:
        # Restored through the known set rather than as a free string: this file
        # can be hand-edited and can be written by a later version, and a mode
        # this build does not draw would leave the brackets blank. An
        # unrecognised value falls back to the stars, which is what every build
        # draws.
        try:
            _mode = str(state["significance_label_mode"] or "stars")
            ctx.state.plot.significance_label_mode = (
                _mode if _mode in SIGNIFICANCE_LABEL_MODES else "stars")
        except Exception:
            failed.append("significance label mode")
            swallowed()

    if "show_significance" in state or "significance_label_mode" in state:
        # The page's switch and label picker re-read the state they show (a tab not built yet reads it when it builds).
        ctx.features.call("barplot.refresh_controls", ctx)

    if "time_scale" in state:
        # Through ``coerce_factor`` rather than ``float()``: a hand-edited or
        # truncated file could hold a zero or a negative, which would collapse or
        # mirror every time axis. An unusable value restores the off state.
        try:
            ctx.state.plot.time_scale = coerce_factor(state["time_scale"])
        except Exception:
            failed.append("time scale")
            swallowed()

    if "time_offset" in state:
        # ``coerce_offset`` is the wider door of the two: a negative offset is
        # ordinary and zero is the off state, so only a non-number or a
        # non-finite value is refused. Restored under its own key so a file
        # written before the offset existed leaves it at zero rather than
        # inheriting whatever the previous plate had.
        try:
            ctx.state.plot.time_offset = coerce_offset(state["time_offset"])
        except Exception:
            failed.append("time offset")
            swallowed()

    lv = state.get("legend_visible")
    if isinstance(lv, dict):
        try:
            ctx.state.plot.legend_visible = {str(k): bool(v) for k, v in lv.items()}
        except Exception:
            failed.append("legend visibility")
            swallowed()

    for _key in ("line_order_rsets", "line_order_wells"):
        _val = state.get(_key)
        if isinstance(_val, list):
            try:
                setattr(ctx.state.plot, _key, [str(x) for x in _val])
            except Exception:
                failed.append("draw order")
                swallowed()

    if "focus_timepoint" in state:
        _ft = state.get("focus_timepoint")
        try:
            ctx.state.plot.focus_timepoint = None if _ft is None else float(_ft)
        except Exception:
            failed.append("focus timepoint")
            swallowed()

    for _key in ("group_by_variable", "colour_by_variable", "split_by_variable",
                 "sub_split_by_variable"):
        if _key in state:
            try:
                setattr(ctx.state.plot, _key, str(state.get(_key) or ""))
            except Exception:
                failed.append(_key.replace("_", " "))
                swallowed()
    # A snapshot that states its Split by but predates *Then by* describes a
    # one-level figure. Keeping whatever sub-split is live now would reopen it
    # with a second level of bands nobody saved — the stale-setting failure the
    # present-key rule above otherwise guards against, reached through a key
    # the older file could not have written.
    if "split_by_variable" in state and "sub_split_by_variable" not in state:
        ctx.state.plot.sub_split_by_variable = ""
    # Hidden values go with the grouping they were hidden under: a file that
    # states a grouping restores exactly its own hidden set, empty when it
    # predates the field, rather than keeping whatever is hidden now.
    if "group_by_variable" in state:
        try:
            ctx.state.plot.group_by_hidden_values = {
                str(v) for v in (state.get("group_by_hidden_values") or ())}
        except Exception:
            failed.append("group by hidden values")
            swallowed()

    if "use_fov_replicates" in state:
        # The FOV-spread toggle on Line Graphs / Bar Plots. Set the field, then
        # sync the toggle buttons; ``refresh_fov_btn_state`` is a no-op until
        # those widgets exist (lazy tabs), reading the field directly so a later
        # build still reflects the restored value.
        try:
            ctx.state.plot.use_fov_replicates = bool(state["use_fov_replicates"])
            # heavy: would load PySide6, matplotlib, matplotlib.backends
            from review.core.plot_toggles import refresh_fov_btn_state
            refresh_fov_btn_state(ctx)
        except Exception:
            failed.append("FOV replicates")
            swallowed()  # was: pass (silent except)

    _apply_fold_change(ctx, state.get("fold_change") or {})
    # Push the restored state into any fold-change combos that have already
    # been built. Lazily-built tabs (Bar) pick the values up on first install
    # via _repopulate_*_combo, which read the state directly — so this only
    # matters for combos that exist at restore time (e.g. Line, built eagerly).
    # *Color & split* re-reads the variables restored above for the same reason: a saved plot opened on the tab
    # already on screen changes no tab, which is what re-reads its row otherwise.
    try:
        # heavy: would load PySide6
        from review.core.fold_change_controls_view import _sync_widgets_to_state
        from review.core import decoration_specs
        _sync_widgets_to_state(ctx)
        decoration_specs.refresh_followed(ctx)
    except Exception:
        failed.append("fold-change controls")
        _logger.debug("view_state: fold-change combo sync failed", exc_info=True)

    prefs_in = state.get("export_style_prefs")
    if isinstance(prefs_in, dict):
        # Axis-scoped keys are persisted per-figure (below); strip any that
        # linger in a pre-split saved global dict so they can't leak into every
        # tab (or the batch-export path) on load.
        # heavy: would load PySide6, matplotlib, matplotlib.backends
        from review.core.plot_style import (
            AXIS_SCOPED_PREF_KEYS,
            DEFAULT_EXPORT_STYLE_PREFS,
        )
        clean_in = {k: v for k, v in prefs_in.items() if k not in AXIS_SCOPED_PREF_KEYS}
        existing = ctx.state.export_prefs.style_prefs
        if not isinstance(existing, dict):
            # Seed the full default set before layering the saved (non-default)
            # diff on top. ``export_style_prefs`` is persisted as a diff only, so
            # a bare ``dict(clean_in)`` would leave the prefs missing default keys
            # (crashing the Properties sidebar's bracket reads on restore).
            existing = dict(DEFAULT_EXPORT_STYLE_PREFS)
            ctx.state.export_prefs.style_prefs = existing
        existing.update(clean_in)

    axis_in = state.get("export_axis_prefs")
    if isinstance(axis_in, dict):
        ctx.state.export_prefs.axis_prefs = {
            # Copied whole: a figure's panels are dicts within its own, and an edit made after a restore would otherwise
            # be written into the saved plot it was restored from.
            str(k): copy.deepcopy(v) for k, v in axis_in.items() if isinstance(v, dict)
        }

    # Active channel. Direct field assignment mirrors the active_metric path
    # below: the combos may not exist yet, but ``recalculate_threshold`` (which
    # runs right after view_state.load in load_controller) calls
    # ``update_channel_selector``, which picks the active label off the field we
    # just set — and validates it against the dataset's channels, falling back
    # when the saved channel is stale. We must NOT gate on
    # ``ch in fluor_channels`` here: at view_state.load time ``fluor_channels`` is
    # still EMPTY (populated only later by ``recalculate_threshold``), so that
    # guard dropped every restored channel and each reopen reverted to the default
    # first fluor channel. Setting the field also covers ratio / shape channels,
    # which never appear in ``fluor_channels``.
    ch = state.get("active_channel")
    if isinstance(ch, str) and ch:
        try:
            _restore_channel(ctx, ch)
        except Exception:
            failed.append("active channel")
            _logger.debug("view_state: active_channel restore failed", exc_info=True)

    metric = state.get("active_metric")
    if isinstance(metric, str) and metric:
        # Direct field assignment so tabs built lazily after this point
        # pick up the saved metric for their initial render.
        ctx.state.channel.active_metric = metric
        # Push the value into every metric combo widget that exists right
        # now (e.g. Plotting's band combo _plotting_metric_cb, built early
        # during centre-view construction). Without this the dropdown
        # reverts to its default first item ("Mean Intensity") on app
        # reopen because set_active_metric — which usually drives the
        # combo sync — early-returns when the field is already at the
        # target value. The user then has to "wiggle" the dropdown to
        # force the sync, which was particularly visible when smFISH
        # count was the last-selected metric.
        try:
            sync_metric_combos(ctx, metric)
        except Exception:
            failed.append("metric")
            _logger.debug("view_state: metric combo sync failed", exc_info=True)

    # Re-derive the value column from the *restored* channel + metric. The
    # channel was restored above via set_active_channel, which derived
    # active_val_col from the metric as it stood *before* this metric restore;
    # the metric restore then field-set the metric (and synced combos) but left
    # active_val_col stale. Without this the post-load redraw plots the wrong
    # column until the user toggles the channel. sync_val_col skips ratio/shape.
    try:
        ctx.state.channel.sync_val_col()
    except Exception:
        failed.append("value column")
        _logger.debug("view_state: active_val_col re-derive failed", exc_info=True)

    # Stash per-tab state for deferred apply on first tab visit.
    if tabs:
        ctx.runtime.view_state.pending = tabs

    # Active tab is restored last so its on-change hook triggers any
    # lazy build with cross-cutting state already in place. Drives the
    # nested plotting stack when a plot sub-tab is requested.
    #
    # **Home wins over the saved tab when a dataset is arriving.** Opening a
    # dataset is the moment a user most needs to be told what they just opened —
    # whether its run finished, what is missing from it, what it was run with —
    # and landing instead on whatever page they happened to quit from puts a plot
    # of a plate they have not been oriented to in front of them. That applies to
    # the arrival of a dataset only, which is why it is gated on *prefer_home*: a
    # caller replaying a snapshot the user picked (Saved Plots' Restore) is
    # answering a request to see one particular figure, and sending that to Home
    # would leave the restored settings applied to a tab nobody is looking at.
    target = state.get("active_centre_tab")
    if prefer_home and _has_home(ctx):
        _activate_tab(ctx, "Home")
        return failed
    if isinstance(target, str) and target:
        _activate_tab(ctx, target)
    # After the tab activation, not before: activating a tab triggers its
    # redraw, and those write their own text to the status line. Reporting
    # first would put this message on screen and then have it overwritten
    # before the user could read it.
    _report_unless_arriving(ctx, failed, prefer_home, replay)
    return failed


def _report_unless_arriving(ctx, failed: list[str], arriving: bool, replay: bool = False) -> None:
    """A dataset that is arriving is the loader's to report: it names these with whatever else of the saved state did
    not come back, in one line. A *replay* restores nothing anybody asked for, so its gaps are logged only."""
    if replay:
        if failed:
            _logger.warning("Drawn again without %d saved setting(s): %s.", len(failed), ", ".join(failed))
    elif not arriving:
        report_restore_gaps(ctx, failed)


def report_restore_gaps(ctx, failed: list[str]) -> None:
    """Say on the status line, in a toast and in the app log what did not come back.

    Silence here is the failure mode the whole change exists to remove, so
    this is deliberately not conditional on a debug flag: a restored view that
    differs from the saved one is a wrong answer presented as a right one, and
    the user is the only one who can tell whether the difference matters.
    """
    if not failed:
        return
    msg = f"Restored with {len(failed)} setting(s) missing: {', '.join(failed)}"
    say_gaps(ctx, msg, logged=msg)


def say_gaps(ctx, msg: str, *, logged: str, toast: str = "") -> None:
    """Show *msg* on the status line and in a toast (which says *toast* instead when given), and write *logged*, which may
    be longer, to the app log."""
    _logger.warning("%s.", logged)
    with swallow("view_state: reporting restore gaps"):
        ctx.notify.set_status(msg)
        # About the dataset, not the tab on screen: a tab change must not clear it.
        ctx.notify.status_owner = None
        ctx.notify.toast(toast or msg, kind="warn", msec=12000)


def _has_home(ctx) -> bool:
    """Whether this build has a Home page to land on.

    A feature-subset profile can leave it out entirely, and there the saved tab
    is the best answer available rather than a page that does not exist.
    """
    notebook = getattr(ctx.window, "_notebook", None)
    names = getattr(notebook, "pageNames", None)
    return bool(callable(names) and "Home" in (names() or ()))


def _activate_tab(ctx, name: str) -> None:
    outer = getattr(ctx.window, "_notebook", None)
    if outer is None:
        return
    try:
        if name in _plot_subtabs(ctx):
            outer.setCurrentByName("Plotting")
            sub = getattr(ctx.window, "_plotting_notebook", None)
            if sub is not None:
                sub.setCurrentByName(name)
        elif name in _IMAGE_BROWSER_SUBTABS:
            outer.setCurrentByName("Image Browser")
            sub = ctx.runtime.image_browser.subtabs
            if sub is not None:
                for i in range(sub.count()):
                    if sub.tabText(i) == name:
                        sub.setCurrentIndex(i)
                        break
        else:
            outer.setCurrentByName(name)
    except Exception:
        _logger.debug("view_state: tab activation failed for %r", name, exc_info=True)


#: Tabs whose per-tab block this module snapshots itself. Every other block
#: comes from a feature's ``view_state_io`` hook, so the full set is these plus
#: whatever the registry currently carries — see :func:`owns_tab_block`.
_BUILTIN_TAB_BLOCKS: tuple[str, ...] = ()


def owns_tab_block(ctx, tab_name: str) -> bool:
    """Whether *tab_name* stores per-tab state of its own in a snapshot.

    Lets a caller tell "this saved view has no block for the tab because the tab
    keeps nothing" from "…because it was saved before the tab kept anything".
    The first is normal for most tabs — Line Graphs has no block and never had —
    and the second is a saved view that will silently restore less than the user
    expects, which is worth saying out loud.
    """
    if tab_name in _BUILTIN_TAB_BLOCKS:
        return True
    try:
        d = ctx.features.get(tab_name)
    except Exception:
        return False
    return bool(d is not None and d.view_state_io)


def apply_pending_tab_state(ctx, tab_name: str) -> bool:
    """Pop *tab_name*'s pending state (if any) into live widgets.

    Called from ``_on_tab_change`` so a tab that built lazily still receives
    its restored combo values the first time the user lands on it.

    Returns ``True`` when pending state for *tab_name* was found and applied, so
    the caller can redraw — the apply runs *after* the tab's initial draw, and
    some restored state (the Bar timepoint multi-select, swarm/violin, scatter
    axes) changes what should be plotted.
    """
    pending = ctx.runtime.view_state.pending
    if not pending:
        return False
    state = pending.pop(tab_name, None)
    if not state:
        return False
    try:
        # Feature-owned view-state: resolve the feature's ``view_state_io`` apply half via the registry so this module
        # never names it; a profiled-out tab isn't in the registry, so its pending block is dropped here.
        d = ctx.features.get(tab_name)
        io = d.view_state_io() if (d is not None and d.view_state_io) else None
        if io is not None:
            io[1](ctx, state)
    except Exception:
        _logger.debug("view_state: apply_pending_tab_state(%r) failed", tab_name, exc_info=True)
    return True


# ── save / load entry points ───────────────────────────────────────────────

def save_to_data_dir(ctx) -> None:
    app = ctx.window  # transitional bridge (B4)
    if not app._app_state.dataset.data_dir:
        return
    try:
        state = snapshot(ctx)
    except Exception:
        _logger.exception("view_state: snapshot failed; not saving")
        return
    if app._app_state.dataset.view_at_failed_load is not None:
        state = failed_load.only_what_was_set(ctx, _doc.get_section(ctx, "view_state"), state)
        if state is None:
            return
    _doc.set_section(ctx, "view_state", state)


def forget_the_last_view(ctx) -> None:
    """Drop what the last dataset's saved view left waiting: first the cross-plate "absent" stashes (X14).

    ``restore`` remembers the wells a saved view named that the plate in front
    of it does not hold, so :func:`snapshot` can union them back and a subset
    load does not prune them. Those two sets describe *one particular
    persistence.json*, and they are the only piece of view state that is
    written by ``restore`` and read by ``snapshot`` without either being keyed
    to a data directory — so carrying them into another dataset unions one
    plate's wells into another plate's saved selection.

    ``restore`` reassigns both, but it only runs when the new plate has a
    ``view_state`` section; when it has none the assignment never happens and
    the previous plate's wells survive. Hence a clear that runs before that
    decision rather than inside it.

    The saved settings of pages not visited yet go the same way: applied to a page of the next dataset, they would be
    saved as its own.
    """
    ctx.runtime.view_state.pending = None
    ctx.runtime.view_state.absent_wells = set()
    ctx.runtime.view_state.absent_solo = set()


def default_replicate_unit(ctx) -> None:
    """Count wells as the replicates, which is what a dataset that saved no choice of its own opens with.

    Unlike the rest of the view this is no preference to carry from one dataset to the next: it decides n, the error bars
    and every p-value, and a plate opened after one that counted fields would quietly count fields too. A saved view that
    states the choice restores it right after (:func:`restore`).
    """
    ctx.state.plot.use_fov_replicates = False
    with swallow("showing the default replicate unit on the Statistics controls"):
        # heavy: would load PySide6, matplotlib, matplotlib.backends
        from review.core.plot_toggles import refresh_fov_btn_state
        refresh_fov_btn_state(ctx)


def _channel_key(channel) -> str:
    """The active channel as :func:`restore` can find it again. A ratio is the active one by its bare name, which is no
    channel's; its key names it."""
    return str(channel.active_val_col if is_ratio_key(channel.active_val_col) else channel.active_channel or "")


def _restore_channel(ctx, saved: str) -> None:
    channel = ctx.state.channel
    named = _named_channel(channel, saved)
    if not is_ratio_key(named):
        channel.active_channel = named
    set_active_channel(ctx, named)


def _named_channel(channel, saved: str) -> str:
    """*saved* as :func:`set_active_channel` takes it. A view saved with a ratio's bare name means the ratio."""
    if is_ratio_key(saved) or saved in channel.fluor_channels:
        return saved
    ratio = next((r for r in channel.ratio_metrics if r.name == saved), None)
    return saved if ratio is None else ratio.key()


#: Pages whose settings are a section of the document of their own, written at each change: ``{page: section}``.
_OWN_SECTIONS = {"Nanowells": "nanowell"}


def _without_pages_of_their_own(ctx, state: dict) -> dict:
    """*state* without its copy of a page's settings where the dataset has the page's own section. The copy is as old as the
    last time the window was closed; put on the page at its first visit, it would undo what was saved in the section since."""
    tabs = state.get("tabs")
    if not isinstance(tabs, dict):
        return state
    stale = {page for page, section in _OWN_SECTIONS.items() if isinstance(_doc.get_section(ctx, section), dict)}
    return {**state, "tabs": {page: block for page, block in tabs.items() if page not in stale}}


def load_from_data_dir(ctx) -> list[str]:
    """Restore the arriving dataset's saved view; returns the settings that did not come back, for the loader to say."""
    app = ctx.window  # transitional bridge (B4)
    if not app._app_state.dataset.data_dir:
        return []
    # Before the section is read, and therefore before every path that can
    # return without reaching ``restore``: a plate with no saved view, a doc
    # that cannot be migrated, a section that is not a dict. Each of those
    # left the previous plate's absent wells in place to be re-saved here.
    forget_the_last_view(ctx)
    default_replicate_unit(ctx)
    state = _doc.take_section(ctx, "view_state")
    if not isinstance(state, dict):
        return []
    sv = state.get("schema_version")
    if sv is not None and sv != SCHEMA_VERSION:
        # X7: try to migrate an old doc forward instead of silently dropping the
        # user's entire saved view. Only discard when it genuinely can't be
        # reached (unknown step, or a doc from a newer app).
        migrated = _migrate(state, sv)
        if migrated is None:
            _logger.warning(
                "view_state schema_version=%r cannot be migrated to %d; "
                "ignoring saved state.", sv, SCHEMA_VERSION)
            return ["saved view"]
        _logger.info(
            "view_state migrated from schema_version=%r to %d.", sv, SCHEMA_VERSION)
        state = migrated
    try:
        # The dataset-arrival path, and the only one that lands on Home.
        # The load's own report counts what cannot be read (:func:`view_losses`), so only the rest is named here.
        return restore(ctx, usable_view(_without_pages_of_their_own(ctx, state)), prefer_home=True) or []
    except Exception:
        _logger.exception("view_state: restore failed; continuing with defaults")
        return ["saved view"]


def reset(ctx) -> None:
    """Return every field :func:`snapshot` captures to its default, in place.

    Caller is responsible for confirming with the user — this is destructive.
    Dataset-level state (loaded wells, channels, gating, ratios) is left alone;
    only the user's *view* resets.

    Two properties this has to hold, both of which it previously did not:

    **What resets and what is dropped from disk are the same set.** The old
    version cleared selected wells, the fold-change scopes and three tabs'
    combos, then deleted the whole ``view_state`` section — which also carried
    the time-axis scale, legend visibility, draw order, focus timepoint, error-
    band mode and export preferences. Those stayed on screen and vanished from
    disk, so the app showed one thing and the next open showed another, with
    nothing to indicate a reset had half-happened.

    **The section is re-saved, not deleted.** Writing the post-reset snapshot
    makes screen and disk agree by construction, so a field added to
    ``PlotState`` later cannot reintroduce the divergence: it is reset by
    ``restore_defaults`` and then written in the same state it is displayed in.

    ``active_channel`` / ``active_metric`` are deliberately kept. They are
    derived from the loaded dataset rather than chosen as a preference, and the
    declared default ("") is not a state the app can draw.
    """
    app = ctx.window  # transitional bridge (B4)
    # Selected wells, plus the wells stashed for plates that are not currently
    # loaded — snapshot() unions those back in, so leaving them would re-save a
    # selection the reset just cleared.
    if hasattr(app, "_set_selected_wells"):
        try:
            app._set_selected_wells(set(), commit=False)
        except Exception:
            _logger.debug("reset: clearing selected wells failed", exc_info=True)
    ctx.runtime.view_state.absent_wells = set()
    ctx.runtime.view_state.absent_solo = set()

    # Every cross-tab plot option and fold-change field in one move, including
    # ones added after this function was written.
    restore_defaults(ctx.state.plot)

    # Group visibility + solo are selection state the view owns: a reset shows
    # every group again rather than leaving rows hidden with no visible cause.
    sel = ctx.state.selection
    for s in sel.selections or []:
        s["hidden"] = False
    sel.active_solo_wells = set()

    # Publication-style and per-figure axis preferences.
    restore_defaults(ctx.state.export_prefs)

    try:
        # heavy: would load PySide6
        from review.core.fold_change_controls_view import _sync_widgets_to_state
        from review.core import decoration_specs
        _sync_widgets_to_state(ctx)
        decoration_specs.refresh_followed(ctx)      # as in :func:`restore`
    except Exception:
        _logger.debug("reset: fold-change sync failed", exc_info=True)
    # Per-tab combo defaults.
    ctx.features.call("barplot.reset_view", ctx)
    ctx.features.call("distribution.reset_view", ctx)
    ctx.features.call("scatter.reset_view", ctx)
    # Drop any pending state stashed from a previous restore.
    ctx.runtime.view_state.pending = None
    # A reset is a choice about every setting, so all of it is saved, a failed load or not.
    app._app_state.dataset.view_at_failed_load = None
    # Persist the reset view rather than deleting the section, so the saved copy
    # and the screen cannot disagree about what was reset.
    if app._app_state.dataset.data_dir:
        try:
            save_to_data_dir(ctx)
        except Exception:
            _logger.debug("reset: persistence.json update failed", exc_info=True)
    # Force a redraw on whatever tab is active. The scope coalescer redraws
    # the visible fold-change tab (bar / line) and marks the rest dirty; the
    # default-scope _redraw() handles line / distribution / heat map.
    try:
        fold_change_scopes.redraw_scopes_or_defer(ctx)
    except Exception:
        _logger.debug("reset: scope redraw failed", exc_info=True)
    try:
        app._redraw()
    except Exception:
        _logger.debug("reset: default redraw failed", exc_info=True)


