"""The one list of files a remote run needs on the worker, and where they are.

Lifted out of ``services/remote_runner`` because it is a *data* declaration
with no behaviour, and because the two guards over it were in direct tension:
``tests/test_remote_manifest`` requires an entry for every new ``pipeline/`` or
``util/`` module, while ``tests/test_monolith_budgets`` caps
``remote_runner.py``'s length — so adding a required entry could fail the
budget, and the budget could only be met by not adding it. Here, a new entry
costs the runner nothing.

``remote_runner`` re-exports ``_REQUIRED_REMOTE_FILES``, so every existing
importer — ``services/remote_bootstrap``, the PyInstaller spec, the manifest tests
and the several ``util/`` and ``pipeline/`` docstrings that cite it by that
path — keeps working unchanged. A re-export is a binding, though: a test that
patches the name on ``remote_runner`` will not be seen by a reader that
imports it from here.

:func:`repo_root` is the directory those paths are relative to. It lives beside
the list because it is that list's other half, and because more than one stage
of a remote run needs it — the runner syncs the files from it, the batched
process puts it on ``sys.path`` to run the pipeline's threshold pass locally —
so it cannot live in either without the other importing it.
"""

from __future__ import annotations

from pathlib import Path


def repo_root() -> Path:
    """Absolute path to the repo root from which required-file paths
    are resolved. Single source of truth used by the runner and the
    bootstrap script's Python helpers."""
    return Path(__file__).resolve().parent.parent

