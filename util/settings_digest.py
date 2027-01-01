"""One short string naming the configuration that produced a well's output.

The pipeline has two "we already did this" predicates —
:func:`pipeline.well_skip.output_exists_for_well`, which asks whether a well's
CSV and archive both exist, and the incremental done-set, which asks which
``(fov, timepoint)`` pairs are already covered. Neither was keyed on anything
about *how* the run was configured, so re-running a plate with a different
segmentation method, a different threshold or a different channel set was
answered "up to date" and the old numbers kept. Worse, ``write_pipeline_info``
then rewrote the sidecar to advertise the **new** configuration, so the plate
described a setup that had produced none of the numbers in it.

Measured on the unfixed code: a plate segmented with ``stardist_nuclei`` at
prob 0.2, re-run as ``cellpose`` with ``min_nucleus_area_px=200`` at prob 0.9,
logged "up to date (no new FOVs)" for every well, kept run 1's CSV rows, and
published a sidecar naming cellpose. Exit 0, ``run_check`` complete.

**What belongs in the key.** Only what can change the numbers in a CSV or the
pixels in an output archive. Two runs whose digests match must be producing
interchangeable output; two that differ must not be assumed to. ``KEYED_ON``
below is that roster, with the reason each entry is in it, and
``tests/test_reuse_is_keyed_completely.py`` mutates every one of them
individually and requires the reuse to decline.

**What is deliberately outside it.** ``--focus_min`` is the interesting one,
because it looks like it belongs here and does not: the run *records* that
number in the sidecar and never acts on it, so two runs differing only in it
produce byte-identical CSVs. Keying on it would make changing a threshold cost
a full re-segmentation of the plate, which is the opposite of the reason it is
recorded rather than applied. ``--no_focus_metric`` **is** keyed, because it
decides whether the column exists at all. Also outside: the input and output
paths (the well's own identity already carries those), ``--force`` and ``--incremental`` (re-processing
knobs, not a change of configuration — that is what lets a forced re-run land in
the same place and overwrite it), worker counts and other execution knobs that
change only how long the run takes, and anything about the machine: this digest
has to be identical for the same plate computed locally and on a worker host.

This module lives in ``util/`` because ``pipeline/`` must not import
``services/`` and the existing argv digest
(``services.remote_run_id.pipeline_argv_digest``) drags ``services.remote_config``
in with it. It is stdlib-only for the same reason it is in ``util/``: the remote
manifest uploads every ``util/`` file to the worker host.
"""
from __future__ import annotations

import hashlib
import json
import os

from util.background_defaults import DEFAULT_BACKGROUND_RADIUS_PX
from util.well_token import canonical_well_label

