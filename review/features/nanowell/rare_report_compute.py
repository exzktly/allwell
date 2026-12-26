"""Rare-responder analysis, the whole of it: run the three tests per treatment, correct, interpret, and report.

:func:`analyse` takes a per-nanowell table (``rare_data_compute.REQUIRED``) or an already prepared one and returns a
:class:`RareResult` holding everything the analysis decided and every number it computed:

* **Units.** One per treatment, its wells against every control well (``by_plate=False``, a plate term in the
  beta-binomial regression and permutations kept within each plate), or one per (plate, treatment) against that
  plate's controls (``by_plate=True``).
* **Guardrail.** A unit with fewer than ``min_wells_per_condition`` (2) wells on either side gets **no group-level
  inference** — no regression, no Fisher test, no permutation p — and says the group cannot be tested. With two or
  more control wells each treatment well's own empirical p is still reported; with fewer there is no control null,
  and none is.
* **Per unit**: Test A (``rare_exceedance_compute``) at the primary percentile and at each sensitivity percentile,
  all of them shown, none chosen after the fact; Test B (``rare_hc_compute``) and Test C (``rare_ad_compute``),
  each with a per-well empirical p against the control wells' leave-one-out values and a whole-well permutation p.
* **Strata** (``RareParams.families``, from ``rare_strata_compute``): when the groups are stratified by a sample
  variable (a donor, a patient, a batch), each treatment is tested against its own stratum's control, and each
  family's units are corrected among themselves.
* **Multiple testing**: Benjamini–Hochberg across every unit of one stratum (across every unit when the groups are not
  stratified), separately for each test's group p-values.
* **Interpretation** (:func:`interpret`): the exceedance test alone decides — "detected" when it is significant
  after correction and, in a small design (``rare_exceedance_compute.SMALL_SAMPLE_WELLS`` wells or fewer, where the
  regression's p is a large-sample approximation that comes out too small), its relabeling p corrected the same way
  is significant too (:func:`small_design_gate`), "cannot be decided" when it has no group p while nanowells are past the cutoff or when the
  cutoff sits on a tie that hides the treatment (``rare_design_compute``), "not detected" otherwise. HC and AD are
  supporting evidence and never change the verdict.
* **Responders** (:func:`responders`): every treatment nanowell past the control cutoff, with its crop path, for
  review by eye; ``hc_candidate`` says whether it is also an HC candidate, which alone never flags a nanowell.
* **Parameter log**: every parameter, the strata, the exclusions by reason, the seed.

Qt-free and matplotlib-free.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from review.features.nanowell import rare_ad_compute as ad
from review.features.nanowell import rare_design_compute as design
from review.features.nanowell import rare_exceedance_compute as ex
from review.features.nanowell import rare_hc_compute as hc
from review.features.nanowell.rare_data_compute import ALL, Prepared, RareParams, exclusion_counts, prepare
from review.features.nanowell.rare_null_compute import (
    Permutation, Well, empirical_p, permutation_test, pool, wells_from,
)
from review.features.nanowell.rare_validate_compute import validate as run_validation
from review.features.nanowell.statistics_compute import bh_adjust

#: The verdict. **The exceedance test (Test A) alone decides it** — the question asked, in counts a reader can check;
#: Higher Criticism (B) and the upper-tail shape test (C) are reported beside it as supporting evidence and never
#: change it (``rare_export_compute.supporting_line``), so two tests are never given two chances at one verdict.
DETECTED = "rare responders detected"
NOT_DETECTED = "rare responders not detected"
INSUFFICIENT = "too few wells to test the group"
#: The deciding test could not give a group p (too few wells for its regression) while nanowells were past the
#: cutoff: the design cannot decide, which is not the same as having found nothing.
UNDECIDED = "cannot be decided with these wells"


@dataclass
class Unit:
    """One treatment (on one plate, or on all) against its control wells, with every result computed for it."""

    plate: str
    treatment: str
    controls: list
    treated: list
    group_allowed: bool
    bb_allowed: bool
    refusal: str = ""
    exceedance: dict = field(default_factory=dict)       # percentile -> ExceedanceResult
    hc: dict = field(default_factory=dict)               # well key -> HC (controls leave-one-out)
    hc_p: dict = field(default_factory=dict)             # treatment well key -> empirical p
    hc_perm: Permutation | None = None
    a2: dict = field(default_factory=dict)               # well key -> (A²_R, {stratum: value})
    a2_p: dict = field(default_factory=dict)
    a2_perm: Permutation | None = None
    scholz: tuple = (math.nan, math.nan, "")
    resolution: str = ""
    q: dict = field(default_factory=dict)                # "exceedance" / "hc" / "ad" -> BH q
    interpretation: str = ""
    thresholds: dict = field(default_factory=dict)       # stratum -> primary threshold (from all control wells)
    #: The stratum this unit belongs to (``Donor 1``) when the groups are stratified, ``""`` when they are not;
    #: its control group's name; and how many units its Benjamini–Hochberg family holds (:func:`_bh_by_family`).
    family: str = ""
    control_name: str = ""
    family_n: int = 0
    #: How many units of this unit's family have a relabeling p — the m its relabeling q is corrected over — and, in a
    #: small design whose regression called it significant, why the relabeling test did not confirm it
    #: (:data:`GATE_FLOOR`, :data:`GATE_NOT_CONFIRMED`, :data:`GATE_NO_RELABELING`; ``""`` otherwise).
    relabel_m: int = 0
    gate: str = ""
    #: +1, or -1 when the analysed values are negated to read the bottom tail (``Prepared.sign``): a figure or sentence
    #: shows ``sign * value`` and ``sign * threshold``.
    sign: int = 1
    #: What the design cannot see, said beside the verdict (``rare_design_compute``): the cutoff on a tie, and
    #: control and treatment seeded with different numbers of cells. ``""`` when it does not apply.
    tie_note: str = ""
    loading_note: str = ""

    @property
    def label(self) -> str:
        return self.treatment if self.plate == "all" else f"{self.treatment} @ {self.plate}"

    @property
    def primary(self) -> ex.ExceedanceResult:
        return self.exceedance[min(self.exceedance, key=lambda q: abs(q - self._primary_q))]

    _primary_q: float = 99.0


@dataclass
class RareResult:
    prepared: Prepared
    units: list
    table: pd.DataFrame          # one row per unit
    sensitivity: pd.DataFrame    # one row per unit and percentile
    per_well: pd.DataFrame       # one row per well and unit
    responders: pd.DataFrame     # flagged nanowells, with crop paths
    log: dict
    warnings: list = field(default_factory=list)
    validation: object = None    # rare_validate_compute.Validation, when run
    page_notes: list = field(default_factory=list)   # what the Nanowells page adds under the report (its Details)


def _reasons_text(exclusions: pd.DataFrame) -> str:
    """The exclusions by reason as a clause: ``"no value of the metric at the Timepoint: 180, fused: 3"``."""
    return ", ".join(f"{reason}: {n:,}" for reason, n in exclusion_counts(exclusions).items())


def _units(wells: dict[str, Well], params: RareParams, exclusions: pd.DataFrame | None = None,
           lost: list | None = None) -> list[tuple]:
    """``(plate, treatment, control wells, treated wells, family, control)`` per unit: every condition against
    ``params.control``, or — with ``params.families`` — each family's treatments against that family's control. A
    family that cannot be tested (its control lost every nanowell, or no treatment of it kept one) is said in *lost*
    and the others are still tested; with no family left, or no families and a control that cannot be tested, this
    raises (:func:`_units_against`)."""
    if not params.families:
        return [(*spec, "", params.control) for spec in _units_against(wells, params.control, None, params, exclusions)]
    out = []
    for label, control, treatments in params.families:
        try:
            specs = _units_against(wells, control, set(treatments), params, exclusions)
        except ValueError as exc:
            if lost is None:
                raise
            lost.append(f"{label}: not tested — {exc}")
            continue
        out += [(*spec, label, control) for spec in specs]
    if not out:
        raise ValueError("no stratum has a group left to test: " + "; ".join(lost or []))
    return out


def _units_against(wells: dict[str, Well], control: str, only: set | None, params: RareParams,
                   exclusions: pd.DataFrame | None = None) -> list[tuple[str, str, list, list]]:
    """``(plate, treatment, control wells, treated wells)`` per unit, every condition (or each of *only*) against
    *control*. A control with no kept nanowell raises, saying why: never labelled in the table at all, or labelled
    but every nanowell of it excluded — then naming the exclusions by reason (*exclusions*, ``Prepared.exclusions``),
    since "no such condition" would blame the label for what QC, a missing value or the moving average did."""
    conditions = params.in_order({w.condition for w in wells.values()})
    if control not in conditions:
        excluded = exclusions if exclusions is not None else pd.DataFrame(columns=["condition", "reason"])
        if not wells and len(excluded):
            raise ValueError(f"every one of the {len(excluded):,} nanowells was excluded before testing, so nothing "
                             f"is left to test ({_reasons_text(excluded)})")
        mine = excluded[excluded["condition"].astype(str) == str(control)]
        if len(mine):
            raise ValueError(f"every one of the {len(mine):,} nanowells of the control {control!r} was "
                             f"excluded before testing ({_reasons_text(mine)})")
        raise ValueError(f"no well is labelled with the control condition {control!r}; conditions found: "
                         + (", ".join(conditions) or "none"))
    treatments = [c for c in conditions if c != control and (only is None or c in only)]
    out = []
    plates = sorted({w.plate for w in wells.values()}) if params.by_plate else ["all"]
    for plate in plates:
        here = [w for w in wells.values() if plate == "all" or w.plate == plate]
        controls = [w for w in here if w.condition == control]
        for t in treatments:
            treated = [w for w in here if w.condition == t]
            if treated:
                out.append((plate, t, controls, treated))
    if not out:
        # Every treatment group lost every nanowell while the control kept some: there is nothing to test, and a
        # figure with no group on it says nothing of why — name each group and what excluded it.
        mine = exclusions
        if only is not None and exclusions is not None and len(exclusions):
            mine = exclusions[exclusions["condition"].astype(str).isin({str(c) for c in only})]
        lost = treatments_lost(mine, control, set(treatments), params)
        raise ValueError("no treatment group has a nanowell left to test: " + "; ".join(lost) if lost else
                         "no treatment group is drawn beside the control")
    return out


def treatments_lost(exclusions: pd.DataFrame | None, control: str, tested, params: RareParams) -> list[str]:
    """``"<group>: every one of its N nanowells was excluded (<reasons>)"`` for each condition other than *control*
    that holds excluded nanowells and is not among *tested* — a treatment group the exclusions emptied."""
    if exclusions is None or not len(exclusions):
        return []
    out = []
    by_condition = dict(tuple(exclusions.groupby(exclusions["condition"].astype(str))))
    for condition in params.in_order(by_condition):
        rows = by_condition[condition]
        if condition == str(control) or condition in {str(t) for t in tested}:
            continue
        out.append(f"{condition}: every one of its {len(rows):,} nanowells was excluded before testing "
                   f"({_reasons_text(rows)})")
    return out


def design_allows(n_control: int, n_treated: int, params: RareParams) -> tuple[bool, bool]:
    """Whether this many wells allow a group-level test at all, and the regression that decides the verdict."""
    group = n_control >= params.min_wells_per_condition and n_treated >= params.min_wells_per_condition
    return group, group and n_control >= params.min_controls_bb and n_treated >= params.min_treated_bb


def _run_unit(plate, treatment, controls, treated, params: RareParams, family: str = "", control: str = "") -> Unit:
    n_c, n_t = len(controls), len(treated)
    group, bb = design_allows(n_c, n_t, params)
    unit = Unit(plate, treatment, controls, treated, group, bb, family=family, control_name=control)
    unit._primary_q = params.percentile
    if not group:
        unit.refusal = (f"{n_c} control and {n_t} treatment well(s); group-level inference needs at least "
                        f"{params.min_wells_per_condition} of each")
    full = pool(controls)
    unit.thresholds = ex.threshold_of(full, params.percentile, params.fixed_threshold)
    unit.tie_note = design.cutoff_on_tie(full, pool(treated), unit.thresholds, params.percentile,
                                         params.fixed_threshold)
    percentiles = [params.percentile] if params.fixed_threshold is not None else params.sensitivity_percentiles()
    for q in percentiles:
        unit.exceedance[q] = ex.exceedance_test(controls, treated, q, params.fixed_threshold,
                                                bb_allowed=bb, group_allowed=group)
    if bb and unit.primary.method == ex.BB_LABEL and math.isfinite(unit.primary.p):
        unit.primary.perm = _permute(unit, ex.rate_statistic(params.percentile, params.fixed_threshold), params)
    _run_hc(unit, controls, treated, full, params)
    _run_ad(unit, controls, treated, full, params)
    return unit


def _permute(unit: Unit, statistic, params: RareParams) -> Permutation | None:
    if not unit.group_allowed:
        return None
    units = unit.controls + unit.treated
    return permutation_test(units, {w.key for w in unit.treated}, statistic, params.max_permutations, params.seed)


def _run_hc(unit: Unit, controls, treated, full, params: RareParams) -> None:
    for w in controls:
        unit.hc[w.key] = hc.higher_criticism(w, pool([o for o in controls if o.key != w.key]), params.alpha0)
    null = [unit.hc[w.key].value for w in controls]
    for w in treated:
        unit.hc[w.key] = hc.higher_criticism(w, full, params.alpha0)
        unit.hc_p[w.key] = empirical_p(unit.hc[w.key].value, null)
    unit.hc_perm = _permute(unit, hc.statistic(params.alpha0), params)
    n = max((w.n for w in treated), default=0)
    unit.resolution = hc.resolution_warning(len(controls), full, n)


def _run_ad(unit: Unit, controls, treated, full, params: RareParams) -> None:
    for w in controls:
        unit.a2[w.key] = ad.a2r(w, pool([o for o in controls if o.key != w.key]))
    null = [unit.a2[w.key][0] for w in controls]
    for w in treated:
        unit.a2[w.key] = ad.a2r(w, full)
        unit.a2_p[w.key] = empirical_p(unit.a2[w.key][0], null)
    unit.a2_perm = _permute(unit, ad.statistic, params)
    t_vals = np.concatenate([np.concatenate(list(w.values.values())) for w in treated]) if treated else np.array([])
    c_vals = np.concatenate(list(full.values())) if full else np.array([])
    unit.scholz = ad.scholz_stephens(t_vals, c_vals)


def _p(perm: Permutation | None) -> float:
    return perm.p if perm is not None else math.nan


def _bh(units: list[Unit], key: str, ps: list[float]) -> None:
    raw = [p if np.isfinite(p) else None for p in ps]
    adjusted, _corrected = bh_adjust(raw)
    for unit, q in zip(units, adjusted):
        unit.q[key] = q if q is not None else math.nan


def _bh_by_family(units: list[Unit]) -> None:
    """Benjamini–Hochberg for each test within each stratum's units (:attr:`Unit.family`; one family of every unit
    when the groups are not stratified), and each unit told how many units its family holds."""
    families: dict = {}
    for unit in units:
        families.setdefault(unit.family, []).append(unit)
    for members in families.values():
        for unit in members:
            unit.family_n = len(members)
        _bh(members, "exceedance", [u.primary.p for u in members])
        _bh(members, "hc", [_p(u.hc_perm) for u in members])
        _bh(members, "ad", [_p(u.a2_perm) for u in members])
        relabel = [_relabel_p(u) for u in members]
        _bh(members, "relabel", relabel)
        for unit in members:
            unit.relabel_m = int(np.isfinite(relabel).sum())


def _relabel_p(unit: Unit) -> float:
    """The exceedance test's whole-well relabeling p (``ExceedanceResult.perm``), NaN when it has none."""
    perm = unit.primary.perm if unit.exceedance else None
    return perm.p if perm is not None and math.isfinite(perm.p) else math.nan


