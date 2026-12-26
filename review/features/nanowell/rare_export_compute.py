"""Rare-responder analysis: its report as text and as files.

:func:`report_lines` is the result read aloud — per treatment, the three tests, their corrected p-values, the
interpretation, and every warning — and :func:`write` puts every table of a ``rare_report_compute.RareResult`` in a
folder, with the parameter log beside them, so a result can always be traced to the choices that made it:

==========================  =======================================================================
``rare_per_treatment.csv``  the per-treatment table: exceedance OR / CI / p, HC and A²_R with their
                            permutation p, BH q-values, control wells in the null, smallest p
``rare_sensitivity.csv``    Test A at every sensitivity percentile
``rare_per_well.csv``       every well's count, HC, A²_R and empirical p-values
``rare_responders.csv``     every flagged nanowell, with its crop path
``rare_wells.csv``          per-well QC summary: kept, excluded, loading distribution, median FC
``rare_exclusions.csv``     every excluded nanowell with its reason
``rare_validation_*.csv``   the self-check's false-positive shares and power by spike count
``rare_parameters.json``    every parameter, the strata, exclusions by reason, thresholds, the seed
==========================  =======================================================================

Qt-free and matplotlib-free.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

import numpy as np

from review.features.nanowell import rare_hc_compute as hc
from review.features.nanowell.rare_exceedance_compute import BB_LABEL, FISHER_LABEL, SMALL_SAMPLE_WELLS
from review.features.nanowell.rare_null_compute import pool
from review.features.nanowell.rare_report_compute import (
    GATE_FLOOR, GATE_NO_RELABELING, GATE_NOT_CONFIRMED, NOT_DETECTED, UNDECIDED, significant,
)
from review.features.nanowell.rare_ad_compute import SCHOLZ_LABEL
from review.features.nanowell.rare_reach_compute import reach
from util.json_write import write_json_atomic


def _num(value, spec: str = ".3g") -> str:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "—"
    if math.isnan(value):
        return "—"
    if math.isinf(value):
        return "∞" if value > 0 else "−∞"
    return format(value, spec)


def _or_text(r) -> str:
    if not math.isfinite(r["exceedance_or"]) and not math.isinf(r["exceedance_or"]):
        return "not estimable"
    if math.isinf(r["exceedance_or"]):
        return (f"unbounded — no control nanowell was past the cutoff (95% interval {_num(r['exceedance_or_ci_low'])} "
                "to ∞)")
    return (f"{_num(r['exceedance_or'])} (95% interval {_num(r['exceedance_or_ci_low'])} to "
            f"{_num(r['exceedance_or_ci_high'])})")


def _rho_text(r) -> str:
    """ρ as the report prints it: a ρ estimated at zero is said as that, never as a number such as ``1e-06``."""
    if r.get("rho_at_zero"):
        return "ρ ≈ 0 (the wells of each group agree as closely as counting alone allows)"
    return f"ρ {_num(r['rho'])}"


def _perm_text(p, q, n, exhaustive, floor, undefined: str) -> str:
    if not math.isfinite(p):
        return undefined
    at_floor = " — the lowest possible" if math.isfinite(floor) and p <= floor * (1 + 1e-9) else ""
    return (f"p {_num(p)}{at_floor}, q {_num(q)} ({n} relabelings of the wells, "
            f"{'every one' if exhaustive else 'a random sample'}; lowest possible p {_num(floor)})")


def _unit_lines(result, unit, r) -> list[str]:
    kt, nt, kc, nc = counts_of(unit)
    plates = "all plates" if r["plate"] == "all" else f"plate {r['plate']}"
    lines = [f"{r['treatment']} ({plates}): {r['n_treatment_wells']} {r['treatment']} vs {r['n_control_wells']} "
             f"control wells — {verdict(unit, result.prepared.params)}"]
    if not r["group_inference"]:
        lines.append(f"  not tested as a group: {r['refusal']}")
    if kt + kc == 0:
        lines.append(f"  {NAME_A}: not tested — no nanowell in any well was past the cutoff "
                     f"(the control's {r['percentile']:g}th percentile).")
    else:
        method = "beta-binomial regression" if r["exceedance_method"].startswith("beta-binomial") else r["exceedance_method"]
        lines.append(f"  {NAME_A} at the control's {r['percentile']:g}th percentile ({method}): {kt} of {nt} "
                     f"{r['treatment']} vs {kc} of {nc} control nanowells past the cutoff; odds of being past it "
                     f"{_or_text(r)}; spread between wells {_rho_text(r)}; z {_num(r['exceedance_z'])}, "
                     f"p {_num(r['exceedance_p'])}, q {_num(r['exceedance_q'])}")
        if math.isfinite(r["exceedance_perm_p"]):
            lines.append("    on wells alone (the mean share past the cutoff, against "
                         f"{'every relabeling' if r['exceedance_perm_exhaustive'] else 'a random sample of relabelings'}"
                         f" of the wells): p {_num(r['exceedance_perm_p'])}; lowest possible "
                         f"{_num(r['exceedance_perm_min_p'])}")
        others = [(q, a) for q, a in sorted(unit.exceedance.items()) if q != r["percentile"] and math.isfinite(a.p)]
        if others:
            lines.append("    at other cutoffs: " + "; ".join(
                f"the control's {q:g}th percentile, odds {_num(a.odds_ratio)}, p {_num(a.p)}" for q, a in others))
        lines.append(f"    for comparison, {FISHER_LABEL}: p {_num(r['fisher_p_anticonservative'])}")
    # A permutation that never ran (too few wells for a group test) is said as such, not as an undefined statistic.
    lines.append(f"  {NAME_B}: mean score {_num(r['hc_mean'])} over the {r['treatment']} wells; "
                 + _perm_text(r["hc_p"], r["hc_q"], r["hc_permutations"], r["hc_exhaustive"], r["hc_min_p"],
                              NOT_RUN if unit.hc_perm is None else "not computable") + scored_note(unit, "hc"))
    lines.append(f"  {NAME_C}: " + (f"mean {_num(r['a2r_mean'])}; " if math.isfinite(r["a2r_mean"]) else "")
                 + _perm_text(r["a2r_p"], r["a2r_q"], r["a2r_permutations"], r["hc_exhaustive"], r["a2r_min_p"],
                              NOT_RUN if unit.a2_perm is None else C_UNDEFINED) + scored_note(unit, "shape"))
    stat, sp, note = unit.scholz
    capped = note.startswith("p capped")
    p_text = (f"p ≥ {_num(sp)} (scipy caps it)" if capped and math.isfinite(sp) and sp >= 0.25 else
              f"p ≤ {_num(sp)} (scipy caps it)" if capped and math.isfinite(sp) else f"p {_num(sp)}")
    lines.append(f"    for comparison, {SCHOLZ_LABEL}: standardised statistic {_num(stat)}, {p_text}"
                 + (f" ({note})" if note and not capped else ""))
    floor = 1.0 / (len(unit.controls) + 1) if unit.controls else math.nan
    for c in (c for c in unit.primary.counts if c.treated):
        well = c.key.split(":", 1)[-1]
        at = " — the lowest possible" if math.isfinite(c.empirical_p) and c.empirical_p <= floor * (1 + 1e-9) else ""
        lines.append(f"  {well}: {c.k} of {c.n} nanowells past the cutoff ({_pct(c.k, c.n)}); against the "
                     f"{len(unit.controls)} control wells, p {_num(c.empirical_p)}{at}")
    if r["notes"]:
        lines.append(f"  notes: {r['notes']}")
    return lines


def correction_line(result) -> str:
    """What q is: each p corrected across the groups tested (Benjamini–Hochberg) — within each stratum when the groups
    are stratified (``RareParams.families``), each stratum's groups tested against that stratum's own control."""
    tail = f"separately for each test; only the {NAME_A.lower()} decides the verdict."
    families = list(dict.fromkeys(u.family for u in result.units if u.family))
    if not families:
        return f"q is each p corrected across the {len(result.units)} group(s) tested (Benjamini–Hochberg), {tail}"
    return (f"Each stratum is its own experiment: its groups are tested against its own control, and q is each p "
            f"corrected across the groups tested in the same stratum (Benjamini–Hochberg, {len(families)} "
            f"strat{'um' if len(families) == 1 else 'a'}: {', '.join(families)}), {tail}")


def report_lines(result) -> list[str]:
    """The full report, in plain words, as the page's Details shows it and ``rare_report.txt`` holds it: what each test
    asks, then per group its verdict, every test's statistic, p and q, the comparison tests, each well's count, and
    every warning; the self-check when it ran."""
    lines = [f"Rare-responder analysis of {result.prepared.value_label}: {result.log['nanowells_kept']} nanowells kept, "
             f"{result.log['nanowells_excluded']} left out.",
             *[f"{name} asks: {what}." for name, what in ASKS.items()],
             correction_line(result)]
    for unit, (_i, r) in zip(result.units, result.table.iterrows()):
        lines += _unit_lines(result, unit, r)
    lines += [f"WARNING: {w}" for w in result.warnings]
    if result.validation is not None:
        lines.append("Self-check, control vs control (share of p < 0.05 should be ≤ ~5%):")
        for _i, r in result.validation.false_positive.iterrows():
            lines.append(f"  {r['test']}: {_num(r['share_below_0.05'], '.0%')} of {r['splits']} splits")
        if len(result.validation.power):
            table = result.validation.power.pivot(index="k", columns="test", values="power")
            lines.append("Self-check, power by spiked responders per well (k): "
                         + "; ".join(f"k={k}: " + ", ".join(f"{t} {_num(v, '.0%')}" for t, v in row.items())
                                     for k, row in table.iterrows()))
        lines += [f"  {n}" for n in result.validation.notes]
    return lines


def write(result, folder) -> list[Path]:
    """Every table and the parameter log into *folder* (created); the paths written."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    said = [verdict(unit, result.prepared.params) for unit in result.units]
    tables = {"rare_per_treatment.csv": result.table.assign(verdict=said), "rare_sensitivity.csv": result.sensitivity,
              "rare_per_well.csv": result.per_well, "rare_responders.csv": result.responders,
              "rare_wells.csv": result.prepared.wells, "rare_exclusions.csv": result.prepared.exclusions}
    if result.validation is not None:
        tables["rare_validation_false_positive.csv"] = result.validation.false_positive
        tables["rare_validation_power.csv"] = result.validation.power
    written = []
    for name, frame in tables.items():
        path = folder / name
        frame.to_csv(path, index=False)
        written.append(path)
    log = folder / "rare_parameters.json"
    # Through ``default=str`` first: the log holds numpy scalars, which the JSON encoder does not take.
    write_json_atomic(log, json.loads(json.dumps(result.log, default=str)))
    report = folder / "rare_report.txt"
    report.write_text("\n".join(report_lines(result)) + "\n", encoding="utf-8")
    return written + [log, report]


