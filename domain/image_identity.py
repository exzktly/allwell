"""Single source of truth for image filenames, cell identity, and the
suffix/role catalog.

Three concerns owned here, deliberately co-located so they cannot drift:

1. **CellKey identity** — `(well, fov, timepoint, nucleus_id)` with one
   canonical normalisation chain. Every site that joins CSV-row data to
   image-derived data builds keys through `CellKey.from_row` /
   `CellKey.from_parsed` / `cell_keys_for_dataframe`.

2. **Filename parse/build** — `parse_image_filename` and
   `build_image_filename` are exact inverses driven by a
   `PipelineSchema`. The schema is loaded once from `pipeline_info.json`
   via `load_schema(...)`; every parser/builder takes it as an argument,
   so there are no parallel regex fallbacks or hardcoded indices.

3. **Suffix/role catalog** — `ROLE_CATALOG` declares the suffix, output
   extensions, channel-scoping, and precedence for each role
   (`fluor`/`tophat`/`mask`/`overlay`/`smfish`). `classify_member`
   (read side) and `build_processed_output_path` (write side) both
   consume it instead of duplicating suffix regexes or hardcoding
   suffix strings inline.

This module is stdlib + pandas only — no PySide6 — so the pipeline
(`process_microscopy.py`) can import it without violating the layering
contract in ARCHITECTURE §6.2.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any
from collections.abc import Mapping

from util.timepoint import parse_hours as _parse_hours
from util.well_token import canonical_well_label

# pandas is imported lazily inside the Series-level helpers so the
# pipeline (process_microscopy.py) can import this module without
# pulling in pandas as a transitive dependency. The cell-key and
# filename-parsing primitives all work without pandas.
if TYPE_CHECKING:
    import pandas as pd  # noqa: F401


# ── Suffix / role catalog ────────────────────────────────────────────────


class Role(str, Enum):
    """Canonical image roles. Values match the legacy ``kind`` strings
    so existing call sites that branch on ``kind == "smfish"`` keep
    working when given ``role.value``."""

    FLUOR_RAW = "fluor"
    FLUOR_TOPHAT = "tophat"
    MASK = "mask"
    OVERLAY = "overlay"
    SMFISH = "smfish"
    PHASE = "phase"
    MONTAGE = "montage"


@dataclass(frozen=True)
class RoleSpec:
    role: Role
    suffix: str                           # "", "_tophat", "_labels", "_overlay", "_smfish"
    output_exts: tuple[str, ...]          # canonical write ext first
    accept_exts: tuple[str, ...]          # additional read-side exts
    is_channel_scoped: bool               # accepts "_tophat_<channel>" form
    precedence: int                       # lower wins in resolve_channel_frame_refs
    # Whether the suffix may be recognised on its own, without a channel token
    # after it. False for a suffix that is also a plausible *channel name*: a
    # dataset whose last schema slot is a channel called "phase" produces
    # "A01_1_phase.tif", which is indistinguishable from a bare phase-role
    # output of well A01 field 1. Only the channel-scoped spelling
    # ("_phase_<channel>") is unambiguous, so only that one is matched.
    match_bare_suffix: bool = True

    @property
    def all_exts(self) -> tuple[str, ...]:
        return self.output_exts + tuple(e for e in self.accept_exts if e not in self.output_exts)


ROLE_CATALOG: Mapping[Role, RoleSpec] = {
    Role.FLUOR_RAW: RoleSpec(
        role=Role.FLUOR_RAW, suffix="",
        output_exts=(".tif", ".tiff"),
        accept_exts=(),
        is_channel_scoped=False, precedence=90,
    ),
    Role.FLUOR_TOPHAT: RoleSpec(
        role=Role.FLUOR_TOPHAT, suffix="_tophat",
        output_exts=(".tif", ".tiff"),
        accept_exts=(),
        is_channel_scoped=True, precedence=40,
    ),
    Role.MASK: RoleSpec(
        role=Role.MASK, suffix="_labels",
        output_exts=(".tif", ".tiff"),
        accept_exts=(".png",),
        is_channel_scoped=False, precedence=10,
    ),
    Role.OVERLAY: RoleSpec(
        role=Role.OVERLAY, suffix="_overlay",
        output_exts=(".png",),
        accept_exts=(".jpg", ".jpeg", ".tif", ".tiff"),
        is_channel_scoped=False, precedence=20,
    ),
    Role.SMFISH: RoleSpec(
        role=Role.SMFISH, suffix="_smfish",
        output_exts=(".tif", ".tiff"),
        accept_exts=(),
        is_channel_scoped=True, precedence=30,
    ),
    # Phase / brightfield channel designated as the label-free segmentation
    # input (cellpose / classical). Channel-scoped like smFISH; any processed
    # phase output carries a "_phase" suffix.
    # The downsampled, blended phase montage of one nanowell (well, timepoint): for looking, never measured.
    Role.MONTAGE: RoleSpec(
        role=Role.MONTAGE, suffix="_montage",
        output_exts=(".png",),
        accept_exts=(),
        is_channel_scoped=False, precedence=5,
    ),
    Role.PHASE: RoleSpec(
        role=Role.PHASE, suffix="_phase",
        output_exts=(".tif", ".tiff"),
        accept_exts=(),
        is_channel_scoped=True, precedence=35,
        match_bare_suffix=False,
    ),
}


# Every extension any role accepts, longest first so ".tiff" is tried before
# ".tif". Used to strip a trailing extension without ``Path(...).stem``, which
# would also eat a dot that belongs to a field token.
_ALL_KNOWN_EXTS: tuple[str, ...] = tuple(sorted(
    {e.lower() for spec in ROLE_CATALOG.values() for e in spec.all_exts},
    key=len, reverse=True,
))


def role_for_kind(kind: str) -> Role | None:
    """Map legacy ``kind`` strings (``"fluor_raw"``, ``"fluor_processed"``,
    ``"tophat"``, …) to ``Role``. Returns ``None`` if not recognised."""
    if not kind:
        return None
    aliases = {
        "fluor": Role.FLUOR_RAW,
        "fluor_raw": Role.FLUOR_RAW,
        "fluor_processed": Role.FLUOR_TOPHAT,
        "tophat": Role.FLUOR_TOPHAT,
        "mask": Role.MASK,
        "overlay": Role.OVERLAY,
        "smfish": Role.SMFISH,
        "phase": Role.PHASE,
        "montage": Role.MONTAGE,
    }
    return aliases.get(str(kind).strip().lower())


def role_output_filename(
    base_stem: str, role: Role, *, channel: str = "", ext: str = "",
) -> str:
    """Build the canonical output filename for *base_stem* + *role*.

    Channel-scoped roles include the channel token (lower-cased) in the
    suffix iff *channel* is provided. The extension defaults to the
    role's first ``output_exts`` entry (``.tif`` for fluor-style roles,
    ``.png`` for overlays)."""
    spec = ROLE_CATALOG[role]
    if not ext:
        ext = spec.output_exts[0] if spec.output_exts else ""
    if not ext.startswith(".") and ext:
        ext = "." + ext
    channel_norm = str(channel or "").strip().lower()
    suffix = spec.suffix
    if spec.is_channel_scoped and channel_norm:
        suffix = f"{spec.suffix}_{channel_norm}"
    return f"{base_stem}{suffix}{ext}"


def classify_filename_role(
    name: str, *, fluor_token: str = "",
) -> tuple[Role | None, str]:
    """Strip the longest matching role suffix from *name* and return
    ``(role, stem_without_role_suffix)``. Channel-scoped variants are
    tried before the bare suffix when *fluor_token* is supplied.

    Returns ``(None, stem)`` for files whose name carries no recognised
    role suffix — those are raw fluor images (``Role.FLUOR_RAW``) by
    convention, but callers may want to validate against a channel
    token before classifying that way.

    The returned stem is the name with the role suffix *and* its extension
    removed, and nothing else. It is deliberately not passed through
    ``Path(...).stem`` a second time: the suffix match already consumed the
    extension, so a further ``.stem`` would truncate at the last dot left in
    the *field* text — and schema tokens legitimately contain dots
    (``1.5h``). That truncation turned ``A1_f1_1.5h_w2_labels.tif`` into the
    stem ``A1_f1_1``, which both lost the frame its own mask belonged to and
    collided with the genuine ``1h``/``T01`` key on a first-hit-wins lookup."""
    p = Path(str(name or "").strip())
    if not p.name:
        return None, ""
    lower = p.name.lower()
    fluor_norm = str(fluor_token or "").strip().lower()

    # Try roles in precedence order, then within a role: channel-scoped
    # variants first (so "_smfish_w3cy5.tif" matches SMFISH not FLUOR_RAW).
    ordered = sorted(
        (r for r in ROLE_CATALOG.values() if r.suffix),
        key=lambda r: r.precedence,
    )
    for spec in ordered:
        for ext in spec.all_exts:
            if spec.is_channel_scoped and fluor_norm:
                channel_suffix = f"{spec.suffix}_{fluor_norm}{ext}".lower()
                if lower.endswith(channel_suffix):
                    return spec.role, p.name[: -len(channel_suffix)]
            if not spec.match_bare_suffix:
                continue
            bare = f"{spec.suffix}{ext}".lower()
            if lower.endswith(bare):
                return spec.role, p.name[: -len(bare)]
    return None, _strip_known_ext(p.name)


def _known_ext(name: str) -> str:
    """The trailing image extension of *name*, or ``""`` if it has none."""
    lower = name.lower()
    for ext in _ALL_KNOWN_EXTS:
        if lower.endswith(ext):
            return name[-len(ext):]
    return ""


def _strip_known_ext(name: str) -> str:
    """Drop a trailing image extension from *name*, leaving dots inside the
    field text alone.

    ``Path(name).stem`` cannot be used for this: it splits at the last dot
    whether or not what follows is an extension, so an unsuffixed
    ``A1_f1_1.5h_w2.tif`` would come back as ``A1_f1_1.5h_w2`` (correct) but
    an extensionless ``A1_f1_1.5h_w2`` would come back as ``A1_f1_1``."""
    lower = name.lower()
    for ext in _ALL_KNOWN_EXTS:
        if lower.endswith(ext):
            return name[: -len(ext)]
    return name


# ── Pipeline schema ──────────────────────────────────────────────────────


_DEFAULT_FIELDS: tuple[str, ...] = ("experiment", "channel", "well", "fov", "timepoint")


@dataclass(frozen=True)
class PipelineSchema:
    """Authoritative description of how filenames decompose into fields.

    Loaded once from ``pipeline_info.json`` via :func:`load_schema`; every
    parser and builder takes a ``PipelineSchema`` argument. Single-FOV
    pipelines are modelled by ``has_fov=False`` rather than a special-case
    extractor that synthesises ``"1"`` — the empty-FOV-to-``"1"``
    convention is then enforced uniformly by :func:`normalize_fov`."""

    fields: tuple[str, ...] = _DEFAULT_FIELDS
    sep: str = "_"
    channels: tuple[str, ...] = ()

    @property
    def well_idx(self) -> int | None:
        return self._index_of("well")

    @property
    def channel_idx(self) -> int | None:
        return self._index_of("channel")

    @property
    def fov_idx(self) -> int | None:
        return self._index_of("fov")

    @property
    def tp_idx(self) -> int | None:
        return self._index_of("timepoint")

    @property
    def z_idx(self) -> int | None:
        return self._index_of("z")

    @property
    def has_fov(self) -> bool:
        return self.fov_idx is not None

    def _index_of(self, name: str) -> int | None:
        for i, f in enumerate(self.fields):
            if f == name:
                return i
        return None


def load_schema(pipeline_info: Mapping[str, Any] | None) -> PipelineSchema:
    """Build a :class:`PipelineSchema` from ``pipeline_info.json`` contents.

    Accepts both the ``schema_fields`` list and the legacy ``schema``
    colon-separated string; falls back to the 5-slot default when the
    info is missing or empty so callers always get a usable schema."""
    if not pipeline_info:
        return PipelineSchema()
    sep = str(pipeline_info.get("separator", "_")) or "_"
    fields_raw = pipeline_info.get("schema_fields", []) or []
    fields = tuple(str(f).strip() for f in fields_raw if str(f).strip())
    if not fields:
        legacy = str(pipeline_info.get("schema", "")).strip()
        if legacy:
            fields = tuple(f.strip() for f in legacy.split(":") if f.strip())
    if not fields:
        fov_idx = pipeline_info.get("fov_index")
        tp_idx = pipeline_info.get("tp_index")
        if isinstance(fov_idx, int) and isinstance(tp_idx, int) and fov_idx >= 0 and tp_idx >= 0:
            # Build a minimal field list from explicit indices — used by
            # legacy callers that wrote only the indices.
            max_idx = max(fov_idx, tp_idx)
            placeholder = ["ignore"] * (max_idx + 1)
            placeholder[fov_idx] = "fov"
            placeholder[tp_idx] = "timepoint"
            fields = tuple(placeholder)
        elif isinstance(tp_idx, int) and tp_idx >= 0:
            # Single-FOV legacy: only tp_idx provided.
            placeholder = ["ignore"] * (tp_idx + 1)
            placeholder[tp_idx] = "timepoint"
            fields = tuple(placeholder)
        else:
            fields = _DEFAULT_FIELDS
    channels_raw = pipeline_info.get("smfish_tokens") or pipeline_info.get("channels") or ()
    channels = tuple(str(c).strip().lower() for c in channels_raw if str(c).strip())
    return PipelineSchema(fields=fields, sep=sep, channels=channels)


DEFAULT_SCHEMA = PipelineSchema()


# ── Normalisation primitives (canonical names — all other sites re-export) ──


_NUMERIC_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def raw_token(value: Any) -> str:
    """Stringify *value* for normalisation, treating only ``None`` as absent.

    The obvious ``str(value or "")`` is wrong here and was wrong for a long
    time: ``0`` and ``0.0`` are falsy, so a numeric baseline timepoint of ``0``
    — the first column of most time courses — stringified to ``""`` and every
    normaliser below then reported the token as missing. Identity tokens arrive
    both as combo text (``"0"``, truthy) and as pandas values off a CSV column
    (``0.0``, falsy), so the two sides disagreed at exactly ``t=0`` and nowhere
    else. ``None`` is the only value that genuinely means "no token".
    """
    return "" if value is None else str(value)


# Private spelling kept for the call sites inside this module; the public name
# is what other modules import, so there is one implementation of "stringify a
# token without treating 0 as absent".
_raw_token = raw_token


def normalize_well(value: Any) -> str:
    """Canonical 96-well token: ``"a1"`` → ``"A01"``. Returns the
    stripped upper-cased input when the value isn't a valid 96-well
    position so opaque well labels survive."""
    raw = _raw_token(value).strip()
    if not raw:
        return ""
    canonical = canonical_well_label(raw)
    if canonical is not None:
        return canonical
    return raw.upper()


def normalize_fov(value: Any) -> str:
    """Canonical FOV token. Empty/``"-1"`` → ``"1"`` (single-FOV
    convention shared with :func:`load_well_csv`); purely-numeric tokens
    have leading zeros stripped (``"001"`` → ``"1"``); other tokens
    pass through stripped."""
    raw = _raw_token(value).strip()
    if raw in ("", "-1"):
        return "1"
    if _NUMERIC_RE.match(raw):
        try:
            return str(int(float(raw)))
        except (TypeError, ValueError):
            return raw
    return raw


def normalize_fov_series(fov):
    """Vectorised :func:`normalize_fov` for a pandas Series. Lazy
    pandas import so this module stays usable for the pipeline (which
    doesn't ship pandas). Used by :func:`load_well_csv` so every CSV
    that flows through the loader arrives with the same FOV convention
    the smFISH writer applies."""
    import pandas as pd  # noqa: F401  (lazy — see module docstring)
    s = fov.astype(str).str.strip()
    # Cheap path: only the empty/-1 sentinel mapping; numeric strip
    # is applied row-wise only when needed to keep this O(n) on the
    # large path.
    s = s.where(~s.isin({"", "-1"}), "1")
    needs_numeric = s.str.match(r"^-?\d+(?:\.\d+)?$", na=False) & ~s.isin({"1"})
    if needs_numeric.any():
        def _strip(v: str) -> str:
            try:
                return str(int(float(v)))
            except (TypeError, ValueError):
                return v
        s = s.where(~needs_numeric, s[needs_numeric].map(_strip))
    return s


# Re-export the timepoint-hours parser from the pipeline so this module
# is the one place callers look up time-format handling.
def parse_timepoint_hours(value: Any) -> float | None:
    """Parse a timepoint token into fractional hours; ``None`` for an opaque
    label. The viewer's name for :func:`util.timepoint.parse_hours`, kept
    because :func:`normalize_tp`, :func:`tp_hours` and a dozen call sites are
    written against it."""
    return _parse_hours(value)


def normalize_tp(value: Any) -> str:
    """Canonical timepoint key form. Parseable forms (``T01`` / ``24h``
    / ``1.0`` / bare numeric) collapse to ``f"{hours:g}"``; opaque
    labels (``"treated_arm_2"``) pass through stripped. Used by every
    site that compares timepoint identity."""
    raw = _raw_token(value).strip()
    if not raw:
        return ""
    hours = parse_timepoint_hours(raw)
    if hours is None:
        return raw
    return f"{hours:g}"


def tp_hours(value: Any) -> float | None:
    """Optional numeric companion to :func:`normalize_tp` for arithmetic
    or sorting. Returns ``None`` for opaque labels."""
    return parse_timepoint_hours(value)


def normalize_nucleus_id(value: Any) -> str:
    """Canonical nucleus-ID form. Per user-confirmed convention nids are
    always integers; any ``.0`` is a pandas float-string artefact, so
    ``"1.0"`` → ``"1"`` uniformly. Non-numeric IDs pass through
    stripped."""
    raw = _raw_token(value).strip()
    if not raw:
        return ""
    if _NUMERIC_RE.match(raw):
        try:
            return str(int(float(raw)))
        except (TypeError, ValueError):
            return raw
    return raw


# ── Filename parse/build ─────────────────────────────────────────────────


@dataclass(frozen=True)
class ParsedName:
    """Decomposition of an image filename. The raw tokens live in
    :attr:`fields` keyed by schema field name; the convenience
    properties apply the canonical normalisation."""

    stem: str
    schema: PipelineSchema
    fields: Mapping[str, str]
    role: Role | None
    channel: str
    ext: str

    @property
    def well(self) -> str:
        return normalize_well(self.fields.get("well", ""))

    @property
    def fov(self) -> str:
        # When the schema lacks a fov field, normalize_fov("") → "1"
        # (single-FOV convention), so callers never see an empty FOV.
        return normalize_fov(self.fields.get("fov", ""))

    @property
    def tp(self) -> str:
        return normalize_tp(self.fields.get("timepoint", ""))


def parse_image_filename(
    name: str, *, schema: PipelineSchema, fluor_token: str = "",
) -> ParsedName:
    """Parse an image filename or zip member name into a
    :class:`ParsedName`.

    Splits the (possibly suffixed) stem on ``schema.sep`` and indexes
    via ``schema.fields``. Strips the longest matching role suffix
    first (channel-scoped variants tried before the bare form), so
    ``A02_w2Turq_T01_smfish.tif`` parses as
    ``(role=SMFISH, channel="w2turq", fields={"well":"A02","timepoint":"T01"})``
    on a single-FOV schema."""
    p = Path(str(name or "").strip())
    # Not ``p.suffix``: that splits at the last dot whatever follows it, so a
    # member with no extension whose fields carry a dot ("A1_f1_1.5h_w2")
    # would report an "extension" of ".5h_w2".
    ext = _known_ext(p.name)
    role, stripped_stem = classify_filename_role(p.name, fluor_token=fluor_token)
    parts = stripped_stem.split(schema.sep)
    fields = {
        field: (parts[i] if i < len(parts) and field != "ignore" else "")
        for i, field in enumerate(schema.fields)
    }
    # Channel: take the schema's channel slot if present, else fall back
    # to the fluor_token caller supplied (for role-scoped channel reads).
    channel = str(fields.get("channel", "") or "").strip().lower()
    if not channel:
        channel = str(fluor_token or "").strip().lower()
    return ParsedName(
        stem=stripped_stem, schema=schema, fields=fields,
        role=role, channel=channel, ext=ext,
    )


def build_image_filename(
    *,
    fields: Mapping[str, str],
    schema: PipelineSchema,
    role: Role | None = None,
    channel: str = "",
    ext: str = "",
) -> str:
    """Inverse of :func:`parse_image_filename` (for the parts that
    round-trip cleanly). Returns the on-disk filename for the given
    field values + role. Empty schema slots are emitted as empty
    tokens (preserves separator positions); callers that want them
    omitted should drop those fields before calling."""
    parts: list[str] = []
    for f in schema.fields:
        if f == "ignore":
            parts.append("")
            continue
        parts.append(str(fields.get(f, "") or ""))
    base_stem = schema.sep.join(parts)
    if role is None:
        # Bare filename — caller decides the extension.
        return f"{base_stem}{ext}" if ext else base_stem
    return role_output_filename(base_stem, role, channel=channel, ext=ext)


# ── CellKey ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CellKey:
    """Canonical identity for a single cell row.

    The four-tuple every lookup site uses; built via
    :meth:`from_row` (CSV side) or :meth:`from_parsed` (filename side)
    so the read and write paths can never disagree on normalisation."""

    well: str
    fov: str
    tp: str
    nid: str

    def as_tuple(self) -> tuple[str, str, str, str]:
        return (self.well, self.fov, self.tp, self.nid)

    @classmethod
    def from_row(
        cls,
        row: Mapping[str, Any],
        *,
        well: str | None = None,
    ) -> CellKey:
        """Build a :class:`CellKey` from one CSV row. Honours all the
        column-name aliases seen in real datasets (``FOV``/``fov``,
        ``tp``/``timepoint``/``time``/``time_h``/``timepoint_hours``,
        ``nucleus_id``/``nucleusId``/``nucleusID``)."""
        def _pick(*names: str) -> Any:
            for n in names:
                if n in row:
                    return row[n]
            lowered = {str(k).lower(): v for k, v in row.items()}
            for n in names:
                if n.lower() in lowered:
                    return lowered[n.lower()]
            return ""
        well_raw = well if well is not None else _pick("well", "Well")
        return cls(
            well=normalize_well(well_raw),
            fov=normalize_fov(_pick("fov", "FOV")),
            tp=normalize_tp(_pick(
                "timepoint", "tp", "time", "time_h", "timepoint_hours",
            )),
            nid=normalize_nucleus_id(_pick(
                "nucleus_id", "nucleus id", "nucleusId", "nucleusID",
            )),
        )

    @classmethod
    def from_parsed(
        cls,
        parsed: ParsedName,
        *,
        well: str | None = None,
        nid: Any = "",
    ) -> CellKey:
        """Build a :class:`CellKey` from a :class:`ParsedName` (the
        result of :func:`parse_image_filename`) plus an externally-
        supplied nucleus ID. *well* overrides the parsed well field
        when supplied (e.g. when iterating wells from a higher level)."""
        well_token = well if well is not None else parsed.fields.get("well", "")
        return cls(
            well=normalize_well(well_token),
            fov=parsed.fov,
            tp=parsed.tp,
            nid=normalize_nucleus_id(nid),
        )


#: The spellings :func:`resolve_identity_column` accepts for each identity
#: column, in preference order and matched case-insensitively. Named once so
#: every reader that must carry these columns — ``review/data/narrow_rows.py``
#: reads only the columns it is told to — takes them from here: a spelling
#: missing there drops the column, and the curation keys and crop scope built
#: from it then match nothing, which lets excluded cells back in.
WELL_COLUMN_NAMES = ("well", "Well")
FOV_COLUMN_NAMES = ("fov", "FOV")
TIMEPOINT_COLUMN_NAMES = ("timepoint", "tp", "time", "time_h", "timepoint_hours")
NUCLEUS_ID_COLUMN_NAMES = ("nucleus_id", "nucleus id", "nucleusId", "nucleusID")
IDENTITY_COLUMN_NAMES = (*WELL_COLUMN_NAMES, *FOV_COLUMN_NAMES, *TIMEPOINT_COLUMN_NAMES, *NUCLEUS_ID_COLUMN_NAMES)


def resolve_identity_column(df, *names: str) -> str | None:
    """The first of *names* present in ``df.columns``, case-insensitively.

    The one column-resolution rule the identity helpers share, so a caller that
    only needs the frame tokens (:func:`frame_token_series`) and a caller that
    needs whole keys (:func:`cell_keys_for_dataframe`) cannot end up reading
    different columns off the same CSV.
    """
    lowered = {str(c).lower(): c for c in df.columns}
    for n in names:
        if n in df.columns:
            return n
        if n.lower() in lowered:
            return lowered[n.lower()]
    return None


def cell_row_mask(rows, fov: Any, timepoint: Any, nucleus_id: Any) -> pd.Series | None:
    """Boolean ``Series`` over *rows* marking the cell ``(fov, timepoint, nucleus_id)``, ``None`` when *rows* has no nucleus-id
    column. The one rule a caller that looks one cell up in a well's table uses (Tracking's ``track_of``, the Cell Inspector's
    row): the field is compared normalised (:func:`normalize_fov`, so an address's ``"001"`` is the table's ``"1"`` and a table
    with no field column is the single field ``"1"``), the timepoint normalised too (:func:`normalize_tp`, so ``"24h"``,
    ``"24.0"`` and ``"24"`` are one timepoint), and the id as a number. A table with no timepoint column is not narrowed by
    timepoint; a caller that needs one checks :func:`resolve_identity_column` itself."""
    import pandas as pd

    from domain.text_columns import text_column

    id_column = resolve_identity_column(rows, *NUCLEUS_ID_COLUMN_NAMES)
    if id_column is None:
        return None
    wanted = pd.to_numeric(pd.Series([nucleus_id]), errors="coerce").iloc[0]
    keep = pd.to_numeric(rows[id_column], errors="coerce") == wanted
    tp_column = resolve_identity_column(rows, "timepoint")
    if tp_column is not None:
        keep &= text_column(rows, tp_column).map(normalize_tp) == normalize_tp(timepoint)
    fov_column = resolve_identity_column(rows, *FOV_COLUMN_NAMES)
    keep &= text_column(rows, fov_column or "fov").map(normalize_fov) == normalize_fov(fov)
    return keep


def frame_token_series(df):
    """Normalised ``(fov, tp)`` token ``Series`` pair aligned with ``df.index``.

    The frame half of :func:`cell_keys_for_dataframe`, without the per-row
    :class:`CellKey` construction — which is the dominant cost of that function
    and is pure waste for a caller that only has to decide *which frame a row
    belongs to* (the crop scope, for one). Both series are the canonical token
    forms, so they compare directly against a combo's normalised text.

    A frame with no FOV column reads as ``"1"`` (the single-FOV convention);
    one with no timepoint column reads as ``""``, which matches no timepoint
    the pickers offer — a caller filtering on timepoints must decide what that
    means for it rather than assume a match. Lazy pandas import.
    """
    import pandas as pd

    from domain.text_columns import as_text
    if df is None or df.empty:
        empty = pd.Series([], dtype=object)
        return empty, empty
    fov_col = resolve_identity_column(df, *FOV_COLUMN_NAMES)
    tp_col = resolve_identity_column(df, *TIMEPOINT_COLUMN_NAMES)
    fov_n = (map_distinct(as_text(df[fov_col]), normalize_fov_series)
             if fov_col else
             pd.Series(["1"] * len(df), index=df.index))
    tp_raw = (as_text(df[tp_col])
              if tp_col else
              pd.Series([""] * len(df), index=df.index))
    return fov_n, map_distinct(tp_raw, lambda u: u.map(normalize_tp))


def map_distinct(series, transform):
    """``transform(series)``, computed over the distinct values and spread back.

    *transform* takes a ``Series`` and returns one aligned with it, and must be a
    pure per-value function — every normaliser in this module is. A well's frame
    columns hold a handful of distinct labels across up to a million rows, so
    normalising each label once instead of each row is the difference between
    milliseconds and seconds: ``normalize_tp`` per row cost ~0.7 s on a 230k-row
    well, on the UI thread, every time a hover readout asked which frame a row
    belongs to. A series with missing values goes through *transform* whole, so
    the result is the same object a per-row call would have produced.
    """
    import pandas as pd

    codes, uniques = pd.factorize(series, sort=False)
    if len(codes) == 0 or (codes < 0).any():
        return transform(series)
    mapped = transform(pd.Series(uniques, dtype=object)).to_numpy(dtype=object)
    return pd.Series(mapped[codes], index=series.index, dtype=object)


def cell_keys_for_dataframe(
    df,
    *,
    default_well: str | None = None,
):
    """Vectorised :meth:`CellKey.from_row`. Returns a pandas ``Series``
    of :class:`CellKey` aligned with ``df.index``. Used by the smFISH
    writer and Review-Image's CSV-row lookup so both sides build keys
    from the same constructor. Lazy pandas import."""
    import pandas as pd

    from domain.text_columns import as_text
    if df is None or df.empty:
        return pd.Series([], dtype=object)

    def _resolve_col(*names: str) -> str | None:
        return resolve_identity_column(df, *names)

    well_col = _resolve_col(*WELL_COLUMN_NAMES)
    nid_col = _resolve_col(*NUCLEUS_ID_COLUMN_NAMES)

    if well_col is not None:
        well_series = as_text(df[well_col])
        if default_well is not None:
            well_series = well_series.where(well_series != "", str(default_well))
    elif default_well is not None:
        well_series = pd.Series([str(default_well)] * len(df), index=df.index)
    else:
        well_series = pd.Series([""] * len(df), index=df.index)

    well_n = map_distinct(well_series, lambda u: u.map(normalize_well))
    fov_n, tp_n = frame_token_series(df)
    nid_n = nucleus_id_series(df[nid_col] if nid_col else None, df.index)

    return pd.Series(
        [CellKey(w, f, t, n) for w, f, t, n in zip(well_n, fov_n, tp_n, nid_n)],
        index=df.index,
    )


def nucleus_id_series(column, index):
    """``normalize_nucleus_id`` of every value of a nucleus-id *column*, as a string ``Series``.

    Every id in a well is distinct, so :func:`map_distinct` saves nothing here
    and the per-value normalisation was one Python call per cell — seconds for a
    million-cell well, paid on every read of a well with manual exclusions (the
    curation projector keys on these) and by every per-frame image lookup. A
    numeric column, which is what the pipeline writes, is converted in bulk
    instead: an integer is its own decimal string, and a float that holds an
    integer below 1e15 reads as ``"<n>.0"`` and normalises to ``"<n>"``. A
    missing value is ``""``, as ``as_text`` makes it. Anything else — text, a
    fractional or huge float — takes the per-value path, so the answer is
    always :func:`normalize_nucleus_id`'s. *column* ``None`` (no id column)
    gives ``""`` for every row of *index*.
    """
    import numpy as np
    import pandas as pd

    from domain.text_columns import as_text
    if column is None:
        return pd.Series([""] * len(index), index=index, dtype=object)
    dtype = column.dtype
    if pd.api.types.is_numeric_dtype(dtype) and not pd.api.types.is_bool_dtype(dtype):
        values = column.to_numpy(dtype=float, na_value=np.nan)
        missing = np.isnan(values)
        present = values[~missing]
        whole = present.size == 0 or bool(
            np.all(np.isfinite(present)) and np.all(np.abs(present) < 1e15)
            and np.all(present == np.trunc(present)))
        if pd.api.types.is_integer_dtype(dtype) or whole:
            out = np.full(len(values), "", dtype=object)
            out[~missing] = list(map(str, present.astype(np.int64).tolist()))
            return pd.Series(out, index=index, dtype=object)
    return as_text(column).map(normalize_nucleus_id)


def cell_key_tuples_for_dataframe(df) -> pd.Series | None:
    """``(fov, tp, nid)`` per row of *df*, or ``None`` when *df* carries no
    usable identifier columns.

    :func:`cell_keys_for_dataframe` without the well token, for the lookups that
    are already scoped to one well and key their maps on the 3-tuple: the manual
    curation projector (``data/curation.py``) and Review Image's own row lookups.
    Both sides go through the one normalisation chain here rather than each
    formatting a key its own way, which is what used to let the override side
    (``:g`` float format) and the smFISH writer side (bare strip) disagree about
    the same cell.
    """
    import pandas as pd

    if df is None or df.empty:
        return None
    # The same three normalisations ``cell_keys_for_dataframe`` applies, without
    # the well token these keys drop or a ``CellKey`` per row to unpack.
    fov_n, tp_n = frame_token_series(df)
    nid_col = resolve_identity_column(df, *NUCLEUS_ID_COLUMN_NAMES)
    nid_n = nucleus_id_series(df[nid_col] if nid_col else None, df.index)
    return pd.Series(list(zip(fov_n, tp_n, nid_n)), index=df.index)


# ── Back-compat helpers ──────────────────────────────────────────────────


def normalize_well_token(value: Any) -> str:
    """Alias for :func:`normalize_well`. Kept under the legacy name so
    the 10+ call sites that historically defined their own
    ``normalize_well_token`` can import this one without renaming."""
    return normalize_well(value)


def normalize_id(value: Any) -> str:
    """Strip + integer-normalise. Matches the legacy
    ``smfish.controller.normalize_id`` behaviour (digit-only tokens
    collapse leading zeros; non-digit tokens pass through). Prefer
    :func:`normalize_nucleus_id` or :func:`normalize_fov` /
    :func:`normalize_tp` for new code."""
    raw = _raw_token(value).strip()
    if raw.isdigit():
        return str(int(raw))
    return raw