# Files this framework needs on the remote in order to run the pipeline.
# Kept minimal on purpose: process_microscopy.py plus its local-module
# imports, plus the requirements list (so the bootstrap script knows what
# pip-installs to do). Paths are relative to the repo root.
#
# Synced before every run by :meth:`RemoteRunner.spawn` so a user who
# edits any of these files locally doesn't end up running stale code on
# the remote — the per-run cost is a few hundred KB and a quick rsync
# stat-pass when nothing changed.
_REQUIRED_REMOTE_FILES: tuple[str, ...] = (
    "process_microscopy.py",
    # The app's version, which the pipeline writes into each well's completion seal
    # (`pipeline.run_report.seal_well_complete`) so a reuse across builds is named in the log.
    "version.py",
    # General Qt-free utilities (well-token parsing, logged-swallow) imported by
    # process_microscopy at module top level, so the remote needs the package.
    "util/__init__.py",
    "util/aw_safe.py",
    "util/background_defaults.py",
    # Every captured subprocess with a timeout goes through it (the pipeline's nvidia-smi and Slurm probes among
    # them), so that a timeout returns at the timeout on Windows too.
    "util/bounded_run.py",
    # The environment and process flags another Python is started with: the app gives Motile Tracker's Python and the
    # tracking step's on this computer the same clean copy.
    "util/foreign_python.py",
    # Versioned acquisition metadata is stdlib-only and shared by input readers.
    "util/acquisition_record.py",
    # The words of a plane count, a plane list and a stride, which the converters' run logs and the record's sentences share.
    "util/z_words.py",
    # The tracking models' names and which of them link a whole volume, read by the step and by the run's own info block.
    "util/track_models.py",
    # The sentences that say why a volume's distances cannot be in 3-D, written into a well's tracking record by the step
    # and shown by the Spatial page: one module, so the two cannot word it differently.
    "util/distances_3d_reason.py",
    # Nanowell addressing and geometry are Qt-free; the manifest mirrors
    # these packages even while their only callers are synthetic tests.
    "util/nanowell_address.py",
    # Anchors a person set by hand for wells whose central square the run could not find, read by the
    # nanowell task beside the acquisition record.
    "util/nanowell_anchors.py",
    # One `os.scandir` in place of a `stat` per directory entry. Client-side
    # only — its importers are the Analyze input scan and the remote runner's
    # own staging, both of which run here — but the manifest must list every
    # ``util/`` file so the completeness guard (test_remote_manifest) passes.
    "util/dir_scan.py",
    # Per-well CSVs are gzipped when a well finishes, and every CSV reader and
    # writer in the pipeline goes through this to treat .csv / .csv.gz as one file.
    "util/csv_gz.py",
    # The retry-with-backoff shield behind every pipeline write that lands on
    # the output volume (pipeline.io imports it at module scope).
    # Rebinds sys.stdout / sys.stderr when a frozen windowed build nulls them;
    # imported by process_microscopy at module load (and by well_plate_zipper). A
    # remote run never hits the frozen-windowed case, but the manifest must list
    # every ``util/`` file so the completeness guard (test_remote_manifest) passes.
    # Reduces a metadata label to a filename token; all three converters name
    # their images through it.
    "util/filename_token.py",
    "util/frozen_io.py",
    "util/retry_io.py",
    # The one atomic JSON write. ``pipeline/run_report`` and
    # ``process_microscopy`` both replace ``pipeline_info.json`` through it on
    # the remote, so the remote genuinely needs this one.
    "util/json_write.py",
    # Serpentine plate-position labelling for packed OME-TIFF input. The
    # de-interleave runs client-side (before any remote sync), so a remote run
    # never imports this — but the manifest must list every ``util/`` file so
    # the completeness guard (test_remote_manifest) passes.
    "util/plate_grid.py",
    "util/schema.py",
    # FOV-token numeric ordering, imported by process_microscopy
    # (``_collect_available_fovs``) so the remote run needs it.
    "util/fov.py",
    # Channel-name → role heuristic (converter + Analyze). Client-side only, but
    # the manifest mirrors every ``util/`` file.
    "util/channel_roles.py",
    # Filename-schema inference for the Analyze input scan; client-side only.
    "util/schema_infer.py",
    "util/timepoint.py",
    # The one string naming the configuration a well's output was produced
    # under, so a re-run with different settings is not answered "already
    # done". Both the worker host and the client compute it, and they have to
    # agree, so the module has to be the same one on both sides.
    "util/settings_digest.py",
    # The per-user folder for local logs and caches; pipeline.scan_cache asks
    # it where the CZI scan cache lives, so the worker needs it too.
    "util/state_dir.py",
    # The local half of the delete layer: ``pipeline.stardist_cache`` and ``pipeline.io`` remove what they made
    # through it, on the worker as well as here.
    "util/safe_delete.py",
    "util/well_token.py",
    # Free-space primitives + the single wording for a volume that filled. The
    # retry shield below rewrites an ENOSPC through it, so a remote run that
    # runs its output volume dry says which volume and how much is left.
    "util/disk_space.py",
    # "Would the pipeline group this file as input?" — one set, read by
    # process_microscopy's scanners and by this module's upload planner.
    "util/image_exts.py",
    # Atomic + verified publication of the per-well archives, imported by
    # process_microscopy and pipeline.io — without it the remote run aborts
    # before it compresses its first well.
    "util/zip_write.py",
    # The in-place append journal and its crash recovery, which the Analyze
    # runner calls before reading a dataset; listed because the manifest
    # mirrors every ``util/`` file.
    "util/zip_append.py",
    # Whether the process a journal names is still running; ``util.zip_append``
    # imports it.
    "util/process_identity.py",
    # The dataset's append-only provenance log. Written client-side only — a
    # remote run's events are appended locally by the Analyze runner — so the
    # worker never imports it; listed because the manifest mirrors every
    # ``util/`` file.
    "util/provenance_log.py",
    # The Qt-free ``pipeline`` package: analysis-domain modules (background math,
    # auto-threshold, flat-field, shape-feature catalog) + the Cellpose/StarDist
    # segmenters and atomic writers. process_microscopy re-imports it at module
    # top level (Torch/TensorFlow stay lazy), so the remote needs the whole
    # package or the run aborts with ModuleNotFoundError.
    "pipeline/__init__.py",
    "pipeline/nanowell_lattice.py",
    "pipeline/tile_grid.py",
    "pipeline/tile_register.py",
    "pipeline/nanowell_detect.py",
    "pipeline/nanowell_infer.py",
    "pipeline/nanowell_sites.py",
    "pipeline/nanowell_measure.py",
    "pipeline/nanowell_inspect.py",
    "pipeline/nanowell_frames.py",
    "pipeline/nanowell_identity.py",
    "pipeline/nanowell_square_calibration.py",
    "pipeline/nanowell_reference.py",
    "pipeline/nanowell_run.py",
    "pipeline/nanowell_task.py",
    "pipeline/nanowell_pattern_record.py",
    "pipeline/nanowell_preview.py",
    # The Z-stack reader, reducer and writer; pipeline/io.py imports it.
    "pipeline/zstack.py",
    # What a run records about its Z handling, and the page-0 key the whole-well skip accepts; standard library only,
    # so the remote client reads it too (services/remote_finished_wells.py).
    "pipeline/zstack_load.py",
    # The shared whole-volume path (V1b): plan, load, correct, segment per plane, link, quantify. The orchestrator imports
    # them at module scope, so a remote run needs every one.
    "pipeline/zstack_volume.py",
    "pipeline/zstack_link.py",
    "pipeline/zstack_quantify.py",
    # Per-cell 3-D geometry (footprints, voxel-mean centroids, centre plane) and the bright-region areas, both imported by
    # the quantification above and by process_microscopy.
    "pipeline/zstack_cells.py",
    "pipeline/region_areas.py",
    # The classical segmenter and the smFISH spot filter, each applied to one plane (process_microscopy and the volume path).
    "pipeline/classical_segment.py",
    "pipeline/smfish_filter.py",
    "pipeline/zstack_record.py",
    # The settings a run states in its log before it starts (process_microscopy.main).
    "pipeline/run_settings_log.py",
    # What a compressed TIF whose decoder is not installed says; pipeline/io.py and pipeline/zstack.py raise it.
    "pipeline/tiff_codecs.py",
    # The tables a tracked well is made of: the derived track columns, the per-track table, the files
    # under out/tracks/ and the key that says whether they are current. The tracking step runs on the host and
    # writes through it, so the host needs the module beside pipeline/tracking.py.
    "pipeline/track_tables.py",
    # The public datasets' records and fetcher. Nothing on the host imports them today; they are listed because
    # util/ is synced file by file and the manifest holds every file of it (tests/test_remote_manifest.py).
    "util/public_archives.py",
    "util/public_data.py",
    # The tracking step itself: reads a well's label and raw stacks, corrects drift and links. The pipeline starts
    # it as `python -m pipeline.tracking` on the host.
    "pipeline/tracking.py",
    # The cleanup of doubtful divisions the step applies to the linker's edges before they become tracks.
    "pipeline/track_divisions.py",
    # Starts that step for each finished well, from the pipeline itself: process_microscopy imports it.
    "pipeline/tracking_launch.py",
    # The check of a Python chosen for tracking, run there as `python -m pipeline.tracking_check`.
    "pipeline/tracking_check.py",
    # What both of those start to end with the process that launched them.
    "pipeline/launcher_watch.py",
    # The lock between a node's worker processes: tracking_launch runs the step one well at a time, and
    # nanowell_tiles copies an archive one worker at a time. A host without it could import neither.
    "pipeline/file_lock.py",
    # The filename-schema indices process_microscopy writes into pipeline_info.json.
    "pipeline/pipeline_info_schema.py",
    "pipeline/auto_threshold.py",
    # The post-run pass over that sampler: which estimator this run's
    # arguments call for, and the merge into pipeline_info.json.
    # process_microscopy re-exports it and calls it at the end of every
    # run, remote included.
    "pipeline/auto_threshold_pass.py",
    "pipeline/background.py",
    "pipeline/capacity.py",
    # The pipeline's argparse declaration. The remote runs process_microscopy,
    # which imports it at module scope, so a missing file here aborts the run
    # with ModuleNotFoundError before it reads a single image.
    "pipeline/cli_args.py",
    "pipeline/cellpose.py",
    # Cellpose 4's masks for a batch of nanowell crops, built together. Imported by
    # pipeline/cellpose.py inside the batched segment call, so a host without it
    # fails on the first nanowell rather than at start-up.
    "pipeline/cellpose_masks.py",
    # Threads inside a nanowell worker (locating timepoints, measuring tiles) and
    # the lock its segmenter sits behind. Imported by pipeline/nanowell_run.py.
    "pipeline/nanowell_parallel.py",
    # A well's kept cell masks, keyed on the segmenter's input: the nanowell task reads and writes them.
    "pipeline/nanowell_masks.py",
    # Each timepoint's located result, written by every nanowell run and taken as it is from a named Reuse
    # registration folder. Imported by pipeline/nanowell_task.py at module scope.
    "pipeline/nanowell_located.py",
    # Each counted cell's outline, written beside the cell table for Review. Imported by
    # pipeline/nanowell_run.py and pipeline/nanowell_task.py at module scope.
    "pipeline/nanowell_outlines.py",
    # The fused nanowells' images: an edge site's holding tile, a seam site's blended crop.
    # Imported by pipeline/nanowell_run.py.
    "pipeline/nanowell_seams.py",
    # A well's tiles read once and kept until measured, or the archive copied to
    # the node's own disk. Imported by pipeline/nanowell_task.py at module scope.
    "pipeline/nanowell_tiles.py",
    # Which folders are the node's own disk, and where a Slurm job's scratch goes
    # there. Imported by pipeline/nanowell_tiles.py at module scope and by
    # pipeline/io.scratch_base_for, so every remote run needs it.
    "pipeline/node_disk.py",
    # Worker count, threads per worker and the Cellpose GPU plan. Imported by
    # process_microscopy at module scope, so the remote needs it to start.
    "pipeline/parallelism.py",
    # The Slurm node-specs line plan_parallelism logs inside a job.
    "pipeline/slurm_node.py",
    # The one definition of "is this well complete", shared by the end-of-run
    # check and the Datasets Validate tool.
    "pipeline/completeness.py",
    # The failure records in errors/: written by the worker, and retired there
    # when a well it seals had records from an earlier run.
    "pipeline/error_records.py",
    # The blank-well sampler and the two model builders behind
    # --flatfield/--background empty_well. The remote genuinely runs these:
    # a batched run reads its blank out of --background_dir on the worker.
    "pipeline/empty_well.py",
    # Per-field image-quality metrics, computed inside the quantification
    # pass, so the remote worker genuinely needs it.
    "pipeline/field_quality.py",
    # Its stdlib-only half: the per-well record, the collected block and
    # the merge the remote fetch performs. Imported by the remote client
    # itself, which is why it may not reach the imaging stack.
    "pipeline/field_quality_record.py",
    # The pretrained-weights cache and its cross-process download lock.
    # process_microscopy re-exports these; the remote worker loads the
    # model through them on every run.
    "pipeline/stardist_cache.py",
    "pipeline/flatfield.py",
    # Which requested corrections a field did not get: flatfield, background and
    # the field-quality record import it at module scope.
    "pipeline/correction_shortfall.py",
    # Per-FOV resume checkpoints, keyed on the output directory and the run's
    # settings so one plate cannot resume another's intermediates.
    "pipeline/fov_checkpoint.py",
    # The zips-only input check (and its refusal); process_microscopy
    # imports it at module scope.
    "pipeline/input_layout.py",
    "pipeline/incremental_keys.py",
    # Which of a well's FOV-groups were processed to the end, recorded beside
    # its output (`.aw_done/`): the well task writes it, and the completeness
    # record and the incremental done-set read it.
    "pipeline/done_groups.py",
    "pipeline/well_skip.py",
    # The per-worker process settings ``_worker_init`` makes (the open-file limit).
    "pipeline/worker_env.py",
    "pipeline/io.py",
    # A zip-mode well's images, read from the archive in place one field at a
    # time. process_microscopy imports it at module scope.
    "pipeline/zip_members.py",
    # The per-FOV image writer and the two storage options it applies
    # (--phase_output / --tophat_dtype); process_microscopy and cli_args
    # import them at module scope.
    "pipeline/output_images.py",
    "pipeline/output_policy.py",
    # Packed OME-TIFF de-interleave. Runs client-side before remote sync (the
    # remote receives ordinary loose TIFs), but listed so the manifest stays a
    # complete mirror of ``pipeline/`` per test_remote_manifest.
    # The Zeiss CZI reader and its per-well explode. Like ``ome_explode``
    # both run client-side — the remote receives per-well archives that are
    # already converted — but the manifest mirrors every ``pipeline/`` file,
    # so they are listed rather than made exceptions nobody can see.
    "pipeline/czi_read.py",
    "pipeline/czi_set.py",
    "pipeline/czi_explode.py",
    "pipeline/czi_acquisition.py",
    "pipeline/converter_record.py",
    "pipeline/ome_acquisition.py",
    # How a plate's files are read at once — across worker processes, because
    # reading one is a Python parser rather than a wait. ``czi_set`` imports
    # it at module scope, so it travels with it whether or not a remote run
    # ever scans a plate.
    "pipeline/scan_pool.py",
    # The Nikon ND2 adapter. Unlike the CZI reader this is a thin layer over
    # the `nd2` package rather than a parser; like the other two it runs
    # client-side, and is listed because the manifest mirrors every
    # ``pipeline/`` file rather than carrying exceptions nobody can see.
    "pipeline/nd2_read.py",
    "pipeline/nd2_explode.py",
    # What the exploders share: the member-name rule, the resume check, the
    # worker split, the timepoint plan and the in-memory TIFF encode.
    "pipeline/explode_common.py",
    # The elapsed-hour naming, which ``explode_common`` re-exports. Its own
    # module because it is the only part of that one a header scan needs, and
    # ``explode_common`` imports numpy and tifffile — which a spawned scan
    # worker would then pay for once per process.
    "pipeline/timepoints.py",
    # Where a plate's parsed headers are remembered between sessions, so a
    # folder reopened costs no parsing. Client-side like the converters it
    # serves, and listed because the manifest mirrors every ``pipeline/`` file
    # rather than carrying exceptions nobody can see.
    "pipeline/scan_cache.py",
    "pipeline/ome_explode.py",
    # The loose-TIF grouping pre-pass, spawned as a subprocess. Like
    # ``ome_explode`` it runs client-side — the remote is sent per-well archives
    # that are already grouped — but the manifest mirrors every ``pipeline/``
    # file, so it is listed rather than made an exception nobody can see.
    "pipeline/well_plate_zipper.py",
    "pipeline/run_report.py",
    # Where the settings digest is recorded beside each well's output, and
    # the reuse decision that reads it back — consulted by both skip
    # predicates, so a remote run needs it as much as a local one.
    "pipeline/settings_record.py",
    # The sidecar blocks the user owns (cell_gating / sample_definitions /
    # ratios / notes), shared by write_pipeline_info and the end-of-run fetch.
    "pipeline/sidecar.py",
    "pipeline/plate_sources.py",
    "pipeline/shape_features.py",
    "pipeline/stardist.py",
    # Cooperative wind-down: the remote pipeline catches SIGTERM and finishes
    # the FOV-groups in flight instead of dying, so a suspended remote run
    # leaves the same resumable output a local one does.
    "pipeline/suspend.py",
    "pipeline/threshold_optimize.py",
    # v5.2.1: headless-only requirements (no PySide6/pyobjc/pyinstaller
    # — the remote doesn't run the GUI). See requirements.txt for
    # the GUI superset.
    "requirements-remote.txt",
    "requirements-remote-cellpose.txt",
    # The tracking requirements, installed into the Cellpose env by the bootstrap's own tracking step.
    "requirements-remote-tracking.txt",
)