#: One name per test, everywhere the result is read — the figure, Details and the export.
NAME_A = "Exceedance test"
NAME_B = "Higher Criticism"
NAME_C = "Upper-tail shape test"
#: What each test asks, said once where the tests are introduced (Details).
ASKS = {NAME_A: "more nanowells past the control cutoff than in control (decides the verdict)",
        NAME_B: "a few extreme nanowells, with no fixed cutoff",
        NAME_C: "any difference in the top of the distribution (Anderson–Darling)"}
#: The reason an Upper-tail shape statistic is undefined, said in place of a p.
C_UNDEFINED = "not computable (too few distinct fold changes above the control median)"
#: A group permutation that was not run: the design has too few wells on a side to test the group at all.
NOT_RUN = "not run (too few wells to test the group)"


def _pct(k: int, n: int) -> str:
    return f"{k / n:.1%}" if n else "—"


def counts_of(unit) -> tuple[int, int, int, int]:
    """``(treated past the cutoff, treated, control past the cutoff, control)`` nanowells for *unit*'s cutoff."""
    counts = unit.primary.counts
    return (sum(c.k for c in counts if c.treated), sum(c.n for c in counts if c.treated),
            sum(c.k for c in counts if not c.treated), sum(c.n for c in counts if not c.treated))


def cutoff_name(params) -> str:
    """How the cutoff is named: the control percentile it was set at (its top or its bottom, by the direction), or
    the fixed value the user gave."""
    if params.fixed_threshold is not None:
        return f"the fixed cutoff ({params.fixed_threshold:g})"
    end = "bottom" if params.direction == "lower" else "top"
    return f"the control cutoff (its {end} {100 - params.percentile:g}%)"


