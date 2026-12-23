"""The Properties sidebar's figure-style preferences as specs: ``pref.<key>`` over the per-figure preference dictionary.

Where ``controls.StyleStore`` binds controls that write a typed field of ``PlotState``, these bind to the figure's own
preference dictionary (``plot_style.figure_prefs``), and every one of them is read and written under the **axis
target**. The sidebar's *Axis #* picker names one panel of the figure (or "All"); the keys of :data:`AXIS_KEYS` — the
typed limits, the log toggles and the Axes section's font, tick and group-label settings — are kept per panel in
``axis_buckets``, the rest are flat.

:class:`PrefStore` holds the routing rule once. A value reaches the state through :meth:`PrefStore.route`, which
``ExportStyleSidebar._persist`` also calls for the controls that remain hand-built, so there is no second copy:

* a control hidden because the view on screen does not draw its facet writes nothing;
* a per-axis style key (:data:`PER_AXIS_STYLE_KEYS`) edited with a single axis targeted lives only in that axis's bucket
  and never reaches the shared baseline; with "All" targeted it writes the baseline;
* an axis key is mirrored into the bucket of the targeted axis;
* an edit made with "All" targeted drops the per-axis style overrides of every panel, so they fall back to the
  freshly written baseline.

:meth:`PrefStore.read` is the same rule backwards: the value in force for the targeted axis — its bucket for an axis
key, the shared preference otherwise, a per-axis style key without an override showing the baseline (so a panel never
misreports what is drawn) and a limit without one showing its default (so a fresh axis does not inherit another's).

The two **log bases** (X and Y) are specs bound to ``pref.x_log_base`` / ``pref.y_log_base`` whose widget the sidebar
adopts (``properties_view._LogBaseCombo``: an *editable* combo, since any number above 1 is a base and the builder's
choice is a closed list). Their value is the base as named (``"10"``, ``"e"``, ``"1.5"``), which is what is stored.

The **Profile** combo (presets) is a command, the action spec ``profile`` in ``controls``: choosing one writes a whole bundle
of other keys (``PrefStore.apply_values`` routes the keys a spec is bound to), the list of presets is the user's own
(``style._get_all_profile_names``), and the sidebar adopts its combo as the action's widget so it keeps its look.

The **gate list** and the **draw-order lists** carry state that is not a preference (the gate names, the replicate-set and
well order): they are specs of ``controls.StyleStore`` (``style.gate_names``, ``style.line_order_rsets``,
``style.line_order_wells``) whose widgets, ``_order_lists_view.GateNameList`` and ``OrderedList``, the sidebar adopts.

**Density** and **Cell values → Value format** are specs on preferences (``pref.scatter_density``,
``pref.heatmap_value_format``) whose write redraws the figure where a restyle cannot reach (the artists change; the
annotations' text is the renderer's): ``PrefStore.write`` calls the sidebar's redraw for them in place of the restyle.

The two helpers :func:`live` and :func:`unless` are the predicates the specs share.
"""

from __future__ import annotations

import weakref
from collections.abc import Mapping
from typing import Any

from review.core.plot_style import (
    DEFAULT_EXPORT_STYLE_PREFS,
    drop_bucket_limits,
    layout_engine_is_the_phone_s,
)
from review.features.export._text_checks import format_problem, limit_problem, log_base_problem
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

#: Font-size keys scoped per axis by the "Axis #" selector. They fall back to the shared size when a panel has no
#: override, and an "All" edit resets them (``plot_style.apply_export_style_prefs``).
PER_AXIS_FONT_KEYS = ("tick_label_size", "axis_label_size", "title_size")

#: Every other control under the "Axis #" selector: tick rotation, length, direction and visibility, and the bar group
#: label size. They share the font keys' semantics, so the whole Axes section is scoped by "Axis #".
PER_AXIS_STYLE_KEYS = (
    *PER_AXIS_FONT_KEYS,
    "x_tick_angle", "group_label_size",
    "tick_major", "tick_minor", "tick_length", "tick_direction",
)

#: The keys kept per panel in ``axis_buckets``.
AXIS_KEYS = (
    "x_lim_min", "x_lim_max", "y_lim_min", "y_lim_max",
    "x_log", "y_log",
    *PER_AXIS_STYLE_KEYS,
)

#: The log toggles that redraw the figure rather than restyle it (a tab that pins its own log state overrules a
#: restyle outright).
REDRAW_KEYS = frozenset({"x_log", "y_log", "scatter_x_log", "scatter_y_log", "x_log_base", "y_log_base"})

