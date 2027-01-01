"""The Properties sidebar's controls that write ``PlotState`` directly, as specs (``ui.controls``).

The Properties panel (``properties_view.ExportStyleSidebar``, the inspector's Appearance tab) holds two kinds of
control, both specs on one binder:

* **Figure-style preferences** — fonts, ticks, limits, legend, grid, lines and markers, layout — are keys of the
  figure's own preference dictionary, bound to ``pref.<key>`` and routed under the axis target by
  :class:`_pref_controls.PrefStore` (``StyleStore.prefs``), whose docstring also says which few stay hand-built.
* **Controls that write a typed field of ``PlotState``** — the colour mode, the Statistics segments, the Bars and
  Beeswarm geometry, the two Overlays switches and the value-label format, the Time-axis correction, Show gates — and
  the footer's three commands. Each is a spec below, kept on its state by one :class:`ui.controls.binding.Binder`
  (``ExportStyleSidebar._binder``), which also owns what used to be hand-written re-seeds
  (``_resync_bar_geometry``, ``_resync_swarm_spacing``, the segment re-seed) and the observers that followed
  ``use_sem`` / the FOV flag.

:class:`StyleStore` is the only place that knows how a path maps onto the state. It holds the sidebar weakly: the
panel is cached per figure for the life of the process, and a store reached from a binder reached from an observer
bank on the runtime must not keep a closed panel alive.

Three behaviours here are not obvious from the specs:

* **Auto switches remember a width.** *Bars → Width* and *Beeswarm → Point spacing* are an Auto switch and a stepper
  over one field, where ``0`` means Auto. The stepper must show a number while Auto is on, and switching Auto off
  must write that number, so the store remembers the last width shown (``_memory``) and ``forget`` puts it back to
  the default when the panel is reopened, which is what the old re-seed did.
* **The Error bars segment follows the app.** A SEM/SD flip made from a plot card reaches the segment through the
  runtime's ``sem`` observers (:func:`follow_the_app`); a stored "None" is a choice about whether to draw error bars
  at all, so such a flip leaves it alone.
* **The time interval is shown as an interval, stored as a multiplier.** ``PlotState.time_scale`` stays the
  multiplier; the stepper shows the plate's own spacing put through it (``time_rescale.displayed_interval``) and
  writes ``factor_for_interval`` of what is typed.
"""

from __future__ import annotations

import weakref
from typing import Any, NamedTuple

from core.safe import swallow, swallowed
from review.core import statistics_specs
from review.data.metric_labels import gate_axes_label
from review.domain.bar_colors import bar_color_mode
from review.domain.line_colors import line_color_mode
from review.domain.response_colors import response_color_mode
from review.domain.time_rescale import (
    displayed_interval as _displayed_interval,
)
from review.domain.time_rescale import (
    factor_for_interval as _factor_for_interval,
)
from review.domain.time_rescale import (
    rescale_for as _rescale_for,
)
from review.features.export import _pref_controls as pref_controls
from review.features.export._pref_controls import PrefStore
from review.features.export._text_checks import format_problem
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

#: The width a stepper opens at while its Auto switch is on (and again after ``forget``).
BAR_WIDTH_DEFAULT = 0.6
SWARM_SPACING_DEFAULT = 1.0

#: What the Colours segment and its section summary call each mode.
COLOUR_LABELS = {"plate": "Plate", "series": "Series", "grey": "Grey"}

ERROR_KINDS = (Option("none", "None"), Option("sem", "SEM"), Option("sd", "SD"), Option("ci95", "95% CI"))
#: A figure that reads ``use_sem`` alone draws SEM or SD whatever is picked, so it is offered those two.
SPREAD_KINDS = (Option("sem", "SEM"), Option("sd", "SD"))

AUTO_WIDTH_REASON = "Auto is on, so the plot chooses the width. Switch Auto off to set it yourself."
AUTO_SPACING_REASON = "Auto is on, so the plot chooses the spacing. Switch Auto off to set it yourself."


class ColourTarget(NamedTuple):
    """Which ``PlotState`` field this figure's Colours segment writes, what it is called, how the mode is resolved
    from the state, and which mode is the tab's default (it is not ``"plate"`` on all three tabs)."""

    field: str
    label: str
    resolver: Any
    default: str


