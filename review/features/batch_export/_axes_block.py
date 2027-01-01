"""The Axes block and what it decides of a run's figures: which panels are drawn, their limits and scales.

Functions over a panel. The values are the panel's (``_axes``, ``state.AxesState``) and its mode's declarations
(``_PANELS``, ``_SHARE_X``, ``_X_PANELS``, the row labels); a run parses them once into ``_run_axes``."""

from __future__ import annotations

from ui import metrics, theme
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)
from review.features.batch_export._panels import (
    AxesSpec, PanelAxis, figure_height, panel_axes,
)
from widgets.form_grid import FormGrid
from review.features.batch_export import controls
from review.features.batch_export.state import AxesState, AxisFields
from review.features.batch_export._page import AttrRegistry, form_wide
from ui.controls.build import render_rows
from ui import text_roles

#: The three answers the scale combos offer, and what each means to
#: ``_panels.pin_scales``. ``None`` is "leave it alone" and is deliberately not
#: the same as linear: a figure that derived a logarithmic axis from its own
#: data — the Response tab's dose axis — keeps it, where pinning ``False``
#: would take it linear for a user who never touched the control.
SCALE_CHOICES = (
    ("Auto", None),
    ("Linear", False),
    ("Log", True),
)


def parse_limit(text: str) -> float | None:
    """An axis bound the user typed, or ``None`` for blank and for nonsense.

    Unreadable reads as blank rather than as a kept previous value, the same
    rule the Response panel's fit bounds follow: a user who typed ``1OO`` and
    got an axis capped at 100 would have no way to tell the figure was not
    answering the question they asked. Blank is the honest answer to a field
    that says nothing, and the bound autoscales.
    """
    text = (text or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None
#: The axis-limit fields hold this many digits' width.
_LIMIT_EDIT_CHARS = 7
def _limit_edit_w() -> int:
    """The width of an axis-limit field and its column's caption: ``_LIMIT_EDIT_CHARS`` digits in a line edit's font
    and chrome, measured on a probe because the caption above the fields is built before them. The probe has no
    parent, so it is gone once measured rather than left hidden in the panel."""
    return metrics.chars_width(QLineEdit(), _LIMIT_EDIT_CHARS)
# Shared width for OUTPUT-SETTINGS row labels so the value controls line up in a
# single column (Folder / Format / Style Preset / Channel / Fold change).
_FIELD_LABEL_W = 108
#: What a ``QCheckBox``'s indicator and its gap to the text take, on top of the
#: text itself. Qt does not offer this as a metric that is right across styles,
#: so it is a measured constant rather than a computed one — generous by a few
#: pixels, because the cost of being short is a clipped panel name.
_CHECKBOX_INDICATOR_W = 26
#: Slack between the widest label and the first field, so the column does not
#: read as two words jammed together.
_LABEL_PADDING_W = 12


def build_axes_rows(panel, form: FormGrid) -> None:
    """The Axes block: a shared x row, then one row per panel.

    Every field is optional and blank means "leave it as it is", falling
    through to whatever the app-wide Export Style sidebar holds — which is
    the range a batch figure already came out with. A blank written as a
    number would turn "I did not set a bottom" into "the bottom is zero".

    The x row is shared because the panels of a stack share their x axis:
    the line and bar figures are one time axis read three ways, and a
    separate x range per panel would let a user set three ranges on one
    axis and see the last one win.
    """

    # Its own small table, under an eyebrow, rather than rows of the form grid: the min, max and scale fields
    # line up in columns under their own headings, and a panel row's label is a checkbox.
    form.add_eyebrow("Axes")
    # Not "blank = auto", which is what this said and is not what happens:
    # an unfilled field falls through to whatever the app-wide Export Style
    # sidebar holds, and that may itself be a hard limit somebody set on a
    # different plot on a different day. A user who read "auto" and left the
    # fields empty got a folder of figures clipped to it, with nothing
    # saying so.
    form.add_wide(text_roles.help_text("A blank field keeps the export style sidebar's limit."))
    layout = QVBoxLayout()
    layout.setSpacing(theme.Spacing.xs)

    # Column headers. Four unlabelled columns of numbers read as three
    # numbers and a word once they are filled, because the ``min`` / ``max``
    # placeholders disappear exactly when the block gets hard to scan.
    head = QHBoxLayout()
    spacer = QLabel("")
    spacer.setFixedWidth(axes_label_width(panel))
    head.addWidget(spacer)
    columns = [("min", None), ("max", None)]
    if panel._AXES_SCALE_OFFERED:
        columns.append(("scale", theme.Metrics.combo_min_w))
    for text, width in columns:
        cap = text_roles.help_text(text)
        if width is None:
            # As wide as the limit fields under it, measured again when the type changes, as the fields are.
            metrics.hold_width(cap, lambda _cap: _limit_edit_w())
        else:
            cap.setFixedWidth(width)
        head.addWidget(cap)
    head.addStretch(1)
    layout.addLayout(head)

    panel._x_min_edit = panel._x_max_edit = panel._x_scale_cb = None
    panel._axes = AxesState()
    if panel._X_IS_NUMERIC:
        # The x row is shared, and the bar stack's categorical x has none — see ``_X_IS_NUMERIC``.
        x_row = QHBoxLayout()
        # ``setFixedWidth``, not a minimum: a minimum let the widest row's label push its own fields right, so a
        # five-row grid meant to be scanned down a column started its fields at three different x positions.
        x_label = text_roles.field_label(x_row_label(panel))
        x_label.setFixedWidth(axes_label_width(panel))
        x_row.addWidget(x_label)
        render_axes_row(panel, x_row, "x", x_row_label(panel), ticked=False)
        panel._x_min_edit, panel._x_max_edit = panel._axes_x_low, panel._axes_x_high
        panel._x_scale_cb = getattr(panel, "_axes_x_scale", None)
        x_row.addStretch(1)
        layout.addLayout(x_row)
    build_panel_rows(panel, layout)
    form_wide(form, layout)
    panel._cmd_binder.refresh()


def axes_fields(panel, key: str) -> AxisFields:
    """The fields of the Axes row *key* (``x`` or a panel's key), made on first use."""
    if key == "x":
        return panel._axes.x
    return panel._axes.panels.setdefault(key, AxisFields())


def render_axes_row(panel, row: QHBoxLayout, key: str, label: str, *, ticked: bool,
                     lead: QWidget | None = None) -> None:
    """Render the Axes row *key* into *row*: the specs bound to ``self._axes``, widgets after any *lead*."""
    class _Row:
        def add_row(self, _caption: str, *widgets: QWidget) -> QWidget:
            for w in widgets:
                row.addWidget(w)
            return widgets[0]

    axes_fields(panel, key)
    specs = controls.axes_row_specs(
        key, label=label, ticked=ticked,
        scale_labels=panel._scale_combo_labels() if panel._AXES_SCALE_OFFERED else None,
        limit_width=_limit_edit_w())
    render_rows(_Row(), specs, panel._cmd_binder, registry=AttrRegistry(panel))
    for name in ("low", "high"):
        metrics.hold_chars_width(getattr(panel, f"_axes_{key}_{name}"), _LIMIT_EDIT_CHARS)
    if ticked:
        getattr(panel, f"_axes_{key}_included").setFixedWidth(axes_label_width(panel))


def axes_label_width(panel) -> int:
    """Width of the Axes block's first column, measured not guessed.

    ``_FIELD_LABEL_W`` is sized for the words the rest of the column uses
    ("Format:", "Also write:"); a panel row's label is whatever the mode
    called its panel, and at 108 px the line stack rendered "Fraction
    abov" and "N above cut". A clipped label is worse here than anywhere
    else in the panel, because the whole point of the row is which panel
    it governs — and Qt clips silently, so it reads as a name rather than
    as a truncation.
    """
    metrics = panel.fontMetrics()
    widest = max((metrics.horizontalAdvance(p.label) for p in panel._PANELS),
                 default=0)
    if len(panel._PANELS) > 1:
        widest += _CHECKBOX_INDICATOR_W
    return max(_FIELD_LABEL_W, widest + _LABEL_PADDING_W)


def build_panel_rows(panel, layout: QVBoxLayout) -> None:
    """One row per panel this mode declares. See ``_build_axes_rows``."""
    #: ``{panel key: (include checkbox, min edit, max edit, scale combo)}``, the widgets of each row's controls.
    #: Built from ``_PANELS`` rather than written out, so a mode that declares a panel gets its row by declaring it.
    panel._panel_rows: dict = {}
    single = len(panel._PANELS) == 1
    for section in panel._PANELS:
        row = QHBoxLayout()
        # A single-panel mode has nothing to select between, so a tick would be one that can only be wrong:
        # unticking it asks for a figure with no panels. Its label still names the row, so the layout matches the
        # stacked modes'. "Y:", not the panel's own name — under a row called "X:" the only reading that makes
        # the pairing obvious is "Y:", and calling it "Plot:" actively obstructed it.
        if single:
            label = text_roles.field_label(panel._Y_ROW_LABEL)
            label.setFixedWidth(axes_label_width(panel))
            row.addWidget(label)
        render_axes_row(panel, row, section.key, section.label, ticked=not single)
        key = section.key
        panel._panel_rows[key] = (
            None if single else getattr(panel, f"_axes_{key}_included"),
            getattr(panel, f"_axes_{key}_low"), getattr(panel, f"_axes_{key}_high"),
            getattr(panel, f"_axes_{key}_scale", None))
        row.addStretch(1)
        layout.addLayout(row)


def x_row_label(panel) -> str:
    return panel._X_ROW_LABEL


def snapshot_axes(panel) -> AxesSpec:
    """Read the Axes block once, for the whole of one run.

    Once, for the reason :class:`ScatterAxes` is read once: the export runs on a
    worker thread while the window stays live, so a field edited mid-export would
    apply to some of the run's figures and not others — one output
    directory, one manifest, two different sets of axes and nothing in
    either file saying which it got.
    """
    axes = panel._axes
    if axes is None or not axes.panels:
        return AxesSpec()
    flush_text_fields(panel)

    def scale(fields: AxisFields) -> bool | None:
        # ``None`` where the mode declined the column — its own control owns the scale, and Auto is what leaves
        # that alone.
        if not panel._AXES_SCALE_OFFERED or not 0 <= fields.scale < len(SCALE_CHOICES):
            return None
        return SCALE_CHOICES[fields.scale][1]

    panels = tuple(
        (section.key, PanelAxis(
            included=axes.panels[section.key].included,
            y_min=parse_limit(axes.panels[section.key].low),
            y_max=parse_limit(axes.panels[section.key].high),
            y_log=scale(axes.panels[section.key]),
        ))
        for section in panel._PANELS if section.key in axes.panels
    )
    x = axes.x if panel._X_IS_NUMERIC else None
    return AxesSpec(
        x_min=parse_limit(x.low) if x is not None else None,
        x_max=parse_limit(x.high) if x is not None else None,
        x_log=scale(x) if x is not None else None,
        panels=panels,
    )


def flush_text_fields(panel) -> None:
    """Write what the text fields show into the state, for a run that starts before a field has finished.

    A field commits on Enter or on leaving it, and a button press does not always take the focus off a field (a
    macOS push button does not take focus when clicked), so a figure's limit typed last would otherwise be one the
    run never saw.

    The binder already does this before the panel's own ACTION presses (Run among them); it is repeated here
    because these readers are also reached from paths that are no press on this binder — the run summary, the
    queue's settings snapshot, the gallery's drawn-keys check."""
    binder = getattr(panel, "_cmd_binder", None)
    if binder is not None:
        binder.flush_text()


def axes_spec(panel) -> AxesSpec:
    """This run's axes answer, or a neutral one outside a run.

    Neutral rather than a fresh read: a figure written outside a run — by a
    test, or by a future caller — must not silently pick up whatever the
    panel's fields happen to hold, which is the same ambient-state mistake
    the destination spool is scoped to avoid.
    """
    return panel._run_axes if panel._run_axes is not None else AxesSpec()


def panel_figure(panel, fig, *, share_x: tuple[str, ...] | None = None):
    """Lay *fig* out with this run's kept panels. See ``_panels.panel_axes``."""
    return panel_axes(fig, panel._PANELS, axes_spec(panel),
                      share_x=panel._SHARE_X if share_x is None else share_x)


def axes_pairs(panel, fig, spec: AxesSpec) -> list:
    """``(panel key, axes)`` for every axes on *fig*.

    A single-panel mode repeats its one key across however many axes the
    figure carries, because that is what its figure is: the faceted scatter
    draws one axes per group and they are all the same plot, so one scale
    answer governs all of them. A stacked mode pairs its kept panels with
    the figure's axes in order, which is the order ``panel_axes`` added
    them in.
    """
    drawn = spec.drawn_keys() or tuple(p.key for p in panel._PANELS)
    if len(panel._PANELS) == 1:
        return [(panel._PANELS[0].key, ax) for ax in fig.axes]
    return list(zip(drawn, fig.axes))


def panel_figsize(panel, width: float, height: float,
                   drawn: int) -> tuple[float, float]:
    """The figure size for a run that kept *drawn* of this mode's panels."""
    return (width, figure_height(height, len(panel._PANELS), drawn))


def axes_block_refuses_the_run(panel) -> bool:
    """Refuse a run the Axes block has asked for impossibly, and say why.

    Checked before the jobs rather than discovered inside one. Both of the
    things it catches produce a *file*, which is what makes them worth a
    dialog: a figure with no panels is not a smaller figure, it is a blank
    page, and a log axis pinned from zero is a frame matplotlib quietly
    rescales — so in each case a run would write forty of them and look
    like it had worked.
    """
    if snapshot_axes(panel).draws_nothing():
        QMessageBox.warning(
            panel, "No panels",
            "Every panel is unticked under Axes, so there is nothing to "
            "draw. Tick at least one.")
        return True
    complaints = axes_complaints(panel)
    if complaints:
        QMessageBox.warning(
            panel, "Axis limits",
            "The Axes block asks for a range that cannot be drawn:\n\n  \u2022 "
            + "\n  \u2022 ".join(complaints)
            + "\n\nClear or correct those fields and run again.")
        return True
    return False


def axes_complaints(panel) -> list[str]:
    """Every AXES field that cannot mean what it says, named by its row.

    Two kinds, both of which used to go through silently:

    * **min at or above max.** The columns are headed ``min`` and ``max``,
      so this is a typo rather than a request for an inverted axis — and
      the equal case is not even that: matplotlib expands a zero-width
      range to an interval of its own choosing and draws a frame whose
      numbers are nothing the user typed.
    * **a log axis bounded at or below zero.** ``log`` of zero is not a
      position on the axis, so matplotlib drops the bound and autoscales.
      The figure then comes out with a range nobody asked for and no sign
      that the field was ignored.

    Reported together rather than one at a time, so a user who mistyped
    two rows fixes both before the next run.
    """
    spec = snapshot_axes(panel)
    single = len(panel._PANELS) == 1
    rows = [(x_row_label(panel),
             spec.x_min, spec.x_max, spec.x_log)]
    for section in panel._PANELS:
        axis = spec.for_panel(section.key)
        if not axis.included:
            # An unticked panel is not drawn, so its fields describe
            # nothing. Refusing a run over them would block it on a value
            # that has no effect.
            continue
        name = panel._Y_ROW_LABEL if single else section.label
        rows.append((name, axis.y_min, axis.y_max, axis.y_log))
    out: list[str] = []
    for name, low, high, log in rows:
        if low is not None and high is not None and low >= high:
            out.append(f"{name}: min ({low:g}) is not below max "
                       f"({high:g}).")
        if log:
            below = [v for v in (low, high) if v is not None and v <= 0]
            if below:
                out.append(
                    f"{name}: a log scale has no position for "
                    f"{below[0]:g}, so that bound would be dropped and the "
                    f"axis autoscaled.")
    return out
