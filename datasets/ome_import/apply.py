"""Qt-free executor for the OME-TIFF converter.

Writes the de-interleaved per-plane TIFs into ``<destination>/in/`` by delegating
to :func:`pipeline.ome_explode.explode_ome_tiff`, threading the page's log,
progress and cancellation through. All the heavy pixel work lives in
``pipeline.ome_explode``; this module just applies the converter's conventions
(``dest/in`` layout, experiment token from the filename) and formats the summary.

It also owns the *quantising* of per-well progress. The exploder reports one
tick per plane written; a well of a few thousand planes would be a few thousand
queued Qt signals and plate repaints, so each well's ticks are folded into a
single monotonic 0 → 100 sweep by ``core.containers.WellFraction`` — the same
class every other Datasets tool uses for the same job, so a dial rises the same
way whichever tool is filling it.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from datasets.core.packed_form import per_well_progress
from datasets.core.convert_marker import refusal_before_reading
from datasets.core.dataset_paths import named_in_problem
from datasets.ome_import.ome_import_compute import (
    IN_PROGRESS_MARKER,
    ConversionParams,
    OmeImportError,
    clear_run_marker,
    destination_problem,
    read_layout,
    resolved_params,
    resume_state,
    strip_ome_suffix,
    write_done_marker,
    write_run_marker,
)
from pipeline.explode_common import ExplodeResult
from pipeline.ome_explode import explode_ome_tiff


def convert(
    src: Path | str,
    dest: Path | str,
    params: ConversionParams,
    *,
    log: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
    well_progress: Callable[[str, int, int], None] | None = None,
) -> str:
    """De-interleave *src* into ``<dest>/in`` and return a one-line summary.

    :func:`convert_with_result` for a caller that wants only the sentence, as the page does.
    """
    return convert_with_result(src, dest, params, log=log, is_cancelled=is_cancelled, progress=progress,
                               well_progress=well_progress)[0]


def convert_with_result(
    src: Path | str,
    dest: Path | str,
    params: ConversionParams,
    *,
    log: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
    well_progress: Callable[[str, int, int], None] | None = None,
) -> tuple[str, ExplodeResult]:
    """De-interleave *src* into ``<dest>/in`` and answer the one-line summary and what the exploder reports behind it.

    *well_progress* receives ``(well, done, total)`` for one well's share of the
    conversion, quantised to whole percentage steps so a well holding thousands
    of planes emits at most 101 updates rather than one per plane.

    Raises :class:`pipeline.ome_explode.OmeExplodeCancelled` if *is_cancelled*
    fires, and :class:`ValueError` for an inconsistent grid / FOVs / frame-order
    (already surfaced earlier by ``plan_conversion``, re-checked here defensively).
    """
    src, dest = Path(src), Path(dest)

    # The source-independent refusal first: it must come before the source is even read.
    named_in = named_in_problem(dest)
    if named_in:
        raise OmeImportError(f"{dest}: {named_in}")
    unsigned = refusal_before_reading(dest, IN_PROGRESS_MARKER)
    if unsigned:
        raise OmeImportError(f"{dest}: {unsigned}")
    # The Z choice this run makes, resolved against the file's deepest position: the markers
    # record what was done ("kept" for a stack nobody chose for), never the unset ``None``,
    # and the destination and resume checks compare the same value the run writes.
    params = resolved_params(params, read_layout(src))

    # Checked here rather than only in the page, because the page is one of two
    # ways in: a queued job reaches ``convert`` through ``start_from_queue``
    # without the field hint ever being consulted. A conversion writes
    # ``<dest>/in/<WELL>.zip`` and overwrites each archive it produces, so a
    # destination already holding a plate ends up holding two of them with
    # nothing in it saying so — and the ``out/`` measurements beside them then
    # describe inputs that are no longer there. A mismatched resume marker is
    # the same failure by a subtler route: two mappings write identical
    # filenames from different images, so finishing one run with another run's
    # settings stitches one folder from two.
    problem = destination_problem(dest, src, params)
    if problem:
        raise OmeImportError(f"{dest}: {problem}")

    experiment = params.experiment or strip_ome_suffix(src.name)

    # A conversion that stopped part-way leaves whole wells behind — each
    # archive is published atomically, so what is there is finished and correct.
    # Finishing the rest is only safe when the settings match the run that wrote
    # them, since two mappings produce the same filenames from different images;
    # the marker is what records them. Written before the first archive and
    # dropped on success, so an interrupted run is the only state it describes.
    resuming = resume_state(dest, src, params).resumable
    write_run_marker(dest, src, params)

    result = explode_ome_tiff(
        src,
        dest / "in",
        grid_rows=params.grid_rows,
        grid_cols=params.grid_cols,
        origin_well=params.origin or "A01",
        direction=params.direction,
        serpentine=params.serpentine,
        experiment=experiment,
        fovs_per_well=params.fovs_per_well,
        timepoint_stride=params.timepoint_stride,
        timepoint_subset=params.timepoint_subset,
        well_subset=params.well_subset,
        frame_order=params.frame_order,
        well_order=list(params.well_order) or None,
        workers=params.workers,
        log_fn=log,
        progress_fn=progress,
        well_progress_fn=per_well_progress(well_progress),
        should_abort=is_cancelled,
        resume=resuming,
        z_import=params.z_import,
        z_plane_stride=params.z_plane_stride,
        z_plane_indices=params.z_plane_indices,
    )
    # Record what built this folder before dropping the in-progress
    # marker, so a later run adding the wells this one skipped can tell
    # its own dataset from a stranger's plate.
    write_done_marker(dest, src, params)
    clear_run_marker(dest)
    channels = ", ".join(result.channels) if result.channels else "?"
    kept = (f" ({len(result.wells_resumed)} kept from an interrupted run)"
            if result.wells_resumed else "")
    return (
        f"Wrote {result.images_written} image(s) for {len(result.wells)} well(s)"
        f"{kept} (channels: {channels}) into {dest.name}/in — open it in Analyze "
        f"to process."
    ), result
