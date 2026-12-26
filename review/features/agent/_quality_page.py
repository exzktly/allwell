"""The quality filters of the Cell Gating page as settings: which measured cells are good enough to count.

The debris gate, the flagged fields, the focus cut and the image border are the page's own control specs
(``qc.controls``). The rest of the panel is built by hand there and has no spec, so it is described as specs here: the
nanowell focus rule, the two size classes, and the class the analysis is restricted to. All of them are fields of one
``QCParams``, which :class:`QualityStore` writes with the page's own rules for units and for what is no bound; nothing is
drawn, saved or re-applied to the cells by it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from agent.protocol import Refused
from agent.settings import Settings, Source
from review.core.lazy import lazy, lazy_names
from review.core.population_band import ALL_CELLS
from review.data.border_gate import border_status
from review.data.field_quality_cache import exclusion_can_apply, field_quality_status
from review.data.focus_gate import focus_gate_can_apply, focus_status
from review.domain.nanowell_rim_focus import MAX_FRACTION, MIN_FRACTION
from review.domain.qc_params import (
    CIRCULARITY_COL, REGION_AREA_COL, SOLIDITY_COL, QCParams, _pos, dataset_size_unit, is_nanowell_run, size_unit_clause,
)
from review.domain.size_classes import N_CLASSES, SizeClassRule
from ui.controls import spec as k
from ui.controls.spec import ControlSpec, Option

_gate_specs, _GateStore, _fmt = lazy_names("review.features.qc.controls", "specs", "QcGateStore", "fmt")
_params_of = lazy("review.features.qc.controller", "get_qc_params")

PAGE = "Quality filters"
#: The column a bound is judged in, and what the page calls it.
_COLUMNS = {"qc_min_solidity": SOLIDITY_COL, "qc_max_region_area": REGION_AREA_COL, "qc_min_circularity": CIRCULARITY_COL,
            "qc_max_circularity": CIRCULARITY_COL}
_NO_NANOWELLS = "This dataset is not a nanowell run, so it has no nanowell rim to judge."
_NO_CLASSES = "No size class can be chosen: {}"
_PARTS = {"label": "label", "min": "minimum area", "max": "maximum area"}


class QualityStore:
    """The filters as paths over the parameters in force: ``qc.<field>`` for the page's specs, and those of :func:`_specs`."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self._gate = _GateStore(ctx)

    @property
    def params(self) -> QCParams:
        return _params_of(self.ctx)

    @property
    def can_apply(self) -> dict[str, bool]:
        """What the panel measures before it greys a tick that would leave nothing out."""
        return {"fq": exclusion_can_apply(self.ctx), "foc": focus_gate_can_apply(self.ctx)}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._gate, name)

    # The page's reasons read what the store can apply, so they are asked of this one.
    def arm_tip(self, which: str, name: str, ok: str, nothing: str) -> str:
        return type(self._gate).arm_tip(self, which, name, ok, nothing)

    def arm_reason(self, which: str, name: str, nothing: str) -> str | None:
        if (why := type(self._gate).arm_reason(self, which, name, nothing)) is None:
            return None
        # The panel's own reason points at the line it has underneath, which an agent does not see.
        line, _register = (field_quality_status if which == "fq" else focus_status)(self.ctx)
        return line or why

    def read(self, path: str) -> Any:
        what, _, name = path.partition(".")
        params = self.params
        if what == "qc":
            return self._gate.read(path)
        if what == "class":
            at, part = name.split(".")
            held = params.size_classes.classes[int(at)]
            return held.label if part == "label" else _fmt(getattr(held, f"{part}_area"))
        if path == "nanowell.on":
            return params.exclude_soft_nanowells
        if path == "nanowell.percent":
            return params.nanowell_focus_fraction * 100
        if path == "population":
            return ALL_CELLS if params.population_rule() is None else params.size_classes.labels[params.population]
        raise KeyError(path)

    def write(self, path: str, value: Any) -> None:
        what, _, name = path.partition(".")
        params, touched = self.params, ()
        if what == "qc":
            new = replace(params, **{name: value if isinstance(value, bool) else _pos(value)})
            touched = (name,)
        elif what == "class":
            at, part = name.split(".")
            rows = list(params.size_classes.classes)
            rows[int(at)] = replace(rows[int(at)], **({"label": value} if part == "label" else {f"{part}_area": _pos(value)}))
            new = replace(params, size_classes=SizeClassRule(tuple(rows), unit=params.size_classes.unit))
            touched = (f"size_{part}_{at}",)
        elif path == "nanowell.on":
            new = replace(params, exclude_soft_nanowells=value)
        elif path == "nanowell.percent":
            new = replace(params, nanowell_focus_fraction=value / 100)
        elif path == "population":
            new = replace(params, population=None if value == ALL_CELLS else params.size_classes.labels.index(value))
        else:
            raise KeyError(path)
        self.ctx.state.qc.params = new.with_size_unit(params, dataset_size_unit(self.ctx), touched)

    def not_nanowells(self) -> str | None:
        return None if is_nanowell_run(self.ctx.state.dataset.pipeline_info) else _NO_NANOWELLS

    def why_no_percent(self) -> str | None:
        return self.not_nanowells() or (None if self.params.exclude_soft_nanowells else
                                        "It is used only while out-of-focus nanowells are left out.")

    def populations(self) -> list[Option]:
        rule = self.params.size_classes
        return [Option(ALL_CELLS, ALL_CELLS), *(Option(n, n) for n in (rule.labels if rule.active() else ()))]

    def why_no_class(self) -> str | None:
        rule = self.params.size_classes
        return None if rule.active() else _NO_CLASSES.format(rule.problem())