def colour_target(sidebar) -> ColourTarget | None:
    """The Colours control this sidebar's figure is offered, or ``None`` where the mode changes nothing.

    One control, three rules: a bar is named by its tick label, so grey loses nothing; a line trace is not, so the
    Line tab's grey gives each trace its own shade and marker; a response curve's dash is already spent on the
    timepoint (``domain/line_colors.py``, ``domain/response_colors.py``). Each tab has its own field, so one tab's
    control never greys another's figure."""
    if not sidebar._supports("colour_mode"):
        return None
    if sidebar._is_bar_fig():
        return ColourTarget("bar_color_mode", "Bar colors", bar_color_mode, "plate")
    if sidebar._is_line_fig():
        return ColourTarget("line_color_mode", "Line colors", line_color_mode, "plate")
    if sidebar._is_response_fig():
        return ColourTarget("response_color_mode", "Curve colors", response_color_mode, "series")
    return None


class StyleStore:
    """The sidebar's ``PlotState``-backed controls as paths (``style.*``)."""

    def __init__(self, sidebar) -> None:
        self._ref = weakref.ref(sidebar)
        #: The figure-style preferences (``pref.<key>``), which ``_pref_controls`` routes through the axis target.
        self.prefs = PrefStore(sidebar)
        self.colour: ColourTarget | None = colour_target(sidebar)
        #: Whether this figure reads None and 95% CI (``error_bar_settings``: the bar plot and the heat map), set by
        #: the panel from the figure's style facets before the Statistics controls are built.
        self.error_kinds = False
        self._memory = {"bar_width": BAR_WIDTH_DEFAULT, "swarm_spacing": SWARM_SPACING_DEFAULT}
        self._read = {
            "style.colour_mode": self._read_colour, "style.err_kind": self._read_err,
            "style.across": self._read_across, "style.show_mode": self._read_show,
            "style.bar_auto": lambda: self._width_of("bar_width") <= 0,
            "style.bar_width": lambda: self._remembered("bar_width"),
            "style.bar_spacing": lambda: float(getattr(self.plot, "bar_group_spacing", 0.2)),
            "style.swarm_auto": lambda: self._width_of("swarm_spacing") <= 0,
            "style.swarm_spacing": lambda: self._remembered("swarm_spacing"),
            "style.threshold_line": lambda: bool(getattr(self.plot, "show_threshold_line", False)),
            "style.value_labels": lambda: bool(getattr(self.plot, "show_value_labels", False)),
            "style.value_format": lambda: str(getattr(self.plot, "value_label_format", "") or ""),
            "style.time_interval": self._read_interval,
            "style.time_offset": lambda: float(getattr(self.plot, "time_offset", 0.0)),
            "style.gates_shown": lambda: not bool(self.sidebar._app._app_state.scatter.gates_hidden),
            "style.gate_names": self._read_gate_names,
            "style.line_order_rsets": lambda: self._read_order("rsets"),
            "style.line_order_wells": lambda: self._read_order("wells"),
        }
        self._write = {
            "style.colour_mode": self._write_colour, "style.err_kind": self._write_err,
            "style.across": self._write_across, "style.show_mode": self._write_show,
            "style.bar_auto": lambda on: self._write_auto("bar_width", on),
            "style.bar_width": lambda v: self._write_width("bar_width", v),
            "style.bar_spacing": lambda v: self._set_and_redraw("bar_group_spacing", float(v)),
            "style.swarm_auto": lambda on: self._write_auto("swarm_spacing", on),
            "style.swarm_spacing": lambda v: self._write_width("swarm_spacing", v),
            "style.threshold_line": lambda on: self._set_and_redraw("show_threshold_line", bool(on)),
            "style.value_labels": lambda on: self._set_and_redraw("show_value_labels", bool(on)),
            "style.value_format": self._write_value_format,
            "style.time_interval": self._write_interval,
            "style.time_offset": lambda v: self._set_and_redraw("time_offset", float(v)),
            "style.gates_shown": self._write_gates,
            "style.gate_names": self._write_gate_names,
            "style.line_order_rsets": lambda pairs: self._write_order("rsets", pairs),
            "style.line_order_wells": lambda pairs: self._write_order("wells", pairs),
        }

    # ── the Store protocol ────────────────────────────────────────────────

    @property
    def sidebar(self):
        return self._ref()

    @property
    def plot(self):
        return self.sidebar._app._app_state.plot

    def read(self, path: str) -> Any:
        if path.startswith("pref."):
            return self.prefs.read(path[len("pref."):])
        return self._read[path]()

    def write(self, path: str, value) -> None:
        if path.startswith("pref."):
            self.prefs.write(path[len("pref."):], value)
            return
        self._write[path](value)

    # ── what predicates ask ───────────────────────────────────────────────

    def facet_live(self, facet: str) -> bool:
        """Whether the view on screen draws *facet* (the panel hides the rows of one it does not)."""
        return facet in self.sidebar._live_facets()

    def bar_is_auto(self) -> bool:
        return self.read("style.bar_auto")

    def swarm_is_auto(self) -> bool:
        return self.read("style.swarm_auto")

    def colour_label(self) -> str:
        return self.colour.label if self.colour is not None else "Colors"

    def colour_options(self) -> list[Option]:
        target = self.colour
        if target is None:
            return [Option("plate", COLOUR_LABELS["plate"]), Option("grey", COLOUR_LABELS["grey"])]
        return [Option(target.default, COLOUR_LABELS[target.default]), Option("grey", COLOUR_LABELS["grey"])]

    def error_options(self) -> list[Option]:
        return list(ERROR_KINDS if self.error_kinds else SPREAD_KINDS)

    def forget(self) -> None:
        """Forget the widths the steppers remembered, as reopening the panel always did: with Auto on they read the
        default again."""
        self._memory = {"bar_width": BAR_WIDTH_DEFAULT, "swarm_spacing": SWARM_SPACING_DEFAULT}

    # ── the section summaries (what a folded section reads) ───────────────

    def colour_summary(self) -> str:
        mode = self.read("style.colour_mode")
        return COLOUR_LABELS.get(mode, mode)

    def stats_summary(self) -> str:
        sidebar = self.sidebar
        err = self.read("style.err_kind") if sidebar._supports("error_bars") else None
        across = None
        if sidebar._supports("error_bars"):
            across = "FOV" if self.read("style.across") == "fov" else "Replicates"
        return f"{(err or '—').upper()} · {across or '—'}"

    def bars_summary(self) -> str:
        width = self._width_of("bar_width")
        return f"{'Auto' if width <= 0 else f'{width:.2f}'} · {self.read('style.bar_spacing'):.2f}"

    def swarm_summary(self) -> str:
        spacing = self._width_of("swarm_spacing")
        return "Auto" if spacing <= 0 else f"{spacing:.1f}×"

    def time_summary(self) -> str:
        """The collapsed section's one-glance summary of both Time controls.

        Built from the live state rather than from the value that just changed, so editing either control redraws a
        summary that describes both. The interval half reads as an interval when the plate has one; on a plate whose
        spacing is uneven there is none to state, and "uneven" is said only when it is *true* — gaps that disagree,
        not a plate with a single timepoint, which has no gap at all."""
        plot = self.plot
        factor = float(getattr(plot, "time_scale", 1.0))
        offset = float(self.read("style.time_offset"))
        timepoints = self.sidebar._dataset_timepoints()
        shown = _displayed_interval(timepoints, _rescale_for(plot))
        bits = []
        if shown is not None:
            bits.append(f"{shown:g}h/tp")
        elif factor != 1.0:
            bits.append(f"×{factor:g}")
        if offset != 0.0:
            bits.append(f"{'−' if offset < 0 else '+'}{abs(offset):g}")
        if shown is None and len(timepoints) >= 2:
            bits.append("(uneven)")
        return " ".join(b for b in bits if b) or "Off"

    # ── the footer's commands ─────────────────────────────────────────────

    def reset(self) -> None:
        self.sidebar._reset_defaults()

    def apply_profile(self) -> None:
        """The preset the Profile combo names, applied: its bundle of preferences, routed like any edit."""
        self.sidebar._on_profile_selected()

    def save_preset(self) -> None:
        self.sidebar._save_preset()

    def export(self) -> None:
        self.sidebar._export()

    # ── reading ───────────────────────────────────────────────────────────

    def _read_colour(self) -> str:
        return self.colour.resolver(self.plot)

    def _derived_spread(self) -> str:
        return "sem" if bool(self.plot.use_sem) else "sd"

    def _read_err(self) -> str:
        derived = self._derived_spread()
        if not self.error_kinds:
            return derived
        return str(getattr(self.plot, "bar_err_kind", "") or derived)

    def _fov_active(self) -> bool:
        return bool(getattr(self.sidebar._app, "_use_fov_spread_active", lambda: False)())

    def _read_across(self) -> str:
        return "fov" if self._fov_active() else "rep"

    def _read_show(self) -> str:
        return str(getattr(self.plot, "bar_show_mode", "mean_spread") or "mean_spread")

    def _width_of(self, field: str) -> float:
        return float(getattr(self.plot, field, 0.0) or 0.0)

    def _remembered(self, field: str) -> float:
        """What the stepper over *field* shows: the width in force, or the last one shown while Auto is on."""
        width = self._width_of(field)
        if width > 0:
            self._memory[field] = width
        return self._memory[field]

    def _read_interval(self) -> float:
        plot = self.plot
        shown = _displayed_interval(self.sidebar._dataset_timepoints(), _rescale_for(plot))
        return round(float(shown if shown is not None else getattr(plot, "time_scale", 1.0)), 3)

    # ── writing ───────────────────────────────────────────────────────────

    def _redraw(self) -> None:
        try:
            self.sidebar._redraw_active_plot()
        except Exception:
            swallowed()

    def _set_and_redraw(self, field: str, value) -> None:
        setattr(self.plot, field, value)
        self._redraw()

    def _write_colour(self, value) -> None:
        target = self.colour
        mode = str(value or target.default)
        setattr(self.plot, target.field, mode)
        # A full redraw, not a restyle: the colour and the marker are chosen per column / per trace while the
        # artists are built. The redraw is this control's only visible effect, so a failed one is said aloud —
        # otherwise the segment and its summary both read "Grey" over a figure still drawn in plate colours.
        if not self.sidebar._redraw_bound_figure():
            with swallow():
                self.sidebar._app._set_status(
                    f"{target.label} set to {COLOUR_LABELS[mode]}, but the plot could not be redrawn — "
                    "switch tabs and back to refresh it.")

    def _write_err(self, value) -> None:
        plot = self.plot
        plot.bar_err_kind = value
        # SEM and SD keep ``use_sem`` (the per-card band toggle, the line plots) in step; 95% CI is SEM-based; None
        # hides the bars and leaves it alone.
        want_sem = value in ("sem", "ci95")
        if value in ("sem", "sd", "ci95") and bool(plot.use_sem) != want_sem:
            try:
                self.sidebar._app._toggle_sem()
            except Exception:
                swallowed()
        # The band's Statistics rows read the error bar in force (``statistics_panel.statistics_summary``); None and a
        # 95% CI over an SEM already in force leave ``use_sem`` alone, so nothing above refreshes them.
        with swallow("Properties: refresh the Statistics rows after the error bar changed"):
            statistics_specs.refresh_all(self.sidebar._app._ctx)
        self._redraw()

    def sem_flipped(self, use_sem: bool) -> None:
        """``use_sem`` changed elsewhere (a plot card's band control): the segment follows it, and the state the
        renderer reads (``bar_err_kind``) with it — a "95% CI" choice must not survive a SEM→SD flip drawing 1.96 × SD
        under a label that reads SD. "None" is a choice about whether to draw error bars at all, not about which, so
        it is left alone. No redraw: the caller that flipped ``use_sem`` redraws."""
        target = "sem" if use_sem else "sd"
        if self.error_kinds:
            current = self._read_err()
            if current == "none" or current == target:
                return
        self.plot.bar_err_kind = target

    def _write_across(self, value) -> None:
        if self._fov_active() != (value == "fov"):
            try:
                self.sidebar._app._toggle_fov_replicates()
            except Exception:
                swallowed()

    def _write_show(self, value) -> None:
        self.plot.bar_show_mode = value or "mean_spread"
        self._redraw()

    def _write_auto(self, field: str, on) -> None:
        self._set_and_redraw(field, 0.0 if on else float(self._memory[field]))

    def _write_width(self, field: str, value) -> None:
        self._memory[field] = float(value)
        if self._width_of(field) <= 0:
            return              # Auto is on: the number is remembered for when it is switched off, and nothing moves
        self._set_and_redraw(field, float(value))

    def _write_value_format(self, value) -> None:
        plot = self.plot
        plot.value_label_format = str(value or "").strip()
        if bool(getattr(plot, "show_value_labels", False)):
            self._redraw()

    def _write_interval(self, value) -> None:
        # A typed interval becomes the stored multiplier here, and only here. With no measurable interval
        # ``factor_for_interval`` returns the value unchanged — the old multiplier behaviour — so a plate with uneven
        # spacing keeps working rather than dividing by a number that does not exist.
        plot = self.plot
        plot.time_scale = _factor_for_interval(
            self.sidebar._dataset_timepoints(), value, fallback=float(getattr(plot, "time_scale", 1.0)))
        self._redraw()

    # ── the gate names ────────────────────────────────────────────────────

    def _gates(self) -> list:
        return list(self.sidebar._app._app_state.cell_gating.scatter_gates or [])

    def _read_gate_names(self) -> list[tuple[str, str]]:
        """``(name, caption)`` for each typed scatter gate: the name to edit, and the metric pair it was drawn on. A gate is
        a rectangle in one specific (x, y) pair — the same box means something different once the axis combos move — so
        the list says which pair, not just the gate's name."""
        return [(str(g.get("name") or ""), gate_axes_label(g.get("x_col"), g.get("y_col")) or "") for g in self._gates()]

    def _write_gate_names(self, pairs) -> None:
        """Rename the gates whose name now differs; a name the gating module refuses (blank or taken) leaves the old one,
        which the binder's refresh then puts back in the field. The sidebar is told a rename is under way, so the
        notification it causes does not rebuild the field being edited."""
        # the feature can be removed: a build profile may leave it out
        from review.features.scatter.gating import rename_gate

        sidebar = self.sidebar
        current = [name for name, _c in self._read_gate_names()]
        sidebar._gate_rename_in_progress = True
        try:
            for i, (name, _caption) in enumerate(pairs):
                if i < len(current) and name != current[i]:
                    rename_gate(sidebar._app._ctx, i, name)
        finally:
            sidebar._gate_rename_in_progress = False

    # ── the draw-order lists ──────────────────────────────────────────────

    def rep_sets_active(self) -> bool:
        """Whether the figure draws replicate sets (the Replicate set order list) rather than wells (the Well order)."""
        try:
            return bool(list(self.sidebar._app._rep_sets_active() or []))
        except Exception:
            return False

    def _read_order(self, which: str) -> list[tuple[str, str]]:
        """``(token, label)`` rows of the replicate-set or well order, in the order the state holds, then the rest. The
        bars keep an order of their own, the one dragging a bar sets (``bar_order``); every other plot shares one.

        Rows show sample-definition labels (well labels, replicate display labels) and carry the underlying token — the
        replicate set's name or the well id — which is what an Apply writes."""
        app = self.sidebar._app
        plot = app._app_state.plot
        if which == "rsets":
            try:
                active = list(app._rep_sets_active() or [])
            except Exception:
                active = []
            names = [rs.name for rs in active if rs.name]
            saved = list((plot.bar_order if self.sidebar._is_bar_fig() else plot.line_order_rsets) or [])
            ordered = [n for n in saved if n in names] + [n for n in names if n not in saved]
            display_fn = getattr(app, "_replicate_display_label", None)
            by_name = {rs.name: rs for rs in active}
            rows = []
            for n in ordered:
                rs = by_name.get(n)
                text = n
                if rs is not None and callable(display_fn):
                    try:
                        text = str(display_fn(rs)) or n
                    except Exception:
                        text = n
                rows.append((n, text))
            return rows
        # Per-well code paths in line/bar/scatter all derive from the selected wells sorted by ``_parse_rc``; mirror that
        # exactly so the order list matches the plot.
        try:
            raw = app._app_state.selection.selected_wells or set()
            parse_rc = getattr(app, "_parse_rc", None)
            selected = sorted(raw, key=parse_rc) if callable(parse_rc) else sorted(raw)
        except Exception:
            selected = []
        saved = list((plot.bar_order if self.sidebar._is_bar_fig() else plot.line_order_wells) or [])
        ordered = [w for w in saved if w in selected] + [w for w in selected if w not in saved]
        label_fn = getattr(app, "_well_display_label", None)
        rows = []
        for w in ordered:
            disp = w
            if callable(label_fn):
                try:
                    disp = str(label_fn(w))
                except Exception:
                    disp = w
            rows.append((w, w if disp == w else f"{w} — {disp}"))
        return rows

    def _write_order(self, which: str, pairs) -> None:
        """Apply an order: commit it to the state, save it, and redraw the figure."""
        app = self.sidebar._app
        tokens = [str(token) for token, _label in pairs]
        if self.sidebar._is_bar_fig():
            app._app_state.plot.bar_order = tokens      # what dropping a dragged bar writes
        elif which == "rsets":
            app._app_state.plot.line_order_rsets = tokens
        else:
            app._app_state.plot.line_order_wells = tokens
        try:
            app._persistence.schedule_save("line_order")
        except Exception:
            swallowed()  # was: pass (silent except)
        self.sidebar._redraw_bound_figure()

    def _write_gates(self, on) -> None:
        """Show or hide the stored gates without discarding them."""
        self.sidebar._app._app_state.scatter.gates_hidden = not bool(on)
        try:
            self.sidebar._redraw_bound_figure()
        except Exception:
            swallowed()


