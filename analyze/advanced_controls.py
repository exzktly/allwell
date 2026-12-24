"""The Analyze form's Advanced, Run scope, Auto-threshold, run-time detection and Remote options boxes, as control specs.

Each box is a spec over :class:`~analyze.form_state.AnalyzeFormState` and is rendered into the row its section builds
(``analyze.advanced_section``, ``analyze.well_scope``, ``analyze.storage_options``, ``analyze.form``,
``analyze.schema_section``, ``analyze.channel_rows``): the CSV prefix and the completeness check, the two image-storage
boxes, the thread, worker and tile boxes, the CPU and disk boxes, the scratch folder and its *Browse…*, the existing-output
choice and the three well lists, the auto-threshold switch with its method and control wells, the two run-time
detection boxes and the four Remote options boxes. A run reads the state; a restore that sets a box from code (a sidecar, a preset, a queued job) reaches
the state through the same change signal it always raised, and the binder shows a state it was handed.

Hand-built and why: nothing in these sections. (The footer's *Run on* pop-up and the Presets menu are the footer's own and
are explained in :mod:`analyze.run_footer` and :mod:`analyze.presets`.)
"""

from __future__ import annotations

from analyze.form_controls import AUTO_THRESHOLD_METHODS, options, row_check, row_choice, row_text
from services.remote_batch_step import UPLOAD_AHEAD_CHOICES
from ui import text_roles
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

# ── Advanced ─────────────────────────────────────────────────────────────────

_ADVANCED = k.card("Advanced")

SCRATCH_HELP = (
    "Where per-well working files (zip extraction and intermediate images) are "
    "written during a run. Blank uses {default}, the scratch folder in the "
    "app's own folder. Keep it on fast local storage: on a network drive a "
    "dropped session makes wells fail with 'Bad file descriptor'.")

#: The form's short version of ``pipeline.capacity.ALLOW_LOW_DISK_HELP``, which
#: is also the command line's --help text and says the same at length.
LOW_DISK_TIP = (
    "Start even when the disk check estimates the run will not fit. The "
    "estimate sizes from the largest image and gives no credit for "
    "compression, so it can refuse a run that would finish. When space really "
    "is tight, a roomier scratch folder or fewer wells in parallel is the fix.")

TILE_HELP = (
    "The largest tile side, in pixels, StarDist predicts on; a larger frame is "
    "split into tiles and stitched. 0 predicts the whole frame at once. An "
    "untiled ~4K frame can use several GB per worker, so lower this when "
    "parallel workers run out of memory (2048 splits a 4096-px frame 2×2).")

CSV_PREFIX = row_text("analyze_csv_prefix", "CSV prefix", "analyze.csv_prefix", _ADVANCED, width=160)

# On by default. The check reads back what the run wrote and records whether each well's output covers its input, which is
# what the Review Home page reports — without it a dataset carries no record of its own completeness and a partly-failed
# well is indistinguishable from a whole one on disk.
RUN_CHECK = row_check(
    "analyze_run_check", "Check completeness when the run finishes", "analyze.run_check", _ADVANCED,
    tooltip=("Compare what each well's input held with what its CSV and output "
             "archive cover, and record the result with the dataset. Takes "
             "seconds. Off, the dataset carries no completeness record."))

PHASE_REFERENCE_TIP = (
    "The phase / brightfield channel is never background-corrected, so its "
    "corrected image is the input image unchanged. Ticked, the run does not "
    "save it a second time into <WELL>_out.zip — Review shows the phase frame "
    "from the input archive in/<WELL>.zip instead, so keep the in/ folder with "
    "the dataset. Unticked, the phase image is resaved into the output archive "
    "as before. Measurements are identical either way.")

SOURCE_DTYPE_TIP = (
    "Ticked, corrected images are saved at the input's bit depth (8- or "
    "16-bit) instead of 32-bit float — about half the size. A frame whose "
    "values do not fit, or a floating-point input, stays 32-bit. Measurements "
    "are identical either way; images viewed in Review differ by at most half "
    "a count.")

PHASE_REFERENCE = row_check(
    "analyze_phase_reference", "Reference the phase input image instead of resaving it", "analyze.phase_reference",
    _ADVANCED, tooltip=PHASE_REFERENCE_TIP)
