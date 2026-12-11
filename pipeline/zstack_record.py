"""What a run records about how it measured Z stacks, and the rule that keeps a well measured before that existed.

Standard library at module scope, plus ``util/``: the remote client (``services/remote_finished_wells``) and the
pipeline both import it, and neither should need the imaging stack to ask whether a well is kept. The one function
that reads an image header (:func:`first_member_depth`) imports ``pipeline.zstack`` where it runs.

**Page-0 wells.** A well measured by a build that had no Z handling read page 0 of every multi-page member. Its
settings record holds a digest taken without the four Z keys; once those keys are keyed (``util.settings_digest``),
the same options with ``--z_handling max`` give another digest, and the well would be recomputed. Settings the user
did not change should not discard numbers, so :func:`page0_settings_key` — the key a run of that earlier build
would have recorded — is accepted by the whole-well skip alone (``pipeline.well_skip.finished_output``). It is never
given to the incremental path or the field checkpoints: a well is kept whole or measured whole, never both.
Re-measuring such a well is *Redo it* (``--force`` / ``--force_wells``).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from util.aw_safe import swallow
from util.json_write import write_json_atomic

#: The four options that say which pixels a measurement is made on. Each defaults to ``None``, which the settings
#: digest skips, so a run that sets none of them keeps every digest recorded before they existed.
Z_KEYS = ("z_handling", "z_plane_index", "z_range_index", "z_step_every")

#: The keys of the sidecar's ``z`` block, exactly: a run writes every one, so a reader never has to ask whether a
#: key is absent because it was unset or because the block predates it.
BLOCK_KEYS = ("handling", "planes_total", "plane_indices", "plane_index", "range_index", "step_every", "z_step_um",
              "volume_method", "smfish_filter_z", "fallbacks", "page0_wells")


def parse_range(text) -> tuple[int, int]:
    """``"A:B"`` as ``(A, B)``: two integers (surrounding spaces allowed). The one parser of a Z range, standard
    library only, shared by the CLI validation and ``pipeline.zstack``. Raises ``ValueError`` with the sentence a
    person reads; the order and the sign are the caller's to check."""
    parts = str(text).split(":")
    try:
        if len(parts) != 2:
            raise ValueError
        return int(parts[0]), int(parts[1])
    except ValueError:
        raise ValueError(f"A Z range is written A:B, two plane indices; got {text!r}.") from None


def page0_settings_key(opts: dict) -> str:
    """The settings key of *opts* with the four Z keys unset: what a build without Z handling recorded for them.

    Legacy aliases are included, because it goes through ``settings_key_for`` like the run's own key.
    """
    from util.settings_digest import settings_key_for

    return settings_key_for({**opts, **{k: None for k in Z_KEYS}})


#: ``cell_gating``'s record of the values the auto-threshold pass wrote itself: ``{channel: {"value", "z_handling"}}``.
#: A value in ``thresh_frac_on`` that equals its record is the pass's, and is estimated again when a run measures on
#: another Z handling; one with no record, or one the user has edited since (so it no longer equals it), is the
#: user's and is never touched. Review's writer drops a channel's record when the user changes its value.
AUTO_THRESHOLD_KEY = "thresh_frac_on_auto"
#: ``cell_gating``'s stamp of the Z handling of the output the user's gates and thresholds were last saved against
#: (``null`` for an output that read page 0): Home says so when the output has since been measured on another.
Z_HANDLING_STAMP_KEY = "z_handling_at_save"


def is_auto_value(value, record) -> bool:
    """Whether *value* is still the number the auto-threshold pass wrote (*record* is its ``AUTO_THRESHOLD_KEY`` entry)."""
    if not isinstance(record, dict) or isinstance(record.get("value"), bool):
        return False
    try:
        return float(value) == float(record["value"])
    except (TypeError, ValueError, KeyError):
        return False


#: The handling's name as a person reads it: the Analyze card's options, the Home receipt's *Measured on* row, and the
#: sentences of the re-run warning (:func:`handling_changed`). ``None`` is a run that read page 0 of each stack.
HANDLING_WORDS = {"max": "Max projection", "mean": "Mean projection", "best_focus": "Best-focus plane",
                  "plane": "One plane"}
PAGE0_WORDS = "Plane 1 (earlier version)"