#: Every pipeline option whose value changes the numbers a run produces, and
#: why it does. The keys are ``process_microscopy.build_parser()`` destinations,
#: because the one caller digests that parser's namespace — a key spelled any
#: other way silently contributes nothing, which is how the first version of
#: this roster came to name six options that do not exist.
#: ``tests/test_reuse_is_keyed_on_the_settings.py`` reads the real parser and
#: fails on a key it does not carry.
#:
#: Anything absent from an ``opts`` mapping is treated as unset rather than as a
#: default, so adding a key here does not invalidate a digest recorded before it
#: existed — the recorded string is compared whole, and a run that did not know
#: about a key simply never wrote it.
KEYED_ON: dict[str, str] = {
    # ── what is segmented, and how ──────────────────────────────────────────
    "segmentation_method":         "a different segmenter finds different cells",
    "nuclear_token":               "names the channel segmentation runs on",
    "cytoplasm_token":             "the second channel seeded watershed grows into",
    "phase_token":                 "label-free segmentation's input channel",
    "min_nucleus_area_px":         "drops nuclei below it, changing the cell set",
    "stardist_prob_thresh":        "how confident StarDist must be to call a nucleus",
    "stardist_nms_thresh":         "how much overlap merges two detections",
    "stardist_tile_px":            "tiling changes what is detected at the seams",
    "cellpose_model":              "a different weight set finds different cells",
    "cellpose_diameter":           "the scale Cellpose looks for cells at",
    "cellpose_flow_threshold":     "rejects cells whose flow error exceeds it",
    "cellpose_cellprob_threshold": "the probability floor for calling a pixel a cell",
    "cellpose_nuclei_channel":     "the channel handed to Cellpose as the nucleus",
    # ── what is measured ────────────────────────────────────────────────────
    "fluor_tokens":                "the channels quantified into the CSV columns",
    "smfish_tokens":               "which channels get spot counts rather than means",
    "shape_features":              "adds or removes whole CSV columns",
    "no_focus_metric":             "drops the per-cell focus column from every row",
    # ── which cells are kept ────────────────────────────────────────────────
    "qc_remove_debris":            "turns the debris gate on and off",
    "qc_min_area":                 "the gate's lower area bound",
    "qc_max_area":                 "the gate's upper area bound",
    "qc_min_solidity":             "the gate's shape bound",
    # ── how the pixels are corrected before measurement ─────────────────────
    "background":                  "the background model subtracted from every frame",
    "tophat_radius_nir":           "the structuring element the nuclear top-hat uses",
    "tophat_radius_fluor":         "the same, for every quantified channel",
    "no_tophat_nir":               "skips the nuclear top-hat entirely",
    "no_tophat_fluor":             "skips it for the quantified channels",
    "fft_small_nir":               "the band the nuclear FFT filter keeps",
    "fft_small_fluor":             "the same, for the quantified channels",
    "mesh_ratio":                  "the mesh background model's grid spacing",
    "mesh_sigma":                  "the mesh background model's smoothing",
    "flatfield":                   "divides every frame by an illumination field",
    "background_dir":              "the blank the correction is built from, when a person named a directory "
                                   "other than the input. Not keyed when the app carried the input's own blank "
                                   "to a batched host (background_dir_carried): that copy is the blank a run "
                                   "of the same input reads by default, at a path that is new on every attempt",
    "nanowell_registration_from":  "a folder a person named is taken as it is — every timepoint's tile "
                                   "positions, lattice, central square and nanowell addresses come from it, "
                                   "checked only to fit the plate's tiles — so another folder, or none, "
                                   "gives other addresses and other numbers. Keyed by the folder's identity "
                                   "(registration_identity), which a remote host is sent in place of the path; "
                                   "a folder the app carried to a host is reused only where it is exact, and "
                                   "is not keyed",
    "background_well":             "which well inside it that blank is",
    "background_well_map":         "which blank corrects which well, so a well "
                                   "re-paired to a different blank is corrected "
                                   "against different pixels",
    # ── what is written into the output archive ─────────────────────────────
    "no_save_tophat":              "decides whether corrected images are archived",
    # ── the gate the plate is scored against ────────────────────────────────
    "no_auto_threshold":           "turns off the on/off gate the CSV columns use",
    "pos_control_well":            "the positive control the gate is fitted to",
    "neg_control_well":            "the negative control the gate is fitted to",
    # ── nanowell mode ───────────────────────────────────────────────────────
    "nanowell_format":             "turns the mode on and fixes the lattice pitch and nanowell "
                                   "diameter every site is found, addressed and measured with",
    "nanowell_cell_diameter_um":   "the scale the label-free segmenter looks for cells at",
    "nanowell_margin_um":          "how far inside a tile a nanowell must lie for that tile to "
                                   "own it, hence which pixels its cells are counted from",
    "nanowell_square_edge_deg":    "the orientation check that refuses a lattice fitted a sixth "
                                   "of a turn off, so which timepoints are addressed at all",
    "nanowell_occluded_below":     "the visibility under which a nanowell carries no count, so "
                                   "which sites have a number at all",
    "nanowell_clipped_below":      "the same for a nanowell cut by the edge of the tiles",
    "nanowell_diameter_um":        "a custom format's nanowell diameter, which every site is found "
                                   "and measured with",
    "nanowell_pitch_um":           "a custom format's lattice pitch, which every site is addressed with",
    "nanowell_geometry":           "whether the array is found as a hexagonal lattice in a circle or by "
                                   "its contrast with the geometry inferred, so which sites exist and "
                                   "every address",
    "nanowell_cellpose_model":     "the model the label-free count segments with, so every count",
    "nanowell_segment_on":         "the image that model is given (as imaged, or rim-divided), so every count",
    "nanowell_segment_scope":      "whether that model is given each nanowell's crop or the whole tile, so what "
                                   "it sees around each cell and every count",
    "nanowell_segment_scale":      "what that model's input is scaled by (the nanowells' interiors or the whole "
                                   "tile), so what contrast every cell had",
    "nanowell_resize":             "whether Cellpose resizes that input to the cell diameter first, so the scale "
                                   "every cell was seen at",
    "nanowell_flow_threshold":     "Cellpose's flow threshold for the count, which drops masks, so every count",
    "nanowell_cellprob_threshold": "Cellpose's cell-probability floor for the count, so which cells are found",
    "nanowell_empty_well":         "the empty well every confluence is calibrated against, so every "
                                   "confluence",
    "nanowell_fluor_background":   "what every fluorescence number is measured above (the well's own "
                                   "floor or the empty well's), so every fluorescence number",
    "nanowell_grid":               "the described grid a dataset without an acquisition record is "
                                   "placed from, so where every tile and nanowell sits",
    "nanowell_scan":               "the order the described grid's fields were taken in, the same",
    "nanowell_overlap_percent":    "the described grid's tile spacing, the same",
    "nanowell_pixel_size_um":      "the described grid's pixel size, which scales every distance "
                                   "and area measured",
    # ── which pixels every measurement is made on (a multi-page image) ──────
    "z_handling":                  "a projection, a chosen plane and the first plane are different pixels, so every "
                                   "measurement",
    "z_plane_index":               "which plane 'one plane' measures on",
    "z_range_index":               "which planes every handling considers",
    "z_step_every":                "which planes of the range every handling considers",
    "z_volume_method":             "plane linking and a 3-D segmentation draw different objects, so every label",
    "smfish_filter_z":             "a 3-D and a per-plane spot filter give values on different scales, so every smFISH "
                                   "count",
    "z_step_um":                   "the spacing between planes scales every 3-D distance and every volume",
    "pixel_size_um":               "the XY pixel size scales every 3-D distance and every volume",
    # ── how a filename is read ──────────────────────────────────────────────
    "filename_schema":             "decides which token is the well, fov, timepoint",
    "filename_sep":                "the same, and a wrong one groups nothing",
}

