"""Cell Gating's two plain commands as specs (``ui.controls``): *Jump to the CDFs* at the top of the page and *Optimize ON
cutoff…* beside Auto-threshold.

They hold no value, so :class:`CellGatingStore` has no state paths. What stays hand-built, and why:

* the two source choices (per-channel numbers, or scatter-plot gates) — radio pairs that sit under a lead-in line with
  the gate picker beside the second, and whose state the controller reads off the registered radio;
* *Auto-threshold all channels* — the controller owns its busy label ("Auto-thresholding…") and enabled state while the
  worker runs, which a spec's fixed label cannot say;
* the per-channel threshold tables, the QC gate controls and the FOV picker (built by their own modules).
"""

from __future__ import annotations

from collections.abc import Callable

from review.features.home.cell_gating.optimizer_view import show_optimizer_window
from ui.controls import spec as k
from ui.controls.spec import ControlSpec

JUMP_TIP = "Scroll down to the cumulative distributions the thresholds below are read against."
OPTIMIZE_TIP = ("Open the optimizer: scan a range of cutoffs for one channel and apply "
                "the one that best separates two wells' fraction-on.")


class CellGatingStore:
    """What the two commands do."""

    def __init__(self, ctx) -> None:
        self.ctx = ctx
        #: The scroll area the page sits in, set by the tab (the Jump command scrolls it).
        self.scroll_to_cdfs: Callable[[], None] = lambda: None

    def read(self, path: str):
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        raise KeyError(path)

    def optimize(self) -> None:
        show_optimizer_window(self.ctx)


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="jump_cdf", kind=k.ACTION, label="Jump to the CDFs ↓", place=k.card("Page"), button=k.DEFAULT,
                on_press=lambda s: s.scroll_to_cdfs(), tooltip=JUMP_TIP, registry="_cell_gating_jump_cdf_btn"),
    ControlSpec(id="optimize", kind=k.ACTION, label="Optimize ON cutoff…", place=k.card("Fraction-on"),
                button=k.DEFAULT, on_press=lambda s: s.optimize(), tooltip=OPTIMIZE_TIP,
                registry="_cell_gating_open_optimizer_btn"),
)
