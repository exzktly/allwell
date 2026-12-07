"""The return of a Motile Tracker session: the notice that offers it, and *Apply* and *Discard* (tracker rows L7 and L8).

:class:`ReturnOffer` belongs to the page's :class:`~review.features.tracking._roundtrip_controller.RoundTrip`, which
calls :meth:`ReturnOffer.offer` when it enters ``returned``. The bundle and the return are read, and compared, off the
GUI thread (``roundtrip_compute.load_and_compare``); the summary is then shown as ``_tr_return_notice``, a notice with
*Apply* and, to discard, its close symbol. Nothing is written until *Apply*: the figures stay as they were and the notice
stays. *Apply* hands the operations to ``controller.apply_track_ops`` (the one write path, row L10) and nothing else
touches the edits file or the views; both buttons remove the bundle folder and hand the round trip back to ``idle``.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from review.features.tracking import controller, roundtrip_compute

log = logging.getLogger(__name__)

#: The notice's lead when the return could not be read or must not be imported.
UNREADABLE_LEAD = "The corrections could not be read."


def _corrections(n: int) -> str:
    return f"{n} correction" + ("" if n == 1 else "s")


def _alive(obj) -> bool:
    import shiboken6

    return shiboken6.isValid(obj)


class ReturnOffer:
    """The offer of one return: what was compared, the notice that states it, and what its two buttons do."""

    def __init__(self, round_trip) -> None:
        self.rt = round_trip
        #: The last :class:`roundtrip_compute.Offer`; ``None`` until a read has landed.
        self.offer_made: roundtrip_compute.Offer | None = None
        self._token = 0

    # -- the notice --

    def _notice(self):
        """The return notice, built the first time it is needed and placed under the band."""
        from widgets.notice import INFORMATION, Notice

        rt = self.rt
        notice = rt.ctx.widgets.get_or_none("_tr_return_notice")
        if notice is not None and _alive(notice):
            return notice
        notice = Notice("", "", rt.page, severity=INFORMATION, action_text="Apply", close_tip="Discard")
        layout = rt.page.layout() if rt.page is not None else None
        if layout is not None:
            layout.insertWidget(layout.indexOf(rt.band) + 1, notice)
        notice.actionTriggered.connect(self.apply)
        notice.closed.connect(self.discard)
        rt.ctx.widgets.register("_tr_return_notice", notice)
        return notice

    def hide(self) -> None:
        """The offer is over (applied, discarded, or the session left ``returned``): nothing is shown or kept."""
        self._token += 1
        self.offer_made = None
        notice = self.rt.ctx.widgets.get_or_none("_tr_return_notice")
        if notice is not None and _alive(notice):
            notice.hide()

    def _show(self, lead: str, text: str, *, severity: str, can_apply: bool) -> None:
        notice = self._notice()
        notice.setSeverity(severity)
        button = notice.action_button()
        if button is not None:
            button.setVisible(can_apply)
        notice.setMessage(lead, text)
        notice.show()

    # -- reading --

    def offer(self) -> None:
        """Read the bundle and the return off the GUI thread, compare them, and show the summary."""
        from core.worker_bridge import run_off_thread

        rt = self.rt
        self._token += 1
        token, bundle, well = self._token, rt.bundle, rt.well
        if bundle is None or well is None:
            return
        returned = rt.returned
        self.offer_made = None

        def current() -> bool:
            return token == self._token and _alive(rt) and rt.state == "returned" and rt.bundle == bundle

        def landed(offer: roundtrip_compute.Offer) -> None:
            if not current():
                return
            from widgets.notice import FAILURE, INFORMATION

            self.offer_made = offer
            if offer.comparison is None:
                self._show(UNREADABLE_LEAD, offer.rejected, severity=FAILURE, can_apply=False)
                return
            lead, text = roundtrip_compute.summary(offer.comparison, well, rt.fov or "")
            self._show(lead, text, severity=INFORMATION, can_apply=not roundtrip_compute.is_empty(offer.comparison))

        def failed(message: str) -> None:
            if current():
                from widgets.notice import FAILURE

                log.warning("The return in %s could not be compared: %s", bundle, message)
                self._show(UNREADABLE_LEAD, message, severity=FAILURE, can_apply=False)

        rt._submit(run_off_thread, lambda: roundtrip_compute.load_and_compare(bundle, returned, well=well),
                   landed, failed)

    # -- the two buttons --

    def apply(self) -> None:
        """*Apply*: write the operations of the comparison through ``apply_track_ops``, then clean up."""
        from review.persistence._io import WritesSuspended
        from review.persistence.track_edits import EditsFormatTooNew, EditsUnreadable

        rt, offer = self.rt, self.offer_made
        if rt.state != "returned" or offer is None or offer.comparison is None:
            return
        well, fov = rt.well, rt.fov
        if well is None or fov is None:
            return
        where = f"{well} · field {fov}"
        ops = roundtrip_compute.to_ops(
            offer.comparison, offer.frames, batch=uuid.uuid4().hex,
            written_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), new_id=lambda: uuid.uuid4().hex)
        try:
            report = controller.apply_track_ops(rt.ctx, well, ops)
        except (EditsFormatTooNew, EditsUnreadable, WritesSuspended, OSError, ValueError) as exc:
            log.warning("Apply the return for %s: %s", where, exc)
            rt._say(f"The corrections of {where} could not be applied: {str(exc).rstrip('.')}.")
            return
        saved = set(report.applied)
        n = sum(1 for op in ops if op["id"] in saved)
        sentence = f"{_corrections(n)} applied to {where}."
        if len(ops) - n:
            sentence += f" {len(ops) - n} could not be applied."
        self._finish(sentence)

    def discard(self) -> None:
        """*Discard* (the notice's close symbol): the return is dropped and nothing is written."""
        rt = self.rt
        if rt.state != "returned" or rt.well is None or rt.fov is None:
            return
        self._finish(f"The returned corrections for {rt.well} · field {rt.fov} were discarded.")

    def _finish(self, sentence: str) -> None:
        """Remove the bundle folder, go back to ``idle`` saying *sentence*, and offer the next waiting return."""
        from util.safe_delete import DeleteRefused, safe_rmtree

        rt = self.rt
        bundle, root = rt.bundle, rt._root()
        rt._epoch += 1                       # a read still running for this return is dropped when it lands
        self.hide()
        if bundle is not None and root is not None:
            try:
                safe_rmtree(bundle, inside=root)
            except (OSError, DeleteRefused) as exc:
                log.warning("The folder %s could not be removed: %s", bundle, exc)
                sentence += f" The working folder {Path(bundle)} could not be removed."
        rt._set_state("idle", sentence)
        rt.offer_waiting_return()
