"""Distribution tab domain state.

Per-feature state for the Distribution tab — the histogram bin count and the
two log-axis toggles that used to live on the god-object as
``app._distribution_bins`` / ``_distribution_log_x`` / ``_distribution_log_y``
(A8 state migration). These are persisted per view by
``core/view_state_controller.py``.

Qt-free: imports only stdlib.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: How few and how many bins the histogram takes. The most is finer than a figure has pixels across, at any size All-Well
#: draws one; without an end a number typed by a slip takes the computer's memory (one array per series is that long).
MIN_BINS, MAX_BINS = 2, 5000


@dataclass
class DistributionState:
    """Distribution feature-local display state.

    ``bins`` — number of histogram bins, from ``MIN_BINS`` to ``MAX_BINS``. ``log_x`` / ``log_y`` — put the
    respective axis on a log scale. ``pool_replicates`` — with replicate sets
    active, draw each set as one series of its wells' pooled values (on) or
    each of its wells as its own series (off); no effect without sets.
    ``mode`` / ``layout`` — how the distribution is drawn, as the Mode and Layout
    lists name it (``controls.MODES`` / ``controls.LAYOUTS``): read by the
    renderer and written by the controls, never fished out of a widget.
    ``tp_options`` — the loaded timepoints the Timepoint control offers, read from
    the plate when the tab is shown or the channel changes
    (``tab_view.refresh_distribution_timepoints``) and not on every redraw, which
    would read every well again; not saved.
    """

    bins: int = 40
    log_x: bool = False
    log_y: bool = False
    pool_replicates: bool = True
    mode: str = "Histogram + KDE"
    layout: str = "Overlay"
    tp_options: list = field(default_factory=list)