def handling_words(handling) -> str:
    """*handling* (a ``--z_handling`` value, or ``None`` for a run that predates the choice) as a person reads it."""
    if not handling:
        return PAGE0_WORDS
    return HANDLING_WORDS.get(str(handling), str(handling).replace("_", " "))


def handling_changed(prior_block: dict | None, current_opts: dict | None) -> str | None:
    """The earlier output's handling in words, when a run with *current_opts* would measure on another; else ``None``.

    *prior_block* is the output folder's ``z`` block (:func:`read_z_block`) and *current_opts* the run's options
    (``z_handling`` is the key read). The intensity scale moves when the handling does (maximum, mean and one plane
    give different intensities for the same cell), so thresholds, gates and the focus cut set on the earlier output
    are on another scale. Nothing is said for an output that holds no stacks (its block states ``planes_total`` of 1,
    or none: every handling reads the same pixels), and the planes a handling considers are not compared: the
    handling is what the decision of the re-run warning rests on.
    """
    block = prior_block if isinstance(prior_block, dict) else {}
    prior = block.get("handling") or None
    current = (current_opts or {}).get("z_handling") or None
    depth = block.get("planes_total")
    if prior == current or not (isinstance(depth, int) and not isinstance(depth, bool) and depth > 1):
        return None
    return handling_words(prior)


def rescale_sentence(prior_words: str) -> str:
    """The pre-flight sentence that says the saved settings were made on another intensity scale (§8a Q45)."""
    return (f"This output was measured on {prior_words}. Thresholds you set and gates were set on those intensities; "
            "check them after this run. Automatic thresholds are estimated again and the focus cut is reset.")


def drop_focus_cut_override(output_dir) -> bool:
    """Remove the user's focus-cut override (``qc_params.focus_min`` of ``persistence.json``) from *output_dir*.

    True when one was removed. Without the override Review reads the cut the run itself recorded, which is the
    default (``review.persistence.qc_params``). The document is Review's; only this one key is touched, and a document
    that is missing, unreadable or holds no override is left exactly as it is.
    """
    path = Path(output_dir) / "persistence.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    section = doc.get("qc_params") if isinstance(doc, dict) else None
    if not isinstance(section, dict) or "focus_min" not in section:
        return False
    del section["focus_min"]
    dropped = False
    with swallow(f"removing the focus-cut override from {path}"):
        write_json_atomic(path, doc)
        dropped = True
    return dropped


def read_z_block(info_path) -> dict:
    """The sidecar's ``z`` block, or ``{"handling": None}`` when it is absent or unreadable (a dataset written before
    Z handling existed)."""
    block = None
    with swallow(f"reading the z block of {info_path}"):
        info = json.loads(Path(info_path).read_text())
        block = info.get("z") if isinstance(info, dict) else None
    return dict(block) if isinstance(block, dict) else {"handling": None}


def first_member_depth(zip_path) -> int:
    """How many planes the first image member of the well archive *zip_path* holds (1 when it holds none, or cannot
    be read). Reads the header only."""
    import zipfile

    from pipeline.zstack import page_count
    from util.image_exts import is_run_input_member

    depth = 1
    with swallow(f"counting the planes of the first image in {zip_path}"):
        with zipfile.ZipFile(zip_path) as zf:
            for name in sorted(zf.namelist()):
                if is_run_input_member(name):
                    with zf.open(name) as fh:
                        depth = page_count(fh)
                    break
    return depth


def plate_depth(well_zips) -> int | None:
    """The plate's depth: the planes of the first image of its first well (``None`` with no well). One probe, which
    the run's block records as ``planes_total``; a mixed plate's other depths are the field records' ``z_planes``."""
    return first_member_depth(well_zips[0][1]) if well_zips else None


@dataclass
class Page0Reuse:
    """The page-0 key a run offers the whole-well skip, and the wells the skip kept because of it.

    ``key`` is empty when the run sets no Z handling: then the run's own key already is the page-0 key, and nothing
    is kept *as* page 0. ``kept`` collects the wells whose existing output was measured before Z handling existed.
    """

    key: str = ""
    kept: set[str] = field(default_factory=set)
    #: Every well the skip let stand, whatever key it stood under: a well *not* in it was handed to the pool to be
    #: measured. The run's page-0 list loses a well only when it was measured.
    stood: set[str] = field(default_factory=set)

    @classmethod
    def for_run(cls, opts: dict) -> Page0Reuse:
        return cls(key=page0_settings_key(opts) if opts.get("z_handling") else "")


