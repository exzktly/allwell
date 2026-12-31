"""Pure planning for the Merge Plates feature.

The well-axis sibling of Concatenate. Concatenate joins **the same plate at
different times** (a well present in both datasets is stitched — more
timepoints for the same sample); this joins **different plates at the same
times** (two 24-well runs becoming one 96-well dataset). The semantics are
therefore the inverse of Concatenate's on the one point that matters most: a
well present in both datasets here is **two different biological samples**,
so it is **refused**, not merged — unless the user remaps dataset 2's wells
onto free positions first.

A well is carried by four values, and all four must move together — the same
lock-step discipline ARCHITECTURE §6b documents for Concatenate's timepoints,
with a wider surface because three of these are filenames rather than file
contents: the ``well`` field inside each zip member's filename (via
``datasets.core.member_names.rewrite_member_field``), the ``well`` column
in every CSV row, the three container names
(``in/<WELL>.zip``/``out/<WELL>_out.zip``/``out/<csv_prefix>_<WELL>.csv``),
and the ``well`` keys inside ``cell_overrides.json`` and
``pipeline_info.json::sample_definitions``.

When dataset 2's wells are already disjoint from dataset 1's (the identity
map, the common case), **nothing is rewritten at all** and the merge is a
pure copy — this is deliberately the fast, simple path.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from datasets.core.well_block import WellBlockError
from datasets.core.well_block import block_shift_well_map as _block_shift
from pathlib import Path

from util.acquisition_record import (
    AcquisitionRecordError, merge_plate_records, read_record, records_pixel_size_difference, z_record_differences,
)
from pipeline.field_quality_record import (
    FIELD_QUALITY_BLOCK, combine_blocks, dataset_name, held_part, relabel_block, shortfall_warning,
)
from pipeline.plate_sources import relabel_sources, set_plate_sources, sources_held
from pipeline.sidecar import without_per_run_blocks
from util.timepoint import parse_hours, sort_key as tp_sort_key
from util.well_token import canonical_well_label
from domain.image_identity import PipelineSchema, load_schema
from datasets.core.dataset_paths import (
    make_dataset_api,
    DatasetPaths,
    dataset_wells,
    describe_well_collisions,
    destination_clash,
    well_spelling_collisions,
    destination_is_complete_dataset,
    has_folder_mode_output,
    in_containers,
    out_csvs,
    out_zips,
)
from datasets.core.dataset_paths import (
    check_compatible, known_channel_tokens, merge_z_blocks, z_summary,
)
from util.aw_safe import swallow
from domain.nanowell_roster import mixed_rules_note
from domain.nanowell_sidecar import MIXED_WITH_ORDINARY_KEY, is_partly_ordinary
from datasets.core.nanowell_tables import (
    carried_nanowell_block, has_nanowell_tables, nanowell_block_conflict, refuse_unusable_tables, well_roster_rules,
)

IN_PROGRESS_MARKER = ".aw_merge_in_progress"


class MergePlatesError(Exception):
    """A plate merge can't proceed. The message is user-facing."""


# The five dataset entry points, bound to this tool's error class and its
# own in-progress marker. See ``core.dataset_paths.make_dataset_api``
# for why they are generated rather than written out: three tools carried
# the same five wrappers, differing only in these two choices.
_api = make_dataset_api(MergePlatesError, IN_PROGRESS_MARKER)
resolve_dataset = _api.resolve_dataset
read_info = _api.read_info
destination_has_marker = _api.destination_has_marker
destination_is_failed_run = _api.destination_is_failed_run
destination_has_unrecognized_content = _api.destination_has_unrecognized_content


def _refuse_well_collisions(paths: DatasetPaths, label: str) -> None:
    """Refuse *paths* when two files claim one well under different
    spellings.

    Every well this tool copies is found through ``in_containers`` /
    ``out_zips`` / ``out_csvs``, each of which maps a canonical well to one
    path — so an ``A1.zip`` sitting beside an ``A01.zip`` is simply not in
    the map the copy walks, and a whole well's images leave no trace in the
    destination or in the summary. The map cannot say that happened, so the
    folder is asked directly, once, before anything is written.
    """
    message = describe_well_collisions(well_spelling_collisions(paths))
    if message:
        raise MergePlatesError(f"{label} can't be merged. {message}")


