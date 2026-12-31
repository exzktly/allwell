"""Pure planning for the Concatenate Datasets feature.

Qt-free (it reads two ``pipeline_info.json`` files and globs the two dataset
folders to enumerate wells; the only writes are the destructive-restart marker
and, when clearing a failed prior attempt, folder removal — see
:mod:`~datasets.concatenate.apply`). The whole timepoint-remap decision lives
here so it can be unit-tested on tiny ``tmp_path`` fixtures without building
the app.

The one product rule this module encodes: to make dataset 2 *continue after*
dataset 1, dataset 2's first timepoint is relabelled to
``ds1_last + ds1_interval`` and every other dataset-2 timepoint keeps its
relative spacing (a single additive hour offset). ``ds1_interval`` is the median
gap between dataset 1's sorted, unique timepoints — robust to one irregular gap,
and undefined (an error) when dataset 1 has a single timepoint.

Every measurement row carries **three** timepoint-derived values, not one:
the ``timepoint`` label string, a numeric ``timepoint_hours`` column, and a
``filename`` column naming the source image. All three are rewritten for
dataset-2 rows — a merge that touches only the label string leaves the numeric
column (the one 19 viewer modules actually plot from) pointing at the
*original*, unshifted hours, which is how the first version of this feature
shipped broken. Timepoints reach us as hour-valued labels (``"0"``, ``"24h"``,
``"2d"``, or the compound ``"02d04h30m"`` form) and are read through
:func:`util.timepoint.parse_hours`; a label that can't be read as a time is
refused rather than guessed at. New dataset-2 labels are rendered in dataset
1's own detected format (see :class:`TimepointFormat`) so a merge never mixes
two label conventions in the same file, and dataset 1 stays byte-identical.
"""

from __future__ import annotations

import math
import re
import statistics
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from util.aw_safe import swallow
from pipeline.field_quality_record import (
    FIELD_QUALITY_BLOCK, combine_blocks, dataset_name, held_part, relabel_block, shortfall_warning,
)
from pipeline.plate_sources import join_over_time, plate_sources, relabel_sources, set_plate_sources, sources_held
from pipeline.sidecar import without_per_run_blocks
from util.acquisition_record import AcquisitionRecordError, pixel_size_difference, read_record, scales_differ, z_record_differences
from util.csv_gz import open_csv_text
from util.timepoint import parse_hours, sort_key
from domain.image_identity import PipelineSchema, load_schema
from datasets.core.dataset_paths import (
    make_dataset_api,
    DatasetPaths,
    dataset_wells,
    describe_well_collisions,
    destination_clash,
    destination_is_complete_dataset,
    has_folder_mode_output,
    in_containers,  # noqa: F401 — re-exported for datasets.concatenate.apply
    out_csvs,
    out_zips,  # noqa: F401 — re-exported for datasets.concatenate.apply
    well_spelling_collisions,
    check_compatible as _check_compatible,
    known_channel_tokens as _known_channel_tokens,
    dataset_depth,
    merge_z_blocks,
    z_summary,
)
from datasets.core.member_names import rewrite_member_field
from datasets.core.nanowell_tables import (
    carried_nanowell_block, has_nanowell_tables, refuse_unjoinable_nanowell_tables, refuse_unusable_tables,
)
from datasets.concatenate.nanowell_link import NanowellLink, plan_link
from datasets.core.raw_dataset import (
    check_raw_compatible, is_raw_dataset, raw_info, raw_paths, unusable_reason,
)

# Written at the start of a concatenation and removed only after the merged
# sidecar is written — the sole authority for "a previous attempt into this
# folder started and never finished." Content under in/out with no marker and
# no pipeline_info.json is NOT a failed-run signature (it could be a zipped
# but unanalyzed plate) and must never be auto-cleared.
IN_PROGRESS_MARKER = ".aw_concat_in_progress"

# Structural sidecar fields that must be identical for two datasets to be
# concatenatable: they describe *what* each measurement is and how filenames are
# laid out. Channel token lists (fluor_tokens/…) are allowed to differ and get
# unioned — the CSV column set already tolerates that — but if these disagree the
# two datasets aren't the same experiment and stitching them is meaningless.
# Sidecar list fields that are unioned (order-preserving) when merging.
_UNION_LIST_KEYS = ("fluor_tokens", "smfish_tokens", "shape_features")


class ConcatError(Exception):
    """A concatenation cannot proceed. The message is user-facing (shown in the
    status window), so it must read as a plain-English explanation."""


# The five dataset entry points, bound to this tool's error class and its
# own in-progress marker. See ``core.dataset_paths.make_dataset_api``
# for why they are generated rather than written out: three tools carried
# the same five wrappers, differing only in these two choices.
_api = make_dataset_api(ConcatError, IN_PROGRESS_MARKER)
resolve_dataset = _api.resolve_dataset
read_info = _api.read_info
destination_has_marker = _api.destination_has_marker
destination_is_failed_run = _api.destination_is_failed_run
destination_has_unrecognized_content = _api.destination_has_unrecognized_content

@dataclass(frozen=True)
class TimepointFormat:
    """The label convention dataset 1's timepoints are written in.

    ``kind`` is one of ``"compound"`` (``DDdHHhMMm``), ``"hours"`` (``Xh``),
    ``"days"`` (``Xd``), ``"minutes"`` (``Xmin``/``Xm``), ``"bare"`` (a plain
    number), or ``"fallback"`` (nothing recognisable was found — new labels
    render as plain ``Xh`` and the merge reports why).
    """

    kind: str
    day_width: int = 2
    hour_width: int = 2
    min_width: int = 2


_COMPOUND_RE = re.compile(r"^(\d+)d(\d+)h(\d+)m$")
_HOURS_RE = re.compile(r"^\d+(?:\.\d+)?h$")
_DAYS_RE = re.compile(r"^\d+d$")
_MINUTES_RE = re.compile(r"^\d+(?:\.\d+)?(?:min|m)$")
_BARE_RE = re.compile(r"^\d+(?:\.\d+)?$")

# Tried most-specific first; also the tie-break order when two kinds are
# equally common among dataset 1's labels.
_FORMAT_ORDER = ("compound", "hours", "days", "minutes", "bare")