def _wells_of(value) -> list[str]:
    return [str(w) for w in value] if isinstance(value, (list, tuple, set, frozenset)) else []


def recorded_z_step(input_dir) -> float | None:
    """The Z step in micrometres the acquisition record in *input_dir* (the run's ``in`` folder) states, or ``None``
    (no record, an unreadable one, or timepoints that disagree: ``util.acquisition_record.dataset_z`` answers ``None``
    for those)."""
    from util.acquisition_record import RECORD_FILENAME, dataset_z, read_record_file

    step = None
    with swallow(f"reading the Z step from the acquisition record of {input_dir}"):
        record = read_record_file(Path(input_dir) / RECORD_FILENAME)
        step = dataset_z(record)["z_step_um"] if record else None
    return float(step) if isinstance(step, (int, float)) and not isinstance(step, bool) else None


def z_block_for_run(opts: dict, *, planes_total: int | None, z_step_um: float | None, fallbacks=()) -> dict:
    """The ``z`` block a run writes: every key of :data:`BLOCK_KEYS`, ``page0_wells`` empty (the caller fills it).

    ``plane_indices`` are the acquisition indices (0-based, never renumbered after a stride or a range) the handling
    considers in a stack of *planes_total*; with no handling they are ``[0]``, the plane a run of that kind actually
    reads, and ``[]`` when the depth is unknown. ``volume_method`` and ``smfish_filter_z`` stay
    ``None`` until the whole-volume rows write them. ``pipeline.zstack`` is imported here, so the module stays
    importable without numpy (the remote client imports it).
    """
    from pipeline.zstack import ZSpec

    handling = opts.get("z_handling")
    indices: list[int] = [0] if handling is None and planes_total else []
    if handling is not None and planes_total:
        with swallow("listing the planes the Z handling considers"):     # a plane past the stack: the groups refused it
            indices = [int(i) for i in ZSpec.from_args(_namespace(opts)).planes(int(planes_total))]
    rng = opts.get("z_range_index")
    return {
        "handling": handling,
        "planes_total": None if planes_total is None else int(planes_total),
        "plane_indices": indices,
        "plane_index": opts.get("z_plane_index"),
        "range_index": [int(p) for p in str(rng).split(":")] if rng else None,
        "step_every": int(opts.get("z_step_every") or 1),
        "z_step_um": None if z_step_um is None else float(z_step_um),
        "volume_method": opts.get("z_volume_method"),
        "smfish_filter_z": opts.get("smfish_filter_z"),
        "fallbacks": [dict(f) for f in fallbacks],
        "page0_wells": [],
    }


def _namespace(opts: dict):
    """*opts* as an attribute namespace, for the readers that take parsed arguments."""
    from types import SimpleNamespace

    return SimpleNamespace(**opts)


def recorded_depth(info: dict) -> int | None:
    """The largest ``z_planes`` any field record of the sidecar's ``field_quality`` block holds, or ``None``.

    Each field record states the depth of the member it measured (``GroupLoader.planes_record``), so this is the
    plate's deepest stack; a plate whose first image is 2-D and whose other fields are stacks reads its true depth
    here and not from the first image. A run with no handling states no ``z_planes`` (it measured page 0), so the
    run report's ``page0_pages`` of each well it found stacks in is read as well.
    """
    depths = [f.get("z_planes") for rec in ((info.get("field_quality") or {}).get("wells") or {}).values()
              for f in ((rec or {}).get("fields") or []) if isinstance(f, dict)]
    depths += [rec.get("page0_pages") for rec in ((info.get("run_report") or {}).get("wells") or {}).values()
               if isinstance(rec, dict)]
    depths = [d for d in depths if isinstance(d, int) and not isinstance(d, bool) and d > 0]
    return max(depths) if depths else None


def forget_focus_cut(output_dir, prior_block: dict | None, opts: dict) -> str | None:
    """When a run measures on another handling than the earlier output, drop the focus cut the user set for it.

    The cut is on the focus measure of the earlier pixels; the default applies to the new ones (§8a Q42). Returns the
    sentence that says so, for the caller's log, or ``None`` when nothing was removed.
    """
    prior_words = handling_changed(prior_block, opts)
    if prior_words is None or not drop_focus_cut_override(output_dir):
        return None
    return (f"Z handling changed from {prior_words} to {handling_words(opts.get('z_handling'))}: the focus cut you "
            "set was removed, so the default applies.")