def past(params) -> str:
    """How a nanowell beyond the cutoff is said to be, in the direction looked for."""
    return "fell below" if params.direction == "lower" else "rose above"


def _in_sentence(label: str) -> str:
    """*label* as it reads mid-sentence: its first letter lowered, unless it starts an acronym (``GFP brightness``)."""
    return label[:1].lower() + label[1:] if label[1:2].islower() else label


#: What a "not detected" is said as when these wells could not have given a "detected": a test that could find nothing
#: has not looked, and its "no" is not one.
TOO_FEW = "too few wells to detect rare responders"


def cannot_detect(unit, params) -> bool:
    """Whether *unit*'s "not detected" comes from a design that no effect, however strong, is called detected in
    (``rare_reach_compute.reach``). Asked of the group alone: a correction over more groups only raises its q."""
    return unit.interpretation == NOT_DETECTED and not reach(len(unit.controls), [len(unit.treated)], params)[0].possible


def verdict(unit, params) -> str:
    """*unit*'s verdict as every reader is given it: the rule's own words (``Unit.interpretation``), except where they
    would say "not detected" of wells that could not have shown it (:func:`cannot_detect`)."""
    return TOO_FEW if cannot_detect(unit, params) else unit.interpretation


def _too_few_reason(unit, params) -> str:
    """Why these wells cannot give a "detected", for :data:`TOO_FEW`."""
    if not unit.bb_allowed:
        return "the deciding test " + needs(unit, params).removeprefix("it ").rstrip(".")
    floor = reach(len(unit.controls), [len(unit.treated)], params)[0].lowest_p
    return (f"with {len(unit.controls)} control and {len(unit.treated)} treated wells no effect, however strong, "
            f"can be called detected: relabeling the wells gives p no lower than {_num(floor)}, and it has to be below "
            f"{_num(params.fdr)}")


