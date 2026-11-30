"""The Bar tab's *Then relative to* row, inside its Fold change popover.

Appended below the shared fold-change controls by ``tab_view`` — the Bar tab's
own module, so the shared popover (``core/fold_change_controls_view``) neither
knows about it nor offers it on Line or Response, which do not apply it::

    Then relative to
    [Treatment ▾] = [Vehicle ▾]
    within each: [x] RNA

A **standing setting**, applied on every redraw (``_baseline_ratio``), not a
one-shot fill like the per-sample editor's *Pair*: it is stored as the rule on
``BarPlotState`` and recomputed from the plate's annotation each time, so
re-annotating the plate cannot leave it pointing at the wrong bars.

Choosing a value ticks the "within each" variables the baseline bars differ on
(``variable_pairing.default_within``) — for vehicle wells that sit at one dose
but span both RNAs, RNA is ticked and Dose is not. Whether the rule could be
applied, and why not, is written on the figure; the row only states the rule.

Two stacked lines so it fits the phone Controls sheet.

The three controls are specs (:func:`specs`) over the Bar tab's ``BarPlotState`` rule, kept on the state by the page's
binder: the Bar store resolves their ``bar.rel_variable`` / ``bar.rel_value`` / ``bar.rel_within`` paths through
:func:`read` and :func:`write` (:class:`RelativeToStore` is a store of just these). *Within each* is a
:class:`_WithinChecks` — a row of check boxes, one per annotating variable but the chosen one, the look it has always
had — adopted into its spec. A write is the rule itself: choosing a variable takes its first value and ticks the
variables the reference bars differ on; choosing a value re-ticks them; ticking one keeps the rest.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from review.domain import plot_members as _members
from review.domain import variable_pairing as _vp
from review.features.barplot.renderer import redraw_bars
from ui import theme
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

VARIABLE_PATH, VALUE_PATH, WITHIN_PATH = "bar.rel_variable", "bar.rel_value", "bar.rel_within"
PATHS = (VARIABLE_PATH, VALUE_PATH, WITHIN_PATH)

VARIABLE_TIP = (
    "Divide each bar by the bar that matches it on the ticked variables "
    "but holds this value — e.g. Treatment = Vehicle. Needs a per-sample "
    "control; reference bars become the dotted line at 1.")
#: Why the value is greyed while no variable is chosen.
NO_VARIABLE = "Pick 'Then relative to' first"

#: The variable combo's "off" entry.
OFF_LABEL = "—"


def _slice(ctx):
    return ctx.state.feature_slice("bar")


def _vset(ctx):
    return getattr(ctx.state.selection, "variables", None)


def set_relative_to(ctx, variable_id: str, value_id: str, within) -> None:
    """Write the rule (empty ids turn it off) and redraw the bars."""
    slice_ = _slice(ctx)
    if slice_ is None:
        return
    slice_.rel_variable_id = str(variable_id or "")
    slice_.rel_value_id = str(value_id or "") if variable_id else ""
    slice_.rel_within = [str(v) for v in (within or [])] if variable_id else []
    redraw_bars(ctx)


def _wells(ctx):
    # The row is built with the tab, which can be before the bar runtime's key source is wired; until it is there are
    # no members to offer, and the binder's next refresh (the page is built each time it opens) fills the row.
    keys = getattr(getattr(getattr(ctx, "runtime", None), "barplot", None), "current_keys", None)
    return _members.member_wells(ctx, "bar") if callable(keys) else {}


def variable_options(ctx) -> list[Option]:
    """*—* (off), then each variable that annotates the plotted members."""
    return [Option("", OFF_LABEL), *[Option(v.id, v.name) for v in _vp.annotating_variables(_vset(ctx), _wells(ctx))]]


def _chosen_variable(ctx) -> str:
    slice_ = _slice(ctx)
    chosen = slice_.rel_variable_id if slice_ is not None else ""
    return chosen if chosen in {o.value for o in variable_options(ctx)} else ""


def value_options(ctx) -> list[Option]:
    """The chosen variable's values, by their display labels."""
    vset = _vset(ctx)
    variable = vset.by_id(_chosen_variable(ctx)) if vset else None
    return [Option(v.id, variable.display_label(v.id)) for v in (variable.values if variable is not None else ())]


def within_options(ctx) -> list[Option]:
    """Every annotating variable but the chosen one."""
    chosen = _chosen_variable(ctx)
    return [Option(v.id, v.name) for v in _vp.annotating_variables(_vset(ctx), _wells(ctx)) if v.id != chosen]


def _value(ctx) -> str:
    options = value_options(ctx)
    slice_ = _slice(ctx)
    held = slice_.rel_value_id if slice_ is not None else ""
    return held if any(o.value == held for o in options) else (options[0].value if options else "")


def _defaults(ctx, variable_id: str, value_id: str) -> list:
    return list(_vp.default_within(_vset(ctx), _wells(ctx), variable_id, value_id))


def read(ctx, path: str):
    """The value of a ``bar.rel_*`` path. The value shows the variable's first value while the state holds none."""
    if path == VARIABLE_PATH:
        return _chosen_variable(ctx)
    if path == VALUE_PATH:
        return _value(ctx)
    if path == WITHIN_PATH:
        slice_ = _slice(ctx)
        offered = {o.value for o in within_options(ctx)}
        return frozenset(v for v in (slice_.rel_within if slice_ is not None else ()) if v in offered)
    raise KeyError(path)


