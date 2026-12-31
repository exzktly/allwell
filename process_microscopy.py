"""
process_microscopy.py
---------------------
Production-ready pipeline to segment nuclei with StarDist and quantify
GFP intensities per nucleus from paired fluorescence microscopy images.

Input (per-well archives, grouped upstream)
-------------------------------------------
--input_dir must hold one archive per 96-well plate position, A01.zip …
H12.zip. Loose images and per-well folders are refused by name before any
work starts (pipeline.input_layout.refuse_non_zip_input); the Datasets pane's
Zip loose folder tool converts them.

For each well the script will:
  1. Validate the name against the 96-well plate pattern (A-H, 01-12).
  2. Extract / read its images into a temporary staging area.
  3. Run the full segmentation + quantification pipeline,
     writing QC images to a per-well staging area.
  4. Compress all output images (masks + overlays) into
         <output_dir>/<well>_out.zip
  5. Delete the temporary directories (extracted input + staged images).
  6. Per-well CSVs are written to <output_dir> as usual (not zipped).

The GUI Analyze tab and the remote runner refuse the same non-zip input
before invoking this script.

Usage
-----
python process_microscopy.py \\
    --input_dir  /data/raw \\        # may contain A01.zip … H12.zip
    --output_dir /data/results \\
    --nuclear_token NIR \\
    --gfp_token GFP \\
    --tophat_radius_nir 100 \\
    --tophat_radius_gfp 100 \\
    --no_tophat_nir \\
    --no_tophat_gfp \\
    --workers 4 \\
    --csv_prefix measurements

Filename convention (underscore-separated):
    <ExperimentName>_<Well>_<FOV>_<Timepoint>_NIR.tif
    e.g.  Exp01_B03_F001_T0001_NIR.tif
"""

from __future__ import annotations

import importlib.util
import logging
import os
import time
import zipfile
from util.json_write import write_json_atomic
from functools import partial
from collections.abc import Callable
from pathlib import Path
import multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor, as_completed

import tifffile                                      # noqa: F401  (side-effects)
import numpy as np
from util.channel_roles import LABELFREE_METHODS, phase_role_conflicts, quantified_channel_tokens
from util.fov import sort_key as _fov_sort_key
from pipeline.cli_args import (
    DEFAULT_SEGMENTATION_METHOD,
    apply_labelfree_preset, build_parser, nanowell_options_from_args, qc_options_from_args, refuse_incomplete_options,
    tracking_options_from_args, z_options_from_args,
)
from pipeline.run_settings_log import STARDIST_METHODS, log_segmentation_settings
from pipeline.zstack_record import Page0Reuse, merge_z_block, plate_depth, plate_kept, read_prior_z_block, run_z_spec
from pipeline.pipeline_info_schema import schema_index_block
from pipeline.input_layout import find_well_zips, refuse_non_zip_input
from pipeline.tracking_launch import (
    set_tracking_block, track_finished_well, tracking_block_from_options, untracked_field_lines, wells_without_tracks,
)
from util.image_exts import GROUP_IMAGE_EXTS, is_run_input_member
from util.timepoint import parse_hours as _tp_parse_hours, sort_key as _tp_sort_key
from util.well_token import canonical_well_label as _canonical_well_label, is_well_archive
from util.dir_scan import files_in
from util.schema import (
    DEFAULT_SCHEMA,
    DEFAULT_SEP,
    channel_slot,
    is_nuclear_filename,
    parse_schema,
    validate_schema,
)
from util.zip_append import refuse_if_pending as _refuse_if_appending

# StarDist and csbdeep (which import TensorFlow) are intentionally NOT imported
# here at module level.  They are imported inside _worker_init, after the
# TF_NUM_INTRAOP/INTEROP_THREADS env vars have been set, so TF picks up the
# thread limits before it initialises its internal thread pools.

# ---------------------------------------------------------------------------
# Per-worker StarDist model (loaded once at worker startup, not per image)
# ---------------------------------------------------------------------------

# The Cellpose model cache + segmenters live in Qt-free ``pipeline.cellpose``
# (Torch is imported lazily there), imported inside the one function that uses
# them, so ``pipeline/cellpose.py`` can be physically absent in a StarDist-only
# build (Cellpose profiled out) without breaking this module's import.
# The StarDist segmenters + their per-worker model/FOV state live in the Qt-free
# ``pipeline.stardist`` module (TensorFlow is imported lazily there; the model
# is injected by ``_worker_init`` via ``set_model``); the segmentation dispatch
# below calls them.
import pipeline.field_quality as _field_quality
from pipeline.field_quality import FOCUS_COLUMN
from pipeline.nanowell_parallel import release_cellpose_gpu_cache
from pipeline.shape_features import BORDER_COLUMN, labels_touching_border, qc_shape_keys
import pipeline.stardist as _stardist
import pipeline.suspend as _suspend
from pipeline.parallelism import export_gpu_sharers, plan_parallelism
from pipeline.stardist import (
    _segment_stardist_nuclei,
    _segment_stardist_seeded_watershed_cell,
)

# Segmentation-method groups. StarDist methods need the TF model loaded in
# _worker_init. Cellpose is a *general* segmenter (any channel); the
# 'cellpose_labelfree' preset is the only label-free method (it remaps the
# nuclear slot onto the phase channel in main()). classical_threshold is also a
# general routine (Li threshold + watershed on the chosen channel).
_STARDIST_METHODS = STARDIST_METHODS
_CELLPOSE_METHODS = ("cellpose", "cellpose_labelfree")
_LABELFREE_METHODS = LABELFREE_METHODS              # one definition: util.channel_roles


# ---------------------------------------------------------------------------
# Robust file I/O helpers
#
# Every image that the pipeline writes is later read back by the same worker
# (zip-up, atomic-rename of the staging dir, or downstream tools). Two
# observed failure modes when many tifs are written in quick succession on
# slower / network-backed filesystems:
#
#   1. ``tifffile.imwrite(path)`` returns before the OS has flushed the
#      page cache, so a follow-up ``zipfile.write(path)`` can read a stale
#      / zero-length file or a half-written file and produce a corrupt
#      archive — sometimes manifesting later as ``OSError: Bad file
#      descriptor`` deep in libtiff/libpng C code.
#
#   2. A crash mid-write leaves a partial file on disk; the next run picks
#      it up and fails with cryptic decode errors.
#
# ``_safe_imwrite`` writes to ``__aw_tmp_<stem>.pid<N><ext>``, fsyncs the
# bytes, and then renames atomically. Any caller that subsequently sees
# ``path`` reads either a complete file or no file at all. Likewise
# ``_safe_atomic_write`` wraps the per-well CSV write with the same
# guarantee.
# ---------------------------------------------------------------------------


# Atomic output writers (images / CSVs / overlay) moved to the Qt-free
# ``pipeline.io`` module. Re-exported so the many call sites here (and the
# remote worker) are unchanged. See that module for the implementations + the
# tmp -> fsync -> rename rationale.
from pipeline.io import (
    compress_images_to_zip,
    _safe_atomic_text_write,
    _safe_well,
    write_well_csv,
    incremental_done_fov_keys,
    OutputCapacityMonitor,
    preflight_run_scratch,
    merge_images_into_zip,
    merge_well_records,
    remove_directory,
    publish_scratch_args,
    scratch_base_for,
)
from pipeline.done_groups import withdraw_done_record
from pipeline.fov_checkpoint import (
    _fov_stem,
    _load_fov_checkpoint,
    _save_fov_checkpoint,
    _staging_dir_for,
    prepare_staging_dir, release_staging, sweep_run_scratch, extract_dir_for,
)
from pipeline.settings_record import (
    record_well_settings, refuse_mixed_incremental, well_settings_allow_reuse)
from util.settings_digest import settings_key_for
from pipeline.well_skip import (
    _canonical_force_wells, scope_to_only_wells,
    incremental_for_well as _incremental_for_well,
    replaced_wells_of as _replaced_wells_of,
    finished_output,
)
from pipeline.run_report import (
    begin_page0_reads, clear_run_report, recorded_completeness,
    finalize_run_report, read_run_report_block,
    record_well_completeness, seal_well_complete, withdraw_seal,
)
from pipeline.completeness import record_run_check
from pipeline.sidecar import preserve_existing_user_blocks, check_acquisition_inputs
from pipeline.nanowell_task import (
    confluence_reference_current, hold_dir_for, nanowell_endgame, prepare_nanowell_run, reanchor_only_run,
    reference_well_first, replaced_wells,
)
from pipeline.zip_members import ZipMemberReader


def _report_worker_failure(well_label: str, output_dir: Path | None, exc: BaseException) -> None:
    """Log a worker failure with classification + a pointer to the trace file.

    Generic ``OSError: [Errno 9] Bad file descriptor`` and ``BrokenProcessPool``
    re-raised at the parent's ``future.result()`` call site otherwise look
    identical, even though they mean very different things (an internal error
    vs. the worker process dying outside Python). Spell out the difference and
    point the user at the per-well trace file written by the worker.
    """
    err_dir = (output_dir / "errors") if output_dir is not None else None
    err_hint = f"  (see worker traces in {err_dir})" if err_dir is not None else ""
    cls = type(exc).__name__
    if cls == "BrokenProcessPool":
        log.error(
            "FAILED well %s: worker process died unexpectedly (%s: %s).%s "
            "This typically means the worker was killed by the OS — most "
            "commonly out-of-memory, signal, or a native crash inside a "
            "C extension (StarDist / TF / tifffile). Reduce --workers or "
            "the per-well memory footprint and try again.",
            well_label, cls, exc, err_hint,
        )
        return
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == 9:
        log.error(
            "FAILED well %s: %s — Bad file descriptor (errno 9).%s "
            "If the trace file is empty the worker's stderr was likely "
            "broken before the error site; the per-well trace file is the "
            "authoritative source.",
            well_label, cls, err_hint, exc_info=True,
        )
        return
    log.error("FAILED well %s: %s.%s", well_label, exc, err_hint, exc_info=True)


# The per-well and per-FOV-group failure records, and their retirement once a
# well later completes, live in ``pipeline.error_records``.
from pipeline.error_records import (  # noqa: E402
    begin_run as _begin_error_run,
    write_fov_failure as _dump_fov_failure_trace,
    write_well_failure as _dump_well_failure_trace,
)


def _ensure_stardist_runtime_deps() -> None:
    """
    Fail fast with a clear message when StarDist runtime deps are missing.

    Without this preflight check, missing packages can cause worker startup
    failures that surface only as a generic BrokenProcessPool-style error.
    """
    missing: list[str] = []
    if importlib.util.find_spec("csbdeep") is None:
        missing.append("csbdeep")
    if importlib.util.find_spec("stardist") is None:
        missing.append("stardist")

    if missing:
        deps = ", ".join(missing)
        raise RuntimeError(
            "Missing required StarDist dependency package(s): "
            f"{deps}. Install them in this environment before running Analyze."
        )


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def _ensure_pipeline_io_ready() -> None:
    """Re-bind ``sys.stdout`` / ``sys.stderr`` when the frozen-launcher's
    windowed PyInstaller bootloader leaves one or both set to ``None``.

    The bundled launcher is invoked from the GUI as
    ``subprocess.Popen([sys.executable, "--run-pipeline"],
    stdout=PIPE, stderr=STDOUT, ...)`` (see
    ``services/pipeline_service.spawn_pipeline``). The parent attaches a
    pipe to the child's fd 1, and the child's fd 2 is duped to fd 1 by
    ``stderr=STDOUT``. In source mode both file descriptors carry a
    valid Python text wrapper, so ``logging.basicConfig`` below attaches
    its ``StreamHandler`` to a writable ``sys.stderr`` and every
    ``log.info(...)`` reaches the GUI's progress queue.

    In a frozen windowed (``console=False``) build the PyInstaller
    bootloader still detaches Python from the absent terminal — it
    leaves ``sys.stdout = None`` / ``sys.stderr = None`` even though
    the underlying file descriptors are perfectly fine. The
    ``StreamHandler`` then either binds to ``None`` (every emit raises
    ``AttributeError`` and the message is silently dropped) or stays
    bound to a broken stream. Symptom: the GUI progress bar freezes
    immediately after the pipeline launches and only "thaws" once the
    job finishes by other means.

    This shim restores a working text wrapper around fd 1 / fd 2 when
    needed, so the module-level ``logging.basicConfig`` below picks up
    a valid sink and every subsequent ``log.<level>(...)`` reaches the
    parent's pipe. The mechanism is shared with the ``well_plate_zipper``
    grouping subprocess (which has the identical frozen-windowed stdio
    problem) via :func:`util.frozen_io.ensure_std_streams`.
    """
    from util.frozen_io import ensure_std_streams
    ensure_std_streams()


_ensure_pipeline_io_ready()


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 96-well plate helpers
# ---------------------------------------------------------------------------
#
# The 96-well parser (A1/A01 – H12, rows A-H, columns 1-12) is
# ``util.well_token.canonical_well_label``, imported above as
# ``_canonical_well_label``. The pipeline used to carry its own regex plus an
# is-valid wrapper, validate a name with one and then re-match it with the
# other to build the canonical label. The two agreed on every token except one:
# the canonicaliser strips surrounding whitespace and the pipeline's ``^…$``
# match did not, so a directory or zip named ``"A1 "`` was a well to the
# Analyze-side input resolver and not a well to the pipeline that then
# processed the same folder. One parser, one answer, one parse per name.






# ---------------------------------------------------------------------------
# Zip extraction / compression helpers
#
# ``compress_images_to_zip`` / ``_compress_images_to_zip`` live in
# ``pipeline.io`` beside ``merge_images_into_zip`` and ``_verify_files_complete``,
# which are the same job, and are re-exported at the top of this file. A
# zip-mode well's inputs are not unpacked at all: ``pipeline.zip_members``.
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Filename schema helpers
# ---------------------------------------------------------------------------

# The schema vocabulary and its parser live in ``util.schema`` — the single
# source of truth shared with well_plate_zipper, which reads the same filenames in
# its grouping pre-pass. Re-exported here because the pipeline's own call sites
# and the tests import them from this module.


# ---------------------------------------------------------------------------
# Filename parsing
# ---------------------------------------------------------------------------

def _parse_timepoint_hours(tp: str) -> float:
    """Convert a timepoint string to fractional hours; ``nan`` when unparseable.

    A ``nan``-returning adapter over :func:`util.timepoint.parse_hours`, which
    is the shared implementation and returns ``None``. The ``nan`` sentinel is
    kept because this module's callers are written against it — notably the
    ``h != h`` tests that decide raw-passthrough and sort-last — and because a
    float return keeps ``timepoint_hours`` a float column with no ``None`` to
    special-case on the way into the CSV.

    One consequence worth knowing: the literal token ``"nan"`` parses to
    ``nan`` too, so this return value cannot distinguish "the token said nan"
    from "I could not read the token". Both current callers treat them the
    same, but a new caller that must tell them apart should call
    ``util.timepoint.parse_hours`` and test for ``None``.
    """
    hours = _tp_parse_hours(tp)
    return float("nan") if hours is None else hours


_SHORT_FILENAME_WARNED: set = set()


def _warn_short_filename(stem: str, n_parts: int, n_slots: int, sep: str) -> None:
    """Warn once per filename shape that the schema's FOV slot went unfilled.

    Deduped on the shape (token count), not the filename, so a plate of 600
    files produces one line per naming convention rather than 600.
    """
    key = (n_parts, n_slots, sep)
    if key in _SHORT_FILENAME_WARNED:
        return
    _SHORT_FILENAME_WARNED.add(key)
    log.warning(
        "Filename %r splits into %d %r-separated token(s) but the schema has %d "
        "field(s) — the 'fov' slot is empty, so every row of these wells will be "
        "written with no field-of-view label and their fields will pool into one "
        "downstream. Check --filename_schema / --sep against the actual filenames.",
        stem, n_parts, sep, n_slots,
    )