def headline(unit, params, value_label: str = "") -> str:
    """The answer for *unit*, first and in counts: the verdict, then how many nanowells of each condition were past
    the cutoff on the value tested, and the wells behind them. Every number is a count a reader can check against the
    panels."""
    kt, nt, kc, nc = counts_of(unit)
    wells = f"{len(unit.treated)} {unit.treatment} vs {len(unit.controls)} control wells"
    on = f" on {_in_sentence(value_label)}" if value_label else ""
    # Control wells are scored leave-one-out, so one control well is scored against an empty pool: "0 of 0" would
    # read as a count, and it is the absence of one.
    against = (f"against {kc} of {nc} control nanowells ({_pct(kc, nc)})" if len(unit.controls) >= 2 else
               "with no control null to set it against (a single control well has no other control wells to be "
               "scored against)")
    why = why_undecided(unit, params)
    return (f"{unit.label}: {verdict(unit, params)}{f' — {why}' if why else ''}. {kt} of {nt} {unit.treatment} "
            f"nanowells ({_pct(kt, nt)}) {past(params)} {cutoff_name(params)}{on}, {against} · {wells}.")


def gate_reason(unit, params) -> str:
    """Why a small design's significant regression is not "detected" (``rare_report_compute.small_design_gate``), in
    the headline's words; ``""`` when the gate did not stop it."""
    gate = getattr(unit, "gate", "")
    if not gate:
        return ""
    wells = f"{len(unit.controls)} + {len(unit.treated)} wells"
    family = f" for {unit.family}" if getattr(unit, "family", "") else ""
    m = getattr(unit, "relabel_m", 0)
    q_model = _num(unit.q.get("exceedance", math.nan))
    if gate == GATE_FLOOR:
        perm = unit.primary.perm
        return (f"with {wells} the regression's q = {q_model} needs relabeling the wells to agree, and relabeling "
                f"gives p = {_num(perm.p)}, the lowest {wells} allow (1 in {perm.n_labelings}), which corrected across "
                f"the {m} group{'s' if m != 1 else ''} tested{family} is q = {_num(unit.q.get('relabel', math.nan))}. "
                f"These wells cannot say more: add control wells, or test fewer groups{family}")
    if gate == GATE_NOT_CONFIRMED:
        return (f"with {wells} the regression's q = {q_model} needs relabeling the wells to agree, and it gives "
                f"q = {_num(unit.q.get('relabel', math.nan))}")
    if gate == GATE_NO_RELABELING:
        return (f"with {wells} the regression's q = {q_model} needs relabeling the wells to agree, and the relabeling "
                "could not be computed")
    return ""


def why_undecided(unit, params) -> str:
    """Why *unit*'s verdict is "cannot be decided" or :data:`TOO_FEW` — or, in a small design, why a significant
    regression is not "detected" (:func:`gate_reason`) — for the headline itself: the verdict must not stand without
    its reason; ``""`` for any other verdict."""
    if cannot_detect(unit, params):
        return _too_few_reason(unit, params)
    gated = gate_reason(unit, params)
    if gated:
        return gated
    if unit.interpretation != UNDECIDED:
        return ""
    # In the order ``rare_report_compute.interpret`` decides it. A cutoff on a tie is undecided only when no nanowell
    # is past it, and with nothing past the cutoff the regression has nothing to fit, so its p is always NaN there:
    # asked first, the missing p would blame the regression for what the tie did.
    kt, _nt, kc, _nc = counts_of(unit)
    if kt + kc == 0 and getattr(unit, "tie_note", ""):
        return TIE_UNDECIDED
    if unit.exceedance and not math.isfinite(unit.primary.p):
        need = needs(unit, params)
        return ("the deciding test " + need[len("it "):].rstrip(".") if need.startswith("it needs ")
                else "the deciding test's regression could not be fitted")
    return TIE_UNDECIDED


