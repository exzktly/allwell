"""Two labelled cell-size classes, judged on each cell's size (its area in pixels; its volume in a whole-volume run, in
``µm³`` or voxels, with the unit shown on every bound): the rule Home → Cell Gating holds, the Nanowells page
counts by, and the Segmentation view and the nanowell crops colour each kept cell's outline by
(:func:`classify_rows`, ``ui.theme.size_class_inks``).

A user who has imaged no marker that tells two cell types apart — T cells from dendritic cells, say — can still
tell them apart by size when their size ranges barely overlap. The rule is two **classes**, each a label the user
types and a size range in that unit, **inclusive at both ends** and read from the same size column as the debris gate
(``qc_params.size_column``), so "120 px" means the same thing on both rows of the panel. A bound left blank is open:
``[350, —]`` is every cell of at least 350 px that the debris gate keeps.

**The ranges may leave a gap and may not overlap.** Two populations whose sizes overlap a little are best counted
with the doubtful sizes left out of both, so a cell in neither range is *unclassified* — counted and reported, never
dropped silently and never forced into a class. A cell in both would be counted twice, so overlapping ranges are
refused with the reason (:meth:`SizeClassRule.problem`).

**Nothing is classified until the rule is complete** (:meth:`SizeClassRule.active`): both labels typed and distinct,
each class bounded on at least one side, no range inverted, the two not overlapping. An incomplete rule is kept as
typed — the panel shows what is wrong with it — and every metric it would feed is undefined with the reason
"size classes not set", never computed from half a rule.

The classes are counted over the cells Cell Gating keeps: the debris gate and every other inclusion layer run first,
so a class bound outside the debris gate's own bounds simply finds no cells there (:func:`clipped_by_gate` says so).

Here rather than in the Nanowells feature because the rule is a QC parameter (``QCParams.size_classes``), persisted
and carried with the rest of the Cell Gating settings, and ``review/domain`` may not import a feature.

Qt-free.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

#: How a metric is named before the user labels the classes; :meth:`SizeClassRule.name` puts the labels in their place.
PLACEHOLDERS = ("Size class 1", "Size class 2")
_PLACEHOLDER_RE = re.compile("|".join(re.escape(p) for p in PLACEHOLDERS))
#: How many classes the rule has. The model is a tuple so it could hold more; the panel offers two.
N_CLASSES = 2
#: What the ratio's column joins the two labels with (:func:`class_ratio_column`); a label may not contain it
#: (:meth:`SizeClassRule.problem`), so the column always reads back as exactly two labels.
LABEL_SEPARATOR = "::"
#: The decimals an area is compared at (:func:`classify`).
AREA_DECIMALS = 6
#: The class index of a cell in no class (:func:`classify`).
UNCLASSIFIED = -1


def _bound(value) -> float | None:
    """*value* as an area bound, or ``None`` (open) when blank, unparseable, not finite, or not above zero — the debris
    gate's own rule (``qc_params._pos``), so a typed 0 is "no bound" on both rows of the panel."""
    if isinstance(value, bool):
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 0 else None


@dataclass(frozen=True)
class SizeClass:
    """One class: its label and its inclusive area range in pixels (``None`` = open on that side)."""

    label: str = ""
    min_area: float | None = None
    max_area: float | None = None

    @property
    def low(self) -> float:
        return 0.0 if self.min_area is None else float(self.min_area)

    @property
    def high(self) -> float:
        return math.inf if self.max_area is None else float(self.max_area)

    def range_text(self, unit: str = "px") -> str:
        """``80–250 px``, ``≥ 350 px`` or ``≤ 60 px`` (``µm³`` or ``voxels`` in place of ``px`` for a volume run)."""
        if self.min_area is not None and self.max_area is not None:
            return f"{self.min_area:g}–{self.max_area:g} {unit}"
        if self.min_area is not None:
            return f"≥ {self.min_area:g} {unit}"
        if self.max_area is not None:
            return f"≤ {self.max_area:g} {unit}"
        return "any size"