#: Every other parser destination, with the reason it is *not* in the key. This
#: exists so that adding an option to the pipeline is a decision rather than an
#: omission: the liveness test requires ``KEYED_ON | NOT_KEYED_ON`` to be the
#: whole parser, so a new option fails the suite until someone has said which
#: side of the line it falls on.
NOT_KEYED_ON: dict[str, str] = {
    # Identity, not configuration — the well's own output path already carries
    # these, and this digest has to be computable for a plate wherever it runs.
    "input_dir":             "where the images came from",
    "output_dir":            "where the results go",
    "scratch_dir":           "where intermediates are staged",
    "scratch_fallback_dir":  "where intermediates are staged when nothing else is chosen",
    "csv_prefix":            "renames the CSV, so a change already misses the "
                             "existing-output check by filename",
    # Re-processing knobs. Keying on these is what would stop a forced re-run
    # landing in the same place and overwriting what is there.
    "force":                 "asks for a re-run; it does not change the result",
    "force_wells":           "the same, for named wells",
    "incremental":           "asks for reuse; it does not change the result",
    "only_wells":            "which wells run, not how any one is computed",
    "only_wells_absent_ok":  "whether a named well absent from one batch's input "
                             "is skipped or refused; it computes nothing",
    "incremental_prior_dir": "where reuse looks, not what is computed",
    # The classical segmenter's choices, keyed through the derived ``classical_seeding`` block rather than as flags: the record
    # states what the run used (a default that fell back, the pixel size the depth is scaled with), and that is what is keyed.
    "classical_foreground":  "keyed through the derived classical_seeding block (its threshold entry)",
    "classical_seeds":       "keyed through the derived classical_seeding block (its seeds entry and the entries that rule keys)",
    "expected_nucleus_um":   "keyed through the derived classical_seeding block (the h_um entry it scales; unread by the spacing rule)",
    "nanowell_registration_carried": "marks the registration folder as one the app carried to a remote host "
                                     "rather than one a person named; it is read by the key of "
                                     "nanowell_registration_from (a carried folder is not keyed), never keyed "
                                     "itself",
    "nanowell_registration_identity": "the identity of the folder a person named, sent to a remote host in place "
                                      "of its path, which the host cannot read; it stands in for "
                                      "nanowell_registration_from's value in the key, never keyed beside it",
    "nanowell_hold_dir":     "where a batch holds the wells left to the run's final re-anchoring pass; "
                             "that pass computes what the batch's own pass would have, from more wells",
    "nanowell_reanchor_only": "runs only the re-anchoring over wells already computed under these settings",
    "suspend_file":          "where a request to stop early may appear; what "
                             "is computed for the groups that run is unchanged",
    "background_dir_carried": "marks --background_dir as the app's own copy of the input's blank on a batched "
                              "remote host rather than a directory a person named; it is read by the key of "
                              "background_dir (a carried copy is not keyed), never keyed itself",
    "background_dir_alias":  "earlier paths of the same blank; it only widens "
                             "which recorded digests count as these settings",
    # Tracking runs after a well is measured and changes no measurement, so none of its options is a key: keying on
    # one would segment a plate again to change how its cells are linked (decision 12).
    "track":                 "how cells are linked changes no measurement; keying on it would segment a plate "
                             "again to change its linking",
    "track_model":           "how cells are linked changes no measurement; keying on it would segment a plate "
                             "again to change its linking",
    "track_no_drift":        "how cells are linked changes no measurement; keying on it would segment a plate "
                             "again to change its linking",
    "track_no_division_filter": "how cells are linked changes no measurement; keying on it would segment a plate "
                                "again to change its linking",
    "track_interval_min":    "a label for durations; changes no measurement",
    "track_python":          "the host's own interpreter path",
    # Execution and machine. The digest must be identical for the same plate
    # computed locally and on a worker host.
    "workers":               "how many wells run at once",
    "tf_threads":            "TensorFlow's thread count",
    "cpu_only":              "which device runs the segmenter",
    "allow_low_disk":        "a pre-flight refusal, not a computation",
    "no_run_check":          "skips the end-of-run audit; computes nothing",
    # Recorded rather than applied. The run writes this number into the sidecar
    # as the dataset's stated cut and never acts on it, so two runs differing
    # only here produce byte-identical CSVs -- and keying on it would make
    # changing a threshold cost a full re-segmentation, which is the opposite
    # of the reason it is recorded rather than applied. ``no_focus_metric``,
    # which decides whether the column exists at all, IS keyed.
    "focus_min":             "recorded in the sidecar; the run never acts on it",
    "focus_min_z_setting":   "the Z setting the stated focus cut was typed for, recorded beside it; never acted on",
    # How the archived images are stored, never what is computed or which
    # images a reader can open. Every CSV value is measured from the in-memory
    # float arrays before anything is saved, so the CSVs are byte-identical
    # under either value of either option; a phase frame is readable either
    # way (from out/ when copied, from in/ when referenced); and a _tophat
    # differs by at most half a count of rounding — which can move the
    # end-of-run auto-threshold *default* by a fraction of a count, a suggested
    # gate the user can edit, not a measurement. Every reader completes the
    # phase channel from in/ whatever the sidecar records, so a well that
    # keeps an earlier run's storage is still read correctly. Keying on them would also
    # cost every existing plate a full re-segmentation the first time it is
    # run after these options appeared, because the parser always sets them
    # and no digest recorded before them carries them.
    "phase_output":          "whether the uncorrected phase frame is archived "
                             "again or read back from the input archive",
    "tophat_dtype":          "the storage type of the corrected frames, not "
                             "their values beyond half-count rounding",
}