#: The headline's reason for "cannot be decided" when the control cutoff sits on a tie (``rare_design_compute``).
TIE_UNDECIDED = "the control cutoff sits on a tie, so no nanowell could be counted past it"


def _floor_note(perm) -> str:
    if perm is None or not math.isfinite(perm.p) or not math.isfinite(perm.min_p) or perm.p > perm.min_p * (1 + 1e-9):
        return ""
    return " (the lowest possible with these wells)"


def needs(unit, params) -> str:
    """What the deciding test's regression needs that this design lacks, in one sentence."""
    short = []
    if len(unit.controls) < params.min_controls_bb:
        short.append(f"{params.min_controls_bb} control wells (this design has {len(unit.controls)})")
    if len(unit.treated) < params.min_treated_bb:
        short.append(f"{params.min_treated_bb} {unit.treatment} wells (this design has {len(unit.treated)})")
    return (f"it needs at least {' and '.join(short)}." if short
            else "the regression could not be fitted.")


def _no_spread(unit) -> bool:
    """Whether the regression had no control nanowell past the cutoff to estimate the spread between wells from."""
    kt, _nt, kc, _nc = counts_of(unit)
    return unit.primary.method == BB_LABEL and math.isfinite(unit.primary.p) and kc == 0 and kt > 0


def _few_wells(unit) -> bool:
    """Whether the regression's p rests on so few wells that it tends to come out too small, though it had a spread to
    estimate."""
    return (unit.primary.method == BB_LABEL and math.isfinite(unit.primary.p) and not _no_spread(unit)
            and len(unit.controls) + len(unit.treated) <= SMALL_SAMPLE_WELLS)


def _least_on_wells(unit) -> str:
    """``p ≥ …``, the lowest these wells allow when only wells are relabeled, or ``""`` when that is not known. It is the
    labelings', the same for either supporting test: whichever ran says it."""
    perm = next((q for q in (unit.hc_perm, unit.a2_perm) if q is not None and math.isfinite(q.min_p)), None)
    return f"p ≥ {_num(perm.min_p)}" if perm is not None and perm.exhaustive else ""


def independence_note(unit, *, short: bool = False) -> str:
    """What stands beside the exceedance test's p wherever the figure prints it, when that p treats nanowells as
    independent: with no spread between wells to estimate, or with few wells and a spread estimated at zero. ``""``
    otherwise. :func:`caveats` says why. *short* is for over a group on a shared panel."""
    perm = unit.primary.perm
    if _no_spread(unit):
        does, on_wells = "overstates", _least_on_wells(unit)
    elif _few_wells(unit) and unit.primary.rho_zero:
        does = "tends to overstate"
        on_wells = f"p = {_num(perm.p)}" if perm is not None and math.isfinite(perm.p) else ""
    else:
        return ""
    if short:
        return ", as if nanowells were independent" + (f" (wells alone: {on_wells})" if on_wells else "")
    return (f", which treats nanowells as independent and {does} the evidence"
            + (f" (on wells alone, {on_wells})" if on_wells else ""))


def deciding_line(unit, n_units: int, params) -> str:
    """The exceedance test's result: its p (and q when several groups were tested), or why it has none."""
    kt, _nt, kc, _nc = counts_of(unit)
    a = unit.primary
    if not unit.group_allowed:
        return f"Deciding: {NAME_A.lower()} not run — {unit.refusal}."
    if kt + kc == 0:
        return f"Deciding: {NAME_A.lower()} not tested — no nanowell in any well was past the cutoff."
    if not math.isfinite(a.p):
        return (f"Deciding: {NAME_A.lower()} has no group p — {needs(unit, params)} With fewer, it gives each well's "
                "own p only.")
    q = unit.q.get("exceedance", math.nan)
    n = unit.family_n or n_units                    # within its stratum when the groups are stratified
    family = f" for {unit.family}" if unit.family else ""
    corrected = f" (q = {_num(q)} across the {n} groups tested{family})" if n > 1 else ""
    return f"Deciding: {NAME_A.lower()} p = {_num(a.p)}{corrected}{independence_note(unit)}."


