"""The post-run auto-threshold pass: estimate, then persist.

Extracted from ``process_microscopy`` because it is a self-contained cluster
with one job and the module it came from is under a line budget that only moves
down. Callers import these names from here.

The split against its two neighbours is by *layer*, not by subject.
``pipeline.auto_threshold`` samples pixels and runs Otsu, and
``pipeline.threshold_optimize`` reads two control wells' CSVs — both are pure
statistics over what a run wrote. This module is the **pass**: it reads the
run's arguments to decide which of those two applies, decides which channels
are readouts rather than segmentation, merges the result into
``pipeline_info.json`` without overwriting a value the user set, and says in
the log what it did and did not manage. None of that is a threshold
calculation, and all of it is about one run.

Qt-free and ``review``-free, like everything else under ``pipeline/``, so a
headless run produces thresholds on a machine where the GUI is not installed.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from pipeline.auto_threshold import estimate_thresholds_from_outputs, no_threshold_reason
from pipeline.threshold_optimize import estimate_thresholds_from_controls
from pipeline.zstack import ZSpec
from pipeline.zstack_record import (
    AUTO_THRESHOLD_KEY, Z_KEYS, estimated_on, is_auto_value, merge_threshold_estimates,
    run_z_spec, setting_words, z_setting)
from util.json_write import write_json_atomic


def _sidecar_path(output_dir: Path) -> Path | None:
    """The run's ``pipeline_info.json`` — in *output_dir*, else its parent — or ``None`` when neither exists."""
    for candidate in (output_dir / "pipeline_info.json", output_dir.parent / "pipeline_info.json"):
        if candidate.exists():
            return candidate
    return None


