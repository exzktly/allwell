"""The note drawn over a "fraction above" / "events above" panel whose ON cutoff cuts nothing.

``channel_state_controller.on_cut_not_set`` decides when; this draws it, in place of the panel's bars or lines, so
an exported figure carries the same sentence the screen shows (CLAUDE.md §7: degraded output must never look like
good output). One helper for the Bar and Line tabs, so they cannot word it differently.
"""

from __future__ import annotations

import math

from widgets.plot_card import follows_theme
from ui import theme
from review.domain import cutoffs
from review.domain.metric_registry import CUTOFF_INTENSITY, cutoff_kind_for_column
from review.core.plot_style import tokens_for

#: The panels' replacement text. Named so tests and both tabs share it.
ON_CUT_NOT_SET_NOTE = ("ON threshold not set — every cell counts as above it.\n"
                       "Set one in the band or in Cell Gating.")


def cut_applies(ctx, val_col: str, *, channel: str | None = None) -> bool:
    """Whether an ON cutoff chooses which cells *val_col*'s mean is taken over, so a title may say "above threshold".

    False where every included cell is in the ON population: a shape or a nanowell metric has no cutoff, a spot count
    starts at one below any tally, and a channel whose cutoff nobody set may start at one that cuts nothing
    (``on_cut_not_set``). A thresholding gate chooses the cells whatever the column."""
    # heavy: would load pandas, tifffile
    from review.core.channel_state_controller import on_cut_not_set
    # heavy: would load pandas
    from review.domain.stats_compute import _thresh_on_col

    if _thresh_on_col(ctx) is not None:
        return True
    cutoff = cutoffs.on_cutoff_for_column(ctx, val_col, channel=channel)
    if cutoff_kind_for_column(val_col) != CUTOFF_INTENSITY:
        return cutoff >= 0
    return math.isfinite(cutoff) and not on_cut_not_set(ctx, val_col, channel=channel)


def blank_for_unset_cut(*axes) -> None:
    """Clear each axis's plotted artists and write :data:`ON_CUT_NOT_SET_NOTE` across it; titles stay."""
    for ax in axes:
        if ax is None:
            continue
        for artist in list(ax.lines) + list(ax.patches) + list(ax.collections) + list(ax.texts) + list(ax.containers):
            try:
                artist.remove()
            except (ValueError, NotImplementedError, AttributeError):
                # A container (BarContainer) has no remove of its own on older matplotlib; its patches went above.
                continue
        legend = ax.get_legend()
        if legend is not None:
            legend.remove()
        ax.set_yticks([])
        muted = tokens_for(ax)[2]
        follows_theme(ax.text(0.5, 0.5, ON_CUT_NOT_SET_NOTE, transform=ax.transAxes, ha="center", va="center",
                color=muted, fontsize=theme.PlotType.body, gid="on_cut_not_set"), muted=True)