def _support_part(name: str, perm, undefined: str) -> str:
    if perm is None:
        return f"{name} not run"
    if not math.isfinite(perm.p):
        return f"{name} {undefined if perm.reason == 'the statistic is undefined for every treatment well' else 'not computable: ' + (perm.reason or 'undefined')}"
    return f"{name} p = {_num(perm.p)}{_floor_note(perm)}"


def supporting_line(unit, params) -> str:
    """Higher Criticism and the upper-tail shape test, which never change the verdict, and — when either finds what
    the exceedance test did not — what that disagreement usually means."""
    if not unit.group_allowed:
        return ""
    line = (f"Supporting, not deciding: {_support_part(NAME_B, unit.hc_perm, 'not computable')} · "
            f"{_support_part('shape test', unit.a2_perm, C_UNDEFINED)}.")
    a_sig = significant(unit, "exceedance", params.fdr)
    if not a_sig and significant(unit, "hc", params.fdr):
        line += (f" {NAME_B} finds an excess the cutoff did not: look at the nanowells just under the cutoff.")
    elif not a_sig and significant(unit, "ad", params.fdr):
        line += " The top of the distribution differs in shape, which by itself is not rare responders."
    return line


def caveats(unit, params, value_label: str = "") -> list[str]:
    """What undermines the verdict, each in one sentence — said beside it, never left in Details: a permutation floor
    that keeps the supporting tests from ever reaching significance, an exceedance regression that could not estimate
    the spread between wells, wells with no Higher Criticism score, and nanowells it cannot see."""
    out = unscored_wells(unit)
    if not unit.group_allowed:
        return out
    # Each supporting test's floor is its own permutation's: Higher Criticism undefined for every labeling (too few
    # nanowells a well) leaves the shape test's floor standing, and its caveat with it.
    floored = [(name, perm) for name, perm in ((NAME_B, unit.hc_perm), ("the shape test", unit.a2_perm))
               if perm is not None and math.isfinite(perm.min_p) and perm.min_p >= params.fdr]
    wells = f"With {len(unit.controls)} control and {len(unit.treated)} {unit.treatment} wells"
    if len(floored) == 2:
        out.append(f"{wells}, {NAME_B} and the shape test cannot go below p = {_num(floored[0][1].min_p)}, so they can "
                   "neither confirm nor rule out anything here.")
    elif floored:
        name, perm = floored[0]
        out.append(f"{wells}, {name} cannot go below p = {_num(perm.min_p)}, so it can neither confirm nor rule out "
                   "anything here.")
    a = unit.primary
    if _no_spread(unit):
        exact = f" (on wells alone, {_least_on_wells(unit)})" if _least_on_wells(unit) else ""
        out.append("No control nanowell was past the cutoff, so the spread between wells could not be estimated: "
                   f"the {NAME_A.lower()}'s p treats nanowells as independent and overstates the evidence" + exact + ".")
    elif _few_wells(unit):
        zero = ("the spread between wells was estimated at zero, so it treats nanowells as independent, and "
                if a.rho_zero else "")
        relabel_q = unit.q.get("relabel", math.nan)
        wells_p = (f" Relabeling whole wells gives p = {_num(a.perm.p)} (lowest possible {_num(a.perm.min_p)})"
                   + (f", q = {_num(relabel_q)}" if math.isfinite(relabel_q) else "") + "."
                   if a.perm is not None and math.isfinite(a.perm.p) else "")
        out.append(f"{wells}, the {NAME_A.lower()}'s p is a large-sample approximation: {zero}it tends to come out "
                   "too small, most of all when it is very small." + wells_p + " With this few wells, detected "
                   f"needs both q below {_num(params.fdr)}.")
    full = pool(unit.controls)
    unseen = 0
    for w in unit.treated:
        ps = hc.p_values(w, full)[0]
        unseen += int(np.sum(ps <= 1.0 / len(ps))) if len(ps) else 0
    if _is_level(value_label) and not params.normalize:
        out.append(f"{value_label[:1].upper() + value_label[1:]} is a level, not a change from the Baseline: nanowells "
                   f"that started {'higher' if params.direction != 'lower' else 'lower'} can be past the cutoff "
                   "without responding. The fold-change form of the metric compares each with its own Baseline.")
    if unseen:
        out.append(f"{NAME_B} cannot see the {unseen} most extreme {unit.treatment} nanowell(s) (it leaves out "
                   "p ≤ 1/n), so it says nothing about them.")
    out += [note for note in (getattr(unit, "tie_note", ""), getattr(unit, "loading_note", "")) if note]
    return out


