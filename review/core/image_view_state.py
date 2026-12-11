"""Cross-view image-display state.

Shared by the image viewers (Segmentation Review Image, Image Table) so a
channel's display brightness is tuned once and reused as the default
everywhere it's shown — instead of each view keeping its own copy (S4).

It holds the per-channel display LUT and tint, and the one Z view the single-frame
viewers share (``z_view``, which plane of a Z-stack they show). The Image Table's *per-row*
LUT edits remain an explicit override layered on top of these defaults. The
Cell Browser and the Scatter cell popup read the window through
``review/data/cell_crop.display_window`` and fall back to each crop's own
1st–99th percentile when a channel has none.

Qt-free: imports stdlib, ``core.safe`` (for ``swallow``) and ``review.domain.z_view``, which is itself
stdlib-only (state-package import contract, ARCHITECTURE §5.9).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from core.safe import swallow
from review.domain.z_view import ZView


@dataclass
class ImageViewState:
    """Display state shared across the image viewers.

    ``lut_by_channel`` maps a lower-cased channel token (e.g. ``"gfp"``) to its
    ``(lo, hi)`` display window. Tuning a channel's brightness in one viewer
    writes here; other viewers read it as the default for that channel.
    """

    lut_by_channel: dict[str, tuple[float, float]] = field(default_factory=dict)
    # Optional per-channel display colour (the additive tint the Cell Browser
    # paints a channel with). Absent ⇒ the viewer's default look (the Cell
    # Browser's fixed per-index tint). Maps a lower-cased channel token to an
    # ``(r, g, b)`` 0–255 triple.
    tint_by_channel: dict[str, tuple[int, int, int]] = field(default_factory=dict)
    # Which plane of a Z-stack the Segmentation, Playground and smFISH viewers show. Session
    # display state: it opens as the frame was measured, is cleared with the LUTs on a dataset
    # swap, and is never written to disk. It is announced to those three viewers through
    # ``add_z_view_listener``, not through the event bus: ``plot_options_changed`` marks every
    # plot dirty, and no plot reads this value, so each ``,`` / ``.`` step would re-aggregate
    # plots for nothing.
    z_view: ZView = ZView.MEASURED
    # The viewers' callbacks. Not state (never compared, copied or shown), and not cleared on a
    # dataset swap: the viewers are built once per window. ``state_defaults.restore_defaults`` must
    # never be applied to this slice: it would replace this list and silence every viewer.
    _z_view_listeners: list[Callable[[ZView], None]] = field(
        default_factory=list, repr=False, compare=False)

    def add_z_view_listener(self, fn: Callable[[ZView], None]) -> None:
        """Call *fn* with the new view each time ``set_z_view`` changes it."""
        self._z_view_listeners.append(fn)

    def set_z_view(self, view: ZView) -> None:
        """Store *view*, and tell every listener once when it differs from the current one.

        A listener that raises is logged through ``swallow`` and the others still run.
        GUI thread only: the listeners are Qt viewers and the list is not locked.
        """
        if view == self.z_view:
            return
        self.z_view = view
        for fn in list(self._z_view_listeners):
            with swallow("ImageViewState: a Z view listener raised"):
                fn(view)

    def get_lut(self, channel: str) -> tuple[float, float] | None:
        """Return the shared ``(lo, hi)`` for *channel*, or ``None`` if unset."""
        if not channel:
            return None
        return self.lut_by_channel.get(str(channel).strip().lower())

    def set_lut(self, channel: str, lo: float, hi: float) -> None:
        """Record the shared display window for *channel*."""
        if channel:
            self.lut_by_channel[str(channel).strip().lower()] = (float(lo), float(hi))

    def get_tint(self, channel: str) -> tuple[int, int, int] | None:
        """Return the per-channel display colour, or ``None`` if unset."""
        if not channel:
            return None
        return self.tint_by_channel.get(str(channel).strip().lower())

    def set_tint(self, channel: str, rgb: tuple[int, int, int] | None) -> None:
        """Record (or clear, when *rgb* is ``None``) the per-channel colour."""
        if not channel:
            return
        ch = str(channel).strip().lower()
        if rgb is None:
            self.tint_by_channel.pop(ch, None)
        else:
            self.tint_by_channel[ch] = tuple(max(0, min(255, int(c))) for c in rgb)

    def reset_for_new_dataset(self) -> None:
        """Forget the per-channel display windows and tints.

        A LUT is a pair of intensity values, and intensities are a property of
        the plate that produced them. Carrying a bright plate's window onto a
        dim one renders the new plate black, and carrying a dim plate's window
        onto a bright one blows it out — in both cases with the histogram
        controls showing the numbers, so it reads as the data rather than as a
        stale setting. Neither dict is persisted, so nothing else clears them.

        The Z view is cleared the same way, to *As measured*: a plane index means
        nothing on another plate. The listeners are kept; they are the viewers.
        """
        self.lut_by_channel = {}
        self.tint_by_channel = {}
        self.z_view = ZView.MEASURED
