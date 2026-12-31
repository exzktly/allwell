"""Shared image resolution helpers used by Review/Preview/Scatter/smFISH tabs.

This module is the canonical source for:
- filename suffix families (`raw`, `tophat`, `smfish`, `overlay`, `mask`)
- per-file kind classification
- per-frame kind precedence selection for `(fov, timepoint)` keys

`resolve_channel_frame_refs` is the high-level API for tabs/controllers to
obtain display-ready frame refs with deterministic reason codes.
"""

from __future__ import annotations

import re
from pathlib import Path
from dataclasses import dataclass
from collections.abc import Callable, Mapping
from util.well_token import canonical_well_label
from domain.image_identity import (
    ROLE_CATALOG,
    Role,
    classify_filename_role,
    raw_token,
)


def _suffixes_for_role(role: Role) -> tuple[str, ...]:
    """The suffix+extension forms a role's files can carry, as templates.

    Channel-scoped roles yield the bare form first and then the
    ``{channel}``-templated one, reproducing the order of the hand-written
    table this replaced. The order still matters to the consumers that build a
    regex alternation from it (``features/smfish/controller``,
    ``image_discovery._suffix_matcher``); ``classify_filename_kind`` no longer
    reads it at all, since it delegates to ``classify_filename_role``.

    A role whose bare suffix is ambiguous with a channel name
    (``match_bare_suffix=False``) contributes only its channel-scoped form."""
    spec = ROLE_CATALOG[role]
    if not spec.suffix:
        return ()
    bare = tuple(f"{spec.suffix}{ext}" for ext in spec.all_exts
                 if spec.match_bare_suffix)
    if not spec.is_channel_scoped:
        return bare
    scoped = tuple(f"{spec.suffix}_{{channel}}{ext}" for ext in spec.all_exts)
    return bare + scoped


# Derived from ``image_identity.ROLE_CATALOG`` rather than written out again:
# the catalog is the single source of truth for which suffix and extensions
# belong to a role, and a second hand-maintained copy is how the two sides
# drift (the copy here had no ``phase`` entry at all, so a processed phase
# image classified as a raw fluor frame).
OUTPUT_SUFFIXES: dict[str, tuple[str, ...]] = {
    "mask": _suffixes_for_role(Role.MASK),
    "overlay": _suffixes_for_role(Role.OVERLAY),
    "tophat": _suffixes_for_role(Role.FLUOR_TOPHAT),
    # Backwards-compatible alias for old callers.
    "fluor_processed": _suffixes_for_role(Role.FLUOR_TOPHAT),
    "fluor_raw": _suffixes_for_role(Role.FLUOR_RAW),
    "smfish": _suffixes_for_role(Role.SMFISH),
    "phase": _suffixes_for_role(Role.PHASE),
    "montage": _suffixes_for_role(Role.MONTAGE),
}


CANONICAL_SUFFIX_FAMILIES: tuple[str, ...] = (
    "fluor_raw",
    "tophat",
    "smfish",
    "overlay",
    "mask",
)


CHANNEL_FRAME_PRECEDENCE: tuple[str, ...] = (
    "smfish",
    "tophat",
    "fluor_raw",
    "overlay",
    "mask",
)


KIND_ALIASES: dict[str, str] = {
    "fluor_processed": "tophat",
}

# A well token embedded in free text: a row letter A–H and a column 1–12, with
# no adjacent letter or digit on either side.
#
# **The row letter is case-insensitive except for F.** A lowercase ``f`` followed
# by one or two digits is how this codebase spells a FIELD, not a well:
# ``pipeline/ome_explode`` writes ``{experiment}_{channel}_{well}_f{fov}_{tp}``,
# and the well in that same template comes from ``canonical_well_label``, which
# upper-cases. Matching ``f1`` as the well ``F01`` therefore made every plate
# using the standard convention answer "yes, this is well F01" for *every* well's
# first field — so selecting F01 in Review drew A01's image, F02 drew B02's, and
# a file naming no well at all (``sample_f3_t0.tif``) was claimed by F03. That is
# the same defect item 56 fixed, arriving through a different vocabulary.
#
# The cost is narrow and deliberate: a plate whose filenames spell a row-F well
# in lower case (``f01_GFP_…``) is no longer found by this free-text scan. Those
# names are genuinely ambiguous — ``f01`` is a valid spelling of both fields —
# and the two parsers above this one (the pipeline schema and the legacy 5-field
# regex) still read such a well by POSITION, which is not ambiguous at all.
# Legacy three-digit fields (``F001``) never matched and still do not.
_WELL_TOKEN_IN_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9])((?:[A-EGHa-egh]|F)(?:0?[1-9]|1[0-2]))(?![A-Za-z0-9])"
)


