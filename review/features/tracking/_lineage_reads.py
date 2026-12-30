"""What the Lineage view's row shows, read off the page's state and its last collection: the lineages and the fields that can
be chosen, and the one drawn. Read-only, like :mod:`._page_reads`, which lends the controls its store's ``read``."""

from __future__ import annotations

from ui.controls.spec import Option

from review.features.tracking import collect, lineage_compute


def lineage_entries(ctx) -> list[lineage_compute.LineageEntry]:
    """Every lineage of the usable wells the page is about, largest first (none before a collection has landed).

    The list is kept with the very collections it was made from: one redraw asks for it several times, and counting a
    plate's lineages takes about a millisecond a well."""
    st = ctx.state.feature_slice("tracking")
    if st is None or not st.data:
        return []
    wells = collect.page_wells(ctx)
    source = [(w, st.data.get(w)) for w in wells]
    held = st.lineage_memo
    if held is None or len(held[0]) != len(source) or any(
            a != b or x is not y for (a, x), (b, y) in zip(held[0], source)):
        held = st.lineage_memo = (source, lineage_compute.lineage_entries(st.data, wells))
    return held[1]


def current_entry(ctx) -> tuple[lineage_compute.LineageEntry | None, bool]:
    """The lineage the view is on and whether it is the focused track's (:func:`lineage_compute.choose_entry`)."""
    st = ctx.state.feature_slice("tracking")
    return lineage_compute.choose_entry(lineage_entries(ctx), st.lineage, st.focus, st.data or {})


def page_fields(ctx) -> dict[tuple[str, str], list[lineage_compute.LineageEntry]]:
    """``{(well, field): its lineages}`` of the page."""
    return lineage_compute.fields_of(lineage_entries(ctx), collect.page_wells(ctx))


def lineage_options(ctx) -> list[Option]:
    """Each lineage as ``Lineage <root> · <WELL> · field <F> · <n> tracks``, largest first."""
    return [Option(lineage_compute.entry_key(e), lineage_compute.entry_label(e)) for e in lineage_entries(ctx)]


def lineage_value(ctx) -> str:
    """The key of the lineage the view is on, whatever chose it; ``""`` when none is listed."""
    entry, _of_focus = current_entry(ctx)
    return "" if entry is None else lineage_compute.entry_key(entry)


def field_options(ctx) -> list[Option]:
    """Each field as ``<WELL> · field <F> · <n> lineages``."""
    return [Option(lineage_compute.field_key(f), lineage_compute.field_label(f, entries))
            for f, entries in page_fields(ctx).items()]


def field_value(ctx) -> str:
    """The key of the field the view is on: the one its lineage is in."""
    entry, _of_focus = current_entry(ctx)
    return "" if entry is None else lineage_compute.field_key((entry.well, entry.fov))


def lineage_of_field(ctx, key: str) -> tuple[str, int] | None:
    """The largest lineage of the field *key*, which is how choosing a field is kept (``state.lineage``)."""
    entries = next((es for f, es in page_fields(ctx).items() if lineage_compute.field_key(f) == key), None)
    return (entries[0].well, entries[0].root) if entries else None