#: Why a small design's verdict is not "detected" although its regression is significant (:attr:`Unit.gate`).
GATE_FLOOR = "floor"                    # the relabeling test cannot reach the level with this many wells and groups
GATE_NOT_CONFIRMED = "not_confirmed"    # it could have, and did not
GATE_NO_RELABELING = "no_relabeling"    # it could not be computed


def small_design(unit: Unit) -> bool:
    """Whether *unit* compares :data:`rare_exceedance_compute.SMALL_SAMPLE_WELLS` wells or fewer by regression — the
    designs whose regression p is too small (7-8 % below 0.05 on null plates of 4 + 4 to 8 + 8 wells)."""
    return (bool(unit.exceedance) and unit.primary.method == ex.BB_LABEL
            and len(unit.controls) + len(unit.treated) <= ex.SMALL_SAMPLE_WELLS)


def at_relabel_floor(unit: Unit) -> bool:
    """Whether *unit*'s relabeling p is already the lowest its wells allow (``1 / labelings``): every relabeling puts
    its treatment wells highest, so no stronger effect on these wells could lower it."""
    perm = unit.primary.perm if unit.exceedance else None
    return (perm is not None and math.isfinite(perm.p) and math.isfinite(perm.min_p)
            and perm.p <= perm.min_p * (1 + 1e-9))


