"""Draw a saved plot from the open dataset's data and capture it, for a caller
outside the gallery — the headless report (``allwell_report.py``).

The same replay the PowerPoint export's vector repair performs
(``controller._regenerate_one``): restore the record's parameters onto its tab,
finish the gating pass on this thread so the capture is not drawn under the
previous pass's ``Included`` flags, redraw, capture. It differs in what it
keeps — both the picture and the vector, handed back rather than attached to
the record — and in what it reports: every plot it does not draw comes back
with the reason, because the caller is writing a manifest in which a missing
figure must say why it is missing.

Reached through the ``saved_plots.render`` / ``saved_plots.gallery`` services,
so the report names no feature.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from review.core import plot_hold

from ._pages import unreadable
from .controller import (
    absent_wells_sentence, render_service_for, unrecorded_observations_sentence,
    _card_for_tab, _gating_recompute_now, _reapply_target_tab,
    _redraw_keeps_the_scope, gallery_order, restore_saved_plot, unusable_gating_sentence,
)
from .state import get_store

_logger = logging.getLogger("review")


@dataclass(frozen=True)
class RenderedPlot:
    """A drawn plot's PNG and SVG, or the reason it was not drawn.

    ``note`` is set on a drawn plot that may not be the one saved — it names
    wells this dataset does not have, so the figure shows only those that are,
    says when the record does not state whether it showed cells or nanowells,
    and names what of its gates and cutoffs cannot be used.
    """

    png: bytes = b""
    svg: bytes = b""
    reason: str = ""
    note: str = ""


def gallery(ctx) -> list:
    """The open dataset's saved plots, in gallery order (newest first)."""
    store = get_store(ctx)
    store.ensure_loaded(ctx)
    return gallery_order(store)


def render_with_service(ctx, rec, service) -> RenderedPlot:
    """What *service* draws for *rec*, as a :class:`RenderedPlot`: its reason when it draws nothing."""
    try:
        png, svg, reason = service(ctx, rec)
    except Exception as exc:
        _logger.exception("saved_plots: could not draw %r for a report", rec.id)
        return RenderedPlot(reason=f"drawing it failed: {exc}")
    if reason or not png:
        return RenderedPlot(reason=reason or "the figure rendered no image")
    if bad := unreadable(png):
        return RenderedPlot(reason=bad)
    return RenderedPlot(png=png, svg=svg or b"")


def render_saved_plot(ctx, rec) -> RenderedPlot:
    """Replay *rec* on the open dataset and capture what it draws."""
    service = render_service_for(ctx, rec.tab)
    if service is not None:
        return render_with_service(ctx, rec, service)
    store = get_store(ctx)
    card = _card_for_tab(ctx, ctx.runtime.saved_plots.cards_by_tab or {}, rec.tab, rec.params)
    if card is None or not hasattr(card, "captureVectorSvg"):
        return RenderedPlot(reason=f"the {rec.tab or 'originating'} tab draws no "
                                   f"chart that can be redrawn")
    if not _redraw_keeps_the_scope(ctx, store, rec, card):
        return RenderedPlot(reason="saved as one panel or a side figure of its "
                                   "tab; a redraw would draw the tab's whole figure")
    try:
        restore_saved_plot(ctx, rec.id, adopt_groups=True)
        if _gating_recompute_now(ctx):
            _reapply_target_tab(ctx, rec.params.get("active_centre_tab") or rec.tab)
        held = plot_hold.held_for(ctx)
        if held:
            # Every redraw body returns early while plots are held, so the figure
            # still holds whatever it last drew. Capturing it would hand the
            # report a non-empty picture of the wrong thing, listed as drawn.
            return RenderedPlot(reason=f"plots were held ({held}) when it was "
                                       f"drawn, so the figure was never redrawn")
        figure = card.figure
        buf = io.BytesIO()
        with card._publication_capture():
            figure.savefig(buf, format="png", dpi=300, bbox_inches="tight",
                           facecolor=figure.get_facecolor())
        svg = card.captureVectorSvg()
    except Exception as exc:
        _logger.exception("saved_plots: could not draw %r for a report", rec.id)
        return RenderedPlot(reason=f"drawing it failed: {exc}")
    png = buf.getvalue()
    if not png:
        return RenderedPlot(reason="the figure rendered no image")
    if bad := unreadable(png):
        return RenderedPlot(reason=bad)
    return RenderedPlot(png=png, svg=svg or b"", note=" ".join(filter(None, (
        absent_wells_sentence(ctx, rec), unrecorded_observations_sentence(ctx, rec), unusable_gating_sentence(rec)))))
