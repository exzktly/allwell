"""The pipeline's command line, declared in one place.

``process_microscopy.build_parser`` is a 370-line data declaration with no
behaviour: every option the pipeline takes, its default, and its help text.
It moved out of ``process_microscopy`` for the reason the upload manifest
moved out of ``remote_runner`` — that module carries a line budget whose
whole point is that a cohesive block leaves rather than the file growing,
and a parser that must gain an option cannot be in tension with it.

It is also read as a **roster** rather than run. ``util.settings_digest``
keys the reuse decision on this parser's destinations, and
``tests/test_reuse_is_keyed_on_the_settings.py`` requires every option here
to be classified as either changing the numbers or not. Having the
declaration in its own module makes that relationship visible: this file is
the list, and that roster is the list of what each entry means.

``process_microscopy`` re-exports ``build_parser``, so every call site and
test keeps importing it from where it always did.
"""

from __future__ import annotations

from pipeline.field_quality_record import FOCUS_COLUMN as _FOCUS_COLUMN

import argparse
import math
from pathlib import Path

from pipeline.background import BACKGROUND_METHODS, DEFAULT_BACKGROUND_METHOD
from pipeline.capacity import ALLOW_LOW_DISK_HELP
from pipeline.output_policy import (
    DEFAULT_PHASE_OUTPUT, DEFAULT_TOPHAT_DTYPE,
    PHASE_OUTPUT_CHOICES, TOPHAT_DTYPE_CHOICES,
)
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP, SCHEMA_FIELDS

#: Declaration-level defaults, here rather than in ``process_microscopy``
#: because that module imports this one and the other direction would cycle.
#: ``process_microscopy`` re-exports both.
DEFAULT_SEGMENTATION_METHOD = "stardist_nuclei"
FLATFIELD_MODES = ("none", "empty_well", "gaussian", "basic")

__all__ = [
    "DEFAULT_SEGMENTATION_METHOD", "FLATFIELD_MODES", "build_parser",
]