def merge_z_block(info_path, opts: dict, *, prior_page0=(), measured=(), kept: dict | None = None,
                  planes_total: int | None = None, z_step_um: float | None = None, fallbacks=(),
                  prior_block: dict | None = None, log=None) -> None:
    """Write this run's ``z`` block into the sidecar (:func:`z_block_for_run`), and keep ``page0_wells`` right.

    ``planes_total`` is the deepest ``z_planes`` among the sidecar's field records (:func:`recorded_depth`; the
    sidecar's field-quality block must already be written), and the *planes_total* argument — the probe of the first
    image — only when no field record states one.

    *kept* maps each well the skip kept as a page-0 well to its archive; only a well whose first image holds more
    than one plane is listed (on a single-page input every handling reads the same pixels, so nothing was ignored).
    ``page0_wells`` is the union of the wells the sidecar already lists (``pipeline.run_report`` lists the wells whose
    own record says they read page 0), the *prior_page0* wells this run did not *measure* (a well it was given and
    left standing, as well as one it was not given, still holds its earlier output), and the kept ones. *prior_page0* is read before the sidecar
    is rewritten at the start of the run, which drops the block. Nothing is written for a run with no handling, no
    page-0 well to carry and no stack on its input (*planes_total* of 1 or unknown), so a 2-D run's sidecar is
    unchanged; a run with no handling on a stack input writes the depth and ``handling: null``, which says what it did.
    """
    path = Path(info_path)
    handling = opts.get("z_handling")
    note = forget_focus_cut(path.parent, prior_block, opts)     # *prior_block*: the earlier ``z`` block, read before the rewrite
    if note:
        (log or logging.getLogger(__name__)).info(note)
    keep = sorted(w for w, zip_path in (kept or {}).items() if first_member_depth(zip_path) > 1)
    try:
        info = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    if not isinstance(info, dict):
        return
    z = info.get("z") if isinstance(info.get("z"), dict) else {}
    carried = set(_wells_of(prior_page0)) - set(_wells_of(measured))
    listed = sorted(set(_wells_of(z.get("page0_wells"))) | carried | set(keep))
    planes_total = recorded_depth(info) or planes_total
    if handling is None and not listed and "page0_wells" not in z and (planes_total or 1) <= 1:
        return
    info["z"] = {**z_block_for_run(opts, planes_total=planes_total, z_step_um=z_step_um, fallbacks=fallbacks),
                 "page0_wells": listed}
    with swallow(f"writing the z block into {path}"):
        write_json_atomic(path, info)


def merge_fetched_z_block(info_path, prior: dict, *, measured_wells) -> bool:
    """Put the local sidecar's page-0 wells back into a fetched sidecar, after a remote run. True when it wrote.

    The host's sidecar was written in an output folder that started empty, so its ``page0_wells`` names only the
    wells *it* kept (none, on a fresh folder) and none of the plate's earlier ones. The rule is :func:`merge_z_block`'s:
    the fetched list, plus the *prior* wells this run did not *measure_wells* (those the host measured now hold
    numbers from the host's handling). *measured_wells* are the wells the host reported finished: a well that was sent
    and failed stays listed, because its local output is still the old page-0 one. The fetched block otherwise stands:
    it describes the run that just ran. A fetched sidecar with no block gets an unset one (``handling: null``, every
    other key at its unset value) holding the carried wells, never the earlier run's handling.
    """
    carried = set(_wells_of((prior or {}).get("page0_wells"))) - set(_wells_of(measured_wells))
    if not carried:
        return False
    path = Path(info_path)
    try:
        info = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    if not isinstance(info, dict):
        return False
    fetched = info.get("z") if isinstance(info.get("z"), dict) else None
    base = dict(fetched) if fetched is not None else z_block_for_run({}, planes_total=None, z_step_um=None)
    base["page0_wells"] = sorted(set(_wells_of(base.get("page0_wells"))) | carried)
    info["z"] = base
    written = False
    with swallow(f"merging the earlier z block into {path}"):
        write_json_atomic(path, info)
        written = True
    return written
