"""StarDist on single frames for ``try_segmentation``, in a job of its own.

The page segments on a thread beside its window. The agent's worker answers one request at a time and is ended when one
takes too long, and the first segmentation of a process alone loads TensorFlow, so here it is a job (``agent/jobs.py``)
that nobody has to approve: it reads images and writes nothing in a dataset.

What is segmented is handed over as a file, and what was found is kept as one, both in the worker's state folder. A result
is named by the pixels, the two thresholds and the app's version, so asking the same thing twice segments once, and a
result can never be taken for that of other pixels or settings. The segmentation is ``services.frame_preview``'s, the
page's own, which runs the pipeline's.
"""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from agent import jobs
from agent.protocol import Refused
from util.aw_safe import swallow

if TYPE_CHECKING:
    from agent.job_process import Job

KIND = "segmentation-try"
#: A lane of its own: tries take turns with each other, and with nothing else. A person can press Segment during a run too.
LANE = "try"
#: Results kept. One of 2048 x 2048 pixels is some hundred kilobytes.
KEEP = 100
#: A file younger than this is never cleared away: another worker may be about to use it.
_YOUNG_S = 600.0

_INSTALL = ("StarDist is not installed where All-Well runs ({missing} missing), so nothing can be segmented here. Install what "
            "All-Well's requirements.txt lists into the Python that All-Well runs with, or use the packaged app. An analysis on "
            "a saved connection can still use StarDist there.")
_DOWNLOAD = ("StarDist's model is not on this computer yet, and this would download it from the internet into {folder}. An "
             "analysis on this computer needs it too. Tell the person, and ask again with download_model true.")
_IF_IT_STOPS = "Ask try_segmentation for the same thing again to start it anew."


@dataclass(frozen=True)
class Wanted:
    """One frame to segment, already corrected, at two thresholds; ``None`` is the model's own."""

    frame: np.ndarray
    prob: float | None = None
    nms: float | None = None


@dataclass(frozen=True)
class Found:
    labels: np.ndarray
    #: How long StarDist took for this frame, without loading it.
    seconds: float
    #: The model's own thresholds.
    model_prob: float | None
    model_nms: float | None
    #: Whether an earlier request had it segmented.
    earlier: bool


@dataclass(frozen=True)
class Going:
    """Not there yet: the job that is at it."""

    job_id: str
    state: str
    stage: str | None


def _folder() -> Path:
    return jobs.gui_state_dir() / "tries"


def _files(wanted: Wanted) -> tuple[Path, Path]:
    """``(the frame, what was found in it)``."""
    from version import __version__

    frame = np.ascontiguousarray(wanted.frame)
    pixels = hashlib.sha256(f"{frame.shape} {frame.dtype.str}".encode() + frame.tobytes()).hexdigest()[:32]
    asked = hashlib.sha256(f"{pixels} {wanted.prob!r} {wanted.nms!r} {__version__}".encode()).hexdigest()[:32]
    return _folder() / f"{pixels}.npy", _folder() / f"{asked}.npz"


def segmented(wanted: list[Wanted], *, reads: Path, title: str, download_model: bool, job_id: str | None) -> list[Found] | Going:
    """What StarDist finds in each of *wanted*, or the job that is still at it. *reads* is the folder the images are in.

    *job_id* is a job an earlier answer named: how that one ended is said, where without it a failed one is begun again.
    """
    files = [_files(w) for w in wanted]
    missing = [(w, frame, found) for w, (frame, found) in zip(wanted, files, strict=True) if not found.is_file()]
    if not missing:
        return [_read(found, earlier=job_id is None) for _frame, found in files]
    names = {str(found) for _w, _frame, found in missing}
    if job_id is not None:
        going = _asked_of(job_id, names)
        if going is not None:
            return going
    for known in jobs.every():
        begun = jobs.read(jobs.jobs_dir() / known / "job.json")
        if begun is not None and begun["kind"] == KIND and names <= _names(begun) and jobs.state(known) in jobs.LIVE:
            return _going(known)
    _refuse_unless_it_can(download_model)
    _clear_away()
    return _begin(missing, reads, title)


def _names(begun: dict) -> set[str]:
    return {item["found"] for item in begun["instructions"]["frames"]}


def _going(job_id: str) -> Going:
    status = jobs.status(job_id)
    return Going(job_id, status["state"], (status["progress"] or {}).get("stage"))