def block_shift_well_map(wells, *, target_origin: str) -> dict[str, str]:
    """Translate *wells* as a rigid block so their minimum (row, col) corner
    lands at *target_origin* — the "place dataset 2 starting at E01" UI
    control (``datasets.core.well_block``). Covers the common
    quadrant-placement case; an arbitrary, non-rectangular remap still goes
    through ``well_map`` directly.

    Raises :class:`MergePlatesError` if the shifted block would run off the
    96-well plate (a column past 12 or a row past H).
    """
    try:
        return _block_shift(wells, target_origin=target_origin)
    except WellBlockError as exc:
        raise MergePlatesError(str(exc)) from exc


def _ordered_union(first, second) -> list:
    merged = list(first)
    for item in second:
        if item not in merged:
            merged.append(item)
    return merged


def _dedup_name(name: str, existing: set[str], suffix: str) -> str:
    """Disambiguate *name* against *existing* by suffixing with *suffix* (the
    dataset-2 folder name) rather than silently overwriting a same-named
    dataset-1 definition."""
    if name not in existing:
        return name
    candidate = f"{name} ({suffix})"
    n = 2
    while candidate in existing:
        candidate = f"{name} ({suffix} {n})"
        n += 1
    return candidate


def _remap_wells(wells, well_map: dict[str, str]) -> list:
    return [well_map.get(w, w) for w in (wells or [])]


def merge_sample_definitions(info1: dict, info2: dict, *, well_map: dict[str, str],
                             ds2_label: str) -> dict | None:
    """Merge two ``sample_definitions`` blocks into one, in the current schema.

    Dataset 2's well references are remapped through *well_map* and any of its
    names that collide with dataset 1's are disambiguated with the dataset-2
    folder name rather than overwriting the dataset-1 definition.

    Both inputs go through :func:`domain.selections_format.from_block`, which is the
    only thing in the codebase that knows how to read a saved block: it
    validates a current (v2) one and migrates a legacy (v1) one on the way in.
    Reading the raw ``rep_sets`` / ``groups`` keys directly — as this function
    used to — sees nothing at all in a block written by today's app, and since
    the result *replaces* dataset 1's whole block, a merge of two normally-saved
    plates wrote back an empty v1 shape: every selection, replicate set, plot
    group, well label, current selection and note from both datasets gone, and
    the merge reported as a clean success.

    The output is built with :func:`domain.selections_format.to_block`, so the merged
    plate carries the same shape the app writes for any other plate.
    """
    from domain.selections_format import from_block, to_block

    sd1 = info1.get("sample_definitions") or {}
    sd2 = info2.get("sample_definitions") or {}
    if not sd1 and not sd2:
        return None

    sels1, current_id, labels1, notes1, groups1 = from_block(sd1)
    sels2, _current2, labels2, notes2, groups2 = from_block(sd2)

    # Well labels: dataset 1 wins a collision, which can only happen where the
    # remap put a dataset-2 well on top of a dataset-1 one.
    well_labels = dict(labels1)
    for well, label in labels2.items():
        well_labels.setdefault(well_map.get(well, well), label)

    used_names = {s.get("name", "") for s in sels1}
    selections = [dict(s) for s in sels1]
    for sel in sels2:
        name = _dedup_name(sel.get("name", ""), used_names, ds2_label)
        used_names.add(name)
        merged = dict(sel)
        merged["name"] = name
        wells = _remap_wells(sel.get("wells"), well_map)
        if wells != list(sel.get("wells") or []):
            # The remap moved this condition to a different part of the plate,
            # and a selection's colour is baked from its lowest well's rank —
            # so the stored one now describes a position it no longer occupies.
            # Dropping it lets ``to_block`` re-bake from where the wells landed.
            # Left in place, dataset 1's "Control" at A01 and dataset 2's,
            # remapped to B01, both render #6AB2FB: two conditions the user
            # cannot tell apart in a bar chart.
            merged.pop("color", None)
        merged["wells"] = wells
        # ``replicates`` is deliberately not remapped: the field is reserved and
        # ``make_selection`` collapses it to ``None`` on every selection it
        # builds, so ``to_block`` below discards whatever were put here. A
        # remap would be code that runs and changes nothing.
        # The id is dropped rather than remapped: an id is only unique within one block,
        # and ``to_block``'s validation re-mints a duplicate anyway. Letting it
        # mint them here keeps dataset 1's ids stable, which is what
        # ``current_id`` below points at.
        merged.pop("id", None)
        selections.append(merged)

    # Plot groups are a separate model with its own name uniqueness, so they get
    # the same treatment rather than riding along inside a selection.
    used_group_names = {g.get("name", "") for g in groups1}
    plot_groups = [dict(g) for g in groups1]
    for group in groups2:
        name = _dedup_name(group.get("name", ""), used_group_names, ds2_label)
        used_group_names.add(name)
        merged = dict(group)
        merged["name"] = name
        merged["wells"] = _remap_wells(group.get("wells"), well_map)
        merged.pop("id", None)
        plot_groups.append(merged)

    # Both notes are kept, labelled, because a note is the one field here whose
    # value is prose a person wrote and nothing can reconstruct it.
    parts = [t for t in (notes1.strip(), notes2.strip()) if t]
    if len(parts) == 2:
        notes = f"{parts[0]}\n\n--- from {ds2_label} ---\n{parts[1]}"
    else:
        notes = parts[0] if parts else ""

    return to_block(selections, well_labels=well_labels, notes=notes,
                    current_id=current_id, plot_groups=plot_groups)