@dataclass(frozen=True)
class SizeClassRule:
    """The two classes as typed. ``classes`` always has :data:`N_CLASSES` entries; blank ones are unset."""

    classes: tuple = (SizeClass(), SizeClass())
    #: The unit the bounds were typed in (``px``, ``µm³`` or ``voxels``); ``None`` is pixels, which is what every rule
    #: saved before volume runs was. A rule is applied only to a column of its own unit (:func:`classify_rows`).
    unit: str | None = None

    @property
    def unit_text(self) -> str:
        return self.unit or "px"

    @classmethod
    def of(cls, *rows, unit: str | None = None) -> SizeClassRule:
        """A rule from ``(label, min_area, max_area)`` rows, each bound normalised as the panel's boxes are."""
        built = [SizeClass(str(label or "").strip(), _bound(lo), _bound(hi)) for label, lo, hi in rows]
        built += [SizeClass()] * (N_CLASSES - len(built))
        return cls(tuple(built[:N_CLASSES]), unit=unit or None)

    def is_blank(self) -> bool:
        """Nothing typed at all: the rule is simply not in use."""
        return all(not c.label and c.min_area is None and c.max_area is None for c in self.classes)

    def problem(self) -> str:
        """Why the rule classifies nothing, in a sentence for the panel; ``""`` when it is complete."""
        if self.is_blank():
            return "No size classes are set."
        for k, c in enumerate(self.classes, start=1):
            if not c.label:
                return f"Class {k} needs a label."
            if LABEL_SEPARATOR in c.label:
                # The ratio's column holds both labels joined by it (``class_ratio_column``), so a label containing it
                # could not be read back as two.
                return f"{c.label} may not contain “{LABEL_SEPARATOR}”."
            if c.min_area is None and c.max_area is None:
                return f"{c.label} needs a minimum or a maximum area."
            if c.low > c.high:
                return (f"{c.label}'s minimum ({c.min_area:g} {self.unit_text}) is above its maximum "
                        f"({c.max_area:g} {self.unit_text}).")
        a, b = self.classes
        if a.label.casefold() == b.label.casefold():
            return "The two classes need different labels."
        if a.low <= b.high and b.low <= a.high:
            return (f"{a.label} ({a.range_text(self.unit_text)}) and {b.label} ({b.range_text(self.unit_text)}) overlap, so a cell could be "
                    "counted in both; leave a gap between them, or let them meet without sharing a value.")
        return ""

    def active(self) -> bool:
        return not self.problem()

    @property
    def labels(self) -> tuple:
        return tuple(c.label for c in self.classes)

    def key(self) -> tuple:
        """What counts were computed for: equal keys give equal classes. An inactive rule's key is ``()``."""
        if not self.active():
            return ()
        return (*((c.label, c.min_area, c.max_area) for c in self.classes), *([self.unit] if self.unit else []))

    def text(self) -> str:
        """The rule in words for a figure's note: ``T cells 80–250 px, DCs 350–1200 px``."""
        if not self.active():
            return "not set"
        return ", ".join(f"{c.label} {c.range_text(self.unit_text)}" for c in self.classes)

    def name(self, text: str) -> str:
        """*text* with the placeholder class names (:data:`PLACEHOLDERS`) replaced by the user's labels; unchanged
        while the rule is incomplete, so a metric still reads "Size class 1 count" until there is a class to name."""
        if not self.active():
            return text
        # Both at once: replaced one after the other, a first label containing the second placeholder ("Size class
        # 2") would be rewritten by the second replacement.
        labels = dict(zip(PLACEHOLDERS, self.labels))
        return _PLACEHOLDER_RE.sub(lambda m: labels[m.group(0)], text)

    # ── persistence (the ``size_classes`` entry of the QC parameters) ──
    def to_list(self) -> list:
        """The rule as saved: one ``{"label", "min_area", "max_area"}`` per class, an empty list when blank."""
        if self.is_blank():
            return []
        return [{"label": c.label, "min_area": c.min_area, "max_area": c.max_area, **({"unit": self.unit} if self.unit else {})}
                for c in self.classes]

    @classmethod
    def from_list(cls, rows) -> SizeClassRule:
        """The rule as saved; anything not a list of mappings reads as a blank rule."""
        if not isinstance(rows, (list, tuple)):
            return cls()
        parsed = [(r.get("label"), r.get("min_area"), r.get("max_area")) for r in rows if isinstance(r, dict)]
        unit = next((r.get("unit") for r in rows if isinstance(r, dict) and isinstance(r.get("unit"), str)), None)
        return cls.of(*parsed, unit=unit)


def classify(areas, rule: SizeClassRule) -> np.ndarray:
    """Each area's class index (0, 1, …) or :data:`UNCLASSIFIED`; every cell is unclassified under an inactive rule,
    and so is a cell with no area. Inclusive at both ends."""
    # Rounded far below a pixel: a nanowell run writes ``area_px`` as ``area_um2 / pixel_um**2``, so a cell of
    # exactly 250 px can read 250.0000000001 and would fall outside an inclusive 250 by float noise alone.
    values = np.round(pd.to_numeric(pd.Series(areas), errors="coerce").to_numpy(dtype=float), AREA_DECIMALS)
    out = np.full(len(values), UNCLASSIFIED, dtype=int)
    if not rule.active():
        return out
    finite = np.isfinite(values)
    for k, c in enumerate(rule.classes):
        out[finite & (values >= c.low) & (values <= c.high) & (out == UNCLASSIFIED)] = k
    return out