def parse_filename(
    path: Path | str,
    schema: list[str] | None = None,
    sep: str = DEFAULT_SEP,
) -> dict:
    """
    Decompose a filename into metadata fields using a user-supplied schema.

    Parameters
    ----------
    path   : Path or str — file path or bare stem.
    schema : ordered list of field names from SCHEMA_FIELDS.
             Defaults to the legacy 5-slot convention
             ["experiment", "channel", "well", "fov", "timepoint"].
    sep    : separator character used to split the filename stem.
             Defaults to "_".

    The stem is split on *sep* and each token is assigned to the
    corresponding schema field.  Slots labelled "ignore" are consumed but
    not stored.  If the stem has fewer tokens than schema slots the missing
    fields default to "" (or NaN for timepoint_hours).

    Returns a dict with keys:
        filename, experiment, channel, well, fov,
        timepoint, timepoint_hours
    (always present; empty / NaN when absent from the schema or filename).
    """
    if schema is None:
        schema = parse_schema(DEFAULT_SCHEMA)

    p    = Path(path) if not isinstance(path, Path) else path
    stem = p.stem if p.suffix else str(path)
    parts = stem.split(sep)

    # Build result with all known non-ignore fields defaulted to "".
    result: dict = {
        "filename":        p.name if p.suffix else str(path),
        "experiment":      "",
        "channel":         "",
        "well":            "",
        "fov":             "",
        "timepoint":       "",
        "timepoint_hours": float("nan"),
    }

    # A filename with fewer tokens than the schema has slots leaves the trailing
    # fields empty. That is legitimate for ``timepoint`` (handled below: a
    # single-timepoint dataset often carries no timepoint token) but never for
    # ``fov``: an empty FOV token is written to every row of the well, the
    # viewer maps it onto field "1", and the well's fields silently pool into
    # one — which makes its per-field statistics wrong rather than missing. Say
    # so once per (schema, token-count) shape so a mis-specified schema is
    # visible in the run log instead of surfacing later as a plot with no error
    # bars. Not fatal: the rest of the row is still good data.
    if len(parts) < len(schema) and "fov" in schema:
        fov_slot = schema.index("fov")
        if fov_slot >= len(parts):
            _warn_short_filename(stem, len(parts), len(schema), sep)

    for i, field in enumerate(schema):
        if field in ("ignore", "z"):
            continue
        token = parts[i] if i < len(parts) else ""
        if field == "timepoint":
            result["timepoint"]       = token
            # Empty timepoint slot — common when the schema includes
            # "timepoint" but the dataset is single-timepoint and the
            # filenames don't carry a timepoint token. NaN would
            # propagate into the CSV's timepoint_hours column and
            # break every downstream comparison. Treat as t=0.
            result["timepoint_hours"] = (
                0.0 if not token.strip()
                else _parse_timepoint_hours(token)
            )
        else:
            result[field] = token

    return result

# ---------------------------------------------------------------------------
# Image helpers
# ---------------------------------------------------------------------------

# The one image reader lives beside the writers in ``pipeline.io`` (``load_2d_reduced``, used through
# ``pipeline.zstack_load``); the Playground imports it from there too, so a preview reads a frame as a run does.

# Empty-well (blank) sampling, the two model builders, the per-image lookup and
# the guards live in the Qt-free ``pipeline.empty_well``; this module imports
# what it calls. Callers import them from there.
from pipeline.empty_well import (  # noqa: E402
    GROUPED_BACKGROUND_KEY,
    GROUPED_FLATFIELD_KEY,
    _empty_well_field,
    _empty_well_tp_key,
    build_background_models,
    build_flatfield_models,
    corrections_built,
    plan_blank_groups,
    prepare_models,
    refuse_uncovered_wells,
    shared_kwargs_for_well,
)

# Background-correction math lives in ``pipeline.background`` (a Qt-free
# cohesive module); this module imports what it calls. See that module for the
# implementations.
from pipeline.background import (
    DEFAULT_BACKGROUND_METHOD,
    combined_empty_well_correct,
    subtract_background,
)
def _subtract_background_step(img: np.ndarray, *, radius: int,
                              background_method: str, bg_field, fft_small: float = 0.0,
                              mesh_ratio: float = 3.0, mesh_sigma: float = 3.0,
                              combined_ew: bool = False, ff_field=None, channel: str = "") -> np.ndarray:
    """The background half of per-channel correction, shared by the batch
    pipeline (``process_image_group._correct``) and the interactive Playground.

    In combined empty-well mode this IS the full correction
    ``(raw − B)/(B/mean(B))``; otherwise it is ``subtract_background(method)``.
    Extracted so both call sites run the exact same dispatch — a change to any
    method or to the combined rule affects the pipeline and the Playground
    identically.
    """
    if combined_ew:
        return combined_empty_well_correct(img, bg_field, ff_field, channel)
    return subtract_background(img, radius, background_method, bg_field,
                               fft_small=fft_small, mesh_ratio=mesh_ratio,
                               mesh_sigma=mesh_sigma, channel=channel)


def correct_single_frame(image, *, flatfield_mode: str = "none",
                         background_method: str = "none", radius: int = 50,
                         fft_small: float = 0.0, mesh_ratio: float = 3.0,
                         mesh_sigma: float = 3.0, ff_field=None,
                         bg_field=None) -> np.ndarray:
    """Full flat-field + background correction for ONE raw frame, in the pipeline's
    order (flat-field divide → background subtract), with the combined empty-well
    special case folded in. Mirrors the orchestration of
    ``process_image_group`` so the interactive Playground produces exactly what a
    batch run would bake into the saved image.

    ``ff_field`` / ``bg_field`` are precomputed per-channel fields (None when the
    mode doesn't need them; ``gaussian`` self-estimates from the frame). For the
    combined case (both flat-field and background ``empty_well``), pass the
    additive ``bg_field`` (B) and the mean-1 ``ff_field`` (= B/mean(B)).
    """
    img = np.asarray(image, dtype=np.float32)
    combined_ew = (flatfield_mode == "empty_well" and background_method == "empty_well")
    # Flat-field up front unless folded into the combined step.
    if flatfield_mode and flatfield_mode != "none" and not combined_ew:
        ff = estimate_gaussian_flatfield(img) if flatfield_mode == "gaussian" else ff_field
        img = apply_flatfield(img, ff)
    return _subtract_background_step(
        img, radius=radius, background_method=background_method, bg_field=bg_field,
        fft_small=fft_small, mesh_ratio=mesh_ratio, mesh_sigma=mesh_sigma,
        combined_ew=combined_ew, ff_field=ff_field)


def compute_shape_features(
    labels: np.ndarray,
    selected_keys: list[str] | None,
) -> dict[int, dict[str, float]]:
    """Per-cell morphology features keyed by label id.

    Computes the user-selected shape features (``selected_keys``) **plus** the
    always-on centroids (needed by cell tracking) in a single
    ``skimage.measure.regionprops_table`` pass over the label image — the same
    pass QC debris-removal will reuse. Returns ``{label_id: {shape_col: value}}``
    using the ``shape_`` column names from :mod:`pipeline.shape_features` (the
    Qt-free catalog shared with the viewer). Returns ``{}`` when there are no
    labels. Channel-independent: no intensity image is needed.
    """
    import pipeline.shape_features as sfc
    from skimage.measure import regionprops_table

    props = sfc.regionprops_properties(selected_keys)  # base regionprop names (incl. centroid)
    if not props or labels is None or not np.any(labels):
        return {}
    table = regionprops_table(labels, properties=("label",) + tuple(props))
    return sfc.records_from_table(table, selected_keys)


# ── Quality control: flat-field correction + debris removal ──────────────────

# Flat-field (illumination) estimators live in the Qt-free repo-root
# ``pipeline.flatfield`` module so the pipeline and the GUI share one implementation
# (the GUI recomputes them for the Segmentation tab's flat-field validation
# view). Imported under the original names so the rest of this module is
# unchanged.
from pipeline.flatfield import (
    apply_flatfield, apply_requested_flatfield,
    estimate_gaussian_flatfield,
)


# ---------------------------------------------------------------------------
# Auto-threshold estimation (self-contained — runs without review)
# ---------------------------------------------------------------------------
#
# Walks ``<output_dir>/*_out.zip``, picks the first/middle/last timepoint of
# every well, samples per-cell means (from the ``*_labels`` mask) plus a
# matched random background pixel (from the ``*_tophat`` fluor image) per
# channel, and runs Otsu on the pooled distribution. The thresholds are
# merged into ``pipeline_info.json``'s ``cell_gating.thresh_frac_on`` block
# (preserving any user-set values).
#
# The per-image sampler and timepoint helpers live in
# ``pipeline.auto_threshold`` so the GUI's Cell Gating tab and this pipeline
# run produce identical defaults on the same dataset; the pass that decides
# which estimator applies and writes the result into the sidecar lives in
# ``pipeline.auto_threshold_pass``. Both depend only on ``numpy`` + stdlib so
# the pipeline-only deployment story is preserved.

from pipeline.auto_threshold_pass import (
    run_auto_threshold_pass,
)
from util.aw_safe import swallowed
from pipeline import correction_shortfall
from pipeline.classical_segment import DEFAULT_FOREGROUND, DEFAULT_NUCLEUS_UM, segment_classical
from pipeline.region_areas import compute_region_areas
from pipeline.zstack_quantify import add_intensity_columns, cell_intensity_stats
from pipeline.zstack_volume import (
    VolumeSteps, block_arguments, derive_run_settings, fit_volume_workers, process_volume_group)
from pipeline.smfish_filter import apply_smfish_log
from pipeline.output_images import write_processed_images as _write_processed_images
from pipeline.zstack_load import GroupLoader as _GroupLoader
from pipeline.output_policy import (
    DEFAULT_PHASE_OUTPUT, DEFAULT_TOPHAT_DTYPE, LEGACY_PHASE_OUTPUT,
    LEGACY_TOPHAT_DTYPE,
)


# ---------------------------------------------------------------------------
# Per-image worker (runs in a subprocess)
# ---------------------------------------------------------------------------

# ── process_image_group phases ──────────────────────────────────────────────
# process_image_group() is a thin orchestrator over these five phases (T4). Each
# is a verbatim lift of the corresponding block from the original monolith — the
# leaf work (background subtraction, segmentation, shape/region features, atomic
# image writes) still lives in pipeline.background / _stardist / _cellpose /
# _io and the shape_features helpers; these just group the per-FOV sequencing so
# the orchestrator reads as correct -> segment -> write -> quantify.


def _load_image_group(nuclear_path, fluor_paths, fluor_tokens, open_image=None, z_spec=None, *,
                      nuclear_token="", phase_token=""):
    """Load the nuclear frame + every fluor channel; verify shape consistency.

    Returns ``(nir_raw, fluor_raws, acquisition, ceilings)``. *ceilings* is
    the integer maximum of each input file's stored type — the nuclear frame's
    first, then one per fluor channel, ``None`` for a float input — which the
    writer needs to store a corrected frame back in its input's type
    (:func:`pipeline.output_images.storage_array`). *acquisition* holds the
    two metrics that can only be read **here**, and the two reasons are
    different (*open_image*, when given, turns each path into the file to read —
    a zip-mode well's :meth:`pipeline.zip_members.ZipMemberReader.open`, so the
    paths are only names and nothing was unpacked):

    * ``sat_frac`` needs the camera's integer ceiling, which
      :func:`pipeline.io.load_2d_gray` erases with its unconditional
      ``float32`` cast — so this uses the sibling that hands the ceiling back.
    * ``dyn_range`` needs the frame **before correction**.
      :func:`_correct_image_group` divides by an illumination field and
      subtracts a background, and both reshape the frame's spread, so measured
      afterwards the number would describe the correction as much as the
      acquisition.

    **Focus is deliberately not among them any more.** It used to be, as a
    frame-level statistic that had to be read here for the same reason
    ``dyn_range`` does. It is now measured at each nucleus's own outline
    (:func:`pipeline.field_quality.edge_focus`), which needs the segmentation
    and therefore happens in :func:`_quantify_image_group` — on the
    **corrected** frame the labels were computed from, so the outline the
    estimator reads is the outline that was segmented. The correction
    concern does not transfer: an edge's width is not something a flat-field
    division or a background subtraction changes, which is the same property
    that makes the measurement comparable between plates at all. Clipping is
    the exception and it is upstream of everything here — a flat-topped
    nucleus has a genuinely steeper edge, so a saturated plate reads sharper
    than it is.

    Costed rather than assumed: these two together are well under the ~0.4 s
    the three used to take on a 2048² frame, against several seconds of
    segmentation for the same group. There is no flag to switch them off; a
    quality record that exists only when someone remembered to ask for it is
    not one a plate-wide score can rely on. (The per-cell focus column *does*
    have such a flag, and it is on by default for the same reason —
    ``--no_focus_metric``.)
    """
    log.info("Processing %s  (%d fluor channel(s): %s)",
             nuclear_path.name, len(fluor_paths), ", ".join(fluor_tokens))
    _stardist.set_fov_label(nuclear_path.name)

    _t = time.perf_counter()
    _open = open_image or (lambda p: p)
    loader = _GroupLoader(z_spec, phase_token)
    nuclear = loader.load(_open(nuclear_path), nuclear_token, segmentation=True)
    nir_raw, _ceiling = nuclear.image, nuclear.ceiling
    log.info("  load nuclear: %.1f s  (shape %s)", time.perf_counter() - _t, nir_raw.shape)

    _t = time.perf_counter()
    acquisition = loader.acquisition(nuclear)
    log.info("  field quality: %.1f s  (pre-correction)", time.perf_counter() - _t)

    # Load every fluorescent channel and verify shape consistency.
    fluor_raws: list[np.ndarray] = []
    ceilings: list[float | None] = [_ceiling]
    for i, fp in enumerate(fluor_paths):
        _t = time.perf_counter()
        frame = loader.load(_open(fp), fluor_tokens[i] if i < len(fluor_tokens) else "")
        img, fluor_ceiling = frame.image, frame.ceiling
        ceilings.append(fluor_ceiling)
        if img.shape != nir_raw.shape:
            raise ValueError(
                f"Shape mismatch: nuclear {nir_raw.shape} vs "
                f"{fp.name} {img.shape}"
            )
        fluor_raws.append(img)
        log.info("  load fluor:  %.1f s  %s", time.perf_counter() - _t, fp.name)
    acquisition.update(loader.planes_record())
    _field_quality.note_end_plane(acquisition, loader.spec())
    return nir_raw, fluor_raws, acquisition, ceilings