def small_design_gate(unit: Unit, fdr: float) -> str:
    """``""`` when a significant regression stands as "detected"; else why the relabeling test stops it: a small
    design must also have its whole-well relabeling q below *fdr* — exact whatever the regression gets wrong. A unit
    whose relabeling p is already at its floor (:func:`at_relabel_floor`) and still corrects to *fdr* or above is
    :data:`GATE_FLOOR`: the wells cannot say more, which the verdict calls undecided. Benjamini–Hochberg divides by
    rank, so several groups at the floor can pass where a lone one cannot (3 of 4 at 1/70: q = 0.019)."""
    if not small_design(unit):
        return ""
    if not np.isfinite(_relabel_p(unit)):
        return GATE_NO_RELABELING
    if significant(unit, "relabel", fdr):
        return ""
    return GATE_FLOOR if at_relabel_floor(unit) else GATE_NOT_CONFIRMED


def significant(unit: Unit, test: str, fdr: float) -> bool:
    """Whether *test* (``"exceedance"``, ``"hc"`` or ``"ad"``) is significant for *unit*: its q below *fdr*."""
    q = unit.q.get(test, math.nan)
    return bool(np.isfinite(q) and q < fdr)


def interpret(unit: Unit, fdr: float) -> str:
    """The verdict, decided by the exceedance test alone (:data:`DETECTED`) — in a small design by its regression and
    its whole-well relabeling together (:func:`small_design_gate`, recorded on :attr:`Unit.gate`): a relabeling that
    cannot reach *fdr* with these wells leaves the verdict :data:`UNDECIDED`, and one that could and did not leaves it
    :data:`NOT_DETECTED`. What the supporting tests' design cannot show is said beside the verdict
    (``rare_export_compute.caveats``), not folded into it."""
    unit.gate = ""
    if not unit.group_allowed:
        return INSUFFICIENT
    if significant(unit, "exceedance", fdr):
        unit.gate = small_design_gate(unit, fdr)
        if not unit.gate:
            return DETECTED
        return NOT_DETECTED if unit.gate == GATE_NOT_CONFIRMED else UNDECIDED
    past = sum(c.k for c in unit.primary.counts) if unit.exceedance else 0
    if past and not np.isfinite(unit.primary.p):
        return UNDECIDED                    # nanowells past the cutoff, and no group p to weigh them: not a "no"
    if not past and unit.tie_note:
        return UNDECIDED                    # a cutoff on a tie: nothing could be counted, which is not a "no"
    return NOT_DETECTED


