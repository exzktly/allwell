"""Re-measuring a cell the editor created or reshaped, with the pipeline's own measurement.

Qt-free, and no file is read here (the reader that gathers a field's settings and raw frames from a dataset folder is
``_remeasure_reads``). A cell the mask editor creates or reshapes has no row the pipeline wrote, and a number computed by
anything but the pipeline's own function would sit beside the pipeline's numbers on every Review page looking the same
and meaning something else. So this module corrects the raw frames the way the run did
(``process_microscopy._correct_image_group``) and measures with ``process_microscopy._quantify_image_group``, with the
arguments the run gave it, read from the run's ``pipeline_info.json`` (``execution_options`` is the run's whole
``vars(args)``; the channel lists and the schema come from the sidecar's own keys).

**Three outcomes, and none of them is a guess.**

* *Refused* (:attr:`RemeasureResult.refusal`): a setting the measurement depends on cannot be recovered, so no number
  would be the pipeline's. The reasons are named in the text: the run was a nanowell run (a different task measures it);
  its flat-field or background correction is built from the plate's blank wells, whose fields are not stored; the sidecar
  records no ``execution_options`` or lacks one of the keys read here; the raw frames are not on this machine (D11).
* *Measured, with columns it could not produce* (:attr:`RemeasureResult.shortfalls`): the column is ``NaN`` in every row
  and the reason is named. Today that is the focus column of a seeded-watershed run, whose focus is read at the seed
  nuclei, which are not stored, and of a sidecar that does not say whether the run measured focus.
* *Measured*: a row per wanted label, with the keys ``_quantify_image_group`` writes, in its units.

**A whole-volume run** is measured by the run's own 3-D measurement, ``pipeline.zstack_quantify.quantify_volume``, on the
field's stacks corrected by the run's own ``pipeline.zstack_volume.correct_volume``, with the scale the run's plan derived
(:func:`volume_measure`, which calls the same ``plan_volume`` from the same recorded options). Nothing here measures a
volume cell in 2-D: a label image that is not a stack is refused with the reason, never measured on one plane.

A value the pipeline leaves out of a record (``None``) is ``NaN`` here, which is what pandas reads from the empty CSV
field; zero is a measurement and is never substituted for "not computed" (CLAUDE.md §7).

Only the columns ``_quantify_image_group`` writes are produced. Columns later stages add to a well's CSV (tracking ids,
smFISH spot counts, verdict columns) are not this module's; the projector decides what those hold for a created cell.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

import process_microscopy as pm
from pipeline.field_quality import FOCUS_COLUMN
from pipeline.zstack_volume import VolumePlan, correct_volume, plan_volume
from util.schema import DEFAULT_SCHEMA, parse_schema

#: The keys of ``pipeline_info.json::execution_options`` the measurement reads. Every one is required: a run's recorded
#: options either name the value or the value is unknown, and an unknown one is refused, never defaulted.
REQUIRED_OPTIONS = (
    "flatfield", "background", "no_tophat_nir", "no_tophat_fluor", "tophat_radius_nir", "tophat_radius_fluor",
    "fft_small_nir", "fft_small_fluor", "mesh_ratio", "mesh_sigma", "shape_features",
)

SEEDED_WATERSHED = "stardist_seeded_watershed_cell"

NO_FOCUS_SEEDS = ("this run's focus was read at the seed nuclei of its seeded-watershed segmentation, which the run does "
                  "not store, so a re-measured cell has no focus")
NO_FOCUS_RECORD = "the run's sidecar does not say whether it measured focus (no_focus_metric), so it is not guessed"


class RemeasureRefused(Exception):
    """A re-measurement that cannot be the pipeline's; the message is the reason, shown as it is."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class VolumeMeasure:
    """What a whole-volume run's 3-D measurement needs beyond the settings: the run's plan (its scale and the Z spacing of one
    acquisition index) and the acquisition index of each measured plane."""

    plan: VolumePlan
    indices: tuple[int, ...]