def _correct_image_group(
    nir_raw, fluor_raws, *, nuclear_path, nuclear_token, fluor_tokens,
    tophat_nir, tophat_radius_nir, tophat_fluor, tophat_radius_fluor,
    fft_small_nir, fft_small_fluor, flatfield_mode, flatfield_models,
    background_method, background_models, smfish_tokens, mesh_ratio, mesh_sigma,
    schema, sep, phase_token="", flatfield_override=None, segmented_tokens=frozenset(),
):
    """Flat-field + per-channel background correction (+ smFISH LoG).

    Returns ``(nir_raw, fluor_raws, nir_corr, fluor_tophat, fluor_corr)``. The first two are the frames flat-fielded (when
    a flat-field was asked for) and not background-subtracted: the watershed's cytoplasm and Cellpose's nuclei channel are
    read from *fluor_raws*, the overlay is drawn on *nir_raw*, so the orchestrator must use these, not the originals. A
    channel whose field is missing or of another shape comes back as it was. In combined empty-well mode the background
    step carries the flat-field, so the corrected images are computed from the unmodified raw frames, not from these; there a
    channel named in *segmented_tokens* (lower case, ``correction_shortfall.segmentation_reads``) that came back without
    its flat-field is recorded as segmentation input. The segmentation channel without its flat-field is, in every mode.

    *phase_token* designates the phase/brightfield channel: that channel skips
    BOTH flat-field and background subtraction, so its ``nir_corr`` /
    ``fluor_tophat`` entry is the untouched original — which the writer then
    saves under the usual ``_tophat`` suffix. Background-correcting a
    phase-contrast image is meaningless (and, in label-free mode, feeds Cellpose
    a raw brightfield image, which is what its model expects).

    *flatfield_override* (token -> field) is a field the caller already has, used in place of the one this would estimate
    or look up for that token. Only a whole-volume run sets it (one field for every plane, ``pipeline.zstack_volume``).
    """
    _ph = str(phase_token or "").strip().lower()

    def _is_phase(token: str) -> bool:
        return bool(_ph) and str(token or "").strip().lower() == _ph
    # ── Flat-field (illumination) + background correction ────────────────────
    # Normal order is flat-field (divide) → background (subtract). The one
    # exception is the proper *combined* empty-well model: when both flat-field
    # and background use the empty well, naive divide-then-subtract mixes scales
    # (the additive field is at raw scale but applied after the rescale). The
    # physically-correct correction is (raw − B)/(B/mean(B)) — subtract the
    # measured additive background B first, then divide by the mean-1 illumination
    # field — which assumes the background tracks the illumination (true for media
    # autofluorescence under uneven excitation). In that case both are folded into
    # one per-channel step below and the standalone flat-field is skipped.
    combined_ew = (flatfield_mode == "empty_well" and background_method == "empty_well")

    # This image group's timepoint, used to pick the per-timepoint empty-well
    # field (background drifts over time). All images in a group share the
    # nuclear frame's fov/timepoint. Falls back to the pooled all-timepoints
    # field via _empty_well_field when this timepoint has no blank frame.
    _grp_tp = _empty_well_tp_key(
        parse_filename(nuclear_path, schema=schema, sep=sep).get("timepoint", ""))

    def _flatfield_for(token: str, img: np.ndarray):
        if flatfield_override is not None and token in flatfield_override:
            return flatfield_override[token]
        if flatfield_mode == "gaussian":
            return estimate_gaussian_flatfield(img)
        return _empty_well_field(flatfield_models, token, _grp_tp)

    def _bg_for(token: str):
        return _empty_well_field(background_models, token, _grp_tp)

    # Flat-field up front for every channel: the frames segmentation and the overlay get. The background step reads them
    # too, except in combined mode, where it divides by the field itself and so must read the unmodified raw frames.
    flat_nir, flat_fluors = nir_raw, fluor_raws
    if flatfield_mode and flatfield_mode != "none":
        _t = time.perf_counter()
        # Skip flat-field on the phase channel so its raw is left untouched.
        if not _is_phase(nuclear_token):
            flat_nir = apply_requested_flatfield(nir_raw, _flatfield_for(nuclear_token, nir_raw), nuclear_token)
        flat_fluors = [
            f if _is_phase(tok) else apply_requested_flatfield(f, _flatfield_for(tok, f), tok)
            for f, tok in zip(fluor_raws, fluor_tokens)
        ]
        log.info("  flatfield:   %.1f s  (mode=%s)", time.perf_counter() - _t, flatfield_mode)
    step_nir, step_fluors = (nir_raw, fluor_raws) if combined_ew else (flat_nir, flat_fluors)
    # What segmentation reads: its own channel in any mode, and in combined mode the frame it reads beside it.
    read = [(nuclear_token, nir_raw, flat_nir, bool(flatfield_mode and flatfield_mode != "none"))]
    read += [(tok, raw, flat, combined_ew and tok.lower() in segmented_tokens)
             for tok, raw, flat in zip(fluor_tokens, fluor_raws, flat_fluors)]
    for tok, raw, flat, asked in read:
        if (asked and not _is_phase(tok) and flat is raw
                and correction_shortfall.note(correction_shortfall.SEGMENTATION_UNFLATFIELDED, tok)):
            log.warning(
                "Segmentation input (%s): no flat-field could be applied to the image of this channel that segmentation "
                "reads, so it is not flat-field corrected. Cell outlines, and so cell counts, areas and every channel's "
                "per-cell values, can differ from a corrected run.", tok)

    # Background subtraction per channel (gated by the top-hat toggle). In
    # combined empty-well mode this step IS the full correction
    # (raw − B)/(B/mean(B)); otherwise it is subtract_background(method) where
    # method ∈ none / top_hat / sliding_disk / empty_well.
    fft_small_fluor = fft_small_fluor if fft_small_fluor is not None else [0] * len(fluor_raws)

    def _correct(img: np.ndarray, token: str, radius: int, enabled: bool,
                 small_px: int = 0, segmentation_input: bool = False) -> np.ndarray:
        # Flat-field is already applied up front (above); this is the background
        # half only, shared verbatim with the interactive Playground via
        # _subtract_background_step.
        if not enabled:
            # In combined mode this step also carries the flat-field, so skipping it leaves that unapplied too. The
            # segmentation channel comes here twice, once for the copy that is segmented (and read for region area and
            # focus) and once, under its entry in *fluor_tokens*, for the copy that is saved and whose intensities are
            # measured: only the second says what the channel's image is.
            if (combined_ew and segmentation_input
                    and correction_shortfall.note(correction_shortfall.SEGMENTATION_INPUT, token)):
                log.warning(
                    "Segmentation input (%s): the background step is disabled for the segmentation channel, and in "
                    "combined empty-well mode it carries the flat-field, so the image segmentation used was neither "
                    "background-subtracted nor flat-field corrected. Cell outlines, and so cell counts, areas and every "
                    "channel's per-cell values, can differ from a corrected run; region area and focus are read from that "
                    "image.", token)
            if (combined_ew and not (segmentation_input and token in fluor_tokens)
                    and correction_shortfall.note(correction_shortfall.FLATFIELD, token)):
                log.warning(
                    "Flat-field (%s): the background step is disabled for this channel, so the combined empty-well "
                    "correction, which carries the flat-field, was not applied — the frame is NOT flat-field "
                    "corrected.", token)
            return img
        return _subtract_background_step(
            img, radius=radius, background_method=background_method,
            bg_field=_bg_for(token), fft_small=small_px,
            mesh_ratio=mesh_ratio, mesh_sigma=mesh_sigma,
            combined_ew=combined_ew,
            ff_field=_flatfield_for(token, img) if combined_ew else None, channel=token)

    _t = time.perf_counter()
    if _is_phase(nuclear_token):
        # Phase channel: no correction — the raw is the output (resaved as-is).
        nir_corr = step_nir
        log.info("  bg_nir:      skipped (phase channel %r — resaving original)",
                 nuclear_token)
    else:
        nir_corr = _correct(step_nir, nuclear_token, tophat_radius_nir, tophat_nir,
                            fft_small_nir, segmentation_input=True)
        log.info("  bg_nir:      %.1f s  (method=%s%s, radius %d, enabled=%s)",
                 time.perf_counter() - _t, background_method,
                 " +combined-empty_well" if combined_ew else "",
                 tophat_radius_nir, tophat_nir)

    fluor_tophat: list[np.ndarray] = []
    for i, (fraw, do_th, radius) in enumerate(
            zip(step_fluors, tophat_fluor, tophat_radius_fluor)):
        _t = time.perf_counter()
        if _is_phase(fluor_tokens[i]):
            # Phase channel: no correction — pass the raw through unchanged.
            fluor_tophat.append(fraw)
            log.info("  bg_%s:  skipped (phase channel — resaving original)",
                     fluor_tokens[i].lower())
            continue
        fc = _correct(fraw, fluor_tokens[i], radius, do_th, fft_small_fluor[i])
        fluor_tophat.append(fc)
        log.info("  bg_%s:  %.1f s  (method=%s, radius %d, enabled=%s)",
                 fluor_tokens[i].lower(), time.perf_counter() - _t,
                 background_method, radius, do_th)

    smfish_set = set(smfish_tokens or [])
    fluor_corr = list(fluor_tophat)
    for i, tok in enumerate(fluor_tokens):
        if tok in smfish_set:
            _t = time.perf_counter()
            fluor_corr[i] = apply_smfish_log(fluor_tophat[i])
            log.info("  smfish_log_%s: %.1f s", tok.lower(), time.perf_counter() - _t)
    return flat_nir, flat_fluors, nir_corr, fluor_tophat, fluor_corr


def _segment_image_group(
    *, segmentation_method, nir_corr, fluor_raws, fluor_tokens, cytoplasm_token,
    tophat_radius_fluor, min_nucleus_area_px, cellpose_model, cellpose_diameter,
    cellpose_flow_threshold, cellpose_cellprob_threshold, cellpose_nuclei_channel, pixel_size_um=None,
    classical_foreground=DEFAULT_FOREGROUND, classical_seeds=None, expected_nucleus_um=DEFAULT_NUCLEUS_UM,
):
    """Dispatch to the configured segmenter -> label image (+ watershed extras).

    Returns ``(labels, nuclear_points, cytoplasm_tophat, cytoplasm_binary_mask,
    seed_nuclei)``; the last four are ``None`` except for seeded-watershed cell.
    """
    _t = time.perf_counter()
    labels: np.ndarray
    nuclear_points: np.ndarray | None = None
    cytoplasm_tophat: np.ndarray | None = None
    cytoplasm_binary_mask: np.ndarray | None = None
    seed_nuclei: np.ndarray | None = None
    if segmentation_method == "stardist_seeded_watershed_cell":
        cyto_idx = _stardist.cytoplasm_index(segmentation_method, cytoplasm_token, fluor_tokens)
        labels, nuclear_points, cytoplasm_tophat, cytoplasm_binary_mask, seed_nuclei = (
            _segment_stardist_seeded_watershed_cell(
                nir_corr=nir_corr,
                cytoplasm_raw=fluor_raws[cyto_idx],
                tophat_radius_fluor=tophat_radius_fluor[cyto_idx],
                min_nucleus_area_px=min_nucleus_area_px,
            )
        )
        log.info(
            "  watershed:   %.1f s  (%d cells detected)",
            time.perf_counter() - _t,
            len(np.unique(labels)) - 1,
        )
    elif segmentation_method in _CELLPOSE_METHODS:
        # General Cellpose segments the chosen Segmentation channel (nir_corr).
        # The 'cellpose_labelfree' preset is identical mechanics: main() already
        # remapped the nuclear slot onto the phase channel, and forces cpsam, so
        # nir_corr is the phase image and the params are the brightfield preset.
        # Deferred import so a StarDist-only build (Cellpose profiled out) can
        # omit pipeline/cellpose.py entirely; the error only surfaces here, when
        # a Cellpose method is actually selected.
        from pipeline.cellpose import _segment_cellpose, nucleus_channel
        nucleus_image = nucleus_channel(cellpose_nuclei_channel, fluor_tokens, fluor_raws)
        labels = _segment_cellpose(
            nir_corr, model_type=cellpose_model, diameter=cellpose_diameter,
            flow_threshold=cellpose_flow_threshold,
            cellprob_threshold=cellpose_cellprob_threshold,
            nucleus_image=nucleus_image,
        )
        log.info("  cellpose:    %.1f s  (%d cells detected; model=%s)",
                 time.perf_counter() - _t, len(np.unique(labels)) - 1, cellpose_model)
    elif segmentation_method == "classical_threshold":
        labels = segment_classical(nir_corr, pixel_size_um, classical_foreground, classical_seeds, expected_nucleus_um)
        log.info("  classical:   %.1f s  (%d objects detected; foreground=%s, seeds=%s)",
                 time.perf_counter() - _t, len(np.unique(labels)) - 1, classical_foreground, classical_seeds)
    else:
        labels = _segment_stardist_nuclei(nir_corr)
        log.info("  stardist:    %.1f s  (%d nuclei detected)",
                 time.perf_counter() - _t, len(np.unique(labels)) - 1)
    return labels, nuclear_points, cytoplasm_tophat, cytoplasm_binary_mask, seed_nuclei


def _quantify_image_group(
    *, labels, fluor_tophat, fluor_tokens, nir_corr, nuclear_path, schema, sep,
    shape_features, measure_focus: bool = True, focus_labels=None,
):
    """Per-nucleus intensity + shape/region quantification -> record dicts."""
    # Quantify each nucleus across all fluorescent channels.
    meta    = parse_filename(nuclear_path, schema=schema, sep=sep)
    nuc_ids = np.unique(labels)
    nuc_ids = nuc_ids[nuc_ids != 0]
    if len(nuc_ids) == 0:
        log.info("  quantify:    0.0 s  (0 nuclei)")
        return []

    _t = time.perf_counter()
    records: list[dict] = []
    idx = np.asarray(nuc_ids, dtype=np.int32)
    # Quantification is always computed from top-hat corrected fluorescence images. smFISH LoG outputs are only
    # produced as optional intermediates.
    area, fluor_stats = cell_intensity_stats(labels, idx, fluor_tophat, fluor_tokens)

    # Per-cell morphology (selected shape features + always-on centroids), one
    # regionprops pass over the label image. Channel-independent → emitted with
    # a shape_ prefix, merged into each cell record by nucleus id.
    # ``solidity`` is always included (even if unselected) so the post-run QC
    # debris gate (review/features/qc) can be edited without re-segmenting;
    # area is already emitted as the base ``area_px`` column.
    shape_by_id = compute_shape_features(labels, qc_shape_keys(shape_features))

    # Per-cell bright-region area (always emitted) so the post-run QC gate can
    # reject debris that StarDist shattered into many small cells — a size gate
    # on this region area catches the blob that per-cell size misses.
    region_by_id = compute_region_areas(nir_corr, labels)
    # Cells the field of view cuts (imclearborder's rule); always emitted.
    border_ids = labels_touching_border(labels)

    # Per-cell focus (always emitted), measured at each nucleus's own outline
    # on ``nir_corr``, the frame that outline was segmented from: a transition
    # WIDTH in pixels, comparable between cells, fields, wells and plates, and
    # moved much only by clipping (``field_quality.edge_focus``'s table). Under
    # seeded watershed ``labels`` are cell outlines found on the cytoplasm
    # frame, where the nuclear frame has no edge, so *focus_labels* carries the
    # seed nuclei under the cells' ids and the outline read is still a nucleus's.
    # Off leaves the column out of the record entirely rather than filling it
    # with a placeholder: a run that did not measure focus and a run that
    # measured it and found nothing must not produce the same CSV.
    focus_by_id = (_field_quality.cell_focus_by_label(
        nir_corr, labels if focus_labels is None else focus_labels) if measure_focus else {})

    for i, nid in enumerate(nuc_ids):
        rec: dict = {
            **meta,
            "nucleus_id": int(nid),
            "area_px":    int(area[i]),
        }
        add_intensity_columns(rec, i, fluor_stats)
        rec.update(shape_by_id.get(int(nid), {}))
        rec["qc_region_area"] = float(region_by_id.get(int(nid), float("nan")))
        rec[BORDER_COLUMN] = int(int(nid) in border_ids)
        # Absent rather than 0.0 where the outline could not be measured: a
        # cell nobody could measure and a cell measured and found soft are
        # different facts, and pandas reads the empty CSV field as NaN, which
        # every reader already treats as "no verdict".
        if measure_focus:
            _focus = focus_by_id.get(int(nid))
            rec[FOCUS_COLUMN] = None if _focus is None else float(_focus)
        records.append(rec)
    log.info("  quantify:    %.1f s  (%d nuclei)", time.perf_counter() - _t, len(records))

    return records


