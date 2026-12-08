"""What the Lineage control shows, read off the page's state and its last collection: the list of lineages and the one
chosen. Read-only, like :mod:`._page_reads`, which lends the control its store's ``read``."""

from __future__ import annotations

from ui.controls.spec import Option

from review.features.tracking import collect, lineage_compute


def lineage_entries(ctx) -> list[lineage_compute.LineageEntry]:
    """Every lineage of the usable wells the page is about, largest first (none before a collection has landed)."""
    st = ctx.state.feature_slice("tracking")
    if st is None or not st.data:
        return []
    return lineage_compute.lineage_entries(st.data, collect.page_wells(ctx))


def lineage_options(ctx) -> list[Option]:
    """``Of the focused track``, then each lineage as ``<root> in <WELL> (<n> tracks)``."""
    return [Option(lineage_compute.FOCUS_KEY, lineage_compute.FOCUS_LABEL),
            *(Option(lineage_compute.entry_key(e), lineage_compute.entry_label(e)) for e in lineage_entries(ctx))]


def lineage_value(ctx) -> str:
    """The control's value: the stored lineage's key when it is listed, else ``focus`` (what is drawn then is the
    focused track's lineage, as :func:`lineage_compute.choose_entry` falls back to it)."""
    st = ctx.state.feature_slice("tracking")
    if st.lineage is not None and tuple(st.lineage) in {(e.well, e.root) for e in lineage_entries(ctx)}:
        return f"{st.lineage[0]}:{st.lineage[1]}"
    return lineage_compute.FOCUS_KEY