def follow_the_app(sidebar, binder, store: StyleStore) -> None:
    """Keep the Statistics segments on the runtime's two flags: ``use_sem`` (a plot card's SEM / SD band control) and
    the per-FOV spread switch. Registered on the observer banks the cards use, holding the binder and the store
    weakly, so a panel nobody can see again is not kept by the runtime."""
    store_ref, binder_ref = weakref.ref(store), weakref.ref(binder)

    def _on_sem(use_sem) -> None:
        live_store, live_binder = store_ref(), binder_ref()
        if live_store is None or live_binder is None:
            return
        with swallow("Properties: follow the SEM / SD flip"):
            live_store.sem_flipped(bool(use_sem))
            live_binder.refresh()

    def _on_fov(_use_fov) -> None:
        live_binder = binder_ref()
        if live_binder is not None:
            with swallow("Properties: follow the per-FOV flip"):
                live_binder.refresh()

    runtime = sidebar._app._ctx.runtime
    for bank, observer in ((runtime.sem, _on_sem), (runtime.fov, _on_fov)):
        if not bank.observers:
            bank.observers = []
        bank.observers.append(observer)


def _live(facet: str):
    """A control is offered while the view on screen draws its facet (``_apply_facets`` hides the row the same way)."""
    return lambda s: s.facet_live(facet)


