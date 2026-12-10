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

A value the pipeline leaves out of a record (``None``) is ``NaN`` here, which is what pandas reads from the empty CSV
field; zero is a measurement and is never substituted for "not computed" (CLAUDE.md §7).

Only the columns ``_quantify_image_group`` writes are produced. Columns later stages add to a well's CSV (tracking ids,
smFISH spot counts, verdict columns) are not this module's; the projector decides what those hold for a created cell.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

import process_microscopy as pm
from pipeline.field_quality import FOCUS_COLUMN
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
    missing = [k for k in REQUIRED_OPTIONS if k not in options]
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
        if measure_focus and segmentation == SEEDED_WATERSHED:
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


def correct_frames(nir_raw: np.ndarray, fluor_raws: list[np.ndarray], settings: QuantSettings,
                   nuclear_path: Path) -> tuple[np.ndarray, list[np.ndarray]]:
    """The run's own correction of one group's raw frames: ``(nir_corr, fluor_tophat)``.

    *nuclear_path* only names the group (its timepoint picks a per-timepoint blank field, which a run reaching here
    does not use). The same function the pipeline calls, with the arguments it called it with.
    """
    _nir_raw, _fluor_raws, nir_corr, fluor_tophat, _fluor_corr = pm._correct_image_group(
        nir_raw, list(fluor_raws), nuclear_path=nuclear_path, nuclear_token=settings.nuclear_token,
        fluor_tokens=list(settings.fluor_tokens), tophat_nir=settings.tophat_nir,
        tophat_radius_nir=settings.tophat_radius_nir, tophat_fluor=list(settings.tophat_fluor),
        tophat_radius_fluor=list(settings.tophat_radius_fluor), fft_small_nir=settings.fft_small_nir,
        fft_small_fluor=list(settings.fft_small_fluor), flatfield_mode=settings.flatfield_mode,
        flatfield_models={}, background_method=settings.background_method, background_models={},
        smfish_tokens=list(settings.smfish_tokens), mesh_ratio=settings.mesh_ratio, mesh_sigma=settings.mesh_sigma,
        schema=list(settings.schema), sep=settings.sep, phase_token=settings.phase_token,
    )
    return nir_corr, fluor_tophat


def remeasure(labels: np.ndarray, wanted, *, nir_corr: np.ndarray, fluor_tophat: list[np.ndarray],
              nuclear_path: Path, settings: QuantSettings) -> RemeasureResult:
    """Per-cell rows for the labels *wanted*, measured on the corrected frames of one field-frame.

    *labels* is the effective label image (every cell of the frame, because a cell's shape features and border flag are
    read from the whole image and the rows of cells that were not asked for are simply dropped). The rows hold exactly
    the keys the pipeline's record holds, in its order, plus ``NaN`` focus when :attr:`QuantSettings.focus_shortfall`.
    """
    labels = np.asarray(labels)
    if labels.shape != np.shape(nir_corr) or any(np.shape(f) != labels.shape for f in fluor_tophat):
        return refused(f"the label image is {labels.shape} but the frames are {np.shape(nir_corr)}: they are not the "
                       "same field")
    ids = {int(w) for w in wanted if int(w) != 0}
    records = pm._quantify_image_group(
        labels=labels, fluor_tophat=list(fluor_tophat), fluor_tokens=list(settings.fluor_tokens), nir_corr=nir_corr,
        nuclear_path=nuclear_path, schema=list(settings.schema), sep=settings.sep,
        shape_features=list(settings.shape_features), measure_focus=settings.measure_focus,
        focus_labels=None)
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