#: The keys that describe a nanowell run, and only a nanowell run (:func:`settings_digest`).
_NANOWELL_PREFIX = "nanowell_"
#: The keys that describe a Cellpose segmentation, and only one: they count when ``segmentation_method`` is one of
#: :data:`CELLPOSE_METHODS` (``process_microscopy._CELLPOSE_METHODS``; a test holds the two equal). Their parser
#: defaults sit in every run's options, so keyed on a StarDist run they changed its digest whenever a Cellpose
#: default moved — the change of the default model to cpsam would have read every StarDist plate as recorded under
#: other settings.
_CELLPOSE_PREFIX = "cellpose_"
CELLPOSE_METHODS = ("cellpose", "cellpose_labelfree")


def settings_digest(opts) -> str:
    """A stable short hash of the options in :data:`KEYED_ON` that *opts* sets.

    Absent keys are omitted rather than defaulted, so the digest depends only on
    what the run actually stated. Values are rendered through ``json.dumps`` with
    sorted keys, so a list's order still counts — ``fluor_tokens`` of
    ``["GFP", "RFP"]`` produces different CSV columns from ``["RFP", "GFP"]`` —
    while a dict's key order does not.

    Returns ``""`` when *opts* sets none of them, which a caller must read as
    "unknown", never as "matches".
    """
    return _digest(opts, KEYED_ON, skip_nanowell_outside_mode=True, skip_cellpose_outside_method=True)


def _before_cpsam(opts) -> dict:
    """*opts* as a build from before Cellpose-SAM became the default recorded the same configuration: the parser's
    ``cellpose_model`` default was cyto3, a nanowell run's cyto3 was sent as no ``nanowell_cellpose_model`` at
    all, and there was no ``nanowell_segment_on`` (every run segmented the rim-divided tile). Only where the two describe the same work: a run that segments with Cellpose keeps its model (cyto3 then
    and cpsam now are different counts), and a nanowell run keeps any model but cyto3."""
    out = dict(opts)
    try:
        method = opts.get("segmentation_method")
        nanowell = bool(opts.get("nanowell_format"))
    except AttributeError:
        return out
    # A nanowell run segments with ``nanowell_cellpose_model`` and never reads ``cellpose_model``, though its method is
    # pinned to a Cellpose one (``nanowell_options_from_args``); the earlier build hashed that parser default, cyto3.
    if "cellpose_model" in out and (method not in CELLPOSE_METHODS or nanowell):
        out["cellpose_model"] = "cyto3"
    if "nanowell_cellpose_model" in out and (not nanowell or out["nanowell_cellpose_model"] == "cyto3"):
        out["nanowell_cellpose_model"] = None
    # Nor was there a choice of what the model is given: every run segmented the rim-divided tile.
    if "nanowell_segment_on" in out and (not nanowell or out["nanowell_segment_on"] == "rim"):
        out["nanowell_segment_on"] = None
    # Nor of how much of the tile: every run segmented the whole of it.
    if "nanowell_segment_scope" in out and (not nanowell or out["nanowell_segment_scope"] == "tile"):
        out["nanowell_segment_scope"] = None
    # Nor of what it was scaled by: every run scaled by the tile's own range.
    if "nanowell_segment_scale" in out and (not nanowell or out["nanowell_segment_scale"] == "tile"):
        out["nanowell_segment_scale"] = None
    # Nor of whether Cellpose resized it: every run resized it to the cell diameter.
    if "nanowell_resize" in out and (not nanowell or out["nanowell_resize"] == "cell"):
        out["nanowell_resize"] = None
    return out