#: Analysis blocks that cannot be combined by rule — each is a decision or a
#: measurement made under one plate's imaging conditions — paired with the words
#: to describe it.
#:
#: Written by hand, and for most of its life unguarded: a block nobody
#: remembered to add here was silently kept from plate 1 and dropped from
#: plate 2, with no warning, because the merged sidecar starts as
#: ``dict(info1)``. ``pipeline.sidecar.PER_RUN_BLOCKS`` (the run report and the
#: completeness record) are not here because neither plate's is carried at all.
#: ``tests/test_sidecar_blocks_are_merge_rostered.py`` now holds this roster
#: against the ``*_BLOCK`` constants the pipeline declares, so a new block is
#: covered by having been named.
_UNMERGEABLE_BLOCKS: tuple[tuple[str, str], ...] = (
    ("cell_gating", "cell gating"),
    ("ratios", "ratio metrics"),
    ("qc_options", "QC parameters"),
    ("smfish_thresholds", "smFISH thresholds"),
)


def _dropped_blocks_warning(info1: dict, info2: dict, *, ds1_label: str,
                            ds2_label: str) -> str | None:
    """Name what dataset 2 loses, in the two ways it can lose it.

    A block dataset 1 also has is *replaced*: the merged plate carries dataset
    1's version, which is a defensible choice the user should know was made. A
    block only dataset 2 has is *gone*, because the merged sidecar starts as a
    copy of dataset 1 — and saying "the merged plate keeps dataset 1's" about a
    block dataset 1 never had would be the degraded-output-reported-as-clean
    shape this warning exists to prevent, stated in the warning itself.

    Blocks whose two values are equal are not mentioned at all. Nothing was
    lost, and a note that fires on every merge trains the user to skip it.
    """
    replaced: list[str] = []
    lost: list[str] = []
    for key, label in _UNMERGEABLE_BLOCKS:
        theirs = info2.get(key)
        if not theirs:
            continue
        ours = info1.get(key)
        if not ours:
            lost.append(label)
        elif ours != theirs:
            replaced.append(label)
    parts: list[str] = []
    if replaced:
        parts.append(
            f"{ds2_label}'s " + ", ".join(replaced)
            + f" differ from {ds1_label}'s; the merged plate keeps {ds1_label}'s"
        )
    if lost:
        parts.append(
            f"{ds2_label}'s " + ", ".join(lost)
            + f" are not carried over ({ds1_label} has none to merge them with)"
        )
    if not parts:
        return None
    return ". ".join(parts) + ". Sample definitions from both are merged."