def volume_measure(info: dict, record: dict | None, depth: int | None, indices) -> VolumeMeasure:
    """The run's :class:`VolumeMeasure`, derived as the run derived it: ``plan_volume`` over the sidecar's recorded
    ``execution_options`` (the run's whole ``vars(args)``, with the Z step and pixel size the run used already filled in) and
    the input's acquisition *record*, at the plate's *depth* (``None``: the record's own held depth, as ``plan_volume`` falls back to)."""
    options = info.get("execution_options") if isinstance(info.get("execution_options"), dict) else {}
    return VolumeMeasure(plan_volume(SimpleNamespace(**options), record, depth=depth), tuple(int(i) for i in indices))


@dataclass(frozen=True)
class QuantSettings:
    """What ``process_image_group`` was given for correction and quantification, as the run recorded it."""

    schema: tuple[str, ...]
    sep: str
    nuclear_token: str
    fluor_tokens: tuple[str, ...]
    smfish_tokens: tuple[str, ...]
    shape_features: tuple[str, ...]
    tophat_nir: bool
    tophat_radius_nir: int
    tophat_fluor: tuple[bool, ...]
    tophat_radius_fluor: tuple[int, ...]
    fft_small_nir: int
    fft_small_fluor: tuple[int, ...]
    mesh_ratio: float
    mesh_sigma: float
    flatfield_mode: str
    background_method: str
    phase_token: str
    segmentation_method: str
    measure_focus: bool
    focus_shortfall: str = ""
    """Why the focus column cannot be produced (``""`` when it can, or when the run did not measure focus)."""
    volume: VolumeMeasure | None = None
    """Set by the reader for a whole-volume run: the frames are stacks and the measurement is the 3-D one."""


def _is_volume_run(info: dict, options: dict) -> bool:
    """Whether the run measured the whole volume: its ``z`` block says so, or failing that its recorded ``--z_handling``.

    A volume run's focus is read from the cell labels (``centre_plane_focus``), never at seed nuclei, so the seeded-watershed
    shortfall does not apply to it."""
    block = info.get("z") if isinstance(info.get("z"), dict) else {}
    return (block.get("handling") or options.get("z_handling")) == "volume"


def settings_from_pipeline_info(info: dict | None) -> QuantSettings:
    """The run's quantification settings from its ``pipeline_info.json``, or :class:`RemeasureRefused` naming why not."""
    if not isinstance(info, dict) or not info:
        raise RemeasureRefused("the dataset has no pipeline_info.json, so how its cells were measured is unknown")
    options = info.get("execution_options")
    if not isinstance(options, dict) or not options:
        raise RemeasureRefused("pipeline_info.json records no execution_options, so the run's correction and "
                               "measurement settings cannot be recovered")
    if options.get("nanowell_format"):
        raise RemeasureRefused("this is a nanowell run, which is measured by its own task (per-well floor levels), not "
                               "by the per-cell measurement a re-measurement would repeat")
    # A radius is blank on the command line unless typed and the run states the one it settled; a record that holds the
    # blank (written by something other than the pipeline) does not say what the run corrected with.
    missing = [k for k in REQUIRED_OPTIONS if k not in options or (k.startswith("tophat_radius_") and options[k] is None)]
    if missing:
        raise RemeasureRefused("pipeline_info.json's execution_options lacks " + ", ".join(missing)
                               + ", so the run's settings cannot be recovered")
    flat = str(options["flatfield"] or "none")
    background = str(options["background"] or "none")
    if flat in ("basic", "empty_well") or background == "empty_well":
        raise RemeasureRefused(
            f"the run corrected its images with plate-wide models (flat-field {flat!r}, background {background!r}) built "
            "from the plate's blank wells; those fields are not stored, so a re-measurement would not be the run's")
    tokens = [str(t) for t in (info.get("fluor_tokens") or [])]
    nuclear = str(options.get("nuclear_token") or info.get("nuclear_token") or "")
    if not nuclear or not tokens:
        raise RemeasureRefused("pipeline_info.json names no nuclear or fluorescence channels")
    schema_text = str(info.get("schema") or options.get("filename_schema") or DEFAULT_SCHEMA)
    sep = str(info.get("separator") or options.get("filename_sep") or "_")
    segmentation = str(options.get("segmentation_method") or info.get("segmentation_method") or "")
    n = len(tokens)
    focus_why = ""
    if "no_focus_metric" not in options:
        measure_focus, focus_why = False, NO_FOCUS_RECORD
    else:
        measure_focus = not bool(options["no_focus_metric"])
        if measure_focus and segmentation == SEEDED_WATERSHED and not _is_volume_run(info, options):
            measure_focus, focus_why = False, NO_FOCUS_SEEDS
    phase = str(options.get("phase_token") or info.get("phase_token") or "").strip().lower()
    return QuantSettings(
        schema=tuple(parse_schema(schema_text)), sep=sep, nuclear_token=nuclear, fluor_tokens=tuple(tokens),
        smfish_tokens=tuple(str(t) for t in (info.get("smfish_tokens") or options.get("smfish_tokens") or [])),
        shape_features=tuple(options["shape_features"] or ()),
        tophat_nir=not options["no_tophat_nir"], tophat_radius_nir=int(options["tophat_radius_nir"]),
        tophat_fluor=(not options["no_tophat_fluor"],) * n,
        tophat_radius_fluor=(int(options["tophat_radius_fluor"]),) * n,
        fft_small_nir=int(options["fft_small_nir"]), fft_small_fluor=(int(options["fft_small_fluor"]),) * n,
        mesh_ratio=float(options["mesh_ratio"]), mesh_sigma=float(options["mesh_sigma"]),
        flatfield_mode=flat, background_method=background, phase_token=phase, segmentation_method=segmentation,
        measure_focus=measure_focus, focus_shortfall=focus_why,
    )