def process_image_group(
    nuclear_path: Path,
    fluor_paths: list[Path],
    fluor_tokens: list[str],
    output_dir: Path,
    nuclear_token: str,
    tophat_nir: bool,
    tophat_radius_nir: int,
    tophat_fluor: list[bool],
    tophat_radius_fluor: list[int],
    fft_small_nir: int = 0,
    fft_small_fluor: list[int] | None = None,
    mesh_ratio: float = 3.0,
    mesh_sigma: float = 3.0,
    save_tophat_images: bool = True,
    schema: list[str] | None = None,
    sep: str = DEFAULT_SEP,
    smfish_tokens: list[str] | None = None,
    segmentation_method: str = DEFAULT_SEGMENTATION_METHOD,
    cytoplasm_token: str = "",
    min_nucleus_area_px: int = 50,
    shape_features: list[str] | None = None,
    flatfield_mode: str = "none",
    flatfield_models: dict | None = None,
    background_method: str = DEFAULT_BACKGROUND_METHOD,
    background_models: dict | None = None,
    qc_remove_debris: bool = False,
    measure_focus: bool = True,
    cellpose_diameter: float = 0.0,
    cellpose_model: str = "cpsam",
    cellpose_flow_threshold: float = 0.4,
    cellpose_cellprob_threshold: float = 0.0,
    cellpose_nuclei_channel: str = "",
    phase_token: str = "",
    phase_output: str = DEFAULT_PHASE_OUTPUT,
    tophat_dtype: str = DEFAULT_TOPHAT_DTYPE,
    open_image=None,
    z_spec=None,
    volume_plan=None,
    pixel_size_um=None,
    classical_foreground=DEFAULT_FOREGROUND,
    classical_seeds=None,
    expected_nucleus_um=DEFAULT_NUCLEUS_UM,
) -> tuple[list[dict], dict]:
    """
    Process one nuclear image together with an arbitrary number of fluorescent
    channel images.

    Returns ``(records, quality)`` — the per-nucleus measurement dicts, and the
    one field-quality mapping for this FOV-group keyed by
    :data:`pipeline.field_quality.METRIC_KEYS` plus the ``fov`` / ``timepoint``
    that address it. Every metric may be ``None``: a value that could not be
    computed is absent rather than zero, because a zero stored where nothing
    was measured is a measurement the plate-wide score would then believe.

    *fluor_paths*        : one Path per fluorescent channel (same order as
                           *fluor_tokens*).
    *fluor_tokens*       : channel token strings (e.g. ["GFP", "mCherry"]).
    *tophat_fluor*       : per-channel top-hat enable flags.
    *tophat_radius_fluor*: per-channel top-hat radii.
    *phase_token*        : if set, the channel with this token (nuclear or one
                           of the fluor channels) skips ALL background correction;
                           under *phase_output* ``reference`` no ``_tophat`` is
                           written for it, ``copy`` resaves the original.
    *tophat_dtype*       : ``source`` stores each ``_tophat`` in its input's
                           integer type where that is lossless up to rounding.
    *open_image*         : path -> file to read; a zip-mode well reads its
                           members in place (``pipeline.zip_members``).
    *pixel_size_um*      : the dataset's XY pixel size, which the classical segmenter converts its seed spacing and smoothing with
                           (``None``: 5 pixels and no smoothing); a volume group takes its own from *volume_plan*.
    *classical_foreground*: the classical segmenter's foreground method (``pipeline.classical_segment.FOREGROUND_METHODS``);
                           *classical_seeds*: its seed rule (``SEED_METHODS``; ``None`` is the default for the pixel size);
    *expected_nucleus_um*: the nucleus diameter the ``h_maxima`` seed depth scales with.
    *z_spec*             : the run's ``ZSpec``; every input frame is reduced by it (``pipeline.zstack_load``); a
                           ``volume`` handling hands the group to ``pipeline.zstack_volume`` with *volume_plan*.

    Output CSV columns for each fluor channel are prefixed with the lower-cased
    token, e.g. "gfp_total_intensity", "mcherry_mean_intensity".
    """
    if z_spec is not None and z_spec.handling == "volume":
        return process_volume_group(
            VolumeSteps(_correct_image_group, _segment_image_group, parse_filename,
                        lambda path: _stardist.set_fov_label(path.name)),
            nuclear_path=nuclear_path, fluor_paths=fluor_paths, fluor_tokens=fluor_tokens,
            nuclear_token=nuclear_token, z_spec=z_spec, open_image=open_image, volume_plan=volume_plan,
            schema=schema, sep=sep, output_dir=output_dir, segmentation_method=segmentation_method,
            cytoplasm_token=cytoplasm_token, min_nucleus_area_px=min_nucleus_area_px, cellpose_model=cellpose_model,
            cellpose_diameter=cellpose_diameter, cellpose_flow_threshold=cellpose_flow_threshold,
            cellpose_cellprob_threshold=cellpose_cellprob_threshold,
            cellpose_nuclei_channel=cellpose_nuclei_channel, classical_foreground=classical_foreground,
            classical_seeds=classical_seeds, expected_nucleus_um=expected_nucleus_um, tophat_nir=tophat_nir,
            tophat_radius_nir=tophat_radius_nir, tophat_fluor=tophat_fluor, tophat_radius_fluor=tophat_radius_fluor,
            fft_small_nir=fft_small_nir, fft_small_fluor=fft_small_fluor, mesh_ratio=mesh_ratio,
            mesh_sigma=mesh_sigma, flatfield_mode=flatfield_mode, flatfield_models=flatfield_models,
            background_method=background_method, background_models=background_models, smfish_tokens=smfish_tokens,
            phase_token=phase_token, shape_features=shape_features, measure_focus=measure_focus,
            save_tophat_images=save_tophat_images, phase_output=phase_output, tophat_dtype=tophat_dtype)
    nir_raw, fluor_raws, acquisition, ceilings = _load_image_group(
        nuclear_path, fluor_paths, fluor_tokens, open_image, z_spec,
        nuclear_token=nuclear_token, phase_token=phase_token)

    nir_raw, fluor_raws, nir_corr, fluor_tophat, fluor_corr = _correct_image_group(
        nir_raw, fluor_raws, nuclear_path=nuclear_path, nuclear_token=nuclear_token,
        fluor_tokens=fluor_tokens, tophat_nir=tophat_nir,
        tophat_radius_nir=tophat_radius_nir, tophat_fluor=tophat_fluor,
        tophat_radius_fluor=tophat_radius_fluor, fft_small_nir=fft_small_nir,
        fft_small_fluor=fft_small_fluor, flatfield_mode=flatfield_mode,
        flatfield_models=flatfield_models, background_method=background_method,
        background_models=background_models, smfish_tokens=smfish_tokens,
        mesh_ratio=mesh_ratio, mesh_sigma=mesh_sigma, schema=schema, sep=sep,
        phase_token=phase_token,
        segmented_tokens=correction_shortfall.segmentation_reads(
            segmentation_method, cytoplasm_token, cellpose_nuclei_channel),
    )

    labels, nuclear_points, cytoplasm_tophat, cytoplasm_binary_mask, seed_nuclei = (
        _segment_image_group(
            segmentation_method=segmentation_method, nir_corr=nir_corr,
            fluor_raws=fluor_raws, fluor_tokens=fluor_tokens,
            cytoplasm_token=cytoplasm_token, tophat_radius_fluor=tophat_radius_fluor,
            min_nucleus_area_px=min_nucleus_area_px, cellpose_model=cellpose_model,
            cellpose_diameter=cellpose_diameter,
            cellpose_flow_threshold=cellpose_flow_threshold,
            cellpose_cellprob_threshold=cellpose_cellprob_threshold,
            cellpose_nuclei_channel=cellpose_nuclei_channel, pixel_size_um=pixel_size_um,
            classical_foreground=classical_foreground, classical_seeds=classical_seeds,
            expected_nucleus_um=expected_nucleus_um,
        )
    )

    # QC debris gating is NON-DESTRUCTIVE: every segmented cell is kept and
    # quantified rather than zeroed out of the mask (which used to delete the
    # cells' rows entirely). The size/solidity thresholds are recorded in
    # pipeline_info.json (qc_options) and applied as a reversible per-cell flag
    # in the Review QC view, where they can be edited without re-segmenting and
    # compose with manual curation. ``shape_solidity`` is emitted unconditionally
    # below so that gate is editable post-run. See review/features/qc/.
    if qc_remove_debris:
        log.info("  debris:      gating deferred to Review QC layer "
                 "(non-destructive; thresholds recorded in pipeline_info)")

    smfish_set = set(smfish_tokens or [])
    _write_processed_images(
        save_tophat_images=save_tophat_images, nuclear_path=nuclear_path,
        fluor_paths=fluor_paths, fluor_tokens=fluor_tokens, output_dir=output_dir,
        nir_raw=nir_raw, nir_corr=nir_corr, fluor_tophat=fluor_tophat,
        fluor_corr=fluor_corr, smfish_set=smfish_set,
        segmentation_method=segmentation_method, nuclear_points=nuclear_points,
        cytoplasm_tophat=cytoplasm_tophat,
        cytoplasm_binary_mask=cytoplasm_binary_mask, labels=labels,
        background_method=background_method, nuclear_token=nuclear_token,
        phase_token=phase_token, phase_output=phase_output,
        tophat_dtype=tophat_dtype, nuclear_ceiling=ceilings[0],
        fluor_ceilings=ceilings[1:],
    )

    records = _quantify_image_group(
        labels=labels, fluor_tophat=fluor_tophat, fluor_tokens=fluor_tokens,
        nir_corr=nir_corr, nuclear_path=nuclear_path, schema=schema, sep=sep,
        shape_features=shape_features, measure_focus=measure_focus, focus_labels=seed_nuclei,
    )
    parsed = parse_filename(nuclear_path, schema=schema, sep=sep)
    return records, _field_quality.group_record(
        acquisition=acquisition,
        labels=labels,
        corrected_image=nir_corr,
        areas=_field_quality.record_areas(records),
        cell_focus=([r.get(FOCUS_COLUMN) for r in records]
                    if measure_focus else None),
        fov=parsed.get("fov", ""),
        timepoint=parsed.get("timepoint", ""),
        seeds_outside_mask=_stardist.seeds_outside_mask(nuclear_points, cytoplasm_binary_mask),
    )


# ---------------------------------------------------------------------------
# Directory scan
# ---------------------------------------------------------------------------

# The one definition of "would the pipeline group this file as input?" —
# shared with the remote upload planner, which decides from the same
# question which members survive a rewritten archive. See util/image_exts.
_GROUP_IMAGE_EXTS = set(GROUP_IMAGE_EXTS)


# The two classifiers live in util.schema so the tracking step, which may not import this module, asks the same
# question; these names stay for the positional calls below.
_grouping_channel_idx = channel_slot
_is_nuclear_filename = is_nuclear_filename


def _derive_fluor_filename(
    name: str, stem: str, suffix: str, nuclear_token: str, fluor_token: str,
    channel_idx: int | None, sep: str,
) -> str:
    """Derive one fluor channel's *filename* from a nuclear name (audit A1);
    ``""`` if the channel slot is out of range. Shared by both scanners."""
    if channel_idx is not None:
        parts = stem.split(sep)
        if channel_idx >= len(parts):
            return ""
        parts[channel_idx] = fluor_token
        return sep.join(parts) + suffix
    return name.replace(nuclear_token, fluor_token)


def _collect_image_groups(
    entries,
    *,
    nuclear_token: str,
    fluor_tokens: list[str],
    channel_idx: int | None,
    sep: str,
    exists,
    on_missing_fluor,
):
    """Core nuclear+fluor grouping shared by the dir and zip scanners (audit A1
    — segmentation depends on both parsing identically).

    *entries* is ``[(name, ctx)]`` — ``name`` the parseable basename, ``ctx``
    opaque per-caller state (nuclear ``Path`` for dir, ``None`` for zip).
    ``exists(ctx, fluor_name)`` tests presence; missing fluors go to
    ``on_missing_fluor(fluor_name)``. Returns ``(groups, incomplete)`` =
    ``([(name, ctx, [fluor_name...])], [(name, ctx)])``.
    """
    groups: list = []
    incomplete: list = []
    for name, ctx in entries:
        p = Path(name)
        stem, suffix = p.stem, p.suffix
        if not _is_nuclear_filename(name, stem, nuclear_token, channel_idx, sep):
            continue
        fluor_names = [
            _derive_fluor_filename(name, stem, suffix, nuclear_token, tok, channel_idx, sep)
            for tok in fluor_tokens
        ]
        if any(not fn for fn in fluor_names):
            incomplete.append((name, ctx))
            continue
        missing = [fn for fn in fluor_names if not exists(ctx, fn)]
        if missing:
            incomplete.append((name, ctx))
            for fn in missing:
                on_missing_fluor(fn)
            continue
        groups.append((name, ctx, fluor_names))
    return groups, incomplete


def find_image_groups_in_zip(
    zip_path: Path,
    nuclear_token: str,
    fluor_tokens: list[str],
    dest_dir: Path,
    schema: list[str] | None = None,
    sep: str = DEFAULT_SEP,
) -> tuple[list[tuple[Path, list[Path]]], set[str]]:
    """
    Discover complete image groups from filenames inside *zip_path*.

    Returns:
      - groups as paths rooted at *dest_dir* (where selected members are later extracted)
      - set of base member names that must be extracted to satisfy those groups
    """
    if schema is None:
        schema = parse_schema(DEFAULT_SCHEMA)
    channel_idx = _grouping_channel_idx(schema)

    by_name: set[str] = set()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            base = Path(member.filename).name
            if not base or base.startswith("."):
                continue
            if Path(base).suffix.lower() not in _GROUP_IMAGE_EXTS:
                continue
            if base in by_name:
                log.warning(
                    "Zip %s contains duplicate basename '%s'; using first occurrence.",
                    zip_path.name,
                    base,
                )
                continue
            by_name.add(base)

    grp, incomplete = _collect_image_groups(
        [(base, None) for base in sorted(by_name)],
        nuclear_token=nuclear_token, fluor_tokens=fluor_tokens,
        channel_idx=channel_idx, sep=sep,
        exists=lambda _ctx, fn: fn in by_name,
        on_missing_fluor=lambda fn: log.warning(
            "  missing fluor file in zip %s: %s", zip_path.name, fn),
    )

    groups: list[tuple[Path, list[Path]]] = []
    needed_members: set[str] = set()
    for base, _ctx, fluor_names in grp:
        needed_members.add(base)
        needed_members.update(fluor_names)
        groups.append((dest_dir / base, [dest_dir / fn for fn in fluor_names]))

    if incomplete:
        log.warning(
            "%d nuclear file(s) skipped in %s due to missing fluorescent channel(s).",
            len(incomplete),
            zip_path.name,
        )

    log.info(
        "Found %d image group(s) in %s  (%d fluor channel(s): %s)",
        len(groups), zip_path.name, len(fluor_tokens), ", ".join(fluor_tokens),
    )
    return groups, needed_members


# Backward-compatible alias kept for any external callers.
# ---------------------------------------------------------------------------
# CSV writer
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# Worker initialiser
# ---------------------------------------------------------------------------

# The pretrained-weights cache, its cross-process download lock and the
# pkg_resources shim live in ``pipeline.stardist_cache`` — one job, and this
# file is at its line budget. This module imports the two it calls; everything
# else, ``services/frame_preview`` included, reaches them there.
from pipeline.stardist_cache import (  # noqa: E402
    _ensure_pkg_resources_shim,
    _load_stardist_pretrained,
)


def _worker_init(force_cpu: bool = False, threads_per_worker: int = 0,
                 segmentation_method: str = DEFAULT_SEGMENTATION_METHOD,
                 stardist_params: dict | None = None) -> None:
    """
    Called once in each worker process before any image pairs are processed.

    *force_cpu*          When True, forces StarDist onto CPU regardless of
                         platform.  When False, the effective device is chosen
                         automatically:
                           macOS  -> Metal GPU via tensorflow-metal if installed,
                                     otherwise CPU.
                           Other  -> CPU only (CUDA available if a CUDA-enabled
                                     TF build is installed and force_cpu=False).
    *threads_per_worker* CPU threads per worker for TF/BLAS inference.
    *stardist_params*    Keyword dict for :class:`pipeline.stardist.StarDistParams`
                         (prob/nms thresholds + the tiling cap). None = defaults.

    Platform logic
    --------------
    On macOS, tensorflow-metal registers Metal as a GPU device automatically.
    Calling tf.config.set_visible_devices([], "GPU") disables Metal too (not
    just CUDA) so we must NOT call it on macOS unless --cpu_only is set.
    On all other platforms we default to CPU to avoid unexpected CUDA usage.
    """
    import sys as _sys
    from pipeline.suspend import exit_with_parent as _exit_with_parent, install_handlers as _install_suspend
    _exit_with_parent()         # a killed run must not leave its workers behind
    _install_suspend()          # a group signal reaches every worker
    os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"

    # Determine effective device policy before any TF import.
    _on_mac        = _sys.platform == "darwin"
    _effective_cpu = force_cpu or (not _on_mac)

    if threads_per_worker > 0:
        # Pin CPU thread pools before any library imports.
        t = str(threads_per_worker)
        os.environ["OMP_NUM_THREADS"]        = t
        os.environ["OPENBLAS_NUM_THREADS"]   = t
        os.environ["MKL_NUM_THREADS"]        = t
        os.environ["NUMEXPR_NUM_THREADS"]    = t
        os.environ["TF_NUM_INTRAOP_THREADS"] = t
        os.environ["TF_NUM_INTEROP_THREADS"] = t

    from pipeline.worker_env import raise_open_file_limit
    raise_open_file_limit()         # macOS's 256 is exceeded by TF + StarDist + tifffile on a large well

    # Restore stdout/stderr before configuring logging — the worker may
    # have inherited a windowed-PyInstaller-bootloader-detached
    # sys.stdout / sys.stderr (see ``_ensure_pipeline_io_ready`` for the
    # full rationale). Otherwise ``logging.basicConfig`` binds its
    # StreamHandler to ``None`` and every log line vanishes.
    _ensure_pipeline_io_ready()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  [worker %(process)d]  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # Belt-and-braces: even after the shim above, an existing handler
    # bound to ``None`` (from ``logging.basicConfig`` having run at
    # module import before we got a chance to repair sys.stderr) needs
    # to be repointed at the live stream so the worker's logs actually
    # reach the parent's pipe.
    try:
        import sys as _sys2
        if _sys2.stderr is not None and not getattr(_sys2.stderr, "closed", False):
            _sys2.stderr.write("")
            _sys2.stderr.flush()
        else:
            raise OSError("sys.stderr is None or closed")
    except (OSError, AttributeError):
        try:
            import os as _os2
            _os2.dup2(1, 2)
            _sys2.stderr = _sys2.stdout
            for _h in list(logging.getLogger().handlers):
                if isinstance(_h, logging.StreamHandler):
                    _h.stream = _sys2.stdout
        except Exception:
            swallowed()  # was: pass (silent except)

    # ── Device note for logging ────────────────────────────────────────────────
    if force_cpu:
        device_note = "CPU-only (--cpu_only)"
    elif _on_mac:
        device_note = "Metal GPU (macOS) if tensorflow-metal installed, else CPU"
    else:
        device_note = "CPU-only (non-macOS default)"
    thr_note = (f"{threads_per_worker} TF thread(s)" if threads_per_worker > 0
                else "TF default threads")

    # Install the per-run StarDist settings (detection thresholds + the tiling
    # cap) before any predict.
    _stardist.set_params(_stardist.StarDistParams(**(stardist_params or {})))

    # Label-free methods (cellpose / classical_threshold) don't use the StarDist
    # TF model — skip the (heavy, network-touching) load entirely. Cellpose
    # lazy-loads its torch model on first use; classical needs none.
    if segmentation_method not in _STARDIST_METHODS:
        # The device note above is TensorFlow's, for StarDist, and --cpu_only is StarDist's switch only: a remote
        # host's cpu_only is written from its login node's TensorFlow, so it read "CPU-only (--cpu_only)" on a GPU
        # node whose Cellpose ran on the GPU. Cellpose chooses its own device (pipeline.cellpose._cellpose_device)
        # and logs it when its model loads, so this line names no device for it.
        if segmentation_method in _CELLPOSE_METHODS:
            log.info("Worker %d ready (label-free '%s'; Cellpose loads on first use and logs the device it runs on; "
                     "StarDist not loaded, so --cpu_only does not apply).", os.getpid(), segmentation_method)
        else:
            log.info("Worker %d ready (label-free '%s'; no segmentation model to load).",
                     os.getpid(), segmentation_method)
        return

    log.info("Worker %d loading StarDist (%s, %s).", os.getpid(), device_note, thr_note)

    # Import StarDist and its TF dependency HERE, after env vars are set.
    # This is the first point in the worker where TF is allowed to initialise.
    # stardist's bioimageio_utils imports ``pkg_resources``, which was
    # removed from setuptools >= 80 / Python 3.12+. Install a tiny shim
    # backed by importlib.metadata before stardist loads so the worker
    # doesn't crash with ``ModuleNotFoundError: pkg_resources``.
    _ensure_pkg_resources_shim()
    # Frozen builds only: silence harmless-for-inference TF summary / AutoGraph
    # noise before TF is first imported (see pipeline.stardist for the details).
    _stardist.quiet_frozen_tf_logging()
    from csbdeep.utils import normalize as _normalize   # noqa: F401 — triggers TF init
    from stardist.models import StarDist2D as _StarDist2D

    # Disable GPU on non-Mac platforms (or when --cpu_only is set).
    # On macOS we leave GPU visible so tensorflow-metal can use Metal.
    if _effective_cpu:
        import tensorflow as tf
        tf.config.set_visible_devices([], "GPU")

    _t0 = time.perf_counter()
    # from_pretrained downloads the model weights via urllib if they are not
    # already cached locally (~/.keras/models/).  On machines where the SSL
    # certificate store cannot be verified (e.g. corporate proxies, some HPC
    # clusters) this raises an SSL error.  The override below disables
    # certificate verification for this one call only; the original context
    # factory is restored immediately in the finally block so no other network
    # code in the worker is affected. _load_stardist_pretrained additionally
    # recovers from a truncated cache left by an interrupted earlier run (it
    # purges the corrupt weights and re-downloads once).
    import ssl as _ssl
    _orig_ssl_ctx = _ssl._create_default_https_context
    _ssl._create_default_https_context = _ssl._create_unverified_context
    try:
        _stardist.set_model(_load_stardist_pretrained(_StarDist2D, "2D_versatile_fluo"))
    finally:
        _ssl._create_default_https_context = _orig_ssl_ctx
    log.info("Worker %d model loaded in %.1f s.", os.getpid(), time.perf_counter() - _t0)