@dataclass(frozen=True)
class PlateMergePlan:
    ds1: DatasetPaths
    ds2: DatasetPaths
    dest: DatasetPaths
    schema: PipelineSchema
    channels: tuple[str, ...]
    well_map: dict           # ds2 source well -> dest well (identity if unmapped)
    wells_ds1: tuple[str, ...]
    wells_ds2: tuple[str, ...]   # dest tokens
    merged_info: dict
    dest_is_restart: bool = False
    timepoint_warning: str | None = None
    #: Named when dataset 2 carries analysis blocks the merge keeps only
    #: dataset 1's copy of. Sample definitions are genuinely merged; the rest
    #: are decisions about the science that cannot be combined by rule, so the
    #: merge takes dataset 1's — and says which ones it dropped, because a
    #: merged plate carrying half the user's gating and reporting nothing is
    #: the shape this codebase refuses to produce.
    blocks_warning: str | None = None
    #: What differs in how the two plates' Z was imported (depth, kept against projected), in dataset terms; the
    #: merge goes ahead and the merged record states neither depth. ``None`` when the records agree or one is silent.
    z_warning: str | None = None
    scale_warning: str = ""                 # the two plates were imaged at different pixel sizes
    #: What the merged field-quality record says beyond a clean plate's (frames not corrected, a plate with no record).
    field_quality_warning: str | None = None


def _merge_z_block(merged_info: dict, info1: dict, info2: dict, well_map: dict) -> None:
    """Put the joined ``z`` block on *merged_info* (:func:`~datasets.core.dataset_paths.merge_z_blocks`).

    The merged sidecar is a copy of dataset 1's, so without this a join that :func:`check_compatible` allows
    (two plates that both hold page-0 wells under one handling) would list only dataset 1's wells, leaving the
    other plate's page-0 numbers unmarked, and would state dataset 1's range for wells of another depth.
    """
    block = merge_z_blocks(info1.get("z"), info2.get("z"), well_map=well_map)
    if block is not None:
        merged_info["z"] = block


def _merge_quality_block(merged_info: dict, first: tuple, second: tuple, well_map: dict) -> str | None:
    """Put both plates' field-quality records on *merged_info*, the second's under its wells' new labels, and the list
    of which plate each well came from (:mod:`pipeline.plate_sources`); the warning when the result says more than a
    clean plate's. Each of *first* and *second* is ``(root, sidecar, wells)``, and a record is cut to the wells its
    plate holds before anything else."""
    def new_label(well: str) -> str:
        return well_map.get(well) or well_map.get(canonical_well_label(well), well)

    parts, sources = [], []
    for (root, info, wells), other, label in ((first, second[0], lambda w: w), (second, first[0], new_label)):
        times = [str(t).strip() for t in info.get("available_timepoints", []) or [] if str(t).strip()]
        name = dataset_name(root, other, first[1], second[1])
        block = held_part(info.get(FIELD_QUALITY_BLOCK), {w: times for w in wells}, name)
        parts.append((name, relabel_block(block, well=label), {label(w): times for w in wells},
                      info.get("available_fovs") or ()))
        sources += relabel_sources(sources_held(info, wells, times), well=label)
    set_plate_sources(merged_info, sources)
    block = combine_blocks(parts)
    if block is not None:
        merged_info[FIELD_QUALITY_BLOCK] = block
    return shortfall_warning(block)


def source_z_line(root: Path | str) -> str:
    """One dataset's Z in a person's words for the page, before the run: ``11 Z-planes, 0.5 µm apart, measured on
    max projection`` (:func:`datasets.core.dataset_paths.z_summary`, which Concatenate's page uses too). Only a
    depth the acquisition record states is shown: Merge Plates does not read images for it. ``""`` for a dataset
    that states no depth, or that is not (yet) a readable dataset: the page calls this while a path is being
    picked, so it never raises.
    """
    root = Path(root)
    paths = DatasetPaths(root=root, in_dir=root / "in", out_dir=root / "out")
    info: dict = {}
    with swallow("read a dataset's sidecar for its Z line"):
        info = read_info(paths, label="dataset")
    return z_summary(paths, info, read_images=False)


def z_preview(root1: Path | str, root2: Path | str) -> tuple[str, str, str | None]:
    """What the page states about Z before a run: each source's line, and what the plan would say of their pixel sizes and Z."""
    warning = None
    with swallow("preview how two datasets' Z differ for Merge Plates"):
        record1, record2 = read_record(Path(root1)), read_record(Path(root2))
        warning = " ".join(filter(None, [records_pixel_size_difference(record1, record2),
                                         *z_record_differences(record1, record2)])) or None
    return source_z_line(root1), source_z_line(root2), warning


