"""Fields excluded by hand — the ``field_exclusions`` section of ``persistence.json``.

Written as a list of ``{"well", "fov", "timepoint", "reason", "at"}`` records,
read into ``ctx.state.dataset.field_exclusions`` keyed by ``(well, fov,
timepoint)``. The layer itself, and why a well with untrusted FOV labels is
never filtered, is :mod:`review.data.field_exclusions`. Cleared by the
*Curation* reset scope, beside the crop and the per-cell overrides, because it
is the same kind of decision: the user removing data by hand.

An absent section is no exclusions. A record that cannot be read is dropped and
logged rather than guessed at: an exclusion is a decision to remove data, and a
half-read one could remove the wrong field.
"""

from __future__ import annotations

import logging

from review.persistence import _doc

_logger = logging.getLogger("review")

SECTION = "field_exclusions"


def to_records(exclusions: dict) -> list[dict]:
    """The on-disk list, sorted so an unchanged set writes identical bytes."""
    out = []
    for (well, fov, tp), meta in sorted(exclusions.items()):
        meta = meta if isinstance(meta, dict) else {}
        out.append({"well": well, "fov": fov, "timepoint": tp,
                    "reason": str(meta.get("reason") or ""),
                    "at": str(meta.get("at") or "")})
    return out


def _usable(rec) -> bool:
    return isinstance(rec, dict) and bool(rec.get("well"))


def from_records(raw) -> dict:
    """The live map from the on-disk list; unreadable records are dropped."""
    out: dict[tuple[str, str, str], dict] = {}
    if not isinstance(raw, list):
        if raw is not None:
            _logger.warning("field_exclusions: section is not a list; ignored")
        return out
    for rec in raw:
        if not _usable(rec):
            _logger.warning("field_exclusions: unreadable record %r dropped", rec)
            continue
        key = (str(rec.get("well") or ""), str(rec.get("fov") or ""),
               str(rec.get("timepoint") or ""))
        out[key] = {"reason": str(rec.get("reason") or ""),
                    "at": str(rec.get("at") or "")}
    return out


def save_to_data_dir(ctx) -> None:
    exclusions = getattr(ctx.state.dataset, "field_exclusions", None) or {}
    _doc.set_section(ctx, SECTION, to_records(exclusions) or None)


def load_from_data_dir(ctx) -> bool | _doc.Dropped:
    """Hydrate the section. ``False`` when it is there and is not a list, so none of it can be read; how many records
    could not be used when some could not."""
    raw = _doc.get_section(ctx, SECTION)
    ctx.state.dataset.field_exclusions = from_records(raw)
    if not isinstance(raw, list):
        return raw is None
    bad = sum(not _usable(rec) for rec in raw)
    return _doc.Dropped(bad, len(raw)) if bad else True