_BOOL = frozenset({"scatter_density", "tick_major", "tick_minor", "legend_show", "grid_show", "layout_tight", "layout_constrained",
                   "x_log", "y_log", "scatter_x_log", "scatter_y_log"})
_TEXT = frozenset({"heatmap_value_format", "x_log_base", "y_log_base", "x_lim_min", "x_lim_max", "y_lim_min", "y_lim_max", "c_lim_min", "c_lim_max", "legend_loc",
                   "tick_direction", "grid_style", "line_style", "marker_style"})

PHONE_LAYOUT_REASON = "Phone layout fits each plot itself; these apply on the desktop layout."

#: Marker and line styles: the label a reader sees, and the token matplotlib takes.
LINE_STYLES = (("Solid (—)", "-"), ("Dashed (––)", "--"), ("Dotted (·)", ":"), ("Dash-dot (-·)", "-."),
               ("None", "none"))
MARKER_STYLES = (("Circle (●)", "o"), ("Open circle (○)", "o_open"), ("Square (■)", "s"), ("Triangle ▲", "^"),
                 ("Triangle ▼", "v"), ("Diamond (◆)", "D"), ("Plus (+)", "+"), ("Cross (×)", "x"),
                 ("Star (★)", "*"), ("Point (·)", "."), ("Pentagon", "p"), ("Hexagon", "h"), ("None", "none"))

#: The pixel ceiling of a limit field.
LIMIT_FIELD_W = 76

COLOUR_LIMIT_TIP = ("The color scale's range, as MATLAB's clim: values below the low end take the "
                    "first color, above the high end the last. Blank keeps the plot's own end. "
                    "Applies to every plot on this figure with a color bar.")


def _coerce(key: str, value):
    if key in _BOOL:
        return bool(value)
    if key in _TEXT:
        return "" if value is None else str(value)
    return float(value)


