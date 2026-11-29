"""Cell Gating's commands as specs (``ui.controls``): *Jump to the CDFs* at the top of the page, and *Auto-threshold all
channels* and *Optimize ON cutoff…* side by side in the Fraction-on section.

They hold no value, so :class:`CellGatingStore` has no state paths. Auto-threshold's label and enabled state follow
``CellGatingStore.auto_busy``: while the worker runs it reads "Auto-thresholding…" and is greyed, and the controller
says so through :func:`set_auto_threshold_busy` instead of editing the button.

What stays hand-built, and why:

* the two source choices (per-channel numbers, or scatter-plot gates) — a radio pair under a lead-in line, with the gate
  picker and its "no gates drawn" hint beside the second. They are not a segmented control: the labels are a sentence
  long ("Per-channel intensity minimum (table below)") and a segment cannot wrap, which the phone-fit tests
  (``test_cell_gating_titles_fit_a_phone``) would measure as a page wider than its viewport; the controller, the gate
  refresh and the tests read ``isChecked()`` off the registered radio; and the picker sits inside the radio's own flow
  row. The pair is two *exclusive* choices over one boolean, so the one registered radio carries the whole state;
* the per-channel threshold tables — table rows, one per fluorescence channel, built when a dataset loads from the
  channels it holds (``controller._cell_gating_build_channel_controls``), each with several edits and a status that
  follow the channel list rather than a fixed set of controls;
* the QC gate controls are specs of their own (``review/features/qc/controls.py``), built by their own module.
"""

from __future__ import annotations

from collections.abc import Callable

from review.features.home.cell_gating import controller as _controller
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
        #: Whether an Auto-threshold pass is running: the button reads "Auto-thresholding…" and is greyed meanwhile.
        self.auto_busy = False
        #: The scroll area the page sits in, set by the tab (the Jump command scrolls it).
        self.scroll_to_cdfs: Callable[[], None] = lambda: None

    def read(self, path: str):
        raise KeyError(path)

    def write(self, path: str, value) -> None:
        raise KeyError(path)

    def optimize(self) -> None:
        show_optimizer_window(self.ctx)

    def auto_threshold(self) -> None:
        _controller.cell_gating_auto_threshold(self.ctx)     # looked up on the module when pressed


AUTO_TIP = (
    "Compute a default ON cutoff per channel via Otsu on "
    "a per-cell + matched-background-pixel distribution sampled from "
    "the first, middle, and last timepoint of every FOV. The "
    "per-cell inclusion floors are NOT modified.\n\n"
    "Progress + per-channel results are written to the log drawer."
)
AUTO_LABEL = "Auto-threshold all channels"
AUTO_BUSY_LABEL = "Auto-thresholding…"


def _auto_label(store: CellGatingStore) -> str:
    return AUTO_BUSY_LABEL if store.auto_busy else AUTO_LABEL


def _auto_reason(store: CellGatingStore) -> str | None:
    return "Running now; progress is in the log drawer." if store.auto_busy else None


SPECS: tuple[ControlSpec, ...] = (
    ControlSpec(id="jump_cdf", kind=k.ACTION, label="Jump to the CDFs ↓", place=k.card("Page"), button=k.DEFAULT,
                on_press=lambda s: s.scroll_to_cdfs(), tooltip=JUMP_TIP, registry="_cell_gating_jump_cdf_btn"),
    ControlSpec(id="auto_threshold", kind=k.ACTION, label=_auto_label, place=k.card("Fraction-on"), button=k.DEFAULT,
                on_press=lambda s: s.auto_threshold(), tooltip=AUTO_TIP, disabled=_auto_reason,
                registry="_cell_gating_auto_btn"),
    ControlSpec(id="optimize", kind=k.ACTION, label="Optimize ON cutoff…", place=k.card("Fraction-on"),
                button=k.DEFAULT, on_press=lambda s: s.optimize(), tooltip=OPTIMIZE_TIP,
                registry="_cell_gating_open_optimizer_btn"),
)