@dataclass(frozen=True)
class ResolvedFrameRef:
    """Resolved frame selection for a single `(fov, timepoint)` key."""

    key: tuple[str, str]
    kind: str
    ref: object | None
    reason: str


def output_suffixes_for_kind(output_kind: str, *, target_channel: str = "") -> tuple[str, ...]:
    """Return resolved suffixes for output kind, applying channel templates."""
    canonical_kind = KIND_ALIASES.get(output_kind, output_kind)
    raw = OUTPUT_SUFFIXES.get(canonical_kind, ())
    channel = str(target_channel or "").strip().lower()
    out: list[str] = []
    for suffix in raw:
        if "{channel}" in suffix:
            if not channel:
                continue
            out.append(suffix.format(channel=channel))
        else:
            out.append(suffix)
    return tuple(out)


_ROLE_TO_KIND: dict[Role, str] = {
    Role.MASK: "mask",
    Role.OVERLAY: "overlay",
    Role.SMFISH: "smfish",
    Role.PHASE: "phase",
    Role.MONTAGE: "montage",
    Role.FLUOR_TOPHAT: "tophat",
    Role.FLUOR_RAW: "fluor_raw",
}


def classify_filename_kind(name: str, *, fluor_token: str = "") -> tuple[str, str]:
    """Classify filename into canonical kind and return (kind, stem_without_kind_suffix).

    A thin legacy-vocabulary wrapper over
    :func:`image_identity.classify_filename_role`, which is the one
    implementation. It used to be a second, independently written classifier
    over a second copy of the suffix table; the two then disagreed about
    ``phase`` and shared a stem-truncation bug, and only one of them was ever
    described as the single source of truth."""
    role, stem = classify_filename_role(name, fluor_token=fluor_token)
    if role is None:
        return ("", "") if not stem and not str(name or "").strip() else ("fluor_raw", stem)
    return _ROLE_TO_KIND[role], stem


def normalize_numeric_token(value: object) -> str:
    """Normalize a numeric identity token (FOV, timepoint index) to a stable
    string, so ``"1"``, ``"01"`` and ``1.0`` all compare equal.

    Goes through :func:`image_identity.raw_token` rather than
    ``str(value or "")``: FOV and timepoint tokens are legitimately ``0``
    (``util.plate_grid.position_to_well_fov`` hands out 0-based FOV indices),
    and ``0`` is falsy, so the obvious spelling reported a real token as absent
    — which in :func:`review.data.frame_load.match_image_ref` turns an
    exact key into "match anything"."""
    raw = raw_token(value).strip()
    if not raw:
        return ""
    try:
        return f"{float(raw):g}"
    except Exception:
        return raw


def normalize_well_token(value: object) -> str:
    """Normalize well tokens so `A1` and `A01` are treated as identical."""
    raw = raw_token(value).strip()
    if not raw:
        return ""
    return canonical_well_label(raw) or raw.upper()


def find_well_subfolder_path(parent_dir: Path, well_token: object) -> Path | None:
    """Find matching well folder path under *parent_dir* for A1/A01 token forms."""
    normalized_target = normalize_well_token(well_token)
    if not normalized_target:
        return None

    requested = str(well_token or "").strip()
    if requested:
        direct = parent_dir / requested
        if direct.is_dir():
            return direct

    padded = parent_dir / normalized_target
    if padded.is_dir():
        return padded

    for entry in sorted(parent_dir.iterdir()):
        if entry.is_dir() and normalize_well_token(entry.name) == normalized_target:
            return entry
    return None


def well_token_matches_text(text: object, well_token: object) -> bool:
    """Return True if *text* contains a well token equal to *well_token*."""
    normalized_target = normalize_well_token(well_token)
    if not normalized_target:
        return False

    raw_text = str(text or "").strip()
    if not raw_text:
        return False

    matched_tokens = _WELL_TOKEN_IN_TEXT_RE.findall(raw_text)
    if matched_tokens:
        return any(normalize_well_token(tok) == normalized_target for tok in matched_tokens)

    # No delimited token anywhere in the text — fall back to a substring scan,
    # which is what rescues a name that glues the well to its neighbours
    # (``plateA01run.tif``).
    row = normalized_target[0]
    col = str(int(normalized_target[1:]))
    if row == "F":
        # Case-sensitive for row F, for exactly the reason the regex above is:
        # a lower-case ``f1`` / ``f01`` is this codebase's FIELD spelling, and a
        # case-insensitive substring scan claimed ``sample_f1_t0.tif`` for well
        # F01. Applying the rule in one branch and not the other would leave one
        # function holding two definitions of the same word.
        return any(v in raw_text for v in (normalized_target, f"{row}{col}"))
    variants = {normalized_target.lower(), f"{row}{col}".lower()}
    lowered = raw_text.lower()
    return any(v in lowered for v in variants)