TOPHAT_SOURCE_DTYPE = row_check(
    "analyze_tophat_source_dtype", "Store corrected images at the input's bit depth", "analyze.tophat_source_dtype",
    _ADVANCED, tooltip=SOURCE_DTYPE_TIP)

TF_THREADS = row_text(
    "analyze_tf_threads", "Threads per worker", "analyze.tf_threads", _ADVANCED, width=40,
    hidden="the row's own label names it, and carries the tooltip")
WORKERS = row_text("analyze_workers", "Wells in parallel", "analyze.workers", _ADVANCED, width=40,
                   hidden="the row's own label names it, and carries the tooltip")
STARDIST_TILE_PX = row_text("analyze_stardist_tile_px", "Max tile size", "analyze.stardist_tile_px", _ADVANCED, width=40,
                            hidden="the row's own label names it, and carries the tooltip")
CPU_ONLY = row_check("analyze_cpu_only", "CPU only (disable GPU)", "analyze.cpu_only", _ADVANCED)
ALLOW_LOW_DISK = row_check("analyze_allow_low_disk", "Start even if the disk looks too small", "analyze.allow_low_disk",
                           _ADVANCED, tooltip=LOW_DISK_TIP)


def scratch_spec(default_label: str) -> ControlSpec:
    """The scratch folder's box, its placeholder naming the folder a blank one uses (read from the machine when the form
    is built: it is the app folder on this platform)."""
    return row_text("analyze_scratch_dir", "Scratch folder", "analyze.scratch_dir", _ADVANCED,
                    placeholder=f"(defaults to {default_label})", hidden="the subheading names it")


SCRATCH_BROWSE = ControlSpec(
    id="analyze_scratch_browse", kind=k.ACTION, label="Browse…", button=k.DEFAULT, place=_ADVANCED,
    on_press=lambda store: store.press("browse_scratch"))

# ── Run scope ────────────────────────────────────────────────────────────────

_SCOPE = k.card("Run scope")

#: The existing-output choice, ``(value, label)``. ``skip`` is the pipeline's default (neither flag); ``incremental`` and
#: ``force`` are its two flags.
EXISTING_OUTPUT_OPTIONS = (
    ("skip", "Skip it"),
    ("incremental", "Fill in what's missing"),
    ("force", "Redo it"),
)

EXISTING_OUTPUT_TIP = (
    "What a run does to a well whose output is already in the output folder.\n"
    "• Skip it (default): leave the well as it is.\n"
    "• Fill in what's missing: process only the fields and timepoints its "
    "output lacks and merge them in — how a crashed or partial run is "
    "finished. A well measured with other settings is refused; name it under "
    "Force these wells to measure it again.\n"
    "• Redo it: process every well from scratch and overwrite its output.")

ONLY_WELLS_TIP = (
    "Comma-separated wells to process — and no others. Every other well's "
    "output, and its records in pipeline_info.json, are left exactly as they "
    "are. The run refuses to start if a named well is not in the input. Empty "
    "means the whole plate.\n"
    "Combine with Fill in what's missing to finish partial wells, and with Force these "
    "wells to regenerate named ones. This field is never restored from a "
    "previous run's settings: a subset is a decision for this run only.\n"
    "A colon writes a rectangle of wells: A01:C06 is rows A–C, columns 1–6.")

SKIP_WELLS_TIP = (
    "Comma-separated wells to leave out of this run: they are not processed, "
    "and their output and records in pipeline_info.json are left exactly as "
    "they are. Every other well runs (or, with Only these wells, every well "
    "named there that is not skipped). A skipped well is skipped even if Force "
    "these wells names it. A named well the input does not hold is reported "
    "in the log. Never restored from a previous run's settings.\n"
    "A colon writes a rectangle of wells: A01:C06 is rows A–C, columns 1–6.")

FORCE_WELLS_TIP = (
    "Comma-separated wells to reprocess in full, whatever else the run "
    "decides. A well whose <WELL>_out.zip exists but whose measurements "
    "CSV is missing looks complete to an incremental run — its archive "
    "members are counted as already done — so only forcing it "
    "regenerates the CSV. Re-segments those wells and overwrites their "
    "outputs; everything else is unaffected.\n"
    "A colon writes a rectangle of wells: A01:C06 is rows A–C, columns 1–6.")