def unscored_wells(unit) -> list[str]:
    """The treatment wells with no Higher Criticism score and why, one sentence per reason with every well it is true of:
    ``"D01, D02: no HC score, each because its most extreme nanowells are past …"``."""
    wells: dict = {}
    for w in unit.treated:
        h = unit.hc[w.key]
        if not len(h.curve_x) and h.reason:
            wells.setdefault(h.reason.removeprefix("no HC score: "), []).append(w.key.split(":", 1)[-1])
    return [f"{', '.join(names)}: no HC score, {'each ' if len(names) > 1 else ''}because {reason}."
            for reason, names in wells.items()]


def _is_level(value_label: str) -> bool:
    """Whether *value_label* names a level (a count, a brightness, an area) rather than a change from the Baseline.

    A growth rate is a change over time with no fold-change form, so it is not one; the caveat's advice ("the
    fold-change form of the metric") would point at a metric that does not exist."""
    text = value_label.lower()
    return bool(text) and not any(word in text for word in ("fold change", "change", "robust z", "log₂", "log2",
                                                              "growth rate"))


def unit_text(result, unit) -> dict:
    """Everything the figure says about *unit*: ``headline``, ``lines`` (the deciding test, then the supporting
    ones) and ``caveats``."""
    params = result.prepared.params
    return {"headline": headline(unit, params, result.prepared.value_label),
            "lines": [line for line in (deciding_line(unit, len(result.units), params), supporting_line(unit, params))
                      if line],
            "caveats": caveats(unit, params, result.prepared.value_label)}


def verdict_lines(result, units=None) -> list[str]:
    """The figure's text for each treatment as flat lines: its headline, the tests, then each caveat marked ⚠. The
    full report is :func:`report_lines`, which the page shows under the figure (Details)."""
    chosen = result.units if units is None else result.units[:units]
    lines = []
    for unit in chosen:
        text = unit_text(result, unit)
        lines += [text["headline"], *text["lines"], *[f"⚠ {c}" for c in text["caveats"]]]
    return lines


#: The Rare responders figure's test rows, in order: ``(key, name, role, what it asks)``. Each row of the figure holds
#: the plots of one test only, headed by these words, so a reader always knows which test a plot belongs to and
#: whether it decides the verdict. The pooled shape test is the one that treats every nanowell as independent: its p
#: is description, never inference, and its row says so in its heading.
TEST_ROWS = (
    ("exceedance", "Exceedance test", "decides the verdict",
     "the share of each well's nanowells past {cutoff}, wells as the units"),
    ("hc", "Higher Criticism", "supporting, not deciding",
     "an excess of extreme nanowells in each well, with no fixed cutoff, wells as the units"),
    ("shape", "Shape test", "supporting, not deciding",
     "upper-tail Anderson–Darling of each well against the control wells, wells as the units"),
    ("pooled", "Pooled shape test", "description only",
     "every nanowell pooled and treated as INDEPENDENT, so its p is not calibrated — two-sided k-sample "
     "Anderson–Darling of all the group's nanowells against all the control's"),
)


def test_heading(key: str, params) -> str:
    """The figure's heading for the test row *key* (:data:`TEST_ROWS`): its name, its role, what it asks."""
    _key, name, role, asks = next(row for row in TEST_ROWS if row[0] == key)
    return f"{name} — {role}: {asks.format(cutoff=cutoff_name(params))}"


def test_p(unit, key: str, params, n_units: int, *, short: bool = False) -> str:
    """*unit*'s result in the test row *key*, as its heading lists it: ``p = …`` (with q when several groups were
    tested, marked when it is the lowest the wells allow, and naming the wells it was computed from when some had no
    score — :func:`scored_note` — or what the exceedance test's takes for granted — :func:`independence_note`), or why
    there is none. *short* is the form written over a group on a shared panel, where the room is a group's width: the same
    numbers, in fewer words."""
    full = _test_p(unit, key, params, n_units)
    if not short:
        return full
    note = independence_note if key == "exceedance" else lambda u, **how: scored_note(u, key, **how)
    full = full.replace(note(unit), note(unit, short=True)) if note(unit) else full
    return (full.replace(" (the lowest possible with these wells)", " (lowest possible)")
            .replace(" (scipy reports no p outside 0.001–0.25)", "").replace(", uncalibrated", ""))