def _positive_micrometres(text: str) -> float:
    """*text* as a finite length above zero (argparse's ``type`` for a size in micrometres), else an argparse error."""
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of micrometres") from None
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError(f"{text!r} is not a length above zero")
    return value


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=(
            "Parallel StarDist nuclei segmentation + GFP quantification. "
            "Accepts a flat directory of images, a directory of per-well "
            "zip files (A01.zip … H12.zip), or a directory of per-well "
            "subfolders (A01/ … H12/)."
        ),
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    p.add_argument("--input_dir",  type=Path, required=True,
                   help="Directory of images, per-well zip files, or per-well subfolders")
    p.add_argument("--output_dir", type=Path, default=Path("results"),
                   help="Destination for CSVs, masks, overlays, and output folders/zips")
    p.add_argument("--scratch_dir", type=Path, default=None,
                   help="Directory for per-well working files (zip extraction, "
                        "intermediate images, FOV checkpoints). Overrides "
                        "$ALLWELL_SCRATCH_DIR; both default to the app folder's "
                        "scratch — ~/.allwell/scratch, or "
                        "%%LOCALAPPDATA%%\\allwell\\scratch on Windows. "
                        "Keep this on fast LOCAL storage — pointing it at a "
                        "network mount puts the run's bulk I/O on a volume whose "
                        "dropped sessions surface as 'Bad file descriptor'.")
    p.add_argument("--scratch_fallback_dir", type=Path, default=None,
                   help="Where per-well working files go when neither --scratch_dir nor "
                        "$ALLWELL_SCRATCH_DIR names a folder and, inside a Slurm job, no "
                        "node-local disk qualifies — in place of the app folder's "
                        "scratch. The remote runner passes the run's own output folder, "
                        "so a host's scratch folder and the node's own disk both come first.")

    p.add_argument("--suspend_file", type=Path, default=None,
                   help="A file whose appearance asks this run to suspend: stop "
                        "taking on new FOV-groups, finish the ones in flight, "
                        "write each started well's CSV and out.zip, and exit 0 — "
                        "exactly what SIGTERM does. For hosts a signal cannot "
                        "reach reliably, such as a remote run behind ssh, "
                        "'conda run' or a scheduler. Its creator clears it "
                        "before the run starts; the pipeline only reads it.")

    p.add_argument("--nuclear_token", default="NIR",
                   help="Channel token identifying nuclear-channel files "
                        "(used for segmentation and quantified like other channels)")
    p.add_argument("--fluor_tokens", nargs="+", default=["GFP"],
                   metavar="TOKEN",
                   help="One or more channel tokens identifying fluorescent "
                        "channels to quantify (e.g. GFP mCherry DAPI). "
                        "Each token produces its own intensity columns in the CSV.")
    p.add_argument(
        "--segmentation_method",
        default=DEFAULT_SEGMENTATION_METHOD,
        choices=("stardist_nuclei", "stardist_seeded_watershed_cell",
                 "cellpose", "cellpose_labelfree", "classical_threshold"),
        help=(
            "Segmentation routine, run on the --nuclear_token channel (any "
            "fluorescent or brightfield channel) unless noted. 'stardist_nuclei' "
            "(default) and 'stardist_seeded_watershed_cell' (StarDist seeds + "
            "cytoplasm watershed) need a fluorescent stain. 'cellpose' is general "
            "Cellpose (tune --cellpose_model/diameter/flow/cellprob, optional "
            "--cellpose_nuclei_channel). 'classical_threshold' is a foreground threshold (--classical_foreground) + "
            "watershed. 'cellpose_labelfree' is a Cellpose cyto3 preset that "
            "segments the --phase_token (brightfield) channel."
        ),
    )
    # Imported here, not at module scope: the form imports this module, and the segmenter pulls in scipy and scikit-image.
    from pipeline.classical_segment import DEFAULT_FOREGROUND, DEFAULT_NUCLEUS_UM, FOREGROUND_METHODS, SEED_METHODS

    p.add_argument(
        "--classical_foreground",
        default=DEFAULT_FOREGROUND,
        choices=tuple(FOREGROUND_METHODS),
        help=(
            "How the 'classical_threshold' segmenter cuts the foreground, one of pipeline.classical_segment.FOREGROUND_METHODS. "
            "'otsu' is Otsu's threshold; 'li' is Li's minimum cross-entropy threshold; 'li_otsu_switch' (default) is Li's, "
            "with Otsu's on a field where Li's foreground would cover more than 0.2 of the image (a sparse field, where Li "
            "floods the background). Read by no other segmentation method."
        ),
    )
    p.add_argument(
        "--classical_seeds",
        default=None,
        choices=tuple(SEED_METHODS),
        help=(
            "How the 'classical_threshold' segmenter places one marker per nucleus before the watershed, one of "
            "pipeline.classical_segment.SEED_METHODS. 'h_maxima' seeds every peak of the distance map that stands "
            "a fifth of the nucleus radius (--expected_nucleus_um) above the saddle to a higher one, so touching nuclei are "
            "split; 'spacing' keeps one seed per 8 um neighbourhood, which merges touching nuclei closer than that. "
            "Not given: 'h_maxima', or 'spacing' when the pixel size is not known (a depth in micrometres cannot be scaled "
            "without it, and the run says so). Read by no other segmentation method."
        ),
    )
    p.add_argument(
        "--expected_nucleus_um",
        type=_positive_micrometres,
        default=DEFAULT_NUCLEUS_UM,
        help=(
            "The typical diameter of a nucleus, in micrometres, which the 'h_maxima' seed rule scales its depth by "
            "(a fifth of the radius): a smaller nucleus splits touching neighbours by a shallower dip. 10 um reproduces a "
            "fixed depth of 1 um. Read by the 'classical_threshold' segmenter's 'h_maxima' rule only."
        ),
    )
    p.add_argument(
        "--phase_token",
        default="",
        help=(
            "Channel token of the phase / brightfield image. Under every method "
            "this channel skips flat-field and background correction and is "
            "resaved from the original; the 'cellpose_labelfree' preset also "
            "segments it. It may not equal --nuclear_token (or --cytoplasm_token) "
            "under any other method."
        ),
    )
    p.add_argument(
        "--cellpose_model",
        default="cpsam",
        choices=("cpsam", "cyto3", "cyto2", "cyto", "nuclei"),
        help=("Cellpose model for --segmentation_method=cellpose. cpsam (the default) is Cellpose-SAM, "
              "Cellpose 4's model; the others are Cellpose 3's and are refused on a Cellpose 4 install."),
    )
    p.add_argument(
        "--cellpose_diameter",
        type=float,
        default=0.0,
        help=("Cellpose cell diameter in px. Each image is resized by 30/diameter "
              "before segmenting, so small values are slower. 0 = no resize "
              "(the model's own 30 px); the size is not estimated."),
    )
    p.add_argument(
        "--cellpose_flow_threshold",
        type=float,
        default=0.4,
        help="Cellpose flow_threshold (mask recovery tolerance).",
    )
    p.add_argument(
        "--cellpose_cellprob_threshold",
        type=float,
        default=0.0,
        help="Cellpose cellprob_threshold (cell probability cut).",
    )
    p.add_argument(
        "--cellpose_nuclei_channel",
        default="",
        help="Optional fluor token used as Cellpose's nucleus channel "
             "(channels=[seg, nucleus]) for cyto models; empty = grayscale.",
    )
    p.add_argument(
        "--cytoplasm_token",
        default="",
        help=(
            "Channel token used as cytoplasm image for watershed mode. "
            "Required when --segmentation_method=stardist_seeded_watershed_cell. "
            "In watershed mode this channel is also quantified."
        ),
    )
    p.add_argument(
        "--min_nucleus_area_px",
        type=int,
        default=50,
        help="Minimum StarDist nucleus area (pixels) kept as watershed seeds.",
    )

    p.add_argument("--filename_schema", default=DEFAULT_SCHEMA,
                   help=(
                       "Colon-separated ordered field names describing the "
                       "filename structure.  Each token must be one of: "
                       + ", ".join(SCHEMA_FIELDS) + ".  "
                       "'channel' and 'well' must each appear exactly once.  "
                       "Slots whose content is not needed should be labelled "
                       "'ignore'.  "
                       "\"z\" marks a slot that numbers Z-planes of one image; "
                       "the run refuses such files (Datasets → Zip loose folder stacks them).  "
                       f"Default: '{DEFAULT_SCHEMA}' matches the convention "
                       "Exp01_NIR_B03_F001_02d04h30m.tif"
                   ))
    p.add_argument("--filename_sep", default=DEFAULT_SEP,
                   help=(
                       "Single character that separates fields in image "
                       f"filenames.  Default: '{DEFAULT_SEP}'"
                   ))

    p.add_argument("--tophat_radius_nir", type=int, default=None,
                   help="Background radius for the nuclear channel (pixels): the "
                        "top-hat structuring element, the robust_mesh scale, the "
                        "FFT cutoff. Absent: 100 px, except for --background "
                        "robust_mesh when the pixel size is known (the acquisition "
                        "record's, or --pixel_size_um), where it is 60 um in "
                        "pixels. A value given is used as given.")
    p.add_argument("--tophat_radius_fluor", type=int, default=None,
                   help="The same radius, applied to every fluorescent channel "
                        "(pixels). Absent: as --tophat_radius_nir.")
    p.add_argument("--fft_small_nir", type=int, default=0,
                   help="For --background=fft_bandpass: small-structure (high-"
                        "frequency) cutoff for the nuclear channel (pixels). 0 "
                        "= high-pass only (no denoise); >1 attenuates features "
                        "smaller than this for a true band-pass.")
    p.add_argument("--fft_small_fluor", type=int, default=0,
                   help="For --background=fft_bandpass: small-structure (high-"
                        "frequency) cutoff applied to every fluorescent channel "
                        "(pixels). 0 = high-pass only.")
    p.add_argument("--mesh_ratio", type=float, default=3.0,
                   help="For --background=robust_mesh: tile size as a fraction of "
                        "the radius (tile = radius / mesh_ratio). Larger → "
                        "coarser, smoother background. Default 3.0.")
    p.add_argument("--mesh_sigma", type=float, default=3.0,
                   help="For --background=robust_mesh: per-tile sigma-clip "
                        "threshold. Smaller rejects bright object pixels more "
                        "aggressively (crowded fields). Default 3.0.")
    p.add_argument("--no_tophat_nir", action="store_true",
                   help="Disable white top-hat on the nuclear channel")
    p.add_argument("--no_tophat_fluor", action="store_true",
                   help="Disable white top-hat on all fluorescent channels")
    p.add_argument("--smfish_tokens", nargs="*", default=[],
                   help="Fluorescent channel tokens containing smFISH data. "
                        "A LoG spot-enhancement kernel is applied after tophat.")
    p.add_argument("--shape_features", nargs="*", default=[],
                   help="Per-cell shape features to emit as shape_<feature> columns "
                        "(e.g. eccentricity solidity perimeter major_axis_length). "
                        "Cell centroids (shape_centroid_row/col) are always emitted.")

    # ── Quality control ──────────────────────────────────────────────────────
    p.add_argument("--flatfield", choices=FLATFIELD_MODES, default="none",
                   help="Flat-field illumination correction applied before top-hat. "
                        "'gaussian' self-estimates a field per image; 'basic' estimates "
                        "one field per channel from a sample of the dataset (pure-numpy "
                        "BaSiC); 'empty_well' uses --background_well as the reference.")
    p.add_argument("--background_dir", default="",
                   help="Directory to read the --background_well blank(s) from, "
                        "when they do not live in --input_dir. A batched remote "
                        "run stages one batch at a time, so the blank is not in "
                        "most batches' input; it is uploaded once to its own "
                        "directory and named here, which is what lets every "
                        "batch build the same correction from it. Defaults to "
                        "--input_dir.")
    # The batched remote host's own flag: --background_dir is the app's copy of the input's blank, not a
    # directory a person named, so it is not part of the settings (util.settings_digest).
    p.add_argument("--background_dir_carried", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--background_dir_alias", action="append", default=None,
                   help="An earlier path the same blank was read from (repeatable). "
                        "Not part of the settings: a well's part-way checkpoints "
                        "recorded with --background_dir at one of these paths are "
                        "this run's to resume. A resumed batched remote run passes "
                        "them, because its blank lives in a new run directory on "
                        "every attempt.")
    # `default=None`, not `""`, and that is load-bearing rather than a style
    # choice. `settings_digest` skips a `None` value and includes a `""` one, so
    # a `""` default on an option in KEYED_ON would change the recorded digest
    # of every plate that already exists on every user's disk and force a
    # plate-wide recompute for all of them. `None` means "this run predates the
    # option / did not use it", which is what a plate analysed before pairing
    # existed should say.
    p.add_argument("--background_well_map", default=None,
                   help="Pair each blank with the wells it corrects, instead of "
                        "pooling every --background_well into one plate-wide "
                        "reference: 'H12=A01:D12; G12=E01:H12'. A blank's wells "
                        "are a comma-separated list of wells (A01) and "
                        "rectangular blocks (A01:D12). Use this when the blanks "
                        "differ because of the treatment — a compound that "
                        "fluoresces puts real signal into its own blank, and "
                        "pooling spreads it over the whole plate. With a map in "
                        "force every well the run processes must be named by "
                        "exactly one blank, or the run refuses to start. Without "
                        "one, the blanks pool, which is the less noisy estimate "
                        "when they really are interchangeable.")
    p.add_argument("--background_well", default="",
                   help="Empty/background well(s) used as the reference for "
                        "--flatfield=empty_well and/or --background=empty_well. One "
                        "well (e.g. H12) or several comma-separated (e.g. 'H12,G12') "
                        "to pool for a cleaner estimate. The field is built per "
                        "timepoint (background drifts over time), with a pooled "
                        "all-timepoints fallback for timepoints the blank lacks.")
    p.add_argument("--background", choices=BACKGROUND_METHODS, default=DEFAULT_BACKGROUND_METHOD,
                   help="Background-subtraction method (applied per channel where "
                        "top-hat is enabled). 'top_hat' = fast square morphological "
                        "(leaves square halos on uneven background); "
                        "'sliding_disk' = smooth isotropic disk baseline (no square "
                        "halos); "
                        "'fov_median' = subtract a single scalar, the median "
                        "intensity of the whole field of view (uniform offset, "
                        "no spatial flattening; no radius/reference needed); "
                        "'empty_well' = subtract a "
                        "measured per-channel background from --background_well; "
                        "'robust_mesh' (default) = sigma-clipped local background on a "
                        "coarse grid (SExtractor/Background2D style), robust to "
                        "bright/confluent objects on uneven background; the grid tile "
                        "is the radius divided by --mesh_ratio (3 by default); the "
                        "radius, when none is given, is 60 um converted with the pixel "
                        "size when one is known (the acquisition record's, or "
                        "--pixel_size_um), else 100 px; 'fft_bandpass' = 2-D FFT "
                        "Butterworth high-pass (removes low-frequency background "
                        "regardless of object size; radius = large-structure "
                        "cutoff, --fft_small_* = optional high-frequency denoise).")
    p.add_argument("--qc_remove_debris", action="store_true",
                   help="Remove segmented regions whose size/solidity fall outside the "
                        "QC bounds below (debris, fragments, merged blobs).")
    p.add_argument("--qc_min_area", type=float, default=0.0,
                   help="Debris removal: minimum region area in px (0 = no lower bound).")
    p.add_argument("--qc_max_area", type=float, default=0.0,
                   help="Debris removal: maximum region area in px (0 = no upper bound).")
    p.add_argument("--qc_min_solidity", type=float, default=0.0,
                   help="Debris removal: minimum region solidity 0-1 (0 = no bound).")

    # Per-cell focus. On by default, hence a --no_ flag: the column costs a few
    # percent of quantification and is the only evidence a later reader has that
    # part of a field was soft, so a run without it cannot be asked the question
    # afterwards without being re-run.
    p.add_argument("--no_focus_metric", action="store_true",
                   help="Do not measure per-cell focus (the boundary-sharpness "
                        f"column {_FOCUS_COLUMN}). Measured by default.")
    # Recorded, NOT applied. See process_microscopy's sidecar note and
    # _Docs/Markdowns/INFERENCE_SUBSYSTEMS_TRACKER.md §D.4: the cut is the
    # number a user gets wrong first time, and a pipeline that dropped the
    # cells would make it cost a re-run to revisit.
    p.add_argument("--focus_min", type=float, default=0.0,
                   help="The per-cell focus value below which a cell is out of "
                        "focus, recorded in pipeline_info.json as this "
                        "dataset's own cut (0 = none stated). The run RECORDS "
                        "it and does not apply it; Review's Cell Gating tab "
                        "applies it, reversibly.")
    p.add_argument("--focus_min_z_setting", default=None,
                   help="The Z setting (a JSON object, pipeline.zstack_record.z_setting) the --focus_min above was "
                        "typed for, recorded beside it in pipeline_info.json so a reader can tell a cut set on one "
                        "Z handling from one set on another. Recorded only; the run never acts on it.")

    p.add_argument("--no_save_tophat",   action="store_true",
                   help="Do not save top-hat/smFISH intermediate TIFFs")
    # How the saved images are stored (pipeline.output_images). Both defaults
    # shrink <well>_out.zip without changing a measured number.
    p.add_argument("--phase_output", choices=PHASE_OUTPUT_CHOICES,
                   default=DEFAULT_PHASE_OUTPUT,
                   help="How the --phase_token channel's image is archived. "
                        "'reference' (default) writes no _tophat for it: the "
                        "phase frame is uncorrected, so Review reads it from the "
                        "input archive in/<well>.zip, which must stay with the "
                        "dataset. 'copy' resaves it into <well>_out.zip.")
    p.add_argument("--tophat_dtype", choices=TOPHAT_DTYPE_CHOICES,
                   default=DEFAULT_TOPHAT_DTYPE,
                   help="Storage type of the background-corrected _tophat TIFFs. "
                        "'source' (default) rounds each to its input's uint8/"
                        "uint16 type when every value fits (otherwise that frame "
                        "stays float32); 'float32' keeps the fractional values. "
                        "Measurements are computed before saving and do not "
                        "change. _smfish and _cytoplasm_tophat are always float32.")
    # Output well compression is mandatory: each well's output images go to
    # <output_dir>/<well>_out.zip. The pipeline only ever emits per-well .zip
    # files, so there is no flag to disable this.

    p.add_argument("--tf_threads", type=int, default=0,
                   help=(
                       "CPU threads per worker for TensorFlow/BLAS inference. "
                       "0 (default) = 4 (non-Mac) or 2 (macOS/Metal); smaller yields "
                       "more workers (cpu_count // tf_threads). Common values: "
                       "4  = default, suits most x86 CPUs (≤32 cores); "
                       "8  = for CPUs with large L3 caches (e.g. EPYC, Xeon Scalable) "
                       "     where inference scales beyond 4 threads; "
                       "16 = for very wide-cache server CPUs where per-image "
                       "     throughput still improves at 16 threads "
                       "(workers = cpu_count // tf_threads in all cases). "
                       "Ignored when running on GPU (--cpu_only not set)."
                   ))
    p.add_argument(
        "--workers",
        type=int,
        default=0,
        help=(
            "Number of parallel worker processes. "
            "0 (default) = auto-select from CPU availability and tf_threads."
        ),
    )

    p.add_argument(
        "--stardist_tile_px",
        type=int,
        default=0,
        help=(
            "Max pixels per tile SIDE for StarDist prediction (NOT the number of "
            "tiles): the frame is split into as many tiles as needed so no block "
            "exceeds this size, capping per-worker peak memory on large frames. "
            "0 (default) = OFF (predict the whole frame at once). On ~4K frames "
            "an untiled predict can use several GB per worker, so a few parallel "
            "workers exhaust RAM; e.g. 2048 splits a 4096-px frame into a 2x2 "
            "grid, 1024 into 4x4 (less RAM, a bit slower). Results are stitched."
        ),
    )

    p.add_argument(
        "--stardist_prob_thresh",
        type=float,
        default=-1.0,
        help=(
            "StarDist object-probability threshold (0-1). Candidate nuclei whose "
            "predicted objectness falls below it are dropped before polygon NMS. "
            "LOWER detects more nuclei, including dim / marginal ones; HIGHER "
            "keeps only confident detections. Negative (the default) = use the "
            "threshold the pretrained model ships with (~0.479 for "
            "2D_versatile_fluo)."
        ),
    )
    p.add_argument(
        "--stardist_nms_thresh",
        type=float,
        default=-1.0,
        help=(
            "StarDist polygon non-maximum-suppression overlap threshold (0-1). "
            "HIGHER lets more overlapping nuclei survive, which recovers touching "
            "nuclei in a confluent field but can double-count one; LOWER merges "
            "more aggressively, removing duplicates at the risk of fusing "
            "neighbours. Negative (the default) = the pretrained model's own "
            "value (0.3 for 2D_versatile_fluo)."
        ),
    )

    p.add_argument("--csv_prefix", default="measurements",
                   help="Filename prefix for per-well CSVs (<prefix>_<well>.csv)")

    p.add_argument("--force", action="store_true",
                   help=(
                       "Reprocess all wells even if output already exists. "
                       "By default, any well whose <well>_out.zip and "
                       "<csv_prefix>_<well>.csv are both present is skipped."
                   ))

    p.add_argument("--incremental", action="store_true",
                   help=(
                       "FOV-level incremental update. Instead of skipping a "
                       "well that already has output, process only the "
                       "FOV-groups not already present in its CSV and merge the "
                       "new rows / images into the existing <csv>_<well>.csv and "
                       "<well>_out.zip. New wells process fully; unchanged wells "
                       "are left as-is. Ignored when --force is given."
                   ))

    p.add_argument("--force_wells", nargs="*", default=None, metavar="WELL",
                   help=(
                       "Reprocess these wells in full, whatever else the run "
                       "decides — the per-well counterpart to --force. Given "
                       "with --incremental, the named wells ignore the "
                       "already-done set and re-segment from scratch, which is "
                       "the only way to regenerate a well whose measurements "
                       "CSV is missing while its <well>_out.zip survives: the "
                       "well's record of finished groups, or the archive's own "
                       "members, make that well look complete to "
                       "an incremental run, so it would otherwise be skipped "
                       "forever. Well labels are matched canonically, so C8 "
                       "and C08 name the same well."
                   ))

    p.add_argument("--only_wells", nargs="+", default=None, metavar="WELL",
                   help=(
                       "Process only these wells and leave every other well's "
                       "output, and its records in pipeline_info.json, as they "
                       "are. The run refuses to start if a named well is not in "
                       "the input. Combine with --incremental to finish partial "
                       "wells, and with --force_wells to regenerate named ones. "
                       "Well labels are matched canonically (C8 == C08)."
                   ))

    p.add_argument("--only_wells_absent_ok", action="store_true",
                   help=(
                       "With --only_wells: a named well that is not in this "
                       "input is skipped with a log line instead of refused. "
                       "For a remote run split into batches, which tells every "
                       "batch the whole subset while each holds only its own "
                       "share of it; the app has checked before the upload "
                       "that every named well is in the plate."
                   ))

    p.add_argument("--incremental_prior_dir", default=None,
                   help=(
                       "Directory holding the prior per-well CSVs used to build "
                       "the already-done (fov, timepoint) set for --incremental. "
                       "Defaults to the output directory (local runs). Remote "
                       "runs point this at the uploaded prior-CSV sidecar, since "
                       "the remote output dir starts empty."
                   ))

    p.add_argument("--cpu_only", action="store_true",
                   help=(
                       "Force StarDist to run on CPU even if a GPU is available: "
                       "TensorFlow's GPUs are hidden in every worker before it "
                       "initialises. Cellpose is not affected; it uses a GPU "
                       "whenever Torch can see one. "
                       "Useful for debugging, reproducibility, or when sharing "
                       "a GPU with other jobs."
                   ))

    p.add_argument("--allow_low_disk", action="store_true",
                   help=ALLOW_LOW_DISK_HELP.replace("\n\n", " "))

    p.add_argument("--no_auto_threshold", action="store_true",
                   help=(
                       "Skip the post-pipeline auto-threshold estimation. "
                       "Used by AllWell's batched remote-execution mode (v5.4.7+) "
                       "to suppress the per-batch threshold pass, which would "
                       "otherwise overwrite the previous batch's defaults using "
                       "incomplete data. The runner re-runs the estimation once "
                       "locally after all batches finish, against the full "
                       "downloaded output dir."
                   ))

    p.add_argument("--no_run_check", action="store_true",
                   help=(
                       "Skip the end-of-run completeness check. The check reads "
                       "back what the run wrote — how many (fov, timepoint) "
                       "groups each well's input held against how many its CSV "
                       "and output archive cover — and records the answer as the "
                       "'run_check' block in pipeline_info.json, which is what "
                       "the Review Home page reports. Skipping it costs seconds "
                       "and leaves the dataset with no record of whether it is "
                       "complete; a run skipped this way says so in the sidecar "
                       "rather than looking like a dataset that predates the "
                       "check. Remote runs suppress it internally and run it "
                       "client-side after the fetch instead, since the remote "
                       "output dir holds only the slice that was uploaded."
                   ))

    p.add_argument("--pos_control_well", default="",
                   help=(
                       "Well label of the positive control (e.g. B02). With "
                       "--neg_control_well, the end-of-run threshold pass picks "
                       "each non-segmentation channel's default by scanning for "
                       "the cut whose separation between these two wells best "
                       "survives its own 95%% confidence interval, instead of "
                       "Otsu-splitting cell signal from background. The order "
                       "matters: a channel whose two wells do not differ at the "
                       "95%% level, including a pair given the wrong way round, "
                       "is skipped with a reason in the log rather than "
                       "thresholded. Both or neither."
                   ))
    p.add_argument("--neg_control_well", default="",
                   help=(
                       "Well label of the negative control (e.g. B11). See "
                       "--pos_control_well."
                   ))

    p.add_argument("--nanowell_format", choices=("100um", "50um", "custom"), default=None,
                   help=(
                       "Run in nanowell mode: the input holds tiled phase images of an array of nanowells (100 um "
                       "or 50 um format, or custom with --nanowell_diameter_um and --nanowell_pitch_um) and an "
                       "in/acquisition.json record that says where each tile sits (or, without one, the grid "
                       "given by --nanowell_grid and its companions). Each "
                       "well at each timepoint is processed as one unit (every tile together); nanowells are "
                       "addressed on the lattice and measured label-free, with fluorescence where present. "
                       "Needs --phase_token (the tile channel). Writes <output_dir>/nanowells/. Zip mode only."
                   ))
    p.add_argument("--nanowell_diameter_um", type=float, default=None,
                   help="With --nanowell_format custom: the nanowell diameter in micrometres.")
    p.add_argument("--nanowell_pitch_um", type=float, default=None,
                   help=("With --nanowell_format custom: the lattice pitch in micrometres, centre to centre. A "
                         "starting value: the run measures the pitch on the tiles, from half to twice this."))
    p.add_argument("--nanowell_grid", default=None,
                   help=("For a dataset with no in/acquisition.json: the tile grid as ROWSxCOLUMNS (e.g. 5x5). "
                         "Needs --nanowell_overlap_percent and --nanowell_pixel_size_um; fields are taken in the "
                         "order of their names, numerically, along --nanowell_scan."))
    p.add_argument("--nanowell_scan", default=None,
                   help=("With --nanowell_grid: the order the stage visited the tiles, <corner>-<row|column> with an "
                         "optional -serpentine (default top-left-row)."))
    p.add_argument("--nanowell_overlap_percent", type=float, default=None,
                   help="With --nanowell_grid: the nominal tile overlap set in the acquisition software, percent.")
    p.add_argument("--nanowell_pixel_size_um", type=float, default=None,
                   help="With --nanowell_grid: the image pixel size in micrometres.")
    p.add_argument("--nanowell_registration_from", default=None,
                   help=("An earlier nanowell run's output folder whose located timepoints this run takes as they "
                         "are — every tile position, the lattice, the central square and every nanowell's address "
                         "(nanowells/<well>_located.npz) — so a second analysis with other segmentation or "
                         "measurement settings locates nothing again. The run stops before any well starts unless "
                         "the folder holds a located result for every timepoint of every well it analyses, over the "
                         "tiles the acquisition record lists. Without this flag the output folder's own earlier "
                         "registration is reused when it was made from exactly this run's inputs."))
    p.add_argument("--nanowell_registration_carried", action="store_true", help=argparse.SUPPRESS)
    # A remote run's host reads the named folder from a copy in its own run directory, so it is sent the folder's
    # identity to key its results by, the one this computer computes (util.settings_digest.registration_identity).
    p.add_argument("--nanowell_registration_identity", default=None, help=argparse.SUPPRESS)
    p.add_argument("--nanowell_hold_dir", default=None,
                   help=("One batch of a batched run: leave the end-of-run re-anchoring to the run's final pass "
                         "(--nanowell_reanchor_only) and link into this folder the archive of every well it could "
                         "anchor, so that pass can re-run them against the whole plate."))
    p.add_argument("--nanowell_reanchor_only", action="store_true",
                   help=("Process no well: run only the end-of-run re-anchoring, over the well archives in the input "
                         "folder, fitted from every grid record in the output folder. A batched run's final pass."))
    p.add_argument("--nanowell_cell_diameter_um", type=float, default=15.0,
                   help=("The scale the cell count looks for cells at, micrometres: Cellpose resizes each image so a cell "
                         "of this diameter becomes 30 px. 30 x the pixel size means no resize (the fastest); the "
                         "cells' real diameter enlarges them to that scale. Ignored with --nanowell_resize none."))
    p.add_argument("--nanowell_margin_um", type=float, default=None,
                   help=("Margin around a nanowell's disk that must lie inside one tile for that tile to own it. "
                         "Default: a tenth of the nanowell diameter."))
    p.add_argument("--nanowell_geometry", choices=("hex_circle", "infer"), default=None,
                   help=("How the array is found. hex_circle (the default): a hexagonal lattice in a circular array, "
                         "found at the plate format's diameter. infer: the nanowells are found by their contrast "
                         "alone (light wells on a dark lattice), and the lattice kind (hexagonal or square), pitch, "
                         "orientation and the array's outline are inferred from where they are; the format's pitch "
                         "and diameter are compared with what is measured and a disagreement is reported."))
    p.add_argument("--nanowell_cellpose_model", choices=("cpsam", "cyto3", "livecell_cp3"), default="cpsam",
                   help=("The Cellpose model the label-free cell count segments with. cpsam (the default): "
                         "Cellpose-SAM, Cellpose 4's model. cyto3: Cellpose 3's generalist. livecell_cp3: the "
                         "Cellpose 3 model trained on LIVECell's phase-contrast images of eight cell lines. cyto3 and "
                         "livecell_cp3 need a Cellpose 3 install and are refused on Cellpose 4. Weights are "
                         "downloaded on first use."))
    p.add_argument("--nanowell_segment_on", choices=("raw", "rim"), default="rim",
                   help=("What the cell count's segmenter is given. rim (the default): each nanowell divided by the "
                         "well's empty-nanowell template, which removes the rim and the nanowell's own shading. raw: "
                         "each tile as it was imaged, which is what Cellpose's models were trained on; a cell on a "
                         "nanowell's rim is still not counted, since only a cell whose centre lies inside a "
                         "nanowell's interior is. Confluence uses the rim-divided image either way."))
    p.add_argument("--nanowell_empty_well", default=None, metavar="WELL",
                   help=("A plate well that holds no cells, e.g. H12. It is measured first, and every well's "
                         "confluence at a timepoint is read against its empty nanowells at that timepoint. It is "
                         "believed empty whatever the cell count finds in it (debris). Without one, no well has a "
                         "confluence (blank, never 0)."))
    p.add_argument("--nanowell_fluor_background", choices=("floor", "empty_well"), default=None,
                   help=("What every nanowell fluorescence number is measured above, cell fluorescence (mean per "
                         "cell) and nanowell fluorescence alike. floor (the default): the level of the bare nanowell "
                         "floor on the same tile of the same well. empty_well: the floor level of "
                         "--nanowell_empty_well at the same timepoint, which cells in the measured well cannot raise; "
                         "where that well has no level for a channel (no image in it, or not measured), that "
                         "channel's fluorescence is blank, never borrowed from the floor. The Background and "
                         "Flat-field corrections are not applied in nanowell mode."))
    p.add_argument("--nanowell_segment_scope", choices=("nanowells", "tile"), default="nanowells",
                   help=("How much of each tile the cell count's segmenter is given. nanowells (the default): a crop "
                         "around each nanowell, scaled as the whole tile is, so the lattice between them costs "
                         "nothing. tile: the whole tile in one call."))
    p.add_argument("--nanowell_segment_scale", choices=("levelled", "nanowells", "tile"), default="levelled",
                   help=("What the cell count's segmenter input is scaled by. levelled (the default): each "
                         "nanowell's interior shifted to the tile's typical nanowell brightness, then scaled by the "
                         "range of the nanowells' interiors, with rims and the lattice between them set to plain "
                         "background, so a bright nanowell is not pushed past the range. nanowells: the same without "
                         "the shift. tile: the whole tile's range, which on the image as imaged is the rims', leaving "
                         "cells little contrast."))
    # No default value: a run that does not name it resizes to the cell diameter, as every run before the flag
    # existed did, and an absent value leaves the settings digest those runs recorded unchanged.
    p.add_argument("--nanowell_resize", choices=("cell", "none"), default=None,
                   help=("Whether Cellpose resizes the cell count's input first. cell (the default): by 30 / the "
                         "cell diameter in pixels, so a cell reaches the 30 pixels Cellpose's models work at; a small "
                         "cell in pixels makes that an enlargement, which multiplies the pixels the network runs on. "
                         "none: each image is segmented as imaged, much faster for small cells, at whatever the "
                         "model makes of cells at that size."))
    # No default values: a run that names neither threshold segments at Cellpose's own (flow 0.4, cell probability
    # 0), as every run before the flags existed did, and an absent value leaves the settings digest those runs
    # recorded unchanged (nanowell_options_from_args also drops a value equal to Cellpose's default).
    p.add_argument("--nanowell_flow_threshold", type=float, default=None,
                   help=("Cellpose's flow threshold for the cell count: how far a mask's shape may disagree with the "
                         "flows Cellpose predicted before the mask is thrown away. Higher keeps more, and more "
                         "irregular, cells; 0 keeps every mask. Default: Cellpose's 0.4."))
    p.add_argument("--nanowell_cellprob_threshold", type=float, default=None,
                   help=("Cellpose's cell-probability threshold for the cell count: the floor for calling a pixel "
                         "part of a cell, from -6 to 6. Lower (-1, -2) finds faint or low-contrast cells the default "
                         "misses, such as large dendritic cells in brightfield, at the risk of background objects. "
                         "Default: Cellpose's 0."))
    p.add_argument("--nanowell_square_edge_deg", type=float, default=0.0,
                   help=("Angle of the central square nanowell's edges to a lattice row, degrees (assumed 0: the "
                         "square is cut parallel to a row). Used to refuse a lattice fitted a sixth of a turn off."))
    p.add_argument("--nanowell_occluded_below", type=float, default=0.5,
                   help=("A nanowell visible in less than this share (0 to 1) is occluded and carries no cell count "
                         "or confluence, only its state."))
    p.add_argument("--nanowell_clipped_below", type=float, default=0.5,
                   help=("A nanowell imaged in less than this share (0 to 1) of its disk, because the edge of the "
                         "tiles cuts it, is clipped and carries no cell count or confluence."))

    zstack = p.add_argument_group(
        "Z stack", "How a multi-page image (a Z stack) is measured. The flags take 0-based plane indices; the app "
                   "shows plane numbers, which start at 1. Absent, a stack is measured at its first plane.")
    zstack.add_argument("--z_handling", choices=("max", "mean", "best_focus", "plane", "volume", "planes"),
                        default=None,
                        help=("What each stack is measured on: its max projection, its mean projection, its "
                              "sharpest plane (best_focus), one plane you choose (plane, with --z_plane_index), or "
                              "the whole volume. Absent: the first plane of each stack."))
    zstack.add_argument("--z_plane_index", type=int, default=None,
                        help="With --z_handling plane: the plane to measure on, counted from 0.")
    zstack.add_argument("--z_range_index", default=None, metavar="A:B",
                        help="The planes every handling considers, first to last inclusive, counted from 0 (2:8).")
    zstack.add_argument("--z_step_every", type=int, default=None,
                        help="Consider every nth plane of the range, starting at its first.")
    zstack.add_argument("--z_volume_method", choices=("3d", "linked"), default=None,
                        help=("With --z_handling volume: segment the whole volume in 3-D (3d), or segment each plane and "
                              "link the plane masks into objects by overlap (linked). The seeded watershed's 3d is one 3-D watershed of "
                              "the cytoplasm from linked nuclei, and its linked links the nuclei only. Cellpose's 3d is its native 3-D "
                              "mode, which needs the Z step and pixel size, and its linked is Cellpose segmenting each plane and "
                              "stitching the masks (about 20 to 50 times quicker, measured on a GPU). Absent: the engine's own default, "
                              "which is 3d for the classical segmenter, the seeded watershed and Cellpose (linked where the stack records "
                              "no Z step or pixel size) and linked for StarDist."))
    zstack.add_argument("--smfish_filter_z", choices=("3d", "per_plane"), default=None,
                        help=("With --z_handling volume and --smfish_tokens: filter the smFISH channels as one 3-D "
                              "volume with the Z step (3d), or plane by plane with the 2-D kernel (per_plane). "
                              "Absent: 3d."))
    zstack.add_argument("--z_step_um", type=float, default=None,
                        help=("With --z_handling volume: the spacing between adjacent planes of the stored images, in "
                              "micrometres. Absent: the acquisition record's."))
    zstack.add_argument("--pixel_size_um", type=float, default=None,
                        help=("The XY pixel size in micrometres. Absent: the acquisition record's. It sets the scale of a "
                              "whole-volume run (--z_handling volume), robust_mesh's default background radius, the "
                              "classical segmenter's seed spacing, and the micrometre lengths of the tracking step."))

    tracking = p.add_argument_group(
        "Tracking", "Link each well's cells across timepoints once the well is measured. The step runs in its own "
                    "interpreter, --track_python, the Python of an environment that holds the tracking packages; a "
                    "remote launch supplies it, and a run without one is measured and not tracked.")
    tracking.add_argument("--track", choices=("greedy", "greedy_nodiv", "ilp"), default=None,
                          help=("Track each finished well's cells through time, with Trackastra: greedy linking, "
                                "greedy without divisions, or ilp (more accurate, slower, needs a solver). Absent: "
                                "no tracking."))
    tracking.add_argument("--track_model", choices=("general_2d", "ctc"), default="general_2d",
                          help="With --track: the Trackastra model whose weights link the cells.")
    tracking.add_argument("--track_no_drift", action="store_true",
                          help="With --track: do not correct each field's stage drift before linking.")
    tracking.add_argument("--track_no_division_filter", action="store_true",
                          help="With --track: keep every division the linker makes, including a daughter that is "
                               "lost within three frames or one less than half its sister's size.")
    tracking.add_argument("--track_interval_min", type=float, default=None,
                          help="With --track: minutes between frames, recorded so speeds and durations can be "
                               "given in real time. Default: taken from the data when it names one.")
    tracking.add_argument("--track_python", default="",
                          help=("With --track: the Python interpreter the tracking step runs in. The remote launch "
                                "sets it to the host's own tracking environment; a run without one is measured and "
                                "not tracked."))

    return p