def _finite_mean(values) -> float:
    """The mean of the finite *values*; NaN — not computed — when there are none (no "mean of empty slice")."""
    finite = [float(v) for v in values if np.isfinite(v)]
    return float(np.mean(finite)) if finite else math.nan


def _row(unit: Unit) -> dict:
    a = unit.primary
    mean_hc = _finite_mean([unit.hc[w.key].value for w in unit.treated])
    mean_a2 = _finite_mean([unit.a2[w.key][0] for w in unit.treated])
    return {
        "treatment": unit.treatment, "plate": unit.plate, "stratum": unit.family, "control": unit.control_name,
        "n_treatment_wells": len(unit.treated),
        "n_control_wells": len(unit.controls), "group_inference": unit.group_allowed, "refusal": unit.refusal,
        "exceedance_method": a.method, "percentile": a.percentile, "exceedance_or": a.odds_ratio,
        "exceedance_or_ci_low": a.ci[0], "exceedance_or_ci_high": a.ci[1], "rho": a.rho, "exceedance_p": a.p,
        "exceedance_z": a.z, "exceedance_lrt": a.lrt, "rho_null": a.rho_null, "rho_at_zero": a.rho_zero,
        "exceedance_perm_p": _p(a.perm), "exceedance_perm_min_p": a.perm.min_p if a.perm else math.nan,
        "exceedance_perm_exhaustive": a.perm.exhaustive if a.perm else False,
        "exceedance_perm_q": unit.q.get("relabel", math.nan), "small_design_gate": unit.gate,
        "exceedance_q": unit.q.get("exceedance", math.nan), "exceedance_min_p_per_well": a.min_p,
        "fisher_p_anticonservative": a.fisher_p, "fisher_or": a.fisher_or,
        "hc_mean": mean_hc, "hc_p": _p(unit.hc_perm), "hc_q": unit.q.get("hc", math.nan),
        "hc_permutations": unit.hc_perm.n_labelings if unit.hc_perm else 0,
        "hc_exhaustive": unit.hc_perm.exhaustive if unit.hc_perm else False,
        "hc_min_p": unit.hc_perm.min_p if unit.hc_perm else math.nan,
        "a2r_mean": mean_a2, "a2r_p": _p(unit.a2_perm), "a2r_q": unit.q.get("ad", math.nan),
        "a2r_permutations": unit.a2_perm.n_labelings if unit.a2_perm else 0,
        "a2r_min_p": unit.a2_perm.min_p if unit.a2_perm else math.nan,
        "scholz_stephens_stat_uncalibrated": unit.scholz[0], "scholz_stephens_p_uncalibrated": unit.scholz[1],
        "n_control_wells_in_null": len(unit.controls), "interpretation": unit.interpretation,
        "notes": "; ".join(a.notes + ([unit.resolution] if unit.resolution else [])),
    }