EXISTING_OUTPUT = row_choice(
    "analyze_existing_output", "If a well already has output", "analyze.existing_output", _SCOPE,
    options(EXISTING_OUTPUT_OPTIONS), tooltip=EXISTING_OUTPUT_TIP)
ONLY_WELLS = row_text("analyze_only_wells", "Only these wells", "analyze.only_wells", _SCOPE, placeholder="all wells",
                      tooltip=ONLY_WELLS_TIP)
SKIP_WELLS = row_text("analyze_skip_wells", "Skip these wells", "analyze.skip_wells", _SCOPE,
                      placeholder=text_roles.NOT_SET, tooltip=SKIP_WELLS_TIP)
FORCE_WELLS = row_text("analyze_force_wells", "Force these wells", "analyze.force_wells", _SCOPE,
                       placeholder=text_roles.NOT_SET, tooltip=FORCE_WELLS_TIP)

# ── Auto-threshold ───────────────────────────────────────────────────────────

_AUTO = k.card("Auto-threshold")


def method_is_controls(store) -> bool:
    return bool(store.read("analyze.auto_threshold")) and store.read("analyze.auto_threshold_method") == "controls"


AUTO_THRESHOLD = row_check(
    "analyze_auto_threshold", "On", "analyze.auto_threshold", _AUTO,
    tooltip=("Calculate cell-gating thresholds when the run finishes. On "
             "(default): a per-channel threshold is written with the dataset. "
             "Off: none are written and Cell Gating starts from its own defaults."))
AUTO_THRESHOLD_METHOD = row_choice(
    "analyze_auto_threshold_method", "Method", "analyze.auto_threshold_method", _AUTO,
    options(AUTO_THRESHOLD_METHODS.items()), visible=lambda store: bool(store.read("analyze.auto_threshold")),
    tooltip=("Otsu: split each channel's per-cell signal from image background, "
             "pooled across the dataset — no controls needed, but it cannot tell "
             "which cells are biologically positive.\n"
             "Positive / negative controls: sweep for the cut that best separates "
             "the two named wells."))
POS_CONTROL_WELL = row_text(
    "analyze_pos_control_well", "Positive control well", "analyze.pos_control_well", _AUTO, width=160,
    placeholder="e.g. B02", visible=method_is_controls,
    tooltip=("A well where the signal is known to be ON. Optional — but if you "
             "give one you must give the negative control too."))
NEG_CONTROL_WELL = row_text(
    "analyze_neg_control_well", "Negative control well", "analyze.neg_control_well", _AUTO, width=160,
    placeholder="e.g. B11", visible=method_is_controls,
    tooltip=("A well where the signal is known to be OFF. The threshold chosen "
             "for each channel is the one that best separates this well from the "
             "positive control."))

# ── Run-time detection ───────────────────────────────────────────────────────

AUTO_DETECT = row_check(
    "analyze_auto_detect", "Detect schema & channels at run time", "analyze.auto_detect", k.card("Filename schema"),
    tooltip=("For a queued run whose input does not exist yet. When the run "
             "starts, the filename schema and the channels are read from the "
             "input's filenames — or taken from the converter this job runs "
             "after — replacing what this form shows. The Segmentation channel "
             "below is segmented if the input carries it; otherwise one is "
             "chosen from the channel names (label-free runs segment the phase "
             "channel). If any of this cannot be decided, the run fails and "
             "says why. smFISH marks, the cytoplasm channel and the Cellpose "
             "nuclei channel are kept, and must name channels the input carries."))

ADD_DETECTED_TIP = (
    "When the run starts, read every filename in the input and add each channel "
    "it carries that is not listed above, using the filename schema the run "
    "uses. The channels listed above are always kept, in their order and with "
    "their roles; a channel added this way is quantified only. Use it when "
    "some plates carry extra channels, or when the input does not exist yet. "
    "If the filenames cannot be read for channels, the run fails and says why.")

ADD_DETECTED_CHANNELS = row_check(
    "analyze_add_detected_channels", "Also add channels found in the input at run time",
    "analyze.add_detected_channels", k.card("Channels"), tooltip=ADD_DETECTED_TIP)

# ── Remote options ───────────────────────────────────────────────────────────

_REMOTE = k.card("Remote options")

