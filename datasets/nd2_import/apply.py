"""Qt-free executor for the ND2 converter.

Writes the per-plane TIFs into ``<destination>/in/`` by delegating to
:func:`pipeline.nd2_explode.explode_nd2`, threading the page's log, progress
and cancellation through. All the pixel work lives in the pipeline modules;
this one applies the converter's conventions (the ``dest/in`` layout, the
experiment token taken from the filename, the resume marker) and formats the
closing summary.

It also owns the *quantising* of per-well progress. The exploder reports one
tick per plane written; a well of a few thousand planes would be a few
thousand queued Qt signals and plate repaints, so each well's ticks are folded
into a single monotonic 0 → 100 sweep by
:class:`datasets.core.containers.WellFraction` — the same class every other
Datasets tool uses for the same job, so a dial rises the same way whichever
tool is filling it.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from datasets.core.dataset_paths import named_in_problem
from datasets.core.packed_form import per_well_progress
from datasets.nd2_import.nd2_import_compute import (
    ConversionParams,
    Nd2ImportError,
    clear_run_marker,
    destination_problem,
    resolved_params,
    resume_state,
    strip_nd2_suffix,
    write_done_marker,
    write_run_marker,
)
from pipeline.explode_common import ExplodeResult
from pipeline.nd2_explode import explode_nd2
from pipeline.nd2_read import read_nd2_layout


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
    """Convert *src* into ``<dest>/in`` and return a one-line summary.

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
    """Convert *src* into ``<dest>/in`` and answer the one-line summary and what the exploder reports behind it.

    *well_progress* receives ``(well, done, total)`` for one well's share of
    the conversion, quantised to whole percentage steps so a well holding
    thousands of planes emits at most 101 updates rather than one per plane.

    Raises :class:`pipeline.nd2_explode.Nd2ExplodeCancelled` if *is_cancelled*
    fires, :class:`~datasets.nd2_import.nd2_import_compute.Nd2ImportError` when
    the destination cannot be used, and ``ValueError`` for an unsound source or
    an inconsistent mapping — all of them before anything is written.
    """
    src, dest = Path(src), Path(dest)

    # The source-independent refusal first: it must come before the source is even read.
    named_in = named_in_problem(dest)
    if named_in:
        raise Nd2ImportError(f"{dest}: {named_in}")
    # The Z choice this run makes, resolved against the file's depth: the markers record
    # what was done ("kept" for a stack nobody chose for), never the unset ``None``, and
    # the destination and resume checks compares the same value the run writes.
    params = resolved_params(params, read_nd2_layout(src))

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
        raise Nd2ImportError(f"{dest}: {problem}")

    # Blank means the file names the experiment. A constant default would give
    # every plate converted here the same token, so two of them concatenated
    # later would be indistinguishable — and the filename is right there.
    experiment = params.experiment or strip_nd2_suffix(src.name)

    # A conversion that stopped part-way leaves whole wells behind — each
    # archive is published atomically, so what is there is finished and
    # correct. Finishing the rest is only safe when the settings match the run
    # that wrote them, since two mappings produce the same filenames from
    # different images; the marker is what records them. Written before the
    # first archive and dropped on success, so an interrupted run is the only
    # state it describes.
    resuming = resume_state(dest, src, params).resumable
    write_run_marker(dest, src, params)

    result = explode_nd2(
        src,
        dest / "in",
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
