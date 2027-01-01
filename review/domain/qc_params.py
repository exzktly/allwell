"""QC parameter model + the pure debris-gating verdict (§B / QC editor).

The QC "layer" is intentionally **non-destructive and composable**: it never
deletes rows or mutates the canonical ``Included`` flag (which manual curation
and cell-gating own). Instead it computes a separate per-cell ``QC_Pass`` series
from the persisted shape metrics, and the single inclusion chokepoint
(:func:`review.data.data_loading.df_included_mask`) ANDs the two together —
so the effective inclusion is ``manual-keep AND passes-QC``.

Because the verdict is a pure function of (shape metrics, thresholds), it can be
recomputed live whenever the thresholds change in the QC sidebar view — no
re-segmentation, no re-run. Flat-field correction is *not* part of this layer:
it rescales pixel intensities at quantification time and can only be changed by
re-running the pipeline.

This module is Qt-free and dependency-light (pandas only) so the gating logic is
unit-tested without the app.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from review.domain.size_classes import SizeClass, SizeClassRule

# CSV columns the gate reads. ``area`` is always present as the base ``area_px``
# measurement (``shape_area`` too when shape features are selected); ``solidity``
# is emitted unconditionally by the pipeline so the gate is editable post-hoc.
AREA_COLS = ("shape_area", "area_px")
#: The columns the gate's size bound and the size classes judge, first present wins. Debris is judged on how much of a
#: cell there is, and in a whole-volume run that is its volume (µm³ when the voxel's size is known, else voxels), so the
#: two volume columns come first; only a volume run's table has them, so a 2-D table falls through to ``AREA_COLS``
#: unchanged. ``AREA_COLS`` itself is deliberately NOT widened: the nanowell cell area and the population gate's input
#: read it, and a footprint stays the footprint there (and ``Area`` in every picker of a volume run).
SIZE_COLS = ("volume_um3", "volume_vox", *AREA_COLS)
#: The unit each size column is measured in, as the labels and tooltips of every bound name it.
SIZE_UNITS = {"volume_um3": "µm³", "volume_vox": "voxels"}
PIXEL_UNIT = "px"
SOLIDITY_COL = "shape_solidity"
# Circularity (4π·area/perimeter², 1.0 = perfect circle) is emitted
# unconditionally by the pipeline, so this gate is always editable post-hoc.
CIRCULARITY_COL = "shape_circularity"
# Area of the connected bright *region* a cell sits in (always emitted by the
# pipeline). Rejecting on this catches debris StarDist shattered into many small
# cells — the fragments share one large region the per-cell size gate can't see.
REGION_AREA_COL = "qc_region_area"


def size_column(columns) -> str | None:
    """The column the size bound and the size classes judge in a table with *columns* (:data:`SIZE_COLS`), or ``None``."""
    present = set(columns)
    return next((c for c in SIZE_COLS if c in present), None)


def size_unit(column: str | None) -> str:
    """The unit of a size column: ``µm³`` or ``voxels`` for a volume column, else ``px`` (an area in pixels)."""
    return SIZE_UNITS.get(column, PIXEL_UNIT)


def _set_in(unit_text: str) -> str:
    """``set in pixels for a 2-D run`` / ``set in µm³ for another run``: where a bound in *unit_text* came from."""
    return "set in pixels for a 2-D run" if unit_text == PIXEL_UNIT else f"set in {unit_text} for another run"


def size_unit_reason(unit_text: str) -> str:
    """Why the size bounds in *unit_text* judge nothing on a dataset measured in another unit: the sentence the gate's
    boxes and the size-class rows give (``These bounds were set in pixels for a 2-D run.``)."""
    return f"These bounds were {_set_in(unit_text)}."


def size_unit_clause(unit_text: str) -> str:
    """The same fact as a clause for a sentence of its own (``the size classes were set in pixels for a 2-D run``)."""
    return f"the size classes were {_set_in(unit_text)}"


def dataset_size_unit(ctx) -> str:
    """The unit the size bound and the size classes are judged in on the loaded dataset: ``µm³`` or ``voxels`` when its
    tables carry a volume column (a whole-volume run), else ``px`` — read from the channel list the load filled, which
    holds every shape column the tables have (``data_loading.detect_shape_features``)."""
    # getattr: written for a caller that passes no context, or a partial one.
    channel = getattr(getattr(ctx, "state", None), "channel", None)
    return size_unit(size_column(getattr(channel, "shape_features", None) or ()))


def _text(v: float | None) -> str | None:
    """A size bound as the panel's box shows it (``:g``, six significant digits); ``None`` stays ``None``. The panel
    rebuilds every bound from that text, so two bounds are the same edit-wise when their texts are."""
    return None if v is None else f"{v:g}"


def _first_col(df, names) -> str | None:
    for n in names:
        if n in df.columns:
            return n
    return None


def _pos(v: Any) -> float | None:
    """Coerce to a positive float bound, or ``None`` when unset.

    A 0 / negative / blank value means "no bound" — matching the Analyze QC
    defaults (the entries default to ``0``), and avoiding the ``max_area == 0``
    foot-gun of excluding every cell. Infinity is no bound either: as a minimum
    it would exclude every cell, and the loader refuses it.
    """
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if 0 < f < float("inf") else None


def is_nanowell_run(info: dict[str, Any] | None) -> bool:
    """Whether ``pipeline_info.json`` describes a nanowell-mode run.

    The pipeline writes a ``nanowell`` block for every nanowell run
    (``pipeline.nanowell_task.record_nanowell_info``) and never otherwise.
    """
    return isinstance(info, dict) and isinstance(info.get("nanowell"), dict)


def default_exclude_border_cells(info: dict[str, Any] | None) -> bool:
    """The border switch's default for a dataset: on, except for nanowell runs.

    A plate Merge Plates built from a nanowell run and an ordinary one carries
    the nanowell block too, marked as partly ordinary
    (:mod:`domain.nanowell_sidecar`). It defaults **on**: what the switch drops
    is counted on the panel and in the funnel, whereas a partial cell kept in
    the ordinary wells is a wrong row nothing marks.
    """
    from domain.nanowell_sidecar import is_partly_ordinary

    if not is_nanowell_run(info):
        return True
    return is_partly_ordinary(info["nanowell"])


def default_exclude_soft_nanowells(info: dict[str, Any] | None) -> bool:
    """The nanowell focus switch's default for a dataset: on for a nanowell run, off for any other (where there is
    no nanowell for it to judge, so it would do nothing while reading as a filter in force)."""
    return is_nanowell_run(info)


def _fraction(value: Any) -> float:
    """*value* as a nanowell focus fraction, or the default when it is not one the rule accepts."""
    from review.domain.nanowell_rim_focus import DEFAULT_FRACTION, clamp_fraction

    accepted = clamp_fraction(value)
    return DEFAULT_FRACTION if accepted is None else accepted


def recorded_cut_setting(info: dict[str, Any] | None) -> dict:
    """The Z setting (``pipeline.zstack_record.z_setting``) the sidecar's recorded focus cut was typed for: the one the
    run recorded beside it (``qc_options.focus_min_z_setting``), else the setting the run itself measured on."""
    from pipeline.zstack_record import z_setting

    info = info if isinstance(info, dict) else {}
    stamp = (info.get("qc_options") or {}).get("focus_min_z_setting")
    return z_setting(block=stamp if isinstance(stamp, dict) else (info.get("z") or {}))


def recorded_cut_is_stale(info: dict[str, Any] | None) -> bool:
    """Whether the recorded focus cut was typed for a Z setting other than the one the dataset was measured on, so it is
    on another scale and is not seeded. A run that recorded no setting beside its cut is taken to have set it on its own."""
    from pipeline.zstack_record import setting_differs

    info = info if isinstance(info, dict) else {}
    stamp = (info.get("qc_options") or {}).get("focus_min_z_setting")
    return isinstance(stamp, dict) and setting_differs(stamp, info.get("z"))


@dataclass(frozen=True)
class QCParams:
    """Editable debris-gating thresholds. ``enabled`` mirrors the Analyze
    *Remove debris* toggle; the bounds are ``None`` when unset (no gate)."""

    enabled: bool = False
    #: Whether the run's own per-field quality verdicts exclude rows.
    #:
    #: **Off by default, and deliberately.** The field-quality subsystem
    #: reports; it does not decide. Turning it on filters out every row whose
    #: field the run flagged, which changes every number in the app — so it is
    #: a thing the user chooses after reading what was flagged, not a default
    #: they discover by finding their counts have moved.
    #:
    #: It is here rather than in its own block because it is the same kind of
    #: thing as the debris gate, edited on the same panel, persisted in the
    #: same section, and ANDed at the same chokepoint.
    exclude_flagged_fields: bool = False
    #: Whether cells whose own outline read as soft are excluded.
    #:
    #: **Off by default for the same reason as the field verdict above**, and a
    #: separate switch from it because the two answer different questions and
    #: neither subsumes the other. The field verdict is the run's six-metric
    #: judgement about a *whole* field — it sees a field that is clipped or
    #: unlike the rest of the plate, and it removes all of it or none of it.
    #: This one is an absolute cut on each cell's own boundary sharpness, so it
    #: removes the soft *part* of a field: a focus gradient across one FOV, or
    #: a coverslip tilt, neither of which is a whole-field fact and neither of
    #: which is a rectangle.
    exclude_soft_cells: bool = False
    #: Whether cells the field of view cuts are excluded (MATLAB's
    #: ``imclearborder`` rule, read from the pipeline's ``qc_touches_border``
    #: flag — see :mod:`review.data.border_gate`).
    #:
    #: **On by default for a dataset, off for a nanowell one** — but the
    #: dataclass default is ``False`` and the dataset default is decided in
    #: :meth:`from_pipeline_info` (:func:`default_exclude_border_cells`),
    #: because only the sidecar can say which kind of run it was. A partial
    #: cell's area and totals describe a fragment, so for an ordinary plate the
    #: honest default is to drop it. A nanowell run is different: its image is
    #: tiled across a lattice of wells, the tile edge is not a well edge, and
    #: its cells are assigned to wells by the nanowell measurement itself, so
    #: dropping everything a tile edge touches would remove cells for a reason
    #: that has nothing to do with them.
    #:
    #: Independent of ``enabled``: it is not a debris bound and writes its own
    #: ``Border_Pass`` column, so it needs no debris bound set to take effect.
    exclude_border_cells: bool = False
    #: Whether the cells of a nanowell whose rim was out of focus at a timepoint are excluded there
    #: (:mod:`review.domain.nanowell_rim_focus`, written as ``NW_Focus_Pass`` by
    #: :mod:`review.data.nanowell_focus_gate`).
    #:
    #: **On by default for a nanowell run, and meaningless for any other** — the dataclass default is ``False``
    #: and :meth:`from_pipeline_info` decides (:func:`default_exclude_soft_nanowells`). Unlike the per-cell cut it
    #: needs no number from the user: the rule is relative to the well's own sharp rims at that timepoint, so it
    #: can be on from the first open, and every surface it changes says what it left out.
    exclude_soft_nanowells: bool = False
    #: The fraction of its well's sharp rims (their 90th percentile at that timepoint) a nanowell's rim must reach
    #: to count as in focus (``nanowell_rim_focus.DEFAULT_FRACTION``, between ``MIN_FRACTION`` and ``MAX_FRACTION``).
    nanowell_focus_fraction: float = 0.75
    #: The per-cell focus value below which a cell counts as out of focus.
    #:
    #: **Absolute, never relative to the frame.** A score relative to its own
    #: field cannot see a field that is uniformly soft, because every cell in
    #: it deviates from its neighbours by nothing — measured, the relative
    #: median is exactly 1.000 at three very different focus states. The
    #: estimator behind the column is a transition *width* in pixels, which is
    #: what lets this be one number: gain and pedestal do not move it, and
    #: brightness, nucleus size and crowding move it under 5 %. Clipping does
    #: move it — a flat-topped nucleus reads sharper — so a cut chosen on an
    #: unsaturated plate is too aggressive on a saturated one.
    #:
    #: Seeded from the run's own sidecar when it stated one, because the value
    #: depends mostly on the microscope rather than on the plate. ``None`` means no
    #: cut, which is what a dataset whose run stated none carries.
    focus_min: float | None = None
    min_area: float | None = None
    max_area: float | None = None
    min_solidity: float | None = None
    max_region_area: float | None = None
    min_circularity: float | None = None
    max_circularity: float | None = None
    #: Two labelled cell-size classes (:mod:`review.domain.size_classes`), counted per nanowell over the cells this
    #: gate and the other layers keep. Not an inclusion layer: it leaves every cell in, and only decides which class
    #: a kept cell is counted in. Here because it is edited on the same panel and must be saved, restored and
    #: carried by the dataset tools with the rest of it; a blank rule (the default) classifies nothing.
    size_classes: SizeClassRule = field(default_factory=SizeClassRule)
    #: The size class the whole analysis is restricted to — its index in :attr:`size_classes` (0 or 1) — or ``None``
    #: for every cell. Unlike the rule itself this *is* an inclusion layer: while it names a class of a complete rule,
    #: every cell outside that class is left out of every plot, statistic and export (``Population_Pass``,
    #: ``review.data.population_gate``). A choice that names no class of a complete rule restricts nothing
    #: (:meth:`population_rule`), and the Plotting band says so rather than offering it.
    population: int | None = None
    #: The unit :attr:`min_area` / :attr:`max_area` were typed in (``px``, ``µm³`` or ``voxels``); ``None`` is pixels,
    #: which is what every bound seeded from a run's ``qc_options`` or saved before volume runs existed was. A bound is
    #: judged only against a column of its own unit (:meth:`size_bounds_apply`): a pixel count compared with a volume
    #: would exclude or keep cells by accident, so it waits, shown disabled, until the user types a bound afresh.
    size_unit: str | None = None

    def restamp_size_unit(self, current: QCParams, unit: str, touched=()) -> tuple[QCParams, list[str]]:
        """``(parameters, cleared)``: these parameters with the unit of the gate's size bounds, and of the size-class rule,
        stamped as *unit* (the table's size unit) wherever the user has just committed a **bound** — and left in the unit
        they were set in everywhere else. ``px`` is stored as ``None``, which is what every older save reads as.

        A bound counts as committed when its value differs from *current*'s, or its name is in *touched* (the box was
        typed in, which retyping the value already in force is: ``min_area`` / ``max_area``, and ``size_min_<k>`` /
        ``size_max_<k>`` for class *k*). A label-only edit, or an edit of any other bound (solidity, circularity), commits
        no size bound and re-stamps nothing, so a bound set in pixels stays pixels there.

        **One unit per gate and one per rule, never a mixed pair.** A stamp that moves the gate's unit (or the rule's)
        clears every bound of it that was not committed and was still in the old unit, and names it in *cleared* (with where
        it was set) — a
        pixel maximum left beside a freshly typed volume minimum would be compared with micrometres cubed."""
        touched = set(touched)
        stamp = None if unit == PIXEL_UNIT else unit
        cleared: list[str] = []
        out = self
        gate_names = ("min_area", "max_area")
        # The panel rebuilds a bound from its box text, formatted with ``:g`` (six significant digits), so an untouched
        # 1234567 comes back as 1234570. Bounds are therefore compared through that text, and a bound that was not
        # committed keeps *current*'s exact value rather than the rounded one.
        gate_committed = {n for n in gate_names
                          if n in touched or _text(getattr(self, n)) != _text(getattr(current, n))}
        if gate_committed:
            changes: dict[str, Any] = {"size_unit": stamp}
            moved_gate = (current.size_unit or PIXEL_UNIT) != unit
            for name in gate_names:
                if name in gate_committed:
                    continue
                kept = getattr(current, name)
                changes[name] = kept
                if moved_gate and kept is not None:
                    changes[name] = None
                    cleared.append(f"the gate's {'minimum' if name == 'min_area' else 'maximum'} "
                                   f"({_set_in(current.size_unit or PIXEL_UNIT)})")
            out = replace(out, **changes)
        else:
            out = replace(out, size_unit=current.size_unit,
                          **{n: getattr(current, n) for n in gate_names})
        rule, was = self.size_classes, current.size_classes
        committed = {(k, part) for k, (a, b) in enumerate(zip(rule.classes, was.classes)) for part in ("min", "max")
                     if _text(getattr(a, f"{part}_area")) != _text(getattr(b, f"{part}_area"))}
        committed |= {(int(n.rsplit("_", 1)[1]), n.split("_")[1]) for n in touched
                      if n.startswith(("size_min_", "size_max_"))}
        if committed:
            moved = was.unit_text != unit
            rows = []
            for k, c in enumerate(rule.classes):
                old = was.classes[k] if k < len(was.classes) else None
                lo, hi = c.min_area, c.max_area
                for part in ("min", "max"):
                    if (k, part) in committed:
                        continue
                    kept = getattr(old, f"{part}_area") if old is not None else getattr(c, f"{part}_area")
                    if moved and kept is not None:
                        cleared.append(f"{c.label or f'class {k + 1}'}'s {'minimum' if part == 'min' else 'maximum'} "
                                       f"({_set_in(was.unit_text)})")
                        kept = None
                    lo, hi = (kept, hi) if part == "min" else (lo, kept)
                rows.append(SizeClass(c.label, lo, hi))
            rule = SizeClassRule(tuple(rows), unit=stamp)
        else:
            rule = SizeClassRule(tuple(SizeClass(c.label, o.min_area, o.max_area) for c, o in
                                       zip(rule.classes, was.classes)) + tuple(rule.classes[len(was.classes):]),
                                 unit=was.unit)
        return replace(out, size_classes=rule), cleared

    def with_size_unit(self, current: QCParams, unit: str, touched=()) -> QCParams:
        """:meth:`restamp_size_unit`'s parameters alone."""
        return self.restamp_size_unit(current, unit, touched)[0]

    def size_bounds_apply_in(self, unit: str) -> bool:
        """Whether the size bounds were set in *unit*."""
        return (self.size_unit or PIXEL_UNIT) == unit

    def size_bounds_apply(self, column: str | None) -> bool:
        """Whether the size bounds were set in the unit of *column* (the table's size column)."""
        return self.size_bounds_apply_in(size_unit(column))

    # ── (de)serialization ────────────────────────────────────────────────
    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "exclude_flagged_fields": bool(self.exclude_flagged_fields),
            "exclude_soft_cells": bool(self.exclude_soft_cells),
            "exclude_border_cells": bool(self.exclude_border_cells),
            "exclude_soft_nanowells": bool(self.exclude_soft_nanowells),
            "nanowell_focus_fraction": float(self.nanowell_focus_fraction),
            "focus_min": self.focus_min,
            "min_area": self.min_area,
            "max_area": self.max_area,
            "min_solidity": self.min_solidity,
            "max_region_area": self.max_region_area,
            "min_circularity": self.min_circularity,
            "max_circularity": self.max_circularity,
            "size_classes": self.size_classes.to_list(),
            "population": self.population,
            **({"size_unit": self.size_unit} if self.size_unit else {}),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> QCParams:
        d = d or {}
        return cls(
            enabled=bool(d.get("enabled", False)),
            exclude_flagged_fields=bool(d.get("exclude_flagged_fields", False)),
            exclude_soft_cells=bool(d.get("exclude_soft_cells", False)),
            exclude_border_cells=bool(d.get("exclude_border_cells", False)),
            exclude_soft_nanowells=bool(d.get("exclude_soft_nanowells", False)),
            nanowell_focus_fraction=_fraction(d.get("nanowell_focus_fraction")),
            focus_min=_pos(d.get("focus_min")),
            min_area=_pos(d.get("min_area")),
            max_area=_pos(d.get("max_area")),
            min_solidity=_pos(d.get("min_solidity")),
            max_region_area=_pos(d.get("max_region_area")),
            min_circularity=_pos(d.get("min_circularity")),
            max_circularity=_pos(d.get("max_circularity")),
            size_classes=SizeClassRule.from_list(d.get("size_classes")),
            population=_class_index(d.get("population")),
            size_unit=d.get("size_unit") if isinstance(d.get("size_unit"), str) and d.get("size_unit") else None,
        )

    @classmethod
    def from_pipeline_info(cls, info: dict[str, Any] | None) -> QCParams:
        """Seed from a dataset's ``pipeline_info.json`` ``qc_options`` block so
        the QC view opens pre-populated with the thresholds used at run time.

        Also migrates the retired legacy ``cell_gating.cell_area_threshold``
        into the QC layer's ``min_area`` (enabling the gate) so datasets created
        before the QC layer keep their cell-area filtering — now QC-owned.
        """
        info = info if isinstance(info, dict) else {}
        qc = info.get("qc_options", {}) or {}
        enabled = bool(qc.get("remove_debris", False))
        min_area = _pos(qc.get("min_area"))
        legacy = _pos((info.get("cell_gating", {}) or {}).get("cell_area_threshold"))
        if min_area is None and legacy is not None:
            min_area = legacy
            enabled = True
        return cls(
            enabled=enabled,
            # The run states the cut and never applies it, so this is where it
            # first does anything. ``exclude_soft_cells`` is deliberately NOT
            # seeded on with it: a recorded threshold is the user saying "this
            # is my microscope's number", not "drop those cells from every
            # plot without telling me".
            focus_min=None if recorded_cut_is_stale(info) else _pos(qc.get("focus_min")),
            exclude_border_cells=default_exclude_border_cells(info),
            exclude_soft_nanowells=default_exclude_soft_nanowells(info),
            min_area=min_area,
            max_area=_pos(qc.get("max_area")),
            min_solidity=_pos(qc.get("min_solidity")),
            max_region_area=_pos(qc.get("max_region_area")),
            min_circularity=_pos(qc.get("min_circularity")),
            max_circularity=_pos(qc.get("max_circularity")),
        )

    def with_updates(self, **changes: Any) -> QCParams:
        # normalize numeric bounds through _pos so 0/"" become None
        for k in ("min_area", "max_area", "min_solidity", "max_region_area",
                  "min_circularity", "max_circularity", "focus_min"):
            if k in changes:
                changes[k] = _pos(changes[k])
        if "enabled" in changes:
            changes["enabled"] = bool(changes["enabled"])
        if "nanowell_focus_fraction" in changes:
            changes["nanowell_focus_fraction"] = _fraction(changes["nanowell_focus_fraction"])
        if "size_classes" in changes and not isinstance(changes["size_classes"], SizeClassRule):
            changes["size_classes"] = SizeClassRule.from_list(changes["size_classes"])
        if "population" in changes:
            changes["population"] = _class_index(changes["population"])
        return replace(self, **changes)

    def population_rule(self, unit: str | None = None) -> tuple[SizeClassRule, int] | None:
        """``(rule, class index)`` while :attr:`population` names a class of a complete size-class rule — the
        analysis is then restricted to that class — else ``None``: every cell, whatever was chosen.

        With *unit* (the loaded dataset's size unit, :func:`dataset_size_unit`) a rule set in another unit is treated as
        incomplete too: it classifies nothing on this table (``size_classes.classify_rows``), so restricting to its class
        would leave out every cell. Without it the choice is read as saved, which is what the Plotting band shows."""
        k = self.population
        if k is None or not self.size_classes.active() or not 0 <= k < len(self.size_classes.classes):
            return None
        if unit is not None and self.size_classes.unit_text != unit:
            return None
        return self.size_classes, k

    def population_label(self, unit: str | None = None) -> str:
        """The chosen class's label while the analysis is restricted to it, else ``""`` (*unit*: :meth:`population_rule`)."""
        chosen = self.population_rule(unit)
        return chosen[0].labels[chosen[1]] if chosen is not None else ""

    def nanowell_focus_rule(self):
        """The :class:`~review.domain.nanowell_rim_focus.RimFocusRule` these parameters put in force."""
        from review.domain.nanowell_rim_focus import RimFocusRule

        return RimFocusRule(bool(self.exclude_soft_nanowells), float(self.nanowell_focus_fraction))

    @property
    def focus_gate_is_active(self) -> bool:
        """True when the focus cut would actually exclude anything.

        Both halves are required, and the asymmetry is the point: a cut with
        the switch off is a number the user has recorded, and the switch on
        with no cut is a request this app cannot honour — §D.2d measured why
        nothing may supply a default here. Either alone must filter nothing.
        """
        return bool(self.exclude_soft_cells) and self.focus_min is not None

    @property
    def is_active(self) -> bool:
        """True when the gate would actually exclude anything (enabled with at
        least one bound set)."""
        return self.enabled and any(
            b is not None for b in
            (self.min_area, self.max_area, self.min_solidity, self.max_region_area,
             self.min_circularity, self.max_circularity)
        )


