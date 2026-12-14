"""The filename-schema part of ``pipeline_info.json``: which field of a file name holds what.

Readers (the viewer, Validate & Repair, the importers) locate the well, channel, field and timepoint of a file by
these indices instead of re-parsing the schema string, and ``-1`` says the schema has no such field.
"""

from __future__ import annotations

__all__ = ["schema_index_block"]


def schema_index_block(filename_schema: str) -> dict:
    """``schema_fields`` and the four ``*_index`` entries for a ``:``-separated *filename_schema*."""
    fields = [f.strip() for f in filename_schema.split(":")]
    names = [("well", "well"), ("channel", "channel"), ("fov", "fov"), ("tp", "timepoint")]
    if "z" in fields:
        names.append(("z", "z"))    # only a schema that names z gains the entry, so every other sidecar is unchanged
    return {
        "schema_fields": fields,
        **{f"{name}_index": fields.index(token) if token in fields else -1 for name, token in names},
    }