def detect_timepoint_format(labels: list[str]) -> tuple[TimepointFormat, str | None]:
    """Infer the label convention dataset 1 uses, from its own labels.

    Returns ``(format, warning)`` — *warning* is set (naming what happened)
    only when no label matched a known convention, in which case *format*
    falls back to plain ``Xh``.
    """
    counts: dict[str, int] = {}
    widths: dict[str, tuple[int, int, int]] = {}
    for raw in labels:
        s = str(raw).strip()
        if not s:
            continue
        m = _COMPOUND_RE.match(s)
        if m:
            counts["compound"] = counts.get("compound", 0) + 1
            dw, hw, mw = len(m.group(1)), len(m.group(2)), len(m.group(3))
            pdw, phw, pmw = widths.get("compound", (dw, hw, mw))
            widths["compound"] = (max(pdw, dw), max(phw, hw), max(pmw, mw))
        elif _HOURS_RE.match(s):
            counts["hours"] = counts.get("hours", 0) + 1
        elif _DAYS_RE.match(s):
            counts["days"] = counts.get("days", 0) + 1
        elif _MINUTES_RE.match(s):
            counts["minutes"] = counts.get("minutes", 0) + 1
        elif _BARE_RE.match(s):
            counts["bare"] = counts.get("bare", 0) + 1

    if not counts:
        return TimepointFormat(kind="fallback"), (
            "Dataset 1's timepoint labels don't match a recognised format "
            "(compound DDdHHhMMm, Xh, Xd, Xmin, or a bare number) — new "
            "dataset-2 labels will use plain 'Xh' instead of matching "
            "dataset 1's convention."
        )

    best = max(_FORMAT_ORDER, key=lambda k: (counts.get(k, 0), -_FORMAT_ORDER.index(k)))
    if best == "compound":
        dw, hw, mw = widths["compound"]
        return TimepointFormat(kind="compound", day_width=dw, hour_width=hw, min_width=mw), None
    return TimepointFormat(kind=best), None


def render_timepoint(hours: float, fmt: TimepointFormat) -> str:
    """Render *hours* as a label in *fmt*'s convention.

    Always round-trips back through :func:`util.timepoint.parse_hours`. A
    convention that can't cleanly represent the value (e.g. a fractional day
    under the whole-days-only ``"days"`` format) falls back to plain ``Xh``
    for that value alone.
    """
    if fmt.kind == "compound":
        total_min = round(hours * 60)
        days, rem = divmod(total_min, 1440)
        hh, mm = divmod(rem, 60)
        return f"{days:0{fmt.day_width}d}d{hh:0{fmt.hour_width}d}h{mm:0{fmt.min_width}d}m"
    if fmt.kind == "days":
        days = hours / 24.0
        if days == int(days):
            return f"{int(days)}d"
        return f"{hours:g}h"
    if fmt.kind == "minutes":
        return f"{hours * 60:g}m"
    if fmt.kind == "bare":
        return f"{hours:g}"
    return f"{hours:g}h"


def remap_timepoint_label(old_label: str, offset_hours: float, fmt: TimepointFormat) -> str:
    """Shift *old_label* by *offset_hours* and render it in *fmt*.

    Raises :class:`ConcatError` if *old_label* isn't a finite, time-valued
    token — the rest of the app keys off the parsed hours, so a token that
    can't be read must stop the merge rather than pass through unchanged.
    """
    hours = parse_hours(old_label)
    if hours is None or not math.isfinite(hours):
        raise ConcatError(
            f"timepoint {old_label!r} can't be read as a time. Concatenation "
            "needs every timepoint to be time-valued (e.g. '0', '24h', '2d')."
        )
    return render_timepoint(hours + offset_hours, fmt)


# ── compatibility + timepoint remap ──────────────────────────────────────────
def check_compatible(info1: dict, info2: dict) -> None:
    """Raise :class:`ConcatError` if the two sidecars aren't concatenatable.

    The comparison itself is :func:`datasets.core.dataset_paths.check_compatible`,
    which Merge Plates needs too; this wrapper only names the error class, the
    same shape as :func:`resolve_dataset` above.
    """
    _check_compatible(info1, info2, error_cls=ConcatError)


def _timepoint_hours(info: dict, *, label: str) -> list[tuple[str, float]]:
    """Return ``(label, hours)`` for each timepoint, sorted, or raise."""
    pairs: list[tuple[str, float]] = []
    for raw in info.get("available_timepoints", []) or []:
        token = str(raw).strip()
        if not token:
            continue
        hours = parse_hours(token)
        if hours is None or not math.isfinite(hours):
            raise ConcatError(
                f"{label}: timepoint {token!r} can't be read as a time. "
                "Concatenation needs every timepoint to be time-valued "
                "(e.g. '0', '24h', '2d')."
            )
        pairs.append((token, hours))
    if not pairs:
        raise ConcatError(f"{label}: no timepoints listed in pipeline_info.json.")
    pairs.sort(key=lambda pair: pair[1])
    return pairs


def _interval_hours(sorted_hours: list[float]) -> float:
    """Median gap between consecutive unique timepoints (the cadence)."""
    uniq = sorted(set(sorted_hours))
    if len(uniq) < 2:
        raise ConcatError(
            "Dataset 1 has only one timepoint, so its imaging interval is "
            "unknown — there's no cadence to continue. Enter the time between "
            "dataset 1's timepoint and dataset 2's first one."
        )
    diffs = [later - earlier for earlier, later in zip(uniq, uniq[1:])]
    return statistics.median(diffs)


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
        raise ConcatError(f"{label} can't be concatenated. {message}")


def _refuse_mixed_spelling(ds1: DatasetPaths, ds2: DatasetPaths) -> None:
    """Refuse two datasets that name one well differently (``A01.zip`` and ``A1.zip``).

    The merged container is named for the canonical well, but every member keeps
    the well token it was written with, so the merged archive would hold two
    spellings of one well in its file names and nothing downstream could be sure
    they were one well.
    """
    first, second = in_containers(ds1), in_containers(ds2)
    clashes = [f"{well}: dataset 1 {first[well].name!r}, dataset 2 {second[well].name!r}"
               for well in sorted(set(first) & set(second))
               if first[well].stem != second[well].stem]
    if clashes:
        raise ConcatError(
            "The two datasets spell the same well differently, so the merged file names would "
            "carry two spellings of it (" + "; ".join(clashes[:3])
            + ("; …" if len(clashes) > 3 else "")
            + "). Rename one dataset's files to match the other's before merging.")


def compute_offset(info1: dict, info2: dict, *,
                   gap_hours: float | None = None) -> tuple[float, float, float | None]:
    """The additive hour offset that makes dataset 2 continue after dataset 1.

    Dataset 2's first timepoint lands *gap_hours* after dataset 1's last. With
    no gap given, the gap is dataset 1's median interval, the rule this tool
    always had, and a dataset 1 with one timepoint is refused because it has
    no interval to continue. Returns ``(offset_hours, ds1_last_hours,
    ds1_interval_hours)``; the interval is ``None`` when dataset 1 has no
    cadence and the caller supplied the gap instead.
    """
    tp1 = _timepoint_hours(info1, label="dataset 1")
    tp2 = _timepoint_hours(info2, label="dataset 2")

    ds1_last = tp1[-1][1]
    if gap_hours is None:
        interval = _interval_hours([hours for _, hours in tp1])
        gap_hours = interval
    else:
        if not math.isfinite(gap_hours) or gap_hours <= 0:
            raise ConcatError("The time gap must be a positive number of hours.")
        uniq = sorted({hours for _, hours in tp1})
        interval = (statistics.median([b - a for a, b in zip(uniq, uniq[1:])])
                    if len(uniq) > 1 else None)
    return ds1_last + gap_hours - tp2[0][1], ds1_last, interval