def _test_p(unit, key: str, params, n_units: int) -> str:
    if key == "exceedance":
        line = deciding_line(unit, n_units, params)
        line = line[len("Deciding: "):].removeprefix(f"{NAME_A.lower()} ").rstrip(".")
        return re.sub(r" \(q = ([^ ]+) across the \d+ groups tested[^)]*\)", r", q = \1", line)
    if key == "pooled":
        stat, p, note = unit.scholz
        if not math.isfinite(p):
            return f"no p — {note}" if note else "no p"
        capped = " (scipy reports no p outside 0.001–0.25)" if note else ""
        return f"p = {_num(p)}{capped}, uncalibrated"
    if not unit.group_allowed:
        return "not run"
    if key == "hc":
        return _support_part("", unit.hc_perm, "not computable").strip() + scored_note(unit, key)
    return _support_part("", unit.a2_perm, C_UNDEFINED).strip() + scored_note(unit, key)


#: Each well's score in the tests whose group statistic is the mean over a group's wells, by test row key.
_WELL_SCORE = {"hc": lambda unit, w: unit.hc[w.key].value, "shape": lambda unit, w: unit.a2[w.key][0]}
_SCORE_NAME = {"hc": "HC score", "shape": "shape score"}


def scored_note(unit, key: str, *, short: bool = False) -> str:
    """What *unit*'s group p in the test row *key* (``"hc"`` or ``"shape"``) was computed from, when some of its
    treatment wells have no score: ``" — from D01, D03; D02 has no HC score"`` (*short*: ``" (D01, D03 only)"``);
    ``""`` when every well was scored, or none was (then there is no p to qualify).

    The group statistic is the mean over the treatment wells that have a score, against the same mean under every
    relabelling of the wells, so the p is valid, but it describes the scored wells only. A well HC cannot score is
    usually one whose most extreme nanowells are all past all but a few control values — the strongest responders —
    though a well of too few nanowells has no score either (``rare_hc_compute.unscored_reason``), so without this
    a reader would take a p computed without that well for HC having looked at the whole group and found nothing."""
    if key not in _WELL_SCORE or (key == "hc" and unit.hc_perm is None) or (key == "shape" and unit.a2_perm is None):
        return ""
    score = _WELL_SCORE[key]
    scored = [w for w in unit.treated if math.isfinite(score(unit, w))]
    unscored = [w for w in unit.treated if not math.isfinite(score(unit, w))]
    if not scored or not unscored:
        return ""

    def names(wells) -> str:
        return ", ".join(w.key.split(":", 1)[-1] for w in wells)

    if short:
        return f" ({names(scored)} only)"
    return (f" — from {names(scored)}; {names(unscored)} {'has' if len(unscored) == 1 else 'have'} no "
            f"{_SCORE_NAME[key]}")


def groups_line(result) -> str:
    """The figure's first line: how many groups were tested, each with its wells, and how many comparisons that makes
    — each group against the control — so the reader knows how the plots below are grouped before reading any."""
    units = result.units
    if not units:
        return ""
    plates = {w.plate for u in units for w in u.controls + u.treated}

    def wells(group) -> str:
        names = [w.key if len(plates) > 1 else w.key.split(":", 1)[-1] for w in group]
        return ", ".join(dict.fromkeys(names))

    n = len(units)
    comparisons = f"{n} comparison{'s' if n != 1 else ''}"
    families = list(dict.fromkeys(u.family for u in units))
    blocks = []
    for family in families:
        mine = [u for u in units if u.family == family]
        control = mine[0].control_name or result.prepared.params.control
        treated = {}
        for u in mine:
            treated.setdefault(u.treatment, []).extend(u.treated)
        controls = [w for u in mine for w in u.controls]
        parts = [f"control {control} ({wells(controls)})", *[f"{name} ({wells(g)})" for name, g in treated.items()]]
        blocks.append((family, control, treated, parts))
    if families == [""]:
        _family, control, treated, parts = blocks[0]
        return f"{len(treated) + 1} groups tested: {' · '.join(parts)} → {comparisons}, each against {control}"
    groups = sum(len(t) + 1 for _f, _c, t, _p in blocks)
    return (f"{groups} groups tested in {len(families)} strat{'um' if len(families) == 1 else 'a'}, each against its "
            f"own control: " + "; ".join(f"{family}: {' · '.join(parts)}" for family, _c, _t, parts in blocks)
            + f" → {comparisons}, corrected within each stratum")


def comparison_title(result, i: int) -> str:
    """``Comparison i of n: <group> vs <control>`` — the label every plot of one comparison carries."""
    unit = result.units[i]
    control = unit.control_name or result.prepared.params.control
    family = f" ({unit.family})" if unit.family else ""
    return f"Comparison {i + 1} of {len(result.units)}: {unit.label} vs {control}{family}"