class PrefStore:
    """``pref.<key>`` paths over the sidebar's preference dictionary and axis buckets (held weakly)."""

    def __init__(self, sidebar) -> None:
        self._ref = weakref.ref(sidebar)
        #: The keys a spec on this panel is bound to (the sidebar notes each as it renders it).
        self.keys: set[str] = set()

    @property
    def sidebar(self):
        return self._ref()

    @property
    def target(self) -> str:
        return self.sidebar._current_axis

    # ── reading: the value in force for the targeted axis ─────────────────

    def read(self, key: str):
        sb = self.sidebar
        target = sb._current_axis
        if key == "axis_target":
            return target
        if key in AXIS_KEYS:
            if key in ("x_log", "y_log") and target == "All":
                return _coerce(key, sb._log_toggle_seed(key, key[0], False))
            bucket = sb._axis_buckets.get(target) or {}
            if bucket.get(key) is not None:
                return _coerce(key, bucket[key])
            if key in PER_AXIS_STYLE_KEYS:
                return _coerce(key, sb._prefs.get(key, DEFAULT_EXPORT_STYLE_PREFS[key]))
            return _coerce(key, DEFAULT_EXPORT_STYLE_PREFS[key])
        if key in ("scatter_x_log", "scatter_y_log"):
            return _coerce(key, sb._log_toggle_seed(key, key[len("scatter_")], True))
        return _coerce(key, sb._prefs.get(key, DEFAULT_EXPORT_STYLE_PREFS.get(key)))

    # ── writing: the routing rule ─────────────────────────────────────────

    def route(self, values: Mapping[str, Any]) -> None:
        """Put *values* where the targeted axis keeps them (the rule is in the module docstring)."""
        sb = self.sidebar
        target = sb._current_axis
        hidden = sb._hidden_keys()
        bucket = sb._axis_buckets.setdefault(target, {})
        for key, value in values.items():
            if key in hidden:
                continue
            if not (key in PER_AXIS_STYLE_KEYS and target != "All"):
                sb._prefs[key] = value
            if key in AXIS_KEYS:
                bucket[key] = value
        if target == "All":
            for i in range(1, len(sb._fig.axes) + 1):
                other = sb._axis_buckets.get(str(i))
                if other:
                    for key in PER_AXIS_STYLE_KEYS:
                        other.pop(key, None)
        sb._prefs["axis_buckets"] = sb._axis_buckets

    def write(self, key: str, value) -> None:
        """A user's edit (or the page's own write): route it, restyle the figure, and redraw it where the key asks."""
        sb = self.sidebar
        if key == "axis_target":
            sb._on_axis_target_changed(str(value))
            return
        values = {key: _coerce(key, value)}
        # One layout engine at a time. Both on drew Constrained (``_apply_layout_engine`` checks it first), so Tight
        # looked on and did nothing; turning one on turns the other off. Both off is the renderer's own layout.
        if key in ("layout_tight", "layout_constrained") and values[key]:
            other = "layout_constrained" if key == "layout_tight" else "layout_tight"
            if self.read(other):
                values[other] = False
        self.route(values)
        if key == "scatter_density":
            # Which artists exist changes, so the figure is redrawn (keeping the zoom), not restyled.
            sb._redraw_after_density()
            return
        if key == "heatmap_value_format":
            sb._redraw_after_cell_format()
            return
        sb._on_fields_changed()
        if key in REDRAW_KEYS:
            sb._redraw_for_a_user_edit()

    def retarget(self, new: str) -> None:
        """Move the Axis # target: the fields then show what that axis holds (the binder re-reads them), and nothing
        is written onto it."""
        sb = self.sidebar
        sb._current_axis = new
        sb._axis_buckets.setdefault(new, {})
        sb._prefs["axis_target"] = new
        sb._prefs["axis_buckets"] = sb._axis_buckets

    def reset_to_defaults(self) -> None:
        """Every spec-bound key back to its default, on every axis (the buckets are dropped by the caller)."""
        sb = self.sidebar
        sb._current_axis = "All"
        self.route({key: DEFAULT_EXPORT_STYLE_PREFS[key] for key in self.keys
                    if key in DEFAULT_EXPORT_STYLE_PREFS and key != "axis_target"})
        sb._prefs["axis_target"] = "All"

    def apply_values(self, overrides: Mapping[str, Any]) -> None:
        """A profile's bundle: the keys of it a spec is bound to, routed like any edit (the caller restyles)."""
        self.route({key: _coerce(key, value) for key, value in overrides.items() if key in self.keys})

    def clear_limits(self) -> None:
        """Blank the bound limit fields and drop the limit keys of every axis bucket (the half of Auto scale that is
        state; the sidebar redraws)."""
        from review.core.plot_style import AXIS_LIMIT_PREF_KEYS

        self.route({key: DEFAULT_EXPORT_STYLE_PREFS[key] for key in AXIS_LIMIT_PREF_KEYS if key in self.keys})
        drop_bucket_limits(self.sidebar._axis_buckets)

    def autoscale(self) -> None:
        self.sidebar._autoscale_axes()

    # ── what the predicates ask ───────────────────────────────────────────

    def axis_targets(self) -> list[str]:
        return self.sidebar._targetable_axis_numbers()

    def axis_options(self) -> list[Option]:
        return [Option(v, v) for v in ("All", *self.axis_targets())]

    def axis_row_offered(self) -> bool:
        return len(self.axis_targets()) > 1

    def fall_back_to_all(self) -> None:
        """A target that no longer exists (the figure lost a panel) is "All"."""
        if self.target not in ("All", *self.axis_targets()):
            self.retarget("All")

    def log_offered(self, which: str) -> bool:
        """Whether the *which* ("x" or "y") axis of some panel carries values rather than positions: the bar plot's x
        has one slot per bar, a matrix's rows and columns are indices, a violin's x is its group's position; each is
        marked ``_categorical_*axis`` by its renderer and the log pass skips it. Read off the figure as drawn; an empty
        figure says nothing yet and keeps both."""
        sb = self.sidebar
        axes = [sb._fig.axes[int(n) - 1] for n in sb._targetable_axis_numbers()]
        drawn = any(ax.lines or ax.collections or ax.patches or ax.images for ax in axes)
        return not drawn or any(not getattr(ax, f"_categorical_{which}axis", False) for ax in axes)

    def layout_reason(self) -> str | None:
        return PHONE_LAYOUT_REASON if layout_engine_is_the_phone_s() else None


def live(facet: str):
    """A control is offered while the view on screen draws its facet — the rule ``_apply_facets`` hides rows by."""
    return lambda s: s.facet_live(facet)


def live_and(facet: str, predicate):
    return lambda s: s.facet_live(facet) and bool(predicate(s))


def _number(spec_id: str, label: str, key: str, section: str, lo: float, hi: float, step: float, decimals: int,
            facet: str, **kw) -> ControlSpec:
    return ControlSpec(id=spec_id, kind=k.NUMBER, label=label, place=k.appearance(section), bind=f"pref.{key}",
                       minimum=lo, maximum=hi, step=step, decimals=decimals, visible=live(facet), **kw)