#: The flags only a whole-volume run reads.
_VOLUME_ONLY_FLAGS = ("z_volume_method", "z_step_um")


#: The refusals of ``refuse_incomplete_options``, one copy of each sentence (``process_microscopy.main`` and ``allwell-remote`` both
#: raise them through it).
MIN_NUCLEUS_AREA_REFUSAL = "--min_nucleus_area_px must be a positive integer."
LONE_CONTROL_WELL_REFUSAL = "--pos_control_well and --neg_control_well go together: give both, or neither."


def refuse_incomplete_options(args, error) -> None:
    """Call *error* for the options that are wrong on their own, before anything is read or staged: a nucleus area that is not
    positive, and one control well without the other (the thresholds from controls need the pair; ``build_pipeline_args`` sends the
    pair or neither, so a lone well would be a setting the run never saw). The one validator of both: ``process_microscopy.main``
    (the local command line) and ``scripts/allwell_remote.py`` call it."""
    if args.min_nucleus_area_px <= 0:
        error(MIN_NUCLEUS_AREA_REFUSAL)
    if bool(str(args.pos_control_well or "").strip()) != bool(str(args.neg_control_well or "").strip()):
        error(LONE_CONTROL_WELL_REFUSAL)


def z_options_from_args(args, error) -> None:
    """Validate the Z flags and put them in the one spelling the settings digest sees.

    Validated here, in the self-sufficient entry point, because a remote run arrives as argv. *error* is
    ``parser.error``. A no-op when ``--z_handling`` is absent and none of the other three is given. The range is
    stored back as the canonical string ``"A:B"``; a stride of 1 is stored as ``None``, so "every plane" and the flag
    absent are one digest.
    """
    handling = args.z_handling
    if handling is None:
        if args.z_plane_index is not None:
            error("--z_plane_index needs --z_handling plane.")
        if args.z_range_index is not None or args.z_step_every is not None:
            error("--z_range_index and --z_step_every need --z_handling: they narrow which planes it considers.")
        _refuse_volume_flags(args, error)
        return
    if handling == "planes":
        error("Each plane separately is not available yet.")
    if handling == "volume":
        _check_volume(args, error)
    else:
        _refuse_volume_flags(args, error)
    if handling == "plane" and args.z_plane_index is None:
        error("--z_handling plane needs --z_plane_index: the plane to measure on, counted from 0.")
    if handling != "plane" and args.z_plane_index is not None:
        error("--z_plane_index is only for --z_handling plane.")
    if args.z_plane_index is not None and args.z_plane_index < 0:
        error("--z_plane_index counts from 0; it cannot be negative.")
    if args.z_range_index is not None:
        from pipeline.zstack_record import parse_range

        try:
            first, last = parse_range(args.z_range_index)
        except ValueError as exc:
            error(str(exc))
        if first < 0 or last < first:
            error(f"--z_range_index runs from a first plane (0 or more) to a later one, not {args.z_range_index}.")
        args.z_range_index = f"{first}:{last}"
    if args.z_step_every is not None:
        if args.z_step_every < 1:
            error("--z_step_every must be 1 or more.")
        if args.z_step_every == 1:
            args.z_step_every = None