# ── the time gap between the two datasets ────────────────────────────────────
#: How far an entered gap may sit from the recorded one before the page says
#: so: two per cent of the gap, but never less than a minute. A stage that
#: takes a minute per round makes a nominal schedule and a stopwatch reading
#: differ by about that much, and that is not a disagreement worth a warning.
_GAP_TOLERANCE_FRACTION = 0.02
_GAP_TOLERANCE_FLOOR_H = 1.0 / 60.0

GAP_ENTERED = "entered"
GAP_RECORDED = "recorded"
GAP_INTERVAL = "interval"


@dataclass(frozen=True)
class GapDefault:
    """What the page pre-fills the time-gap field with, and why."""

    hours: float | None          # None → nothing to pre-fill; the field is required
    source: str | None           # GAP_RECORDED / GAP_INTERVAL / None
    recorded_hours: float | None = None
    note: str = ""               # why there is no (or a lesser) default


@dataclass(frozen=True)
class GapChoice:
    """The gap a merge uses, where it came from, and any warning about it."""

    hours: float
    source: str                  # GAP_ENTERED / GAP_RECORDED / GAP_INTERVAL
    recorded_hours: float | None = None
    warning: str | None = None


def format_gap(hours: float) -> str:
    """A gap as the text the field shows, to the whole minute; :func:`parse_gap_hours` reads it back.

    ``24h``, ``1h 30m``, ``45m``. A gap is shown, stored and used at minute
    resolution (the recorded gap is already rounded to the minute), so what the
    page shows is exactly what the merge uses.
    """
    minutes = max(round(hours * 60), 0)
    whole, rest = divmod(minutes, 60)
    if not rest:
        return f"{whole}h"
    return f"{whole}h {rest}m" if whole else f"{rest}m"


#: The longest gap accepted: ten years. A typo such as 240000 for 24 is the usual cause of more.
_MAX_GAP_HOURS = 10 * 365 * 24.0
_GAP_NUMBER = r"\d+(?:[.,]\d+)?|\.\d+"
_GAP_UNITS = (("d", ("d", "day", "days")), ("h", ("h", "hr", "hrs", "hour", "hours")),
              ("m", ("m", "min", "mins", "minute", "minutes")))
_GAP_UNIT_OF = {word: unit for unit, words in _GAP_UNITS for word in words}
_GAP_PART = re.compile(rf"({_GAP_NUMBER})\s*([a-z]+)")
_GAP_BARE = re.compile(rf"({_GAP_NUMBER})")
_GAP_FORMS = "forms like 6, 24h, 90m, 1.5d or 1d 6h 30m"


def _gap_number(text: str, original: str) -> float:
    """One number of a typed gap. A comma is a decimal separator, but ``1,500`` could be a
    thousands separator, so it is refused rather than guessed."""
    if "," in text:
        if "." in text:
            raise ConcatError(f"The time gap {original!r} mixes a comma and a point; use one decimal point.")
        whole, _, fraction = text.partition(",")
        if len(fraction) == 3 and whole:
            raise ConcatError(f"The time gap {original!r} is ambiguous: write 1.5 for one and a half, "
                              "and leave out thousands separators.")
        text = f"{whole or '0'}.{fraction}"
    return float(text)


def parse_gap_hours(text: str) -> float:
    """The hours in a typed gap, or raise :class:`ConcatError` saying why not.

    A bare number is hours; otherwise one or more ``<number><unit>`` parts, in
    descending order and each unit at most once: ``90m``, ``1.5d``,
    ``1d 6h 30m``, ``2 days 3 hours``. This is deliberately *not* the timepoint
    label grammar (:func:`util.timepoint.parse_hours`), which falls back to the
    trailing digits of anything and read ``1,5`` as 5 hours, ``6h30`` as 30 and
    ``12:30`` as 30: a timepoint label is a name the data already carries, a gap
    is a number the user is stating, and a wrong guess shifts every timepoint of
    dataset 2.
    """
    original = text or ""
    text = original.strip().lower()
    if not text:
        raise ConcatError("Enter the time between dataset 1's last timepoint "
                          "and dataset 2's first one (for example 24h).")
    bad = ConcatError(f"The time gap {original.strip()!r} can't be read as a duration "
                      f"(use {_GAP_FORMS}).")
    if _GAP_BARE.fullmatch(text):
        hours = _gap_number(text, original)
    else:
        position, seen, hours = 0, [], 0.0
        while position < len(text):
            match = _GAP_PART.match(text, position)
            if match is None or match.group(2) not in _GAP_UNIT_OF:
                raise bad
            unit = _GAP_UNIT_OF[match.group(2)]
            if seen and "dhm".index(unit) <= "dhm".index(seen[-1]):
                raise ConcatError(f"The time gap {original.strip()!r} repeats or reorders a unit "
                                  f"(write each of days, hours, minutes once, largest first).")
            seen.append(unit)
            hours += _gap_number(match.group(1), original) * {"d": 24.0, "h": 1.0, "m": 1.0 / 60}[unit]
            position = match.end()
            while position < len(text) and text[position] == " ":
                position += 1
    if not math.isfinite(hours):
        raise bad
    if hours <= 0:
        raise ConcatError("The time gap must be longer than zero.")
    if hours > _MAX_GAP_HOURS:
        raise ConcatError(f"The time gap {original.strip()!r} is more than ten years; check the units.")
    return hours


def _refuse_dropping_the_nanowell_record(ds1: DatasetPaths, ds2: DatasetPaths, *, both_analysed: bool = False) -> None:
    """Refuse a merge that would leave nanowell tables without the acquisition record they were addressed from.

    The merge writes an acquisition record only when both datasets have one. Dataset 1's nanowell tables were
    addressed from its record, and the incremental Analyze that adds dataset 2's timepoints places them from the
    destination's — so a destination without one keeps tables nothing can extend, under a sidecar describing
    a record that is gone (roll-up review X13). A dataset 1 placed from a described grid has no record to lose.
    With *both_analysed* the same holds the other way round: dataset 2's joined tables were addressed from its
    record, and the timepoints set aside for Analyze are placed from the destination's.
    """
    holders = [ds for ds in ((ds1, ds2) if both_analysed else (ds1,)) if has_nanowell_tables(ds)]
    if not holders:
        return
    try:
        first, second = read_record(ds1.root), read_record(ds2.root)
    except AcquisitionRecordError:
        return                     # the merge itself refuses an unreadable record, with the reason
    if first is not None and second is None:
        raise ConcatError(
            "Dataset 1 has nanowell tables addressed from its acquisition record, and dataset 2 has no "
            "acquisition record, so the merged dataset would have none and dataset 2's timepoints could not be "
            "added to those nanowells. Convert dataset 2 with the CZI, ND2 or OME import so it carries a "
            "record, then concatenate again.")
    if both_analysed and first is None and second is not None:
        raise ConcatError(
            "Dataset 2 has nanowell tables addressed from its acquisition record, and dataset 1 has no "
            "acquisition record, so the merged dataset would have none. Convert dataset 1 with the CZI, ND2 or "
            "OME import so it carries a record, then concatenate again.")