# ---------------------------------------------------------------------------
# Well-level task functions (run inside worker processes)
# ---------------------------------------------------------------------------

# Consecutive OSErrors that mean the storage is gone rather than flaky.
# _safe_imwrite already retried each write five times, so three groups = 15 tries.
_MAX_CONSECUTIVE_IO_FAILURES = 3


# ── Per-FOV checkpoint helpers ──────────────────────────────────────────────
#
# A worker killed mid-well should pick up where it left off rather than redoing
# every FOV. After each FOV finishes (records computed, QC TIFs written) the
# worker writes <tmp_images>/.fov_<stem>.records.json atomically, then touches
# <tmp_images>/.fov_<stem>.done — the marker last, so a half-written records
# file never reads as done. On startup the worker scans <tmp_images> for valid
# pairs and loads those FOVs from disk instead of reprocessing them; records
# with no marker are redone and orphan __aw_tmp_* files deleted. A successful
# end-of-well removes the whole dir in the usual finally-block: checkpoints are
# transient and never survive a well that finished. Recovery cost for a killed
# run drops from "redo every FOV in the well" to "redo the in-flight FOV".

# Schema version stored in each records.json. Bumped if the records dict
# layout changes — older checkpoints with a different version are discarded
# on load so a freshly-built pipeline never reads stale records that would
# poison the per-well CSV.


def _prune_scratch_files(tmp_images: Path) -> None:
    """Remove ``__aw_tmp_*`` partials from a previous killed run.

    These come from ``_safe_imwrite`` writes that didn't complete. The
    zip step already filters them out, but leaving them on disk wastes
    space and can confuse a human inspecting the checkpoint state.
    """
    if not tmp_images.is_dir():
        return
    for p in tmp_images.iterdir():
        if p.name.startswith("__aw_tmp_"):
            try:
                p.unlink()
            except OSError:
                swallowed("could not remove a leftover temp file from the staging dir")