def _asked_of(job_id: str, names: set[str]) -> Going | None:
    begun = jobs.asked(job_id)
    if begun["kind"] != KIND or not names <= _names(begun):
        raise Refused(f"Job {job_id} is not segmenting what this request asks for. Leave job_id out.")
    status = jobs.status(job_id)
    if status["state"] in jobs.LIVE:
        return _going(job_id)
    if status["state"] != jobs.DONE:
        raise Refused(f"StarDist did not finish (job {job_id} is \"{status['state']}\"): {status['error']}")
    return None         # done, and what it found has been cleared away since


def _refuse_unless_it_can(download_model: bool) -> None:
    from pipeline.stardist_cache import _stardist_cache_models_dir, pretrained_weights
    from services.frame_preview import missing_stardist_deps

    if missing := missing_stardist_deps():
        raise Refused(_INSTALL.format(missing=", ".join(missing)))
    if not download_model and not pretrained_weights():
        raise Refused(_DOWNLOAD.format(folder=_stardist_cache_models_dir()))


def _begin(missing: list[tuple[Wanted, Path, Path]], reads: Path, title: str) -> Going:
    _folder().mkdir(parents=True, exist_ok=True)
    frames = {}
    for wanted, frame, found in missing:
        if not frame.is_file():
            _written(frame, lambda fh, w=wanted: np.save(fh, w.frame))
        else:
            os.utime(frame)         # young again, so that nobody clears it away before the job has read it
        frames[str(found)] = {"frame": str(frame), "prob": wanted.prob, "nms": wanted.nms, "found": str(found)}
    status = jobs.start(KIND, {"frames": list(frames.values())}, title=title, writes=None, reads=[reads], lane=LANE,
                        if_it_stops=_IF_IT_STOPS, brief=True)
    return _going(status["job_id"])


def _written(path: Path, fill) -> None:
    """*path* whole or not at all."""
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    with open(part, "wb") as fh:
        fill(fh)
    os.replace(part, path)


def _read(path: Path, *, earlier: bool) -> Found:
    def number(name: str) -> float | None:
        value = float(held[name])
        return None if np.isnan(value) else value

    with np.load(path, allow_pickle=False) as held:
        found = Found(held["labels"], number("seconds"), number("model_prob"), number("model_nms"), earlier)
    os.utime(path)
    return found


def _clear_away() -> None:
    """Drop every frame no job still needs, and all but the :data:`KEEP` newest results."""
    needed = set()
    for job_id in jobs.every():
        begun = jobs.read(jobs.jobs_dir() / job_id / "job.json")
        if begun is not None and begun["kind"] == KIND and jobs.state(job_id) in jobs.LIVE:
            needed |= {name for item in begun["instructions"]["frames"] for name in (item["frame"], item["found"])}
    with swallow("clearing away earlier segmentation tries"):
        held = sorted(_folder().glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
        kept = {p for p in held if p.suffix == ".npz"} - set([p for p in held if p.suffix == ".npz"][KEEP:])
        for path in held:
            if path not in kept and str(path) not in needed and time.time() - path.stat().st_mtime > _YOUNG_S:
                path.unlink()


# ── the job ─────────────────────────────────────────────────────────────────

def run(instructions: dict, job: Job) -> dict:
    """Segment each frame of *instructions* and keep what was found (``agent/job_process.py``)."""
    from agent.job_process import Stopped
    from pipeline.stardist_cache import pretrained_weights
    from services import frame_preview

    frames = instructions["frames"]
    had_the_model = bool(pretrained_weights())
    for done, item in enumerate(frames):
        if job.stop_asked():
            raise Stopped(f"It was stopped after {done} of {len(frames)} segmentations.")
        began = [time.perf_counter()]

        def stage(name: str, at=done, clock=began) -> None:
            clock[0] = time.perf_counter()
            first = name == frame_preview.STAGE_LOADING and not had_the_model
            job.progress(done=at, total=len(frames), unit="frames",
                         stage="downloading the StarDist model" if first else name)
            job.flush()

        labels = frame_preview.segment_frame(np.load(item["frame"], allow_pickle=False), prob_thresh=item["prob"],
                                             nms_thresh=item["nms"], on_stage=stage)
        seconds = time.perf_counter() - began[0]
        model = [np.nan if v is None else v for v in (frame_preview.model_prob_threshold(), frame_preview.model_nms_threshold())]
        _written(Path(item["found"]), lambda fh, found=labels, s=seconds, m=model: np.savez_compressed(
            fh, labels=found, seconds=s, model_prob=m[0], model_nms=m[1]))
    job.progress(done=len(frames), total=len(frames), unit="frames", stage=None)
    return {"segmented": len(frames)}