def _refuse_volume_flags(args, error) -> None:
    if args.smfish_filter_z is not None:
        error("--smfish_filter_z needs --z_handling volume.")
    if any(getattr(args, name, None) is not None for name in _VOLUME_ONLY_FLAGS):
        error("--z_volume_method and --z_step_um need --z_handling volume.")
    pixel = args.pixel_size_um
    if pixel is not None and not (math.isfinite(pixel) and pixel > 0):
        error("--pixel_size_um must be a number of micrometres greater than zero.")


def _check_volume(args, error) -> None:
    """The refusals of ``--z_handling volume``: a method the engine lacks, a scale that is not a length."""
    from pipeline.zstack_volume import BUILT_3D
    if args.z_volume_method == "3d" and args.segmentation_method not in BUILT_3D:
        error(f"--z_volume_method 3d is not available for --segmentation_method {args.segmentation_method} yet: "
              "its planes are segmented one by one and linked (--z_volume_method linked).")
    if args.smfish_filter_z is not None and not args.smfish_tokens:
        error("--smfish_filter_z needs --smfish_tokens: it chooses how the spot filter runs, and none is asked for.")
    for name in ("z_step_um", "pixel_size_um"):
        value = getattr(args, name)
        if value is not None and not (math.isfinite(value) and value > 0):
            error(f"--{name} must be a number of micrometres greater than zero.")