#: Why Dry-run cleanup is greyed while auto-delete is off (with no remote chosen it is hidden with its section).
DRY_RUN_UNUSED = "Turn on Auto-delete remote files when done to dry-run it"


def dry_run_unused(store) -> str | None:
    """Greyed while no remote is chosen or auto-delete is off (the state's ``remote_name`` and ``cleanup_remote``)."""
    if store.read("analyze.remote_name") is None:
        return ""                           # Local: hidden with the Remote options section
    return None if store.read("analyze.cleanup_remote") else DRY_RUN_UNUSED


BATCH_SIZE = row_text("analyze_remote_batch_size", "Batch size", "analyze.remote_batch_size", _REMOTE, width=40,
                      hidden="the row's own label names it, and carries the tooltip")
UPLOAD_AHEAD = row_choice(
    "analyze_remote_upload_ahead", "Upload ahead", "analyze.remote_upload_ahead", _REMOTE,
    options(UPLOAD_AHEAD_CHOICES), hidden="the row's own label names it, and carries the tooltip")

# ON by default: a remote that accumulates every run fills up, and a full volume is how a run silently loses
# FOV-groups. Only deletes after a verified-successful run, never failed work.
CLEANUP_REMOTE = row_check(
    "analyze_cleanup_remote", "Auto-delete remote files when done", "analyze.cleanup_remote", _REMOTE,
    tooltip=("Checked (default) = after a verified-successful run, delete both the "
             "per-run output dir AND the cached input on the remote, so a shared "
             "machine does not fill up. Unchecked = leave it untouched."))
# Log what auto-delete WOULD remove without removing it. Only enabled when auto-delete is checked.
DRY_RUN_CLEANUP = row_check(
    "analyze_dry_run_cleanup", "Dry-run cleanup (show what would be deleted, don't delete)", "analyze.dry_run_cleanup",
    _REMOTE, disabled=dry_run_unused,
    tooltip=("With auto-delete enabled, log path + file count + total bytes for "
             "each remote directory that WOULD be removed at end-of-run, without "
             "removing anything. Useful for confirming what auto-delete will do "
             "on a shared remote before committing to it."))

#: What a row says of its control where the row, and not the control, carries the tooltip, by the control's id.
ROW_HELP: dict[str, str] = {
    TF_THREADS.id: (
        "TensorFlow threads each worker may use. 0 picks 4 (2 on a Mac using Metal), capped at the cores "
        "available."),
    WORKERS.id: (
        "How many worker processes run at once, each on one well. 0 divides the available cores by the "
        "threads per worker."),
    BATCH_SIZE.id: (
        "Process this many wells at a time on the remote; Upload ahead says how much of the next batch is "
        "sent while one runs. 0 sends one well per worker, worked out from the Workers field or the CPUs and "
        "GPUs in the scheduler command; the run log says what it chose."),
    UPLOAD_AHEAD.id: (
        "What of the next batch is uploaded while one runs on the node.\n"
        "• Whole next batch while one runs (the default): the node never waits for an upload after the first "
        "batch; the remote holds about two batches of input (2N wells).\n"
        "• One well as each finishes: one well of the next batch is uploaded in place of each finished well "
        "removed from the remote, so the remote holds about one batch (N); the node may wait for the rest "
        "when a batch ends. A nanowell run keeps a batch's wells until it ends, so its next batch goes up "
        "then.\n"
        "• Nothing ahead: each batch is uploaded only after the one before it has finished."),
    STARDIST_TILE_PX.id: TILE_HELP,
}

SPECS: tuple[ControlSpec, ...] = (
    CSV_PREFIX, RUN_CHECK, PHASE_REFERENCE, TOPHAT_SOURCE_DTYPE, TF_THREADS, WORKERS, STARDIST_TILE_PX, CPU_ONLY,
    ALLOW_LOW_DISK, SCRATCH_BROWSE, EXISTING_OUTPUT, ONLY_WELLS, SKIP_WELLS, FORCE_WELLS, AUTO_THRESHOLD,
    AUTO_THRESHOLD_METHOD, POS_CONTROL_WELL, NEG_CONTROL_WELL, AUTO_DETECT, ADD_DETECTED_CHANNELS, BATCH_SIZE,
    UPLOAD_AHEAD, CLEANUP_REMOTE, DRY_RUN_CLEANUP)