def _choice(spec_id: str, label: str, key: str, section: str, options, facet: str, **kw) -> ControlSpec:
    return ControlSpec(id=spec_id, kind=k.CHOICE, label=label, place=k.appearance(section), bind=f"pref.{key}",
                       options=tuple(Option(value, text) for text, value in options), visible=live(facet), **kw)


def _switch(spec_id: str, label: str, key: str, section: str, facet: str, group: str = "", **kw) -> ControlSpec:
    return ControlSpec(id=spec_id, kind=k.SWITCH, label=label, place=k.appearance(section, group),
                       bind=f"pref.{key}", visible=live(facet), **kw)


def _limit(spec_id: str, label: str, key: str, group: str, facet: str, **kw) -> ControlSpec:
    return ControlSpec(id=spec_id, kind=k.TEXT, label=label, place=k.appearance("Limits & scale", group),
                       bind=f"pref.{key}", max_width=LIMIT_FIELD_W, visible=live(facet), extra={"problem": limit_problem}, **kw)


def _same(options) -> list:
    return [(v, v) for v in options]


_PHONE = lambda s: s.prefs.layout_reason()  # noqa: E731 — the one reason both layout switches give


SPECS: tuple[ControlSpec, ...] = (
    # ── Axes ──────────────────────────────────────────────────────────────
    ControlSpec(id="axis_target", kind=k.CHOICE, label="Axis #", place=k.appearance("Axes"), bind="pref.axis_target",
                options=lambda s: s.prefs.axis_options(),
                visible=live_and("typography", lambda s: s.prefs.axis_row_offered()), registry="_axis_cb"),
    _number("axis_label_size", "Axis label size", "axis_label_size", "Axes", 1, 96, 1, 0, "typography"),
    _number("tick_label_size", "Tick label size", "tick_label_size", "Axes", 1, 96, 1, 0, "typography"),
    _number("title_size", "Title size", "title_size", "Axes", 1, 128, 1, 0, "typography"),
    _number("x_tick_angle", "X tick angle°", "x_tick_angle", "Axes", 0, 90, 1, 0, "typography"),
    _number("group_label_size", "Group label size", "group_label_size", "Axes", 1, 96, 1, 0, "group_labels"),
    _switch("tick_major", "Major", "tick_major", "Axes", "typography", "tick_visibility"),
    _switch("tick_minor", "Minor", "tick_minor", "Axes", "typography", "tick_visibility"),
    _number("tick_length", "Tick length", "tick_length", "Axes", 0.0, 20.0, 0.5, 1, "typography"),
    _choice("tick_direction", "Tick direction", "tick_direction", "Axes", _same(("out", "in", "inout")),
            "typography"),
    # ── Legend ────────────────────────────────────────────────────────────
    _switch("legend_show", "Show legend", "legend_show", "Legend", "legend"),
    _number("legend_font_size", "Font size", "legend_font_size", "Legend", 6, 24, 1, 0, "legend"),
    _choice("legend_loc", "Location", "legend_loc", "Legend",
            _same(("best", "upper right", "upper left", "lower right", "lower left")), "legend"),
    # ── Lines & markers ───────────────────────────────────────────────────
    _choice("line_style", "Line style", "line_style", "Lines & markers", LINE_STYLES, "line_marks"),
    _number("line_width", "Line width", "line_width", "Lines & markers", 0.1, 8.0, 0.1, 1, "line_marks"),
    _choice("marker_style", "Marker style", "marker_style", "Lines & markers", MARKER_STYLES, "point_marks"),
    _number("marker_size", "Marker size", "marker_size", "Lines & markers", 0.0, 20.0, 0.5, 1, "point_marks"),
    _number("marker_edge_width", "Marker edge width", "marker_edge_width", "Lines & markers", 0.0, 5.0, 0.1, 1,
            "point_marks"),
    # ── Grid ──────────────────────────────────────────────────────────────
    _switch("grid_show", "Show grid", "grid_show", "Grid", "grid"),
    _number("grid_alpha", "Opacity", "grid_alpha", "Grid", 0.0, 1.0, 0.05, 2, "grid"),
    _choice("grid_style", "Line style", "grid_style", "Grid", _same(("-", "--", ":", "-.")), "grid"),
    # ── Limits & scale ────────────────────────────────────────────────────
    _limit("x_lim_min", "X limits", "x_lim_min", "x_lim", "axis_limits"),
    _limit("x_lim_max", "X limits, high end", "x_lim_max", "x_lim", "axis_limits",
           label_hidden="the row's caption, X limits, names both ends"),
    _limit("y_lim_min", "Y limits", "y_lim_min", "y_lim", "axis_limits"),
    _limit("y_lim_max", "Y limits, high end", "y_lim_max", "y_lim", "axis_limits",
           label_hidden="the row's caption, Y limits, names both ends"),
    _limit("c_lim_min", "Color limit, low end", "c_lim_min", "c_lim", "colour_limits", placeholder="auto",
           tooltip=COLOUR_LIMIT_TIP, label_hidden="the row's caption, Color limits, names both ends"),
    _limit("c_lim_max", "Color limit, high end", "c_lim_max", "c_lim", "colour_limits", placeholder="auto",
           tooltip=COLOUR_LIMIT_TIP, label_hidden="the row's caption, Color limits, names both ends"),
    ControlSpec(id="auto_scale", kind=k.ACTION, label="Auto scale", place=k.appearance("Limits & scale"),
                button=k.DEFAULT, on_press=lambda s: s.prefs.autoscale(),
                tooltip="Clear the typed limits — X, Y and color — on every panel of this "
                        "figure and let the plot scale its own axes again."),
    ControlSpec(id="x_log", kind=k.SWITCH, label="X log", place=k.appearance("Limits & scale", "log"),
                bind="pref.x_log", visible=live_and("log_axes", lambda s: s.prefs.log_offered("x"))),
    ControlSpec(id="y_log", kind=k.SWITCH, label="Y log", place=k.appearance("Limits & scale", "log"),
                bind="pref.y_log", visible=live_and("log_axes", lambda s: s.prefs.log_offered("y"))),
    # The per-cell scatter pins its log state to preferences of its own (default on), so the shared keys, which other
    # plot types reset to linear, cannot silently turn it off.
    # The base each log axis is drawn in: an editable combo adopted by the sidebar (``properties_view._LogBaseCombo``), its
    # value the base as named ("10", "2", "3", "e", or any number above 1). Its visibility is the sidebar's, with its label.
    ControlSpec(id="x_log_base", kind=k.TEXT, label="X log base", place=k.appearance("Limits & scale", "log_base"),
                bind="pref.x_log_base", extra={"problem": log_base_problem},
                tooltip="Base of the X log axis — 10, 2, 3, e, or any number above 1.",
                label_hidden="the row's caption, Log base, with X and Y beside it, names both"),
    ControlSpec(id="y_log_base", kind=k.TEXT, label="Y log base", place=k.appearance("Limits & scale", "log_base"),
                bind="pref.y_log_base", extra={"problem": log_base_problem},
                tooltip="Base of the Y log axis — 10, 2, 3, e, or any number above 1.",
                label_hidden="the row's caption, Log base, with X and Y beside it, names both"),
    ControlSpec(id="scatter_x_log", kind=k.SWITCH, label="X log", place=k.appearance("Limits & scale", "log"),
                bind="pref.scatter_x_log", visible=live_and("log_axes", lambda s: s.prefs.log_offered("x"))),
    ControlSpec(id="scatter_y_log", kind=k.SWITCH, label="Y log", place=k.appearance("Limits & scale", "log"),
                bind="pref.scatter_y_log", visible=live_and("log_axes", lambda s: s.prefs.log_offered("y"))),
    # ── Layout ────────────────────────────────────────────────────────────
    # ── Density (the per-cell scatter) and Cell values (the Heat Map): each redraws the figure ─────────
    _switch("scatter_density", "Color by density", "scatter_density", "Density", "scatter_density"),
    ControlSpec(id="heatmap_value_format", kind=k.TEXT, label="Value format", place=k.appearance("Cell values"),
                bind="pref.heatmap_value_format", placeholder="%.2f", visible=live("cell_values"),
                extra={"problem": format_problem},
                tooltip="printf-style format for the number in each cell — %.2f for two "
                        "decimals, %.1e for scientific notation, %d for a whole number. "
                        "Leave blank to pick a format from the metric and the magnitude."),
    ControlSpec(id="layout_tight", kind=k.SWITCH, label="Tight", place=k.appearance("Layout", "engine"),
                bind="pref.layout_tight", visible=live("layout_engine"), disabled=_PHONE),
    ControlSpec(id="layout_constrained", kind=k.SWITCH, label="Constrained", place=k.appearance("Layout", "engine"),
                bind="pref.layout_constrained", visible=live("layout_engine"), disabled=_PHONE),
)

BY_ID: dict[str, ControlSpec] = k.by_id(SPECS)