def tracking_options_from_args(args, error) -> dict | None:
    """The tracking settings the worker receives, or ``None`` when ``--track`` is absent.

    Validated here, in the self-sufficient entry point, because a remote run arrives as argv. *error* is
    ``parser.error``. Call it after :func:`nanowell_options_from_args`: ``nuclear_token`` is the one the
    pipeline segments on by then (a nanowell run's phase channel takes that slot), and the schema and separator are
    what ``write_pipeline_info`` is given. Call it after :func:`z_options_from_args` too: ``"z"`` carries the Z
    request exactly as that call left it on *args* (the range in its canonical ``"A:B"`` form, a stride of 1 as
    ``None``). The values are plain and picklable, so they cross the worker pool.
    """
    if args.track is None:
        return None
    if args.nanowell_format is not None:
        error("--track cannot be combined with --nanowell_format: nanowell runs are not tracked.")
    if args.incremental:
        error("--track cannot be combined with --incremental: a run that fills in what is missing adds to wells "
              "without running them again, and a well that gained timepoints can only be tracked whole. Choose a "
              "full re-run (Redo it), or leave tracking off.")
    interval = args.track_interval_min
    if interval is not None and not (math.isfinite(interval) and interval > 0):
        error("--track_interval_min must be a number of minutes greater than zero.")
    return {"mode": str(args.track), "model": str(args.track_model), "drift": not args.track_no_drift,
            "division_filter": not args.track_no_division_filter,
            "interval_min": None if interval is None else float(interval), "python": str(args.track_python or ""),
            "nuclear_token": str(args.nuclear_token), "schema": str(args.filename_schema),
            "sep": str(args.filename_sep),
            "z": {"handling": args.z_handling, "plane_index": args.z_plane_index,
                  "range_index": args.z_range_index, "step_every": args.z_step_every},
            "phase_token": str(args.phase_token or ""),
            # the Z step as the run resolved it (the record's, else the one typed): the step uses it only when its own
            # reading of the acquisition record finds none (util.acquisition_record.um_per_plane_index)
            "z_step_um": None if args.z_step_um is None else float(args.z_step_um),
            # the XY pixel size as the run resolved it (the one typed, else the record's): the step uses it in preference to the
            # record's (util.acquisition_record.pixel_size_um_in_force), as the run's own measurements do
            "pixel_size_um": None if args.pixel_size_um is None else float(args.pixel_size_um)}


