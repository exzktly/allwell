"""State/pure helpers for incremental viewer modularization."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from collections.abc import Callable
from typing import Any

from util.json_write import JSON_READ_ERRORS


def make_schema_extractor(sep: str, fov_idx: int, tp_idx: int):
    def _extract(stem: str) -> tuple[str, str]:
        parts = stem.split(sep)
        fov = parts[fov_idx] if 0 <= fov_idx < len(parts) else "unknown"
        tp = parts[tp_idx] if 0 <= tp_idx < len(parts) else "unknown"
        return fov, tp

    return _extract


def extract_well_token(label: str) -> str | None:
    """Extract normalized well token from trailing label text.

    Example:
        "measurements_B10" -> "B10"
    """
    m = re.search(r"([A-Ha-h])(\d{1,2})$", label)
    return f"{m.group(1).upper()}{int(m.group(2)):02d}" if m else None


def parse_rc(label: str) -> tuple[str | None, str | None]:
    """Split a well label into its (row-letter, zero-padded-column) sort key.

    ``"A1"`` / ``"measurements_a01"`` -> ``("A", "01")``; junk -> ``(None, None)``.
    Pure — the ctx-free replacement for the ``ReviewApp._parse_rc``
    god-method, usable directly as a ``sorted(key=parse_rc)`` callable."""
    m = re.search(r"([A-Ha-h])(\d{1,2})$", label)
    if not m:
        return None, None
    return m.group(1).upper(), f"{int(m.group(2)):02d}"


PIPELINE_INFO_FILENAME = "pipeline_info.json"


def resolve_pipeline_info_path(out_dir: Path) -> Path:
    """Where a dataset's ``pipeline_info.json`` is, or where it would go.

    The Analyze layout loads the sibling ``out/`` folder as the data dir while
    the sidecar sits at the dataset root, so a reader has to look one level up
    before giving in. Returns the primary path when neither exists — the caller
    decides whether a missing file means "nothing to load" or "write it here".

    This is the same fallback :func:`read_pipeline_info` applies; it is a
    function so that the three writers which have to *save* into the same place
    a load came from cannot look somewhere else.
    """
    primary = out_dir / PIPELINE_INFO_FILENAME
    if primary.exists():
        return primary
    parent = out_dir.parent / PIPELINE_INFO_FILENAME
    return parent if parent.exists() else primary


def pipeline_info_is_unreadable(out_dir: Path) -> bool:
    """Whether a dataset's ``pipeline_info.json`` is there and none of it can be read.

    Its readers each log that and answer as if there were none, so a load asks here once, to say it on screen.
    """
    path = resolve_pipeline_info_path(out_dir)
    if not path.exists():
        return False
    try:
        return not isinstance(json.loads(path.read_text()), dict)
    except JSON_READ_ERRORS:
        return True


#: The blocks of ``pipeline_info.json`` that hold what a person saved, by the name a load's report gives each.
_SAVED_BLOCKS = {"cell_gating": "gates and ON cutoffs", "sample_definitions": "sample definitions",
                 "variables": "sample variables"}
#: The name of the ``cell_gating`` block among those.
GATING_BLOCK_NAME = _SAVED_BLOCKS["cell_gating"]
#: The run's own entries that :func:`read_pipeline_info` reads, by the type each is written as.
_RECORD_BLOCKS = {
    **dict.fromkeys(("qc_options", "nanowell", "tracking", "acquisition", "z", "z_previous", "field_quality",
                     "run_report", "run_check"), dict),
    **dict.fromkeys(("schema_fields", "fluor_tokens", "smfish_tokens", "available_timepoints", "available_fovs",
                     "shape_features"), list),
}


def mistyped_blocks(out_dir: Path) -> tuple[list[str], list[str]]:
    """``(saved, record)``: what a readable ``pipeline_info.json`` holds with the wrong type, which its readers take as
    absent — the saved work by its name on screen, the run's own entries by their keys. ``null`` is absent."""
    path = resolve_pipeline_info_path(out_dir)
    try:
        data = json.loads(path.read_text())
    except JSON_READ_ERRORS:
        return [], []
    if not isinstance(data, dict):
        return [], []

    def wrong(key: str, kind: type) -> bool:
        return data.get(key) is not None and not isinstance(data[key], kind)

    return ([name for key, name in _SAVED_BLOCKS.items() if wrong(key, dict)],
            [key for key, kind in _RECORD_BLOCKS.items() if wrong(key, kind)])