def _recorded_start(ds: DatasetPaths, token: str) -> tuple[datetime | None, str]:
    """The recorded absolute start of timepoint *token*, and why it is absent."""
    try:
        record = read_record(ds.root)
    except AcquisitionRecordError as exc:
        return None, f"its acquisition record is unreadable ({exc})"
    if record is None:
        return None, "it has no acquisition record"
    entry = (record.get("timepoints") or {}).get(token)
    if not entry or entry.get("started_at") is None:
        return None, f"its record has no start time for timepoint {token!r}"
    return datetime.fromisoformat(entry["started_at"].replace("Z", "+00:00")), ""


def recorded_gap_hours(ds1: DatasetPaths, ds2: DatasetPaths, info1: dict,
                       info2: dict) -> tuple[float | None, str]:
    """Hours from dataset 1's last recorded start to dataset 2's first.

    ``(None, reason)`` unless both datasets recorded those two instants on
    comparable clocks (both with a timezone, or both without) and dataset 2's
    is later. Rounded to the minute: the record keeps the precise instants.
    """
    last1 = _timepoint_hours(info1, label="dataset 1")[-1][0]
    first2 = _timepoint_hours(info2, label="dataset 2")[0][0]
    start1, why1 = _recorded_start(ds1, last1)
    if start1 is None:
        return None, f"dataset 1: {why1}"
    start2, why2 = _recorded_start(ds2, first2)
    if start2 is None:
        return None, f"dataset 2: {why2}"
    if (start1.tzinfo is None) != (start2.tzinfo is None):
        return None, ("the two recorded start times mix a clock with a timezone "
                      "and one without, so their difference is not decidable")
    hours = (start2 - start1).total_seconds() / 3600.0
    if hours <= 0:
        return None, (f"dataset 2 was recorded {format_gap(abs(hours))} before "
                      "dataset 1's last timepoint — check the order of the datasets")
    return round(hours * 60) / 60, ""


def _join_entries(ds1: DatasetPaths, ds2: DatasetPaths, info1: dict, info2: dict) -> tuple[dict | None, dict | None]:
    """The acquisition records' entries at the join: dataset 1's last timepoint and dataset 2's first.

    ``{}`` for a dataset with no record or no entry for that timepoint; ``None`` for one whose record cannot be read.
    What :func:`scale_warning` and :func:`z_warnings` both compare.
    """
    def entry(ds: DatasetPaths, token: str) -> dict | None:
        try:
            record = read_record(ds.root)
        except AcquisitionRecordError:
            return None
        return ((record or {}).get("timepoints") or {}).get(token) or {}

    return (entry(ds1, _timepoint_hours(info1, label="dataset 1")[-1][0]),
            entry(ds2, _timepoint_hours(info2, label="dataset 2")[0][0]))


def scale_warning(ds1: DatasetPaths, ds2: DatasetPaths, info1: dict, info2: dict) -> str:
    """A sentence when the two acquisitions were taken at different pixel sizes.

    Compares dataset 1's last timepoint with dataset 2's first, as the
    acquisition records state them. Different tile plans are fine (each
    timepoint keeps its own positions), but intensities measured at two
    magnifications may not compare, so the page says so. ``""`` when the
    sizes agree or either is not recorded: an unknown size is not a mismatch.
    """
    entries = _join_entries(ds1, ds2, info1, info2)
    if None in entries:
        return ""
    first, second = (((e.get("pixel_size_um") or {}).get("x"), (e.get("pixel_size_um") or {}).get("y"))
                     for e in entries)
    for axis, a, b in (("x", first[0], second[0]), ("y", first[1], second[1])):
        if scales_differ(a, b):
            return pixel_size_difference(axis, a, b)
    return ""


def z_warnings(ds1: DatasetPaths, ds2: DatasetPaths, info1: dict, info2: dict) -> tuple[str, ...]:
    """Sentences when the two acquisitions differ in Z; the pair is joined either way (a warning, never a refusal).

    Merge Plates' rule, worded by the same function (:func:`util.acquisition_record.z_record_differences`): a different
    held depth, stacks kept on one side and max-projected on the other, and a step stated for one dataset only. Depth is
    what each dataset *holds*: its kept planes when a Subset cut it, otherwise its acquired depth, read from the images
    when no record states one (:func:`~datasets.core.dataset_paths.dataset_depth`). The Z step is compared at the join,
    as :func:`scale_warning` compares the pixel size (:func:`_join_entries`): dataset 1's last timepoint against dataset
    2's first, to the same 1% tolerance, and a join where only one side states a step says so. A step either record does
    not state (``None``, or a record written before the key) is unknown, never a difference. Only what both datasets
    state is compared.
    """
    entries = _join_entries(ds1, ds2, info1, info2)
    first, second = (float(e["z_step_um"]) if e and e.get("z_step_um") else None for e in entries)
    sentences: list[str] = []
    if scales_differ(first, second):
        sentences.append(f"Z step differs: {first:g} µm in dataset 1, {second:g} µm in dataset 2.")

    def record(ds: DatasetPaths) -> dict | None:
        try:
            return read_record(ds.root)
        except AcquisitionRecordError:
            return None

    sentences += z_record_differences(record(ds1), record(ds2), depths=(dataset_depth(ds1)[0], dataset_depth(ds2)[0]),
                                      step_at=(first, second))
    return tuple(sentences)


def default_gap(ds1: DatasetPaths, ds2: DatasetPaths, info1: dict,
                info2: dict) -> GapDefault:
    """Pre-fill order: the recorded gap, then dataset 1's interval, then nothing."""
    recorded, why = recorded_gap_hours(ds1, ds2, info1, info2)
    if recorded is not None:
        return GapDefault(recorded, GAP_RECORDED, recorded_hours=recorded)
    hours = sorted({h for _, h in _timepoint_hours(info1, label="dataset 1")})
    if len(hours) > 1:
        interval = statistics.median([b - a for a, b in zip(hours, hours[1:])])
        return GapDefault(round(interval * 60) / 60, GAP_INTERVAL, note=f"No recorded gap: {why}.")
    return GapDefault(None, None, note=(
        f"Dataset 1 has one timepoint and no recorded gap ({why}), so there is "
        "no interval to continue: enter the time gap."))