#: The ways earlier builds computed :func:`settings_digest`, newest first. Each is a change to the *definition*
#: that left the same options hashing to a different value, so a plate recorded by such a build would read as
#: recorded under other settings — its finished wells re-run, its half-finished wells' checkpoints refused — though
#: nothing it computes differs. Each entry says what the earlier definition did differently.
_EARLIER_DEFINITIONS: tuple[dict, ...] = (
    # Before the Cellpose options stopped counting outside a Cellpose segmentation, and while cyto3 was the default
    # model (:func:`_before_cpsam`).
    {"skip_nanowell_outside_mode": True, "without": frozenset(), "skip_cellpose_outside_method": False,
     "as_recorded": _before_cpsam},
    # Before the nanowell options stopped counting outside nanowell mode, and before ``nanowell_geometry``
    # existed. Their parser defaults were hashed into every run's digest — cyto3's among them.
    {"skip_nanowell_outside_mode": False, "without": frozenset({"nanowell_geometry"}),
     "skip_cellpose_outside_method": False, "as_recorded": _before_cpsam},
)

#: Joins a settings key's current digest to the digests earlier builds would have recorded for the same options
#: (:func:`settings_key_for`). Not a hex character, so it can never occur inside a digest.
KEY_ALIAS_SEP = "~"


def legacy_settings_digests(opts) -> tuple[str, ...]:
    """The digests earlier builds — or earlier attempts — would have recorded for *opts*, distinct and without the
    current one.

    An earlier attempt counts when it differed only in where the blank was read from (``background_dir_alias``):
    a batched remote run's blank lives in its run directory, which is new on every attempt, so without this the
    digest changed on every resume and the pipeline pruned the half-finished wells' checkpoints as another
    configuration's.
    """
    current = settings_digest(opts)
    variants = [opts]
    try:
        aliases = [a for a in (opts.get("background_dir_alias") or ()) if a]
    except AttributeError:
        aliases = []
    if _blank_is_carried(opts):
        # What a build from before the carried copy was left out of the key recorded for this attempt's path.
        variants.append({**opts, _CARRIED_KEY: False})
    if aliases and opts.get("background_dir"):
        variants += [{**opts, "background_dir": alias, _CARRIED_KEY: False} for alias in aliases]

    found = []
    for variant in variants:
        digests = [] if variant is opts else [settings_digest(variant)]
        # The current definition with each well option as typed: what the build that introduced them recorded.
        digests.append(_digest(variant, KEYED_ON, skip_nanowell_outside_mode=True, skip_cellpose_outside_method=True,
                               as_spelled=True))
        digests += [_digest(definition["as_recorded"](variant), KEYED_ON.keys() - definition["without"],
                            skip_nanowell_outside_mode=definition["skip_nanowell_outside_mode"],
                            skip_cellpose_outside_method=definition["skip_cellpose_outside_method"])
                    for definition in _EARLIER_DEFINITIONS]
        for digest in digests:
            if digest and digest != current and digest not in found:
                found.append(digest)
    return tuple(found)


def settings_key_for(opts) -> str:
    """The run's settings key: its digest, then the digests earlier builds would have recorded, ``~``-joined.

    Passed everywhere the pipeline asks "was this made under these settings?", so a well or a checkpoint an
    earlier build recorded for the same options is recognised as this run's. Only the first part is ever
    *written* (:func:`primary_settings_key`); the rest are accepted, never recorded.
    """
    parts = [settings_digest(opts), *legacy_settings_digests(opts)]
    try:
        gated = "no_auto_threshold" in opts
    except TypeError:
        gated = False
    if gated:
        # The one keyed option no well's own output depends on: it switches only the plate-level gating pass
        # (pipeline/auto_threshold_pass.py). A batched host, and a remote run that sends part of a plate, are always
        # given it, so a well they computed is this run's either way, and a later local run reuses it.
        toggled = {**opts, "no_auto_threshold": not opts.get("no_auto_threshold")}
        parts += [d for d in (settings_digest(toggled), *legacy_settings_digests(toggled)) if d and d not in parts]
    return KEY_ALIAS_SEP.join(parts)


def primary_settings_key(key: str) -> str:
    """The digest a settings key records and names directories after: its first part."""
    return str(key or "").split(KEY_ALIAS_SEP, 1)[0]


def settings_key_aliases(key: str) -> tuple[str, ...]:
    """Every digest a settings key accepts, the current one first."""
    return tuple(part for part in str(key or "").split(KEY_ALIAS_SEP) if part)


def _canonical_well(value):
    """A well named in an option, as the pipeline acts on it: ``h12`` and ``H12`` are one well
    (``util.well_token.canonical_well_label``); a value that names no well is kept as given (the pipeline refuses it)."""
    return canonical_well_label(str(value)) or value


#: Options whose value is a spelling of something the pipeline canonicalises before acting on it, with the function
#: that does: digested raw, two spellings of the same well gave two settings keys and re-ran the plate (review
#: tracker L6).
_CANONICAL = {"nanowell_empty_well": _canonical_well}


_REGISTRATION_KEY = "nanowell_registration_from"


