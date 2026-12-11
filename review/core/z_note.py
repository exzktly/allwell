"""What a figure says about the Z handling of the wells it draws (§6.4 rule 7, §6.12).

Read off ``ctx`` and built by :mod:`review.domain.z_view`; Qt-free. The sentence belongs in a figure's Details and in the
saved-plot note, never on the canvas.
"""

from __future__ import annotations

from review.domain.z_view import mixed_figure_sentence, mixed_wells


def mixed_line(ctx, wells) -> str:
    """The sentence for a figure drawing *wells* when the dataset mixes wells an earlier version measured at page 0 with
    wells it did not, and the figure includes an old one (``3 of the 8 wells shown were measured on plane 1 by an earlier
    version.``); ``""`` for a figure of re-run wells only, and for a dataset that is not mixed."""
    dataset = ctx.state.dataset
    z = (dataset.pipeline_info or {}).get("z")
    old = set(mixed_wells(z if isinstance(z, dict) else None, dict(getattr(dataset, "well_paths", None) or {})))
    shown = {str(w) for w in wells or ()}
    return mixed_figure_sentence(len(old & shown), len(shown))