def area_column(columns) -> str | None:
    """The size column of a cell table with *columns* that the rule is judged on: the one the debris gate's size
    bound reads (``qc_params.size_column``), so a class means the same thing as the gate — the volume in a
    whole-volume run, the footprint area in a 2-D one; ``None`` without one."""
    from review.domain.qc_params import size_column     # here, not at the top: qc_params imports this module

    return size_column(columns)


def classify_rows(rows, rule: SizeClassRule) -> np.ndarray | None:
    """Each row of the cell table *rows* as :func:`classify` places it, by its :func:`area_column`; ``None`` when the
    rule is inactive or the table has no area column — "not classified" is not "every cell unclassified"."""
    if rows is None or not rule.active():
        return None
    col = area_column(getattr(rows, "columns", ()))
    if col is None:
        return None
    from review.domain.qc_params import size_unit

    if rule.unit_text != size_unit(col):
        return None         # bounds typed in another unit than this column: not classified, never judged on it
    return classify(rows[col], rule)


#: The per-cell column a class's share is plotted from: ``shape_class_share::<label>``, 1 for a cell in the class, 0 for
#: a cell outside it, blank for a cell with no area. Its mean over a well's kept cells is the class's share of them,
#: so every plot that takes a per-cell value — and its fold change — offers the share. Named with the ``shape_``
#: prefix because it *is* a morphology-derived per-cell value, which is what puts it beside the shape features in
#: the channel list and exempts it from the fluorescence gate and the ON cutoff everywhere those are decided
#: (``pipeline.shape_features.is_shape_column``); named after the label so the column says which class it is.
#: Written by the Population layer's projector (``review.data.population_gate``) while the rule is complete.
SHARE_PREFIX = "shape_class_share::"


def share_column(label: str) -> str:
    """The share column of the class labelled *label*."""
    return f"{SHARE_PREFIX}{label}"


def share_columns(rule: SizeClassRule) -> list[str]:
    """The share columns a complete *rule* puts in the rows, in class order; ``[]`` for an incomplete one."""
    return [share_column(label) for label in rule.labels] if rule.active() else []


def is_share_column(col) -> bool:
    return isinstance(col, str) and col.startswith(SHARE_PREFIX)


#: The per-cell column the ratio of the two classes is plotted from: ``shape_class_ratio::<label 1>::<label 2>``, 1
#: for a cell in the first class, 0 for one in the second, blank for any other. Unlike a share, its plotted value is
#: **not** a mean of it: every reduction of a set of cells to one number — a timepoint of a well, a field, a pooled
#: group — counts its 1s over its 0s instead (:func:`class_ratio_of_counts`), so the value is n(first) / n(second) of
#: exactly the cells the reduction holds. ``data_loading._aggregate_timepoint`` and the stats extras branch on
#: :func:`is_class_ratio_column`; a view that draws one value per cell has no ratio to draw and says so.
#: Not to be confused with ``review.domain.ratio_models``' channel ratios (``ratio:<name>``, ``is_ratio_key``): those
#: are one channel over another *within each cell*, a per-cell value like any other; this is one class's count over the
#: other's, which no single cell has. Hence the ``class_`` in every name here.
CLASS_RATIO_PREFIX = "shape_class_ratio::"


def class_ratio_column(rule: SizeClassRule) -> str | None:
    """The ratio column of a complete *rule*, or ``None``."""
    if not rule.active():
        return None
    a, b = rule.labels
    return f"{CLASS_RATIO_PREFIX}{a}{LABEL_SEPARATOR}{b}"


def is_class_ratio_column(col) -> bool:
    return isinstance(col, str) and col.startswith(CLASS_RATIO_PREFIX)


def is_class_column(col) -> bool:
    """A share or ratio column — a per-cell value derived from the size classes rather than measured."""
    return is_share_column(col) or is_class_ratio_column(col)


def class_ratio_not_per_cell(col: str) -> str:
    """What a view that draws one value per cell says when asked for a ratio column."""
    return (f"{shape_column_label(col)} is one number per set of cells — a well, a field or a group at a timepoint "
            "— not a value of each cell, so this view, which draws each cell, has nothing to draw. Plot it as the "
            "line of Line Graphs or the bars of Bar Plots, on the Heat Map or on Response Curves.")


