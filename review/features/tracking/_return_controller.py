"""The return of a Motile Tracker session: the notice that offers it, and *Apply* and *Discard* (tracker rows L7 and L8).

:class:`ReturnOffer` belongs to the page's :class:`~review.features.tracking._roundtrip_controller.RoundTrip`, which
calls :meth:`ReturnOffer.offer` when it enters ``returned``. The bundle and the return are read, and compared, off the
GUI thread (``roundtrip_compute.load_and_compare``); the summary is then shown as ``_tr_return_notice``, a notice with
*Apply* and, to discard, its close symbol. Nothing is written until *Apply*: the figures stay as they were and the notice
stays. *Apply* hands the mask operations (what the user drew in Motile Tracker: erased, redrawn and added cells) to the
Tracking controller's one mask writer, ``controller.apply_mask_ops``, and then the track operations to
``controller.apply_track_ops`` (the one write path of the corrections, row L10); nothing else touches either file or the
views, and the masks go first because a link may name a cell the masks create. Both buttons remove the bundle folder and
hand the round trip back to ``idle``.

A return is refused, with a notice that can only be discarded, when the field's mask or track operations changed after
the bundle was sent (:func:`roundtrip_compute.edits_since`): at the offer, and again when *Apply* is pressed.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from core import worker_bridge
from pipeline.zstack import plane_number
from review.data import track_join
from review.domain.z_view import split_refusal
from review.features.tracking import _edit_notes, _frame_masks, bundle_compute, controller, roundtrip_compute
from review.persistence._io import WritesSuspended
from review.persistence.mask_edits import read_mask_edits
from review.persistence.track_edits import EditsFormatTooNew, EditsUnreadable, read_edits
from util import safe_delete
from util.safe_delete import DeleteRefused
from util.z_words import plane_list
from widgets.notice import FAILURE, INFORMATION, Notice

log = logging.getLogger(__name__)

#: What ``returned/done.json`` is renamed to once the return has been applied or discarded.
CONSUMED_FILE = "consumed.json"

#: The notice's lead when the return could not be read or must not be imported.
UNREADABLE_LEAD = "The corrections could not be read."


def _corrections(n: int) -> str:
    return f"{n} correction" + ("" if n == 1 else "s")


def current_edit_ids(ctx, well: str, fov: str, tracks=None) -> roundtrip_compute.EditIds:
    """The ids of field *fov*'s track and mask operations that are **applied** as they stand now, which a bundle records
    when it is sent and a return is checked against. An operation the store judged stale or not applicable is not in
    what a bundle holds, so it is left out on both sides of the comparison (``review.data.track_store``'s two reports
    name the applied ones; the bundle's own mask ids are the ones ``effective_frame`` applied, by the same rule).
    *tracks* is the well's store entry when the caller holds it. Raises ``EditsFormatTooNew``, ``EditsUnreadable`` or
    ``OSError`` for a mask file that cannot be read."""
    tracks = tracks if tracks is not None else track_join.load_for(ctx, well)
    mask_ops = read_mask_edits(Path(ctx.state.dataset.data_dir), well)
    applied_tracks = set(tracks.edit_report.applied) if tracks.edit_report is not None else set()
    applied_masks = set(tracks.mask_report.applied) if tracks.mask_report is not None else set()
    return roundtrip_compute.edit_ids(
        [op for op in tracks.ops if op.get("id") in applied_tracks],
        [op for op in mask_ops if op.get("id") in applied_masks],
        fov,
    )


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
        #: The one writer of mask operations ``apply(ctx, well, ops)`` -> a report with ``applied`` (ids) and ``problem``;
        #: ``None`` means the Tracking controller's ``apply_mask_ops``, looked up when *Apply* is pressed.
        self.mask_writer = None

    # -- the notice --

    def _notice(self):
        """The return notice, built the first time it is needed and placed under the band."""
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
        rt = self.rt
        self._token += 1
        token, bundle, well = self._token, rt.bundle, rt.well
        if bundle is None or well is None:
            return
        returned = rt.returned
        self.offer_made = None
        try:
            mask_ops = read_mask_edits(Path(rt.ctx.state.dataset.data_dir), well)
            now_ids = current_edit_ids(rt.ctx, well, rt.fov or "")
        except (EditsFormatTooNew, EditsUnreadable, OSError) as exc:
            self._show(UNREADABLE_LEAD, f"The mask corrections of {well} cannot be read ({str(exc).rstrip('.')}), so "
                       "the return cannot be compared with them.", severity=FAILURE, can_apply=False)
            return

        def current() -> bool:
            return token == self._token and _alive(rt) and rt.state == "returned" and rt.bundle == bundle

        def landed(offer: roundtrip_compute.Offer) -> None:
            if not current():
                return

            self.offer_made = offer
            if offer.comparison is None:
                self._show(roundtrip_compute.STALE_LEAD if offer.stale else UNREADABLE_LEAD, offer.rejected,
                           severity=FAILURE, can_apply=False)
                return
            lead, text = roundtrip_compute.summary(offer.comparison, well, rt.fov or "")
            self._show(lead, text, severity=INFORMATION, can_apply=not roundtrip_compute.is_empty(offer.comparison))

        def failed(message: str) -> None:
            if current():
                log.warning("The return in %s could not be compared: %s", bundle, message)
                self._show(UNREADABLE_LEAD, message, severity=FAILURE, can_apply=False)

        rt._submit(worker_bridge.run_off_thread, lambda: roundtrip_compute.load_and_compare(
            bundle, returned, well=well, mask_ops=mask_ops, current_ids=now_ids),
                   landed, failed)

    # -- the two buttons --

    def _mask_apply(self):
        """The writer of mask operations: the one set on this object (a test's), else the Tracking controller's
        ``apply_mask_ops``, the one writer the editor also saves through."""
        return self.mask_writer or controller.apply_mask_ops

    def _refuse_edited(self, offer: roundtrip_compute.Offer, where: str, well: str, fov: str) -> bool:
        """Check the return against the field's operations as they are now (the check of the offer, made again because
        edits can be made while the notice is up). When it is refused, say so, replace the offer by the refusal and
        return ``True``; a return that cannot be checked because the mask file cannot be read is refused too."""
        rt = self.rt
        if offer.sent_ids is None:
            return False
        try:
            since = roundtrip_compute.edits_since(offer.sent_ids, current_edit_ids(rt.ctx, well, fov), where)
        except (EditsFormatTooNew, EditsUnreadable, OSError) as exc:
            rt._say(f"The mask corrections of {where} cannot be read ({str(exc).rstrip('.')}), so the return cannot be "
                    "checked against them and nothing was written.")
            return True
        if since is None:
            return False
        self.offer_made = roundtrip_compute.Offer(None, offer.frames, since, stale=True, sent_ids=offer.sent_ids)
        self._show(roundtrip_compute.STALE_LEAD, since, severity=FAILURE, can_apply=False)
        rt._say(since)
        return True

    def apply(self) -> None:
        """*Apply*: write the mask operations through the mask writer and then the track operations through
        ``apply_track_ops``, then clean up.

        A return of a field edited since it was sent is refused first (:meth:`_refuse_edited`). The return is consumed (and
        its folder removed) only when something was written, or when there was nothing to write. A write that applied none
        of the operations (the images changed since the return was sent, or they could not be read to check against)
        leaves the notice and the folder, and says why: *Discard* is the way out. Masks go first, because a link may name
        a cell they create; when they were written and the track operations then fail, the return is consumed all the
        same, since writing it again would paint the cells twice.
        """
        rt, offer = self.rt, self.offer_made
        if rt.state != "returned" or offer is None or offer.comparison is None:
            return
        well, fov = rt.well, rt.fov
        if well is None or fov is None:
            return
        where = f"{well} · field {fov}"
        if self._refuse_edited(offer, where, well, fov):
            return
        comparison = offer.comparison
        ops = roundtrip_compute.to_ops(
            comparison, offer.frames, batch=uuid.uuid4().hex,
            written_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), new_id=lambda: uuid.uuid4().hex)
        mask_ops, track_ops = roundtrip_compute.split_ops(ops)
        failures = (EditsFormatTooNew, EditsUnreadable, WritesSuspended, OSError, ValueError)
        saved_masks: list[dict] = []
        every_mask_op = mask_ops
        refused: list[str] = []
        if any("plane_index" in op for op in mask_ops):
            try:
                mask_ops, refused = self._whole_cells_only(rt.ctx, well, mask_ops)
            except failures as exc:
                log.warning("Judge the return's masks for %s: %s", where, exc)
                rt._say(f"The mask corrections of {where} could not be applied: {str(exc).rstrip('.')}.")
                return
            if refused and not mask_ops and not track_ops:
                rt._say(f"None of the corrections for {where} could be applied, so nothing was written: "
                        f"{'; '.join(refused)}. Discard the return to dismiss it.")
                return
        before = _edit_notes.tracks(rt.ctx, well) if mask_ops else None

        def orphaned() -> str:
            """The cells that lost their parent with a cell the saved masks took out, in the words the editor says after an
            edit of its own."""
            return _edit_notes.removed(rt.ctx, well, before, parent_gone=True) if saved_masks else ""

        if mask_ops:
            writer = self._mask_apply()
            try:
                report = writer(rt.ctx, well, mask_ops)
            except failures as exc:
                log.warning("Apply the return's masks for %s: %s", where, exc)
                rt._say(f"The mask corrections of {where} could not be applied: {str(exc).rstrip('.')}.")
                return
            held = set(report.applied)
            saved_masks = [op for op in mask_ops if op["id"] in held]
            if not saved_masks:
                rt._say(getattr(report, "problem", None)
                        or (f"None of the {_corrections(len(mask_ops))} to the masks of {where} could be applied, so "
                            "nothing was written: the images may have changed since they were sent. Discard the "
                            "return to dismiss it."))
                return
        n_track = 0
        if track_ops:
            try:
                track_report = controller.apply_track_ops(rt.ctx, well, track_ops)
            except failures as exc:
                log.warning("Apply the return for %s: %s", where, exc)
                written = self._written(well, track_ops)
                if not written and not saved_masks:
                    rt._say(f"The corrections of {where} could not be applied: {str(exc).rstrip('.')}."
                            + (f" Also not applied: {'; '.join(refused)}." if refused else ""))
                    return
                # the write went through and the refresh after it did not: the corrections are saved, so the return is done
                if written:
                    self._finish(f"{_corrections(written + len(saved_masks))} written to {where}, but the page could "
                                 f"not be refreshed: {str(exc).rstrip('.')}.{orphaned()}")
                else:
                    self._finish(f"{_corrections(len(saved_masks))} to the masks written to {where}, but the track "
                                 f"corrections could not be applied: {str(exc).rstrip('.')}.{orphaned()}")
                return
            held = set(track_report.applied)
            n_track = sum(1 for op in track_ops if op["id"] in held)
            if n_track == 0 and not saved_masks:
                problem = track_report.problem or controller.preview_track_ops(rt.ctx, well, track_ops).problem
                said = problem or (f"None of the {_corrections(len(ops))} for {where} could be applied, so nothing was "
                                   "written: the images may have changed since they were sent. Discard the return to "
                                   "dismiss it.")
                if refused:       # the cells refused before the write are part of why nothing was applied
                    said += f" Also not applied: {'; '.join(refused)}."
                rt._say(said)
                return
        n = self._whole_cells(every_mask_op, saved_masks) + n_track
        sentence = f"{_corrections(n)} applied to {where}"
        words = self._applied_words(comparison, saved_masks)
        sentence += f" ({words})." if words else "."
        left = len({self._cell_of(op) for op in every_mask_op}) + len(track_ops) - n
        if left:
            sentence += f" {left} could not be applied" + (f": {'; '.join(refused)}." if refused else ".")
        self._finish(sentence + orphaned())

    @classmethod
    def _whole_cells_only(cls, ctx, well: str, mask_ops: list[dict]) -> tuple[list[dict], list[str]]:
        """*mask_ops* without every cell one of whose operations the save would refuse, and one sentence per such cell.

        A whole-volume cell is several operations, one per plane (``roundtrip_compute.to_ops``), and a cell that is only
        partly changed is not what was returned (a paint refused because it would split the cell, its deletes applied,
        and the cell is gone), so the cell goes whole or not at all. Each pass previews what is left as the writer will
        (``controller.preview_mask_ops``, which judges each operation after the one before it) and drops the cells that
        pass refused, until a pass refuses none: dropping a cell can change what a later operation of another is judged
        against. The sentence is ``cell <label> at <timepoint>, <the reason>``, the reason being the preview's own."""
        kept, sentences, named, cache = list(mask_ops), [], set(), {}
        for _ in range(len({cls._cell_of(op) for op in mask_ops}) + 1):
            report = controller.preview_mask_ops(ctx, well, kept)
            why = dict(report.not_applicable)
            why.update({i: "the image changed since the return was sent" for i in (*report.stale, *report.unknown)})
            bad: dict[tuple[str, int], str] = {}
            for op in kept:
                if op["id"] in why:      # the first reason an operation of the cell was refused for is the one named
                    bad.setdefault(cls._cell_of(op), why[op["id"]])
            if not bad:
                break
            for (timepoint, label), reason in bad.items():
                if (timepoint, label) not in named:
                    named.add((timepoint, label))
                    sentences.append(cls._why(ctx, well, kept, timepoint, label, reason, cache))
            kept = [op for op in kept if cls._cell_of(op) not in bad]
        return kept, sentences

    @classmethod
    def _why(cls, ctx, well: str, ops: list[dict], timepoint: str, label: int, reason: str, cache: dict) -> str:
        """The sentence for one refused cell. A split (the 3-D editor's own refusal, whose advice is for a hand erase) is worded
        for a return, naming the pieces the cell would be in, as original plane numbers by the shared list rule. Any other
        refusal keeps the preview's text."""
        if reason == split_refusal(label):
            planes = cls._pieces(ctx, well, ops, timepoint, label, cache)
            return (f"cell {label} at {timepoint} would be split apart ({plane_list(planes)}); "
                    "edit it one plane at a time in Motile Tracker")
        return f"cell {label} at {timepoint}, {reason[:1].lower() + reason[1:].rstrip('.')}"

    @classmethod
    def _pieces(cls, ctx, well: str, ops: list[dict], timepoint: str, label: int, cache: dict) -> set[int]:
        """The original plane numbers the refused cell would be on, for the sentence's ``plane_list``.

        The cell's planes after the edit (the planes it has now, less the ones the return deletes, plus the ones it paints)
        when those are not one run of adjacent pages of the label stack (the editor counts pieces over pages, so on a strided
        or unevenly cut volume two planes far apart in acquisition can be neighbours). When they are one run (a cell moved
        across a gap: the editor judges the paint before the deletes, so it is refused while the cell is on its old planes and
        its new one together), the planes it has now and the ones it paints, which are what the editor refused. The sets are
        kept in acquisition indices, which is what the operations name, and turned to plane numbers at the end."""
        mine = [op for op in ops if cls._cell_of(op) == (timepoint, label)]
        have: set[int] = set()
        pages: tuple[int, ...] = ()
        found = _frame_masks.edited_stack(ctx, cache, well, mine[0]["fov"], timepoint)
        if found is not None:
            stack, pages = found
            have = {int(i) for page, i in zip(stack, pages) if (page == label).any()}
        deleted = {op["plane_index"] for op in mine if op["op"] == "delete" and "plane_index" in op}
        painted = {op["plane_index"] for op in mine if op["op"] == "paint" and "plane_index" in op}
        after = (have - deleted) | painted
        at = {int(i): n for n, i in enumerate(pages)}
        spots = sorted(at.get(i, -1) for i in after)
        one_run = bool(spots) and spots[-1] - spots[0] + 1 == len(spots)
        return {plane_number(i) for i in (have | painted if one_run else after)}

    @staticmethod
    def _cell_of(op: dict) -> tuple[str, int]:
        return (op["timepoint"], op["label"])

    @classmethod
    def _whole_cells(cls, mask_ops: list[dict], saved_masks: list[dict]) -> int:
        """How many cells of *mask_ops* were saved whole. A 2-D cell is one operation; a whole-volume cell is one operation per
        plane it changed, and counts as saved only when every one of them was, so a cell half written is one that
        could not be applied and not one that was."""
        saved = {op["id"] for op in saved_masks}
        parts: dict[tuple[str, int], list[bool]] = {}
        for op in mask_ops:
            parts.setdefault(cls._cell_of(op), []).append(op["id"] in saved)
        return sum(1 for done in parts.values() if all(done))

    @classmethod
    def _applied_words(cls, comparison: roundtrip_compute.Comparison, saved_masks: list[dict]) -> str:
        """The mask operations that were saved, in words by cell: ``"3 cells redrawn, 1 added, 2 erased"``. A volume's cell
        drawn on several planes is one cell, and a delete that names a plane takes the cell off that plane only, so it is a
        redrawn cell and not an erased one."""
        added = {(p.cell[1], p.cell[2]) for p in comparison.mask_added}
        erased = {cls._cell_of(op) for op in saved_masks if op["op"] == "delete" and "plane_index" not in op}
        drawn = {cls._cell_of(op) for op in saved_masks if op["op"] == "paint" or "plane_index" in op}
        return roundtrip_compute.mask_words(len(drawn - added), len(drawn & added), len(erased))

    def _written(self, well: str, ops: list[dict]) -> int:
        """How many of *ops* the edits file holds now (by id); 0 when it cannot be read."""
        data_dir = self.rt.ctx.state.dataset.data_dir
        if not data_dir:
            return 0
        try:
            held = {op.get("id") for op in read_edits(Path(data_dir), well)}
        except (EditsFormatTooNew, EditsUnreadable, OSError):
            return 0
        return sum(1 for op in ops if op["id"] in held)

    def discard(self) -> None:
        """*Discard* (the notice's close symbol): the return is dropped and nothing is written."""
        rt = self.rt
        if rt.state != "returned" or rt.well is None or rt.fov is None:
            return
        self._finish(f"The returned corrections for {rt.well} · field {rt.fov} were discarded.")

    def _finish(self, sentence: str) -> None:
        """Consume the return, remove the bundle folder, go back to ``idle`` saying *sentence*, and offer the next one.

        Consuming comes first: ``returned/done.json`` is renamed to ``consumed.json``, so a folder that cannot be removed
        (on Windows the launcher's log may still be open) is never found again as a waiting return, by the next offer, a
        press of the send action or a restart. The sentence stays on the status line beside the next offer, if any.
        """
        rt = self.rt
        bundle, root = rt.bundle, rt._root()
        rt._epoch += 1                       # a read still running for this return is dropped when it lands
        self.hide()
        if bundle is not None and not self._consume(bundle):
            sentence += f" The return in {Path(bundle)} could not be marked as done and may be offered again."
        if bundle is not None and root is not None:
            try:
                safe_delete.safe_rmtree(bundle, inside=root)
            except (OSError, DeleteRefused) as exc:
                log.warning("The folder %s could not be removed: %s", bundle, exc)
                sentence += f" The working folder {Path(bundle)} could not be removed."
        rt._set_state("idle", sentence)
        if rt.offer_waiting_return():
            rt._say(f"{sentence} {rt.status_text()}")

    @staticmethod
    def _consume(bundle) -> bool:
        """Rename ``returned/done.json`` to ``returned/consumed.json``; ``False`` when that cannot be done."""
        done = Path(bundle) / bundle_compute.RETURNED_DIR / bundle_compute.DONE_FILE
        try:
            done.replace(done.with_name(CONSUMED_FILE))
        except FileNotFoundError:
            return True
        except OSError as exc:
            log.warning("The return in %s could not be marked as done: %s", bundle, exc)
            return False
        return True