def _count_thresholds(args, error) -> dict:
    """The cell count's Cellpose thresholds that differ from Cellpose's own defaults, as nanowell options.

    A value equal to the default is dropped from the arguments as well as from the options, so a run that types
    Cellpose's own 0.4 or 0 records the settings, reuse key and kept masks of a run that typed nothing: the counts
    are the same, and nothing should be re-segmented for it."""
    from pipeline.nanowell_run import COUNT_CELLPROB_THRESHOLD, COUNT_FLOW_THRESHOLD

    out = {}
    for attr, key, default, low, high in (
            ("nanowell_flow_threshold", "flow_threshold", COUNT_FLOW_THRESHOLD, 0.0, None),
            ("nanowell_cellprob_threshold", "cellprob_threshold", COUNT_CELLPROB_THRESHOLD, -6.0, 6.0)):
        value = getattr(args, attr, None)
        if value is None:
            continue
        if not math.isfinite(value) or value < low or (high is not None and value > high):
            span = f"{low:g} to {high:g}" if high is not None else f"{low:g} or more"
            error(f"--{attr} must be {span}.")
        if float(value) == default:
            setattr(args, attr, None)
            continue
        out[key] = float(value)
    return out


def nanowell_options_from_args(args, error) -> dict | None:
    """The nanowell settings the run records and the worker receives, or ``None`` when the mode is off.

    Validated here, in the self-sufficient entry point, because a remote run arrives as argv. *error*
    is ``parser.error``. In nanowell mode the phase channel is the tile channel, so it takes the
    nuclear slot the grouping machinery reads.
    """
    if args.nanowell_format is None:
        return None
    if not str(args.phase_token or "").strip():
        error("--nanowell_format needs --phase_token: the phase channel the tiles are imaged in.")
    # Finite as well as in range: `inf` passes a comparison, and the form refuses it (roll-up review X20).
    if not (math.isfinite(args.nanowell_cell_diameter_um) and args.nanowell_cell_diameter_um > 0):
        error("--nanowell_cell_diameter_um must be a positive number of micrometres.")
    if args.nanowell_margin_um is not None and not (math.isfinite(args.nanowell_margin_um)
                                                    and args.nanowell_margin_um >= 0):
        error("--nanowell_margin_um must be zero or more.")
    for flag, value in (("--nanowell_occluded_below", args.nanowell_occluded_below),
                        ("--nanowell_clipped_below", args.nanowell_clipped_below)):
        if not (0.0 < value <= 1.0):
            error(f"{flag} must be a share above 0 and at most 1.")
    if not (-45.0 <= args.nanowell_square_edge_deg <= 45.0):
        error("--nanowell_square_edge_deg must be within -45 and 45 degrees (a square repeats every 90).")
    args.nuclear_token = str(args.phase_token).strip()
    from pipeline.nanowell_run import NANOWELL_SEGMENTATION_METHOD

    args.segmentation_method = NANOWELL_SEGMENTATION_METHOD
    options = {"plate_format": args.nanowell_format, "cell_diameter_um": float(args.nanowell_cell_diameter_um),
               "margin_um": None if args.nanowell_margin_um is None else float(args.nanowell_margin_um),
               "square_edge_deg": float(args.nanowell_square_edge_deg),
               "occluded_below": float(args.nanowell_occluded_below),
               "clipped_below": float(args.nanowell_clipped_below)}
    # Added only when given, so a run without them keeps the settings (and reuse key) it always had.
    options.update(_custom_format(args, error))
    if args.nanowell_geometry == "infer":
        options["geometry"] = "infer"
    # Only a run on cyto3 leaves the model out: that is what every earlier run's options mean, so its key is theirs.
    if args.nanowell_cellpose_model not in (None, "cyto3"):
        options["cellpose_model"] = args.nanowell_cellpose_model
    if args.nanowell_segment_on not in (None, "rim"):          # rim is what every earlier run's options mean
        options["segment_on"] = args.nanowell_segment_on
    if args.nanowell_segment_scope not in (None, "tile"):      # and the whole tile what they segmented
        options["segment_scope"] = args.nanowell_segment_scope
    if args.nanowell_segment_scale not in (None, "tile"):      # and the tile's own range what they scaled by
        options["segment_scale"] = args.nanowell_segment_scale
    if args.nanowell_resize not in (None, "cell"):            # and resized to the cell diameter
        options["resize"] = args.nanowell_resize
    options.update(_count_thresholds(args, error))
    if args.nanowell_empty_well:
        from util.well_token import canonical_well_label

        well = canonical_well_label(args.nanowell_empty_well)
        if well is None:
            error(f"--nanowell_empty_well {args.nanowell_empty_well!r} is not a plate well (e.g. H12).")
        options["empty_well"] = well
    if args.nanowell_fluor_background == "empty_well":       # the floor is what every earlier run's options mean
        if not args.nanowell_empty_well:
            error("--nanowell_fluor_background empty_well needs --nanowell_empty_well: the well whose floor is "
                  "subtracted.")
        options["fluor_background"] = "empty_well"
    pattern = _grid_pattern(args, error)
    if pattern:
        options["pattern"] = pattern
    if args.nanowell_registration_from:
        source = Path(args.nanowell_registration_from).expanduser()
        if not (source / "nanowells").is_dir():
            error(f"--nanowell_registration_from {source} is not a nanowell run's output folder: it has no "
                  "nanowells/ folder of grid records to reuse.")
        options["registration_from"] = str(source)
        # A folder the app carried to a remote host from this computer's output folder, which nobody named: its
        # records are reused only where they fit (``services.remote_registration``), never taken as they are.
        if args.nanowell_registration_carried:
            options["registration_carried"] = True
    return options