@dataclass(frozen=True)
class RemeasureResult:
    """The outcome of one field-frame's re-measurement (see the module docstring for the three outcomes)."""

    rows: tuple[dict[str, Any], ...] = ()
    shortfalls: dict[str, str] = field(default_factory=dict)
    """Column name -> why every row holds ``NaN`` there."""
    not_in_image: tuple[int, ...] = ()
    """Wanted labels the label image does not hold (so they have no row)."""
    refusal: str = ""

    @property
    def refused(self) -> bool:
        return bool(self.refusal)


def refused(reason: str) -> RemeasureResult:
    return RemeasureResult(refusal=reason)


def _correction_kwargs(settings: QuantSettings, nuclear_path: Path) -> dict[str, Any]:
    """The arguments the run gave ``_correct_image_group`` (all but the frames and ``smfish_tokens``), as one dict that the
    2-D and the whole-volume corrections both use. The plate-wide models are empty: a run that needed them is refused."""
    return dict(
        nuclear_path=nuclear_path, nuclear_token=settings.nuclear_token, fluor_tokens=list(settings.fluor_tokens),
        tophat_nir=settings.tophat_nir, tophat_radius_nir=settings.tophat_radius_nir,
        tophat_fluor=list(settings.tophat_fluor), tophat_radius_fluor=list(settings.tophat_radius_fluor),
        fft_small_nir=settings.fft_small_nir, fft_small_fluor=list(settings.fft_small_fluor),
        flatfield_mode=settings.flatfield_mode, flatfield_models={}, background_method=settings.background_method,
        background_models={}, mesh_ratio=settings.mesh_ratio, mesh_sigma=settings.mesh_sigma,
        schema=list(settings.schema), sep=settings.sep, phase_token=settings.phase_token)


def correct_frames(nir_raw: np.ndarray, fluor_raws: list[np.ndarray], settings: QuantSettings,
                   nuclear_path: Path) -> tuple[np.ndarray, list[np.ndarray]]:
    """The run's own correction of one group's raw frames: ``(nir_corr, fluor_tophat)``.

    *nuclear_path* only names the group (its timepoint picks a per-timepoint blank field, which a run reaching here
    does not use). The same function the pipeline calls, with the arguments it called it with.
    """
    _nir_raw, _fluor_raws, nir_corr, fluor_tophat, _fluor_corr = pm._correct_image_group(
        nir_raw, list(fluor_raws), smfish_tokens=list(settings.smfish_tokens), **_correction_kwargs(settings, nuclear_path))
    return nir_corr, fluor_tophat