def _listed(data: dict, key: str) -> list:
    """The list *data* holds under *key*; empty when it holds none, or something that is not a list."""
    value: Any = data.get(key)
    if isinstance(value, list):
        return value
    if value is not None:
        logging.getLogger("review").warning("pipeline_info.json: %s is not a list (%r); ignored", key, value)
    return []


def read_pipeline_info(
    out_dir: Path,
    *,
    logger=None,
    check_parent: bool = True,
) -> tuple[Callable[[str], tuple[str, str]] | None, list[str], set[str], dict]:
    if logger is None:
        logger = logging.getLogger("review")

    info_path = (resolve_pipeline_info_path(out_dir) if check_parent
                 else out_dir / PIPELINE_INFO_FILENAME)

    if not info_path.exists():
        return None, [], set(), {}

    try:
        data = json.loads(info_path.read_text())
    except JSON_READ_ERRORS as exc:
        logger.warning("Could not read pipeline_info.json (%s): %s — using legacy regex", info_path, exc)
        return None, [], set(), {}
    if not isinstance(data, dict):
        logger.warning("pipeline_info.json (%s) is not a JSON object — using legacy regex", info_path)
        return None, [], set(), {}

    # Extract the channel-token lists up front. These should survive even
    # when the index fields are bad — otherwise a single typo in
    # fov_index / tp_index loses every channel and the viewer falls back
    # to detecting them from CSV column names.
    fluor_tokens = [str(t).lower() for t in _listed(data, "fluor_tokens")]
    smfish_tokens = set(str(t).lower() for t in _listed(data, "smfish_tokens"))
    sep = str(data.get("separator", "_"))

    def _safe_int(key: str, default: int = -1) -> int:
        try:
            return int(data[key])
        except (KeyError, TypeError, ValueError):
            return default

    fov_idx = _safe_int("fov_index")
    tp_idx = _safe_int("tp_index")

    pipeline_info = {
        "schema": str(data.get("schema", "")),
        "schema_fields": [str(f).strip() for f in _listed(data, "schema_fields")],
        "separator": sep,
        "well_index": _safe_int("well_index"),
        "channel_index": _safe_int("channel_index"),
        "fov_index": fov_idx,
        "tp_index": tp_idx,
        "nuclear_token": str(data.get("nuclear_token", "")).strip().lower(),
        "fluor_tokens": list(fluor_tokens),
        # Carried alongside its sibling so a consumer holding the parsed block
        # can answer "did this run have smFISH channels?" without re-reading the
        # file or borrowing a runtime scratch list that is filled in later.
        # Sorted because the source is a set and the value is displayed.
        "smfish_tokens": sorted(smfish_tokens),
        "available_timepoints": [
            str(tp).strip()
            for tp in _listed(data, "available_timepoints")
            if str(tp).strip()
        ],
        "available_fovs": [
            str(fov).strip()
            for fov in _listed(data, "available_fovs")
            if str(fov).strip()
        ],
        # ── Feature-additive keys (backwards-compatible) ──────────────────────
        # These are written by the pipeline only once the corresponding feature
        # ships (label-free seg / QC tooling / shape features). Datasets analyzed
        # before those features have none of them, so each reads through a
        # ``.get`` default and the viewer behaves identically on a legacy
        # sidecar: an absent key is "this run predates the feature", never "the
        # feature produced nothing". Adding a key here means giving it a default
        # that a pre-feature dataset can be read through unchanged.
        "schema_version": _safe_int("schema_version", 1),
        "segmentation_method": str(data.get("segmentation_method", "") or "").strip().lower(),
        "phase_token": str(data.get("phase_token", "") or "").strip().lower(),
        "shape_features": [
            str(s).strip().lower()
            for s in _listed(data, "shape_features")
            if str(s).strip()
        ],
        "qc_options": dict(data["qc_options"]) if isinstance(data.get("qc_options"), dict) else {},
        # The nanowell run's block (scheme, settings, conventions), or None for
        # an ordinary run. ``review.domain.qc_params.is_nanowell_run`` decides
        # the image-border switch's default from it; without it here that
        # default read every dataset as ordinary, because this dict — not the
        # file — is what the app holds as ``dataset.pipeline_info``.
        "nanowell": (dict(data["nanowell"])
                     if isinstance(data.get("nanowell"), dict) else None),
        # What a tracked run asked of tracking (mode, model, drift correction, frame interval), or None for a plate
        # that was never tracked. The per-well outcome is that well's record, not this block.
        "tracking": (dict(data["tracking"]) if isinstance(data.get("tracking"), dict) else None),
        # A nanowell run's pixel size and tile size per timepoint (``timepoint -> {"pixel_size_um": {"x", "y"},
        # "tile_size_px": ...}``), or None for a run that wrote none. Cell Gating's size classes read the pixel size
        # from it to say what a pixel range is in µm (``review.features.qc.size_class_view.pixel_sizes``).
        "acquisition": (dict(data["acquisition"])
                        if isinstance(data.get("acquisition"), dict) else None),
        # How the run treated a Z-stack (``handling``, ``page0_wells``, ...). A sidecar
        # written before Z handling existed reads as ``{"handling": None}``, which is also what a run on a flat
        # input writes. Read by the decode door (``review.domain.z_view.resolve``), Pipeline Info's "Measured on"
        # row, the Home receipt, the Playground (P7) and the re-run warning (P9).
        "z": dict(data["z"]) if isinstance(data.get("z"), dict) else {"handling": None},
        # The Z setting the output was measured on before the last run that changed it (``pipeline.zstack_record``), or
        # None: Review's QC loader drops a focus cut saved before stamps existed when it differs from ``z``.
        "z_previous": dict(data["z_previous"]) if isinstance(data.get("z_previous"), dict) else None,
        # The blocks the pipeline writes about the run's own output, each read from ``dataset.pipeline_info`` by
        # Review: ``field_quality`` (per-field verdicts and the best-focus plane: ``field_quality_cache``,
        # ``frame_load.field_record``, Triage, Home's field-quality check), ``run_report`` (the wells a run left
        # incomplete, announced at load) and ``run_check`` (the completeness record Home, Triage and the saved-plot
        # cover read). A block is None when the sidecar has none, which is a run that predates it or a run that
        # wrote none, never an empty record. ``tests/test_pipeline_info_blocks_survive_the_loader.py`` fails when
        # a block the pipeline writes and Review reads is left out of this dict.
        "field_quality": dict(data["field_quality"]) if isinstance(data.get("field_quality"), dict) else None,
        # Which plate each well of a merged dataset came from (``pipeline.plate_sources``), or None. Passed on
        # as it is: ``plate_sources`` ignores a malformed list, and warns.
        "plate_sources": data.get("plate_sources"),
        "run_report": dict(data["run_report"]) if isinstance(data.get("run_report"), dict) else None,
        "run_check": dict(data["run_check"]) if isinstance(data.get("run_check"), dict) else None,
        # The gating block, read here only for its retired ``cell_area_threshold``: ``QCParams.from_pipeline_info``
        # migrates it into the QC layer's ``min_area`` so a dataset analysed before the QC layer keeps its cell-area
        # filter. The gating panel itself loads its block from the sidecar file (``review.persistence.cell_gating``).
        "cell_gating": dict(data["cell_gating"]) if isinstance(data.get("cell_gating"), dict) else None,
    }

    if fov_idx >= 0 and tp_idx >= 0 and fov_idx == tp_idx:
        logger.warning(
            "pipeline_info.json fov_index and tp_index both point at column %d "
            "(%s) — every image would collapse to one (fov, tp) bucket. Falling "
            "back to legacy regex.", fov_idx, info_path,
        )
        return None, fluor_tokens, smfish_tokens, pipeline_info

    if tp_idx < 0:
        logger.warning("pipeline_info.json has invalid tp_index (%s); using legacy regex", info_path)
        return None, fluor_tokens, smfish_tokens, pipeline_info

    if fov_idx < 0:
        logger.info("Loaded pipeline_info from %s  sep=%r fov=<single> tp=%d", info_path, sep, tp_idx)

        def _extract_single_fov(stem: str) -> tuple[str, str]:
            parts = stem.split(sep)
            tp = parts[tp_idx] if 0 <= tp_idx < len(parts) else "unknown"
            return "1", tp

        return _extract_single_fov, fluor_tokens, smfish_tokens, pipeline_info

    logger.info(
        "Loaded pipeline_info from %s  sep=%r fov=%d tp=%d fluor=%s smfish=%s",
        info_path, sep, fov_idx, tp_idx, fluor_tokens, smfish_tokens,
    )
    return make_schema_extractor(sep, fov_idx, tp_idx), fluor_tokens, smfish_tokens, pipeline_info


# ── Batch export utilities (merged from batch_export.py) ─────────────────────

def groups_with_loaded_wells(groups, well_paths: dict) -> list:
    """Return groups that contain at least one loaded well label."""
    return [g for g in groups if any(w in well_paths for w in g.wells)]


# ── App-level state container (merged from app_state.py) ─────────────────────

