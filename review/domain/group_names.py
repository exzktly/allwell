"""The one naming of the groups a page draws, shared by every page that draws wells in groups.

``named_groups`` and ``well_names`` were the Nanowells controller's and moved here, bodies unchanged, when the
Tracking page needed the same names: a page of one removable feature may not import another, and the names must
read the same on both pages and in Batch Export. The Nanowells controller imports them back, so every caller and
test of ``nanowell.controller.named_groups`` is unchanged.
"""

from __future__ import annotations


def well_names(ctx, wells) -> dict:
    """``well -> what the page's figures call it``, for wells drawn side by side.

    Each well's label as every plot tab names it — ``selections_model.well_display_label``: the Well Labels tab's
    name, else the sample variables it holds (``HeLa · 10 µM``), else the well itself — so the page reads as the
    rest of Review does. Two wells drawn together under one label (replicates left unpooled) are told apart by
    their wells, ``HeLa · 10 µM (A01)``: here a label is also a key, and two panels or ticks reading the same with
    nothing to say which well each is would be a figure no one could check against the plate. A label alone is
    never given a well it does not need — ``sample_variables.label_for_well`` keeps tokens off ticks for the same
    reason, and already adds them to a partial description.
    """
    from collections import Counter

    from review.domain.selections_model import well_display_label

    labels = {w: str(well_display_label(ctx, w) or "").strip() or w for w in wells}
    shared = Counter(labels.values())
    return {w: _with_well(label, w) if shared[label] > 1 else label for w, label in labels.items()}


def _with_well(label: str, well: str) -> str:
    """*label* with *well* after it, unless the label is the well or already names it (a partial description)."""
    import re

    if label == well or re.search(rf"(?<![A-Za-z0-9]){re.escape(well)}(?![A-Za-z0-9])", label):
        return label
    return f"{label} ({well})"


def named_groups(ctx, sets, solo_wells) -> dict:
    """``display name -> wells`` from *sets* (``(replicate set, its wells to draw)``) and *solo_wells*.

    The one naming of the page's groups, shared with Batch Export's Nanowells mode so a saved figure names its
    groups as the page does. A set is named by ``replicate_display_label`` (its own name, or its wells' labels when
    the name is a generated ``Replicate 2``); a solo set (``ReplicateSet.solo``) and a lone well by
    :func:`well_names`, over all of them at once so two that share a label are told apart. Two groups still sharing
    a name would merge into one key and be pooled; the later one is told apart by its wells instead.
    """
    from review.domain.selections_model import replicate_display_label

    solo_sets = [members[0] for rset, members in sets if getattr(rset, "solo", False)]
    names = well_names(ctx, [*solo_sets, *solo_wells])
    groups: dict = {}
    for rset, members in sets:
        name = names[members[0]] if getattr(rset, "solo", False) else replicate_display_label(ctx, rset)
        groups[_untaken(name or getattr(rset, "name", ""), members, groups)] = members
    for well in solo_wells:
        groups[_untaken(names[well], [well], groups)] = [well]
    return groups


def _untaken(name: str, members, taken) -> str:
    """*name*, or — when another group already has it — *name* with its wells, so no two groups share a key."""
    if name not in taken:
        return name
    named = f"{name} [{', '.join(members[:3])}{'…' if len(members) > 3 else ''}]"
    k = 2
    while named in taken:
        named, k = f"{name} [{k}]", k + 1
    return named