def correct_volume_frames(nir_stack: np.ndarray, fluor_stacks: list[np.ndarray], settings: QuantSettings,
                          nuclear_path: Path, plan: VolumePlan) -> tuple[np.ndarray, list[np.ndarray]]:
    """:func:`correct_frames` for a whole-volume run: ``(nir_corr, fluor_tophat)`` as ``ZYX`` stacks, by the run's own
    ``correct_volume`` (the 2-D correction on each plane, one Gaussian flat-field per channel) with the arguments it was given
    (a whole-volume run passes no smFISH tokens)."""
    _raw, _fluor_raws, nir_corr, fluor_tophat, _corr = correct_volume(
        pm._correct_image_group, nir_stack, list(fluor_stacks), plan=plan, smfish_tokens=(),
        **_correction_kwargs(settings, nuclear_path))
    return nir_corr, fluor_tophat


def _measure_records(labels, fluor_tophat, nir_corr, nuclear_path: Path, settings: QuantSettings) -> list[dict]:
    """The pipeline's records for *labels*: the 3-D measurement for a whole-volume run, the 2-D one otherwise."""
    if settings.volume is None:
        return pm._quantify_image_group(
            labels=labels, fluor_tophat=list(fluor_tophat), fluor_tokens=list(settings.fluor_tokens), nir_corr=nir_corr,
            nuclear_path=nuclear_path, schema=list(settings.schema), sep=settings.sep,
            shape_features=list(settings.shape_features), measure_focus=settings.measure_focus, focus_labels=None)
    from pipeline.zstack_quantify import quantify_volume

    plan = settings.volume.plan
    return quantify_volume(
        labels, fluor_tophat, list(settings.fluor_tokens),
        meta=pm.parse_filename(nuclear_path, schema=list(settings.schema), sep=settings.sep), nir_corr=nir_corr,
        shape_features=list(settings.shape_features), measure_focus=settings.measure_focus, scale=plan.scale,
        z_index_um=plan.z_index_um, indices=settings.volume.indices)


def remeasure(labels: np.ndarray, wanted, *, nir_corr: np.ndarray, fluor_tophat: list[np.ndarray],
              nuclear_path: Path, settings: QuantSettings) -> RemeasureResult:
    """Per-cell rows for the labels *wanted*, measured on the corrected frames of one field-frame.

    *labels* is the effective label image (every cell of the frame, because a cell's shape features and border flag are
    read from the whole image and the rows of cells that were not asked for are simply dropped). The rows hold exactly
    the keys the pipeline's record holds, in its order, plus ``NaN`` focus when :attr:`QuantSettings.focus_shortfall`.
    """
    labels = np.asarray(labels)
    if settings.volume is not None and labels.ndim != 3:
        return refused(f"this run measured the whole volume, so a cell is re-measured from its mask on every plane, but the "
                       f"label image is {labels.shape}, a single plane")
    if labels.shape != np.shape(nir_corr) or any(np.shape(f) != labels.shape for f in fluor_tophat):
        return refused(f"the label image is {labels.shape} but the frames are {np.shape(nir_corr)}: they are not the "
                       "same field")
    ids = {int(w) for w in wanted if int(w) != 0}
    records = _measure_records(labels, fluor_tophat, nir_corr, nuclear_path, settings)
    shortfalls: dict[str, str] = {}
    if settings.focus_shortfall:
        shortfalls[FOCUS_COLUMN] = settings.focus_shortfall
    present = {int(r["nucleus_id"]) for r in records}
    rows = []
    for rec in records:
        if int(rec["nucleus_id"]) not in ids:
            continue
        row = {k: (math.nan if v is None else v) for k, v in rec.items()}
        if FOCUS_COLUMN in shortfalls:
            row[FOCUS_COLUMN] = math.nan
        rows.append(row)
    return RemeasureResult(rows=tuple(rows), shortfalls=shortfalls, not_in_image=tuple(sorted(ids - present)))