def _custom_format(args, error) -> dict:
    """``{"diameter_um", "pitch_um"}`` for ``--nanowell_format custom``; nothing for a known format."""
    given = args.nanowell_diameter_um is not None or args.nanowell_pitch_um is not None
    if args.nanowell_format != "custom":
        if given:
            error("--nanowell_diameter_um and --nanowell_pitch_um go with --nanowell_format custom; the 100um and "
                  "50um formats have their own.")
        return {}
    diameter, pitch = args.nanowell_diameter_um, args.nanowell_pitch_um
    if diameter is None or pitch is None or not all(math.isfinite(v) and v > 0 for v in (diameter, pitch)):
        error("--nanowell_format custom needs --nanowell_diameter_um and --nanowell_pitch_um, both positive.")
    if diameter >= 0.95 * pitch:
        error(f"A {diameter:g} um nanowell on a {pitch:g} um pitch would touch its neighbours: the pitch is the "
              "centre-to-centre distance and must exceed the diameter.")
    return {"diameter_um": float(diameter), "pitch_um": float(pitch)}


def _grid_pattern(args, error) -> dict | None:
    """The record-less placement (tracker P15): grid, scan, overlap and pixel size, all or none of the grid's."""
    from pipeline.nanowell_pattern_record import parse_grid, parse_scan

    companions = (args.nanowell_scan, args.nanowell_overlap_percent, args.nanowell_pixel_size_um)
    if args.nanowell_grid is None:
        if any(v is not None for v in companions):
            error("--nanowell_scan, --nanowell_overlap_percent and --nanowell_pixel_size_um describe the tile grid "
                  "for a dataset without an acquisition record, and go with --nanowell_grid.")
        return None
    try:
        rows, cols = parse_grid(args.nanowell_grid)
        scan = args.nanowell_scan or "top-left-row"
        parse_scan(scan)
    except ValueError as exc:
        error(str(exc))
    overlap, pixel = args.nanowell_overlap_percent, args.nanowell_pixel_size_um
    if overlap is None or not (0 <= overlap < 100):
        error("--nanowell_grid needs --nanowell_overlap_percent, from 0 to under 100.")
    if pixel is None or not (math.isfinite(pixel) and pixel > 0):
        error("--nanowell_grid needs --nanowell_pixel_size_um, a positive number of micrometres.")
    return {"grid": [rows, cols], "scan": scan, "overlap_percent": float(overlap), "pixel_size_um": float(pixel)}