def class_ratio_of_counts(values) -> float:
    """n(1) / n(0) over *values* (a ratio column's 1s and 0s; anything else ignored); NaN with no 0 — a ratio over an
    empty second class is undefined, never infinite, as on the Nanowells page."""
    v = np.asarray(values, dtype=float)
    second = int(np.count_nonzero(v == 0))
    return float(np.count_nonzero(v == 1)) / second if second else float("nan")


def class_columns(rule: SizeClassRule) -> list[str]:
    """Every per-cell column a complete *rule* puts in the rows — each class's share, then the ratio — in the order
    the channel list shows them; ``[]`` for an incomplete rule."""
    ratio = class_ratio_column(rule)
    return [*share_columns(rule), *([ratio] if ratio else [])]


def shape_column_label(col: str) -> str:
    """A readable name for a ``shape_*`` per-cell column: ``T cells share`` / ``T cells : DCs ratio`` for a class
    column, else the shape catalogue's label, else the column itself. Every place that names a shape column goes
    through here, so a class column is never shown as its raw name."""
    if is_share_column(col):
        return f"{col[len(SHARE_PREFIX):]} share"
    if is_class_ratio_column(col):
        a, _sep, b = col[len(CLASS_RATIO_PREFIX):].partition(LABEL_SEPARATOR)
        return f"{a} : {b} ratio"
    from pipeline.shape_features import label_for

    return label_for(col) or col


def diameter_um(area_px: float, pixel_um: float) -> float:
    """The diameter in µm of a circle of *area_px* pixels at *pixel_um* µm per pixel."""
    return 2.0 * math.sqrt(float(area_px) / math.pi) * float(pixel_um)


def diameter_um_from_volume(volume_um3: float) -> float:
    """The diameter in µm of a sphere of *volume_um3* µm³: ``(6 V / π)^(1/3)``."""
    return (6.0 * float(volume_um3) / math.pi) ** (1.0 / 3.0)


def volume_diameter_text(c: SizeClass) -> str:
    """A class's volume range as equivalent-sphere diameters, ``≈ 4.2–7.8 µm``. Never a circle: a volume has no
    pixel size to take a circle from."""
    if c.min_area is not None and c.max_area is not None:
        return f"≈ {diameter_um_from_volume(c.min_area):.1f}–{diameter_um_from_volume(c.max_area):.1f} µm"
    if c.min_area is not None:
        return f"≈ ≥ {diameter_um_from_volume(c.min_area):.1f} µm"
    if c.max_area is not None:
        return f"≈ ≤ {diameter_um_from_volume(c.max_area):.1f} µm"
    return ""


def diameter_text(c: SizeClass, pixel_um: float | None, unit: str = "px") -> str:
    """A class's range as equivalent-circle diameters, ``≈ 10.1–12.4 µm``; ``""`` without a pixel size. In ``µm³``
    the range is read as equivalent-sphere diameters (:func:`volume_diameter_text`); in ``voxels`` there is no scale to
    give a diameter, so ``""``."""
    if unit == "µm³":
        return volume_diameter_text(c)
    if unit == "voxels":
        return ""
    if pixel_um is None or not math.isfinite(pixel_um) or pixel_um <= 0:
        return ""
    if c.min_area is not None and c.max_area is not None:
        return f"≈ {diameter_um(c.min_area, pixel_um):.1f}–{diameter_um(c.max_area, pixel_um):.1f} µm"
    if c.min_area is not None:
        return f"≈ ≥ {diameter_um(c.min_area, pixel_um):.1f} µm"
    if c.max_area is not None:
        return f"≈ ≤ {diameter_um(c.max_area, pixel_um):.1f} µm"
    return ""


def clipped_by_gate(rule: SizeClassRule, gate_min: float | None, gate_max: float | None, unit: str = "px") -> str:
    """A sentence when the debris gate's area bounds cut into a class's range — the classes are counted over the
    cells the gate keeps, so the part of a range outside it can hold no cell — or ``""``."""
    if not rule.active():
        return ""
    cut = []
    for c in rule.classes:
        if (gate_min is not None and c.low < gate_min) or (gate_max is not None and c.high > gate_max):
            cut.append(c.label)
    if not cut:
        return ""
    bounds = f"{gate_min:g}" if gate_min is not None else "—"
    bounds += f"–{gate_max:g}" if gate_max is not None else "–—"
    return (f"The debris gate keeps {'volumes' if unit != 'px' else 'areas'} {bounds} {unit}, which cuts into {' and '.join(cut)}: the classes count only "
            "the cells the gate keeps.")