def choose_gap(ds1: DatasetPaths, ds2: DatasetPaths, info1: dict, info2: dict,
               entered_hours: float | None) -> GapChoice:
    """The gap to merge with: the user's entry, else the pre-filled default.

    An entered gap always wins. When it differs from the recorded one by more
    than the tolerance the choice carries a warning naming both numbers.
    """
    default = default_gap(ds1, ds2, info1, info2)
    if entered_hours is None:
        if default.hours is None:
            raise ConcatError(default.note)
        return GapChoice(default.hours, default.source or GAP_INTERVAL,
                         default.recorded_hours)
    recorded = default.recorded_hours
    warning = None
    if recorded is not None:
        tolerance = max(_GAP_TOLERANCE_FRACTION * recorded, _GAP_TOLERANCE_FLOOR_H)
        if abs(entered_hours - recorded) > tolerance:
            warning = (f"You entered {format_gap(entered_hours)}, but the "
                       f"acquisition records are {format_gap(recorded)} apart. "
                       "Using the gap you entered.")
    return GapChoice(entered_hours, GAP_ENTERED, recorded, warning)


KIND_ANALYSED = "analysed"
KIND_RAW = "raw"
KIND_ANALYSED_RAW = "analysed+raw"


def open_pair(ds1_root: Path | str, ds2_root: Path | str):
    """Resolve both datasets and read their sidecars: ``(ds1, ds2, info1, info2, kind)``.

    *kind* is :data:`KIND_ANALYSED` (two analysed datasets), :data:`KIND_RAW`
    (two raw ones: ``in/`` only, schema read from the archives) or
    :data:`KIND_ANALYSED_RAW` (an analysed dataset 1 and a raw dataset 2: the
    analysed outputs are kept and dataset 2's timepoints wait for an
    incremental Analyze run). A raw dataset 1 beside an analysed dataset 2 is
    refused: the earliest timepoints would be left unanalysed beneath analysed
    later ones, which the other three combinations cover better.
    """
    for root, label in ((ds1_root, "Dataset 1"), (ds2_root, "Dataset 2")):
        reason = unusable_reason(root)
        if reason:
            raise ConcatError(f"{label} ({root}) can't be used. {reason}")
    raw1, raw2 = is_raw_dataset(ds1_root), is_raw_dataset(ds2_root)
    if raw1 and not raw2:
        raise ConcatError(
            "Dataset 1 is a raw (not yet analysed) dataset and dataset 2 is analysed. "
            "That would leave the earliest timepoints unanalysed beneath analysed later "
            "ones. Put the analysed dataset first, or concatenate the raw datasets "
            "first and analyse the merged plate once.")
    if raw2:
        ds2 = raw_paths(ds2_root)
        info2 = raw_info(ds2, label="dataset 2", error_cls=ConcatError)
        if raw1:
            ds1 = raw_paths(ds1_root)
            return ds1, ds2, raw_info(ds1, label="dataset 1", error_cls=ConcatError), info2, KIND_RAW
        ds1 = resolve_dataset(ds1_root, label="dataset 1")
        return ds1, ds2, read_info(ds1, label="dataset 1"), info2, KIND_ANALYSED_RAW
    ds1 = resolve_dataset(ds1_root, label="dataset 1")
    ds2 = resolve_dataset(ds2_root, label="dataset 2")
    return ds1, ds2, read_info(ds1, label="dataset 1"), read_info(ds2, label="dataset 2"), KIND_ANALYSED


@dataclass(frozen=True)
class GapPreview:
    """What the page shows for the time-gap field, for two datasets and a typed gap."""

    default_text: str = ""                 # what to pre-fill; "" when there is no default
    default_source: str | None = None      # GAP_RECORDED / GAP_INTERVAL / None
    note: str = ""                         # why the default is absent or weaker
    labels: tuple[str, ...] = ()           # dataset 2's timepoint labels after the merge
    warning: str = ""                      # entered gap disagrees with the records, or the Z differs (z_warnings)
    z_lines: tuple[str, str] = ("", "")    # each dataset's Z in a person's words (z_summary); "" for a flat one
    error: str = ""                        # the merge cannot proceed as typed


#: Pairs whose reading the gap preview keeps: a page holds one pair at a time, so a few is plenty.
_PREVIEW_PAIRS_KEPT = 4
_preview_pairs: dict = {}


def _disk_signature(root: Path | str) -> tuple:
    """What changes when a dataset's readable state does: the sidecars' and each input container's size and
    modification time. Each entry of ``in/`` is stated, not only the folder: an archive overwritten in place
    (``cp`` over it) moves its own time and not the folder's, and so does an image added to a well folder."""
    import os

    root = Path(root)
    stamps: list = [str(root), str(root.resolve())]
    for path in (root / "out" / "pipeline_info.json", root / "in" / "acquisition.json", root / "acquisition.json"):
        try:
            info = path.stat()
            stamps.append((path.name, info.st_size, info.st_mtime_ns))
        except OSError:
            stamps.append((path.name, None))
    try:
        with os.scandir(root / "in") as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                info = entry.stat()
                stamps.append((entry.name, info.st_size, info.st_mtime_ns))
    except OSError:
        stamps.append(("in", None))
    return tuple(stamps)


def _open_pair_for_preview(ds1_root, ds2_root):
    """:func:`open_pair`, remembered per pair while neither dataset changes on disk (tracker M21).

    A raw dataset's schema is inferred by opening every archive in ``in/``; on the user's 60-well plate that
    measured about 75 ms a call, and the page asks on every keystroke of the gap field, twice. The datasets do
    not change between keystrokes, so the reading is kept and only the typed gap is recomputed; the key is the
    path as given and resolved, the sidecars and every input container, so a reading is never served for
    another spelling or after an archive changed. A refusal is remembered too, as the same message. Called
    from the GUI thread only; the run itself never reads through this.
    """
    key = (_disk_signature(ds1_root), _disk_signature(ds2_root))
    if key not in _preview_pairs:
        try:
            _preview_pairs[key] = ("ok", open_pair(ds1_root, ds2_root))
        except ConcatError as exc:
            _preview_pairs[key] = ("error", str(exc))
        while len(_preview_pairs) > _PREVIEW_PAIRS_KEPT:
            _preview_pairs.pop(next(iter(_preview_pairs)))
    kind, value = _preview_pairs[key]
    if kind == "error":
        raise ConcatError(value)
    return value


def open_pair_cached(ds1_root: Path | str, ds2_root: Path | str):
    """:func:`open_pair` through the page's remembered reading (:func:`_open_pair_for_preview`).

    For the page's other per-keystroke question, whether the pair can be added
    in place (:func:`datasets.concatenate.in_place.in_place_refusal`). GUI thread
    only; a run never reads through it.
    """
    return _open_pair_for_preview(ds1_root, ds2_root)


#: What the page states about Z for a pair, kept like :func:`_open_pair_for_preview`'s reading: a raw dataset's depth
#: is read from an image header, which the page would otherwise repeat on every keystroke of the gap field.
_z_previews: dict = {}