def _process_groups_in_worker(
    groups: list[tuple[Path, list[Path]]],
    shared_kwargs: dict,
    well_label: str,
    fov_threads: int = 1,
    errors_dir: Path | None = None,
    settings_key: str = "",
    measured_of: int | None = None,
    open_image=None,
    finished: list | None = None,
) -> tuple[list[dict], list[str], str, tuple[str, ...]]:
    """
    Process all image groups for one well within a single worker process.

    Each group is (nuclear_path, [fluor_path, ...]).  StarDist is already
    loaded by _worker_init, so the model is reused across every group.

    *fov_threads* controls concurrent FOV processing via ThreadPoolExecutor.
    fov_threads=1 (default) is safe for any backend; >1 benefits multi-core CPU.
    *open_image* reaches :func:`process_image_group` (zip mode reads in place).
    *finished*, when given, gains ``(nuclear file name, cell count)`` for each
    group taken to the end — processed now or resumed from its checkpoint, never
    one that failed: what ``pipeline.done_groups`` records as done.

    *errors_dir* is the persistent dataset output dir (NOT the ``tmp_images``
    staging dir); a per-FOV-group failure trace is written under
    ``<errors_dir>/errors/`` so "why did this timepoint fail?" has a durable
    answer even when the live log is muted. When None, no trace file is written.
    It is also where this well's field-quality record is dropped, for the same
    reason: the staging directory is deleted when the well finishes, and the
    record has to outlive it to be collected into ``pipeline_info.json``.

    Returns ``(records, failed, aborted_reason, not_attempted)``: the measured
    cells of every group that succeeded, the nuclear file names of the groups
    that raised, why the well stopped attempting groups (``""`` when it did
    not), and the nuclear file names of the groups it skipped for that reason.

    v5.2.0: each FOV that completes successfully is persisted as a small
    JSON checkpoint inside ``output_dir`` (the well's ``tmp_images``).
    A subsequent invocation against the same partly-finished well loads
    those checkpoints and skips the corresponding FOVs entirely.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed as _as_completed

    fov_threads = shared_kwargs.pop("_fov_threads", fov_threads)
    fov_threads = max(1, min(fov_threads, len(groups), os.cpu_count() or 1))
    kwargs = {k: v for k, v in shared_kwargs.items() if not k.startswith("_")}
    tmp_images: Path = kwargs["output_dir"]
    _prune_scratch_files(tmp_images)

    all_records: list[dict] = []
    failed:      list[str]  = []
    finished = [] if finished is None else finished

    def _record_fov_failure(nuclear_path: Path, exc: BaseException) -> None:
        """Persist a per-FOV traceback + log it as an error the GUI surfaces."""
        trace_path = None
        if errors_dir is not None:
            trace_path = _dump_fov_failure_trace(
                errors_dir, well_label, _fov_stem(nuclear_path), exc)
        # Include the exception TYPE so the one-liner is self-explanatory and
        # classify_log_line tags it ERROR (and point at the persisted trace).
        log.error(
            "FAILED %s (%s: %s); FOV trace -> %s",
            nuclear_path.name, type(exc).__name__, exc,
            trace_path if trace_path is not None else "<unwritable>",
            exc_info=True,
        )
        failed.append(nuclear_path.name)
    # Per-well FOV-group progress, tagged with the well so the GUI can attribute
    # it correctly even when several wells process in parallel. One "image group"
    # = one FOV × timepoint.
    _fov_total = len(groups)
    _fov_done = 0
    log.info("Well %s — %d FOV-group(s)", well_label, _fov_total)

    #: One field-quality mapping per FOV-group that produced one, in whatever
    #: order the groups finished. Written to the well's record at the end
    #: against ``len(groups)``, so a well that failed, aborted or was suspended
    #: part way declares the shortfall rather than presenting what it did
    #: measure as the whole well.
    quality_fields: list[dict] = []

    def _run_group(nuclear_path: Path, fluor_paths: list[Path]) -> list[dict]:
        _t0 = time.perf_counter()
        recs, quality = correction_shortfall.recording(
            lambda: process_image_group(nuclear_path, fluor_paths, open_image=open_image, **kwargs))
        log.info("FOV %s processed in %.1f s (%d nuclei)",
                 nuclear_path.name, time.perf_counter() - _t0, len(recs))
        for r in recs:
            r["well"] = well_label
        # Persist this FOV's records so a kill before end-of-well
        # doesn't lose the work. The marker write is the last step in
        # _save_fov_checkpoint so a half-written records.json never
        # appears "done" to the next invocation.
        try:
            _save_fov_checkpoint(tmp_images, _fov_stem(nuclear_path), recs,
                                 settings_key, quality=quality)
        except OSError as ckpt_exc:
            log.warning(
                "FOV %s — could not write checkpoint (%s); FOV will be "
                "reprocessed on restart.", nuclear_path.name, ckpt_exc,
            )
        _note_quality(quality)
        finished.append((nuclear_path.name, len(recs)))
        return recs

    def _note_quality(quality: dict | None) -> None:
        """Keep one FOV-group's quality, from whichever thread produced it.

        ``list.append`` is atomic under the GIL and the FOV-group pool is a
        ``ThreadPoolExecutor`` in this same process, so no lock is needed —
        and the order does not matter, because every entry addresses itself
        with its own ``fov`` / ``timepoint``.
        """
        if quality:
            quality_fields.append(dict(quality))

    def _process_or_resume(
        nuclear_path: Path, fluor_paths: list[Path],
    ) -> list[dict]:
        """Load cached records if a checkpoint exists, else process the
        FOV from scratch."""
        fov_id = _fov_stem(nuclear_path)
        cached = _load_fov_checkpoint(tmp_images, fov_id, settings_key)
        if cached is not None:
            records, quality = cached
            log.info(
                "FOV %s — resumed from checkpoint (%d records)",
                nuclear_path.name, len(records),
            )
            # The checkpoint carries this group's quality precisely so a
            # resumed well is measured as completely as one that ran straight
            # through. Without it every resumed FOV would be a hole in the
            # block, and a plate resumed once would be scored against a subset
            # chosen by wherever the previous run happened to be killed.
            _note_quality(quality)
            finished.append((nuclear_path.name, len(records)))
            return records
        return _run_group(nuclear_path, fluor_paths)

    # Storage that has run out does not recover mid-well. Without this a full
    # scratch volume is rediscovered once per FOV-group — every remaining group
    # fails the same way, each writing a traceback, and the run spends hours
    # producing complete-looking output for wells it has already gutted.
    _consecutive_io_failures = 0
    aborted_reason = ""
    #: Groups the abort skipped. Kept apart from `failed` because they are not
    #: the same thing and the difference is what a user acts on: a failed group
    #: has a traceback in `errors/` and a cause; a skipped one was never
    #: attempted and has neither. Appending them to `failed` made the PARTIAL
    #: warning name twenty casualties and point at three tracebacks.
    not_attempted: list[str] = []

    def _note_failure(exc: BaseException) -> bool:
        """Count a failure; True when the well should stop attempting groups."""
        nonlocal _consecutive_io_failures, aborted_reason
        _consecutive_io_failures = (
            _consecutive_io_failures + 1 if isinstance(exc, OSError) else 0)
        if _consecutive_io_failures < _MAX_CONSECUTIVE_IO_FAILURES:
            return False
        aborted_reason = (
            f"{_consecutive_io_failures} consecutive I/O failures — the storage "
            f"this well writes to is not usable")
        return True

    if fov_threads == 1 or len(groups) == 1:
        for nuclear_path, fluor_paths in groups:
            if _suspend.is_suspended():
                break            # not attempted is not the same as failed
            if aborted_reason:
                not_attempted.append(nuclear_path.name)
                continue
            try:
                all_records.extend(_process_or_resume(nuclear_path, fluor_paths))
                _consecutive_io_failures = 0
            except Exception as exc:
                _record_fov_failure(nuclear_path, exc)
                if _note_failure(exc):
                    log.error(
                        "Well %s — ABORTING after %s. The remaining FOV-group(s) "
                        "are not attempted; re-run with --incremental once the "
                        "storage problem is fixed.", well_label, aborted_reason,
                    )
            _fov_done += 1
            log.info("Well %s — FOV %d/%d done", well_label, _fov_done, _fov_total)
    else:
        _abort_logged = False
        with ThreadPoolExecutor(max_workers=fov_threads) as tex:
            future_map = {
                tex.submit(_process_or_resume, nuc, fluors): nuc
                for nuc, fluors in groups if not _suspend.is_suspended()
            }
            for fut in _as_completed(future_map):
                nuclear_path = future_map[fut]
                try:
                    all_records.extend(fut.result())
                    _consecutive_io_failures = 0
                except Exception as exc:
                    _record_fov_failure(nuclear_path, exc)
                    if _note_failure(exc) and not _abort_logged:
                        _abort_logged = True
                        log.error(
                            "Well %s — storage failure: %s. The in-flight "
                            "FOV-group(s) will finish or fail on their own; "
                            "re-run with --incremental once it is fixed.",
                            well_label, aborted_reason,
                        )
                _fov_done += 1
                log.info("Well %s — FOV %d/%d done", well_label, _fov_done, _fov_total)

    if failed:
        # The well still writes a CSV + out.zip from the FOV-groups that DID
        # succeed, so it will look complete on the plate map. Shout that the
        # output is partial and name the casualties, otherwise a per-FOV failure
        # (e.g. a transient write error) silently drops FOV-groups from the well.
        # A plain re-run SKIPS this well (its CSV/zip exist); use --incremental to
        # reprocess only the missing FOV-groups (they are absent from the CSV
        # done-set) or --force to redo the whole well.
        _err_hint = (
            f" Per-FOV tracebacks in {errors_dir / 'errors'}."
            if errors_dir is not None else ""
        )
        log.warning(
            "Well %s — PARTIAL: %d of %d FOV-group(s) FAILED (%s). The per-well "
            "CSV / out.zip cover only the %d successful FOV-group(s). Re-run with "
            "--incremental to recover the missing ones.%s",
            well_label, len(failed), _fov_total, ", ".join(failed),
            _fov_total - len(failed) - len(not_attempted), _err_hint,
        )

    if not_attempted:
        # Said separately, because "failed" and "never tried" send a reader to
        # different places. These have no traceback in errors/ and never will.
        log.warning(
            "Well %s — NOT ATTEMPTED: %d FOV-group(s) were skipped after the "
            "well aborted (%s): %s. There is no per-FOV traceback for these — "
            "the reason is the abort itself.",
            well_label, len(not_attempted), aborted_reason,
            ", ".join(not_attempted),
        )

    # A suspend breaks the loop without a word, and the well then writes its
    # CSV and prints "done." like a whole one: say it is partial, and why.
    _left = _fov_total - _fov_done - len(not_attempted)
    if _left > 0 and _fov_done and _suspend.is_suspended():
        log.warning("Well %s — SUSPENDED part way: %d of %d FOV-group(s) not "
                    "reached; resuming processes them.", well_label, _left, _fov_total)

    # The well's quality record, against the number of FOV-groups the well
    # HAS rather than the number that produced a measurement. A well that
    # failed, aborted, or was suspended part way is then visibly partial in
    # the artifact itself, which is what stops a plate-wide robust z being
    # computed over a biased subset and reported as though it covered the
    # plate. Best-effort: the writer swallows OSError and returns None,
    # because a run that cannot write its own bookkeeping must still produce
    # data.
    # ``errors_dir`` is the persistent dataset output directory, despite its
    # name (its docstring says so, and the per-FOV traces are only one thing it
    # is used for). That is where the quality drop belongs: ``output_dir`` in
    # *kwargs* is this well's staging directory, which the end-of-well cleanup
    # deletes. None means the caller had no dataset directory to give, so there
    # is nowhere to record and nothing to record it against.
    if errors_dir is not None:
        _field_quality.write_well_field_quality(
            errors_dir, well_label, fields=quality_fields,
            measured_of=_fov_total if measured_of is None else measured_of)

    return all_records, failed, aborted_reason, tuple(not_attempted)


def _well_not_started_for_suspend(well_label: str) -> bool:
    """Whether a suspend arrived before this well began; if so, leave it untouched.

    The orchestrator cancels the wells it has not handed out, but a process
    pool's call queue already holds a few more than it has workers, and those
    cannot be cancelled. Each one used to start after the suspend, take the
    FOV-group loop's first ``is_suspended()`` break, and then go through the
    whole end-of-well path with nothing to show for it: no CSV, an empty
    ``<well>_out.zip``, a completeness record, and ``Well X — done.`` A remote
    run's Fetcher reads that line as "this well has output to fetch", so the
    missing CSV then failed the run's verification — a suspended plate
    reported as a broken one. A well that never started must look exactly like
    one the orchestrator cancelled: absent.
    """
    if not _suspend.is_suspended():
        return False
    log.info("Well %s — not started (the run is suspending).", well_label)
    return True


def _suspended_before_any_group(well_label: str, records, failed) -> bool:
    """Whether a suspend landed after this well began but before it did any work.

    The task's entry check (:func:`_well_not_started_for_suspend`) covers a
    well that begins after the request; this covers one that began just before
    it and took the group loop's first ``is_suspended()`` break while its
    archive was still being extracted or its groups found. Such a well has
    nothing to write, and must not say ``— done.``: a remote Fetcher reads that
    line as a CSV to fetch, and its absence failed the suspended run's
    verification. A well whose attempted groups all produced no cells also
    lands here, and is simply recomputed by the resume.
    """
    if records or failed or not _suspend.is_suspended():
        return False
    log.info("Well %s — not started (the run suspended before its first "
             "field).", well_label)
    return True


def process_well_zip_task(
    well_label: str,
    zip_path: Path,
    output_dir: Path,
    shared_kwargs_template: dict,
    nuclear_token: str,
    fluor_tokens: list[str],
    csv_prefix: str,
    schema: list[str] | None = None,
    sep: str = DEFAULT_SEP,
    incremental: bool = False,
    incremental_prior_dir: Path | None = None,
    settings_key: str = "",
    force: bool = False,
) -> tuple[list[dict], list[str]]:
    """
    Top-level picklable task: full lifecycle for one zipped well.

    Runs inside a worker process (StarDist already loaded by _worker_init).
    1. Discover complete image groups from zip member names, then extract only
       required channel files to a temporary directory.
    2. Discover image groups (nuclear + all fluor channels) and process them.
    3. Write the per-well CSV.
    4. Compress output images to <output_dir>/<well>_out.zip.
    5. Remove temporary directories.

    When *incremental* is set and a prior per-well CSV exists, only the
    FOV-groups whose ``(fov, timepoint)`` is not already in that CSV are
    processed, and the new rows / images are merged into the existing CSV and
    ``<well>_out.zip`` (rather than overwritten). A new well — no prior CSV —
    processes fully. *incremental_prior_dir* is where the prior CSV is read from
    (defaults to *output_dir*; remote runs point it at the uploaded sidecar).

    Returns (records, failed_names).
    """
    if schema is None:
        schema = parse_schema(DEFAULT_SCHEMA)
    if _well_not_started_for_suspend(well_label):
        return [], []
    log.info("Well %s — starting (pid %d)", well_label, os.getpid())
    tmp_extract = extract_dir_for(output_dir, well_label)
    tmp_images  = _staging_dir_for(output_dir, well_label, settings_key)
    if force:
        # `--force` means recompute this well, and that has to include the
        # per-FOV checkpoints: the task took no `force` parameter at all, so
        # ticking Force re-ran the well and still resumed the old records —
        # change a threshold, tick Force, get byte-identical numbers.
        remove_directory(tmp_images)

    # tmp_extract is always per-run scratch: extraction can re-derive
    # itself from the source zip in seconds, no checkpoint value.
    if tmp_extract.exists():
        log.warning("Well %s: removing stale tmp dir %s", well_label, tmp_extract.name)
        remove_directory(tmp_extract)

    prepare_staging_dir(tmp_images, well_label)
    begin_page0_reads()

    try:
        try:
            if shared_kwargs_template.get("_nanowell"):
                from pipeline.nanowell_task import run_zip_task
                return run_zip_task(well_label, zip_path, output_dir, shared_kwargs_template, nuclear_token,
                                    fluor_tokens, csv_prefix, schema, sep, settings_key,
                                    grouper=find_image_groups_in_zip, parse=parse_filename,
                                    incremental=incremental, incremental_prior_dir=incremental_prior_dir,
                                    scratch=tmp_extract, staging=tmp_images)
            tmp_images.mkdir(parents=True,  exist_ok=True)

            # The groups' paths sit under tmp_extract as names only: nothing is
            # unpacked there, each field reads its members from the archive in
            # place when it runs (pipeline.zip_members says why).
            groups, _members = find_image_groups_in_zip(
                zip_path,
                nuclear_token,
                fluor_tokens,
                tmp_extract,
                schema=schema,
                sep=sep,
            )
            if not groups:
                log.warning("Well %s: no image groups found in %s.", well_label, zip_path.name)
                record_well_completeness(output_dir, well_label, 0, None, [])
                return [], []

            # How many FOV-groups this well's INPUT holds — captured before the
            # incremental filter narrows ``groups`` to the ones still missing,
            # because the completeness record compares the well's output against
            # its input, not against whatever this particular run attempted.
            groups_in_input = len(groups)
            safe_well = _safe_well(well_label)
            csv_path  = output_dir / f"{csv_prefix}_{safe_well}.csv"
            out_zip   = output_dir / f"{well_label}_out.zip"

            if incremental:
                prior = incremental_prior_dir or output_dir
                # An incremental run reuses per-FOV work, so it needs the same
                # settings check the plain skip does — otherwise changing the
                # segmenter left every already-covered (fov, timepoint) in the
                # done-set and the well logged "up to date (no new FOVs)".
                if not well_settings_allow_reuse(prior, well_label, settings_key):
                    log.info(
                        "Well %s — the recorded settings differ from this "
                        "run's; recomputing every FOV-group.", well_label)
                    prior = None
                # The CSV's groups and the well's record of finished ones (pipeline.done_groups);
                # a well written before that record → the CSV and, for a lost CSV /
                # remote-only materialise, the keys recovered from its output images.
                done, csv_done = ((set(), False) if prior is None else
                                  incremental_done_fov_keys(
                                      prior, well_label, csv_prefix=csv_prefix,
                                      safe_well=safe_well, schema=schema,
                                      sep=sep, settings_key=settings_key))
                if done and not csv_done:
                    log.info("Well %s — no prior CSV; recovered %d done FOV-group(s) "
                             "from processed outputs.", well_label, len(done))
                if done:
                    new_groups = []
                    for nuc, fl in groups:
                        meta = parse_filename(nuc, schema=schema, sep=sep)
                        if (meta["fov"], meta["timepoint"]) not in done:
                            new_groups.append((nuc, fl))
                    if not new_groups:
                        log.info("Well %s — up to date (no new FOVs).", well_label)
                        return [], []
                    log.info("Well %s — merging %d new FOV(s).", well_label, len(new_groups))
                    groups = new_groups
                # else: no prior CSV or out.zip → new well → process all (full).

            kwargs = {**shared_kwargs_template, "output_dir": tmp_images}
            done_kw = dict(processed=[], schema=schema, sep=sep, settings_key=settings_key, incremental=incremental)
            with ZipMemberReader(zip_path) as members:
                records, failed, aborted_reason, not_attempted = _process_groups_in_worker(
                    groups, kwargs, well_label, errors_dir=output_dir,
                    settings_key=settings_key, open_image=members.open, finished=done_kw["processed"],
                    measured_of=groups_in_input if incremental else None)
            if _suspended_before_any_group(well_label, records, failed):
                return [], []
            withdraw_seal(output_dir, well_label)    # before the CSV / out.zip rewrite; raises if it cannot
            if not incremental:
                withdraw_done_record(output_dir, well_label)    # a whole-well rewrite starts its record again

            if incremental:
                if records:
                    added = merge_well_records(csv_path, records)
                    log.info("Well %-12s -> %s  (+%d row(s), merged)",
                             well_label, csv_path.name, added)
                else:
                    log.warning("Well %s: no records produced; CSV not updated.", well_label)
                record_well_completeness(
                    output_dir, well_label, groups_in_input, csv_path, failed,
                    aborted_reason=aborted_reason,
                    not_attempted=not_attempted, **done_kw)
                n_compressed = merge_images_into_zip(out_zip, tmp_images)
                log.info("Well %s: merged %d new image(s) -> %s",
                         well_label, n_compressed, out_zip.name)
            else:
                if records:
                    write_well_csv(records, csv_path)
                    log.info("Well %-12s -> %s  (%d rows)", well_label, csv_path.name, len(records))
                else:
                    log.warning("Well %s: no records produced; CSV not written.", well_label)
                record_well_completeness(
                    output_dir, well_label, groups_in_input, csv_path, failed,
                    aborted_reason=aborted_reason,
                    not_attempted=not_attempted, **done_kw)

                n_compressed = compress_images_to_zip(tmp_images, out_zip)
                log.info("Well %s: %d image(s) -> %s", well_label, n_compressed, out_zip.name)
                correction_shortfall.mark_flatfielded_well(output_dir, well_label, csv_path, records, failed)

            # Tracked before the seal (a suspend can cut it off); a well with no cell has nothing to link.
            if records:
                status = track_finished_well(
                    well=well_label, in_zip=zip_path, out_zip=out_zip, output_dir=output_dir,
                    options=shared_kwargs_template.get("_track"), log=log)
                if status == "suspended":
                    return records, failed
            # Mark the well as functionally complete *before* the
            # finally-block cleanup. On slow / unreliable storage (NAS,
            # network mounts) the subsequent ``remove_directory`` calls
            # can hang for minutes, which used to delay the well_done
            # event the GUI reads from "temporary directories removed".
            # All user-facing artefacts (CSV + out_zip) are already
            # written at this point, so the well *is* done — the
            # cleanup is internal housekeeping.
            # Here, and not in the parent's result loop: see
            # `record_well_settings` on why the caller has to be past every
            # short circuit and after both artefacts are written.
            record_well_settings(output_dir, well_label, settings_key)
            seal_well_complete(output_dir, well_label, rewritten=not incremental)
            log.info("Well %s — done.", well_label)
            return records, failed
        except BaseException as exc:
            trace_path = _dump_well_failure_trace(output_dir, well_label, exc)
            if trace_path is not None:
                log.error(
                    "Well %s failed (%s: %s); worker trace written to %s",
                    well_label, type(exc).__name__, exc, trace_path,
                    exc_info=True,
                )
            else:
                log.error(
                    "Well %s failed (%s: %s); could not write worker trace file",
                    well_label, type(exc).__name__, exc,
                    exc_info=True,
                )
            raise

    finally:
        remove_directory(tmp_extract)
        release_staging(output_dir, well_label, tmp_images,      # kept when a suspend left the well part way
                        tracked=shared_kwargs_template.get("_track") is not None)
        log.info("Well %s — temporary directories removed.", well_label)
        release_cellpose_gpu_cache()


# ---------------------------------------------------------------------------
# Skip-detection helpers
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Zip-aware orchestration
# ---------------------------------------------------------------------------

def _run_well_worker_pool(
    *,
    items: list[tuple[str, Path]],
    output_dir: Path,
    settings_key: str = "",
    workers: int,
    force: bool,
    incremental: bool,
    force_cpu: bool,
    threads_per_worker: int,
    shared_kwargs_template: dict,
    mode_label: str,
    stale_sweep,
    output_exists,
    submit_task,
    force_wells=None,
    on_skipped: Callable[[list[str]], None] | None = None,
) -> None:
    """Shared per-well ``ProcessPoolExecutor`` driver for the zip / folder modes
    (audit A10 — both hand-rolled the identical skip / dispatch / collect / log
    scaffolding). The mode-specific bits are callables: *stale_sweep(output_dir)*,
    *output_exists(well_label) -> bool*, and *submit_task(executor, well_label,
    path) -> Future* (the future resolves to ``(records, failed)``). *on_skipped*
    is given the labels of the wells skipped as already complete, once, when there
    are any.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    stale_sweep(output_dir)

    # Skip already-complete wells unless --force. In --incremental mode nothing
    # is skipped up front: every well is routed to the task, which decides
    # new-well / merge-new-FOVs / up-to-date per well.
    skipped: list[str] = []
    to_process: list[tuple[str, Path]] = []
    forced = _canonical_force_wells(force_wells)
    for well_label, path in items:
        if (not force and not incremental
                and _canonical_well_label(well_label) not in forced
                and output_exists(well_label)):
            log.info(
                "SKIP well %s — output already exists. Use --force to reprocess.",
                well_label,
            )
            skipped.append(well_label)
        else:
            to_process.append((well_label, path))

    n_skipped = len(skipped)
    if skipped and on_skipped is not None:
        on_skipped(skipped)

    if not to_process:
        log.info("All wells already complete.")
        log.info("%s mode complete. %d skipped.", mode_label, n_skipped)
        return []

    # Only the StarDist methods need csbdeep / stardist importable. Cellpose and
    # classical_threshold runs must not be blocked by a preflight for a
    # segmenter they never load — on a machine without the StarDist stack, an
    # unconditional check fails the run outright.
    if shared_kwargs_template.get(
            "segmentation_method", DEFAULT_SEGMENTATION_METHOD) in _STARDIST_METHODS:
        _ensure_stardist_runtime_deps()

    if incremental:
        log.info("Incremental: %d well(s) total — merging only new FOV-groups.",
                 len(to_process))
    log.info("%s mode: %d well(s) to process, %d worker(s).", mode_label, len(to_process), workers)

    # A running COUNT of per-cell records, not the records. Each well writes its
    # own CSV inside its worker, so the parent needs only the total for the
    # summary line below; accumulating the full list held every cell dict of the
    # plate in the long-lived parent just to call len() on it — tens of millions
    # of ~KB dicts, the tens-of-GB "the run eats all my RAM" leak.
    total_nuclei = 0
    # Two DISTINCT failure classes, kept apart so the summary isn't misleading:
    # wells_failed_entirely — the worker raised, so the well wrote nothing and is
    # absent from the plate map. partial_wells{well -> failed FOV-group names} —
    # the well wrote a CSV + out.zip from its successful groups, so it reads as
    # complete on the plate map while missing the groups listed. Flattened into
    # one list they reported per-FOV failure names as "wells failed", which is
    # how a run with 12 bad groups across two otherwise-complete wells claimed
    # "12 well(s)/pair(s) failed" while those wells looked done.
    wells_failed_entirely: list[str] = []
    partial_wells: dict[str, list[str]] = {}
    # Per-well results accumulate on the output volume for the whole plate, so
    # the run can start with room and end without it. Measured per completed
    # well and projected forward, which warns while there is still space to act.
    capacity = OutputCapacityMonitor(output_dir, len(to_process), log=log)

    with _well_pool(workers, force_cpu, threads_per_worker, shared_kwargs_template) as executor:
        future_to_well = {
            submit_task(executor, well_label, path): well_label
            for well_label, path in to_process
        }
        pending = set(future_to_well)
        for future in as_completed(future_to_well):
            pending.discard(future)
            well_label = future_to_well[future]
            if future.cancelled():
                continue                    # never started; suspend took it
            try:
                records, failed = future.result()
                total_nuclei += len(records)
                if failed:
                    partial_wells[well_label] = list(failed)
            except Exception as exc:
                _report_worker_failure(well_label, output_dir, exc)
                wells_failed_entirely.append(well_label)
            capacity.well_done()
            if _suspend.is_suspended():
                # Wells not yet started are dropped rather than each spinning up
                # a worker only to find the flag set. They are simply absent from
                # the output, which is what the completeness record already means.
                for f in pending:
                    f.cancel()

    n_partial_fovs = sum(len(v) for v in partial_wells.values())
    # Wells the exit code must flag: those with no output PLUS those with partial
    # output (deduped, order-stable). A partially-complete well is still a
    # failure for exit purposes — data is missing — so the remote layer must not
    # treat the run as clean success (audit E5).
    affected_wells: list[str] = list(wells_failed_entirely)
    affected_wells += [w for w in partial_wells if w not in wells_failed_entirely]

    log.info("=" * 60)
    log.info("%s mode complete.", mode_label)
    log.info(
        "Total wells : %d  |  processed : %d  |  skipped : %d  |  nuclei : %d  |  "
        "wells failed (no output) : %d  |  wells partial : %d  |  "
        "FOV-groups failed : %d",
        len(items), len(to_process), n_skipped, total_nuclei,
        len(wells_failed_entirely), len(partial_wells), n_partial_fovs,
    )
    if wells_failed_entirely:
        log.warning("Wells that failed entirely (no output written):")
        for name in wells_failed_entirely:
            log.warning("  %s", name)
    if partial_wells:
        log.warning(
            "Wells with PARTIAL output (marked partial on the plate map, missing "
            "the FOV-group(s) below — re-run with --incremental to recover):"
        )
        for name, fovs in partial_wells.items():
            log.warning("  %s — %d failed FOV-group(s): %s",
                        name, len(fovs), ", ".join(fovs))
    # Not a partial well and not a reason to exit non-zero: the well's measurements are whole, and re-running it with
    # --incremental would track nothing more. Read from the records on disk for every well in the folder, not only the
    # wells this run processed: a field an earlier run left untracked is still untracked in the dataset the user holds,
    # and an --incremental run that processed other wells must not read as though the dataset were fully tracked.
    if shared_kwargs_template.get("_track") is not None:
        not_tracked = untracked_field_lines(output_dir)
        if not_tracked:
            log.warning("Wells with fields not tracked (their measurements are complete; each field's reason is in brackets):")
            for line in not_tracked:
                log.warning("  %s", line)
    # Surfaced to main() so a run with per-well failures sets a non-zero exit
    # code — otherwise an all-failed run exits 0 and the remote layer treats it
    # as success and cleans up the inputs (audit E5).
    return affected_wells