def registration_identity(folder) -> str:
    """The identity a named Reuse registration folder is keyed by: a hash of its path as typed, with ``~`` expanded
    and any trailing separator removed, so a folder typed with a trailing slash or backslash is the same folder.

    A hash, not the path: a remote run is sent it as ``--nanowell_registration_identity`` while the host reads the
    folder from a copy in its own run directory (``services.remote_registration``) — a path that changes with every
    attempt and so cannot be the key — and the host's key must equal the one this computer computes for the same
    run. Moving the folder changes it, which costs a recompute, never a wrong reuse."""
    text = os.path.expanduser(str(folder)).rstrip("/\\") or str(folder)
    return hashlib.blake2b(text.encode(), digest_size=8).hexdigest()


def _registration_value(opts) -> str | None:
    """The value :data:`KEYED_ON`'s ``nanowell_registration_from`` contributes: the named folder's identity
    (:func:`registration_identity`, or the one a host was sent), or ``None`` — not keyed — when no folder is named
    or the folder is one the app carried to a host, which the run reuses only where it is exact."""
    if opts.get("nanowell_registration_carried"):
        return None
    sent = opts.get("nanowell_registration_identity")
    if sent:
        return str(sent)
    folder = opts.get(_REGISTRATION_KEY)
    return registration_identity(folder) if folder else None



_CARRIED_KEY = "background_dir_carried"


def _blank_is_carried(opts) -> bool:
    """Whether *opts* names a ``background_dir`` that is the app's copy of the input's own blank on a batched
    remote host (``RemoteRunner._build_remote_argv``), which is left out of the digest: the well it corrects is the
    one a run reading the same blank from its input computes, so a later run here, or a single-shot remote one,
    must recognise it — and the copy's path, inside the run directory, says nothing about the blank."""
    try:
        return bool(opts.get(_CARRIED_KEY) and opts.get("background_dir"))
    except AttributeError:
        return False


#: The ``classical_seeding`` block of ``pipeline_info.json`` (``pipeline.classical_segment.ClassicalSeeding.record``), which
#: ``pipeline.zstack_volume.run_classical_seeding`` sets on the run's namespace. Not a parser option and not in
#: :data:`KEYED_ON`: it is *derived* (the record's pixel size is in no flag, and the seeding rule is a constant), and it counts
#: only when the classical segmenter converted its seed spacing and smoothing from micrometres. A run with no pixel size keeps
#: the 5 pixels it always had and adds nothing here, so its digest is the one an earlier build recorded; a run that did convert
#: adds it to every digest :func:`legacy_settings_digests` offers too, so what an earlier build recorded for the same flags
#: (labels seeded at 5 pixels) is not accepted as this run's. The block is hashed without its ``threshold`` entry, which is
#: keyed on its own (:data:`_THRESHOLD_KEY`), so that the two differences read as what they are.
_SEEDING_KEY = "classical_seeding"

#: The threshold method of a classical run (the block's ``threshold`` entry), keyed for every classical run, whatever its pixel
#: size, **except** the one every earlier record was made with (``pipeline.classical_segment.LEGACY_FOREGROUND``, Otsu's): a record
#: with no ``threshold`` entry, or no block, was made with Otsu, and so is a run that asks for ``otsu``; neither adds anything to
#: the payload, so the Otsu build's digest is unchanged and the two are one measurement under one key. Another engine has no
#: threshold to key.
_THRESHOLD_KEY = "classical_threshold"

#: The seed rule of a classical run (the block's ``seeds`` entry and the entries its registry entry declares keyed,
#: ``pipeline.classical_segment.SeedMethod.keyed``), keyed unless it is the rule every earlier record was made with
#: (``LEGACY_SEEDS``, ``spacing``): a record with no ``seeds`` entry is exactly one that states it, and neither adds anything to the
#: payload, so the digest of every earlier record is what the earlier build recorded. What a rule keys is read from the registry,
#: not listed here.
_SEEDS_KEY = "classical_seeds"


def _seed_entries() -> frozenset[str]:
    """Every entry of the block that some seed rule derives (``SeedMethod.record_entries``) or that states why the rule was chosen:
    none is keyed on its own (the keyed ones are put back by :func:`_classical_seeds`), and the seeding block is hashed without them."""
    # heavy: would load matplotlib, matplotlib.backends, numpy
    from pipeline.classical_segment import SEED_METHODS

    return frozenset(e for m in SEED_METHODS.values() for e in m.record_entries) | {"seeds_reason"}


def _is_classical(opts) -> bool:
    try:
        return opts.get("segmentation_method") == "classical_threshold"
    except AttributeError:
        return False


def _classical_seeding(opts) -> dict | None:
    """The :data:`_SEEDING_KEY` block of *opts* when it counts (a classical run seeded from micrometres), else ``None``;
    without its ``threshold`` and seed-rule entries (:func:`_classical_threshold`, :func:`_classical_seeds`)."""
    block = opts.get(_SEEDING_KEY) if _is_classical(opts) else None
    if isinstance(block, dict) and block.get("basis") == "micrometres":
        derived = _seed_entries() | {"threshold", "seeds"}
        return {k: v for k, v in block.items() if k not in derived}
    return None