def _z_preview_cached(ds1: DatasetPaths, ds2: DatasetPaths, info1: dict, info2: dict):
    """``((line1, line2), warnings)`` for the pair, remembered while neither dataset changes on disk."""
    key = (_disk_signature(ds1.root), _disk_signature(ds2.root))
    if key not in _z_previews:
        _z_previews[key] = ((z_summary(ds1, info1), z_summary(ds2, info2)), z_warnings(ds1, ds2, info1, info2))
        while len(_z_previews) > _PREVIEW_PAIRS_KEPT:
            _z_previews.pop(next(iter(_z_previews)))
    return _z_previews[key]


def gap_preview(ds1_root: Path | str, ds2_root: Path | str, text: str) -> GapPreview:
    """The default, the resulting labels and any warning, before anything is copied.

    Reads only the two sidecars and acquisition records, through a reading kept while neither dataset
    changes (:func:`_open_pair_for_preview`). *text* is the field's contents; empty means "use the default",
    which is an error only when there is none.
    """
    try:
        ds1, ds2, info1, info2, _kind = _open_pair_for_preview(ds1_root, ds2_root)
        default = default_gap(ds1, ds2, info1, info2)
        default_text = format_gap(default.hours) if default.hours is not None else ""
        shown = dict(default_text=default_text, default_source=default.source,
                     note=default.note)
        # Each dataset's Z does not depend on the gap, so it is stated even while the gap field cannot be read.
        z_lines, z_notes = _z_preview_cached(ds1, ds2, info1, info2)
        try:
            entered = parse_gap_hours(text) if (text or "").strip() else None
            choice = choose_gap(ds1, ds2, info1, info2, entered)
        except ConcatError as exc:
            return GapPreview(**shown, z_lines=z_lines, error=str(exc))
        offset, _last, _interval = compute_offset(info1, info2, gap_hours=choice.hours)
        scale = scale_warning(ds1, ds2, info1, info2)
        fmt, _warn = detect_timepoint_format(
            [str(t) for t in info1.get("available_timepoints", []) or []])
        labels = tuple(remap_timepoint_label(str(t).strip(), offset, fmt)
                       for t in info2.get("available_timepoints", []) or [] if str(t).strip())
        warning = " ".join(w for w in (choice.warning or "", scale, *z_notes) if w)
        return GapPreview(**shown, labels=labels, warning=warning, z_lines=z_lines)
    except ConcatError as exc:
        return GapPreview(error=str(exc))


# ── sidecar merge ────────────────────────────────────────────────────────────
def _ordered_union(first, second) -> list:
    """Concatenate two sequences, dropping later duplicates, preserving order."""
    merged = list(first)
    for item in second:
        if item not in merged:
            merged.append(item)
    return merged


def merge_info(info1: dict, info2: dict, *, offset_hours: float, tp_format: TimepointFormat,
               wells: tuple[set[str], set[str]], names: tuple[str, str] = ("dataset 1", "dataset 2")) -> dict:
    """Build the merged sidecar.

    Structural fields and the user-side blocks (``cell_gating``,
    ``sample_definitions``, ``ratios``, ``notes``) come from dataset 1 — the
    wells and channels are shared, so they transfer unchanged. Timepoints are
    dataset 1's followed by dataset 2's remapped labels; the token lists are
    unioned. Dataset 1's run report and completeness record
    (``pipeline.sidecar.PER_RUN_BLOCKS``) are not carried: they describe one
    run of dataset 1's input, not the concatenation, which holds dataset 2's
    timepoints too. The field-quality block is both datasets' blocks combined
    (:func:`pipeline.field_quality_record.combine_blocks`), dataset 2's fields
    on their new timepoints; *names* are what its notes call the two and *wells*
    the wells each holds, which its block is cut to first.
    """
    merged = without_per_run_blocks(info1)

    ds1_tps = [str(t).strip() for t in info1.get("available_timepoints", []) or [] if str(t).strip()]
    ds2_tps = [
        remap_timepoint_label(str(t).strip(), offset_hours, tp_format)
        for t in info2.get("available_timepoints", []) or []
        if str(t).strip()
    ]
    merged["available_timepoints"] = sorted(_ordered_union(ds1_tps, ds2_tps), key=sort_key)

    merged["available_fovs"] = _ordered_union(
        info1.get("available_fovs", []) or [], info2.get("available_fovs", []) or []
    )
    for key in _UNION_LIST_KEYS:
        merged[key] = _ordered_union(info1.get(key, []) or [], info2.get(key, []) or [])
    block = merge_z_blocks(info1.get("z"), info2.get("z"))
    if block is not None:
        merged["z"] = block

    relabel = _shifted(offset_hours, tp_format)
    holds = [{w: _timepoints(info) for w in held} for info, held in ((info1, wells[0]), (info2, wells[1]))]
    mine, theirs = (held_part(info.get(FIELD_QUALITY_BLOCK), held, name)
                    for info, held, name in zip((info1, info2), holds, names, strict=True))
    quality = combine_blocks([
        (names[0], mine, holds[0], info1.get("available_fovs") or ()),
        (names[1], relabel_block(theirs, timepoint=relabel),
         {w: [relabel(t) for t in tps] for w, tps in holds[1].items()}, info2.get("available_fovs") or ())])
    if quality is not None:
        merged[FIELD_QUALITY_BLOCK] = quality
    return merged


def _timepoints(info: dict) -> list[str]:
    return [str(t).strip() for t in info.get("available_timepoints", []) or [] if str(t).strip()]


def _shifted(offset_hours: float, tp_format: TimepointFormat):
    """The function that gives a dataset 2 timepoint its new name. One that is no time keeps its own, as its image
    does."""
    def relabel(token: str) -> str:
        hours = parse_hours(token)
        if hours is None or not math.isfinite(hours):
            return token
        return render_timepoint(hours + offset_hours, tp_format)
    return relabel


def _join_plate_sources(merged_info: dict, info1: dict, info2: dict, wells: tuple[set[str], set[str]], relabel) -> None:
    """Where either dataset was made by Merge plates, keep its plates through the added timepoints
    (:func:`pipeline.plate_sources.join_over_time`), dataset 2's under their new names. Two unmerged datasets come
    out as one plate, which has no list: they share no timepoint, so Review never compares their fields."""
    listed = (bool(plate_sources(info1)), bool(plate_sources(info2)))
    set_plate_sources(merged_info, join_over_time(
        sources_held(info1, wells[0], _timepoints(info1)),
        relabel_sources(sources_held(info2, wells[1], _timepoints(info2)), timepoint=relabel), listed=listed))


def known_channel_tokens(info1: dict, info2: dict) -> tuple[str, ...]:
    """Re-export of :func:`datasets.core.dataset_paths.known_channel_tokens`,
    pinned to this module's two-dataset signature so existing callers and tests
    are unchanged."""
    return _known_channel_tokens(info1, info2)


