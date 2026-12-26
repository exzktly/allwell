"""Qt-free executor for the CZI converter.

Writes the de-interleaved per-plane TIFs into ``<destination>/in/`` by
delegating to :func:`pipeline.czi_explode.explode_czi`, threading the page's
log, progress and cancellation through. All the pixel work lives in the
pipeline modules; this one applies the converter's conventions (the ``dest/in``
layout, the experiment token taken from the filename, the resume marker) and
formats the closing summary.

It also owns the *quantising* of per-well progress. The exploder reports one
tick per plane written; a well of a few thousand planes would be a few thousand
queued Qt signals and plate repaints, so each well's ticks are folded into a
single monotonic 0 → 100 sweep by :class:`datasets.core.containers.WellFraction`
— the same class every other Datasets tool uses for the same job, so a dial
rises the same way whichever tool is filling it.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from datasets.core.dataset_paths import named_in_problem
from datasets.core.packed_form import per_well_progress
from datasets.czi_import.czi_import_compute import (
    ConversionParams,
    CziImportError,
    clear_run_marker,
    destination_problem,
    resolved_params,
    resume_state,
    source_files,
    strip_czi_suffix,
    write_done_marker,
    write_run_marker,
)
from pipeline.czi_explode import czi_shortfall_summary, explode_czi, short_stack_summary
from pipeline.czi_set import read_czi_set_safely
from pipeline.explode_common import ExplodeResult
from datasets.core.convert_marker import write_gap_record


def convert(
    src: Path | str,
    dest: Path | str,
    params: ConversionParams,
    *,
    log: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
    well_progress: Callable[[str, int, int], None] | None = None,
    status: Callable[[str], None] | None = None,
) -> str:
    """Convert *src* into ``<dest>/in`` and return a one-line summary.

    :func:`convert_with_result` for a caller that wants only the sentence, as the page does.
    """
    return convert_with_result(src, dest, params, log=log, is_cancelled=is_cancelled, progress=progress,
                               well_progress=well_progress, status=status)[0]


def convert_with_result(
    src: Path | str,
    dest: Path | str,
    params: ConversionParams,
    *,
    log: Callable[[str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    progress: Callable[[int, int], None] | None = None,
    well_progress: Callable[[str, int, int], None] | None = None,
    status: Callable[[str], None] | None = None,
) -> tuple[str, ExplodeResult]:
    """Convert *src* into ``<dest>/in``; the one-line summary, and what the exploder reports behind it.

    *status* receives a line naming the metadata pass in progress while no plane
    is being written (``pipeline.czi_explode.explode_czi``'s *status_fn*).

    *well_progress* receives ``(well, done, total)`` for one well's share of the
    conversion, quantised to whole percentage steps so a well holding thousands
    of planes emits at most 101 updates rather than one per plane.

    Raises :class:`pipeline.czi_explode.CziExplodeCancelled` if *is_cancelled*
    fires, :class:`~datasets.czi_import.czi_import_compute.CziImportError` when
    the destination cannot be used, and ``ValueError`` for an unsound source or
    an inconsistent mapping before writing. A metadata publication failure after
    archives are written leaves an explicit publication guard for matching
    resume, rather than presenting stale acquisition metadata as complete.
    """
    src, dest = Path(src), Path(dest)

    # The source-independent refusal first: it must come before the source is even read.
    named_in = named_in_problem(dest)
    if named_in:
        raise CziImportError(f"{dest}: {named_in}")
    # The Z choice this run makes, resolved against the files' depth: the markers record what
    # was done ("kept" for a stack nobody chose for), never the unset ``None``, and the
    # destination and resume checks compare the same value the run writes. The set is read
    # the way the run reads it, so a layout read here is a cache hit there.
    params = resolved_params(params, read_czi_set_safely(
        src, files=source_files(src, params), z_import=params.z_import))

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
        raise CziImportError(f"{dest}: {problem}")

    files = source_files(src, params)
    # Blank means the source names the experiment, and for a split-scene set
    # that is the *folder* — ``explode_czi`` decides it the same way. Naming a
    # multi-file plate after whichever member sorted first would stamp one
    # scene's well into every archive on the plate.
    experiment = params.experiment
    if not experiment and len(files) == 1:
        experiment = strip_czi_suffix(src.name)

    # A conversion that stopped part-way leaves whole wells behind — each
    # archive is published atomically, so what is there is finished and correct.
    # Finishing the rest is only safe when the settings match the run that wrote
    # them, since two mappings produce the same filenames from different images;
    # the marker is what records them. Written before the first archive and
    # dropped on success, so an interrupted run is the only state it describes.
    resuming = resume_state(dest, src, params).resumable
    write_run_marker(dest, src, params)

    result = explode_czi(
        src,
        dest / "in",
        files=files,
        well_source=params.well_source,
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
        workers=params.workers,
        log_fn=log,
        progress_fn=progress,
        well_progress_fn=per_well_progress(well_progress),
        status_fn=status,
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
    # Beside the data and in plain sight, not inside the marker: the
    # marker's contents are compared against a later run's settings to
    # decide whether this dataset may be topped up, so anything added to
    # it changes that answer. And a record of what is missing belongs
    # where somebody opening the folder will see it.
    write_gap_record(dest, result.images_missing, result.wells, result.gap_notes,
                     unreadable=result.images_unreadable)
    clear_run_marker(dest)
    channels = ", ".join(result.channels) if result.channels else "?"
    kept = (f" ({len(result.wells_resumed)} kept from an interrupted run)"
            if result.wells_resumed else "")
    summary = (
        f"Wrote {result.images_written} image(s) for {len(result.wells)} well(s)"
        f"{kept} (channels: {channels}) into {dest.name}/in — open it in Analyze "
        f"to process."
    )
    # Appended rather than logged only, because this line is what the page
    # shows when the run ends: a closing summary that reported the total
    # written and nothing else would read exactly like a complete plate, which
    # is the silent substitution CLAUDE.md §7 is about.
    shortfall = " ".join(part for part in (czi_shortfall_summary(result),
                                           short_stack_summary(result.z_short)) if part)
    return (f"{summary} {shortfall}" if shortfall else summary), result
