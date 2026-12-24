"""Going on with an unfinished run, for an AI agent: *Resume* of the Analyze page, worked out as a plan.

What can be resumed is what the page offers for the dataset (``AnalyzeSuspendMixin._journal_offers``), whether the person's
window or an agent's job began it, and however it ended. The run journal in the results folder says which run that was and
with which settings; the index of the app and that of the agent worker are read as one (``services.run_journal``).

**It starts nothing.** The answer is ``plan_run``'s own, with the arguments of the ``start_run`` that goes on: a resumed run
is approved like any other, on the same form, and refused like any other when something has changed since.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

from agent import app_jobs, jobs, plans
from agent.protocol import PlanResume, PlanRun, Refused, RunSettings, read_params
from analyze.agent_run import HERE
from analyze.agent_run import plan as plan_run
from analyze.suspend import AnalyzeSuspendMixin
from services import run_journal
from services.input_resolution_service import resolve_input_output
from services.suspend_record import same_dir

#: The form's *Existing output*, and what of it Resume uses.
_EXISTING, _FILL_IN = "analyze_existing_output", "incremental"


def plan(request: PlanResume) -> dict:
    """What going on with the unfinished run in *request*'s folder would do."""
    folder = plans.absolute(request.path, "path")
    try:
        _input, out = resolve_input_output(folder)
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    journal, offer = _unfinished(folder, out)
    asked, answer = _as_asked(folder, out, journal)
    if answer["plan_id"] and answer["would_do"]["replaces_wells"] and _fills_in(journal.spec):
        # As Resume does: a well left part-way is measured where it lacks something, not again from the start.
        settings = dataclasses.replace(asked.settings, other={**asked.settings.other, _EXISTING: _FILL_IN})
        asked = dataclasses.replace(asked, settings=settings)
        answer = plan_run(asked)
    return {**answer, "resumes": {"run": offer.kicker, "which": offer.title, "said": f"{offer.detail}{journal.tally()}"},
            "start_with": {"path": asked.path, "run_on": asked.run_on, "settings": {
                name: value for name, value in dataclasses.asdict(asked.settings).items() if value not in (None, {}, False)}}}


def _unfinished(folder: Path, out: Path) -> tuple[run_journal.RunJournal, object]:
    working = jobs.writing_in(out)
    if working:
        raise Refused(f"Job {working} is at work in {out}, or waits to be. Look at it with job_status.", [working])
    journal, offers = run_journal.read_journal(out), AnalyzeSuspendMixin._journal_offers(only_dir=str(out))
    if offers and journal is not None:
        return journal, offers[0]
    if journal is None or not journal.is_unfinished:
        raise Refused(f"{folder} has no unfinished run. plan_run plans a new one.")
    if journal.queued:
        raise Refused("The unfinished run of this dataset is a job of the person's own Job Queue, which offers it again itself. They "
                      "can start it there.")
    raise Refused(f"The unfinished run of {folder} is not one that All-Well offers to resume: it is still going on, or the person "
                  "discarded the offer, or it is too old to be on record. plan_run plans a run that keeps the finished wells.")


def _fills_in(spec: dict) -> bool:
    """Whether Resume adds to a well that was part-way. A run that tracks cells goes by whole wells
    (``analyze.run_spec.tracked_resume_note``), and so does a nanowell run on a host (``services.remote_run_state``). One
    that was to replace results still has the old ones in the wells it did not reach, and those are not to be added to."""
    opts = spec.get("opts") or {}
    on_a_host = bool(str(spec.get("remote_name") or "").strip())
    return not (str(opts.get("track") or "").strip() or opts.get("force") or (opts.get("nanowell_format") and on_a_host))


def _as_asked(folder: Path, out: Path, journal: run_journal.RunJournal) -> tuple[PlanRun, dict]:
    """The run again, as a request that keeps what is finished, and its plan: its own where an agent asked for it, else what its recorded
    settings are as one. Refused where the two would not be the same run."""
    opts = dict(journal.spec.get("opts") or {})
    own = _of_an_agent(folder, out, journal)
    if own is not None:
        answer, lost = _planned(own, app_jobs.compared_of(opts))
        if not lost:
            return own, answer
    plain = {**opts, "raw": str(folder), "force": False, "incremental": False, "force_wells": []}
    step = app_jobs.request_of("analyze", {**journal.spec, "opts": plain}, [])
    answer, lost = _planned(step.request, step.opts)
    if lost:
        raise Refused(f"The unfinished run was started with settings that cannot be taken over by themselves: {', '.join(lost)}. "
                      "Either the person resumes it in All-Well, on the Analyze page, or you plan it with plan_run and give those "
                      "settings too, by the names list_run_settings has for them, and with replace left out.")
    return step.request, answer


def _planned(request: PlanRun, compared: dict) -> tuple[dict, list[str]]:
    """*request*'s plan, and what of the options *compared* it would have another value for."""
    answer = plan_run(request)
    if answer["plan_id"] is None:
        return answer, []           # its questions are the answer
    return answer, app_jobs.other_options(compared, plans.recall(answer["plan_id"], "run")["settings"])


def _of_an_agent(folder: Path, out: Path, journal: run_journal.RunJournal) -> PlanRun | None:
    """What an agent asked for, if a job of its own is the run of *journal*."""
    where = str(journal.spec.get("remote_name") or "").strip() or HERE
    for job_id in jobs.every():         # newest first
        begun = jobs.asked(job_id)
        if begun["kind"] != "run" or not same_dir(begun["writes"], str(out)) or begun["created"] > journal.opened_at:
            continue
        said = {k: v for k, v in begun["instructions"].items() if k in {f.name for f in dataclasses.fields(PlanRun)}}
        request = read_params(PlanRun, said)
        other = {k: v for k, v in request.settings.other.items() if k != _EXISTING}
        settings: RunSettings = dataclasses.replace(request.settings, other=other)
        if request.after_job is not None:       # read by the names that job gave the images
            opts = journal.spec.get("opts") or {}
            settings = dataclasses.replace(settings, filename_schema=opts.get("filename_schema"),
                                           filename_separator=opts.get("filename_sep"))
        if request.run_on not in (None, where):
            return None             # that job's own run ended long ago, and somebody ran the plate elsewhere since
        return dataclasses.replace(request, path=str(folder), after_job=None, settings=settings, replace=False)
    return None