def _classical_threshold(opts) -> str | None:
    """The threshold method a classical run in *opts* recorded (:data:`_THRESHOLD_KEY`), else ``None``: a record without the entry,
    or one that states Otsu's, was made with the foreground the Otsu build's digest never carried, so it must add nothing here."""
    if not _is_classical(opts):
        return None
    # heavy: would load matplotlib, matplotlib.backends, numpy
    from pipeline.classical_segment import LEGACY_FOREGROUND

    block = opts.get(_SEEDING_KEY)
    if isinstance(block, dict) and "threshold" in block and block["threshold"] != LEGACY_FOREGROUND:
        return str(block["threshold"])
    return None


def _classical_seeds(opts) -> dict | None:
    """The seed rule a classical run in *opts* recorded (:data:`_SEEDS_KEY`) with the entries its registry entry keys, else
    ``None``: a record without a ``seeds`` entry was made with the ``spacing`` rule, which the earlier build's digest never carried."""
    if not _is_classical(opts):
        return None
    # heavy: would load matplotlib, matplotlib.backends, numpy
    from pipeline.classical_segment import LEGACY_SEEDS, SEED_METHODS

    block = opts.get(_SEEDING_KEY)
    if not isinstance(block, dict) or block.get("seeds", LEGACY_SEEDS) == LEGACY_SEEDS:
        return None
    rule = SEED_METHODS.get(block["seeds"])
    keyed = ("seeds", *(rule.keyed if rule is not None else ()))
    return {k: block[k] for k in keyed if k in block}


def _payload(opts, keys, *, skip_nanowell_outside_mode: bool, skip_cellpose_outside_method: bool = False,
             as_spelled: bool = False) -> dict[str, str]:
    """What *keys* contribute from *opts*, each as the text that is hashed: the one place the normalisation lives, so
    :func:`_digest` (which hashes it) and :func:`settings_difference` (which compares it) cannot come to disagree.
    With *as_spelled*, the :data:`_CANONICAL` options as typed, which is how the build that introduced them recorded
    them (:func:`legacy_settings_digests` accepts that digest too)."""
    payload = {}
    try:
        nanowell = bool(opts["nanowell_format"])
    except (KeyError, TypeError):
        nanowell = False
    try:
        cellpose = opts["segmentation_method"] in CELLPOSE_METHODS
    except (KeyError, TypeError):
        cellpose = False
    for key in sorted(keys):
        if skip_cellpose_outside_method and key.startswith(_CELLPOSE_PREFIX) and not cellpose:
            continue                     # a default nothing in this run used (``_CELLPOSE_PREFIX``)
        if skip_nanowell_outside_mode and key.startswith(_NANOWELL_PREFIX) and not nanowell:
            # The nanowell options carry parser defaults on every run, nanowell or not. Keyed on them
            # outside the mode, every plate recorded before they existed would read as recorded under
            # other settings and be re-run (roll-up review X5); they describe nothing such a run did.
            continue
        try:
            value = _registration_value(opts) if key == _REGISTRATION_KEY else opts[key]
        except (KeyError, TypeError, AttributeError):
            continue
        if key == "background_dir" and _blank_is_carried(opts):
            value = ""                   # the parser's default, "read from the input": what the copy stands for
        if value is None:
            continue
        if key in _CANONICAL and not as_spelled:
            value = _CANONICAL[key](value)
        try:
            payload[key] = json.dumps(value, sort_keys=True, default=str)
        except (TypeError, ValueError):
            payload[key] = repr(value)
    seeding = _classical_seeding(opts)
    if seeding is not None:
        payload[_SEEDING_KEY] = json.dumps(seeding, sort_keys=True, default=str)
    threshold = _classical_threshold(opts)
    if threshold is not None:
        payload[_THRESHOLD_KEY] = json.dumps(threshold)
    seeds = _classical_seeds(opts)
    if seeds is not None:
        payload[_SEEDS_KEY] = json.dumps(seeds, sort_keys=True)
    return payload


def _digest(opts, keys, *, skip_nanowell_outside_mode: bool, skip_cellpose_outside_method: bool = False,
            as_spelled: bool = False) -> str:
    """The digest of *keys* in *opts* (:func:`_payload`, hashed)."""
    payload = _payload(opts, keys, skip_nanowell_outside_mode=skip_nanowell_outside_mode,
                       skip_cellpose_outside_method=skip_cellpose_outside_method, as_spelled=as_spelled)
    if not payload:
        return ""
    blob = "|".join(f"{k}={payload[k]}" for k in sorted(payload))
    return hashlib.blake2b(blob.encode(), digest_size=8).hexdigest()


def settings_difference(recorded_opts, current_opts) -> list[str]:
    """The :data:`KEYED_ON` keys whose contribution differs between two configurations, sorted.

    Exactly what :func:`settings_digest` hashes, so ``settings_difference(a, b) == []`` exactly when
    ``settings_digest(a) == settings_digest(b)``: the same skips (a nanowell option outside nanowell mode, a Cellpose
    option outside a Cellpose method), the same normalisation. A key present in one and absent from the other counts.
    """
    def payload(opts):
        return _payload(opts, KEYED_ON, skip_nanowell_outside_mode=True, skip_cellpose_outside_method=True)

    before, after = payload(recorded_opts), payload(current_opts)
    differs = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    if "pixel_size_um" in differs:
        # The flag itself differs (a volume run, whose plan fills it in): it is the whole story, the seeding and a scaled
        # background radius follow it.
        differs.discard(_SEEDING_KEY)
        differs -= {k for k in _RADIUS_KEYS if _radius_was_scaled(recorded_opts, current_opts, k)}
    return sorted(differs)