def write(ctx, path: str, value) -> None:
    """Write the rule: a variable takes its first value and ticks what the reference bars differ on, a value re-ticks,
    a tick keeps the rest. An off variable clears the rule."""
    if path == VARIABLE_PATH:
        variable_id = str(value or "")
        first = next(iter(value_options_for(ctx, variable_id)), "")
        set_relative_to(ctx, variable_id, first, _defaults(ctx, variable_id, first) if variable_id else [])
    elif path == VALUE_PATH:
        variable_id = _chosen_variable(ctx)
        set_relative_to(ctx, variable_id, str(value or ""), _defaults(ctx, variable_id, str(value or "")))
    elif path == WITHIN_PATH:
        ticked = set(value or ())
        within = [o.value for o in within_options(ctx) if o.value in ticked]
        set_relative_to(ctx, _chosen_variable(ctx), _value(ctx), within)
    else:
        raise KeyError(path)


def value_options_for(ctx, variable_id: str) -> list[str]:
    """The value ids of *variable_id*, first to last."""
    vset = _vset(ctx)
    variable = vset.by_id(variable_id) if vset and variable_id else None
    return [v.id for v in (variable.values if variable is not None else ())]


class RelativeToStore:
    """A store of just these controls, for a host with no store of its own (a test, the bare row)."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx

    def read(self, path: str):
        return read(self.ctx, path)

    def write(self, path: str, value) -> None:
        write(self.ctx, path, value)


def specs() -> dict[str, ControlSpec]:
    """The row's three specs by field. Their place is the Fold change page, below the shared controls."""
    place = k.card("Fold change")
    return {
        "variable": ControlSpec(
            id="bar_rel_variable", kind=k.CHOICE, label="Then relative to", place=place, bind=VARIABLE_PATH,
            options=lambda s: variable_options(s.ctx), tooltip=VARIABLE_TIP, refresh_on_open=True),
        "value": ControlSpec(
            id="bar_rel_value", kind=k.CHOICE, label="Value", place=place, bind=VALUE_PATH,
            options=lambda s: value_options(s.ctx),
            disabled=lambda s: None if _chosen_variable(s.ctx) else NO_VARIABLE,
            label_hidden="the variable beside it names the choice: it reads 'Treatment = Vehicle'"),
        "within": ControlSpec(
            id="bar_rel_within", kind=k.MULTI, label="within each", place=place, bind=WITHIN_PATH,
            options=lambda s: within_options(s.ctx), visible=lambda s: bool(_chosen_variable(s.ctx)),
            label_hidden="the widget carries its own 'within each' caption"),
    }


class _WithinChecks(QWidget):
    """*within each* and a check box per variable: the row the page has always drawn, bound through
    ``bindingAdapter`` / ``bindingSetOptions``."""

    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel("within each", self))
        box = QWidget(self)
        self._row = QHBoxLayout(box)
        self._row.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(box)
        lay.addStretch(1)
        self._box = box
        self._checks: dict[str, QCheckBox] = {}
        self._offered: list[tuple[str, str]] = []
        self._quiet = False

    def bindingSetOptions(self, options) -> None:
        offered = [(o.value, o.label) for o in options]
        if offered == self._offered:
            return
        ticked = self.checked()
        self._offered = offered
        while self._row.count():
            widget = self._row.takeAt(0).widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._checks.clear()
        for vid, name in offered:
            check = QCheckBox(name, self._box)
            check.setChecked(vid in ticked)
            check.toggled.connect(self._toggled)
            self._row.addWidget(check)
            self._checks[vid] = check

    def _toggled(self, _on: bool) -> None:
        if not self._quiet:
            self.changed.emit()

    def checked(self) -> frozenset:
        return frozenset(vid for vid, check in self._checks.items() if check.isChecked())

    def setChecked(self, value) -> None:
        self._quiet = True
        try:
            for vid, check in self._checks.items():
                check.setChecked(vid in value)
        finally:
            self._quiet = False

    def bindingAdapter(self):
        return self.checked, self.setChecked, self.changed


def build_relative_to_row(ctx, parent: QWidget, layout, binder=None) -> QWidget:
    """Build the row into *layout*: *Then relative to*, ``[variable] = [value]``, and *within each* once a variable is
    chosen. *binder* is the host page's (the Bar page's, whose store resolves the ``bar.rel_*`` paths); a bare row gets
    a binder of just these. ``_aw_refresh`` re-reads the variables and the state."""
    from ui.controls.binding import Binder
    from ui.controls.build import adopt, render_rows

    if binder is None:
        binder = Binder(RelativeToStore(ctx))
    fields = specs()

    box = QWidget(parent)
    outer = QVBoxLayout(box)
    outer.setContentsMargins(0, theme.Spacing.xs, 0, 0)
    outer.setSpacing(theme.Spacing.xs)
    caption = QLabel("Then relative to", box)
    outer.addWidget(caption)
    line = QWidget(box)
    row = QHBoxLayout(line)
    row.setContentsMargins(0, 0, 0, 0)

    class _Beside:
        """The line as a host for ``render_rows``: the controls side by side (the page draws the caption itself)."""

        def add_row(self, _caption: str, *widgets: QWidget) -> QWidget:
            for w in widgets:
                row.addWidget(w)
            return widgets[0]

    variable = render_rows(_Beside(), [fields["variable"]], binder)[fields["variable"].id].widget
    caption.setBuddy(variable)                                     # the caption names the variable choice
    row.addWidget(QLabel("=", line))
    value = render_rows(_Beside(), [fields["value"]], binder)[fields["value"].id].widget
    outer.addWidget(line)
    within = _WithinChecks(box)
    adopt(fields["within"], within, binder, item=within)
    outer.addWidget(within)
    layout.addWidget(box)

    # The names the row's combos have always carried (the tests and the phone fit read them).
    variable.setObjectName("barRelVariable")      # this opening's widgets: the binder may still hold the last one's
    value.setObjectName("barRelValue")
    box._aw_refresh = binder.refresh
    ctx.widgets.register("_bar_rel_row", box)
    binder.refresh()
    return box