def _check_records_merge(ds1, ds2, well_map: dict) -> tuple[str, list[str]]:
    """Refuse the plan when the two acquisition records cannot be merged; otherwise how their pixel sizes and their Z differ.

    A timepoint both plates hold is refused at two pixel sizes, since the merged record states one for each timepoint. Plates
    that share no timepoint can be merged, and then the person is told."""
    record1, record2 = read_record(ds1.root), read_record(ds2.root)
    try:
        merge_plate_records(record1, record2, well_map)
    except AcquisitionRecordError as error:
        raise MergePlatesError(str(error)) from error
    return records_pixel_size_difference(record1, record2), z_record_differences(record1, record2)


def _calibration_conflict(info1: dict, info2: dict) -> str | None:
    """A timepoint both sidecars' ``acquisition`` blocks calibrate differently: the merged block can state one,
    and Review would draw the other plate's wells at the wrong scale. Checked here, not left to the acquisition
    records' merge, because two datasets may have sidecars and no records."""
    one, two = info1.get("acquisition") or {}, info2.get("acquisition") or {}
    for tp in sorted(set(one) & set(two)):
        if one[tp] != two[tp]:
            return (f"the two datasets' calibrations of timepoint {tp!r} differ ({one[tp]} against {two[tp]}), and "
                    "a merged plate states one per timepoint")
    return None


def _merge_nanowell_blocks(merged_info: dict, info1: dict, info2: dict, ds1, ds2) -> str | None:
    """Put the nanowell analysis's sidecar blocks on *merged_info*; a note when only one plate has the tables.

    ``nanowell`` (scheme, settings, conventions) is the same for both or absent from one, which
    :func:`~datasets.core.nanowell_tables.nanowell_block_conflict` has already established, so whichever
    dataset has it supplies it, without its ``reanchor`` record (one run's, keyed on that plate's wells). When only
    one plate is a nanowell run, or either is already a part-ordinary merge, the block is marked
    (:data:`domain.nanowell_sidecar.MIXED_WITH_ORDINARY_KEY`) so Review keeps the image-border switch's
    ordinary-plate default on rather than reading the whole merged plate as a nanowell run.
    ``acquisition`` (pixel and tile size per timepoint) is the union: a timepoint both hold has one calibration,
    which :func:`_calibration_conflict` has already checked.
    """
    block = info1.get("nanowell") or info2.get("nanowell")
    if block:
        merged_info["nanowell"] = carried_nanowell_block(block)
        if isinstance(merged_info["nanowell"], dict) and (
                not (info1.get("nanowell") and info2.get("nanowell"))
                or any(is_partly_ordinary(b)
                       for b in (info1.get("nanowell"), info2.get("nanowell")))):
            # Part of this plate is an ordinary run. The block alone would make
            # Review read the whole plate as a nanowell run and default the
            # image-border switch off, keeping the ordinary wells' partial cells
            # in every number; the marker keeps that default on
            # (``review.domain.qc_params.default_exclude_border_cells``).
            merged_info["nanowell"] = {**merged_info["nanowell"],
                                       MIXED_WITH_ORDINARY_KEY: True}
    if info1.get("acquisition") or info2.get("acquisition"):
        merged_info["acquisition"] = {**(info2.get("acquisition") or {}), **(info1.get("acquisition") or {})}
    one, two = has_nanowell_tables(ds1), has_nanowell_tables(ds2)
    if one and two:
        # Both plates' wells keep their own rows; wells whose rosters two versions decided differently are named,
        # not refused: each well's numbers are right under its own rule, and only the rim's count differs
        # (tracker X35a-R4).
        rules = {f"{ds1.root.name}/{w}": r for w, r in well_roster_rules(ds1.out_dir).items()}
        rules.update({f"{ds2.root.name}/{w}": r for w, r in well_roster_rules(ds2.out_dir).items()})
        return mixed_rules_note(rules)
    if one == two:
        return None
    holder, other = (ds1, ds2) if one else (ds2, ds1)
    return (f"Only {holder.root.name} has nanowell results; {other.root.name}'s wells will have none, and the "
            "Nanowells page names them as wells without a table.")


