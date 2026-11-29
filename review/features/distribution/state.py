"""Distribution tab domain state.

Per-feature state for the Distribution tab — the histogram bin count and the
two log-axis toggles that used to live on the god-object as
``app._distribution_bins`` / ``_distribution_log_x`` / ``_distribution_log_y``
(A8 state migration). These are persisted per view by
``persistence/view_state.py``.

Qt-free: imports only stdlib.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class DistributionState:
    """Distribution feature-local display state.

    ``bins`` — number of histogram bins. ``log_x`` / ``log_y`` — put the
    respective axis on a log scale. ``pool_replicates`` — with replicate sets
    active, draw each set as one series of its wells' pooled values (on) or
    each of its wells as its own series (off); no effect without sets.
    ``mode`` / ``layout`` — how the distribution is drawn, as the Mode and Layout
    lists name it (``controls.MODES`` / ``controls.LAYOUTS``): read by the
    renderer and written by the controls, never fished out of a widget.
    """

    bins: int = 40
    log_x: bool = False
    log_y: bool = False
    pool_replicates: bool = True
    mode: str = "Histogram + KDE"
    layout: str = "Overlay"
