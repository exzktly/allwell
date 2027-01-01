"""The export groups as ``persistence.json`` keeps them (``export_groups``): their plain form, and the way back.

Owns the block's one shared slot, the reading of the per-mode slots written before it, and the in-memory document
(``ctx.runtime.batch_export.export_groups_doc``) with the one call that writes it to disk. Qt-free: a panel passes in its
groups, the replicate sets and well paths of the open dataset, and its ``ctx``.
"""

from __future__ import annotations

from review.domain.saved_shapes import export_group_lists
from review.domain.batch_models import BarGroup
from review.persistence.member_names import MARK
from util.well_token import canonical_well_label

#: The one slot in ``ctx.runtime.batch_export.export_groups_doc`` that every Batch Export mode reads and writes. Export
#: groups describe the dataset's conditions, not the plot type they happen to be drawn as.
SHARED_PERSIST_KEY = "groups"

#: The four per-mode slots written before the modes shared one. Read once, in this order, to seed the shared slot on a
#: document that predates it; never written. They are left in the document rather than deleted, so rolling the app back
#: finds them.
_LEGACY_PERSIST_KEYS = ("line", "bar", "scatter_cells", "scatter_agg")


def norm_well_token(tok: str) -> str:
    """Canonicalise a well token (``a1`` → ``A01``) for membership tests.

    Anything that is not a 96-well position comes back upper-cased but
    otherwise untouched, so it simply fails the membership test it is being
    prepared for rather than being coerced into a plausible-looking key.
    """
    return canonical_well_label(tok) or tok.strip().upper()


def serialize_groups(groups: list) -> list[dict]:
    """Plain-dict form of the export groups for persistence.json."""
    return [{
        "name": grp.name,
        "hidden": grp.hidden,
        "members": [rset.name for rset in grp.members],
        "solo_wells": list(grp.solo_wells),
        MARK: True,
    } for grp in groups]


def deserialize_groups(items, rep_sets: list, well_paths) -> list[BarGroup]:
    """Rebuild BarGroups from persisted dicts, matched to the live dataset.

    Group members are matched by replicate-set name against the currently
    loaded rep-sets, and solo wells are kept only when the token resolves to
    a loaded well — so a stale persisted set degrades gracefully rather than
    referencing wells/groups that no longer exist."""
    rep_by_name = {r.name: r for r in rep_sets}
    new_groups: list[BarGroup] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        grp = BarGroup(str(item.get("name", "Group")), hidden=bool(item.get("hidden", False)))
        members, solo_wells = export_group_lists(item)
        for rname in members:
            if rname in rep_by_name:
                grp.members.append(rep_by_name[rname])
        for raw_tok in solo_wells:
            tok = norm_well_token(str(raw_tok))
            if tok in well_paths:
                grp.solo_wells.append(tok)
        new_groups.append(grp)
    return new_groups


def groups_from_doc(doc, key: str, rep_sets: list, well_paths) -> list[BarGroup]:
    """The export groups *doc* holds under *key*.

    A document written before the modes shared a slot has no shared key and
    up to four per-mode ones. Those are merged, in
    :data:`_LEGACY_PERSIST_KEYS` order, de-duplicated by group name with the
    first occurrence winning — the common case being the same groups
    rebuilt in several modes, which collapses to exactly the one set the
    user meant. A union rather than picking one slot because the uncommon
    case is four genuinely different sets, and picking would silently
    delete three of them.

    Only when the shared key is absent. Once it exists it is the whole
    answer, so deleting a group cannot be undone by a legacy slot
    re-supplying it on the next load.
    """
    doc = doc or {}
    if key in doc:
        return deserialize_groups(doc.get(key), rep_sets, well_paths)
    merged: list = []
    seen: set[str] = set()
    for legacy in _LEGACY_PERSIST_KEYS:
        for item in doc.get(legacy) or []:
            name = str(item.get("name", "")) if isinstance(item, dict) else ""
            if name in seen:
                continue
            seen.add(name)
            merged.append(item)
    return deserialize_groups(merged, rep_sets, well_paths)


def store_groups(ctx, key: str, groups: list) -> None:
    """Mirror *groups* into the in-memory export-groups document.

    In memory only — the disk write is :func:`save_groups`, called when a batch export actually runs. Otherwise every
    well click / group selection would rewrite ``persistence.json`` in the (possibly iCloud-synced) data dir and hammer
    the OS file-provider sync daemon.
    """
    be = ctx.runtime.batch_export
    if be.export_groups_doc is None:
        be.export_groups_doc = {}
    be.export_groups_doc[key] = serialize_groups(groups)


def save_groups(ctx, key: str, groups: list) -> None:
    """Flush the export-group definitions to disk — called only when a batch export actually runs."""
    store_groups(ctx, key, groups)
    ctx.persistence.save("export_groups")