def _well_pool(workers: int, force_cpu: bool, threads_per_worker: int, shared_kwargs_template: dict):
    """The per-well worker pool: spawned processes, each set up by :func:`_worker_init` for the run's segmenter.
    The wells' own pass and the nanowell re-anchoring pass (``nanowell_task.reanchor_plate``) both run on one."""
    return ProcessPoolExecutor(
        max_workers=workers, mp_context=mp.get_context("spawn"), initializer=_worker_init,
        initargs=(force_cpu, threads_per_worker,
                  shared_kwargs_template.get("segmentation_method", DEFAULT_SEGMENTATION_METHOD),
                  dict(shared_kwargs_template.get("_stardist_params") or {})))


def process_well_zips(
    input_dir: Path,
    output_dir: Path,
    well_zips: list[tuple[str, Path]],
    shared_kwargs_template: dict,
    nuclear_token: str,
    fluor_tokens: list[str],
    workers: int,
    csv_prefix: str,
    force: bool = False,
    force_wells: set[str] | None = None,
    incremental: bool = False,
    incremental_prior_dir: Path | None = None,
    force_cpu: bool = False,
    threads_per_worker: int = 0,
    schema: list[str] | None = None,
    sep: str = DEFAULT_SEP,
    settings_key: str = "",
    reanchor_only: bool = False,
    prior_records: dict | None = None,
    page0=None,
) -> list[str]:
    """
    Dispatch one worker process per well zip — none with *reanchor_only*, a batched nanowell run's final pass,
    whose wells were computed by their batches (``nanowell_task.reanchor_only_run``).

    Each worker: extracts its zip, processes all image pairs sequentially
    (StarDist loaded once), writes the CSV, compresses QC images, and cleans up.
    Up to *workers* wells are processed in parallel.

    With *incremental* (and not *force*), wells that already have output are NOT
    skipped — they are routed to the task, which processes only their new
    FOV-groups and merges the result. New wells process fully; truly-unchanged
    wells return a cheap "up to date" no-op.
    """
    if reanchor_only:
        log.info("Re-anchoring only: %d held well zip(s), none processed.", len(well_zips))
        return []
    if schema is None:
        schema = parse_schema(DEFAULT_SCHEMA)

    forced = _canonical_force_wells(force_wells)

    def _submit(executor, well_label, zip_path):
        return executor.submit(
            process_well_zip_task,
            well_label, zip_path, output_dir,
            shared_kwargs_for_well(shared_kwargs_template, well_label),
            nuclear_token, fluor_tokens, csv_prefix, schema, sep,
            _incremental_for_well(incremental, well_label, forced),
            incremental_prior_dir,
            settings_key,
            force or _canonical_well_label(well_label) in forced,
        )

    # A nanowell run's empty reference well goes first: every other well's confluence is read against it.
    first, rest = reference_well_first(shared_kwargs_template, well_zips, output_dir)
    def _say_untracked(skipped: list[str]) -> None:
        # A skipped well never reaches the tracking step, which follows a well's analysis.
        untracked = wells_without_tracks(output_dir, skipped)
        if untracked:
            log.info("Tracking: %d well(s) are already analysed and will not be tracked. To track them, choose Redo it "
                     "under If a well already has output, or name them under Force these wells.", len(untracked))

    pool = partial(
        _run_well_worker_pool, output_dir=output_dir, workers=workers,
        on_skipped=_say_untracked if shared_kwargs_template.get("_track") is not None else None,
        settings_key=settings_key,
        force=force, force_wells=forced, incremental=incremental, force_cpu=force_cpu,
        threads_per_worker=threads_per_worker,
        shared_kwargs_template=shared_kwargs_template, mode_label="Zip",
        # Zip staging (extract + images) lives under the scratch base.
        stale_sweep=lambda out: sweep_run_scratch(out, settings_key, extra_extract=True),
        # File existence alone answered "already done" whatever the run was configured to compute, and whether or not
        # the well had finished: a changed segmenter kept the old numbers, a well wound down part way kept its partial
        # ones (`well_skip.finished_output`); a nanowell well read against another reference, its stale confluence.
        output_exists=lambda well: (finished_output(output_dir, well, csv_prefix, settings_key, records=prior_records,
                                                    page0=page0)
                                    and confluence_reference_current(output_dir, well, shared_kwargs_template)),
        submit_task=_submit,
    )
    return [*pool(items=first), *(pool(items=rest) if rest else [])] if first else pool(items=well_zips)


# ---------------------------------------------------------------------------
# pipeline_info.json sidecar
#
# This file is the contract between the analysis pipeline and the
# well-viewer / image-resolver consumers. It is written exclusively by
# this script — see ``main()`` — so that a successful run always pairs
# its outputs with the metadata describing how they were produced.
# ---------------------------------------------------------------------------

PIPELINE_INFO_FILENAME = "pipeline_info.json"
# Sidecar schema version. v1 = pre-feature (label-free seg / QC / shape features);
# v2 = may carry shape_features / qc_options / phase_token / phase_output /
# tophat_dtype (a missing phase_output reads as "copy"). Readers default a
# missing value to 1 (see review/domain/viewer_state.read_pipeline_info).
PIPELINE_INFO_SCHEMA_VERSION = 2


def _pipeline_info_jsonable(value):
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _pipeline_info_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_pipeline_info_jsonable(v) for v in value]
    return value




def _collect_image_stems(input_dir: Path) -> set[str]:
    """Every input image's stem, for the sidecar's timepoint and FOV lists.

    Read from the well archives — the run's one input layout. Reads
    `util.image_exts` rather than a fourth spelling of the extension set: a
    `.tif`-only test made a PNG plate publish an empty `available_timepoints`
    and an empty `available_fovs`, which Review then reads as a plate with no
    timepoints at all.

    `is_run_input_member` rather than a bare suffix test, for the same reason
    the disk pre-flight needs it: an AppleDouble twin has an image suffix, and
    its stem (`._Plate_A01_F1_T1`) parses to a different well and fov than the
    file it shadows.
    """
    stems: set[str] = set()
    try:
        archives = [p for p in files_in(input_dir) if is_well_archive(p)]
    except OSError:
        archives = []
    for z in archives:
        try:
            with zipfile.ZipFile(z, "r") as zf:
                for member in zf.namelist():
                    if not is_run_input_member(member):
                        continue
                    stems.add(Path(member).stem)
        except Exception:
            swallowed()  # silent except
            continue
    return stems


def _collect_available_schema_values(
    input_dir: Path,
    *,
    filename_schema: str,
    filename_sep: str,
    field_name: str,
    sort_key,
) -> list[str]:
    fields = [f.strip().lower() for f in filename_schema.split(":")]
    try:
        field_idx = fields.index(field_name)
    except ValueError:
        return []
    values: set[str] = set()
    for stem in _collect_image_stems(input_dir):
        parts = stem.split(filename_sep)
        if 0 <= field_idx < len(parts):
            tok = str(parts[field_idx]).strip()
            if tok:
                values.add(tok)
    return sorted(values, key=sort_key)


def _collect_available_timepoints(
    input_dir: Path,
    *,
    filename_schema: str,
    filename_sep: str,
) -> list[str]:
    # Shared with the viewer and the remote runner so a dropdown, a plot axis
    # and this listing cannot order the same tokens differently.
    _sort_key = _tp_sort_key
    return _collect_available_schema_values(
        input_dir,
        filename_schema=filename_schema,
        filename_sep=filename_sep,
        field_name="timepoint",
        sort_key=_sort_key,
    )


def _collect_available_fovs(
    input_dir: Path,
    *,
    filename_schema: str,
    filename_sep: str,
) -> list[str]:
    return _collect_available_schema_values(
        input_dir,
        filename_schema=filename_schema,
        filename_sep=filename_sep,
        field_name="fov",
        sort_key=_fov_sort_key,
    )


