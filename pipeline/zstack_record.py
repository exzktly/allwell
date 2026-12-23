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
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from util.aw_safe import swallow, swallowed
from util.json_write import write_json_atomic
from util.z_words import lower_first, ordinal, planes_range

#: The four options that say which pixels a measurement is made on. Each defaults to ``None``, which the settings
#: digest skips, so a run that sets none of them keeps every digest recorded before they existed.
Z_KEYS = ("z_handling", "z_plane_index", "z_range_index", "z_step_every")

#: The keys of the sidecar's ``z`` block, exactly: a run writes every one, so a reader never has to ask whether a
#: key is absent because it was unset or because the block predates it.
BLOCK_KEYS = ("handling", "planes_total", "plane_indices", "plane_index", "range_index", "step_every", "z_step_um",
              "pixel_size_um", "volume_method", "smfish_filter_z", "smfish_sigma", "blank_reduction", "fallbacks", "outputs",
              "page0_wells")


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


#: ``cell_gating``'s record of the values the auto-threshold pass wrote itself: ``{channel: {"value", "z_setting"}}``.
#: A value in ``thresh_frac_on`` that equals its record is the pass's, and is estimated again when a run measures on
#: another Z handling; one with no record, or one the user has edited since (so it no longer equals it), is the
#: user's and is never touched. Review's writer drops a channel's record when the user changes its value.
AUTO_THRESHOLD_KEY = "thresh_frac_on_auto"
#: ``cell_gating``'s stamp of the Z setting (see :func:`z_setting`) of the output the user's gates and thresholds were
#: last saved against, or that the pipeline found them against when a run changed the setting: Home says so when the
#: output has since been measured on another.
Z_SETTING_STAMP_KEY = "z_setting_at_save"
#: The same stamp, beside ``qc_params.focus_min`` in Review's ``persistence.json``: Review's loader drops the focus cut
#: when it no longer matches the output's ``z`` block. Only Review writes that document.
FOCUS_CUT_STAMP_KEY = "focus_min_z_setting"


def is_auto_value(value, record) -> bool:
    """Whether *value* is still the number the auto-threshold pass wrote (*record* is its ``AUTO_THRESHOLD_KEY`` entry)."""
    if not isinstance(record, dict) or isinstance(record.get("value"), bool):
        return False
    try:
        return float(value) == float(record["value"])
    except (TypeError, ValueError, KeyError):
        return False


#: The handling's name as a person reads it, for every ``--z_handling`` value: the Analyze card's options and folded
#: summary, the Image Table's Plane choices, the Home receipt's and Pipeline info's *Measured on* rows, the sentences of
#: the re-run warning (:func:`handling_changed`), and the dataset tools' sentences (lower-cased where one continues a
#: sentence). Every surface derives its label from this table, never from a literal of its own. ``None`` is a run that
#: read page 0 of each stack (:data:`PAGE0_WORDS`).
HANDLING_WORDS = {"max": "Max projection", "mean": "Mean projection", "best_focus": "Best-focus plane",
                  "plane": "One plane", "volume": "Whole volume (3-D)"}
PAGE0_WORDS = "Plane 1 (earlier version)"


def handling_words(handling) -> str:
    """*handling* (a ``--z_handling`` value, or ``None`` for a run that predates the choice) as a person reads it."""
    if not handling:
        return PAGE0_WORDS
    return HANDLING_WORDS.get(str(handling), str(handling).replace("_", " "))


def handling_phrase(handling) -> str:
    """:func:`handling_words` with its first letter lower-cased, to continue a sentence (``max projection``,
    ``best-focus plane``, ``whole volume (3-D)``). Only the first letter moves: ``(3-D)`` stays as written."""
    return lower_first(handling_words(handling))


