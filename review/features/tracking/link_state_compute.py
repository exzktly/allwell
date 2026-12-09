"""Which cells have no parent and which have no daughter, worked out from the effective link table.

Qt-free, reads no file. The track viewer and the editor outline a cell by what this says, and name the same state in words
(:data:`WORDS`), so a track that stops, starts from nothing or is isolated shows at a glance, and the reader never has to
trust a colour alone.

**What the words mean.** A cell's link points at its predecessor one timepoint of its own field earlier (``prev_timepoint``,
``prev_nucleus_id``). A cell has a *parent* when it has such a link, and a *daughter* when some cell of the same field
links back to it. A cell that merely continues is its predecessor's one daughter.

**A division has a state of its own** (:data:`DIVISION`, row U78). A division is two or more cells linking to one
predecessor: the predecessor (the mother, in the frame where she divides) and each of those cells (the daughters, in the
frame they appear) are in the division state, so a reader sees every division of a frame as readily as every problem. The
problem states win: a mother with no parent, or a daughter with no daughter of her own, is drawn in that problem state, since
what needs fixing is what a reader looks for first; the division is still read off the lineage and the inspector.

**The ends of the field are exempt, and they are the field's, not the screen's.** A cell of a field's first timepoint cannot
have a parent and a cell of its last cannot have a daughter, so neither is a defect. "First" and "last" are the first and
last timepoint listed for the field in the tracks record (``record["fields"][<fov>]["timepoints"]``), the same bounds
``pipeline.track_tables.derive_track_columns`` measures ``spans_movie`` against. They are never the first and last frame the
viewer happens to have loaded or the scrubber happens to show: a viewer showing frames 5 to 9 of a field that starts at 0
must still call a parentless cell at frame 5 a cell with no parent. A field the record lists no timepoints for falls back to
the first and last timepoint among the field's own link rows, which is what ``derive_track_columns`` does too.

The table passed in is the *effective* one (``WellTracks.links``, after corrections), so a cut that leaves a cell with no
daughter shows here at once, and a cell removed from tracking is simply absent.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

NEITHER = "linked"
NO_PARENT = "no_parent"
NO_DAUGHTER = "no_daughter"
BOTH = "no_parent_no_daughter"
DIVISION = "division"

#: Every state, in the order a legend lists them.
STATES = (NEITHER, NO_PARENT, NO_DAUGHTER, BOTH, DIVISION)

#: What each state is called, for a legend, a tooltip and a cell card.
WORDS = {
    NEITHER: "Linked",
    NO_PARENT: "No parent",
    NO_DAUGHTER: "No daughter",
    BOTH: "No parent, no daughter",
    DIVISION: "Division",
}

#: What each state means, for a tooltip, with the exemption said.
MEANINGS = {
    NEITHER: "The cell is linked to a cell in the timepoint before it and to one after it, or is at the field's first or "
             "last timepoint where there is none to link to.",
    NO_PARENT: "No cell in the timepoint before links to this one, and it is not at the field's first timepoint.",
    NO_DAUGHTER: "No cell in the timepoint after links to this one, and it is not at the field's last timepoint.",
    BOTH: "This cell is linked to nothing before it and nothing after it, and is at neither end of the field.",
    DIVISION: "This cell divides into two cells in the timepoint after it, or is one of the two cells a division gave. A "
              "cell with no parent or no daughter is shown in that state instead.",
}


def field_bounds(record: Mapping | None, links: pd.DataFrame | None = None) -> dict[str, tuple[str, str]]:
    """``{raw field token: (first timepoint, last timepoint)}`` of every field the record lists.

    A field whose record entry lists no timepoints takes its bounds from the rows *links* holds for it, in the record's
    own timepoint order when the record has one and in plain string order otherwise; a field with neither is absent.
    """
    out: dict[str, tuple[str, str]] = {}
    fields = (record or {}).get("fields") if isinstance(record, Mapping) else None
    for fov, entry in (fields.items() if isinstance(fields, Mapping) else ()):
        listed = entry.get("timepoints") if isinstance(entry, Mapping) else None
        if listed:
            out[str(fov)] = (str(listed[0]), str(listed[-1]))
    if links is not None and len(links):
        order = {str(t): i for i, t in enumerate((record or {}).get("timepoints") or ())} if isinstance(record, Mapping) else {}
        for fov, rows in links.groupby(links["fov"].astype(str), sort=False):
            if fov in out:
                continue
            tokens = sorted({str(t) for t in rows["timepoint"]}, key=lambda t: (order.get(t, len(order)), t))
            out[str(fov)] = (tokens[0], tokens[-1])
    return out


def link_states(links: pd.DataFrame, bounds: Mapping[str, tuple[str, str]]) -> pd.Series:
    """The state of every cell of *links*, as a string Series with *links*' own index.

    *links* needs ``fov``, ``timepoint``, ``nucleus_id``, ``prev_timepoint`` and ``prev_nucleus_id``; *bounds* is
    :func:`field_bounds`. A cell of a field *bounds* does not name is judged with no exemption at either end: not knowing
    where a field ends must never hide a cell that has no parent.
    """
    if not len(links):
        return pd.Series([], index=links.index, dtype="object")
    fov = links["fov"].astype(str)
    tp = links["timepoint"].astype(str)
    first = fov.map({k: v[0] for k, v in bounds.items()})
    last = fov.map({k: v[1] for k, v in bounds.items()})
    linked = links["prev_nucleus_id"].notna() & links["prev_timepoint"].notna()
    # A cell has a daughter when some row of its field names it as its predecessor.
    named = pd.MultiIndex.from_arrays([
        fov[linked], links.loc[linked, "prev_timepoint"].astype(str), links.loc[linked, "prev_nucleus_id"].astype("int64")])
    own = pd.MultiIndex.from_arrays([fov, tp, links["nucleus_id"].astype("int64")])
    has_daughter = own.isin(named)
    # A mother is named by two or more rows; a daughter is a row whose predecessor is a mother.
    counts = pd.Series(1, index=named).groupby(level=[0, 1, 2]).size() if len(named) else pd.Series([], dtype="int64")
    mothers = counts.index[counts.to_numpy() >= 2] if len(counts) else named[:0]
    is_mother = own.isin(mothers)
    is_daughter = np.zeros(len(links), dtype=bool)
    is_daughter[np.flatnonzero(linked.to_numpy())] = named.isin(mothers)
    no_parent = ~linked.to_numpy() & ~(tp == first).to_numpy()
    no_daughter = ~has_daughter & ~(tp == last).to_numpy()
    state = pd.Series(NEITHER, index=links.index, dtype="object")
    state[(is_mother | is_daughter) & ~no_parent & ~no_daughter] = DIVISION         # the problem states win
    state[no_parent & ~no_daughter] = NO_PARENT
    state[~no_parent & no_daughter] = NO_DAUGHTER
    state[no_parent & no_daughter] = BOTH
    return state


def states_by_cell(links: pd.DataFrame, bounds: Mapping[str, tuple[str, str]]) -> dict[tuple[str, str, int], str]:
    """``{(fov, timepoint, nucleus_id): state}`` for every cell of *links*: the lookup a viewer draws from."""
    if not len(links):
        return {}
    state = link_states(links, bounds)
    keys = zip(links["fov"].astype(str), links["timepoint"].astype(str), links["nucleus_id"].astype("int64"))
    return {(f, t, int(n)): s for (f, t, n), s in zip(keys, state)}