def qc_options_from_args(args) -> dict:
    """The ``qc_options`` block ``pipeline_info.json`` records for a run.

    The correction and QC choices a reader needs in order to know how a plate's
    numbers were produced, taken from the parsed arguments with the defaults the
    pipeline applies stated explicitly, so an absent flag and its default record
    the same value.
    """
    return {
        "flatfield": args.flatfield,
        "background": args.background,
        "background_well": args.background_well or "",
        "background_well_map": args.background_well_map or "",
        "fft_small_nir": int(args.fft_small_nir or 0),
        "fft_small_fluor": int(args.fft_small_fluor or 0),
        "mesh_ratio": float(args.mesh_ratio or 3.0),
        "mesh_sigma": float(args.mesh_sigma or 3.0),
        "remove_debris": bool(args.qc_remove_debris),
        "min_area": float(args.qc_min_area or 0.0),
        "max_area": float(args.qc_max_area or 0.0),
        "min_solidity": float(args.qc_min_solidity or 0.0),
        "measure_focus": not args.no_focus_metric,
        # RECORDED, not applied. The run measures the column and states
        # the dataset's own cut; Review's Cell Gating tab is what acts
        # on it, so a cut chosen wrongly costs a tick rather than a
        # re-run. 0.0 means the run stated none -- which is the default,
        # because the number depends mostly on the microscope and
        # nothing in a run can guess it (Review's Cell Gating tab draws
        # a well's own distribution, which is where a user finds
        # theirs).
        "focus_min": float(args.focus_min or 0.0),
        # The Z setting that cut was typed for (a dict), or None when the run was not told.
        "focus_min_z_setting": _focus_cut_setting(args.focus_min_z_setting),
    }


def _focus_cut_setting(text) -> dict | None:
    """The ``--focus_min_z_setting`` JSON as a dict, ``None`` when absent or not an object."""
    import json

    if not text:
        return None
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def apply_labelfree_preset(args) -> bool:
    """A label-free method segments the phase channel with Cellpose-SAM: the phase token takes the nuclear slot
    the grouping and segmentation machinery reads, and the model is set. ``True`` when *args* asked for one.

    The caller validates first (``process_microscopy.main`` refuses a label-free run without a phase token)."""
    from util.channel_roles import LABELFREE_METHODS

    if args.segmentation_method not in LABELFREE_METHODS:
        return False
    args.nuclear_token = str(args.phase_token or "").strip()
    # pipeline.cellpose.DEFAULT_MODEL, not imported: a StarDist-only build lacks that module.
    args.cellpose_model = "cpsam"
    return True


def flag_options_from_argv(argv) -> argparse.Namespace | None:
    """What :func:`run_options_from_argv` returns before it reads the input folder: the options as the flags alone give
    them, or ``None`` when *argv* cannot be parsed or would be refused. For a caller that needs neither the settings key
    nor what the run derives from its images, and must work when the folder is gone."""
    def refuse(message: str) -> None:
        raise ValueError(message)

    try:
        args = build_parser().parse_known_args([str(a) for a in argv])[0]
        apply_labelfree_preset(args)
        nanowell_options_from_args(args, refuse)
        z_options_from_args(args, refuse)
    except (SystemExit, ValueError):
        return None
    return args


def run_options_from_argv(argv) -> argparse.Namespace | None:
    """The parsed options of a run given *argv* (its flags, from the first), normalised the way ``process_microscopy.main``
    normalises them before it takes the run's settings key, or ``None`` when *argv* cannot be parsed or would be refused, or its input folder cannot be read.

    The label-free preset, the nanowell options (which pin the method and the nuclear slot), the Z options, and then what the run
    derives from its input folder's acquisition record: the volume plan's scale and the classical segmenter's seeding
    (``pipeline.zstack_volume.derive_run_settings``, read from ``--input_dir``, the caller's own folder). Every caller that asks
    "was this made under these settings?" without running the pipeline reads its key from these options, so that it is the key
    the pipeline records and not one over the flags as typed."""
    import logging

    args = flag_options_from_argv(argv)
    if args is None:
        return None
    from pipeline.zstack_volume import derive_run_settings

    quiet = logging.Logger("run_options_from_argv")
    quiet.addHandler(logging.NullHandler())
    try:
        derive_run_settings(args, args.input_dir, quiet)
    except OSError:
        # The input folder (or its first archive, which a volume run's plan reads) is not here to read: cannot tell.
        return None
    return args


def settings_key_from_argv(argv) -> str | None:
    """The settings key ``process_microscopy.main`` computes for a run given *argv* (its flags, from the first),
    or ``None`` when *argv* cannot be parsed or would be refused.

    The same normalisation, in the same order, so the key matches what the pipeline records beside each well
    (``pipeline.settings_record``): the label-free preset, then the nanowell options (which pin the method and the
    nuclear slot), the Z options, and the volume plan's scale and the classical seeding read from ``--input_dir``'s acquisition
    record (:func:`run_options_from_argv`). It is what a caller outside the pipeline asks "was this well made under these settings?" with —
    the remote runner, deciding which wells it need not upload. ``None`` must be read as "cannot tell", never passed
    on as an empty key, which ``settings_match`` accepts as matching everything.
    """
    from util.settings_digest import settings_key_for

    args = run_options_from_argv(argv)
    return settings_key_for(vars(args)) or None if args is not None else None