#: What the seeding is called in a "What differs" list: it is derived from the pixel size and no flag names it, so the
#: sentence says what a person changed (the acquisition record's pixel size appeared, went, or moved) and why it matters.
SEEDING_DIFFERENCE_PHRASE = "the pixel size (the classical segmenter's seed spacing follows it)"

#: What the threshold method is called in a "What differs" list: no flag names it (the segmenter's rule changed, and the sidecar
#: records which rule a run used), so the sentence says what differs in plain words.
THRESHOLD_DIFFERENCE_PHRASE = "the classical segmenter's threshold method"


SEEDS_DIFFERENCE_PHRASE = "the classical segmenter's seed rule"


#: What a background radius that nobody typed is called in a "What differs" list: the run settled it from the pixel size, so
#: ``--tophat_radius_*`` is a flag the person never gave.
BACKGROUND_RADIUS_DIFFERENCE_PHRASE = "the background radius (it follows the pixel size)"
_RADIUS_KEYS = ("tophat_radius_nir", "tophat_radius_fluor")


def radius_was_scaled(block, channel: str) -> bool:
    """Whether a run's ``background_radius`` block (the sidecar's, ``pipeline.zstack_volume.resolve_background_radius``) says
    the ``"nir"`` or ``"fluor"`` radius was settled from the pixel size, so that nobody typed it. A missing or older block
    answers no."""
    entry = block.get(channel) if isinstance(block, dict) else None
    return isinstance(entry, dict) and entry.get("source") == "scaled"


def _radius_untyped(opts, key: str) -> bool:
    """Whether the *key* radius of a run's options was not typed: its ``background_radius`` block says ``scaled`` or
    ``default``, or the options carry no block (an earlier build) and the radius is the 100 px default
    (``util.background_defaults.DEFAULT_BACKGROUND_RADIUS_PX``). A radius that was typed is the person's flag."""
    if not isinstance(opts, dict):
        return False
    block = opts.get("background_radius")
    entry = block.get(key.rsplit("_", 1)[1]) if isinstance(block, dict) else None
    if isinstance(entry, dict):
        return entry.get("source") in ("scaled", "default")
    return opts.get(key) == DEFAULT_BACKGROUND_RADIUS_PX


def _radius_was_scaled(recorded_opts, current_opts, key: str) -> bool:
    """Whether *key*'s radius was typed on neither run, so that a difference in it follows the pixel size and is no flag
    somebody gave."""
    return _radius_untyped(recorded_opts, key) and _radius_untyped(current_opts, key)


def difference_phrase(key: str) -> str:
    """How a key :func:`settings_difference` returned reads in a sentence: ``--key`` for an option, the pixel-size phrase
    (:data:`SEEDING_DIFFERENCE_PHRASE`) for the derived seeding and the threshold phrase
    (:data:`THRESHOLD_DIFFERENCE_PHRASE`) for the derived threshold method, which have no flag."""
    if key == _THRESHOLD_KEY:
        return THRESHOLD_DIFFERENCE_PHRASE
    if key == _SEEDS_KEY:
        return SEEDS_DIFFERENCE_PHRASE
    return SEEDING_DIFFERENCE_PHRASE if key == _SEEDING_KEY else f"--{key}"


def difference_phrases(keys: list[str], recorded_opts, current_opts) -> list[str]:
    """The sentence's items for *keys* (from :func:`settings_difference`), in order and without repeats: a radius both
    runs scaled from the pixel size is one :data:`BACKGROUND_RADIUS_DIFFERENCE_PHRASE`, not the flags nobody typed."""
    phrases: list[str] = []
    for key in keys:
        phrase = (BACKGROUND_RADIUS_DIFFERENCE_PHRASE
                  if key in _RADIUS_KEYS and _radius_was_scaled(recorded_opts, current_opts, key) else difference_phrase(key))
        if phrase not in phrases:
            phrases.append(phrase)
    return phrases


def settings_match(recorded: str, current: str) -> bool:
    """Whether a well recorded under *recorded* may be reused by *current*.

    An empty *recorded* means the well predates this record, and is accepted:
    grandfathering, so introducing the check does not force every user to
    re-process every plate they touch. The cost is that a plate written before
    this existed keeps the old behaviour until its next forced run, which is
    stated in the docs rather than left for someone to discover.

    An empty *current* means this run could not describe itself, and is also
    accepted — refusing there would make every caller that cannot supply opts
    re-run the world.
    """
    if not recorded or not current:
        return True
    # *current* may carry the digests earlier builds would have recorded for the same options
    # (:func:`settings_key_for`); a well recorded under any of them was made under these settings.
    return recorded in settings_key_aliases(current)
