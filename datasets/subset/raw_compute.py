"""What Subset knows about an in-only source: which part of each image name is which field.

An analysed dataset says how its filenames decompose in ``out/pipeline_info.json``. A raw one — a plate a
converter or Import Loose wrote, with only ``in/`` — has no sidecar, so the schema has to come from somewhere
else before Subset can cut by timepoint, FOV or channel. In the order tried:

1. **The acquisition record** (``in/acquisition.json``), which every packed-file converter writes. It names each
   tile's exact well, field and timepoint tokens, so a schema is accepted only when parsing every archive member
   under it reproduces exactly the record's tiles (``util.acquisition_record.validate_against_archives``). The
   converters name members ``experiment_channel_well_fN_TP.tif``, so that layout is tried first; a schema the
   user typed is tried instead when there is one, and one that contradicts the record is refused rather than
   preferred, because the record was written from the source file and the typed schema is a guess about it.
2. **A schema the user typed**, checked against every image member name: each must split into exactly as many
   tokens as the schema has fields.
3. **A confident inference** from the member names (``util.schema_infer``), the same one Concatenate uses.

With none of them a subset by **wells** still works — choosing whole archives needs no schema — and a filter on
any other axis is refused, naming the field it could not find. Refusing is the point: a schema guessed wrong
would keep the wrong images and report success.

Qt-free; read-only.
"""

from __future__ import annotations

import zipfile
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from datasets.core.dataset_paths import DatasetPaths, collect_input_image_stems, in_containers, schema_values_from_stems
from pipeline import zstack
from util.acquisition_record import AcquisitionRecordError, dataset_z, read_record, validate_against_archives
from util.aw_safe import swallow
from util.image_exts import is_run_input_member
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP, parse_schema, validate_schema
from util.schema_infer import infer_from_dir
from util.timepoint import sort_key as tp_sort_key

#: Where the schema came from, as the page and the run log say it.
FROM_RECORD = "the acquisition record"
FROM_TYPED = "the schema you typed"
FROM_INFERRED = "the image filenames"

#: The axes a filter can cut a raw dataset by, beyond wells, and the schema field each needs.
AXIS_FIELDS = {"timepoint": "timepoint", "fov": "fov", "channel": "channel"}

#: How many of a validation's issues an error message quotes.
_ISSUES_SHOWN = 3


class RawSchemaError(Exception):
    """The source's schema cannot be established. The message is user-facing."""


@dataclass(frozen=True)
class RawSource:
    """An in-only dataset's schema and what its archives hold under it.

    *info* is sidecar-shaped — ``schema``, ``separator``, ``schema_fields``, the field indices, ``fluor_tokens``
    and the ``available_*`` lists — so the planner reads it exactly as it reads a real ``pipeline_info.json``.
    *origin* is one of the ``FROM_*`` phrases, or ``""`` when no schema could be established (wells only).
    *record* is the parsed acquisition record, or ``None`` when the dataset has none.
    """

    info: dict
    origin: str
    record: dict | None

    @property
    def fields(self) -> tuple[str, ...]:
        return tuple(self.info.get("schema_fields") or ())

    def describe(self) -> str:
        """One sentence for the page: where the schema came from, or why there is none."""
        if not self.origin:
            return ("No filename schema: this dataset has no acquisition record and its names don't "
                    "determine one, so only wells can be chosen. Type the schema to split it further.")
        return f"Filename schema {self.info['schema']} (separator {self.info['separator']!r}), from {self.origin}."


def _issues(validation) -> str:
    shown = "; ".join(validation.issues[:_ISSUES_SHOWN])
    more = len(validation.issues) - _ISSUES_SHOWN
    return shown + (f"; and {more} more" if more > 0 else "")


def _typed_fields(typed_schema: str, typed_sep: str) -> list[str]:
    fields = parse_schema(typed_schema)
    problems = validate_schema(fields, required=("well",))
    if not typed_sep:
        problems.append("The separator is empty.")
    if problems:
        raise RawSchemaError(f"The filename schema {typed_schema!r} can't be used: {' '.join(problems)}")
    return fields


def _info(fields: list[str], sep: str, stems: set[str]) -> dict:
    def index(name: str) -> int:
        return fields.index(name) if name in fields else -1

    def values(name: str, key=sorted) -> list[str]:
        return schema_values_from_stems(stems, schema_fields=fields, sep=sep, field_name=name, sort_key=key)

    channels = values("channel", key=str.lower)
    return {
        "schema": ":".join(fields),
        "separator": sep,
        "schema_fields": list(fields),
        "well_index": index("well"),
        "channel_index": index("channel"),
        "fov_index": index("fov"),
        "tp_index": index("timepoint"),
        "fluor_tokens": [c.lower() for c in channels],
        "available_timepoints": values("timepoint", key=tp_sort_key),
        "available_fovs": values("fov", key=lambda f: (len(f), f)),
        "available_channels": channels,
    }


