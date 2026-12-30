"""What each well of an Analyze run has done, and what that says about it.

The Qt-free half of the run dashboard (``analyze/run_dashboard.py``): one :class:`Well` per well holding what the run's
progress events reported, and :class:`RunWells`, which records them and derives a well's dial fraction, its
:class:`Tone`, its glyph and its hover text. Nothing here draws.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from util.well_token import canonical_well_label

# Per-well transfer directions, as they arrive on a ``well_xfer`` event.
XFER_UP = "up"
XFER_DOWN = "down"

# Per-well completed milestones. Stages are tracked INDEPENDENTLY (not as a
# single "furthest" rank) because the order differs local vs remote: on a remote
# run the auto-threshold pass runs on the server *before* the local download, so
# "threshold" must not imply "download" (that made the Download count hit N/N
# before any file was fetched).
STAGE_KEYS = ("group", "upload", "active", "process", "track", "threshold", "download")

# Reaching one of these means the well's FOV-groups are all measured, so as far
# as *computing* goes its dial is full. ``group`` and ``upload`` deliberately
# are not here: a remote well reaches both before any of its images have been
# looked at. Reaching one of these does not settle the dial on its own either —
# a well that has computed still has its output to fetch, and while that fetch
# is in flight the dial shows the fetch.
COMPUTED_STAGES = ("process", "threshold", "download")

#: A well with a problem — it failed, or it finished with less output than it
#: had input (FOV-groups failed or never attempted, timepoints without rows,
#: nothing measured at all), or the run ended under it — is white, and its
#: glyph says which problem: a red ✕ for failed, a dark "!" for partial or
#: unfinished. One fill for every well that needs a look, which no other state
#: takes, and a glyph to tell the two apart, so that a red/green deficient
#: viewer can tell them from the run's other wells.
#: The glyph a partial or unfinished well carries, beside the failed ✕.
PARTIAL_GLYPH = "!"
FAILED_GLYPH = "✕"
#: The glyph of a well that was measured and not tracked (``RunWells.set_not_tracked_because``). The well keeps the fill
#: its lifecycle gives it, because its numbers are whole; only the mark and the hover text say it was not tracked.
NOT_TRACKED_GLYPH = "∅"
#: What a well's hover text says when the run ended while it was still going.
_UNFINISHED_NOTE = "the run ended before this well finished; it has no complete output"


class Reanchor(str, Enum):
    """Where the end-of-run re-anchoring has a finished nanowell well. The values are what the host reports."""

    HELD = "held"
    UNPLACED = "unplaced"
    START = "start"
    DONE = "done"
    UNCHANGED = "unchanged"
    FAILED = "failed"
    UNFINISHED = "unfinished"
    FETCHED = "fetched"
    SHORT = "short"


class Tone(Enum):
    """The state a well is painted in; the dashboard gives each a colour."""

    PENDING = "pending"
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    ON_SERVER = "on_server"
    DONE = "done"
    PROBLEM = "problem"


# What a well's hover text says when its end-of-run re-anchoring left it as it
# was, keyed by the outcome that did it.
_REANCHOR_LEFT_AS_IT_WAS = {
    Reanchor.FAILED: "re-anchoring failed; its unaddressed timepoints stay unaddressed",
    Reanchor.UNCHANGED: "re-anchoring placed none of its unaddressed timepoints; the result here stands",
    Reanchor.UNFINISHED: "the run ended before its re-anchoring did; its unaddressed timepoints stay unaddressed",
}


def canon_well(well_id: str) -> str:
    """Normalise a well token to ``A01`` form; '' if it isn't a well."""
    return canonical_well_label(well_id) or ""


@dataclass
class Well:
    """What the run has reported about one well."""

    reached: set[str] = field(default_factory=set)      # stages completed
    active: bool = False                                # processing now
    errored: bool = False
    unfinished: bool = False                            # the run ended under it
    refetch: bool = False                               # re-anchored on the server, not pulled again
    held: bool = False                                  # left to the run's final re-anchoring pass, not yet re-run
    # The timepoints the end-of-run re-anchoring is re-running it for. It outranks every stage the well reached before:
    # its data on disk is about to be replaced, and a well shown "downloaded" meanwhile looked exactly like a done one.
    reanchoring: str | None = None
    # Why re-anchoring left it as it was, or why its new output is not here (a short pull).
    reanchor_note: str | None = None
    partial: list[str] | None = None                    # what its output is missing, in the pipeline's words
    fov: tuple[int, int] | None = None                  # (done, total) FOV-groups
    fov_unit: str = "FOV"                               # "FOV" or "step": what ``fov`` counts
    # (timepoint, done, total): nanowells segmented so far in the step a nanowell well is in.
    sites: tuple[str, int, int] | None = None
    # (direction, fraction) of a transfer in flight. Set when a transfer starts and cleared when it reaches 1.0, so
    # presence *is* "this well is moving bytes at the moment".
    xfer: tuple[str, float] | None = None
    tracking_field: tuple[int, int] | None = None       # (field, fields) the tracking step is on
    untracked: int | None = None                        # fields the step ran over when none came out tracked
    not_tracked: str | None = None                      # why it was measured and not tracked