def _sensitivity(units: list[Unit]) -> pd.DataFrame:
    rows = []
    for unit in units:
        for q, a in sorted(unit.exceedance.items()):
            rows.append({"treatment": unit.treatment, "plate": unit.plate, "percentile": q, "method": a.method,
                         "odds_ratio": a.odds_ratio, "ci_low": a.ci[0], "ci_high": a.ci[1], "rho": a.rho, "p": a.p,
                         "fisher_p_anticonservative": a.fisher_p,
                         "k_treatment": sum(c.k for c in a.counts if c.treated),
                         "n_treatment": sum(c.n for c in a.counts if c.treated),
                         "k_control": sum(c.k for c in a.counts if not c.treated),
                         "n_control": sum(c.n for c in a.counts if not c.treated)})
    return pd.DataFrame(rows)


def _per_well(units: list[Unit]) -> pd.DataFrame:
    rows = []
    for unit in units:
        counts = {c.key: c for c in unit.primary.counts}
        for w in unit.controls + unit.treated:
            treated = w in unit.treated
            h = unit.hc[w.key]
            c = counts[w.key]
            rows.append({"unit": unit.label, "well_key": w.key, "plate_id": w.plate, "condition": w.condition,
                         "role": "treatment" if treated else "control (leave-one-out)", "n": w.n,
                         "k_exceed": c.k, "exceed_rate": c.rate,
                         "exceed_empirical_p": c.empirical_p if treated else math.nan,
                         "hc": h.value, "hc_i_star": h.i_star, "hc_p_threshold": h.p_star,
                         "hc_candidates": len(h.candidates), "hc_empirical_p": unit.hc_p.get(w.key, math.nan),
                         "a2r": unit.a2[w.key][0], "a2r_empirical_p": unit.a2_p.get(w.key, math.nan),
                         **{f"a2r_stratum_{s}": v for s, v in unit.a2[w.key][1].items()}})
    return pd.DataFrame(rows)