def _apply_thresholds_to_pipeline_info(
    output_dir: Path,
    thresholds: dict[str, float],
    log: logging.Logger,
    z_handling: str | None = None,
    z_options: dict | None = None,
) -> dict[str, float]:
    """Merge ``thresholds`` into ``output_dir/pipeline_info.json`` under
    ``cell_gating.thresh_frac_on``. User-set values are preserved.

    Each value written is recorded in ``cell_gating.thresh_frac_on_auto`` with the whole Z setting it was estimated on
    (``z_setting``: handling, plane, range, stride) built from *z_options* (the run's four Z
    options). A value this pass wrote earlier (still equal to its record) on another setting is replaced, because it was
    measured on other intensities; under the same setting it is kept, so it does not drift from run to run. A value
    with no record, or one that no longer equals it, is the user's.
    """
    if not thresholds:
        return {}
    info_path = _sidecar_path(output_dir)
    if info_path is None:
        # A warning, with the values: they were estimated and are being thrown away, which the summary line after
        # this used to report as "every channel already has a stored value" (row B7).
        log.warning("Auto-threshold: estimated %s but saved nothing — there is no pipeline_info.json in %s to "
                    "save them into.", ", ".join(f"{ch.upper()}={v:.4g}" for ch, v in thresholds.items()),
                    output_dir)
        return {}
    try:
        existing = json.loads(info_path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("Auto-threshold: cannot read %s: %s", info_path, exc)
        return {}
    if not isinstance(existing, dict):
        return {}

    cell_gating = dict(existing.get("cell_gating") or {})
    auto = {ch: dict(rec) for ch, rec in (cell_gating.get(AUTO_THRESHOLD_KEY) or {}).items() if isinstance(rec, dict)}
    tfo = cell_gating.get("thresh_frac_on") or {}
    now = z_setting(opts=z_options if z_options is not None else {"z_handling": z_handling})
    cell_gating, written, replaced, recorded = merge_threshold_estimates(
        cell_gating, {ch: (thr, now) for ch, thr in thresholds.items()})
    if replaced:
        log.info("Auto-threshold: estimated again on %s for %s.", setting_words(now),
                 ", ".join(f"{ch.upper()} (estimated on {setting_words(was)})" for ch, was in replaced))
    for ch, record in auto.items():
        if (ch not in thresholds and ch in tfo and is_auto_value(tfo[ch], record)
                and estimated_on(record) != now):
            log.warning("Auto-threshold: %s keeps the value estimated on %s, because no new estimate was made on %s.",
                        ch.upper(), setting_words(estimated_on(record)), setting_words(now))
    if not recorded:
        return {}
    existing["cell_gating"] = cell_gating
    try:
        write_json_atomic(info_path, existing)
    except OSError as exc:
        log.warning("Auto-threshold: cannot write %s: %s", info_path, exc)
        return {}
    return written


def _segmentation_tokens(args) -> set[str]:
    """Channel token(s) that ARE the segmentation input, lower-cased.

    ``--nuclear_token`` (already remapped onto ``--phase_token`` for the
    label-free methods by the time this runs) plus ``--cytoplasm_token`` under
    seeded watershed — the same pair that joins ``fluor_tokens_for_quant``.
    """
    toks = {str(getattr(args, "nuclear_token", "") or "").strip().lower()}
    if (getattr(args, "segmentation_method", "") == "stardist_seeded_watershed_cell"
            and getattr(args, "cytoplasm_token", "")):
        toks.add(str(args.cytoplasm_token).strip().lower())
    return {t for t in toks if t}


def _referenced_channels(args) -> list[str]:
    """Channels the Otsu estimate may read from the input archive, lower-cased.

    The phase channel: under ``--phase_output reference`` (the default;
    ``pipeline.output_images``) its ``_tophat`` is not archived, so the estimate
    reads it from ``<input_dir>/<WELL>.zip``. Deliberately not conditional on
    this run's ``--phase_output``: a well the run found up to date keeps the
    archive an earlier run wrote, so a copy-mode run can sit over wells that
    hold no phase ``_tophat`` at all. The phase frame is never corrected, so the
    input frame is the right sample wherever no ``_tophat`` was archived, and an
    archived one still wins (:func:`pipeline.auto_threshold._sample_one_well`).
    """
    phase = str(getattr(args, "phase_token", "") or "").strip().lower()
    return [phase] if phase else []


def _run_spec(args) -> ZSpec:
    """The run's ``ZSpec`` with the acquisition record's kept planes, as the run itself reads its members
    (:func:`pipeline.zstack_record.run_z_spec`; the run has already refused a plane choice the record cannot honour, so the
    refusal is not repeated here)."""
    input_dir = getattr(args, "input_dir", None)
    if not input_dir:
        return ZSpec.from_args(args)
    return run_z_spec(args, input_dir, lambda _sentence: None)


def run_auto_threshold_pass(args, output_dir: Path, fluor_tokens_for_quant: list[str],
                            log: logging.Logger) -> dict[str, float]:
    """Write the post-run per-channel ThreshFracOn defaults. Three modes:

    * ``--no_auto_threshold`` — skip entirely.
    * no control wells — Otsu on a pooled cell-mean / background-pixel
      distribution (:func:`pipeline.auto_threshold.estimate_thresholds_from_outputs`). A whole-volume run's ``_labels`` and
      ``_tophat`` are stacks, read whole: each sample is a 3-D cell's mean over its voxels, the number its CSV holds (the
      run is known as such from the output's own ``z`` block).
      A nanowell run archives no ``_labels``, so nothing is estimated and one line says so.
    * both control wells — the threshold maximising the relative fraction-on gap
      between them, read from the per-well CSVs this run just wrote.

    In both non-skip modes the segmentation channel is written **0**: it defines
    cell boundaries rather than being something to gate on. Zero is not absent —
    absent means the viewer's 50.0 default, whereas 0 counts every cell with a
    positive intensity as ON, which is how the channel is neutralised.

    Returns the channels actually written (existing values are never
    overwritten). Never raises: auto-threshold is informational and the run's
    real output is already on disk.
    """
    if getattr(args, "no_auto_threshold", False):
        log.info("Auto-threshold skipped (--no_auto_threshold).")
        return {}
    try:
        seg_tokens = _segmentation_tokens(args)
        refusals: dict[str, str] = {}
        non_seg = [c for c in fluor_tokens_for_quant
                   if str(c).strip().lower() not in seg_tokens]
        pos = str(getattr(args, "pos_control_well", "") or "").strip()
        neg = str(getattr(args, "neg_control_well", "") or "").strip()
        nanowells = getattr(args, "nanowell_format", None)
        if pos and neg:
            log.info("Auto-threshold: control wells %s (positive) vs %s (negative).",
                     pos, neg)
            thresholds = estimate_thresholds_from_controls(
                output_dir,
                fluor_channels=non_seg,
                csv_prefix=args.csv_prefix,
                pos_well=pos,
                neg_well=neg,
                log=log,
            )
        elif nanowells:
            log.info("Auto-threshold: no cutoff is estimated for %s, because a nanowell run keeps no segmentation image of "
                     "each cell to estimate it from. The nanowells' own measurements do not use one.",
                     ", ".join(c.upper() for c in non_seg))
            thresholds = {}
        else:
            thresholds = estimate_thresholds_from_outputs(
                output_dir,
                fluor_channels=non_seg,
                filename_schema=args.filename_schema,
                filename_sep=args.filename_sep,
                log=log,
                input_dir=getattr(args, "input_dir", None),
                referenced_channels=_referenced_channels(args),
                first_refusal=refusals,
                z_spec=_run_spec(args),
            )
        # Which readout channels the estimate actually produced, before the
        # segmentation channel's unconditional zero joins them — the two say
        # very different things about the run and used to be reported as one.
        estimated = sorted(thresholds)
        for tok in seg_tokens:
            thresholds[tok] = 0.0
        written = _apply_thresholds_to_pipeline_info(output_dir, thresholds, log,
                                                     z_handling=getattr(args, "z_handling", None) or None,
                                                     z_options={k: getattr(args, k, None) for k in Z_KEYS})
        # Estimating nothing for every readout channel is a failure, and it has
        # to be reported on its own terms rather than as part of the
        # what-got-written summary: the segmentation channel's unconditional
        # zero *is* a write, so it makes `written` truthy and the run reads as a
        # success that happened to produce one value. That is exactly how the
        # reported run looked.
        if non_seg and not estimated and (pos and neg or not nanowells):
            # The reason is chosen by the mode that actually ran. The two fail
            # for unrelated reasons and only one of them reads an output
            # archive, so naming the Otsu reason under the control method sent
            # the user to inspect archives nothing had opened -- a failure
            # reported as a different failure.
            log.warning(
                "Auto-threshold: no threshold could be estimated for any of "
                "%s. %s", ", ".join(c.upper() for c in non_seg),
                no_threshold_reason(has_control_wells=bool(pos and neg),
                                    first_refusal=next(iter(refusals.values()), None)),
            )
        if written:
            log.info(
                "Auto-threshold defaults written for %d channel(s): %s",
                len(written),
                ", ".join(f"{ch.upper()}={v:.4g}" for ch, v in written.items()),
            )
        elif (estimated or not non_seg) and _sidecar_path(output_dir) is not None:
            log.info("Auto-threshold pass produced no new defaults "
                     "(every channel already has a stored value).")
        return written
    except Exception as exc:
        log.warning("Auto-threshold pass failed: %s", exc)
        return {}
