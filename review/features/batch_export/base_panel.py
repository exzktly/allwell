"""The batch export panel every mode is built on: its page, its groups, its output settings and its figure writing.

Each mode is a subclass in its own module (``line_panel``, ``bar_panel``, ...) that declares what its figure is and
implements ``_mode_key``, ``_mode_title``, ``_build_output_panel`` and ``_run_batch``.
"""

from __future__ import annotations

from review.data.metric_labels import (
    CALCULATED_VAL_LABEL, listable_metric_labels, METRIC_KEY_TO_LABEL, METRIC_LABEL_TO_KEY,
    SYNTHETIC_METRIC_LABEL_TO_KEY,
)

import copy

from review.features.batch_export import _group_card_qss  # noqa: F401 — registers the group card's rule
from ui import theme
from pathlib import Path
from collections.abc import Callable
from importlib import import_module

from PySide6.QtWidgets import (
    QHBoxLayout,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
    QBoxLayout,
)
from matplotlib.figure import Figure as _Figure

from review.features.batch_export._common import (
    BarGroup,
    _PLATE_COLS,
    _PLATE_ROWS,
    _logger,
)
# Qt-free export-execution service (A14 / X3) — safe to import at module level.
from review.features.batch_export.service import save_export_figure
from review.features.batch_export._cell_rows import write_cell_rows
from review.features.batch_export._saved_groups import SHARED_PERSIST_KEY, groups_from_doc, save_groups, store_groups
from review.features.batch_export._destinations import DestinationSpool
from review.features.batch_export._run_mixin import BatchRunMixin, _scroll_into_view, _summarise_notes  # noqa: F401 — re-exported
from review.features.batch_export.variable_select_panel import VariableSelectMixin
from review.features.batch_export._panels import (
    AxesSpec, Panel, pin_scales,
)
# ── ctx-native god-method forms (A8 / Epic-A14 panel conversion) ─────────────
# Foundational-layer (core/domain/data) ctx forms — safe at module scope.
from review.core.lazy import lazy as _lazy
# Saved Plots is one-line removable, so its parameter capture is a proxy rather
# than an import statement — resolved on first call, and never called at all
# unless a run ticked one of the extra destinations.
_capture_params = _lazy("review.features.saved_plots.collect",
                        "capture_params")
from widgets.form_grid import FormGrid
from review.features.batch_export import controls
from review.features.batch_export import _scopes
from review.features.batch_export import _fold_change_row
from review.features.batch_export import _output
from review.features.batch_export import _axes_block
from review.features.batch_export import _group_editor
from review.features.batch_export.state import FORMAT_HINTS, AxesState, ChannelPick, OutputState, TimepointsState
from review.features.batch_export._page import AttrRegistry, FormRows, form_row
from ui.controls.binding import Binder
from ui.controls.build import build_control, render_actions, render_rows
from review.core.plot_style import plot_style_of

_LEFT_MAX_W = 560
_LEFT_MIN_W = 420
from ui import text_roles
from review.domain.plot_members import plot_replicate_sets_loaded
from widgets.card import Card
from ui.page_chrome import PageHeader
from review.data.dataset_dims import dataset_is_volume
from review.domain.metric_registry import channel_supports_metric
from review.domain.ratio_models import is_ratio_key as _is_ratio_key
from review.domain.dataset_name import dataset_display_name
from review.domain.fold_change_state import FoldChangeState






def _rep_sets_loaded(ctx):
    """All rep-sets with >=1 loaded well (hidden included), from typed state."""
    return plot_replicate_sets_loaded(ctx)


# Sibling-feature ctx forms reached through core.lazy proxies — a call, not an
# import statement, so no module-load cycle and no deferred-import-budget hit.
_col_for_scatter_axis = _lazy("review.features.scatter.controller", "col_for_scatter_axis")
_get_all_profile_names = _lazy("review.features.export.style", "get_all_profile_names_ctx")
_ensure_custom_export_profiles = _lazy("review.features.export.style", "ensure_custom_export_profiles_ctx")
# The Line-Graphs tab's shared renderer, reused by the batch line figure (proxy
# is callable, so ``_LineAxes(...)`` constructs the dataclass) — a call, not an
# import statement, so it stays off the deferred-import budget.
_render_line_series = _lazy("review.features.lineplot.controller", "render_line_series")
_LineAxes = _lazy("review.features.lineplot.controller", "LineAxes")