def responders(units: list[Unit], prepared: Prepared) -> pd.DataFrame:
    """Every treatment-well nanowell flagged for review: **above the control cutoff** (the primary threshold of its
    stratum), the deciding test's own criterion. ``hc_candidate`` says whether it is also at or below its well's
    Higher Criticism threshold. HC's candidates alone are not flagged: HC always has a peak, so on a plate with no
    responders every well still has candidates (15 on the synthetic null plate), and flagging them read as a
    finding beside a verdict of none."""
    kept = prepared.kept.set_index(["well_key", "nanowell_id"])
    rows = []
    for unit in units:
        thr = unit.thresholds
        for w in unit.treated:
            hc_ids = {nid: p for nid, _s, p in unit.hc[w.key].candidates}
            for s, values in w.values.items():
                for nid, v in zip(w.ids[s], values):
                    above = s in thr and v > thr[s]
                    if not above:
                        continue
                    src = kept.loc[(w.key, nid)]
                    rows.append({"unit": unit.label, "well_key": w.key, "plate_id": w.plate,
                                 "well_id": src["well_id"], "condition": w.condition, "nanowell_id": nid,
                                 # value and threshold as the user reads them: un-negated under "lower"
                                 "stratum": s, "n0": src["n0"], "nt": src["nt"], "fc": src["fc"],
                                 "value": unit.sign * v, "threshold": unit.sign * thr.get(s, math.nan),
                                 "above_threshold": above,
                                 "hc_candidate": nid in hc_ids, "hc_p": hc_ids.get(nid, math.nan),
                                 "crop_path": src["crop_path"]})
    return pd.DataFrame(rows)


