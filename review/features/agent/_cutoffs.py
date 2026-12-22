"""The ON cutoff a dataset saved for a channel, as against the one All-Well starts every channel at.

A cutoff belongs to a dataset, so an agent's figures, comparisons and descriptions use only its own. The app starts a
readout channel with none saved at 50, and its Cell Gating page writes that number into the live state for every channel
it lists, so being in the state does not make a cutoff the dataset's: its value decides. One typed as exactly the
starting value reads as none, as it does in the dataset's own file, which leaves it out.
"""

from __future__ import annotations

import math

from review.core.channel_state_controller import seg_channel_token_of
from review.domain.gating_state import default_thresh_frac_on, resolve_gate_key


def starting_cutoff(ctx, channel: str) -> float:
    return default_thresh_frac_on(channel, seg_channel_token_of(ctx))


def own_cutoff(ctx, channel: str) -> float | None:
    """The intensity above which a cell of *channel* is ON in this dataset, or ``None`` when it saved none."""
    gating = ctx.state.cell_gating
    held = gating.thresh_frac_on.get(resolve_gate_key(gating, channel))
    return None if held is None or math.isclose(held, starting_cutoff(ctx, channel), abs_tol=1e-9) else float(held)


def leave_out_starting_cutoffs(ctx) -> None:
    """Until the caller puts the slice back: a channel with no cutoff of its own is cut nowhere."""
    gating = ctx.state.cell_gating
    gating.thresh_frac_on = {ch: cut for ch, cut in gating.thresh_frac_on.items() if own_cutoff(ctx, ch) is not None}
    gating.starting_cutoffs = False