def _unless_auto(reason: str, is_auto):
    return lambda s: reason if is_auto(s) else None


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="colour_mode", kind=k.SEGMENTED, label=lambda s: s.colour_label(), place=k.appearance("Colors"),
                bind="style.colour_mode", options=lambda s: s.colour_options(), visible=_live("colour_mode"),
                registry="_color_seg"),
    # Statistics. The two segments are the figure's spread; Show is the bar plot's alone (a facet of its own).
    ControlSpec(id="err_kind", kind=k.SEGMENTED, label="Error bars", place=k.appearance("Statistics"),
                bind="style.err_kind", options=lambda s: s.error_options(), visible=_live("error_bars")),
    ControlSpec(id="across", kind=k.SEGMENTED, label="Across", place=k.appearance("Statistics"),
                bind="style.across", options=(Option("rep", "Replicates"), Option("fov", "FOV")),
                visible=_live("error_bars")),
    ControlSpec(id="show_mode", kind=k.SEGMENTED, label="Show", place=k.appearance("Statistics"),
                bind="style.show_mode",
                options=(Option("mean", "Mean"), Option("mean_spread", "Mean+spread"),
                         Option("all_pts", "All points")),
                visible=_live("bar_show_mode"), registry="_show_seg"),
    # Bars: Width is an Auto switch and a stepper in one row, Group spacing a stepper.
    ControlSpec(id="bar_auto", kind=k.SWITCH, label="Auto", place=k.appearance("Bars", "width"),
                bind="style.bar_auto", visible=_live("bar_geometry"), registry="_bars_auto_tog",
                tooltip="Automatic width: bars narrow as more of them share the plot. "
                        "Switch off to set the width yourself."),
    ControlSpec(id="bar_width", kind=k.NUMBER, label="Width", place=k.appearance("Bars", "width"),
                bind="style.bar_width", minimum=0.05, maximum=1.0, step=0.05, decimals=2,
                visible=_live("bar_geometry"), registry="_bars_width_step",
                disabled=_unless_auto(AUTO_WIDTH_REASON, lambda s: s.bar_is_auto()),
                tooltip="Bar width as a fraction of one bar's slot — 1.0 makes neighbouring "
                        "bars touch."),
    ControlSpec(id="bar_spacing", kind=k.NUMBER, label="Group spacing", place=k.appearance("Bars"),
                bind="style.bar_spacing", minimum=0.0, maximum=2.0, step=0.05, decimals=2,
                visible=_live("bar_geometry"), registry="_bars_spacing_step",
                tooltip="With more than one timepoint selected: the gap between the bars of "
                        "one timepoint group, as a fraction of the bar width — 0 makes them "
                        "touch. The groups themselves stay a full slot apart."),
    # Beeswarm: the same Auto-plus-stepper shape.
    ControlSpec(id="swarm_auto", kind=k.SWITCH, label="Auto", place=k.appearance("Beeswarm", "spacing"),
                bind="style.swarm_auto", visible=_live("beeswarm"), registry="_swarm_auto_tog",
                tooltip="Automatic spacing: the Bar plot's beeswarm fills each column, the "
                        "Nanowells Distribution view packs dots edge to edge. Switch off to "
                        "set the spacing yourself."),
    ControlSpec(id="swarm_spacing", kind=k.NUMBER, label="Point spacing", place=k.appearance("Beeswarm", "spacing"),
                bind="style.swarm_spacing", minimum=0.1, maximum=5.0, step=0.1, decimals=1,
                visible=_live("beeswarm"), registry="_swarm_spacing_step",
                disabled=_unless_auto(AUTO_SPACING_REASON, lambda s: s.swarm_is_auto()),
                tooltip="Distance between neighbouring dots, as a multiple of a dot's width "
                        "— 1.0 makes them touch, lower packs them tighter (overlapping), "
                        "higher spreads them out."),
    # Overlays.
    ControlSpec(id="threshold_line", kind=k.SWITCH, label="Show threshold line", place=k.appearance("Overlays"),
                bind="style.threshold_line", visible=_live("threshold_line"),
                tooltip="Overlay the ON/OFF threshold marker on plots — the line/band at "
                        "ThreshFracOn on the Distribution, line-plot CDF and smFISH plots, "
                        "and the 0.5 reference + 'threshold=' label on the bar Fraction "
                        "panel."),
    ControlSpec(id="value_labels", kind=k.SWITCH, label="Show value labels", place=k.appearance("Overlays"),
                bind="style.value_labels", visible=_live("value_labels"),
                tooltip="Print each point's value beside it on the Bar, Line and "
                        "Scatter → Aggregate plots — the mean, and ± the spread whenever "
                        "an error bar is drawn for it; an aggregate scatter point states "
                        "both of its coordinates. A bar whose spread could not be computed "
                        "is labelled with its mean alone (the 'n/a' mark already says the "
                        "spread is missing). The per-cell scatter takes none: one point "
                        "there is one cell, not a statistic."),
    ControlSpec(id="value_format", kind=k.TEXT, label="Value format", place=k.appearance("Overlays"),
                bind="style.value_format", placeholder="auto", visible=_live("value_labels"),
                extra={"problem": format_problem},
                tooltip="printf-style format for the value labels — %.2f for two decimals, "
                        "%.1e for scientific notation, %d for a whole number. Leave blank "
                        "to pick a format from each value's magnitude. Both halves of a "
                        "label share the format, except a spread it would round to zero — "
                        "that keeps its own precision rather than reading as a measured "
                        "zero."),
    # Time: the label correction, an interval and an offset.
    ControlSpec(id="time_interval", kind=k.NUMBER, label="Interval per timepoint", place=k.appearance("Time"),
                bind="style.time_interval", minimum=0.001, maximum=100000.0, step=0.5, decimals=3,
                visible=_live("time_axis"), registry="_time_scale_stepper",
                tooltip="How far apart the timepoints really are, in hours.\n\n"
                        "Opens at this dataset's own spacing, measured from the hours the "
                        "pipeline read out of the filenames — so a plate imaged every four "
                        "hours reads 4 before you touch anything. Type a different number "
                        "and the time axes are relabelled to that interval: a run numbered "
                        "T01…T12 but imaged every 4 hours reads 4, 8, 12 … once you set 4.\n\n"
                        "When a plate's timepoints are unevenly spaced there is no single "
                        "interval, so the row falls back to a plain multiplier on the "
                        "filename hours (1 = off) and the section summary says so.\n\n"
                        "Labels only — the timepoint menus, the Statistics tab and every "
                        "exported CSV keep the hours read from the filenames, so a rescaled "
                        "axis names the correction to say why the numbers differ."),
    ControlSpec(id="time_shift", kind=k.NUMBER, label="Offset", place=k.appearance("Time"),
                bind="style.time_offset", minimum=-100000.0, maximum=100000.0, step=1.0, decimals=3,
                visible=_live("time_axis"),
                tooltip="A fixed amount added to every time label, applied after the "
                        "interval above — the axis reads (filename value × interval) + "
                        "offset.\n\n"
                        "For a plate imaged every 4 hours whose first image was taken 2 "
                        "hours after treatment rather than at it, set an interval of 4 and "
                        "an offset of −2, and the axis reads 2, 6, 10 … Negative values are "
                        "ordinary; 0 = off.\n\n"
                        "Labels only, on the same terms as the interval — the timepoint "
                        "menus, the Statistics tab and every exported CSV keep the hours "
                        "read from the filenames, and every axis it shifts names the "
                        "correction in its label."),
    # Gates (the per-cell scatter): show or hide the stored gates without discarding them.
    ControlSpec(id="show_gates", kind=k.SWITCH, label="Show gates", place=k.appearance("Gates"),
                bind="style.gates_shown", visible=_live("scatter_density")),
    # The per-gate names (the per-cell scatter): an editable name for each gate drawn, adopted over the list the sidebar
    # builds (``_order_lists_view.GateNameList``).
    ControlSpec(id="gate_names", kind=k.TEXT, label="Gate names", place=k.appearance("Gates"),
                bind="style.gate_names", visible=_live("scatter_density"),
                label_hidden="each gate's own name is the field; the section's title says what they are"),
    # The draw order of the replicate sets, or of the wells when no replicate set is active (one list shows at a time):
    # rows moved up and down, and Apply writes the order and redraws (``_order_lists_view.OrderedList``, adopted).
    ControlSpec(id="line_order_rsets", kind=k.TEXT, label="Replicate set order", place=k.appearance("Layout"),
                bind="style.line_order_rsets", label_hidden="the list is headed with its own title",
                visible=lambda s: s.facet_live("draw_order") and s.rep_sets_active()),
    ControlSpec(id="line_order_wells", kind=k.TEXT, label="Well order", place=k.appearance("Layout"),
                bind="style.line_order_wells", label_hidden="the list is headed with its own title",
                visible=lambda s: s.facet_live("draw_order") and not s.rep_sets_active()),
    # The Profile field: choosing a preset writes a whole bundle of other preferences (``ExportStyleSidebar.
    # _on_profile_selected``), so it is a command, whose widget is the sidebar's combo of presets (adopted).
    ControlSpec(id="profile", kind=k.ACTION, label="Profile", place=k.appearance("Profile & format"),
                button=k.DEFAULT, on_press=lambda s: s.apply_profile()),
    # The footer's three commands.
    ControlSpec(id="reset", kind=k.ACTION, label="Reset", place=k.Placement(k.DIALOG_FOOT), button=k.DEFAULT,
                on_press=lambda s: s.reset()),
    ControlSpec(id="save_preset", kind=k.ACTION, label="Save preset", place=k.Placement(k.DIALOG_FOOT),
                button=k.DEFAULT, on_press=lambda s: s.save_preset()),
    ControlSpec(id="export", kind=k.ACTION, label="Export…", place=k.Placement(k.DIALOG_FOOT), button=k.DEFAULT,
                on_press=lambda s: s.export()),
)

#: Every spec of the panel: the ``PlotState`` ones above and ``_pref_controls``' figure-style preferences.
BY_ID: dict[str, ControlSpec] = k.by_id((*SPECS, *pref_controls.SPECS))