def _int_or_none(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def z_setting(*, block: dict | None = None, opts: dict | None = None) -> dict:
    """What decides which pixels a measurement is made on, from a ``z`` block or from a run's options.

    ``{"handling", "plane_index", "range_index", "step_every"}``: the handling (``None`` for page 0), the plane (only
    under *One plane*), the range as ``[first, last]`` indices or ``None``, and the stride (1 for every plane). A change
    of any of the four moves the intensity scale, so the re-run warning compares all of them.
    """
    if block is not None:
        handling, plane, span, step = (block.get("handling"), block.get("plane_index"), block.get("range_index"),
                                       block.get("step_every"))
    else:
        o = opts or {}
        handling, plane, span, step = o.get("z_handling"), o.get("z_plane_index"), o.get("z_range_index"), \
            o.get("z_step_every")
        if isinstance(span, str):
            with swallow("reading the Z range of the run's options"):
                span = parse_range(span)
    handling = handling or None
    span = [int(span[0]), int(span[1])] if isinstance(span, (list, tuple)) and len(span) == 2 else None
    step = _int_or_none(step) or 1
    return {"handling": handling, "plane_index": _int_or_none(plane) if handling == "plane" else None,
            "range_index": span if handling else None, "step_every": step if handling else 1}


def setting_words(setting: dict) -> str:
    """*setting* (:func:`z_setting`) as a person reads it: ``Max projection``, ``plane 2``, ``Max projection of planes 3
    to 9``, ``Mean projection, every 2nd plane``."""
    handling = setting.get("handling")
    if handling == "plane" and setting.get("plane_index") is not None:
        return f"plane {setting['plane_index'] + 1}"
    words = handling_words(handling)
    span = setting.get("range_index")
    if span:
        words += f" of {planes_range(span[0] + 1, span[1] + 1)}"
    step = setting.get("step_every") or 1
    if step > 1:
        words += f", every {ordinal(step)} plane"
    return words


def measured_on_words(block: dict | None, execution: dict | None = None, *, import_state: dict | None = None,
                      all_page0: bool = False, narrowed: bool = True) -> str | None:
    """The one line that says what a run measured on, which Home's run summary and Pipeline info's ``Measured on`` row both show.

    The handling in the Analyze card's words, read from the sidecar's ``z`` *block* and failing that from the run's
    ``execution_options``: ``One plane (plane 6)`` for a plane run; otherwise (*narrowed*) the planes the range or the
    stride narrowed it to, ``Max projection · planes 3 to 9, every 2nd`` and ``Mean projection · every 2nd plane``.
    ``Plane 1 (earlier version)`` for a run that recorded no handling on a stack, or that read page 0 (*all_page0*: every
    well with results was kept at page 0, whatever the handling its sidecar says; or the block lists ``page0_wells``);
    ``max projection at import (11 planes)`` for stacks the converter collapsed (*import_state*, the dataset's ``z_import``
    and ``z_planes`` from its acquisition record); ``None`` when nothing says the dataset held stacks.
    """
    from pipeline.zstack import plane_number
    block = block if isinstance(block, dict) else {}
    execution = execution if isinstance(execution, dict) else {}
    if all_page0:
        return PAGE0_WORDS
    handling = block.get("handling") or execution.get("z_handling")
    total = _int_or_none(block.get("planes_total"))
    if not handling:
        if block.get("page0_wells"):
            return PAGE0_WORDS
        imported = import_state or {}
        if imported.get("z_import") == "max_projection":
            depth = imported.get("z_planes")
            return f"{handling_phrase('max')} at import" + (f" ({int(depth)} planes)" if depth else "")
        return PAGE0_WORDS if total is not None and total > 1 else None

    def numbers(indices) -> list[int] | None:
        try:
            return [plane_number(int(i)) for i in indices]
        except (TypeError, ValueError):
            return None

    words = handling_words(handling)
    plane = block.get("plane_index", execution.get("z_plane_index"))
    if handling == "plane" and plane is not None:
        one = numbers([plane])
        return f"{words} (plane {one[0]})" if one else words
    if not narrowed:
        return words
    span = block.get("range_index")
    if span is None and execution.get("z_range_index"):
        try:
            span = parse_range(execution["z_range_index"])
        except ValueError:      # not "A:B": the row names no range rather than guess one
            span = None
    ends = numbers(span) if span is not None else None
    tail = ""
    if ends and len(ends) == 2 and not (ends[0] == 1 and ends[1] == total):
        tail = f" \u00b7 {planes_range(ends[0], ends[1])}"
    step = block.get("step_every", execution.get("z_step_every"))
    if isinstance(step, int) and not isinstance(step, bool) and step > 1:
        tail += f", every {ordinal(step)}" if tail else f" \u00b7 every {ordinal(step)} plane"
    return words + tail


def setting_differs(stamp, block: dict | None) -> bool:
    """Whether a stamped Z setting is not the one the output's ``z`` block records now.

    False when the block states no stacks (``planes_total`` of 1 or none: every handling reads the same pixels) or the
    stamp is not a setting (a document written before it existed).
    """
    depth = _int_or_none((block or {}).get("planes_total"))
    if not isinstance(stamp, dict) or not depth or depth <= 1:
        return False
    return z_setting(block=stamp) != z_setting(block=block)


def read_prior_z_block(info_path) -> dict:
    """:func:`read_z_block`, and for a sidecar that exists but holds no ``z`` block (written before Z handling was
    recorded) ``{"handling": None, "no_z_block": True}``, which :func:`handling_changed` reads as page 0 when the input
    holds stacks. A missing or unreadable sidecar carries no marker: nothing is known about what was measured."""
    block = read_z_block(info_path)
    with swallow(f"reading the sidecar {info_path}"):
        info = json.loads(Path(info_path).read_text())
        if isinstance(info, dict):
            if block.get("handling") is None and len(block) == 1 and not isinstance(info.get("z"), dict):
                block["no_z_block"] = True
            if isinstance(info.get("z_previous"), dict):        # the setting before the last change, carried
                block["z_previous"] = info["z_previous"]
    return block


def handling_changed(prior_block: dict | None, current_opts: dict | None, *, input_depth: int | None = None) -> str | None:
    """The earlier output's Z setting in words, when a run with *current_opts* would measure on another; else ``None``.

    *prior_block* is the output folder's ``z`` block (:func:`read_prior_z_block`) and *current_opts* the run's options.
    The intensity scale moves with the handling, the plane under *One plane*, the range and the stride (maximum, mean
    and a single plane give different intensities for the same cell), so thresholds, gates and the focus cut set on the
    earlier output are on another scale. Nothing is said for an output that holds no stacks: its block states
    ``planes_total`` of 1, or none, and for a sidecar with no ``z`` block *input_depth* (the planes of the input the run
    reads) decides, the earlier output being taken to have read page 0.
    """
    block = prior_block if isinstance(prior_block, dict) else {}
    depth = _int_or_none(block.get("planes_total"))
    if depth is None and block.get("no_z_block"):
        depth = input_depth
    if not depth or depth <= 1:
        return None
    prior = z_setting(block=block)
    return None if prior == z_setting(opts=current_opts) else setting_words(prior)


def rescale_sentence(prior_words: str, *, auto_thresholds: bool = True, focus_cut: bool = True) -> str:
    """The pre-flight sentence that says the saved settings were made on another intensity scale (§8a Q45).

    A clause that does not apply is left out: the automatic thresholds are estimated again only when the run's
    auto-threshold is on, and the focus cut is reset only when one is set.
    """
    out = (f"This output was measured on {prior_words}. Thresholds you set and gates were set on those intensities; "
           "check them after this run.")
    if auto_thresholds and focus_cut:
        return out + " Automatic thresholds are estimated again and the focus cut is reset."
    if auto_thresholds:
        return out + " Automatic thresholds are estimated again."
    if focus_cut:
        return out + " The focus cut is reset."
    return out


def focus_cut_override_set(output_dir) -> bool:
    """Whether Review's ``persistence.json`` in *output_dir* holds a focus cut the user set (read only)."""
    found = False
    with swallow(f"reading the focus cut of {output_dir}"):
        doc = json.loads((Path(output_dir) / "persistence.json").read_text(encoding="utf-8"))
        section = doc.get("qc_params") if isinstance(doc, dict) else None
        found = isinstance(section, dict) and section.get("focus_min") is not None
    return found


def has_user_gating(cell_gating: dict | None) -> bool:
    """Whether a ``cell_gating`` block holds a value the user set: a gate, a count cut, a drawn gate, or an ON threshold
    that is not still the automatic pass's own."""
    cg = cell_gating if isinstance(cell_gating, dict) else {}
    if cg.get("fluor_gates") or cg.get("thresh_count_on") or cg.get("thresh_spots3d_on") or cg.get("scatter_gates"):
        return True
    records = cg.get(AUTO_THRESHOLD_KEY) if isinstance(cg.get(AUTO_THRESHOLD_KEY), dict) else {}
    return any(not is_auto_value(v, records.get(ch)) for ch, v in (cg.get("thresh_frac_on") or {}).items())


def read_z_block(info_path) -> dict:
    """The sidecar's ``z`` block, or ``{"handling": None}`` when it is absent or unreadable (a dataset written before
    Z handling existed)."""
    block = None
    with swallow(f"reading the z block of {info_path}"):
        info = json.loads(Path(info_path).read_text())
        block = info.get("z") if isinstance(info, dict) else None
    return dict(block) if isinstance(block, dict) else {"handling": None}


def _is_tiff_name(name: str) -> bool:
    return name.lower().endswith((".tif", ".tiff"))  # aw-image-exts-ok: only a TIFF can hold several planes; this counts planes


class FirstMember(NamedTuple):
    """What :func:`probe_first_member` found: the image that stands for a well archive or folder, and how many planes it
    holds.

    ``name`` is the image that decided the depth (the deepest of the channels' first images, the first by name among
    equals), and ``None`` when there is no image to count. ``depth`` is 1 for no image, for images that hold no stack
    (a PNG, a 2-D TIFF) and for ones that could not be read; ``unreadable`` is set when no image could be read, so a
    caller that must not let a failure pass for a flat image (Analyze's input probe) can tell the two apart. ``unread``
    counts the TIFFs among the probed images that could not be read, whether or not another image gave a depth: a
    channel that failed may have been the deep one, so a depth read beside a failure is a lower bound, and a caller
    that states the plate's depth states that too.
    """

    name: str | None
    depth: int
    unreadable: bool
    unread: int = 0

    @property
    def is_tiff(self) -> bool:
        """Whether the image is a TIFF, the only kind that can hold several planes."""
        return self.name is not None and _is_tiff_name(self.name)


def _first_image_of_each_channel(names) -> list[str]:
    """The first image by sorted name of each channel among the first well's *names* (the members a run reads), in that order.

    A name's channel and well are read from the filename schema inferred from a bounded sample of the names
    (:func:`util.schema_infer.infer_schema` over the stems :func:`util.schema_infer.sample_names` draws, a stride plus tile partners, so a folder of
    thousands of loose images costs what an archive's few do). The first well is the well of the first name by sorted
    name; only its names are grouped, so a folder of a whole plate is probed as its first well is. Names the schema cannot
    place, or no schema with a channel position, leave the one first image of them all, so a plate whose names say
    nothing about channels is probed as one."""
    from util.image_exts import is_run_input_member
    from util.schema import channel_slot
    from util.schema_infer import infer_schema, sample_names

    images = sorted(n for n in set(names) if is_run_input_member(n))
    if not images:
        return []
    schema = infer_schema(sample_names([Path(n).stem for n in images]))
    slot = channel_slot(schema.fields) if schema is not None else None
    if slot is None:
        return images[:1]
    well = schema.fields.index("well") if "well" in schema.fields else None
    rows = [(n, Path(n).stem.split(schema.separator)) for n in images]
    rows = [(n, parts) for n, parts in rows if len(parts) == len(schema.fields)]
    if well is not None and rows:
        rows = [(n, parts) for n, parts in rows if parts[well] == rows[0][1][well]]
    firsts: dict[str, str] = {}
    for n, parts in rows:
        firsts.setdefault(parts[slot], n)
    return sorted(firsts.values()) or images[:1]


def probe_first_member(source) -> FirstMember:
    """The planes a well archive or folder of loose images holds, reading headers only: one image per channel, the deepest.

    *source* is a well archive, or a folder of loose images (searched through its sub-folders; only its first well's
    images are probed). The probed images are the first by sorted name of each channel
    (:func:`_first_image_of_each_channel`), so a one-plane brightfield image
    that sorts before five-plane fluorescence stacks does not make the plate read as flat, and every probe of a plate's
    depth, run-side or Review-side, names the same member. A member that is not a TIFF holds no stack and is not opened.
    """
    import zipfile

    from pipeline.zstack import page_count
    from util.image_exts import is_run_input_member

    found: tuple[str | None, int] = (None, 1)
    failed = False
    unread = 0
    with swallow(f"counting the planes of the first image of each channel in {source}"):
        failed = True
        zf = None
        try:
            if Path(source).is_dir():
                paths: dict[str, Path] = {}
                for p in sorted(Path(source).rglob("*"), key=lambda q: (q.name, str(q))):
                    if p.is_file() and is_run_input_member(p.name):
                        paths.setdefault(p.name, p)
                names = list(paths)

                def pages(name: str) -> int:
                    return page_count(paths[name])
            else:
                zf = zipfile.ZipFile(source)
                names = zf.namelist()

                def pages(name: str) -> int:
                    with zf.open(name) as fh:
                        return page_count(fh)

            candidates = _first_image_of_each_channel(names)
            found = (candidates[0] if candidates else None, 1)
            readable = 0
            for name in candidates:
                if not _is_tiff_name(name):
                    readable += 1
                    continue
                try:
                    depth = pages(name)
                except Exception:
                    swallowed(f"counting the planes of {name} in {source}")
                    unread += 1
                    continue
                readable += 1
                if depth > found[1]:
                    found = (name, depth)
            failed = bool(candidates) and not readable
        finally:
            if zf is not None:
                zf.close()
    return FirstMember(found[0], found[1], failed, unread)


def first_member_depth(source) -> int:
    """How many planes the deepest of *source*'s channels holds (1 when it holds none, or cannot be read): the one answer to
    "how deep is this plate", whose failure value is 1. See :func:`probe_first_member` for which images are probed, and for
    the caller that must tell a failure from a flat image."""
    return probe_first_member(source).depth


def plate_depth(well_zips) -> int | None:
    """The plate's depth: the planes of the deepest channel of its first well (``None`` with no well). One probe, which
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


def read_input_record(input_dir) -> dict | None:
    """The acquisition record in *input_dir* (the run's ``in`` folder), or ``None`` (none, or an unreadable one, which is
    said in the log). The one reader of it: the readers below take what it returns."""
    from util.acquisition_record import RECORD_FILENAME, read_record_file

    record = None
    with swallow(f"reading the acquisition record of {input_dir}"):
        record = read_record_file(Path(input_dir) / RECORD_FILENAME)
    return record or None


def z_step_of(record) -> float | None:
    """The Z step in micrometres *record* states, or ``None`` (no record, or timepoints that disagree:
    ``util.acquisition_record.dataset_z`` answers ``None`` for those). A value that is not a number is ``None`` too."""
    from util.acquisition_record import dataset_z

    step = dataset_z(record)["z_step_um"] if record else None
    return float(step) if isinstance(step, (int, float)) and not isinstance(step, bool) else None


def kept_of(record) -> tuple[int, ...] | None:
    """The acquisition indices *record* says every member's pages hold, or ``None`` (every plane kept, no record, or
    timepoints that cut the stack differently: ``dataset_z`` answers ``None`` for those, and a member's own recorded
    indices then decide)."""
    from util.acquisition_record import dataset_z

    return dataset_z(record)["kept"] if record else None


def recorded_z_step(input_dir) -> float | None:
    """The Z step in micrometres the acquisition record in *input_dir* states (:func:`z_step_of` of its record)."""
    return z_step_of(read_input_record(input_dir))


def recorded_plane_kept(input_dir) -> tuple[int, ...] | None:
    """The acquisition indices the acquisition record in *input_dir* says every member's pages hold (:func:`kept_of` of
    its record)."""
    return kept_of(read_input_record(input_dir))


def plate_kept(well_zips, input_dir) -> tuple[int, ...] | None:
    """The acquisition index of each page of the plate's members, as the first member of the first well states it
    (the one :func:`probe_first_member` names, the deepest channel's first image; ``plane_indices`` in the TIFF), else the acquisition record's list (:func:`recorded_plane_kept`), else ``None``.

    The run reads each member by its own list first, so the block is worked out against what the members hold and not
    against a record that may be absent or may name a different cut."""
    if well_zips:
        own = first_member_kept(well_zips[0][1])
        if own is not None:
            return own
    return recorded_plane_kept(input_dir)


def first_member_kept(zip_path) -> tuple[int, ...] | None:
    """The plane indices the member of *zip_path* that decided the plate's depth records for itself
    (:func:`probe_first_member`: the deepest channel's first image), or ``None`` (none recorded, or unreadable)."""
    import zipfile

    from pipeline.zstack import read_plane_indices

    kept = None
    with swallow(f"reading the plane indices of the deepest channel's first image in {zip_path}"):
        name = probe_first_member(zip_path).name
        with zipfile.ZipFile(zip_path) as zf:
            if name is not None:
                with zf.open(name) as fh:
                    own = read_plane_indices(fh)
                kept = None if own is None else tuple(own)
    return kept


def acquired_clause(acquired: int | None) -> str:
    """`` of the 11 that were acquired`` (`` of those that were acquired`` when the record states no count): how Analyze's
    notes on a dataset a converter cut say what its planes are of."""
    return f" of the {acquired} that were acquired" if acquired else " of those that were acquired"


def planes_differ_note(acquired: int | None) -> str:
    """The sentence for a dataset whose timepoints keep different planes (*acquired*: the planes acquired, when the record
    states one): Analyze's card note, and the first half of the refusal :data:`PLANES_DIFFER`, in the same words."""
    return (f"The timepoints of this dataset keep different planes{acquired_clause(acquired)}, so a plane number, a narrowed "
            "range or a stride would mean a different plane in each.")


#: What to do on a dataset whose timepoints keep different planes, when a plane, a narrowed range or a stride is asked for.
PLANES_DIFFER_ACTION = "Measure on a projection or the best-focus plane, over every plane."

#: The pipeline's refusal, which has no count of acquired planes to say. Analyze's problem line says the same note with the
#: count (``planes_differ_note(state.z_acquired)``) followed by :data:`PLANES_DIFFER_ACTION`, as the card's note does.
PLANES_DIFFER = f"{planes_differ_note(None)} {PLANES_DIFFER_ACTION}"


def recorded_planes_differ(input_dir) -> bool:
    """Whether the acquisition record in *input_dir* says the timepoints keep different planes: some timepoint keeps only
    some planes and no single list describes the dataset."""
    from util.acquisition_record import RECORD_FILENAME, dataset_z, read_record_file

    differ = False
    with swallow(f"reading the kept planes from the acquisition record of {input_dir}"):
        record = read_record_file(Path(input_dir) / RECORD_FILENAME)
        differ = bool(record) and dataset_z(record)["kept_differs"]
    return differ


def run_z_spec(args, input_dir, refuse):
    """The run's ``ZSpec``: the flags as given, with the acquisition record's kept planes. A plane, a narrowed range or a
    stride on a dataset whose timepoints keep different planes is passed to *refuse* (``parser.error``) with
    :data:`PLANES_DIFFER`, before any well is run."""
    from pipeline.zstack import ZSpec

    spec = ZSpec.from_args(args)
    if (spec.plane_index is not None or spec.range_index is not None or spec.step_every > 1) \
            and recorded_planes_differ(input_dir):
        refuse(PLANES_DIFFER)
    return spec.with_kept(recorded_plane_kept(input_dir))


def _reads_reference_frames(opts: dict) -> bool:
    """Whether the run reads blank or plate-sample frames (an ``empty_well`` or ``basic`` flat-field, or an ``empty_well``
    background), which are the only frames a whole-volume run reduces to one 2-D field."""
    return opts.get("flatfield") in ("empty_well", "basic") or opts.get("background") == "empty_well"


def z_block_for_run(opts: dict, *, planes_total: int | None, z_step_um: float | None, fallbacks=(),
                    plane_kept: Sequence[int] | None = None) -> dict:
    """The ``z`` block a run writes: every key of :data:`BLOCK_KEYS`, ``page0_wells`` empty (the caller fills it).

    ``plane_indices`` are the acquisition indices (0-based, never renumbered after a stride, a range or a Subset cut) the
    handling considers, and ``plane_index`` and ``range_index`` are the flags' own acquisition indices; ``planes_total`` is
    the member's depth in pages. On a dataset a converter cut, a member holds fewer pages than planes were acquired, so
    *plane_kept* (the acquisition index each page holds, :func:`plate_kept`; ``None`` when every plane is kept) is what
    ``plane_indices`` is worked out against: a dataset keeping acquisition planes 3 to 9 and run on plane 5
    (``--z_plane_index 4``) records ``plane_index`` 4 and ``plane_indices`` ``[4]``, never the page 2 that holds it. Review
    finds the page through the member's own ``plane_indices`` or the acquisition record's ``z_plane_indices_kept``. With no
    handling ``plane_indices`` is ``[0]`` on an uncut stack and the first kept plane on a cut one (the page a run of that
    kind reads), and ``[]`` when the depth is unknown. ``volume_method``, ``smfish_filter_z``, ``smfish_sigma`` (the ``[z, y, x]`` σ of the 3-D filter, in planes and pixels), ``blank_reduction`` (``"mean"``: how an empty-well or BaSiC frame was reduced, written only by a volume run that reads such frames), ``pixel_size_um`` and ``outputs`` are ``None`` except in a whole-volume run, which
    states them (``outputs`` is ``"stacks"``). ``pipeline.zstack`` is imported here, so the module stays importable without numpy (the
    remote client imports it).
    """
    from pipeline.zstack import ZSpec

    handling = opts.get("z_handling")
    spec = ZSpec.from_args(_namespace(opts)).with_kept(plane_kept)
    indices: list[int] = [spec.held(int(planes_total))[0]] if handling is None and planes_total else []
    if handling is not None and planes_total:
        with swallow("listing the planes the Z handling considers"):     # a plane past the stack: the groups refused it
            indices = [int(i) for i in spec.planes(int(planes_total))]
    return {
        "handling": handling,
        "planes_total": None if planes_total is None else int(planes_total),
        "plane_indices": indices,
        "plane_index": opts.get("z_plane_index"),
        "range_index": list(spec.range_index) if spec.range_index else None,
        "step_every": int(opts.get("z_step_every") or 1),
        "z_step_um": None if z_step_um is None else float(z_step_um),
        "pixel_size_um": opts.get("pixel_size_um"),
        "volume_method": opts.get("z_volume_method"),
        "smfish_filter_z": opts.get("smfish_filter_z"),
        "smfish_sigma": opts.get("smfish_sigma"),
        "blank_reduction": "mean" if handling == "volume" and _reads_reference_frames(opts) else None,
        "fallbacks": [dict(f) for f in fallbacks],
        "outputs": opts.get("outputs"),
        "page0_wells": [],
    }


def _namespace(opts: dict):
    """*opts* as an attribute namespace, for the readers that take parsed arguments."""
    from types import SimpleNamespace

    return SimpleNamespace(**opts)


def recorded_depth(info: dict) -> int | None:
    """The largest ``z_planes`` any field record of the sidecar's ``field_quality`` block holds, or ``None``.

    Each field record states the depth of the member it measured (``GroupLoader.planes_record``), so this is the
    plate's deepest stack; a plate whose probed channels are 2-D and whose other fields are stacks reads its true depth
    here and not from the probe of the first well's channels. A run with no handling states no ``z_planes`` (it measured page 0), so the
    run report's ``page0_pages`` of each well it found stacks in is read as well.
    """
    depths = [f.get("z_planes") for rec in ((info.get("field_quality") or {}).get("wells") or {}).values()
              for f in ((rec or {}).get("fields") or []) if isinstance(f, dict)]
    depths += [rec.get("page0_pages") for rec in ((info.get("run_report") or {}).get("wells") or {}).values()
               if isinstance(rec, dict)]
    depths = [d for d in depths if isinstance(d, int) and not isinstance(d, bool) and d > 0]
    return max(depths) if depths else None


def previous_setting_and_stamp(cell_gating: dict | None, prior_block: dict | None, opts: dict | None,
                               planes_total: int | None) -> tuple[dict | None, dict | None]:
    """What a run on *opts* records of an earlier setting: ``(previous, stamp)``.

    *previous* is the sidecar's ``z_previous``: the earlier setting (*prior_block*, :func:`read_prior_z_block`) when it
    differs from *opts* (:func:`handling_changed`), else the ``z_previous`` the earlier output already carried, else
    ``None``. *stamp* is that earlier setting again, only when the setting changed and *cell_gating* holds values the
    user set (:func:`has_user_gating`) with no stamp yet: the setting they were set on, to be written beside them. The
    one rule of :func:`merge_z_block` (a run on this computer) and :func:`merge_fetched_cell_gating` (a fetch).
    """
    previous = stamp = None
    if handling_changed(prior_block, opts, input_depth=planes_total):
        previous = z_setting(block=prior_block)
        if has_user_gating(cell_gating) and Z_SETTING_STAMP_KEY not in cell_gating:
            stamp = previous
    elif isinstance((prior_block or {}).get("z_previous"), dict):
        previous = prior_block["z_previous"]
    return previous, stamp


def estimated_on(record: dict) -> dict:
    """The Z setting an automatic value's record says it was estimated on (a record written with only a ``z_handling``
    names only the handling)."""
    return z_setting(block=record["z_setting"]) if isinstance(record.get("z_setting"), dict) \
        else z_setting(opts={"z_handling": record.get("z_handling")})


def merge_threshold_estimates(cell_gating: dict, estimates: dict[str, tuple[float, dict]]
                              ) -> tuple[dict, dict[str, float], list[tuple[str, dict]], bool]:
    """Merge automatic estimates into a ``cell_gating`` block, never replacing a value the user set.

    *estimates* maps a channel to ``(value, setting)``: the number estimated and the Z setting (:func:`z_setting`) it was
    estimated on. Each one written is recorded in ``thresh_frac_on_auto``. A value the pass wrote earlier (still equal to
    its record) on another setting is replaced, because it was measured on other intensities; under the same setting
    it is kept, so it does not drift from run to run. A value with no record, or one that no longer equals it, is the
    user's. Returns ``(new block, values changed, [(channel, earlier setting)] replaced, whether any record was
    written)``; *cell_gating* itself is not modified. The one rule of the pipeline's own pass
    (``pipeline.auto_threshold_pass``) and of a fetch that brings a host's estimates home
    (:func:`merge_fetched_cell_gating`).
    """
    merged = dict(cell_gating)
    tfo = dict(merged.get("thresh_frac_on") or {})
    auto = {ch: dict(rec) for ch, rec in (merged.get(AUTO_THRESHOLD_KEY) or {}).items() if isinstance(rec, dict)}
    written: dict[str, float] = {}
    replaced: list[tuple[str, dict]] = []
    recorded = False
    for ch, (thr, now) in estimates.items():
        if ch in tfo:
            record = auto.get(ch)
            if not is_auto_value(tfo[ch], record) or estimated_on(record) == now:
                continue                # the user's value, or the pass's own on the same setting
            replaced.append((ch, estimated_on(record)))
        unchanged = ch in tfo and float(tfo[ch]) == float(thr)
        tfo[ch] = float(thr)
        auto[ch] = {"value": float(thr), "z_setting": now}
        recorded = True
        if not unchanged:
            written[ch] = float(thr)
    if recorded:
        merged[AUTO_THRESHOLD_KEY] = auto
        merged["thresh_frac_on"] = tfo
    return merged, written, replaced, recorded


#: What the ``z`` block's ``outputs`` says of a whole-volume run: its masks and corrected images are stacks of the measured
#: planes and its overlay is a projection (``pipeline.output_images``). Every other run records ``None``.
OUTPUTS_STACKS = "stacks"

#: The sentence for the end-of-run Auto-threshold pass's skip of a whole-volume run, and for the Cell Gating button's refusal of a
#: whole-volume dataset: the two say the same thing, so they are one string.
AUTO_THRESHOLD_SKIPPED_FOR_VOLUME = "Auto-threshold skipped: a whole-volume run's images are stacks, which the estimate does not read."


def outputs_are_stacks(output_dir) -> bool:
    """Whether the run that wrote *output_dir* was a whole-volume run, as its ``z`` block says (``outputs == "stacks"``).

    The sidecar is the first that exists of *output_dir*'s own and its parent's (a later run's own sidecar wins over an
    earlier run's at the dataset root)."""
    from pipeline.auto_threshold_pass import _sidecar_path       # the tree's rule: the folder's own sidecar, else its parent's

    path = _sidecar_path(Path(output_dir))
    return path is not None and read_z_block(path).get("outputs") == OUTPUTS_STACKS


def merge_z_block(info_path, opts: dict, *, prior_page0=(), measured=(), kept: dict | None = None,
                  planes_total: int | None = None, z_step_um: float | None = None, fallbacks=(),
                  prior_block: dict | None = None, plane_kept: Sequence[int] | None = None) -> None:
    """Write this run's ``z`` block into the sidecar (:func:`z_block_for_run`), and keep ``page0_wells`` right.

    ``planes_total`` is the deepest ``z_planes`` among the sidecar's field records (:func:`recorded_depth`; the
    sidecar's field-quality block must already be written), and the *planes_total* argument — the probe of the first
    well's deepest channel — only when no field record states one.

    *kept* maps each well the skip kept as a page-0 well to its archive; only a well whose probed images (the deepest channel's, :func:`probe_first_member`) hold more
    than one plane is listed (on a single-page input every handling reads the same pixels, so nothing was ignored).
    ``page0_wells`` is the union of the wells the sidecar already lists (``pipeline.run_report`` lists the wells whose
    own record says they read page 0), the *prior_page0* wells this run did not *measure* (a well it was given and
    left standing, as well as one it was not given, still holds its earlier output), and the kept ones. *prior_page0* is read before the sidecar
    is rewritten at the start of the run, which drops the block. Nothing is written for a run with no handling, no
    page-0 well to carry and no stack on its input (*planes_total* of 1 or unknown), so a 2-D run's sidecar is
    unchanged; a run with no handling on a stack input writes the depth and ``handling: null``, which says what it did.

    *prior_block* is the earlier ``z`` block (:func:`read_prior_z_block`, read before the rewrite). When this run's Z
    setting differs from it, the earlier setting is recorded beside the block as the sidecar's ``z_previous`` (and
    carried by a later run on the same setting), which is how Review knows a focus cut it saved before stamps existed was
    set on another setting; and when the sidecar's ``cell_gating`` holds values the user set but no stamp, it is
    stamped there too (:data:`Z_SETTING_STAMP_KEY`), so Home can say they were set on another one.

    *plane_kept* is the acquisition record's list of the planes the dataset's pages hold (:func:`recorded_plane_kept`); see
    :func:`z_block_for_run`.
    """
    path = Path(info_path)
    handling = opts.get("z_handling")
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
    cg = info.get("cell_gating")
    previous, stamp = previous_setting_and_stamp(cg, prior_block, opts, planes_total)
    if previous is None and handling is None and not listed and "page0_wells" not in z and (planes_total or 1) <= 1:
        return
    if stamp is not None:
        cg[Z_SETTING_STAMP_KEY] = stamp
    if previous is not None:
        info["z_previous"] = previous
    info["z"] = {**z_block_for_run(opts, planes_total=planes_total, z_step_um=z_step_um, fallbacks=fallbacks,
                                    plane_kept=plane_kept),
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


def merge_fetched_cell_gating(info_path, prior_cell_gating: dict | None, prior_block: dict | None) -> bool:
    """Bring the local ``cell_gating`` and the earlier Z setting through a fetch, as a run on this computer would. True
    when it wrote.

    The host ran in an output folder that started empty, so its auto-threshold pass wrote a ``cell_gating`` holding only
    its own estimates, and its ``z`` block is the setting it measured on. A run on this computer keeps the user's
    values and replaces only automatic ones measured on another setting; here the local block (*prior_cell_gating*,
    read before the fetch) is the base and the host's estimates (each automatic value of the fetched block, with the
    setting its record names) go in by :func:`merge_threshold_estimates`. Only the host's threshold estimates are taken: a key it
    carries that the local block lacks is not copied, because in this block an absent key means the default and the host
    must not fill one the user cleared. When the fetched ``z`` block's setting differs from *prior_block* (:func:`read_prior_z_block`),
    the earlier setting is stamped beside the user's values and written as ``z_previous``, or carried forward when it
    did not (:func:`previous_setting_and_stamp`), so Review resets a focus cut set on the earlier setting. A fetched
    sidecar with no ``cell_gating`` gets the local one back; with no local one the host's stands.
    """
    path = Path(info_path)
    try:
        info = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    if not isinstance(info, dict):
        return False
    fetched = info.get("cell_gating") if isinstance(info.get("cell_gating"), dict) else None
    local = prior_cell_gating if isinstance(prior_cell_gating, dict) else None
    cg = fetched
    if local is not None:
        cg = json.loads(json.dumps(local))
        estimates = {}
        records = (fetched or {}).get(AUTO_THRESHOLD_KEY)
        records = records if isinstance(records, dict) else {}
        for ch, value in ((fetched or {}).get("thresh_frac_on") or {}).items():
            if is_auto_value(value, records.get(ch)):
                estimates[ch] = (float(value), estimated_on(records[ch]))
        cg = merge_threshold_estimates(cg, estimates)[0]
    z = info.get("z") if isinstance(info.get("z"), dict) else {}
    opts = {"z_handling": z.get("handling"), "z_plane_index": z.get("plane_index"),
            "z_range_index": z.get("range_index"), "z_step_every": z.get("step_every")}
    previous, stamp = previous_setting_and_stamp(cg, prior_block, opts, recorded_depth(info) or z.get("planes_total"))
    if stamp is not None:
        cg[Z_SETTING_STAMP_KEY] = stamp
    if cg is not None:
        info["cell_gating"] = cg
    if previous is not None:
        info["z_previous"] = previous
    if cg is fetched and previous is None and stamp is None:
        return False
    written = False
    with swallow(f"merging the local cell_gating into {path}"):
        write_json_atomic(path, info)
        written = True
    return written