class RunWells:
    """The wells of one run. A well appears when the run first reports something about it."""

    def __init__(self, *, remote: bool = False, tracking: bool = False) -> None:
        self.remote = remote
        self.tracking = tracking
        self._wells: dict[str, Well] = {}

    def well(self, w: str) -> Well:
        """The state of *w*, to read: a well the run has said nothing about reads as blank, and is not recorded."""
        return self._wells.get(w) or Well()

    def _edit(self, w: str) -> Well:
        return self._wells.setdefault(w, Well())

    def reached(self, stage: str, w: str) -> bool:
        return stage in self.well(w).reached

    def done_wells(self, stage: str) -> set[str]:
        return {w for w, s in self._wells.items() if stage in s.reached}

    def count(self, stage: str) -> int:
        """Wells that reached *stage* — not counting, for the stages after
        computing, a well being re-anchored (it is computing again) or, for the
        download, one whose re-anchored output is not here yet."""
        return sum(1 for s in self._wells.values()
                   if stage in s.reached
                   and not (stage in COMPUTED_STAGES and s.reanchoring is not None)
                   and not (stage == "download" and s.refetch))

    # ── recording what the run reports ───────────────────────────────────
    def set_stage(self, w: str, stage: str) -> None:
        """Record that *w* reached *stage*. Each stage is tracked independently — reaching one does not imply another."""
        s = self._edit(w)
        if stage in ("process", "error"):
            # The well is over: a field the step was last heard on is not one it is still on (it died mid-well).
            s.tracking_field = None
        if stage == "error":
            s.errored = True
            s.active = False
        elif stage == "active":
            if not s.errored:
                s.active = True
                s.unfinished = False
        else:
            if stage == "download" and s.reanchoring is None:
                # A fetch after the re-run ended — the end-of-run retry of a
                # well whose first download failed — brought the re-anchored
                # output, so nothing is owed any more.
                s.refetch = False
            s.reached.add(stage)
            s.active = False
            if stage == "download":
                # The well is fetched, so the frozen download ring has done its
                # job; a transfer must not linger past the stage that ends it.
                s.xfer = None

    def set_tracking(self, w: str, field_: int, fields: int) -> None:
        self._edit(w).tracking_field = (int(field_), int(fields))

    def set_untracked(self, w: str, fields: int) -> None:
        s = self._edit(w)
        s.tracking_field = None
        s.untracked = int(fields)

    def set_not_tracked_because(self, w: str, why: str) -> None:
        s = self._edit(w)
        s.not_tracked = str(why)
        s.tracking_field = None

    def set_partial(self, w: str, why: str) -> None:
        s = self._edit(w)
        if s.partial is None:
            s.partial = []
        if why and why not in s.partial:
            s.partial.append(why)

    def set_not_started(self, w: str) -> None:
        s = self._edit(w)
        s.active = False
        s.fov = None
        s.sites = None

    def set_fov(self, w: str, done: int, total: int, unit: str) -> None:
        s = self._edit(w)
        if (s.fov or (None,))[0] != int(done):
            s.sites = None                  # a step completed ends whatever nanowell count was filling it
        s.fov = (int(done), int(total))
        s.fov_unit = unit

    def set_sites(self, w: str, timepoint: str, done: int, total: int) -> None:
        self._edit(w).sites = (str(timepoint), int(done), int(total))

    def set_reanchor(self, w: str, what: Reanchor, timepoints: str = "") -> None:
        s = self._edit(w)
        if what is Reanchor.HELD:
            # Its results are here and stand; its unaddressed timepoints wait for the last batch.
            s.held = True
            waiting = timepoints or "its unaddressed timepoints"
            s.reanchor_note = f"held for the end-of-run re-anchoring: {waiting} re-run once the last batch is done"
        elif what is Reanchor.UNPLACED:
            # The pass found no anchor for this timepoint from the plate; it says why, per timepoint.
            s.held = False
            earlier = (s.reanchor_note or "") if s.reanchoring is None else ""
            prefix = earlier + "; " if earlier.startswith("re-anchoring could not place") else ""
            s.reanchor_note = (prefix or "re-anchoring could not place ") + timepoints
        elif what is Reanchor.START:
            s.held = False
            s.reanchoring = timepoints
            s.reanchor_note = None
            s.fov = None                    # the re-run reports its own steps
            s.sites = None
        elif what is Reanchor.DONE:
            if s.reanchoring is not None:
                s.reanchoring = None
                if self.remote:
                    s.refetch = True
        elif what in _REANCHOR_LEFT_AS_IT_WAS:
            s.reanchoring = None
            s.reanchor_note = _REANCHOR_LEFT_AS_IT_WAS[what]
        elif what is Reanchor.FETCHED:
            s.refetch = False
            s.reanchor_note = None
        elif what is Reanchor.SHORT:
            s.reanchor_note = ("its re-anchored output did not all arrive; the copy here predates "
                               "the re-anchoring, and the remote keeps the new one")

    def set_transfer(self, w: str, direction: str, fraction: float) -> None:
        """Record a transfer's progress (0..1).

        An **upload** reaching 1.0 ends the transfer, and the well goes back to being described by the stages it has
        reached: a well is marked ``upload`` as rsync *starts* sending it, so holding the dial full afterwards would
        claim progress for a well that has not begun computing.

        A **download** reaching 1.0 ends nothing, because the well's zip is only the first of two transfers — its CSVs
        follow. The closing 1.0 is *ignored*: the ring freezes at the last fraction actually measured, so the well stays
        green and visibly short of full through the CSV pull, and only the ``download`` stage fills it. Dropping the
        entry would return the well to a full ring in the computed blue, and storing the 1.0 would fill it green; a
        frozen near-full ring is the only rendering true of both halves. A closing 1.0 with no prior tick creates
        nothing: a well whose size probe failed never had a dial.
        """
        frac = max(0.0, min(1.0, float(fraction)))
        s = self._edit(w)
        if frac >= 1.0:
            if direction == XFER_UP:
                s.xfer = None
        else:
            s.xfer = (direction, frac)

    def finish(self) -> list[str]:
        """The run is over, however it ended: a well still processing becomes *unfinished* and a transfer still recorded
        as in flight is dropped. Returns the wells whose picture changed."""
        changed = []
        for w, s in self._wells.items():
            if s.active:
                s.active = False
                s.unfinished = True
                changed.append(w)
        for w, s in self._wells.items():
            if s.xfer is not None:
                s.xfer = None
                changed.append(w)
        return changed

    def settle_reanchoring(self) -> list[str]:
        """A well still being (or waiting to be) re-anchored when the run ended never finished it, so it goes back to
        what it was and says so. Returns the wells whose picture changed."""
        changed = []
        for w, s in self._wells.items():
            if s.reanchoring is not None or s.held:
                s.reanchoring = None
                s.held = False
                s.reanchor_note = _REANCHOR_LEFT_AS_IT_WAS[Reanchor.UNFINISHED]
                changed.append(w)
        return changed

    # ── what follows from it ─────────────────────────────────────────────
    def partial_count(self) -> int:
        """Wells that finished with less output than input, or never finished."""
        return sum(1 for s in self._wells.values()
                   if (s.partial is not None or s.unfinished) and not s.errored)

    def untracked_count(self) -> int:
        """Wells that were measured and not tracked: the step could not run for them, or it ran and tracked none of
        their fields. A well with some fields tracked is not counted, and a failed well is counted as failed only."""
        return sum(1 for s in self._wells.values()
                   if (s.not_tracked is not None or s.untracked is not None) and not s.errored)

    def glyph(self, w: str) -> str | None:
        s = self.well(w)
        if s.errored:
            return FAILED_GLYPH
        if s.partial is not None or s.unfinished:
            return PARTIAL_GLYPH
        if s.not_tracked is not None:
            return NOT_TRACKED_GLYPH
        return None

    def is_partial(self, w: str) -> bool:
        """Whether the well is to be *painted* partial: short of its input and
        finished computing (a partial well still computing is computing), or
        left unfinished by the end of the run."""
        s = self.well(w)
        if s.unfinished:
            return True
        return s.partial is not None and any(stage in s.reached for stage in COMPUTED_STAGES)

    def fraction(self, w: str) -> float | None:
        """How far through its current stage this well is, for the plate's dial.

        The hue says which stage the well is in; it cannot say how far through
        that stage it is. The dial answers that, for whichever stage the well is
        actually inside:

        * a transfer in flight — bytes sent of the well's input zip while it
          uploads, bytes landed of its output zip while it downloads. A download
          outranks everything else the well has done, because a well being
          fetched has by definition already computed;
        * computing — FOV-groups measured out of the well's total;
        * anything else it has reached — full once computed, empty once it has
          entered a stage without finishing any of it.

        A completed stage alone is not "done": on a remote run every well
        reaches ``upload`` long before it computes.

        ``None`` means no dial at all, and covers exactly two cases: a well
        that has not started (nothing but grouping done, or not even that), and
        one that errored — a partial ring beside the ✕ would suggest it is
        still going.
        """
        s = self.well(w)
        if s.errored:
            return None
        if s.reanchoring is not None:
            # Its own steps and nanowells, as any computing well's — not the
            # full dial of the stages it had reached before the re-run.
            done, total = s.fov or (0, 0)
            if total <= 0:
                return 0.0
            return _within_step(s, done, total)
        if s.refetch:
            return 1.0                      # computed again, on the server
        computed = any(stage in s.reached for stage in COMPUTED_STAGES)
        if s.xfer is not None:
            direction, frac = s.xfer
            # A download in flight describes the well better than any earlier
            # stage does: the compute is over, and the fetch is the wait.
            if direction == XFER_DOWN and "download" not in s.reached:
                return frac
            # An upload only speaks for a well that has not moved past it.
            if direction == XFER_UP and not s.active and not computed:
                return frac
        if s.tracking_field is not None and s.active:
            # In the tracking step: fields linked of the well's fields. The line names the field starting, so the
            # fields before it are the ones done. Every stage recorded, ``track`` and ``process`` included, ends
            # ``active``, so a well past the step falls through to its full dial, as does one whose step ended with
            # none tracked. A step never prints a field line for a well of no fields; the guard only keeps a
            # malformed line from dividing by zero.
            field_, fields = s.tracking_field
            return max(0.0, min(1.0, (field_ - 1) / fields)) if fields > 0 else 0.0
        if computed:
            # Full regardless of the last FOV count. A well that finished with
            # some groups failed stops at, say, 3/12, and leaving the dial
            # there would read as still-running forever — the shortfall is
            # reported as a partial well elsewhere, which is where it belongs.
            return 1.0
        done, total = s.fov or (0, 0)
        if total > 0:
            return _within_step(s, done, total)
        # Computing, with no group finished yet: an empty dial, not a plain
        # disc, which would say nothing about how far in it was.
        if s.active:
            return 0.0
        # Uploaded and waiting its turn: a *full* dial. Its archive is on the
        # remote in full, and the dial has just spent the whole upload filling
        # with the bytes sent, so returning 0.0 would empty the well at the
        # instant the upload completed. A full dial therefore means "uploaded"
        # or "computed" depending on the well's colour.
        if "upload" in s.reached:
            return 1.0
        return None

    def tone(self, w: str) -> Tone | None:
        """The state to paint a well in, honouring the remote vs local lifecycle.

        Done means "done with the data on your machine": for a remote run that
        is the *download*, not the (server-side) threshold; for a local run it
        is the threshold. On-server is "computed but the data isn't local yet"."""
        s = self.well(w)
        if s.errored:
            return Tone.PROBLEM
        if s.reanchoring is not None:
            return Tone.PROCESSING                          # computing again
        if s.refetch:
            return Tone.ON_SERVER                           # re-anchored on the server, not pulled again yet
        if self.is_partial(w) and not (self.remote and s.xfer is not None):
            # Finished short of its input, or left unfinished — never in the
            # state a whole well takes. A download in flight still shows the
            # download, which is what the well is doing.
            return Tone.PROBLEM
        if not self.remote:
            if "threshold" in s.reached:
                return Tone.DONE
            if "process" in s.reached:
                return Tone.ON_SERVER
            if s.active:
                return Tone.PROCESSING
            return Tone.PENDING if "group" in s.reached else None
        # A transfer in flight is painted in the state it is travelling TOWARD,
        # not the one the well is leaving. The dial fills from a light tint of
        # its colour to the full one, so painting a download in the "on server"
        # blue made the well fill blue-into-blue; it holds that blue while it
        # waits on the server and fills the done colour as it lands.
        if s.xfer is not None and "download" not in s.reached:
            direction, _frac = s.xfer
            if direction == XFER_DOWN:
                return Tone.DONE                            # filling toward local
            if direction == XFER_UP and not s.active:
                return Tone.UPLOADED                        # filling toward the remote
        if "download" in s.reached:
            return Tone.DONE                                # fetched locally
        if "process" in s.reached or "threshold" in s.reached:
            return Tone.ON_SERVER                           # computed on server, awaiting fetch
        if s.active:
            return Tone.PROCESSING
        if "upload" in s.reached:
            # On the remote, waiting its turn. Not the processing tone: a plate
            # mid-run would then be a solid block of one colour that said
            # nothing about which wells were actually being worked on.
            return Tone.UPLOADED
        return Tone.PENDING if "group" in s.reached else None

    def detail(self, w: str) -> str:
        """The numbers behind a well's dial, for its hover text.

        The dial is a proportion, and a proportion cannot be counted off a
        circle — this is where the counts live.
        """
        s = self.well(w)
        if s.reanchoring is not None:
            done, total = s.fov or (0, 0)
            count = (f", {s.sites[0]}: {s.sites[1]}/{s.sites[2]} nanowells segmented" if s.sites is not None
                     else (f", step {done}/{total}" if total else ""))
            return (f" — re-anchoring {s.reanchoring or 'its unaddressed timepoints'} "
                    f"from the plate's other wells{count}")
        if s.reanchor_note is not None:
            return f" — {s.reanchor_note}"
        if s.refetch:
            return (" — re-anchored on the server; its output is downloaded again when its batch or the "
                    "run ends")
        if s.xfer is not None:
            direction, frac = s.xfer
            verb = "uploading" if direction == XFER_UP else "downloading"
            return f" — {verb} {int(round(frac * 100))}%"
        if s.untracked is not None:
            return f" — not tracked (0 of {s.untracked} fields)"
        if s.tracking_field is not None and "track" not in s.reached:
            return f" — tracking field {s.tracking_field[0]}/{s.tracking_field[1]}"
        done, total = s.fov or (0, 0)
        if total > 0 and not any(stage in s.reached for stage in COMPUTED_STAGES):
            if s.sites is not None:
                return f" — step {done + 1}/{total}, {s.sites[0]}: {s.sites[1]}/{s.sites[2]} nanowells segmented"
            return f" — {s.fov_unit} {done}/{total}"
        return ""

    def tooltip(self, w: str, shown_as: str) -> str:
        """The hover text of well *w*; *shown_as* is the label to use when *w* is not a well token."""
        s = self.well(w)
        if s.errored:
            return f"{w or shown_as}: failed"
        not_tracked = f" — not tracked: {s.not_tracked}" if s.not_tracked is not None else ""
        if s.unfinished:
            done, total = s.fov or (0, 0)
            got = f" ({s.fov_unit} {done}/{total} reached)" if total else ""
            return f"{w}: unfinished — {_UNFINISHED_NOTE}{got}{not_tracked}"
        if self.is_partial(w):
            # Where the well is, then what its output is missing — every
            # shortfall the pipeline named, in its own words.
            where = "" if not self.remote else (", fetched locally" if "download" in s.reached else ", on server")
            return f"{w}: partial{where} — {'; '.join(s.partial)}{not_tracked}"
        if s.reanchoring is not None:
            state = "processing again"
        elif s.refetch:
            state = "on server"
        elif self.remote and "download" in s.reached:
            state = "fetched locally"
        elif "threshold" in s.reached:
            state = "thresholded" + ("" if self.remote else " — complete")
        elif "process" in s.reached:
            state = "processed"
        elif s.active:
            state = "processing"
        elif "upload" in s.reached:
            state = "uploaded"
        elif "group" in s.reached:
            state = "grouped"
        else:
            state = "pending"
        missing = f" — {'; '.join(s.partial)}" if s.partial is not None else ""
        return f"{w or shown_as}: {state}{self.detail(w)}{missing}{not_tracked}"


def _within_step(s: Well, done: int, total: int) -> float:
    """``done`` steps of ``total``, plus the share of the current step its nanowells have been segmented."""
    _tp, seg, of = s.sites or ("", 0, 1)
    return max(0.0, min(1.0, (done + seg / of) / total))