class BatchExportPanel(BatchRunMixin, VariableSelectMixin, QWidget):
    """Defines export groups and runs the export; one subclass per mode."""

    #: Line & bar exports carry the Error-band (SEM/SD) + per-FOV-points spread
    #: controls in their Plot form; scatter panels turn this off.
    _INCLUDES_SPREAD = True

    #: The Plotting leaf whose figure this mode exports. It is what a gallery
    #: record made from a batch figure names as its originating tab, so
    #: Restore takes the user to the tab the figure came from and the deck's
    #: slide badge says where it was drawn. Every mode declares its own; one
    #: that did not would file its figures under another tab's name, which is a
    #: wrong answer rather than a missing one, so
    #: ``tests/test_batch_export_destinations.py`` pins the pairing.
    _SOURCE_TAB: str = ""

    #: Names this mode in the deck's file name (``batch_export_<key>.pptx``) and
    #: in a capture's id. A method rather than an attribute because the scatter
    #: panel is two modes in one class.
    def _mode_key(self) -> str:
        raise NotImplementedError

    #: Every attribute a ``Channel:`` combo built by ``_build_channel_row`` is
    #: stashed under in this mode, in the order a lookup should prefer them.
    #:
    #: **One roster, read by both the repopulate and the read-back**: a combo
    #: named by only one of the two is built, populated on the first show and
    #: never again, so a dataset opened after the panel silently exports against
    #: a channel list from before the load.
    _CHANNEL_COMBO_ATTRS: tuple[str, ...] = ()

    #: The panels this mode's figure draws, in figure order — what the AXES
    #: block offers a row for, and what ``_panels.panel_axes`` lays out. A mode
    #: whose figure is a single axes declares one entry rather than none, so
    #: the axis controls read the same on every mode instead of appearing only
    #: on the stacked ones.
    _PANELS: tuple[Panel, ...] = ()

    #: Which of those share one x axis when drawn together.
    _SHARE_X: tuple[str, ...] = ()

    #: Which panels the **shared X row governs**. Not the same question as
    #: ``_SHARE_X``: that one is about matplotlib's axis linking, this one about
    #: whose x the user is typing into. They come apart on the line mode's CDF,
    #: which plots intensity where its three siblings plot time.
    #:
    #: ``None`` means every drawn panel, which is what a single-panel mode
    #: wants and what a stack whose panels really are one axis wants.
    _X_PANELS: tuple[str, ...] | None = None

    #: The source tab's ``cell_scope_compute`` module, for the per-cell row
    #: export. A dotted module path rather than a proxy, because the modes'
    #: features are removable and the module is resolved only when a run has
    #: actually asked for the rows.
    _CELL_SCOPE: str = ""

    #: The function in it. Named because Scatter's two modes have two: the
    #: aggregate tab's scope is a different plot with different markers and a
    #: different gate layer, and reading the per-cell one for it wrote a file
    #: whose own block said it was about the other page.
    _CELL_SCOPE_FN: str = "cell_scope"

    #: Whether this mode's Channel row carries its own fold-change controls.
    #: False only where the mode normalises through the shared plotting state
    #: rather than through the panel's own — see ``_build_channel_row``.
    _INCLUDES_FOLD_CHANGE = True

    def __init__(
        self,
        ctx,
        parent: QWidget | None = None,
        *,
        use_sidebar_groups: bool = False,
    ) -> None:
        super().__init__(parent)
        self._ctx = ctx
        self._use_sidebar_groups = bool(use_sidebar_groups)
        #: Which slot of ``ctx.runtime.batch_export.export_groups_doc`` this panel reads and writes: every mode's.
        self._persist_key: str = SHARED_PERSIST_KEY
        # Suppress the persistence write-back while we build the UI and hydrate
        # groups from disk (otherwise the initial refresh_group_list would echo
        # the just-loaded groups straight back to a scheduled save).
        self._suppress_persist: bool = True

        _ds = ctx.state.dataset
        default_out = str(_ds.data_dir) if _ds.data_dir else ""
        # The source plot's own Properties style: what a batch figure of that plot is drawn with.
        export_prefs = plot_style_of(ctx, self._mode_key())
        default_fmt = str(export_prefs.get("format", "png")).lower()
        if default_fmt not in {"png", "svg", "eps", "pdf"}:
            default_fmt = "png"
        default_profile = str(export_prefs.get("export_profile", "Custom"))

        #: The Style Preset chosen here, as the preferences it overrides: laid over the source plot's style for this
        #: panel's figures only, never written into any plot's settings.
        self._profile_overrides: dict = {}
        #: What the Output form holds (``state.OutputState``): the folder, the format, the style preset and the
        #: destinations. The form's controls are bound to it (``controls.py``) and a run reads it.
        self._out = OutputState(out_dir=default_out, fmt=default_fmt, profile=default_profile)
        #: The Plot form's Channel / Property pairs, keyed by the attribute their widgets are registered under.
        self._picks: dict[str, ChannelPick] = {}
        #: The Axes block's fields (``state.AxesState``); the run's ``AxesSpec`` is parsed from it once, at the start.
        self._axes = AxesState()
        #: The Timepoints list (``state.TimepointsState``): what the plate offers and which of it this run exports.
        self._tps = TimepointsState()
        self._summary_key: tuple | None = None

        # Panel-local fold-change normalization state. Independent of the
        # plot-tab state so a batch run isn't tied to whatever the on-screen
        # plot has set. Defaults inherited from the app at panel-creation
        # time so opening the panel "feels like" the active plot tab.
        _plot = ctx.state.plot
        self._fc_vs_control_on: bool = bool(_plot.fc_vs_control_on)
        # This panel's own control, seeded from the plot tab and never
        # written back — a batch job must not follow the live figure.
        self._fc_control = _plot.fc_control
        # Per-sample controls are seeded the same way and for the same reason:
        # a panel opened while the tab shows a per-sample figure should export
        # that figure. The panel's own control combo offers no per-sample
        # entry, so the mapping is inherited and not editable here — a member
        # of an export group that the mapping does not name comes out blank
        # and says so, rather than quietly falling back to one control.
        self._fc_control_mode: str = str(_plot.fc_control_mode or "single")
        self._fc_control_map: dict = dict(_plot.fc_control_map or {})
        self._fc_control_render: str = str(_plot.fc_control_render or "self")
        self._fc_vs_t0_on: bool = bool(_plot.fc_vs_t0_on)

        # Hydrate from the persisted export groups (persistence.json), else start
        # empty. Batch-export groups are export-specific, not the Sample-
        # Definition replicate sets — the user opts in to seeding from the app
        # via the "Sync from app" button or the Quick Setup menu.
        self._groups: list[BarGroup] = self._groups_from_persistence()
        self._active_grp = 0 if self._groups else -1
        self._auto_named_group_ids: set[int] = set()
        self._drag_adding = True
        self._drag_visited: set = set()
        #: The extra destinations for the run currently in flight, or ``None``
        #: between runs. Owned by ``_run_batch_jobs``, which is what creates it
        #: and what clears it, so a figure written outside a run cannot reach a
        #: destination belonging to the previous one.
        self._spool: DestinationSpool | None = None
        #: This run's AXES answer, or ``None`` between runs — owned by
        #: ``_run_batch_jobs`` exactly as ``_spool`` is, so a figure rendered
        #: outside a run cannot pick up the previous run's axes.
        self._run_axes: AxesSpec | None = None
        #: Shortfalls this run has hit, or ``None`` between runs. Same
        #: ownership as ``_spool`` and ``_run_axes``.
        self._run_notes: list[str] | None = None
        #: Each figure this run has drawn (``_run.EndedRun.figures``), or ``None`` between runs.
        self._run_figures: list[tuple[str, str, str]] | None = None
        #: Only the scatter panel fills this; declared here so the shared
        #: runner can clear it without knowing which mode it is running.
        self._run_scatter_axes = None
        #: The destinations this run is writing to, or ``None`` between runs.
        #: See :meth:`_destinations` for why it is a snapshot.
        self._run_dests: frozenset | None = None
        #: The style this run's figures are drawn with, read once when it starts (:meth:`_figure_style`), or ``None``
        #: between runs.
        self._run_style: dict | None = None
        #: The run in flight (``_run.ExportRun``) and the handle its worker reaches progress, cancel and the GUI thread
        #: through, or ``None`` between runs. See ``_run_mixin``.
        self._export_run = None
        self._run_ctl = None
        #: The folder this run commits to, the dataset it was started on, and the sentences it reports on success.
        self._run_out_dir: Path | None = None
        self._run_dataset = None
        self._run_staging: Path | None = None
        self._success_text = self._status_text = ""

        self._build_ui()
        if not self._use_sidebar_groups:
            _group_editor.refresh_group_list(self)
        self._suppress_persist = False

    def _build_ui(self) -> None:
        """The page (``_page.py``): the title with Sync from app and Export, then the Groups card beside the card
        holding the Output and Plot forms — stacked when the viewport is too narrow for both."""
        # Sync from app, Clear all and Add group are specs (``controls.SPECS``) kept on the panel by one binder.
        self._cmd_binder = Binder(controls.PanelStore(self))
        page = QVBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(theme.Spacing.md)
        page.addWidget(self._build_page_header())
        outer = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        outer.setSpacing(theme.Spacing.md)
        page.addLayout(outer, 1)

        right = Card("Output")
        output = FormGrid(right)
        right.body().addWidget(output)
        right.body().addWidget(text_roles.section_heading("Plot", right))
        plot = FormGrid(right)
        right.body().addWidget(plot)
        self._build_output_panel(output, plot)
        _output.build_foot(self, right.body())
        right.body().addStretch(1)

        if self._use_sidebar_groups:
            outer.addWidget(right, 1)
            return

        left = Card("Groups", commands=_group_editor.build_group_commands(self))
        left.setMinimumWidth(_LEFT_MIN_W)
        left.setMaximumWidth(_LEFT_MAX_W)
        _group_editor.build_group_editor(self, left.body())
        outer.addWidget(left)
        outer.addWidget(right, 1)

        # Handles for the responsive stack/unstack (see apply_split_orientation).
        self._split_outer = outer
        self._split_left = left
        self._split_right = right
        self._split_right_index = 1   # left(0), right(1)

    def _mode_title(self) -> str:
        """The mode's name, as the page's mode bar spells it (``_modes``)."""
        raise NotImplementedError

    def _build_page_header(self) -> QWidget:
        """"Batch Export · <mode>", with a quiet Sync from app and the primary Export."""
        sync, cancel = render_actions([spec for spec in controls.SPECS if spec.id in ("sync", "cancel_export")],
                                      self._cmd_binder)
        self._cancel_btn = cancel
        # The page's one primary: a spec (``controls.SPECS``), greyed with its reason for the length of a run. A
        # primary is refused by ``render_actions`` (a foot row owns it), so it is built and attached here.
        export = next(spec for spec in controls.SPECS if spec.id == "export")
        widget, adapter = build_control(export, None, store=self._cmd_binder.store)
        self._cmd_binder.attach(export, widget, adapter, home=export.place.home)
        AttrRegistry(self).register(export.registry, widget)
        return PageHeader(f"Batch Export \u00b7 {self._mode_title()}", self, commands=(sync, cancel, self._run_btn))

    def resizeEvent(self, event) -> None:  # Qt override
        super().resizeEvent(event)
        self.apply_split_orientation()

    def apply_split_orientation(self, avail: int | None = None) -> None:
        """Side-by-side when the pane is wide enough for both panels, otherwise
        stacked vertically (the Groups card on top, Output and Plot below) so nothing is
        pushed off-edge.

        *avail* is the width actually available to the panel — the enclosing
        scroll area's viewport width, pushed in by ``_ResponsiveScroll`` (tab_view).
        We must NOT use ``self.width()``: with horizontal scroll off the panel is
        pinned to its own side-by-side minimum (wider than the viewport), so its
        width never reflects the narrow window and the flip would never fire. The
        flip point is the panels' real side-by-side minimum, with hysteresis so a
        scrollbar toggling near it doesn't oscillate the orientation."""
        if self._use_sidebar_groups or not hasattr(self, "_split_outer"):
            return
        if avail is None:
            avail = self._viewport_width()
        # Each side's *effective* minimum: an explicit ``setMinimumWidth`` (the
        # group editor's ``_LEFT_MIN_W``) overrides the size hint, so reading the
        # hint alone under-counted the side-by-side width by the difference and
        # the panel stayed side by side in a viewport it did not fit, with no
        # horizontal scroll bar to reach the rest.
        need = (self._effective_min_width(self._split_left)
                + self._effective_min_width(self._split_right)
                + max(0, self._split_outer.spacing()) + 24)
        stacked_now = (self._split_outer.direction()
                       == QBoxLayout.Direction.TopToBottom)
        if not stacked_now and avail < need:
            stack = True
        elif stacked_now and avail > need + 60:   # hysteresis
            stack = False
        else:
            return  # no change needed
        self._split_outer.setDirection(
            QBoxLayout.Direction.TopToBottom if stack
            else QBoxLayout.Direction.LeftToRight)
        # Stacked: the plate map takes the full width; side-by-side: keep it capped.
        self._split_left.setMaximumWidth(16777215 if stack else 560)  # QWIDGETSIZE_MAX
        # Right panel fills leftover horizontal space when side-by-side; when
        # stacked it should sit at its natural height (no vertical slack grab).
        self._split_outer.setStretch(self._split_right_index, 0 if stack else 1)

    @staticmethod
    def _effective_min_width(widget: QWidget) -> int:
        """The narrowest *widget* can be laid out: its explicit minimum width
        when one is set, else its minimum size hint — whichever is larger."""
        return max(widget.minimumWidth(), widget.minimumSizeHint().width())

    def _viewport_width(self) -> int:
        """Width available to the panel: the enclosing QScrollArea's viewport,
        else this widget's own width as a fallback."""
        g = self.parentWidget()
        while g is not None:
            if isinstance(g, QScrollArea):
                return g.viewport().width()
            g = g.parentWidget()
        return self.width()

    def _plate_press(self, tok: str) -> None:
        """Left-press on *tok*: latch the gesture's polarity and apply it.

        Whether the whole drag adds or removes is decided by the well it
        started on, so dragging across a group's own wells removes them and
        dragging across empty ones adds — one gesture, one direction, rather
        than each well toggling under the cursor.
        """
        if tok not in self._ctx.state.dataset.well_paths:
            return
        grp = _group_editor.active_group(self)
        if grp is None:
            return
        self._drag_adding = tok not in grp.wells
        self._drag_visited = set()
        _group_editor.apply_drag(self, tok)

    def _plate_dragged(self, tok: str) -> None:
        _group_editor.apply_drag(self, tok)

    def _plate_release(self) -> None:
        if self._drag_visited:
            # The variable row's last message described the group before this
            # drag; leaving it would describe a group that no longer exists.
            self._vsel_say("")
            _group_editor.refresh_map(self)
            _group_editor.refresh_group_list(self)
        self._drag_visited = set()

    def _build_output_panel(self, output: FormGrid, plot: FormGrid) -> None:
        """The Output form (where the files go) and the Plot form (what each figure draws)."""
        raise NotImplementedError

    def _build_channel_row(self, form: FormGrid, *, attr: str,
                           include_fraction: bool = False) -> None:
        """Add the Channel and Property rows (and Fold change, where the mode offers it).

        The channel combo is populated from ``_all_export_channels()`` so
        ratios are listed alongside real fluor channels. The Property combo
        lets the batch export pick the intensity flavour (Mean / Total /
        Max / Min / Std / smFISH Count) independently of the plot-tab
        Plotting's band — and collapses to ``Calculated Val`` when the channel
        resolves to a ratio key.

        The two combos are stashed at ``self.<attr>`` and ``self.<attr +
        "_metric">`` so the panel's ``_run_batch`` can read them.
        """
        channels = self._all_export_channels()
        default = str(self._ctx.state.channel.active_channel or "")
        # Whether this row's Property list offers ``Fraction above threshold`` and ``Events above threshold`` — the
        # entries that are not intensity columns. It is part of the pair's state rather than an argument to the
        # builder, because the list is also rebuilt from the channel's own change and from
        # ``_refresh_channel_combos``, neither of which is holding the flag; a flag only the build path knew would give
        # the row the fraction once and drop it the first time the channel moved.
        pick = ChannelPick(channel=default if default in channels else channels[0],
                           include_fraction=bool(include_fraction))
        self._picks[attr] = pick
        self._reconcile_metric(attr)
        channel_spec, property_spec = controls.channel_specs(attr)
        rows = FormRows(form)
        rows.hugged = True
        render_rows(rows, [channel_spec], self._cmd_binder, registry=AttrRegistry(self))
        getattr(self, attr).setMinimumWidth(theme.Metrics.combo_min_w)
        render_rows(rows, [property_spec], self._cmd_binder, registry=AttrRegistry(self))
        getattr(self, f"{attr}_metric").setMinimumWidth(theme.Metrics.combo_min_w)
        self._cmd_binder.refresh()

        # Fold-change controls get their own row below the Channel/Property
        # row — keeping them on the same line caused widget overlap on
        # narrower panel widths.
        #
        # Not on every mode. The line, bar and scatter exports normalise through
        # this panel's *own* fold-change state, deliberately independent of the
        # plot tab; Response Curves normalises inside its collector, off the
        # shared ``ctx.state.plot`` fold-change state that every plotting page
        # shares. A panel-local control there would be a switch that does
        # nothing — offered, moved, and silently ignored by the export it
        # appears to configure — so that mode says where the setting lives
        # instead of duplicating it. See ``_INCLUDES_FOLD_CHANGE``.
        if not self._INCLUDES_FOLD_CHANGE:
            return
        fc_row = QHBoxLayout()
        _fold_change_row.build_fold_change_widgets(self, fc_row)
        fc_row.addStretch(1)
        form_row(form, "Fold change", fc_row)

    def _channel_options_for(self, attr: str) -> list[str]:
        """What the Channel list of the pair kept under *attr* offers: every export channel, unless the mode's own
        axis rows list another set (Scatter's)."""
        return self._all_export_channels()

    def _all_export_channels(self) -> list[str]:
        """Fluorescence channels + ratio metrics available for batch export."""
        channels = list(self._ctx.state.channel.fluor_channels or [])
        if not channels:
            channels = ["gfp"]
        for r in (self._ctx.state.channel.ratio_metrics or []):
            lbl = r.display_label()
            if lbl and lbl not in channels:
                channels.append(lbl)
        return channels

    def _property_items(self, attr: str) -> list[tuple[str, bool]]:
        """The Property list of the pair kept under *attr*: ``(label, offered)`` for the channel it now names.

        Mirrors :py:meth:`runtime_app.ReviewApp._populate_metric_combo`: a ratio channel collapses to the single
        ``Calculated Val`` entry; a real channel shows the full ``METRIC_ORDER`` set (and, where the row offers them,
        the fraction entries), with ``smFISH Count`` not offered unless the channel is an smFISH one."""
        pick = self._picks[attr]
        ratio_key = self._ctx.state.channel.label_to_channel_key.get(pick.channel)
        if ratio_key and _is_ratio_key(ratio_key):
            return [(CALCULATED_VAL_LABEL, True)]
        items = listable_metric_labels(volume=dataset_is_volume(self._ctx))
        if pick.include_fraction:
            items += list(SYNTHETIC_METRIC_LABEL_TO_KEY)
        state = self._ctx.state.channel
        return [(label, channel_supports_metric(METRIC_LABEL_TO_KEY.get(label, ""), pick.channel, state))
                for label in items]

    def _reconcile_metric(self, attr: str) -> None:
        """Keep the pair's Property inside what its channel offers: the one it had if still listed, else the
        shared band's metric (``Mean Intensity`` when that names none)."""
        pick = self._picks[attr]
        labels = [label for label, _offered in self._property_items(attr)]
        if pick.metric in labels:
            return
        fallback = METRIC_KEY_TO_LABEL.get(self._ctx.state.channel.active_metric, "Mean Intensity")
        pick.metric = fallback if fallback in labels else labels[0]

    def _set_pick(self, attr: str, field: str, value: str) -> None:
        """The state half of the Channel / Property controls: set the field, then settle the Property list."""
        setattr(self._picks[attr], field, value)
        if field == "channel":
            self._reconcile_metric(attr)

    def _selected_export_metric_key(self, channel_attr: str) -> str:
        """Return the metric key (``mean_intensity`` / ``total_intensity`` / …)
        for the Property combo paired with ``channel_attr``. Falls back to
        ``app._app_state.channel.active_metric`` when the combo is missing or shows
        ``Calculated Val`` (ratio path — caller resolves the column via
        :py:meth:`_export_val_col_for`)."""
        pick = self._picks.get(channel_attr)
        if pick is None:
            return self._ctx.state.channel.active_metric or "mean_intensity"
        label = pick.metric
        # The fraction (and the events count beside it) is not one of the
        # intensity flavours and is absent from
        # ``METRIC_LABEL_TO_KEY`` by design, so a plain ``.get`` on it falls
        # through to the *shared band's* metric — a row reading "Fraction above
        # threshold" exporting mean intensity, in a file titled for the
        # fraction. Only the rows that offer it can produce it, so nothing else
        # changes for the modes that do not.
        if label in SYNTHETIC_METRIC_LABEL_TO_KEY:
            return SYNTHETIC_METRIC_LABEL_TO_KEY[label]
        return METRIC_LABEL_TO_KEY.get(
            label, self._ctx.state.channel.active_metric or "mean_intensity",
        )

    def _app_val_col_scope(self, val_col: str):
        return _scopes.app_val_col_scope(self, val_col)

    def _app_group_scope(self, grp: BarGroup):
        return _scopes.app_group_scope(self, grp)

    def _fold_change_control_refs(self) -> list:
        """The control references this mode's export will actually normalise by.

        This panel's own, seeded from the plot tab at construction and never
        written back, because a batch job must not follow the live figure — and
        the panel's Control combo is what edits it.

        A mode with **no** fold-change controls of its own overrides this. Its
        collector reads the shared state live, so this snapshot is not what its
        export normalises by: taken at construction, a control the user set on
        the plotting band *after* opening the mode would be missing from the
        list, its replicate set would never be carried into the group scope,
        and ``resolve_control_wells`` — which scans exactly that scope — would
        find nothing. The figure then comes out empty under a y axis reading
        "÷ DMSO", while the plotting tab draws the same group correctly.
        """
        return [self._fc_control, *(self._fc_control_map or {}).values()]

    def _export_val_col_for(self, channel_attr: str) -> str:
        """Resolve the (Channel, Property) pair to a CSV column / ratio key.

        Routes through ``app._col_for_scatter_axis`` (the same helper the
        per-tab plot uses) so ratio labels become ``ratio:<name>`` and
        real channels become ``<channel>_<metric>``.
        """
        pick = self._picks.get(channel_attr)
        channel = pick.channel if pick is not None else (self._ctx.state.channel.active_channel or "")
        metric_key = self._selected_export_metric_key(channel_attr)
        return _col_for_scatter_axis(self._ctx, channel, metric_key)

    def _resolved_channel_key(self, channel_entry: str) -> str:
        """Resolve a channel-combo entry to the key the rest of the app uses.

        The combo lists real fluor channels by their bare token ("gfp")
        and ratios by their display label ("GFP/MCHERRY"). Cell Gating
        thresholds and fluor gates are keyed by the bare token / full
        ratio key (``ratio:<name>``), not the display label, so any
        threshold or gate lookup needs to translate the display form
        back to its canonical key first — otherwise the lookup misses,
        the helper falls back to its default (50.0 for ThreshFracOn),
        and a ratio batch ends up filtering every cell out.
        """
        mapping = self._ctx.state.channel.label_to_channel_key
        resolved = mapping.get(channel_entry)
        if resolved:
            return resolved
        return channel_entry

    def _refresh_channel_combos(self) -> None:
        """Repopulate channel combo-boxes from the current app state.

        Called from ``showEvent`` so that channels loaded after the panel was
        first constructed (e.g. after the user opens a data directory) appear
        without requiring a restart.
        """
        self._refresh_pick_channels(self._CHANNEL_COMBO_ATTRS)

    def _refresh_pick_channels(self, attrs) -> None:
        """Keep each pair in *attrs* on a channel its list still offers, and its Property inside what that channel
        offers, then refresh the controls."""
        for attr in attrs:
            pick = self._picks.get(attr)
            if pick is None:
                continue
            channels = self._channel_options_for(attr)
            if pick.channel not in channels and channels:
                pick.channel = channels[0]
            # The channel may now resolve to a ratio key: the Property list follows.
            self._reconcile_metric(attr)
        self._cmd_binder.refresh()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._refresh_channel_combos()
        # Variables arrive with a dataset, often opened after this panel was built.
        self._vsel_refresh_variables()
        if getattr(self, "_fc_ctrl_combo", None) is not None:
            _fold_change_row.repopulate_fc_control_combo(self)

    def _selected_export_channel(self) -> str:
        """Return the channel currently picked in the channel row, falling
        back to ``app._app_state.channel.active_channel`` when the row hasn't been built."""
        for attr in self._CHANNEL_COMBO_ATTRS:
            pick = self._picks.get(attr)
            if pick is not None and pick.channel.strip():
                return pick.channel.strip()
        return str(self._ctx.state.channel.active_channel or "")

    def _batch_style(self) -> dict:
        """The style this panel's figures are drawn with: the source plot's Properties style, and the Style Preset
        chosen here over it."""
        return {**plot_style_of(self._ctx, self._mode_key()), **self._profile_overrides}

    #: Whether the mode offers the raw per-cell CSV (*Also write*). Nanowells does not: a nanowell's cells are in
    #: the run's own cell table, and the figure's numbers are the summary CSV the mode always writes.
    _WRITES_CELL_ROWS = True

    def _on_output_refreshed(self) -> None:
        """What follows the Output state: the format's description, and the run summary once a destination changed."""
        hint = getattr(self, "_fmt_hint", None)
        if hint is not None:
            hint.setText(FORMAT_HINTS.get(self._out.fmt, ""))
            hint.setEnabled(bool(self._out.to_files))
        o = self._out
        key = (o.to_files, o.to_deck, o.to_gallery, o.cell_rows)
        if key != self._summary_key:
            self._summary_key = key
            _output.refresh_run_summary(self)

    def _build_output_tail(self, form: FormGrid) -> None:
        """The spread rows and the Axes block, at the end of the Plot form.

        Each mode calls it from its own :meth:`_build_output_panel`, after the rows that say what its axes *are*:
        Scatter picks a channel per axis and Response the dose variable, and an Axes block above those rows would
        ask for a range on an axis the user had not chosen yet."""
        if self._INCLUDES_SPREAD:
            _output.build_spread_settings_rows(self, form)
        _axes_block.build_axes_rows(self, form)

    #: What this mode's x axis actually is, for the X row's label. Named per
    #: mode because "X:" over a row of numbers says nothing about what unit to
    #: type: the line stack's x is time, Response's is the dose variable, and
    #: Scatter's is whatever channel its X axis was pointed at.
    _X_ROW_LABEL = "X (time, h)"

    #: What the single-panel modes' one y row is called. Not the panel's own
    #: name: under a row called "X …" the only reading that makes the pairing
    #: obvious is "Y …", and calling it "Plot:" actively obstructed it —
    #: nothing else in the block said these were the *y* limits.
    _Y_ROW_LABEL = "Y"

    #: False where the mode's x is **categorical** — one position per group
    #: member, as the bar stack draws. A numeric bound there is not a zoom, it
    #: is three bars crushed into the left of the frame, and a log scale on it
    #: is meaningless. The row is not offered rather than offered and ignored.
    _X_IS_NUMERIC = True

    #: False where the mode already owns a scale control that does something
    #: this generic combo cannot. The scatter modes' ``X log`` / ``Y log``
    #: checkboxes apply ``log10(v + 1)``, chosen so cells at zero stay on the
    #: figure; a plain log scale drops them. Two controls for one axis is worse
    #: than either, and the one to keep is the one that is not lossy — so the
    #: combo is not offered there rather than offered and silently overriding.
    _AXES_SCALE_OFFERED = True

    @staticmethod
    def _scale_combo_labels() -> tuple[str, ...]:
        """What this mode's scale entries are called.

        Overridable because "Auto" is not equally informative everywhere: on a
        figure that derives its own log axis from the data, saying what it
        derives it *from* is the difference between a neutral default and a
        stated rule.
        """
        return tuple(label for label, _value in _axes_block.SCALE_CHOICES)

    def _has_saved_plots(self) -> bool:
        """Whether the deck writer and the gallery are in this build.

        Both are Saved Plots' code — the record, and the writer that turns a
        captured SVG into PowerPoint shapes — so in a profile without that
        feature neither destination is offered. Absent rather than disabled: a
        greyed checkbox says "not now", and this is "not in this build", which
        are different sentences and only one of them is true.
        """
        return self._ctx.features.get("Saved Plots") is not None

    #: What this mode's summary CSV holds, in the words its own info text used.
    _SUMMARY_CSV_LINE = "One CSV with per-member time-series data"

    #: How the figure bullet opens. A mode whose run writes more than one
    #: figure per group says so here, because "One figure" beside a folder of
    #: forty is the kind of quietly wrong sentence this whole block replaced.
    _SUMMARY_FIGURE_LEAD = "One figure"

    #: Appended to the figure bullet, where a mode has more to say about what
    #: one figure *is*. The line mode's members are the thing worth naming.
    _SUMMARY_FIGURE_NOTE = ("one line per group member (ReplicateSet = mean of "
                            "its wells, Solo well = raw)")

    def _summary_figure_lead(self) -> str:
        """Overridden where a control decides how many figures a group gets."""
        return self._SUMMARY_FIGURE_LEAD

    def _summary_figure_note(self) -> str:
        return self._SUMMARY_FIGURE_NOTE

    def _summary_csv_line(self) -> str:
        return self._SUMMARY_CSV_LINE

    def _extra_summary_signals(self) -> list:
        """Mode-specific signals that change what the summary says.

        Connected by :func:`_output.wire_run_summary` alongside the shared
        checkboxes. A mode that derives part of its summary from one of its
        own controls and does not list that control's signal here has written
        a summary that is right until the control is touched, which is the
        failure the derived block exists to end.
        """
        return []

    def _summary_footnotes(self) -> list[str]:
        """Mode-specific closing lines, unchanged from the old static text."""
        return [
            ("Groups come from Home \u2192 Sample Map \u2192 Replicates."
             if self._use_sidebar_groups
             else "Groups are defined in the Groups card."),
            "No statistics are computed across group members.",
            "SD/SEM is only computed within a ReplicateSet.",
        ]

    def _out_path(self, write_dir, name: str) -> Path | None:
        """Where one of a job's files goes, or ``None`` when it writes none.

        **The one place a per-group output path is built**, on every mode, so
        "does this run produce files at all" is answered once rather than at
        each of the sites that would otherwise each have to remember — ten of
        them across four modules, seven feeding a ``with open(...)`` and the
        rest a ``savefig`` — and a mode that grows an eleventh gets the answer
        by asking here. ``tests/test_batch_export_destinations.py`` holds every
        site to it.

        ``None`` means "skip this write" at every call site, rather than a
        path into somewhere harmless: a run that was told to write no files
        must not create one, not even a temporary one it deletes.
        """
        if not _output.wants_image_files(self):
            return None
        return Path(write_dir) / name

    def _wants_cell_rows(self) -> bool:
        # Gated on the folder too: the per-cell CSV *is* a file in it, so a run
        # writing no files cannot write this one either. The checkbox greys
        # out to say so rather than staying tickable and doing nothing.
        chosen = _output.destinations(self)
        return "cells" in chosen and "files" in chosen

    def _cell_scope_kwargs(self, *, val_col: str | None,
                           timepoints=None) -> dict:
        """What this mode overrides on its source tab's scope.

        The scope a tab builds reads that tab's own controls — its column, its
        ticked timepoints, its axis combos — and a batch run overrides every
        one of them. Read unmodified, the per-cell file described **the plot on
        screen**, filed beside and named for a figure of something else: a bar
        run over t=24 and t=48 wrote two files of whatever timepoint the Bar tab
        happened to be on, each internally consistent, each naming a timepoint
        it did not contain.

        So each mode says what it exported, and the tab's own scope builder
        takes it. Overriding rather than rebuilding keeps one definition of what
        each tab's population *is* — its markers, its gate layer, its
        threshold rule — which is the half no batch panel should be restating.
        """
        kwargs: dict = {}
        if val_col is not None:
            kwargs["val_col"] = val_col
        if timepoints is not None:
            kwargs["timepoints"] = tuple(float(t) for t in timepoints)
        return kwargs

    def _write_cell_rows_for(self, grp, write_dir, stem: str,
                             *, val_col: str | None = None,
                             timepoints=None) -> None:
        """Write this group's per-cell CSV, if the run asked for one.

        **Enters the group scope itself**, for the reason
        :meth:`_capture_group_params` does: the scope the mode's source tab
        builds reads the *live* selections through
        ``cell_scope_compute.plotted_wells``, and the panels differ about
        whether a render has already established them — the line mode renders
        inside the scope and the bar mode never enters it at all. Relying on an
        ambient scope would give every bar group's file the same wells under a
        different group's name, which is a plausible file of the wrong cells.

        A shortfall is recorded, never raised. The figure and the summary CSV
        are what the run was primarily asked for, and losing them to a problem
        with an extra file would be the wrong trade — but it is not silent
        either: the note reaches the run's own report.
        """
        if not self._wants_cell_rows():
            return

        try:
            scope_module = import_module(self._CELL_SCOPE)
            build = getattr(scope_module, self._CELL_SCOPE_FN)
            column = val_col or self._ctx.state.channel.active_val_col
            kwargs = self._cell_scope_kwargs(val_col=val_col,
                                             timepoints=timepoints)
            with self._app_group_scope(grp), self._app_val_col_scope(column):
                scope = build(self._ctx, **kwargs)
                if scope is None:
                    # Some tabs decline to describe a population before a first
                    # draw. Said rather than written as an empty file.
                    self._note_shortfall(
                        f"{grp.name}: no cell scope — per-cell CSV not written")
                    return
                out = self._out_path(write_dir, f"{stem}_cells.csv")
                if out is None:
                    # Unreachable while both this and ``_wants_cell_rows`` read
                    # the run's one destination snapshot. Said rather than
                    # returning in silence anyway, because the day they stop
                    # agreeing is the day a user finds the file missing with
                    # nothing anywhere saying why.
                    self._note_shortfall(
                        f"{grp.name}: per-cell CSV not written — this run "
                        f"writes no files")
                    return
                ctl = self._run_ctl          # a run's cancel point, between the wells of the file
                rows = write_cell_rows(self._ctx, scope, out, between=ctl.checkpoint if ctl is not None else None)
        except Exception as exc:
            _logger.exception("Batch export: per-cell CSV for %r", grp.name)
            self._note_shortfall(
                f"{grp.name}: per-cell CSV failed ({exc})")
            return
        if rows < 0:
            # Three different problems with three different fixes, so three
            # different sentences. "No loaded wells" over a corrupt cache sends
            # the user to fix a selection that is already correct.
            reason = {
                -1: "no loaded wells",
                -2: "none of the wells' rows would read",
                -3: "cell gating is still recomputing — the file would mix "
                    "two gating states",
            }.get(int(rows), "no rows")
            self._note_shortfall(
                f"{grp.name}: {reason} — per-cell CSV not written")

    def _note_shortfall(self, note: str) -> None:
        """Record something this run could not do, for its final report.

        A list rather than a status write per note: a run of forty groups that
        could write none of their per-cell files would otherwise overwrite its
        own message thirty-nine times and leave the last one looking like the
        only problem.
        """
        _logger.warning("Batch export: %s", note)
        if self._run_notes is not None:
            self._run_notes.append(note)

    def _new_destination_spool(self) -> DestinationSpool:
        """The extra destinations this run was asked for, read once.

        Read here rather than inside the job loop for the same reason every
        other control on this panel is (:class:`ScatterAxes`): the export runs on a
        worker thread while the window stays live, so a checkbox the user touches
        mid-export would otherwise apply to some of the figures and not others,
        and the run would produce a deck missing exactly the groups that were
        exported before the click.
        """
        return DestinationSpool(
            to_gallery=_output.wants_gallery(self),
            to_deck=_output.wants_deck(self),
            tab=self._SOURCE_TAB,
            mode_key=self._mode_key(),
            dataset_name=dataset_display_name(self._ctx.state.dataset.data_dir),
        )

    def _set_timepoints(self, texts) -> None:
        """Offer *texts* as the Timepoints list, all of them ticked: a batch run writes one file per group and the
        reader is choosing what to export rather than what to look at, so the default that loses least is all of
        them; the list's All / None are one click either way."""
        self._tps.options = [str(t) for t in texts]
        self._tps.chosen = frozenset(self._tps.options)
        self._cmd_binder.refresh()

    def _selected_tps(self) -> list[str]:
        """The ticked timepoints, in the list's own order."""
        return [t for t in self._tps.options if t in self._tps.chosen]

    #: The entry that turns fold change off on its axis, named for what it means (#1385 review row F11b: it read "—").
    #: Read back by its data (``None``) and by its index, never by these words.
    _FC_NO_CONTROL_LABEL = "No control"
    _FC_NO_BASELINE_LABEL = "No baseline"
    _FC_T0_LABEL = "t0 (first timepoint)"

    #: Shown in the Control combo when the panel inherited a PER-SAMPLE mapping
    #: from the plot tab. That mapping names a different control per member, so no
    #: single entry in this list describes it — and the panel deliberately does not
    #: let it be edited here (see ``__init__``). Before this entry existed the
    #: combo fell through to ``—``, i.e. it said "no control" on a run that was
    #: about to normalise every member against one.
    _FC_PER_SAMPLE_LABEL = "Per-sample (from the plot tab)"

    #: The item data that entry carries. A plain sentinel, not a ``ControlRef``:
    #: the handler must be able to tell "the user re-picked the inherited mode"
    #: from "the user named one control", and ``None`` already means ``—``.
    _FC_PER_SAMPLE = object()

    def _fc_state(self):
        """This panel's own fold-change request.

        Panel-local by design: a batch job must not be tied to whatever the
        on-screen plot currently has set, so these fields are seeded from
        ``ctx.state.plot`` at construction and never written back.
        """
        return FoldChangeState(
            vs_control_on=bool(self._fc_vs_control_on),
            control=self._fc_control,
            vs_t0_on=bool(self._fc_vs_t0_on),
            control_mode=str(self._fc_control_mode or "single"),
            control_map=tuple(sorted((self._fc_control_map or {}).items())),
            control_render=str(self._fc_control_render or "self"),
        )

    def _quick_by_row(self) -> None:
        self._groups.clear()
        self._auto_named_group_ids.clear()
        self._vsel_value_names().clear()
        self._vsel_say("")
        self._active_grp = -1
        for row_ltr in _PLATE_ROWS:
            row_rsets = [r for r in _rep_sets_loaded(self._ctx)
                         if any(w[0].upper() == row_ltr for w in r.wells)]
            assigned_wells = {w for r in row_rsets for w in r.wells}
            row_solos = [tok for tok in self._ctx.state.dataset.well_paths
                         if tok[0].upper() == row_ltr and tok not in assigned_wells]
            if not row_rsets and not row_solos:
                continue
            grp = BarGroup(f"Row {row_ltr}", members=row_rsets, solo_wells=row_solos)
            self._groups.append(grp)
        if self._groups:
            self._active_grp = 0
        _group_editor.refresh_group_list(self)

    def _quick_by_col(self) -> None:
        self._groups.clear()
        self._auto_named_group_ids.clear()
        self._vsel_value_names().clear()
        self._vsel_say("")
        self._active_grp = -1
        for col in _PLATE_COLS:
            col_rsets = [r for r in _rep_sets_loaded(self._ctx)
                         if any(w[1:] == col for w in r.wells)]
            assigned_wells = {w for r in col_rsets for w in r.wells}
            col_solos = [tok for tok in self._ctx.state.dataset.well_paths
                         if tok[1:] == col and tok not in assigned_wells]
            if not col_rsets and not col_solos:
                continue
            grp = BarGroup(f"Col {col}", members=col_rsets, solo_wells=col_solos)
            self._groups.append(grp)
        if self._groups:
            self._active_grp = 0
        _group_editor.refresh_group_list(self)

    def _sync_from_app(self) -> None:
        self._groups = self._groups_from_rep_sets()
        self._auto_named_group_ids.clear()
        self._vsel_value_names().clear()
        self._active_grp = 0 if self._groups else -1
        # In sidebar-groups mode there is no local group editor list to refresh
        # (the left panel is skipped in _build_ui); groups are resolved live
        # from the rep-sets at export time via _groups_for_export().
        if not self._use_sidebar_groups:
            _group_editor.refresh_group_list(self)

    def _groups_from_rep_sets(self) -> list[BarGroup]:
        return [BarGroup(r.name, members=[r]) for r in _rep_sets_loaded(self._ctx)]

    # ── Export-group persistence (persistence.json["export_groups"], ``_saved_groups``) ──────────
    def _groups_from_persistence(self) -> list[BarGroup]:
        """The saved export groups, matched to the open dataset."""
        return groups_from_doc(self._ctx.runtime.batch_export.export_groups_doc, self._persist_key,
                               _rep_sets_loaded(self._ctx), self._ctx.state.dataset.well_paths)

    def _persist_groups(self) -> None:
        """Mirror the editor into the in-memory document (``_saved_groups.store_groups``)."""
        if not self._suppress_persist:
            store_groups(self._ctx, self._persist_key, self._groups)

    def _save_export_groups_now(self) -> None:
        """Write the export groups to disk."""
        save_groups(self._ctx, self._persist_key, self._groups)

    def _reload_persisted_groups(self) -> None:
        """Re-hydrate from persistence (called after a dataset (re)load)."""
        self._suppress_persist = True
        try:
            self._groups = self._groups_from_persistence()
            self._auto_named_group_ids.clear()
            self._vsel_value_names().clear()
            self._vsel_say("")
            self._active_grp = 0 if self._groups else -1
            if not self._use_sidebar_groups:
                _group_editor.refresh_group_list(self)
        finally:
            self._suppress_persist = False

    def follow_group_rename(self, renames: dict[str, str]) -> None:
        """Groups were renamed (old name to new): the export groups keep them, under their new names."""
        moved = [m for grp in self._groups for m in grp.members if m.name in renames]
        if not moved:
            return
        for member in moved:
            member.name = renames[member.name]
            member.name_is_verbatim = False      # as the group itself, which now has a typed name
        for grp in self._groups:
            _group_editor.refresh_auto_group_name(self, grp)
        if not self._use_sidebar_groups:
            _group_editor.refresh_group_list(self)

    def _resolve_out_dir(self) -> Path | None:
        """The folder this run writes into — created only if it writes there.

        The creation is the point. A gallery-only run puts nothing in this
        folder, and this method used to ``mkdir(parents=True)`` it anyway,
        before the runner ever asked which destinations were chosen — so
        pressing Run with only the gallery ticked made two levels of empty
        directory named for an export that never touched them. The runner's
        own care not to create it (staging elsewhere, discarding rather than
        committing) was measured at a seam one step past this call.
        """
        _axes_block.flush_text_fields(self)
        val = self._out.out_dir.strip()
        writing = _output.wants_disk_output(self)
        if val:
            p = Path(val)
            if not writing:
                return p
            try:
                p.mkdir(parents=True, exist_ok=True)
                return p
            except OSError as exc:
                QMessageBox.critical(self, "Output directory error",
                                     f"Cannot create:\n{p}\n{exc}")
                return None
        d = self._ctx.state.dataset.data_dir
        if d and d.is_dir():
            return d
        if not writing:
            # No folder is needed, so not having one is not a failure. The
            # gallery lives with the dataset, and the run is about to prove it
            # can find that; refusing here would block a run that writes
            # nothing on a setting it does not use.
            return Path(val) if val else Path.home()
        QMessageBox.critical(self, "No output directory",
                             "Load data or choose an output folder.")
        return None

    def _save_figure(self, fig, fig_path: Path | None, fmt: str, *,
                     group: BarGroup | None, title: str,
                     val_col: str | None = None) -> None:
        """Write one batch figure, and feed the run's extra destinations.

        **The one place a batch figure is written**, on every panel — which is
        why it is also the one place the gallery and the deck are fed from. A
        second capture path beside it would be a second answer to "what did this
        run produce", and the two would disagree the first time a mode grew a
        figure the other did not know about.

        *group* and *title* are required rather than defaulted, and *group* may
        be ``None`` only for a figure that genuinely belongs to no export group.
        A default would let a call site forget them, and a forgotten *group* is
        not a missing record — it is a record whose parameters describe whatever
        the live plotting tab happens to be showing, filed under this group's
        name. ``tests/test_batch_export_destinations.py`` holds every call site
        to passing both.
        """
        spec = _axes_block.axes_spec(self)
        # Pinned on the axes; the limits ride in the preferences below. Two
        # mechanisms because ``apply_export_style_prefs`` honours two: it reads
        # ``_aw_force_*log`` before the shared ``x_log``, and it reads limits
        # only from what it is handed. See ``_panels``.
        pin_scales(_axes_block.axes_pairs(self, fig, spec), spec, x_keys=self._X_PANELS)
        prefs = spec.prefs_overlay(self._figure_style(),
                                   spec.drawn_keys(), x_keys=self._X_PANELS)

        spool = self._spool
        on_saved = None
        if spool is not None and spool.wanted:
            # On the GUI thread, for the worker that is drawing: the capture is a snapshot of the window's view state,
            # which reads widgets. It runs under this thread's group and column (``thread_scoped.adopted``).
            said = self.describe(group.name) if self.describe is not None else ""
            params, thresholds = ({}, {}) if said else self._on_gui_thread(lambda: self._capture_group_params(group, val_col))
            # A figure whose parameters could not be captured still reaches the
            # gallery — the picture is worth having — but it reaches it with
            # nothing to restore, and in the gallery that is indistinguishable
            # from a record whose Restore works. Counted here so the run's own
            # shortfall says how many.
            if group is not None and not params and not said:
                spool.undescribed += 1

            def on_saved(saved_fig, _t=title, _p=params, _th=thresholds, _s=said):
                spool.capture(saved_fig, title=_t, params=_p, thresholds=_th, summary=_s)

        save_export_figure(
            fig, fig_path, fmt,
            export_prefs=prefs,
            plot_bg=theme.CPub.bg,
            on_saved=on_saved,
        )
        if (drawn := self._run_figures) is not None:
            drawn.append((group.name if group is not None else "", title, fig_path.name if fig_path else ""))
        if self._run_ctl is not None:
            self._run_ctl.figure_drawn()
            # A cancel lands here, after the figure in hand is written: a mode whose one job draws many figures (a
            # Nanowells array map, a metric per well) stops after this one rather than at the end of the job.
            self._run_ctl.checkpoint()

    def _on_gui_thread(self, fn):
        """Call *fn* on the GUI thread and return its result: for a figure's few widget reads, made by the worker."""
        ctl = self._run_ctl
        return ctl.gui(fn) if ctl is not None else fn()

    def _capture_group_params(
        self, grp: BarGroup | None, val_col: str | None,
    ) -> tuple[dict, dict]:
        """The parameters that describe *grp*'s figure — not the live tab's.

        Taken inside ``_app_group_scope`` + ``_app_val_col_scope``, which is the
        whole point: ``saved_plots.collect.capture_params`` snapshots the
        application's *live* selections and column, and during a batch run those
        are whatever the user left the plotting tabs on. Captured outside the
        scope, every group in the run would file identical parameters — the
        tab's — under ten different group names, and each would restore to a
        figure that is not the one in the gallery beside it. Captured inside, the
        snapshot's ``selections`` are the group's own members and its column is
        the one the panel exported with.

        The scope is entered here rather than relied on from the caller because
        the panels differ: the line mode already renders inside it, and the bar
        mode never enters it at all (it hands the group straight to
        ``collect_bar_items_for_group``). A capture that trusted an ambient
        scope would be right on one panel and silently wrong on the next.

        Returns ``({}, {})`` for a figure with no group, and for a capture that
        raised. Empty rather than approximate: a record with no parameters is a
        picture in the gallery whose Restore does nothing, which is thin; a
        record carrying another figure's parameters restores a *different* plot
        under this one's title.
        """
        if grp is None:
            return {}, {}
        try:
            column = val_col or self._ctx.state.channel.active_val_col
            with self._app_group_scope(grp), self._app_val_col_scope(column):
                params, thresholds = _capture_params(self._ctx, self._SOURCE_TAB)
            # Stamped so the record can say where it came from. A batch figure's
            # parameters reproduce the *group*; Batch Export's own layout
            # controls (bars versus beeswarm, stacked timepoints, the scatter
            # facet mode) live on the panel and not in view state, so a Restore
            # can draw the same data in a different arrangement. The gallery's
            # summary and the restore's status line both read this — see
            # ``saved_plots.collect.build_summary``.
            params["batch_export"] = {
                "mode": self._mode_key(),
                "group": str(getattr(grp, "name", "") or ""),
            }
            return params, thresholds
        except Exception:
            _logger.exception(
                "Batch export: could not capture parameters for group %r",
                getattr(grp, "name", grp))
            return {}, {}

    def _export_scatter_figure(
        self,
        draw: Callable[[object], None],
        *,
        xlabel: str,
        ylabel: str,
        title: str,
        fig_path: Path | None,
        fmt: str,
        group: BarGroup | None,
        legend_fontsize: float = theme.PlotType.small,
    ) -> None:
        """Render a standard 8x6 scatter/errorbar figure and save it.

        ``draw(ax)`` is the caller's inner loop that adds series to the axes;
        axis labels, title, grid, legend, and export are applied here.
        """
        fig = _Figure(figsize=(8, 6), dpi=300, facecolor=theme.CPub.bg)
        ax = fig.add_subplot(1, 1, 1)
        draw(ax)
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.set_title(title)
        ax.grid(True, alpha=0.3)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(loc="best", fontsize=legend_fontsize, framealpha=0.0, facecolor="none")
        self._save_figure(fig, fig_path, fmt, group=group, title=title)

    def _run_is_refused(self) -> bool:
        """Every pre-flight a run has to clear, in one call.

        One entry point rather than a check per mode, because each of these
        was added at a different time and the modes that forgot to call the
        newest one would have failed silently in the way it exists to prevent.
        """
        if self._another_run_is_active():
            return True
        if not _output.wants_image_files(self) and not _output.wants_deck(self) \
                and not _output.wants_gallery(self):
            QMessageBox.warning(
                self, "No destination",
                "Nothing under Write to: is ticked, so this run would produce "
                "nothing at all. Choose at least one destination.")
            return True
        return _axes_block.axes_block_refuses_the_run(self)

    def _groups_for_export(self) -> list[BarGroup]:
        """The export groups, as **copies**: a run's jobs are these, and the group editors (and the replicate sets
        behind sidebar groups) are edited in place while the run draws on its worker. Shared, a well taken out of a
        group mid-run left that group's later figures without it — or, taken out of the group in hand, with no data."""
        groups = self._groups_from_rep_sets() if self._use_sidebar_groups else self._groups
        return copy.deepcopy(list(groups))

    def _log_sample_definitions_snapshot(self, groups_for_export: list[BarGroup]) -> None:
        sels = list(self._ctx.state.selection.selections or [])
        sel_summary = [f"{s.get('name', '?')}={len(s.get('wells') or [])}w" for s in sels]
        export_summary = [f"{g.name}={len(g.wells)}w" for g in groups_for_export]
        _logger.info(
            "Run Batch Export clicked | selections=%s | groups_for_export=%s",
            sel_summary, export_summary,
        )

    def _run_batch(self) -> None:
        """The mode's Export: build its jobs and hand them to ``_run_batch_jobs``."""
        raise NotImplementedError