def member_planes(container: Path, name: str) -> list[int] | None:
    """The original plane indices member *name* of *container* holds, or ``None`` for a 2-D member.

    A stack a cut has written records its indices (``pipeline.zstack.read_plane_indices``); one that records
    none holds ``range(its page count)``. A member of one page that records none is a plain 2-D image.
    """
    if container.is_dir():
        data = (container / name).read_bytes()
    else:
        with zipfile.ZipFile(container) as zf:
            data = zf.read(name)
    return planes_of_bytes(data)


def planes_of_bytes(data: bytes) -> list[int] | None:
    """:func:`member_planes` for a member already read."""
    with zstack.open_stack(data) as st:
        recorded = st.plane_indices
        if recorded is not None:
            return recorded
        return list(range(st.depth)) if st.kind == "stack" else None


def _member_names(container: Path) -> list[str]:
    if container.is_dir():
        return sorted(p.relative_to(container).as_posix() for p in container.rglob("*") if p.is_file())
    with zipfile.ZipFile(container) as zf:
        return [i.filename for i in zf.infolist() if not i.is_dir()]


def _sampled_planes(paths: DatasetPaths, fields: list[str], sep: str) -> tuple[list[int] | None, dict[str, list[int]]]:
    """The planes one member per channel of the first archive holds: ``(union or None when unreadable, by channel)``.

    A sample, not a census: one header read per channel, so a plate whose wells differ in depth is judged by
    its first well. A member that cannot be read leaves the answer unknown (``None``), which no refusal acts on.
    """
    containers = in_containers(paths)
    if not containers:
        return [], {}
    first = containers[sorted(containers)[0]]
    channel_at = fields.index("channel") if "channel" in fields else -1
    by_channel: dict[str, list[int]] = {}
    seen: set[str] = set()
    try:
        names = _member_names(first)
    except (OSError, zipfile.BadZipFile):
        return None, {}
    for name in names:
        stem, dot, suffix = name.rpartition(".")
        if not (dot and suffix.lower() in ("tif", "tiff")) or not is_run_input_member(name):
            continue
        parts = stem.rsplit("/", 1)[-1].split(sep)
        channel = parts[channel_at].strip().lower() if 0 <= channel_at < len(parts) else ""
        if channel in seen:
            continue
        seen.add(channel)
        planes = None
        unreadable = True
        with swallow(f"read the planes of {name} to list the Z-planes"):
            planes = member_planes(first, name)
            unreadable = False
        if unreadable:
            return None, {}
        if planes is not None:
            by_channel[channel] = planes
    union = sorted({i for planes in by_channel.values() for i in planes})
    return union, by_channel


def _plane_info(paths: DatasetPaths, record: dict | None, fields: list[str], sep: str) -> dict:
    """``available_plane_indices`` (``None``: not known), ``plane_indices_by_channel`` and ``plane_indices_sampled``.

    From the acquisition record when it states one depth for every timepoint (``dataset_z``), else from a
    sample of the first archive's members. A dataset whose stacks were projected on import holds no planes.
    """
    z = dataset_z(record) if record else None
    if z and z["agreed"] and z["z_import"] == "max_projection":
        return {"available_plane_indices": [], "plane_indices_by_channel": {}, "plane_indices_sampled": False}
    if z and z["agreed"] and z["z_import"] == "kept" and type(z["z_planes"]) is int and z["z_planes"] > 1:
        held = list(z["z_plane_indices_kept"] or range(z["z_planes"]))
        by_channel = {str(ch).strip().lower(): [i for i in held if i < depth]
                      for ch, depth in (z["z_planes_by_channel"] or {}).items() if depth > 1}
        return {"available_plane_indices": held, "plane_indices_by_channel": by_channel,
                "plane_indices_sampled": False}
    available, by_channel = _sampled_planes(paths, fields, sep)
    return {"available_plane_indices": available, "plane_indices_by_channel": by_channel,
            "plane_indices_sampled": True}


def _plane_words(indices) -> str:
    """Plane numbers as a person reads them: ``planes 1 to 6`` when contiguous, else ``planes 1, 3, 5``."""
    numbers = [zstack.plane_number(i) for i in sorted(indices)]
    if len(numbers) == 1:
        return f"plane {numbers[0]}"
    if numbers == list(range(numbers[0], numbers[-1] + 1)):
        return f"planes {numbers[0]} to {numbers[-1]}"
    return "planes " + ", ".join(map(str, numbers))