def resolve_ref_by_fov_tp(
    refs: Mapping[tuple[str, str], object],
    *,
    fov_raw: str,
    tp_raw: str,
    norm_timepoint: Callable[[object], str],
) -> object | None:
    """Resolve image ref by exact key, then normalized key."""
    exact = refs.get((fov_raw, tp_raw))
    if exact is not None:
        return exact
    fov_norm = normalize_numeric_token(fov_raw)
    tp_norm = norm_timepoint(tp_raw)
    for (k_fov, k_tp), k_ref in refs.items():
        if normalize_numeric_token(k_fov) == fov_norm and norm_timepoint(k_tp) == tp_norm:
            return k_ref
    return None


def resolve_channel_frame_refs(
    *,
    refs_by_kind: Mapping[str, Mapping[tuple[str, str], object]],
    precedence: tuple[str, ...] = CHANNEL_FRAME_PRECEDENCE,
    expected_keys: set[tuple[str, str]] | None = None,
    logger=None,
    context: Mapping[str, object] | None = None,
) -> dict[tuple[str, str], ResolvedFrameRef]:
    """Resolve one canonical frame ref per `(fov, timepoint)` using precedence.

    Args:
        refs_by_kind: Mapping of canonical output kind -> per-key references.
        precedence: Kind ordering to evaluate for each key.
        expected_keys: Optional key set to include unresolved placeholders for.
        logger: Optional logger used for INFO/DEBUG diagnostics.
        context: Optional metadata (well/channel/paths/etc.) added to logs.

    Returns:
        Mapping from key -> `ResolvedFrameRef`, including reason codes:
        - `selected_first_preference`
        - `selected_fallback_preference`
        - `missing_all_candidates`
    """
    normalized_refs_by_kind: dict[str, Mapping[tuple[str, str], object]] = {}
    for in_kind, refs in refs_by_kind.items():
        canonical = KIND_ALIASES.get(in_kind, in_kind)
        if canonical in normalized_refs_by_kind:
            merged = dict(normalized_refs_by_kind[canonical])
            merged.update(refs)
            normalized_refs_by_kind[canonical] = merged
        else:
            normalized_refs_by_kind[canonical] = refs

    valid_precedence = tuple(
        KIND_ALIASES.get(kind, kind)
        for kind in precedence
        if KIND_ALIASES.get(kind, kind) in CANONICAL_SUFFIX_FAMILIES
    )
    if not valid_precedence:
        valid_precedence = CHANNEL_FRAME_PRECEDENCE

    if logger is not None:
        logger.info(
            "image_resolver context=%s precedence=%s",
            dict(context or {}),
            " > ".join(valid_precedence),
        )

    discovered: set[tuple[str, str]] = set(expected_keys or set())
    counts: dict[str, int] = {}
    for kind in CANONICAL_SUFFIX_FAMILIES:
        per_kind = normalized_refs_by_kind.get(kind, {})
        counts[kind] = len(per_kind)
        discovered.update(per_kind.keys())

    if logger is not None:
        logger.info(
            "image_resolver discovered counts: %s",
            ", ".join(f"{kind}={counts.get(kind, 0)}" for kind in CANONICAL_SUFFIX_FAMILIES),
        )

    resolved: dict[tuple[str, str], ResolvedFrameRef] = {}
    for key in sorted(discovered, key=lambda k: (str(k[0]), str(k[1]))):
        chosen_kind = ""
        chosen_ref: object | None = None
        for idx, kind in enumerate(valid_precedence):
            ref = normalized_refs_by_kind.get(kind, {}).get(key)
            if ref is None:
                continue
            chosen_kind = kind
            chosen_ref = ref
            reason = "selected_first_preference" if idx == 0 else "selected_fallback_preference"
            break
        else:
            reason = "missing_all_candidates"
            chosen_kind = "missing"

        resolved[key] = ResolvedFrameRef(
            key=key,
            kind=chosen_kind,
            ref=chosen_ref,
            reason=reason,
        )
        if logger is not None:
            logger.debug(
                "image_resolver decision key=%s kind=%s reason=%s",
                key,
                chosen_kind,
                reason,
            )

    return resolved


def schema_fields(pipeline_info: dict | None) -> list[str]:
    if not pipeline_info:
        return []
    fields = [
        str(f).strip()
        for f in (pipeline_info.get("schema_fields", []) or [])
        if str(f).strip()
    ]
    if fields:
        return fields
    schema = str(pipeline_info.get("schema", "")).strip()
    if not schema:
        return []
    return [f.strip() for f in schema.split(":") if f.strip()]
