"""What Home's *Pipeline Info* page says of a run, without Qt: the run's record and its digest, for the page and for an agent."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from review.features.home.collect import acquisition_record
from ui.text_roles import NOT_RECORDED
from util.json_write import JSON_READ_ERRORS

_logger = logging.getLogger("review")

#: The section whose first row the page writes in bold.
QUALITY = "Background and quality control"


def raw_pipeline_info(ctx) -> dict:
    """Best-effort read of the full pipeline_info.json from the loaded folder,
    falling back to the curated dict the loader already parsed."""
    ds = getattr(ctx.state, "dataset", None)
    data_dir = getattr(ds, "data_dir", None) if ds is not None else None
    if data_dir is not None:
        for cand in (Path(data_dir) / "pipeline_info.json",
                     Path(data_dir).parent / "pipeline_info.json"):
            try:
                if cand.exists():
                    data = json.loads(cand.read_text())
                    if isinstance(data, dict):
                        return data
            except JSON_READ_ERRORS as exc:
                _logger.warning("Could not read %s for the Pipeline Info page: %s", cand, exc)
    return dict(getattr(ds, "pipeline_info", {}) or {}) if ds is not None else {}


def grid_blocks(ctx):
    """Each timepoint block of the run's nanowell grid records (``nanowells/<well>_grid.json``), one file at a time so a
    reader that stops at the first match reads one file. Nothing when the folder or a file is absent or unreadable."""
    data_dir = getattr(getattr(ctx.state, "dataset", None), "data_dir", None)
    if not data_dir:
        return
    from review.domain.viewer_state import resolve_pipeline_info_path
    folder = resolve_pipeline_info_path(Path(data_dir)).parent / "nanowells"
    for path in sorted(folder.glob("*_grid.json")):
        try:
            blocks = json.loads(path.read_text(encoding="utf-8")).get("timepoints")
        except (OSError, ValueError, AttributeError):
            continue          # an unreadable record is the Nanowells page's to report; this row is simply absent
        if isinstance(blocks, dict):
            yield from blocks.values()


# A value the run's record does not hold says so in the design language's words for it, ``not recorded``, in the
# disabled ink: a dash read as a value of its own, and a pair of unset bounds printed the literal "None, None".
# Not "not set" (#1385 review row F11e): nobody was asked for these; the pipeline did not write them.


def fmt(value) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        shown = [v for v in value if v is not None and str(v) != ""]
        if not shown:
            return NOT_RECORDED
        return ", ".join(NOT_RECORDED if v is None else str(v) for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{k}={v}" for k, v in value.items()) if value else NOT_RECORDED
    s = str(value)
    return s if s not in ("", "None") else NOT_RECORDED


def digest(ctx, pipeline_info: dict) -> list[tuple[str, list[tuple[str, object]], bool]]:
    """The page's sections above the whole record: ``(name, [(parameter, value)], open at first)``."""
    from review.domain.z_view import pipeline_info_z_rows

    qc = dict(pipeline_info.get("qc_options", {}) or {})
    z_block = pipeline_info.get("z")
    handling = z_block.get("handling") if isinstance(z_block, dict) else None
    dataset = getattr(ctx.state, "dataset", None)
    execution = pipeline_info.get("execution_options")
    out = [
        # The Z rows join Acquisition (they are rows of that section, not a section of their own).
        ("Acquisition", [
            ("Schema version", pipeline_info.get("schema_version")),
            ("Filename schema", pipeline_info.get("schema") or pipeline_info.get("schema_fields")),
            ("Separator", pipeline_info.get("separator")),
            *pipeline_info_z_rows(
                z_block, acquisition_record(ctx), grid_blocks(ctx) if handling else None,
                wells=dict(getattr(dataset, "well_paths", None) or {}),
                execution=execution if isinstance(execution, dict) else None,
                engine=pipeline_info.get("segmentation_method"))], True),
        ("Channels", [
            ("Nuclear", pipeline_info.get("nuclear_token")),
            ("Fluorescent", pipeline_info.get("fluor_tokens")),
            ("smFISH", pipeline_info.get("smfish_tokens")),
            ("Phase", pipeline_info.get("phase_token")),
            ("Cytoplasm", pipeline_info.get("cytoplasm_token"))], True),
        ("Segmentation", [
            ("Method", pipeline_info.get("segmentation_method")),
            ("Min nucleus area (px)", pipeline_info.get("min_nucleus_area_px"))], True),
        # The run's receipt. The background method goes first because it's the usual point of confusion.
        (QUALITY, [
            ("Background method", qc.get("background", "top_hat")),
            ("Flat-field", qc.get("flatfield", "none")),
            ("Background well", qc.get("background_well")),
            # ``qc_options`` is written by ``process_microscopy`` with *un-prefixed* names (``remove_debris``, ``min_area``,
            # …); the ``qc_`` prefix belongs to the CLI flags they come from, not to the sidecar.
            ("Remove debris", qc.get("remove_debris")),
            ("Min/Max area (px)", [qc.get("min_area"), qc.get("max_area")]),
            ("Min solidity", qc.get("min_solidity"))], True),
        ("Shape features", [("Measured", pipeline_info.get("shape_features"))], True)]
    if execution:
        out.append(("Execution", list(dict(execution).items()), False))
    out.append(("Dataset", [
        ("Timepoints", len(pipeline_info.get("available_timepoints", []) or [])),
        ("FOVs", len(pipeline_info.get("available_fovs", []) or []))], False))
    return out