def _csv_header(path: Path) -> list[str]:
    import csv

    with swallow(f"read CSV header {path}"):
        with open_csv_text(path) as handle:
            return next(csv.reader(handle), [])
    return []


def column_warnings(ds1: DatasetPaths, ds2: DatasetPaths, wells_both: tuple[str, ...]) -> tuple[str, ...]:
    """Warn about measurement columns present in only one dataset.

    A column absent from one side gets filled with ``""`` on merge, which
    ``load_well_csv`` coerces to NaN — and ``Included``/QC gating treats NaN
    as excluded, so those rows silently drop out of every plot. Cheap
    (header-only reads), so it runs for every shared well.
    """
    csv1, csv2 = out_csvs(ds1), out_csvs(ds2)
    warnings: list[str] = []
    seen: set[tuple[str, str]] = set()
    for well in wells_both:
        p1, p2 = csv1.get(well), csv2.get(well)
        if p1 is None or p2 is None:
            continue
        cols1, cols2 = set(_csv_header(p1)), set(_csv_header(p2))
        only1 = sorted(cols1 - cols2)
        only2 = sorted(cols2 - cols1)
        for col in only1:
            if ("1", col) not in seen:
                seen.add(("1", col))
                warnings.append(f"{col!r} is present in dataset 1 but not dataset 2 — those rows will be blank there.")
        for col in only2:
            if ("2", col) not in seen:
                seen.add(("2", col))
                warnings.append(f"{col!r} is present in dataset 2 but not dataset 1 — those rows will be blank there.")
    return tuple(warnings)


# ── zip-member filename rewrite ──────────────────────────────────────────────
def rewrite_member_name(
    name: str,
    *,
    schema: PipelineSchema,
    channels: tuple[str, ...],
    offset_hours: float,
    tp_format: TimepointFormat,
) -> tuple[str, bool]:
    """Return ``(new_name, was_rewritten)`` with *name*'s timepoint field
    shifted by *offset_hours*.

    A thin timepoint-shift wrapper over the field-agnostic
    :func:`datasets.core.member_names.rewrite_member_field` — see that
    module for the structural-conformance gate this shares with Merge
    plates' well-token rewrite.
    """
    def _shift(old_token: str) -> str | None:
        hours = parse_hours(old_token)
        if hours is None or not math.isfinite(hours):
            return None
        return render_timepoint(hours + offset_hours, tp_format)

    return rewrite_member_field(
        name, schema=schema, channels=channels, field="timepoint", new_value=_shift,
    )


# ── top-level plan ───────────────────────────────────────────────────────────
@dataclass(frozen=True)
class MergePlan:
    """Everything the worker needs to execute a concatenation.

    The worker walks ``ds1``/``ds2`` on disk itself; this plan carries the
    decisions that are awkward to recompute mid-copy — the timepoint offset
    and format, the well partition, and the merged sidecar — plus the numbers
    and warnings the status window reports.
    """

    ds1: DatasetPaths
    ds2: DatasetPaths
    dest: DatasetPaths
    schema: PipelineSchema
    channels: tuple[str, ...]           # known channel tokens, for member-name discovery
    offset_hours: float                 # added to every dataset-2 timepoint
    tp_format: TimepointFormat
    ds1_last_hours: float
    ds1_interval_hours: float | None    # None: dataset 1 has one timepoint
    gap_hours: float                    # dataset 2's first timepoint lands this long after dataset 1's last
    gap_source: str                     # GAP_ENTERED / GAP_RECORDED / GAP_INTERVAL
    wells_ds1_only: tuple[str, ...]
    wells_ds2_only: tuple[str, ...]
    wells_both: tuple[str, ...]
    merged_info: dict                   # full merged pipeline_info.json content
    dest_is_restart: bool = False       # dest has leftovers from an earlier, unfinished attempt
    format_warning: str | None = None
    gap_warning: str | None = None
    scale_warning: str = ""
    #: How the two differ in Z (:func:`z_warnings`); empty when they agree or state nothing to compare.
    z_warnings: tuple[str, ...] = ()
    #: Both datasets are raw (``in/`` only): the merge writes a raw ``in/`` and
    #: no ``out/`` at all, and is verified on its images rather than on rows.
    raw: bool = False
    #: Dataset 1 is analysed and dataset 2 raw: dataset 1's outputs are kept as
    #: they are, and dataset 2's images wait for an incremental Analyze run.
    ds2_raw: bool = False
    column_warnings: tuple[str, ...] = ()
    #: User-side blocks dataset 2 carried that the merged sidecar does not.
    #: ``merge_info`` takes these from dataset 1 wholesale — the documented
    #: rule — but it was applied silently, and ``wells_ds2_only`` is normally
    #: non-empty, so a plate's replicate sets, groups, notes and ratios simply
    #: were not in the merged dataset with nothing saying they had been left.
    ds2_blocks_dropped: tuple[str, ...] = ()
    #: What the merged field-quality record says beyond a clean plate's (frames not corrected, a dataset with no
    #: record), shown as a note and in the run's summary. Only for two analysed datasets: the other kinds carry
    #: dataset 1's record as it is or none.
    field_quality_warning: str | None = None
    #: Dataset 2's images are appended to dataset 1's own archives rather than
    #: copied with dataset 1 into a new folder: ``dest`` *is* dataset 1. See
    #: :mod:`datasets.concatenate.in_place`.
    in_place: bool = False
    #: Both datasets analysed in nanowell mode: which of dataset 2's timepoints join dataset 1's nanowells as
    #: they are, and which are left out for an incremental Analyze (:mod:`datasets.concatenate.nanowell_link`).
    nanowell_link: NanowellLink | None = None


def refuse_same_folder(ds1: DatasetPaths, ds2: DatasetPaths) -> None:
    if ds1.root == ds2.root:
        raise ConcatError(
            "Dataset 1 and Dataset 2 are the same folder — concatenating a "
            "dataset with itself isn't supported. Pick two different source "
            "folders."
        )


def build_merge_plan(ds1_root: Path | str, ds2_root: Path | str, dest_root: Path | str,
                     *, gap_hours: float | None = None) -> MergePlan:
    """Validate two datasets and a destination, and produce a :class:`MergePlan`.

    *gap_hours* is the time the user entered between dataset 1's last timepoint
    and dataset 2's first; ``None`` takes the pre-filled default
    (:func:`default_gap`). Raises :class:`ConcatError` (user-facing message) on any incompatibility.
    Reads only — the destination is not created or cleared here.
    """
    ds1, ds2, info1, info2, kind = open_pair(ds1_root, ds2_root)
    dest_root = Path(dest_root)
    dest = DatasetPaths(root=dest_root, in_dir=dest_root / "in", out_dir=dest_root / "out")

    clash = destination_clash(dest.root, ds1.root, ds2.root)
    if clash:
        raise ConcatError(clash)

    refuse_same_folder(ds1, ds2)

    if destination_is_complete_dataset(dest):
        raise ConcatError(
            f"The destination ({dest.root}) already holds a finished dataset "
            "(out/pipeline_info.json exists there) — concatenating into it "
            "would overwrite real data. Choose a new, empty folder."
        )
    if destination_has_unrecognized_content(dest):
        raise ConcatError(
            f"The destination ({dest.root}) already has files that weren't "
            "created by a previous concatenation attempt — concatenating "
            "into it risks overwriting or mixing in unrelated data. Choose "
            "an empty folder."
        )
    return plan_pair(ds1, ds2, info1, info2, kind, dest=dest, gap_hours=gap_hours,
                     dest_is_restart=destination_is_failed_run(dest))