def _specs() -> tuple[ControlSpec, ...]:
    """The panel's hand-built controls, under the names its rows have."""
    nanowells, sizes = k.card("Nanowell focus"), k.card("Size classes")
    return (
        ControlSpec(id="nanowell_focus", kind=k.CHECKBOX, label="Exclude out-of-focus nanowells", place=nanowells,
                    bind="nanowell.on", disabled=lambda s: s.not_nanowells(),
                    tooltip="Leave out the cells of a nanowell at the timepoints where its rim is out of focus."),
        ControlSpec(id="nanowell_focus_percent", kind=k.NUMBER, label="Percent of the well's sharp rims", place=nanowells,
                    bind="nanowell.percent", minimum=MIN_FRACTION * 100, maximum=MAX_FRACTION * 100,
                    disabled=lambda s: s.why_no_percent(),
                    tooltip="A rim is out of focus below this percentage of the well's sharp rims at that timepoint."),
        *(ControlSpec(id=f"size_class_{at + 1}_{part}", kind=k.TEXT, label=f"Size class {at + 1}, {words}", place=sizes,
                      bind=f"class.{at}.{part}", tooltip=lambda s, p=part: "The name the class is given." if p == "label" else
                      f"In {dataset_size_unit(s.ctx)}. Both ends count, and an empty one is open.")
          for at in range(N_CLASSES) for part, words in _PARTS.items()),
        ControlSpec(id="population", kind=k.CHOICE, label="Population", place=sizes, bind="population",
                    options=lambda s: s.populations(), disabled=lambda s: s.why_no_class(),
                    tooltip="Count the cells of one size class alone, in everything All-Well shows of this dataset."),
    )


def settings(ctx) -> Settings:
    """The page as an agent sees it."""
    store = QualityStore(ctx)
    return Settings(PAGE, lambda: [Source(lambda: (*_gate_specs(), *_specs()), store)], where="on this dataset")


def defaults(ctx) -> dict[str, Any]:
    """What each filter is on a dataset nobody has set them on: what its own run recorded, else the app's."""
    kept = ctx.state.qc.params
    try:
        ctx.state.qc.params = QCParams.from_pipeline_info(ctx.state.dataset.pipeline_info)
        return settings(ctx).values()
    finally:
        ctx.state.qc.params = kept


def put(ctx, given: Mapping[str, Any], *, to_keep: bool) -> list[dict]:
    """Write *given* into the parameters in force, or :class:`Refused`: every filter whose value it moved, as ``{"rule",
    "label", "value", "saved"}``. *to_keep* is a change of the dataset; without it a filter that changes nothing in one
    request is refused too."""
    page = settings(ctx)
    before = page.values()
    # Everywhere else in the rules null is none; a text box is empty for that.
    kinds = {name: s.spec.kind for name, s in page.offered().items()}
    given = {name: _bound_or_none(name, value) if kinds.get(name) == k.TEXT and not name.endswith("_label") else value
             for name, value in given.items()}
    page.apply(given)
    _need_an_effect(ctx, given, to_keep)
    offered = page.offered()
    return [{"rule": name, "label": offered[name].label(), "value": value, "saved": before[name]}
            for name, value in page.values().items() if value != before[name] or name in given]


def _bound_or_none(name: str, value: Any) -> Any:
    """A bound as its text box takes it: 0 and null are no bound, as on the panel, which reads anything else it cannot use as none
    too."""
    if value is None or value == "" or (value == 0 and not isinstance(value, bool)):
        return ""
    if isinstance(value, bool) or (number := _pos(value)) is None or not math.isfinite(number):
        raise Refused(f"{name} takes a number above 0, or null for no bound, not {value!r}.")
    return value


def _need_an_effect(ctx, given: Mapping[str, Any], to_keep: bool) -> None:
    """Refuse what the panel takes and says underneath that nothing comes of."""
    params = _params_of(ctx)
    columns = {c for s in ctx.state.dataset.summaries.values() for c in s.columns}
    if given.get("qc_border_cells"):
        why, nothing = border_status(ctx)
        if nothing:
            raise Refused(f"qc_border_cells would leave nothing out. {why}")
    for name, column in _COLUMNS.items():
        if given.get(name) and column not in columns:
            raise Refused(f"{name} would leave nothing out: this dataset's tables have no {column}.")
    if given.get("qc_focus_min") and not params.exclude_soft_cells:
        raise Refused("qc_focus_min is used only while out-of-focus cells are left out. Give qc_soft_cells as true too.")
    if given.get("qc_enabled") and not params.is_active:
        raise Refused("qc_enabled would leave nothing out: no bound is set. Give one of its bounds too.")
    unit = dataset_size_unit(ctx)
    if given.get("population", ALL_CELLS) != ALL_CELLS and params.population_rule(unit) is None:
        raise Refused(f"population would restrict nothing: {size_unit_clause(params.size_classes.unit_text)}. "
                      f"Give the size classes' bounds again in {unit}.")
    if any(name.startswith("size_class_") for name in given):
        rule = params.size_classes
        if not rule.is_blank() and rule.problem():
            raise Refused(f"The size classes cannot be used so. {rule.problem()}")
        if not to_keep and params.population_rule() is None:
            raise Refused("Size classes leave every cell in, so they change nothing here until population names one.")


def spoken(value: Any) -> str:
    """A filter's value in a sentence."""
    return {True: "on", False: "off", "": "not set"}.get(value, value) if not isinstance(value, float) else f"{value:g}"


