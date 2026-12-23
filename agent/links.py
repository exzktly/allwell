"""One step of an agent's work that takes the dataset another makes: what is known of that dataset before it is there.

A job leaves, beside its instructions, what its dataset will hold (``makes`` in ``job.json``): the folder, the wells with
their fields, the timepoints, channels and planes, how files are named, and which wells will have results. What follows is
planned against that. When its turn comes it is worked out again from the files, and what they hold is part of what the
plan's id stands for, so a step whose dataset turned out other than promised is refused.

A recipe is planned whole before any of it is started, so a step can also follow one that is only planned
(:func:`planned`).
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from agent import jobs, turns
from agent.protocol import Refused

#: What the steps planned so far will make, by the id each will have as a job.
_PLANNED: dict[str, dict] = {}


@dataclass(frozen=True)
class Link:
    """The job a step follows, and the dataset it makes."""

    job_id: str
    folder: Path
    makes: dict
    #: The dataset is not there yet, or not whole.
    waiting: bool


@contextlib.contextmanager
def planned() -> Iterator[dict[str, dict]]:
    """Within this, a step can follow one that is not a job yet, once it is in the dict this gives."""
    _PLANNED.clear()
    try:
        yield _PLANNED
    finally:
        _PLANNED.clear()


def follow(job_id: str) -> Link:
    """The dataset of *job_id*, or a refusal when it makes none or did not end whole."""
    if job_id in _PLANNED:
        return Link(job_id, Path(_PLANNED[job_id]["folder"]), _PLANNED[job_id], True)
    begun = jobs.asked(job_id)
    makes = begun.get("makes")
    if makes is None:
        raise Refused(f"Job {job_id} ({begun['title']}) makes no dataset that can be planned with before it is there. Wait until "
                      "it has ended (job_status), and then give the dataset's folder.")
    waiting = jobs.state(job_id) in jobs.LIVE
    if not waiting:
        turns.refuse_unless_whole(job_id)
    return Link(job_id, Path(makes["folder"]), makes, waiting)


def makes(folder: Path, *, wells: dict[str, int], channels: list[str], timepoints: list[str], z_planes: int,
          pixel_size_um: float | None, schema: str, separator: str, recorded: bool, analysed: list[str] | None = None,
          info: dict | None = None, names_timepoints: bool = True, sample: str | None = None,
          z_step_um: float | None = None) -> dict:
    """What a job's dataset will hold. *recorded*: an acquisition record. *analysed* are the wells that will have results,
    and *info* what the dataset's own record of them (``pipeline_info.json``) will say that a later step reads.
    *names_timepoints* is false where the job names the timepoints only once it has read every image: *timepoints* are then
    as many as there will be, and may be called otherwise. *sample* is the Sample Data sample it is, with its Z step, for a run
    with that sample's own settings."""
    return {"folder": str(folder), "wells": wells, "channels": channels, "timepoints": timepoints, "z_planes": z_planes,
            "pixel_size_um": pixel_size_um, "schema": schema, "separator": separator, "recorded": recorded,
            "analysed": analysed or [], "info": info or {}, "names_timepoints": names_timepoints,
            "sample": sample, "z_step_um": z_step_um}


def held_to(makes: dict, timepoints: list[str]) -> list[str] | str:
    """What a plan records of the *timepoints* it found: their names, or how many where the names were not promised."""
    return sorted(timepoints) if makes.get("names_timepoints", True) else f"{len(timepoints)}, named when the images are read"


def warning(makes: dict) -> list[str]:
    return [] if makes.get("names_timepoints", True) else [
        f"The timepoints are named by their acquisition times when all images have been read, so they may be called otherwise "
        f"than here ({', '.join(makes['timepoints'][:4])}, …). A step that names timepoints is then refused and has to be planned again."]