def plan_pair(ds1: DatasetPaths, ds2: DatasetPaths, info1: dict, info2: dict, kind: str, *,
              dest: DatasetPaths, gap_hours: float | None, dest_is_restart: bool = False,
              in_place: bool = False) -> MergePlan:
    """Validate an opened pair (:func:`open_pair`) and plan the merge into *dest*.

    The half of planning that does not depend on where the result goes, shared
    by :func:`build_merge_plan` (a new destination folder) and
    :func:`datasets.concatenate.in_place.build_append_plan` (dataset 1 itself),
    so the two can never disagree about which pairs are compatible, what the
    gap is, or how dataset 2's timepoints are renamed.
    """
    raw = kind == KIND_RAW
    ds2_raw = kind == KIND_ANALYSED_RAW
    if kind == KIND_ANALYSED:
        check_compatible(info1, info2)
    else:
        check_raw_compatible(info1, info2, error_cls=ConcatError)

    tp_index = int(info1.get("tp_index", -1))
    if tp_index < 0:
        raise ConcatError(
            "pipeline_info.json has no valid tp_index, so the timepoint field in "
            "filenames can't be located — concatenation can't relabel dataset 2."
        )

    _refuse_well_collisions(ds1, "Dataset 1")
    _refuse_well_collisions(ds2, "Dataset 2")
    _refuse_mixed_spelling(ds1, ds2)
    if kind == KIND_ANALYSED:
        # Both analysed: dataset 2's nanowell timepoints are joined onto dataset 1's nanowells where the two
        # analyses agree, and the rest left for an incremental Analyze (``nanowell_link``).
        refuse_unusable_tables(ds1, "Dataset 1", ConcatError)
        refuse_unusable_tables(ds2, "Dataset 2", ConcatError)
        refuse_unjoinable_nanowell_tables(ds1, ds2, info1, info2, ConcatError)
        _refuse_dropping_the_nanowell_record(ds1, ds2, both_analysed=True)
    elif ds2_raw:
        # Dataset 1's results are kept as they are, nanowell tables included, and an incremental Analyze adds
        # dataset 2's timepoints onto the same nanowells: the successive-imaging workflow (tracker P10d).
        refuse_unusable_tables(ds1, "Dataset 1", ConcatError)
        _refuse_dropping_the_nanowell_record(ds1, ds2)

    if not raw and (has_folder_mode_output(ds1) or (not ds2_raw and has_folder_mode_output(ds2))):
        which = "dataset 1" if has_folder_mode_output(ds1) else "dataset 2"
        raise ConcatError(
            f"{which} stores its QC images as per-well folders (out/<WELL>/) "
            "instead of <WELL>_out.zip archives — Concatenate only supports "
            "the zipped output layout. Re-run the pipeline with compressed "
            "output, or zip the folders manually, then try again."
        )

    gap = choose_gap(ds1, ds2, info1, info2, gap_hours)
    offset, ds1_last, interval = compute_offset(info1, info2, gap_hours=gap.hours)
    tp_format, format_warning = detect_timepoint_format(
        [str(t) for t in info1.get("available_timepoints", []) or []]
    )
    wells1 = dataset_wells(ds1)
    wells2 = dataset_wells(ds2)
    # Dataset 2's inferred sidecar is a reading of filenames, not an analysis:
    # nothing of it (channel tokens, say) belongs in dataset 1's sidecar.
    merged_info = (without_per_run_blocks(info1) if ds2_raw
                   else merge_info(info1, info2, offset_hours=offset, tp_format=tp_format,
                                   names=(dataset_name(ds1.root, ds2.root, info1, info2),
                                          dataset_name(ds2.root, ds1.root, info1, info2)), wells=(wells1, wells2)))
    _join_plate_sources(merged_info, info1, info2, (wells1, wells2), _shifted(offset, tp_format))
    if "nanowell" in merged_info:
        merged_info["nanowell"] = carried_nanowell_block(merged_info["nanowell"])
    nanowell_link = None
    if kind == KIND_ANALYSED and has_nanowell_tables(ds1):
        def relabel(token: str) -> str:
            return remap_timepoint_label(token, offset, tp_format)

        nanowell_link = plan_link(ds1.out_dir, ds2.out_dir, relabel)
        # Each timepoint's pixel and tile size (the run's ``acquisition`` block), dataset 2's under their new names.
        merged_info["acquisition"] = {**(info1.get("acquisition") or {}),
                                      **{relabel(tp): v for tp, v in (info2.get("acquisition") or {}).items()}}
    ds2_blocks_dropped = () if (raw or ds2_raw) else tuple(
        name for name in ("sample_definitions", "notes", "ratios", "cell_gating")
        if (info2 or {}).get(name)
    )

    if not wells1 and not wells2:
        raise ConcatError("Neither dataset has any wells to concatenate.")
    wells_both = tuple(sorted(wells1 & wells2))

    return MergePlan(
        ds1=ds1,
        ds2=ds2,
        dest=dest,
        schema=load_schema(info1),
        channels=known_channel_tokens(info1, info2),
        offset_hours=offset,
        tp_format=tp_format,
        ds1_last_hours=ds1_last,
        ds1_interval_hours=interval,
        gap_hours=gap.hours,
        gap_source=gap.source,
        gap_warning=gap.warning,
        scale_warning=scale_warning(ds1, ds2, info1, info2),
        z_warnings=z_warnings(ds1, ds2, info1, info2),
        wells_ds1_only=tuple(sorted(wells1 - wells2)),
        wells_ds2_only=tuple(sorted(wells2 - wells1)),
        ds2_blocks_dropped=ds2_blocks_dropped,
        field_quality_warning=(shortfall_warning(merged_info.get(FIELD_QUALITY_BLOCK))
                               if kind == KIND_ANALYSED else None),
        wells_both=wells_both,
        raw=raw,
        ds2_raw=ds2_raw,
        merged_info=merged_info,
        dest_is_restart=dest_is_restart,
        format_warning=format_warning,
        column_warnings=() if (raw or ds2_raw) else column_warnings(ds1, ds2, wells_both),
        in_place=in_place,
        nanowell_link=nanowell_link,
    )