def refuse_unheld_planes(info: dict, wanted: Collection[int]) -> None:
    """Raise :class:`RawSchemaError` when a plane cut to *wanted* (original indices) cannot be carried out.

    Refused: no plane ticked; a source that holds no stacks (nothing to cut, so success would be a lie); a
    plane no member holds, named by number; a channel whose stack would be left with no plane, named. Judged
    only from what *info* knows (``available_plane_indices`` is ``None`` when it could not be read).
    """
    if not wanted:
        raise RawSchemaError("Tick at least one Z-plane.")
    available = info.get("available_plane_indices")
    if available is None:
        return
    if not available:
        raise RawSchemaError("This dataset holds no Z-stacks (every image is one plane), so there are no planes to cut.")
    missing = sorted(set(wanted) - set(available))
    if missing:
        raise RawSchemaError(
            f"The Z-planes to keep include {_plane_words(missing)}, which this dataset does not hold. It has "
            f"{_plane_words(available)}.")
    shown = {c.lower(): c for c in info.get("available_channels") or ()}
    for channel, held in sorted((info.get("plane_indices_by_channel") or {}).items()):
        if held and not set(wanted) & set(held):
            raise RawSchemaError(
                f"{(shown.get(channel) or channel or 'The images').upper()} holds {_plane_words(held)} only; "
                f"none of the ticked planes ({', '.join(str(zstack.plane_number(i)) for i in sorted(wanted))}) are in it.")


def resolve_raw_source(paths: DatasetPaths, *, typed_schema: str = "", typed_sep: str = DEFAULT_SEP,
                       record_override: dict | None = None) -> RawSource:
    """Establish *paths*' schema (see the module docstring), or raise :class:`RawSchemaError`.

    *record_override* is for an interrupted in-place edit, whose archives have already moved past the record
    they will be checked against once the edit finishes: the caller passes the schema it stored instead, through
    *typed_schema*, and ``{}`` here to skip the record check.
    """
    typed_schema = (typed_schema or "").strip()
    typed_sep = typed_sep or ""
    try:
        record = read_record(paths.root) if record_override is None else (record_override or None)
    except AcquisitionRecordError as exc:
        raise RawSchemaError(f"The acquisition record (in/acquisition.json) can't be read: {exc}") from exc
    stems = collect_input_image_stems(paths.in_dir)

    if record is not None:
        if typed_schema:
            _typed_fields(typed_schema, typed_sep)
            schema, sep = typed_schema, typed_sep
        else:
            schema, sep = DEFAULT_SCHEMA, DEFAULT_SEP
        validation = validate_against_archives(paths.root, record, schema=schema, sep=sep)
        if not validation.ok:
            if typed_schema:
                raise RawSchemaError(
                    f"The filename schema {schema!r} doesn't agree with this dataset's acquisition record "
                    f"(in/acquisition.json): {_issues(validation)}.")
            raise RawSchemaError(
                "This dataset's archives don't match its acquisition record (in/acquisition.json) under the "
                f"converters' naming ({DEFAULT_SCHEMA}, separator {DEFAULT_SEP!r}): {_issues(validation)}. "
                "If the images are named another way, type the filename schema.")
        info = _info(parse_schema(schema), sep, stems)
        info.update(_plane_info(paths, record, info["schema_fields"], sep))
        return RawSource(info, FROM_RECORD, record)

    if typed_schema:
        fields = _typed_fields(typed_schema, typed_sep)
        bad = sorted(s for s in stems if len(s.split(typed_sep)) != len(fields))
        if bad:
            raise RawSchemaError(
                f"{len(bad)} image name(s) don't fit the filename schema {typed_schema!r} with separator "
                f"{typed_sep!r} ({len(fields)} fields) — for example {bad[0]!r}.")
        info = _info(fields, typed_sep, stems)
        info.update(_plane_info(paths, None, fields, typed_sep))
        return RawSource(info, FROM_TYPED, None)

    guess = infer_from_dir(paths.in_dir)
    if guess is not None and guess.confident:
        info = _info(list(guess.fields), guess.separator, stems)
        info.update(_plane_info(paths, None, info["schema_fields"], guess.separator))
        return RawSource(info, FROM_INFERRED, None)
    return RawSource({"schema_fields": [], "available_timepoints": [], "available_fovs": [],
                      "available_channels": [], "fluor_tokens": [],
                      **_plane_info(paths, None, [], DEFAULT_SEP)}, "", None)


def require_axes(source: RawSource, axes: set[str]) -> None:
    """Refuse when the filter cuts by an axis *source*'s schema has no field for."""
    missing = [axis for axis in sorted(axes) if AXIS_FIELDS[axis] not in source.fields]
    if not missing:
        return
    named = ", ".join({"fov": "FOV"}.get(axis, axis) for axis in missing)
    if not source.origin:
        raise RawSchemaError(
            f"Subset can't choose by {named} here: the dataset has no acquisition record and its image names "
            "don't determine a filename schema, so it can't tell which part of each name that is. Type the "
            "filename schema, or choose wells only.")
    raise RawSchemaError(
        f"The filename schema {source.info['schema']} (from {source.origin}) has no {named} field, so Subset "
        "can't choose by it.")


__all__ = [
    "AXIS_FIELDS", "FROM_INFERRED", "FROM_RECORD", "FROM_TYPED", "RawSchemaError", "RawSource",
    "member_planes", "planes_of_bytes", "refuse_unheld_planes", "require_axes", "resolve_raw_source",
]
