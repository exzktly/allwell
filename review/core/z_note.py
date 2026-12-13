"""What a figure says about the Z handling of the wells it draws (§6.4 rule 7, §6.12).

Read off ``ctx`` and built by :mod:`review.domain.z_view`; Qt-free. The sentence belongs in a figure's Details and in the
saved-plot note, never on the canvas.
"""

from __future__ import annotations

from review.data.metric_labels import volume_metric_note
from review.domain.z_view import is_volume_block, measured_on_sentence


#: The leaves whose wells are not :func:`review.data.data_loading.plot_group_well_lists`'s: the plate heat map colours every
#: well of the plate and Nanowells draws by its own selection, so for them the line counts the dataset's wells, not a figure's.
DATASET_WIDE_LEAVES = frozenset({"Heat Map", "Nanowells"})


def figure_wells(ctx, tab: str | None = None) -> list[str] | None:
    """The wells the figure on *tab* draws, from the one place that decides it
    (:func:`review.data.data_loading.plot_group_well_lists`, which the per-cell export also uses); ``None`` for a leaf that
    draws wells by other rules (:data:`DATASET_WIDE_LEAVES`), whose line then counts every well of the dataset."""
    if tab is None:
        from review.core.tab_controller import current_centre_tab
        tab = current_centre_tab(ctx)
    if tab in DATASET_WIDE_LEAVES:
        return None
    from review.data.data_loading import plot_group_well_lists
    seen: dict[str, None] = {}
    for _name, wells, _rset in plot_group_well_lists(ctx, fallback_to_all=True):
        seen.update(dict.fromkeys(str(w) for w in wells))
    return list(seen)


def measured_on_line(ctx, wells=None) -> str:
    """What the loaded dataset's plots were measured on (``Measured on: max projection (11 planes)``); ``""`` for a 2-D or a
    legacy dataset. The one place the line is built for the Plotting band's note, the note saved with a plot and the per-cell
    export's header, so they cannot disagree; the words come from :func:`review.domain.z_view.measured_on_sentence`.

    *wells* is the wells the figure draws (:func:`figure_wells`): a dataset mixing wells an earlier version measured at page 0
    with re-run wells adds ``; 1 well on plane 1 (earlier version)`` only when the figure includes such a well. ``None`` counts
    every well of the dataset.

    In a whole-volume dataset, when the active Property is one of the smFISH counts, the line ends with the sentence that says
    what that count is (:func:`review.data.metric_labels.volume_metric_note`), so a plot of voxels or of 3-D spots is never
    read as a 2-D pixel count."""
    dataset = ctx.state.dataset
    z = (getattr(dataset, "pipeline_info", None) or {}).get("z")
    acquisition = getattr(dataset, "acquisition_record", None)
    counted = dict(getattr(dataset, "well_paths", None) or {}) if wells is None else {str(w): None for w in wells}
    line = measured_on_sentence(z if isinstance(z, dict) else None, acquisition, wells=counted)
    note = volume_metric_note(getattr(getattr(ctx.state, "channel", None), "active_metric", ""), volume=is_volume_block(z))
    return f"{line} {note}" if line and note else line