def _class_index(value) -> int | None:
    """A saved :attr:`QCParams.population`: a non-negative whole number, or ``None`` for anything else."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        k = int(value)
    except (TypeError, ValueError):
        return None
    return k if k >= 0 and float(value) == k else None


def compute_qc_pass(df, params: QCParams):
    """Return an int Series (1 = passes QC, 0 = debris) aligned to ``df``.

    Pure function of the frame's shape metrics and ``params``. A cell fails when
    a present metric falls outside a set bound; cells whose metric is missing /
    NaN are treated as **passing** (we never exclude a cell we can't measure).
    When the gate is inactive, every row passes.
    """
    import pandas as pd

    passed = pd.Series(1, index=df.index, dtype=int)
    if not params.is_active or df is None or len(df) == 0:
        return passed

    fail = pd.Series(False, index=df.index)
    area_col = size_column(df.columns)
    if (area_col is not None and params.size_bounds_apply(area_col)
            and (params.min_area is not None or params.max_area is not None)):
        area = pd.to_numeric(df[area_col], errors="coerce")
        if params.min_area is not None:
            fail |= (area < params.min_area).fillna(False)
        if params.max_area is not None:
            fail |= (area > params.max_area).fillna(False)
    if SOLIDITY_COL in df.columns and params.min_solidity is not None:
        sol = pd.to_numeric(df[SOLIDITY_COL], errors="coerce")
        fail |= (sol < params.min_solidity).fillna(False)
    if REGION_AREA_COL in df.columns and params.max_region_area is not None:
        region = pd.to_numeric(df[REGION_AREA_COL], errors="coerce")
        fail |= (region > params.max_region_area).fillna(False)
    if CIRCULARITY_COL in df.columns and (
        params.min_circularity is not None or params.max_circularity is not None
    ):
        circ = pd.to_numeric(df[CIRCULARITY_COL], errors="coerce")
        if params.min_circularity is not None:
            fail |= (circ < params.min_circularity).fillna(False)
        if params.max_circularity is not None:
            fail |= (circ > params.max_circularity).fillna(False)

    passed[fail] = 0
    return passed


def get_qc_params(ctx) -> QCParams:
    """Current QC thresholds, lazily seeded from the dataset's ``pipeline_info``
    on first access so the view opens with the run's settings.

    A8 residuals-ledger R1/R4: pure typed state — reads/seeds ``ctx.state.qc``
    (thresholds) from ``ctx.state.dataset.pipeline_info``, so it takes ``ctx``
    and names no god-object. This is what lets the row-fetch data service
    (``data_loading.get_rows``) project QC purely from ``ctx``."""
    qc = ctx.state.qc
    if qc.params is None:
        info = ctx.state.dataset.pipeline_info
        qc.params = QCParams.from_pipeline_info(info)
    return qc.params