def build_plate_merge_plan(
    ds1_root: Path | str, ds2_root: Path | str, dest_root: Path | str,
    well_map: dict[str, str] | None = None,
) -> PlateMergePlan:
    """Validate two datasets, a destination, and an optional well remap, and
    produce a :class:`PlateMergePlan`. Raises :class:`MergePlatesError` on any
    incompatibility. Read-only — the destination is not created/cleared here.
    """
    ds1 = resolve_dataset(ds1_root, label="dataset 1")
    ds2 = resolve_dataset(ds2_root, label="dataset 2")
    dest_root = Path(dest_root)
    dest = DatasetPaths(root=dest_root, in_dir=dest_root / "in", out_dir=dest_root / "out")

    clash = destination_clash(dest.root, ds1.root, ds2.root)
    if clash:
        raise MergePlatesError(clash)
    if ds1.root == ds2.root:
        raise MergePlatesError(
            "Dataset 1 and Dataset 2 are the same folder — merging a plate "
            "with itself isn't supported."
        )
    if destination_is_complete_dataset(dest):
        raise MergePlatesError(
            f"The destination ({dest.root}) already holds a finished dataset — "
            "choose a new, empty folder."
        )
    if destination_has_unrecognized_content(dest):
        raise MergePlatesError(
            f"The destination ({dest.root}) already has files that weren't "
            "created by a previous merge attempt — choose an empty folder."
        )
    dest_is_restart = destination_is_failed_run(dest)

    info1 = read_info(ds1, label="dataset 1")
    info2 = read_info(ds2, label="dataset 2")
    check_compatible(info1, info2, error_cls=MergePlatesError)

    _refuse_well_collisions(ds1, "Dataset 1")
    _refuse_well_collisions(ds2, "Dataset 2")
    refuse_unusable_tables(ds1, "Dataset 1", MergePlatesError)
    refuse_unusable_tables(ds2, "Dataset 2", MergePlatesError)
    conflict = nanowell_block_conflict(info1, info2) or _calibration_conflict(info1, info2)
    if conflict:
        raise MergePlatesError(
            f"Merge Plates can't combine these: {conflict}, so one plate would hold numbers from two analyses. "
            "Analyse the combined raw input once instead.")

    if has_folder_mode_output(ds1) or has_folder_mode_output(ds2):
        which = "dataset 1" if has_folder_mode_output(ds1) else "dataset 2"
        raise MergePlatesError(
            f"{which} stores its QC images as per-well folders instead of "
            "<WELL>_out.zip archives — Merge plates only supports the "
            "zipped output layout."
        )

    wells1 = dataset_wells(ds1)
    wells2 = dataset_wells(ds2)
    if not wells1 and not wells2:
        raise MergePlatesError("Neither dataset has any wells to merge.")

    resolved_map = dict(well_map or {})
    invalid_targets = sorted(
        v for v in resolved_map.values() if canonical_well_label(v) is None
    )
    if invalid_targets:
        raise MergePlatesError(
            f"Well remap target(s) aren't valid 96-well positions: {invalid_targets}."
        )
    resolved_map = {canonical_well_label(k) or k: canonical_well_label(v) or v
                    for k, v in resolved_map.items()}

    mapped2 = [resolved_map.get(w, w) for w in wells2]
    # A dict comprehension over wells2 (well_map.get(w, w) collected into a
    # set) would silently collapse two distinct dataset-2 wells that map to
    # the same destination — the set has one element either way, so the
    # collision check below would never see it, and execute_plan would then
    # submit both source wells as separate ThreadPoolExecutor futures that
    # write the same destination path concurrently. Check the *list* for an
    # internal duplicate before deduping it into a set.
    dupes = sorted({w for w in mapped2 if mapped2.count(w) > 1})
    if dupes:
        raise MergePlatesError(
            "The well remap maps more than one dataset-2 well onto the same "
            f"destination position: {dupes}. Each dataset-2 well must land "
            "on its own free position."
        )
    dest_from_ds2 = set(mapped2)
    collisions = sorted(dest_from_ds2 & wells1)
    if collisions:
        raise MergePlatesError(
            "These wells exist in both datasets and would collide after "
            f"remapping — a well present in both is treated as two different "
            f"samples, not one to stitch: {collisions}. Remap dataset 2's "
            "wells onto free positions to resolve this."
        )

    tp1 = [str(t).strip() for t in info1.get("available_timepoints", []) or [] if str(t).strip()]
    tp2 = [str(t).strip() for t in info2.get("available_timepoints", []) or [] if str(t).strip()]
    for label, tps in (("dataset 1", tp1), ("dataset 2", tp2)):
        for tok in tps:
            hours = parse_hours(tok)
            if hours is None or not math.isfinite(hours):
                raise MergePlatesError(
                    f"{label}: timepoint {tok!r} can't be read as a time. Merge "
                    "plates needs every timepoint to be time-valued."
                )
    timepoint_warning = None
    if set(tp1) != set(tp2):
        timepoint_warning = (
            "The two datasets don't share the same timepoints — the merged "
            "plate will be ragged (some wells have timepoints others don't); "
            "plots will show gaps for the missing combinations."
        )

    merged_timepoints = sorted(_ordered_union(tp1, tp2), key=tp_sort_key)
    merged_fovs = _ordered_union(info1.get("available_fovs", []) or [], info2.get("available_fovs", []) or [])

    # Plate 1's run report and completeness record describe one run of plate 1's input, keyed on its labels before
    # the remap, and say nothing of plate 2's wells (``pipeline.sidecar.PER_RUN_BLOCKS``): neither is carried.
    merged_info = without_per_run_blocks(info1)
    merged_info["available_timepoints"] = merged_timepoints
    merged_info["available_fovs"] = merged_fovs
    for key in ("fluor_tokens", "smfish_tokens", "shape_features"):
        merged_info[key] = _ordered_union(info1.get(key, []) or [], info2.get(key, []) or [])
    sample_defs = merge_sample_definitions(
        info1, info2, well_map=resolved_map, ds2_label=ds2.root.name,
    )
    if sample_defs is not None:
        merged_info["sample_definitions"] = sample_defs

    # ``merged_info`` starts as a copy of dataset 1, so every other analysis
    # block dataset 2 holds is replaced by dataset 1's. Say which — but only
    # where the two datasets actually disagree. ``qc_options`` in particular is
    # written for every run as a full dict of eleven keys, so a note keyed on
    # the block merely being *present* fires on every merge of two real plates
    # and is noise rather than a warning.
    blocks_warning = _dropped_blocks_warning(
        info1, info2, ds1_label=ds1.root.name, ds2_label=ds2.root.name)
    nanowells = _merge_nanowell_blocks(merged_info, info1, info2, ds1, ds2)
    if nanowells:
        blocks_warning = f"{blocks_warning} {nanowells}" if blocks_warning else nanowells
    _merge_z_block(merged_info, info1, info2, resolved_map)
    quality_warning = _merge_quality_block(merged_info, (ds1.root, info1, wells1),
                                           (ds2.root, info2, wells2), resolved_map)
    # The acquisition records are merged at execute; anything that refuses them refuses the plan, so the preview
    # never shows as fine a merge that then fails (two plates' clocks for one timepoint, say; roll-up review X18).
    scale_warning, z_differences = _check_records_merge(ds1, ds2, resolved_map)

    return PlateMergePlan(
        ds1=ds1, ds2=ds2, dest=dest,
        schema=load_schema(info1),
        channels=known_channel_tokens(info1, info2),
        well_map=resolved_map,
        wells_ds1=tuple(sorted(wells1)),
        wells_ds2=tuple(sorted(dest_from_ds2)),
        merged_info=merged_info,
        dest_is_restart=dest_is_restart,
        timepoint_warning=timepoint_warning,
        blocks_warning=blocks_warning,
        z_warning=" ".join(z_differences) or None,
        scale_warning=scale_warning,
        field_quality_warning=quality_warning,
    )


__all__ = [
    "IN_PROGRESS_MARKER",
    "MergePlatesError",
    "PlateMergePlan",
    "block_shift_well_map",
    "build_plate_merge_plan",
    "destination_has_marker",
    "destination_has_unrecognized_content",
    "destination_is_failed_run",
    "in_containers",
    "merge_sample_definitions",
    "out_csvs",
    "out_zips",
    "read_info",
    "resolve_dataset",
    "source_z_line",
    "z_preview",
]