def parameter_log(prepared: Prepared, units: list[Unit]) -> dict:
    return {"parameters": prepared.params.as_log(), "strata_present": prepared.strata,
            "value": prepared.value_label, "nanowells_kept": int(len(prepared.kept)),
            "nanowells_excluded": int(len(prepared.exclusions)),
            "exclusions_by_reason": exclusion_counts(prepared.exclusions),
            "units": [{"treatment": u.treatment, "plate": u.plate, "control_wells": [w.key for w in u.controls],
                       "treatment_wells": [w.key for w in u.treated],
                       "thresholds": {s: float(u.sign * v) for s, v in u.thresholds.items()}} for u in units],
            "notes": list(prepared.notes)}


def analyse(data, params: RareParams | None = None, *, validate: bool = False,
            value_label: str = "") -> RareResult:
    """Run the rare-responder analysis on a per-nanowell table (or a ``Prepared`` one); see the module docstring."""
    prepared = data if isinstance(data, Prepared) else prepare(data, params, value_label=value_label)
    params = prepared.params
    wells = wells_from(prepared.kept)
    lost: list = []
    units = [_run_unit(*spec[:4], params, family=spec[4], control=spec[5])
             for spec in _units(wells, params, prepared.exclusions, lost)]
    unstratified = list(prepared.strata) == [ALL]
    for u in units:
        u.sign = prepared.sign
        if unstratified:
            u.loading_note = design.loading_differs(prepared.kept, [w.key for w in u.controls],
                                                    [w.key for w in u.treated])
    _bh_by_family(units)
    for u in units:
        u.interpretation = interpret(u, params.fdr)
    warnings = [f"{u.label}: {u.refusal}" for u in units if u.refusal]
    # A treatment group the exclusions emptied is not tested; said, so it is never silently missing from the figure.
    warnings += lost                                     # a stratum that could not be tested at all
    # Every family's control, and the groups of a family *lost* already names, are not said again.
    said = {params.control} | {name for f in params.families for name in (f[1], *f[2])
                               if not any(u.family == f[0] for u in units)} | {f[1] for f in params.families}
    warnings += treatments_lost(prepared.exclusions, params.control, {u.treatment for u in units} | said, params)
    warnings += [f"{u.label}: {u.resolution}" for u in units if u.resolution]
    result = RareResult(prepared, units, pd.DataFrame([_row(u) for u in units]), _sensitivity(units),
                        _per_well(units), responders(units, prepared), parameter_log(prepared, units), warnings)
    if validate:
        result.validation = run_validation(prepared)
        result.log["validation"] = result.validation.log
    return result