def write_pipeline_info(
    output_dir: Path,
    *,
    input_dir: Path,
    filename_schema: str,
    filename_sep: str,
    nuclear_token: str,
    fluor_tokens: list[str],
    smfish_tokens: list[str],
    segmentation_method: str,
    cytoplasm_token: str,
    min_nucleus_area_px: int,
    shape_features: list[str] | None = None,
    qc_options: dict | None = None,
    phase_token: str = "",
    execution_options: dict | None = None,
    phase_output: str = LEGACY_PHASE_OUTPUT,
    tophat_dtype: str = LEGACY_TOPHAT_DTYPE,
    tracking: dict | None = None,       # the C11 block, see pipeline.tracking_launch
    classical_seeding: dict | None = None,   # ClassicalSeeding.record(): the classical segmenter's seed spacing and smoothing
    background_radius: dict | None = None,   # resolve_background_radius(): the radii used and whether they were scaled
) -> Path:
    """Serialize the run metadata sidecar to ``<output_dir>/pipeline_info.json``."""
    if segmentation_method != "stardist_seeded_watershed_cell":
        cytoplasm_token = ""
    info = {
        "schema_version": PIPELINE_INFO_SCHEMA_VERSION,
        "schema": filename_schema,
        "separator": filename_sep,
        **schema_index_block(filename_schema),      # schema_fields and the well/channel/fov/tp indices
        "nuclear_token": str(nuclear_token or ""),
        "fluor_tokens": quantified_channel_tokens(
            fluor_tokens,
            nuclear_token=nuclear_token,
            segmentation_method=segmentation_method,
            cytoplasm_token=cytoplasm_token,
        ),
        "smfish_tokens": list(smfish_tokens or []),
        "shape_features": [str(s).strip().lower() for s in (shape_features or []) if str(s).strip()],
        "qc_options": dict(qc_options or {}),
        "phase_token": str(phase_token or "").strip().lower(),
        # How the run stored its images (pipeline.output_images): whether the
        # phase channel's _tophat was written or left to the input archive,
        # and whether corrected frames went back to their input's integer type.
        "phase_output": str(phase_output),
        "tophat_dtype": str(tophat_dtype),
        "segmentation_method": segmentation_method,
        "cytoplasm_token": cytoplasm_token,
        "min_nucleus_area_px": int(min_nucleus_area_px),
        "available_timepoints": _collect_available_timepoints(
            input_dir, filename_schema=filename_schema, filename_sep=filename_sep,
        ),
        "available_fovs": _collect_available_fovs(
            input_dir, filename_schema=filename_schema, filename_sep=filename_sep,
        ),
        "execution_options": _pipeline_info_jsonable(dict(execution_options or {})),
    }
    if classical_seeding is not None:
        info["classical_seeding"] = classical_seeding
    if background_radius is not None:
        info["background_radius"] = background_radius
    output_dir.mkdir(parents=True, exist_ok=True)
    p = output_dir / PIPELINE_INFO_FILENAME
    preserve_existing_user_blocks(p, info, logger=log)
    set_tracking_block(info, p, output_dir / "tracks", tracking)    # decision 16: kept while the plate has records
    write_json_atomic(p, info)
    return p


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser    = build_parser()
    args      = parser.parse_args()
    _suspend.install_handlers(log=log)   # SIGTERM/SIGINT → wind down, don't die
    if args.suspend_file is not None:    # …and so does this file appearing
        _suspend.watch_request_file(args.suspend_file, log=log)
    input_dir = args.input_dir.resolve()
    output_dir = args.output_dir.resolve()
    _suspend.watch_parent(output_dir, log=log)   # wind down if the app dies

    # Publish --scratch_dir through the env so the spawn-pool workers (which
    # inherit os.environ but not argv) resolve the same scratch base. Must
    # happen before the first scratch_base_for call.
    publish_scratch_args(args.scratch_dir, args.scratch_fallback_dir)

    if not input_dir.is_dir():
        parser.error(f"--input_dir does not exist or is not a directory: {input_dir}")
    # An in-place addition a crash left unfinished (Concatenate) is not analysed.
    _refuse_if_appending(input_dir, parser.error)

    # ── Schema validation ─────────────────────────────────────────────────────
    schema = parse_schema(args.filename_schema)
    sep    = args.filename_sep
    schema_errors = validate_schema(schema)
    if schema_errors:
        parser.error("Invalid --filename_schema:\n" + "\n".join(f"  {e}" for e in schema_errors))
    refuse_incomplete_options(args, parser.error)
    # Both StarDist thresholds are probabilities. A value above 1 is rejected
    # rather than clamped: clamping would segment the plate with a parameter the
    # operator did not choose and never say so.
    for _flag, _val in (("--stardist_prob_thresh", args.stardist_prob_thresh),
                        ("--stardist_nms_thresh", args.stardist_nms_thresh)):
        try:
            _stardist.parse_threshold(_val)
        except ValueError as exc:
            parser.error(f"{_flag}: {exc}")
    if args.segmentation_method == "stardist_seeded_watershed_cell":
        if not args.cytoplasm_token:
            parser.error(
                "--cytoplasm_token is required when "
                "--segmentation_method=stardist_seeded_watershed_cell."
            )
        if args.cytoplasm_token == args.nuclear_token:
            parser.error("--cytoplasm_token must be different from --nuclear_token.")
    # Label-free methods segment the designated phase channel rather than a
    # fluorescent nuclear stain. The phase image takes the nuclear slot for the
    # grouping/segmentation machinery — remap the nuclear token onto it so all
    # existing per-FOV grouping is reused unchanged.
    phase_token = str(args.phase_token or "").strip()
    if args.segmentation_method in _LABELFREE_METHODS:
        if not phase_token:
            parser.error(
                f"--phase_token is required when --segmentation_method="
                f"{args.segmentation_method} (the phase/brightfield channel to segment)."
            )
        apply_labelfree_preset(args)      # the phase channel in the nuclear slot, Cellpose-SAM (cli_args)
        log.info("Label-free segmentation (%s): Cellpose %s on phase channel "
                 "%r as the segmentation input.", args.segmentation_method, args.cellpose_model, phase_token)
    else:
        # Refuse a phase channel that is also a segmentation input. Checked here
        # and not only in the GUI: this is a self-sufficient entry point, and
        # remote runs arrive as argv.
        for slot in phase_role_conflicts(
                args.segmentation_method, phase_token=phase_token,
                nuclear_token=args.nuclear_token, cytoplasm_token=args.cytoplasm_token):
            parser.error(
                f"--phase_token {phase_token!r} is also --{slot}_token: the "
                f"phase/brightfield channel skips background correction and "
                f"cannot be segmented by --segmentation_method="
                f"{args.segmentation_method}. Name a different {slot} channel, "
                f"or use --segmentation_method=cellpose_labelfree."
            )
    nanowell = nanowell_options_from_args(args, parser.error)
    z_options_from_args(args, parser.error)                        # before the tracking call: it reads the Z request
    # before any settings key: the scale and the seeding are in it
    volume_plan, pixel_size_um, seeding_record = derive_run_settings(args, input_dir, log)
    tracking = tracking_options_from_args(args, parser.error)      # after the nanowell call: it moves nuclear_token
    log.info("Schema   : %s  (sep=%r)", args.filename_schema, sep)
    check_acquisition_inputs(input_dir, args.filename_schema, sep)

    output_dir.mkdir(parents=True, exist_ok=True)

    # Write the pipeline_info.json sidecar before any image work so the
    # well-viewer / image-resolver have schema metadata available even if
    # processing crashes partway through. That rewrite drops the field-quality
    # and run-report blocks; an incremental or --only_wells run adds to them
    # rather than replacing the plate's, so they are read first (see the end).
    refuse_mixed_incremental(args, input_dir, output_dir, parser.error)    # before the sidecar below drops what it reads
    carry = bool(args.incremental or args.only_wells)
    prior_quality = (_field_quality.read_field_quality_block(
        output_dir / PIPELINE_INFO_FILENAME) if carry else None)
    prior_report = (read_run_report_block(output_dir / PIPELINE_INFO_FILENAME)
                    if args.only_wells else None)
    prior_records = recorded_completeness(output_dir)     # what the skip asks of an unsealed well's output
    prior_z = read_prior_z_block(output_dir / PIPELINE_INFO_FILENAME)       # the rewrite below drops it
    try:
        info_path = write_pipeline_info(
            output_dir,
            input_dir=input_dir,
            filename_schema=args.filename_schema,
            filename_sep=args.filename_sep,
            nuclear_token=args.nuclear_token,
            fluor_tokens=list(args.fluor_tokens or []),
            smfish_tokens=list(args.smfish_tokens or []),
            segmentation_method=args.segmentation_method,
            cytoplasm_token=args.cytoplasm_token or "",
            min_nucleus_area_px=args.min_nucleus_area_px,
            shape_features=list(args.shape_features or []),
            qc_options=correction_shortfall.claim_at_start(
                qc_options_from_args(args), output_dir / PIPELINE_INFO_FILENAME, output_dir),
            phase_token=args.phase_token or "",
            phase_output=args.phase_output,
            tophat_dtype=args.tophat_dtype,
            execution_options={**vars(args), "track_python": ""},     # a path on this computer, not a setting
            tracking=tracking_block_from_options(tracking),
            classical_seeding=seeding_record,
            background_radius=getattr(args, "background_radius", None),
        )
        log.info("Wrote sidecar : %s", info_path)
    except Exception as exc:  # log but don't abort the run
        log.warning("Could not write %s: %s", PIPELINE_INFO_FILENAME, exc)

    # ── Parallelism auto-configuration (pipeline.parallelism) ─────────────────
    plan = plan_parallelism(args, log)
    workers, threads_per_worker = plan.workers, plan.threads_per_worker
    export_gpu_sharers(plan)        # each worker sizes its Cellpose batch to its share of the GPU

    log.info("Input    : %s", input_dir)
    log.info("Output   : %s", output_dir)
    # Named explicitly because it decides where the run's bulk I/O lands. If it
    # ever reads back as the output dir on a network mount, that is the
    # configuration behind "Bad file descriptor" well failures.
    _scratch_base = scratch_base_for(output_dir)
    log.info("Scratch  : %s%s", _scratch_base,
             "  (= output dir)" if _scratch_base == output_dir else "")
    log.info("CPUs     : %d total, %d available (1 reserved for main process)",
             plan.cpu_count, plan.available)
    log.info("Device   : %s", plan.device_str)
    if plan.cellpose_note:
        log.info("Cellpose : %s", plan.cellpose_note)
    log.info("TF threads/worker : %d  (workers: %d x %d = %d cores)",
             plan.tf_threads, workers, plan.tf_threads, workers * plan.tf_threads)
    if plan.workers_override:
        log.info("Workers override : --workers=%d", args.workers)

    fluor_tokens_for_quant = quantified_channel_tokens(
        args.fluor_tokens,
        nuclear_token=args.nuclear_token,
        segmentation_method=args.segmentation_method,
        cytoplasm_token=args.cytoplasm_token,
    )

    # Per-channel top-hat flags and radii: one entry per fluor token.
    n_fluor            = len(fluor_tokens_for_quant)
    tophat_fluor       = [not args.no_tophat_fluor] * n_fluor
    tophat_radius_fluor = [args.tophat_radius_fluor] * n_fluor
    fft_small_fluor     = [args.fft_small_fluor] * n_fluor

    log_segmentation_settings(args, fluor_tokens_for_quant, log)

    # kwargs forwarded to every process_image_group call.
    shared_kwargs = dict(
        output_dir=output_dir,
        nuclear_token=args.nuclear_token,
        fluor_tokens=fluor_tokens_for_quant,
        # The phase/brightfield channel (if any) skips background correction;
        # --phase_output decides whether its _tophat is written or referenced
        # from the input archive. For label-free, nuclear_token was already
        # remapped onto this token above, so the same value flags the nuclear
        # slot; for other methods it flags one of the fluor channels.
        phase_token=phase_token.lower(),
        phase_output=args.phase_output,
        tophat_dtype=args.tophat_dtype,
        tophat_nir=not args.no_tophat_nir,
        tophat_radius_nir=args.tophat_radius_nir,
        tophat_fluor=tophat_fluor,
        tophat_radius_fluor=tophat_radius_fluor,
        fft_small_nir=args.fft_small_nir,
        fft_small_fluor=fft_small_fluor,
        mesh_ratio=args.mesh_ratio,
        mesh_sigma=args.mesh_sigma,
        save_tophat_images=not args.no_save_tophat,
        schema=schema,
        sep=sep,
        smfish_tokens=args.smfish_tokens,
        segmentation_method=args.segmentation_method,
        cytoplasm_token=args.cytoplasm_token,
        min_nucleus_area_px=args.min_nucleus_area_px,
        shape_features=list(args.shape_features or []),
        flatfield_mode=args.flatfield,
        flatfield_models={},
        background_method=args.background,
        background_models={},
        qc_remove_debris=args.qc_remove_debris,
        measure_focus=not args.no_focus_metric,
        cellpose_diameter=args.cellpose_diameter,
        cellpose_model=args.cellpose_model,
        cellpose_flow_threshold=args.cellpose_flow_threshold,
        cellpose_cellprob_threshold=args.cellpose_cellprob_threshold,
        cellpose_nuclei_channel=args.cellpose_nuclei_channel,
        z_spec=run_z_spec(args, input_dir, parser.error),
        classical_foreground=args.classical_foreground,
        classical_seeds=args.classical_seeds,
        expected_nucleus_um=args.expected_nucleus_um,
        pixel_size_um=pixel_size_um,        # the classical segmenter's seed spacing and smoothing are set in micrometres
        _nanowell=nanowell,
        _track=tracking,         # private like _nanowell: read by process_well_zip_task only
        # Private (leading _) so it's filtered out of the process_image_group
        # kwargs but still read by _run_well_worker_pool to seed each worker's
        # StarDist settings via _worker_init/set_params. Mirrors _fov_threads.
        # A plain dict, not the frozen dataclass, because it crosses a spawn-pool
        # pickle boundary into initargs.
        _stardist_params=dict(
            prob_thresh=_stardist.parse_threshold(args.stardist_prob_thresh),
            nms_thresh=_stardist.parse_threshold(args.stardist_nms_thresh),
            tile_px=int(args.stardist_tile_px or 0),
        ),
    )

    # Which blank corrects which well.
    blank_groups, bg_src = plan_blank_groups(args, input_dir)

    # ── The plate's wells: one <WELL>.zip each, and nothing else ────────────
    # Ahead of the model precompute below, because every refusal here is
    # decided from the plate's own well list alone. A run that cannot say what
    # corrects one of its wells should not first spend a model build per blank.
    well_zips = find_well_zips(input_dir)
    refuse_non_zip_input(input_dir, well_zips, schema=schema, sep=sep)
    prepare_nanowell_run(nanowell, args, well_zips, parser.error, input_dir,
                         output_dir / PIPELINE_INFO_FILENAME)
    refuse_uncovered_wells(blank_groups, well_zips)
    plate_containers = dict(well_zips)  # run_check's, below
    well_zips = scope_to_only_wells(well_zips, args.only_wells, refuse=parser.error,
                                    log=log, absent_ok=args.only_wells_absent_ok)
    ran_wells = replaced_wells(nanowell, args, [w for w, _p in well_zips])
    workers = fit_volume_workers(volume_plan, shared_kwargs, well_zips, workers, len(fluor_tokens_for_quant), log,
                                 segmentation_method=args.segmentation_method, classical_seeds=args.classical_seeds)

    # Precompute per-channel flat-field models once (basic / empty_well); gaussian is per image, 'none' a no-op, and a
    # nanowell run builds neither model (``empty_well.corrections_built``).
    flat_mode, background_mode = corrections_built(args)
    if flat_mode in ("basic", "empty_well"):
        prepare_models(
            shared_kwargs, what="Flat-field", mode=args.flatfield,
            input_dir=input_dir, groups=blank_groups,
            builder=partial(build_flatfield_models, mode=args.flatfield),
            source=bg_src, flat_key="flatfield_models",
            grouped_key=GROUPED_FLATFIELD_KEY, tokens=fluor_tokens_for_quant,
            schema=schema, sep=sep, z_spec=shared_kwargs["z_spec"], phase_token=phase_token)

    # Per-channel additive background fields, once (--background empty_well); top_hat / sliding_disk are per image.
    if background_mode == "empty_well":
        prepare_models(
            shared_kwargs, what="Background", mode=args.background,
            input_dir=input_dir, groups=blank_groups,
            builder=build_background_models, source=bg_src,
            flat_key="background_models", grouped_key=GROUPED_BACKGROUND_KEY,
            tokens=[args.nuclear_token] + list(fluor_tokens_for_quant),
            schema=schema, sep=sep, z_spec=shared_kwargs["z_spec"], phase_token=phase_token)

    # ── Scratch preflight ───────────────────────────────────────────────────
    # Checked here, once both the well list and the channel count are known and
    # before a single image is read. The scratch volume is usually NOT the one
    # holding the dataset (§ pipeline.io.scratch_base_for), so "there is plenty
    # of room" beside the inputs says nothing about the volume the run actually
    # writes its transient working set to.
    preflight_run_scratch(
        output_dir, input_dir,
        n_wells=len(well_zips),
        # ``fluor_tokens_for_quant`` already leads with the segmentation
        # channel (see ``quantified_channel_tokens``), so adding one for it
        # counted that channel twice and inflated every per-group estimate by
        # a whole frame.
        n_channels=len(fluor_tokens_for_quant),
        workers=workers,
        allow_low_disk=bool(getattr(args, "allow_low_disk", False)),
        image_exts=_GROUP_IMAGE_EXTS,
        count_groups=lambda: (
            len(_collect_available_fovs(
                input_dir, filename_schema=":".join(schema), filename_sep=sep)) or 1
        ) * (
            len(_collect_available_timepoints(
                input_dir, filename_schema=":".join(schema), filename_sep=sep)) or 1
        ),
        log=log,
    )

    # Any completeness records from a previous run in this output dir would be
    # merged into this run's report; start clean. The same applies to the
    # field-quality drops: left behind by an interrupted run, they would be
    # folded into this run's block as though this run had measured them, and
    # the well counts would then agree with nothing.
    clear_run_report(output_dir)
    _field_quality.clear_field_quality(output_dir)

    # The boundary the end-of-run completeness check counts this run's
    # tracebacks from, and the run identity every failure record carries — what
    # lets a well this run completes retire the records earlier runs left it.
    run_started_at = time.time()
    _begin_error_run()

    # Per-well failures are surfaced here so main() can signal them via the
    # process exit code (audit E5) rather than always exiting 0.
    # One string naming the configuration these wells are about to be computed
    # under, so the *next* run can tell whether its own settings differ.
    # Derived from the parsed arguments rather than from the raw argv, so the
    # same plate computed locally and on a worker host produces the same key.
    settings_key = settings_key_for(vars(args))
    page0 = Page0Reuse.for_run(vars(args))      # the key a build without Z handling recorded, for the whole-well skip

    failed_wells: list[str] = []
    log.info("Zip mode: %d well zip(s) detected.", len(well_zips))
    failed_wells = process_well_zips(
        input_dir=input_dir,
        output_dir=output_dir,
        well_zips=well_zips,
        shared_kwargs_template=shared_kwargs,
        nuclear_token=args.nuclear_token,
        fluor_tokens=fluor_tokens_for_quant,
        workers=workers,
        csv_prefix=args.csv_prefix,
        force=args.force,
        force_wells=args.force_wells,
        incremental=args.incremental,
        incremental_prior_dir=(
            Path(args.incremental_prior_dir)
            if args.incremental_prior_dir else None
        ),
        force_cpu=args.cpu_only,
        threads_per_worker=threads_per_worker,
        schema=schema,
        sep=sep,
        settings_key=settings_key,
        reanchor_only=reanchor_only_run(nanowell, args),     # a batched run's final pass processes no well
        prior_records=prior_records,
        page0=page0,
    )
    nanowell_endgame(nanowell, output_dir, well_zips, shared_kwargs, args.nuclear_token,
                     fluor_tokens_for_quant, args.csv_prefix, schema, sep, settings_key,
                     grouper=find_image_groups_in_zip, parse=parse_filename,
                     hold_dir=hold_dir_for(nanowell, args),
                     pool=partial(_well_pool, workers, args.cpu_only, threads_per_worker, shared_kwargs))

    # Fold each well's coverage into pipeline_info.json. Without this record a
    # partly-failed well is indistinguishable from a whole one — see
    # pipeline/run_report.py.
    finalize_run_report(
        output_dir, output_dir / PIPELINE_INFO_FILENAME,
        atomic_writer=_safe_atomic_text_write, log=log, prior_block=prior_report,
        ran_wells=ran_wells,
    )

    # And each well's per-field quality metrics, the same way and for a
    # related reason: without the block a defocused field is indistinguishable
    # from a well one, and without its partial-well accounting a resumed run's
    # biased subset is indistinguishable from a whole plate.
    _field_quality.finalize_field_quality(
        output_dir, output_dir / PIPELINE_INFO_FILENAME,
        atomic_writer=_safe_atomic_text_write, log=log, prior_block=prior_quality,
        incremental=bool(args.incremental),
        replaced_wells=_replaced_wells_of(ran_wells, args.incremental, args.force_wells),
    )
    # After the field-quality block: the plate's depth is the deepest z_planes its field records state.
    z_opts, z_extra = block_arguments(args, volume_plan, input_dir)
    merge_z_block(output_dir / PIPELINE_INFO_FILENAME, z_opts, prior_page0=prior_z.get("page0_wells"), prior_block=prior_z,
                  measured=[w for w, _p in well_zips if w not in page0.stood], kept={w: dict(well_zips)[w] for w in page0.kept},
                  planes_total=plate_depth(well_zips), plane_kept=plate_kept(well_zips, input_dir), **z_extra)

    # Auto-threshold: every well is processed and the output zips, per-well CSVs
    # and sidecar are on disk, so write the default ThreshFracOn cut per channel
    # into ``cell_gating.thresh_frac_on``. See ``run_auto_threshold_pass`` for
    # the three modes. Stays inside the pipeline's own dependency set, so a run
    # produces thresholds even where ``review`` is not installed.
    run_auto_threshold_pass(args, output_dir, fluor_tokens_for_quant, log)

    # Completeness: read back what the run wrote and record whether it covers
    # its input, as the ``run_check`` block in the sidecar. Runs after
    # auto-threshold so the record describes the finished directory including
    # whatever that pass wrote, and before the exit-code decision because it
    # does not participate in it — a plate that came up short is recorded and
    # warned about, but whether the *run* failed is ``failed_wells``' question.
    record_run_check(
        info_path=output_dir / PIPELINE_INFO_FILENAME,
        output_dir=output_dir,
        in_containers=plate_containers,
        schema=schema,
        sep=sep,
        csv_prefix=args.csv_prefix,
        started_at=run_started_at,
        mode="zip" if well_zips else "folder",
        atomic_writer=_safe_atomic_text_write,
        log=log,
        skip=bool(getattr(args, "no_run_check", False)),
        suspended=_suspend.is_suspended(),
    )
    correction_shortfall.finish_flatfielded_claim(
        output_dir / PIPELINE_INFO_FILENAME, output_dir, qc_options_from_args(args))

    # audit E5: a run with per-well failures must not exit 0 — otherwise the
    # remote layer reads success and deletes the inputs for wells that never
    # produced output. Auto-threshold (informational) still runs above so a
    # partly-successful run keeps its thresholds; the exit code reflects the
    # failures.
    if failed_wells:
        import sys as _sys
        log.error(
            "%d well(s) failed or produced partial output — exiting non-zero. "
            "See the per-well breakdown above; a partial well (marked '!' on "
            "Analyze's run plate) is missing FOV-group(s) (recover with "
            "--incremental).",
            len(failed_wells),
        )
        _sys.exit(1)


if __name__ == "__main__":
    main()
