"""An analysis run, asked for by an AI agent: what it would do, starting it, and the job that does it.

The Analyze pane's own run behind three questions of the agent worker (``allwell_agent.py``), as
``datasets/agent_conversion.py`` is the converters': the form's options (``analyze.agent_run_settings``), a
``services.run_spec.RunSpec`` of them, and ``services.pipeline_runner.PipelineRunner``, on this computer, on a host the
person saved, or through its Slurm. No window is built. A run is planned, the person approves the plan in their own
client, and what runs is what was approved: starting works everything out again and so does the job, and a plan's id is a
digest of the options, the target, the input files and the wells whose results would be written over.

**Results are replaced only by name.** A well whose results are here is either finished under these very settings, and
then left alone, or named in the plan as replaced. With *Existing output* on *Fill in what's missing* it is named as one
whose results are added to, and a well measured under other settings is refused, as the pipeline would refuse it.

**Raw images are only read.** The pipeline writes in ``out`` beside ``in``, so what is checked is that ``out`` really is
another place (:func:`_keep_off_the_raw_images`), through links, before anything is planned and again inside the job.

**A connection is a name.** The agent gives one the person saved and is told what kind it is. Keys, launch commands and
everything else in ``remotes.toml`` stay here, and a host that wants a password is an answer and never a wait: every
``ssh`` the app starts is told to ask nothing.
"""

from __future__ import annotations

import contextlib
import dataclasses
import importlib.util
import os
import queue
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from agent import app_jobs, jobs, links, open_windows, plans, preferences, samples
from agent.job_process import Failed, Job, Short, Stopped, Suspended
from agent.protocol import ListRunSettings, PlanRun, Refused, RunSettings, StartRun, need, read_params
from agent.unfinished import refuse_unfinished_copy, unfinished_addition
from analyze import tracking_hook
from analyze.agent_form import FOLDERS, role_name, settings_of
from analyze.agent_inspect import image_of, pixel_size_um, tiles_need_describing
from analyze.agent_anchor_rerun import anchors_told, settle_rerun, unused_anchors_note
from analyze.agent_run_settings import GRID, SAID, Dataset, Settled, by_origin, defaults_of, settle
from analyze.nanowell_hook import nanowell_modules
from analyze.run_spec import _earlier_run_still_alive
from analyze.z_stack_controls import scan_facts
from pipeline.completeness import wells_with_output
from pipeline.czi_set import natural_key
from pipeline.pipeline_info_schema import schema_index_block
from pipeline.well_skip import finished_output, skip_wells_scope
from services.input_resolution_service import probe_z_stacks, resolve_input_output, unfinished_dataset_note
from services.pipeline_runner import PipelineRunner, ProgressTracker, is_transient_progress, parse_well_transfer
from services.pipeline_service import build_pipeline_args, find_pipeline_script
from services.job_lanes import LOCAL, REMOTE
from services.remote_config import (RemoteHost, launcher_time_seconds, left_out_refusal, load_remotes, opening_remote,
                                    render_slurm_time)
from services.remote_finished_wells import finished_here
from services.run_detect import DetectionError, read_names
from services.run_spec import RunSpec
from services.tracking_env import refusal, static_problem
from util.acquisition_record import RECORD_FILENAME, AcquisitionRecordError, new_record, new_timepoint
from util.channel_roles import quantified_channel_tokens
from util.schema import DEFAULT_SCHEMA, DEFAULT_SEP, SCHEMA_FIELDS, parse_schema, validate_schema
from util.well_token import canonical_well_label

#: What the agent calls a run that goes to no connection.
HERE = preferences.HERE
#: How long a host has to answer that it lets the person in.
SIGN_IN_LIMIT_S = 30.0
#: What ssh prints when a host wants something only a person can give.
_WANTS_A_PERSON = re.compile(r"permission denied|host key verification failed|remote host identification has changed"
                             r"|too many authentication failures|passphrase|keyboard-interactive|password", re.IGNORECASE)
_LOOK_EVERY_S = 0.5
#: How long after a host could not be asked to suspend a run it is asked again.
_ASK_TO_SUSPEND_AGAIN_S = 15.0


@dataclass
class _Worked:
    """A request worked out against the disk as it is now."""

    folder: Path
    input: Path
    output: Path
    data: Dataset
    settled: Settled
    #: ``None`` for this computer.
    host: RemoteHost | None
    questions: list[dict]
    #: The job whose dataset this is, when it was asked for by one.
    link: links.Link | None = None
    #: Where it goes, as an answer says it (:func:`_goes_to`).
    goes_to: dict = field(default_factory=dict)
    files: list[Path] = field(default_factory=list)
    to_run: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    replaced: list[str] = field(default_factory=list)
    #: Wells whose missing images are measured and added to the results that are there.
    added_to: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: The anchors a run for anchors is made for, of the wells it runs; ``None`` for any other run.
    anchors: list[dict] | None = None

    @property
    def waiting(self) -> bool:
        """The dataset is still being made."""
        return self.link is not None and self.link.waiting

    @property
    def after_job(self) -> str | None:
        return self.link.job_id if self.link else None

    @property
    def spec(self) -> RunSpec:
        """What the Analyze form would collect with these values in it and nothing detected again at the start."""
        state = self.settled.form._form_state
        return RunSpec(opts=dict(self.settled.opts), remote_name=self.host.name if self.host else None,
                       cleanup_remote="all" if state.cleanup_remote else "none", dry_run_cleanup=state.dry_run_cleanup)

    def record(self) -> dict:
        """What the plan's id is a digest of."""
        data, spec = self.data, self.spec
        found = {} if self.link is None else {"found": {
            "the wells": sorted(data.wells), "the timepoints": links.held_to(self.link.makes, data.timepoints),
            "the channels": sorted(data.channels),
            "the planes of each Z stack": data.z_planes,
            "the pixel size in µm": data.pixel_size_um and round(data.pixel_size_um, 6)}}
        return {"work": "run", **found, "output": str(self.output),
                "output_is_really": str(self.output.resolve()), "run_on": self.goes_to, "to_run": self.to_run,
                "settings": {**spec.to_json()["opts"], "cleanup_remote": spec.cleanup_remote,
                             "dry_run_cleanup": spec.dry_run_cleanup},
                "kept": self.kept, "replaced": self.replaced, "added_to": self.added_to,
                **({} if self.anchors is None else {"anchors": self.anchors}),
                # The files of a dataset still being made are for the job that makes it to answer for: it has its own plan.
                "files": {"after": self.after_job} if self.after_job else plans.identities(self.files)}

    @property
    def id(self) -> str:
        return plans.plan_id(self.record())


# ── where it can run ────────────────────────────────────────────────────────

def _saved() -> dict[str, RemoteHost]:
    try:
        return load_remotes()
    except (ValueError, OSError) as exc:
        raise Refused(f"The saved connections could not be read: {exc}") from exc


def need_connection(name: str, allowed, what: str = "saved connection") -> str:
    """:func:`agent.protocol.need` for a saved connection: one whose entry is left out is refused for that, not as unknown."""
    allowed = list(allowed)
    if name not in allowed and (why := left_out_refusal(name)):
        raise Refused(why, allowed)
    return need(name, allowed, what)


def _target(host: RemoteHost | None) -> dict:
    """What a target is, in what may be told of it: no key, no path, and of a launch command only what it asks for."""
    if host is None:
        return {"name": HERE, "kind": HERE}
    if not host.compute_launcher.strip():
        return {"name": host.name, "kind": "ssh", "host": host.ssh_alias}
    from services.remote_batch_auto import launcher_resources
    from services.remote_hold import HoldError, sbatch_options

    try:
        partition = sbatch_options(host.compute_launcher)[2]
    except HoldError:
        partition = ""          # a launch command of another kind; Slurm is what the form calls every one of them
    asks, limit = launcher_resources(host.compute_launcher), launcher_time_seconds(host.compute_launcher)
    return {"name": host.name, "kind": "slurm", "host": host.ssh_alias, "partition": partition or None,
            "time_limit": render_slurm_time(limit) if limit else None, "cpus": asks.cpus, "gpus": asks.gpus}


def targets() -> dict:
    """This computer and every saved connection."""
    return {"targets": [_target(None), *(_target(host) for host in _saved().values())]}


def _goes_to(host: RemoteHost | None, keep_node: bool | None) -> dict:
    """What an answer says of where a run goes: :func:`_target`, and under ``keeps_a_node`` the node it asks for and leaves there
    when it ends, ``None`` when it asks for one of its own that goes with it."""
    from services.remote_hold import can_request, hold_time_limit_s

    can, why_not = (False, "Only a Slurm connection keeps a node.") if host is None else can_request(host)
    if keep_node and not can:
        raise Refused(f"keep_node does not apply to {host.name if host else HERE}: {why_not}")
    if not can or not (host.keep_node if keep_node is None else keep_node):
        return _target(host) | {"keeps_a_node": None}
    return _target(host) | {"keeps_a_node": {"time_limit_min": hold_time_limit_s(host, None) // 60,
                                             "idle_release_min": int(host.granted_idle_release_min)}}


def _where(run_on: str | None) -> RemoteHost | None:
    """The host a request means, ``None`` for this computer. One that names no place runs where the form's *Run on* opens
    (``opening_remote``): on the first saved connection, and here when there is none, unless the person chose a place on the
    MCP window. The form the person approves names it. A connection that cannot be used is refused, never run here."""
    saved = _saved()
    chosen = preferences.run_on() if run_on is None else None
    if chosen is not None:
        if chosen not in (HERE, *saved):
            why = left_out_refusal(chosen)
            gone = f"it cannot be used: {why}" if why else "there is no such connection any more."
            raise Refused(f"The person chose {chosen} on All-Well's MCP window as the place for runs, and {gone} "
                          "Ask them where this should run.", [HERE, *saved])
        return saved.get(chosen)
    if run_on is None:
        first = opening_remote(list(saved))
        if first is not None and first not in saved:
            raise Refused(f"{left_out_refusal(first)} Ask the person where this should run.", [HERE, *saved])
        return saved.get(first)
    need_connection(run_on, [HERE, *saved], "place to run")
    return saved.get(run_on)


def _needs_sign_in(host: RemoteHost) -> str:
    return (f"{host.name} ({host.ssh_alias}) did not let All-Well in without a person: it wants a password, a passphrase or "
            "a confirmation, or refuses the saved key. The person must sign in themselves, in a terminal or in All-Well's "
            "Manage Remotes; then try again. Do not ask them for a password or a key.")


def _check_sign_in(host: RemoteHost) -> None:
    """Refuse a host that will not let the app in by itself, now and not after an upload was prepared."""
    from services.remote_transport import ssh_control

    try:
        answer = ssh_control(host, ["true"], check=False, timeout_s=SIGN_IN_LIMIT_S, what="signing in")
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        raise Refused(f"{host.name} ({host.ssh_alias}) could not be reached: {exc}") from exc
    if answer.returncode == 0:
        return
    said = " ".join((answer.stderr or answer.stdout or "").split())
    if _WANTS_A_PERSON.search(said):
        raise Refused(_needs_sign_in(host))
    raise Refused(f"{host.name} ({host.ssh_alias}) could not be reached: {said or f'ssh ended with {answer.returncode}'}")


# ── the dataset ─────────────────────────────────────────────────────────────

def _raw_places(input_dir: Path) -> tuple[dict[Path, object], set, set]:
    """``(every file of the input, its folders, the folders that hold it)``, the last two by the identity the disk gives
    each, because a link and a second mount give one two names. A folder of the input that is a link counts as the folder
    it leads to, and each folder is read once, so a loop of links ends.

    A job that is still making the dataset renames each archive once it is whole, so a file listed a moment ago may be gone.
    It is no image to keep off, and the run looks again when that job has ended.
    """
    raw, folders, holders = {}, set(), set()
    for at, dirs, names in os.walk(input_dir, followlinks=True):
        folder = Path(at)
        if plans.file_id(folder) in folders:
            dirs.clear()
            continue
        folders.add(plans.file_id(folder))
        here = []
        for path in (folder / name for name in names):
            with contextlib.suppress(FileNotFoundError):
                if path.is_file():
                    raw[path] = plans.file_id(path)
                    here.append(path)
        holders |= {plans.file_id(parent) for path in (folder, *here) for parent in path.resolve().parents}
    return raw, folders, holders


def _refuse_a_place_of_raw_images(place: Path, what: str, folders: set, holders: set) -> Path:
    """Where *place* really is, or a refusal: it may not be a folder of the input, hold one or lie in one."""
    real = place.resolve()
    there = next(at for at in (real, *real.parents) if at.exists())
    if plans.file_id(there) in folders or (there == real and plans.file_id(real) in holders):
        raise Refused(f"{place} is, holds or lies in a folder of raw images. Raw images are never written over, so "
                      f"{what} must be a place of its own.")
    return real


def _keep_off_the_raw_images(input_dir: Path, output_dir: Path, scratch: str | None = None) -> list[Path]:
    """Every file of the input, or a refusal when writing results in *output_dir* could reach one of them.

    The output folder may be a link to a bigger disk. It may not be a folder of the input, hold one or lie in one, and
    nothing in it may lead out of it or be a second name of an input file. *scratch* is where the run's temporary files
    go, in a new folder of the run's own.
    """
    raw, folders, holders = _raw_places(input_dir)
    if scratch:
        there = next(at for at in (Path(scratch), *Path(scratch).parents) if at.exists())
        if not there.is_dir():
            raise Refused(f"{scratch} cannot be the scratch folder: {there} is a file.")
        _refuse_a_place_of_raw_images(Path(scratch), "the scratch folder", folders, holders)
    real = _refuse_a_place_of_raw_images(output_dir, "the results folder", folders, holders)
    for at, dirs, names in os.walk(real):
        for name in (*dirs, *names):
            here = Path(at) / name
            if here.is_symlink():
                if not here.resolve().is_relative_to(real):
                    raise Refused(f"{here} is a link that leads out of the results folder, so writing results could change "
                                  "what it leads to. Remove the link, or choose another dataset folder.")
            elif here.is_file() and here.stat().st_nlink > 1 and plans.file_id(here) in raw.values():
                raise Refused(f"{here} is a second name of a raw image file. Raw images are never written over, so take it "
                              "out of the results folder.")
    return sorted(raw)


def _well_order(well: str) -> tuple:
    return natural_key(well)


def _read_dataset(folder: Path, schema: dict | None) -> tuple[Path, Path, Dataset]:
    """The input and output folders of the dataset in *folder*, and what its images are."""
    from services.remote_staging import input_well_containers

    try:
        input_dir, output_dir = resolve_input_output(folder)
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    pending = unfinished_addition(input_dir)
    if pending:
        raise Refused(pending)
    try:
        names = read_names(folder, schema or samples.names_in(folder))
        # Judged again now that the names can be read: a stack kept as one file per plane is refused.
        resolve_input_output(folder, schema=names.schema, sep=names.separator)
    except (DetectionError, ValueError) as exc:
        raise Refused(str(exc)) from exc
    fields: dict[str, set[str]] = {well: set() for well in input_well_containers(input_dir)}
    timepoints: set[str] = set()
    for image in filter(None, (image_of(stem, names) for stem in names.stems)):
        if image.well in fields:
            fields[image.well].add(image.field or "")
        if image.timepoint:
            timepoints.add(image.timepoint)
    probe = probe_z_stacks(input_dir)
    try:
        pixel = pixel_size_um(input_dir)
    except (AcquisitionRecordError, OSError) as exc:
        raise Refused(f"The acquisition record in {input_dir} cannot be read: {exc}") from exc
    return input_dir, output_dir, Dataset(
        schema=names.schema, separator=names.separator, channels=names.channels,
        wells={well: len(fields[well]) for well in sorted(fields, key=_well_order)},
        timepoints=sorted(timepoints, key=natural_key), z_planes=probe.planes if probe.has_stacks else 1,
        pixel_size_um=pixel,
        tiles_need_describing=tiles_need_describing(folder), shortfall=names.shortfall,
        suggested=samples.suggested(samples.sample_in(folder)), record=probe.record, z=scan_facts(probe))


def _promised(makes: dict) -> Dataset:
    # The job writes the acquisition record; whether it places a nanowell plate's tiles is seen when it is there.
    return Dataset(
        schema=makes["schema"], separator=makes["separator"], channels=makes["channels"], wells=makes["wells"],
        timepoints=makes["timepoints"], z_planes=makes["z_planes"], pixel_size_um=makes["pixel_size_um"],
        tiles_need_describing=makes["pixel_size_um"] is None, suggested=samples.suggested(makes.get("sample")),
        record=_promised_record(makes), waiting=True)


def _promised_record(makes: dict) -> dict:
    """What the acquisition record will say of the scale, for the rules that ask it."""
    record, pixel = new_record(), makes["pixel_size_um"]
    for token in makes["timepoints"]:
        record["timepoints"][token] = {**new_timepoint(), "pixel_size_um": {"x": pixel, "y": pixel},
                                       "z_planes": makes["z_planes"], "z_step_um": makes.get("z_step_um")}
    return record


def _names_as_said(said: RunSettings) -> dict | None:
    """How the person said the file names are read, checked as the form's *Filename schema* is."""
    schema, separator = said.filename_schema, said.filename_separator
    if schema is None and separator is None:
        return None
    if not schema or not separator:
        raise Refused("filename_schema and filename_separator go together: the parts of a file name, and what stands between "
                      "them.")
    unknown = [word for word in schema.strip().split(":") if word not in SCHEMA_FIELDS]
    if unknown:
        raise Refused(f"filename_schema has {', '.join(map(repr, unknown))}, which is none of {', '.join(SCHEMA_FIELDS)}.")
    errors = validate_schema(parse_schema(schema))
    if errors:
        raise Refused(" ".join(errors))
    return {"schema": schema.strip(), "separator": separator}


# ── working a request out ───────────────────────────────────────────────────

def _names_recorded(folder: Path) -> dict | None:
    """How the last run of the dataset in *folder* read its file names."""
    try:
        said = (_info(resolve_input_output(folder)[1]) or {}).get("execution_options") or {}
    except ValueError:
        return None                                      # _read_dataset says what is wrong with the folder
    schema, separator = said.get("filename_schema"), said.get("filename_sep")
    return {"schema": schema, "separator": separator} if schema and separator else None


def _work_out(request: PlanRun | StartRun, *, only_settings: bool = False) -> _Worked:
    if (request.path is None) == (request.after_job is None):
        raise Refused("Give either path, the folder of the dataset, or after_job, the job that is making it.")
    schema = _names_as_said(request.settings)
    if request.rerun_for_anchors and (request.after_job is not None or request.replace):
        raise Refused("rerun_for_anchors is for a dataset that has been analysed, given by path, and replaces the results of the "
                      "wells it names by itself. It goes with neither after_job nor replace.")
    link = links.follow(request.after_job) if request.after_job is not None else None
    if link:
        if schema is not None:
            raise Refused("filename_schema is not for after_job: that job names the images and says how they are read.")
        # A packed file's images get All-Well's own names. Loose images keep theirs, read as the person said.
        schema = {"schema": link.makes["schema"], "separator": link.makes["separator"]}
    folder = link.folder if link else plans.absolute(request.path, "path")
    if link is None or not link.waiting:
        refuse_unfinished_copy(folder)
    if link and link.waiting:
        input_dir, output_dir, data = folder / "in", folder / "out", _promised(link.makes)
    else:
        input_dir, output_dir, data = _read_dataset(folder, _names_recorded(folder) if request.rerun_for_anchors else schema)
    host = _where(request.run_on)
    if request.rerun_for_anchors:
        settled = settle_rerun(
            request.settings, _info(output_dir), data, str(folder), input_dir, output_dir, remote=host.name if host else None,
            command=lambda opts: build_pipeline_args(_pipeline_script(), input_dir, output_dir, {**opts, "raw": input_dir}))
    else:
        settled = settle(request.settings, data, str(folder), remote=host.name if host else None, replace=request.replace)
    anchors = anchors_told(input_dir, settled.opts["only_wells"]) if request.rerun_for_anchors else None
    worked = _Worked(folder, input_dir, output_dir, data, settled, host, settled.questions,
                     link=link, goes_to=_goes_to(host, request.keep_node), anchors=anchors, warnings=[*settled.warnings, *open_windows.warnings(output_dir, folder)])
    if only_settings:
        return worked
    unfinished = "" if worked.waiting else unfinished_dataset_note(input_dir)
    if unfinished:
        worked.warnings.append(unfinished)
    if settled.opts.get("nanowell_format") and not request.rerun_for_anchors and not worked.waiting:
        worked.warnings += filter(None, [unused_anchors_note(input_dir, output_dir)])
    if input_dir.is_dir():
        worked.files = _keep_off_the_raw_images(input_dir, output_dir, settled.opts["scratch_dir"])
    alive = _earlier_run_still_alive(worked.spec) if not worked.waiting else None
    if alive:
        raise Refused(alive)
    if not worked.questions:
        _judge_the_wells(worked, request.replace)
        _preflight(worked)
    return worked


def _judge_the_wells(worked: _Worked, replace: bool) -> None:
    """Which wells run, which are left alone, whose results are written over and whose are added to."""
    opts, out, plate = worked.settled.opts, worked.output, worked.data.wells
    scope = skip_wells_scope(opts["only_wells"], opts["skip_wells"], plate, opts["force_wells"])
    absent = sorted({*scope.absent, *(w for w in opts["force_wells"] if canonical_well_label(w) not in plate)})
    if scope.refusal or absent:
        raise Refused(scope.refusal or f"The plate has no {', '.join(absent)}. Its wells are {', '.join(plate)}.")
    chosen = {canonical_well_label(w) for w in scope.only_wells or opts["only_wells"]} or set(plate)
    outside = [w for w in opts["force_wells"] if canonical_well_label(w) not in chosen]
    if outside:
        raise Refused(f"analyze_force_wells names {', '.join(outside)}, which this run leaves out.")
    chosen = [w for w in plate if w in chosen]
    there = {canonical_well_label(w) for w in wells_with_output(out, opts["csv_prefix"])} if out.is_dir() else set()
    if worked.waiting:
        there |= set(worked.link.makes["analysed"])
    results = [w for w in chosen if w in there]
    forced = {canonical_well_label(w) for w in opts["force_wells"]}
    unforced = [w for w in results if w not in forced]
    if replace:
        opts["force"], worked.settled.origin["force"] = True, SAID
    elif unforced and worked.after_job:
        raise Refused(f"{out} holds results of {', '.join(unforced)} already, or will when job {worked.after_job} has ended. A run "
                      "that follows a job can only replace them: plan it with replace, if the person wants that.")
    elif unforced:
        worked.kept = _finished(worked, unforced)
    if opts["incremental"]:
        worked.added_to = [w for w in unforced if w not in worked.kept]
        if not worked.added_to:
            raise Refused("analyze_existing_output would change nothing: nothing is left to fill in, because no well this run "
                          "measures has results that lack some of its images. Leave it out.")
        _refuse_to_mix_settings(worked)
    worked.replaced = [w for w in results if w not in worked.kept and w not in worked.added_to]
    worked.to_run = [w for w in chosen if w not in worked.kept]
    if worked.replaced and not replace and worked.host is None:
        # The pipeline would skip a well for less than makes it finished here, so what is named is also what is done. A
        # remote run sends every unfinished well whole by itself, and an option more would lose it its way back to a run
        # that is still going (``services.run_journal``).
        opts["force_wells"] = sorted(forced.union(worked.replaced), key=_well_order)
    if not worked.to_run:
        raise Refused(f"There is nothing to run: all {len(chosen)} well(s) are measured under these settings. To measure them "
                      "again, plan it with replace.")


def _command(worked: _Worked) -> list[str]:
    return build_pipeline_args(_pipeline_script(), worked.input, worked.output, worked.spec.runner_opts())


def _host_extras(worked: _Worked) -> list[str]:
    from services.remote_runner import OutputFilter, RemoteRunner

    return RemoteRunner(worked.host)._host_argv_extras(OutputFilter(worked.spec.output_filter))


def _refuse_to_mix_settings(worked: _Worked) -> None:
    """A well measured under other settings is not added to: its rows would not be comparable. The pipeline says so
    when it starts, and the client of a remote run before it sends anything; the plan says it first, in their words."""
    from pipeline.cli_args import run_options_from_argv
    from pipeline.settings_record import refuse_mixed_incremental
    from services.remote_run_state import refuse_remote_mixed_incremental

    argv = _command(worked)

    def refuse(message: str) -> None:
        raise Refused(message)

    if worked.host is None:
        args = run_options_from_argv(argv[argv.index("--input_dir"):])
        if args is None:
            raise Refused("The options of this run could not be read back, so what its wells were measured with is not known.")
        refuse_mixed_incremental(args, worked.input, worked.output, refuse)
        return
    try:
        refuse_remote_mixed_incremental(argv, worked.input, worked.output, extras=_host_extras(worked))
    except (RuntimeError, ValueError) as exc:
        refuse(str(exc))


def _finished(worked: _Worked, wells: list[str]) -> list[str]:
    """The *wells* a run of these settings has no work on, by the rule of whichever side will judge it."""
    from pipeline.cli_args import settings_key_from_argv
    from pipeline.run_report import recorded_completeness

    out, opts = worked.output, worked.settled.opts
    # A run that fills in what is missing decides image by image, so the rule for whole wells says nothing of one. What it
    # has no work on is what a plain run of the same settings would skip.
    argv = [arg for arg in _command(worked) if arg != "--incremental"]
    if worked.host is not None:
        return finished_here(out, argv, wells, extras=_host_extras(worked))
    key = settings_key_from_argv(argv[argv.index("--input_dir"):])
    if key is None:
        return []
    records = recorded_completeness(out)
    return [w for w in finished_here(out, argv, wells)
            if finished_output(out, w, opts["csv_prefix"], key, records=records)]


def _pipeline_script() -> Path:
    script = find_pipeline_script()
    if script is None:
        raise Refused("process_microscopy.py was not found beside allwell_agent.py, so nothing can be run.")
    return script


_OF_ONE = re.compile(r"(?P<about>\w+: )(?P<one>[A-H]\d\d at \S+): (?P<what>.+)", re.DOTALL)


def _said_once(warnings: list[str]) -> list[str]:
    """*warnings* with the ones that say the same of several wells and timepoints made one: a person reads them in a form."""
    said: dict[tuple, list[str]] = {}
    for text in warnings:
        found = _OF_ONE.fullmatch(text)
        said.setdefault((found["about"], found["what"]) if found else (text, None), []).append(found["one"] if found else "")
    return [first if what is None else f"{first}{', '.join(ones)}: {what}" for (first, what), ones in said.items()]


def _tracking_python(worked: _Worked) -> str:
    """What links cells on this computer, which the form hands every run here. One that tracks nothing does not ask for it."""
    return tracking_hook.tracking_python() if worked.host is None else ""


def _preflight(worked: _Worked) -> None:
    """What the form checks of a run's input before it lets it start, and what this computer lacks for it."""
    opts, method = worked.settled.opts, worked.settled.opts["segmentation_method"]
    if opts.get("nanowell_format") and not worked.waiting:
        problems, warnings = nanowell_modules()[1].nanowell_input_report(str(worked.folder), opts)
        if problems:
            raise Refused(" ".join(problems))
        worked.warnings += _said_once(warnings)
    if opts.get("track") and worked.host is None:
        problem = static_problem(_tracking_python(worked))
        if problem is not None:
            raise Refused(f"{refusal(problem)} Only the person can do that, in All-Well; list_run_targets names the hosts.")
    if worked.waiting:
        worked.warnings.append("The dataset is still being made. The run waits for that and starts only if it ends whole; "
                               "everything here is checked again against the real files then.")
        worked.warnings += links.warning(worked.link.makes)
    engine = "cellpose" if method.startswith("cellpose") else "stardist" if method.startswith("stardist") else None
    if worked.host is None and engine and importlib.util.find_spec(engine) is None:
        worked.warnings.append(f"The {engine} package, which this method needs, is not installed on this computer, so every well "
                               "would fail here.")


def _places(worked: _Worked) -> dict:
    return {"path": str(worked.folder), "input": str(worked.input), "output": str(worked.output),
            "output_is_really": str(worked.output.resolve())}


def _folders(worked: _Worked) -> dict:
    """The folders of the person's that settings name, which the MCP server holds to those the person allowed."""
    every = settings_of(worked.settled.form).every()
    named = {use: every[name].said() for name, use in FOLDERS.items() if name in every}
    return {use: folder for use, folder in named.items() if folder}


_ANOTHER = "another channel"
#: Every well a plate can have, for images that are not there to say which they are of.
_ANY_WELL = dict.fromkeys((f"{row}{column:02d}" for row in "ABCDEFGHIJKLMNOP" for column in range(1, 25)), 1)
#: Settings a watch does not take, each with why.
_NOT_FOR_A_WATCH = {
    **dict.fromkeys(("analyze_existing_output", "analyze_force_wells"), "a watch begins where nothing is measured yet."),
    **dict.fromkeys(FOLDERS, "it names a folder besides those the person is asked about when the watch is set up.")}


def before_the_images(settings: RunSettings, run_on: str | None) -> tuple[dict, list[dict]]:
    """Where a run on images nobody has yet would go, and what no image will answer: for a watch, which begins one with
    nobody there. Settings that cannot go together are refused. What the images decide is judged when they are there."""
    for name, why in _NOT_FOR_A_WATCH.items():
        if name in settings.other:
            raise Refused(f"{name} cannot be set for a watch: {why} Leave it out.")
    host = _where(run_on)
    roles = [m[1] for m in map(re.compile(role_name("(.+)")).fullmatch, settings.other) if m]
    stacks = settings.z_handling is not None or any(name.startswith("analyze_z_") for name in settings.other)
    channels = [settings.segmentation_channel, settings.cytoplasm_channel, *(settings.channels or []), *roles, _ANOTHER]
    stands_for = Dataset(
        schema=DEFAULT_SCHEMA, separator=DEFAULT_SEP, channels=list(dict.fromkeys(filter(None, channels))),
        wells=_ANY_WELL, timepoints=["0h"], z_planes=2 if stacks else 1,
        pixel_size_um=1.0, tiles_need_describing=any(getattr(settings, name) is not None for name in GRID), waiting=True)
    asked = settle(settings, stands_for, "the images to come", remote=host.name if host else None).questions
    for q in asked:
        if q["settings"] == ["segmentation_channel"]:       # its reason is about the names of channels that are not there
            q |= {"question": f"{q['question'].partition('?')[0]}? There is no image yet to read it from.", "options": []}
    return _goes_to(host, None), asked


# ── the answer ──────────────────────────────────────────────────────────────

def _free(path: Path) -> int:
    return shutil.disk_usage(next(p for p in (path, *path.parents) if p.exists())).free


def _answer(worked: _Worked) -> dict:
    data, open_ = worked.data, bool(worked.questions)
    return {
        "plan_id": None if open_ else worked.id,
        "needs_an_answer": worked.questions,
        "dataset": _places(worked),
        "after_job": worked.after_job,
        "found": {"wells": list(data.wells), "fields_per_well": data.wells, "timepoints": data.timepoints,
                  "channels": data.channels, "z_planes": data.z_planes, "pixel_size_um": data.pixel_size_um},
        # What a run would do is stated only once nothing is open: from a starting value it would read as decided.
        "settings": None if open_ else by_origin(worked.settled, data, remote=worked.host is not None),
        "settings_in_force": None if open_ else worked.settled.in_force,
        "folders": None if open_ else _folders(worked),
        "run_on": None if open_ else worked.goes_to,
        "would_do": None if open_ else {
            "runs_wells": worked.to_run, "keeps_wells": worked.kept, "replaces_wells": worked.replaced,
            "adds_to_wells": worked.added_to,
            "timepoints": "all", "free_bytes_here": _free(worked.output)},
        "rerun_for_anchors": worked.anchors,
        "warnings": worked.warnings,
    }


# ── the questions ───────────────────────────────────────────────────────────

def plan_with_promise(request: PlanRun) -> tuple[dict, dict | None]:
    """What *request* would do, and what the dataset will hold for a step that follows. Nothing is written but the note of
    what this plan's id stands for."""
    worked = _work_out(request)
    if worked.questions:
        return _answer(worked), None
    plans.remember(worked.record())
    return _answer(worked), _promise(worked)


def plan(request: PlanRun) -> dict:
    """What *request* would do."""
    return plan_with_promise(request)[0]


_PLACES = ("output", "output_is_really", "run_on")


def _what_changed(was: dict, now: dict) -> str:
    said = plans.settings_changed(was["settings"], now["settings"])
    said += plans.settings_changed({k: was[k] for k in _PLACES}, {k: now[k] for k in _PLACES})
    said += plans.settings_changed(was.get("found", {}), now.get("found", {})) + plans.files_changed(was["files"], now["files"])
    for key, what in (("to_run", "the wells it would run"), ("kept", "the wells it would leave alone"),
                      ("replaced", "the wells whose results it would replace"),
                      ("added_to", "the wells whose results it would add to")):
        if was[key] != now[key]:
            said.append(f"{what} were {', '.join(was[key]) or 'none'} and are {', '.join(now[key]) or 'none'}")
    if was.get("anchors") != now.get("anchors"):
        said.append("an anchor was set, moved or cleared since")
    return f"What would be run is not what was planned: {'; '.join(said)}."


def _checked(request: StartRun) -> _Worked:
    worked = _work_out(request)
    plans.refuse_open_questions(worked.questions, "run", "plan_run")
    if worked.id != request.plan_id:
        changed = _what_changed(plans.recall(request.plan_id, "run"), worked.record())
        raise Refused(f"{changed} Call plan_run again and show the person the new plan.")
    if worked.host is not None:
        _check_sign_in(worked.host)
    return worked


def list_settings(request: ListRunSettings) -> dict:
    """The settings ``other`` takes for the run *request* describes: by name, or with a group everything about those in it."""
    group, asked = request.group, dataclasses.asdict(request)
    del asked["group"]
    worked = _work_out(read_params(PlanRun, asked), only_settings=True)
    settled, settings = worked.settled, settings_of(worked.settled.form)
    return {**settings.listed(group, defaults_of(settled.form)), "dataset": _places(worked), "folders": _folders(worked),
            "needs_an_answer": worked.questions, "settings_in_force": None if settled.questions else settled.in_force}


def _promise(worked: _Worked) -> dict | None:
    """What the dataset will hold when the run has ended whole. ``None`` for a nanowell plate, whose tables decide what can be
    done with it next."""
    opts, data = worked.settled.opts, worked.data
    if opts.get("nanowell_format"):
        return None
    info = {**schema_index_block(data.schema), "schema": data.schema, "separator": data.separator,
            "nuclear_token": opts["nuclear_token"], "segmentation_method": opts["segmentation_method"],
            "fluor_tokens": quantified_channel_tokens(
                opts["fluor_tokens"], nuclear_token=opts["nuclear_token"], segmentation_method=opts["segmentation_method"],
                cytoplasm_token=opts["cytoplasm_token"])}
    if data.z_planes > 1:
        info["z"] = {"handling": opts["z_handling"]}
    measured = {*worked.to_run, *worked.kept}
    if set(data.wells) - measured:
        return None         # the rest have no results, or some of another run's settings
    return links.makes(
        worked.folder, wells=data.wells, channels=data.channels, timepoints=data.timepoints, z_planes=data.z_planes,
        pixel_size_um=data.pixel_size_um, schema=data.schema, separator=data.separator,
        recorded=worked.link.makes["recorded"] if worked.waiting else (worked.input / RECORD_FILENAME).is_file(),
        analysed=list(data.wells), info=info,
        names_timepoints=worked.link is None or worked.link.makes.get("names_timepoints", True))


def start(request: StartRun, job_id: str | None = None) -> dict:
    """Begin the run *request* names, as a job, which may have to be *job_id*. Without the person's approval, the checked plan
    and no job."""
    worked = _checked(request)
    if not request.approved:
        return _answer(worked)
    n, where = len(worked.to_run), f" on {worked.host.name}" if worked.host else ""
    goes_on = ("" if worked.host is None else
               " If this job's process was killed, the remote side may still be working: planning and starting the same run "
               "again finds it and carries on from there. If it is not wanted, the person should look at the host's own "
               "queue (squeue) for it.")
    begun = jobs.start(
        "run", dataclasses.asdict(request), writes=worked.output, reads=[worked.input],
        lane=REMOTE if worked.host else LOCAL, after=[worked.after_job] if worked.link else [], makes=_promise(worked),
        # A sample's settings fit that sample alone, as a run for anchors does its dataset, and a recipe is for other files.
        app_job=None if request.settings.sample_settings or request.rerun_for_anchors else app_jobs.of_run(worked.spec), job_id=job_id,
        title=f"Analyse {n} well{'' if n == 1 else 's'} of {worked.folder.name}{where}",
        if_it_stops="Wells already measured are whole and are kept. Look at the result and at run_errors for what is missing, "
                    + ("then call plan_run with rerun_for_anchors again: it runs the wells whose anchors no run has used yet."
                       if request.rerun_for_anchors else
                       "then call plan_run with the same settings: it keeps the finished wells and runs the rest. plan_resume gives "
                       "those settings if you do not have them.") + goes_on)
    # They may be more than the person was shown: a conversion that has ended since has images to say something about.
    return {**begun, "warnings": worked.warnings}


# ── the job ─────────────────────────────────────────────────────────────────

def run(instructions: dict, job: Job) -> dict:
    """The job, once its turn has come: check once more, run, and say what was measured."""
    job.progress(stage="Checking the plan")
    worked = _checked(read_params(StartRun, instructions))
    before = _recorded(worked.output)
    kept = None
    if worked.goes_to["keeps_a_node"]:
        from analyze.agent_node import keep_for_a_run

        job.progress(stage="Asking for a node to keep")
        kept = keep_for_a_run(worked.host, job)
    job.progress(stage="Running", done=0, total=len(worked.to_run), unit="wells")
    runner = PipelineRunner()
    spec = worked.spec
    job.show("begin", {"remote": worked.host is not None, "tracking": bool(str(spec.opts.get("track") or "").strip())})
    runner.start(
        _pipeline_script(), spec.runner_opts(), resolve_dirs=lambda _opts, _log: (worked.input, worked.output),
        remote=worked.host, output_filter=spec.output_filter, cleanup_remote=spec.cleanup_remote,
        dry_run_cleanup=spec.dry_run_cleanup, selective_channels=spec.selective_channels, journal_spec=spec.to_json(),
        # What links cells on this computer. The runner checks it before anything is written.
        local_track_python=_tracking_python(worked))
    reasons, suspended = _follow(runner, job)
    result = _measured(worked, before)
    if kept:
        result["node_kept"] = kept
    if suspended and result["shortfall"]:       # one that was at its end anyway is done, and has nothing to go on with
        raise Suspended("It was suspended, as asked: the images that were being measured are finished, and what was measured is "
                        "kept.", result,
                        f"To go on, call plan_resume with {worked.folder} and then start_run with what it answers: the finished "
                        "wells are kept and the rest are run. The person can also resume it, on All-Well's Analyze page.")
    if runner.was_stopped:
        unsure = runner.stop_unconfirmed
        raise Stopped("It was stopped." + (f" {worked.host.name} did not confirm that its part has stopped: {unsure}"
                                           if unsure and worked.host else ""), result)
    if reasons:
        if worked.host is not None and any(_WANTS_A_PERSON.search(text) for text in reasons):
            raise Failed(_needs_sign_in(worked.host), result)
        if not result["reached_its_end"] or not result["shortfall"]:
            raise Failed(reasons[0].strip(), result)
    if result["shortfall"]:
        # A run in which some wells failed ends with an error too; it went to its end, and what it made is there.
        kind = Short if result["wells_measured"] or result["partial_wells"] else Failed
        raise kind(result["shortfall"], result)
    return result


def _live(line: str) -> str:
    """A line meant for the window's status bar, in words. One well's transfer is written there for a gauge to read."""
    transfer = parse_well_transfer(line)
    if transfer is None:
        return line.strip()
    well, way, share = transfer
    return f"{'Sending' if way == 'up' else 'Fetching'} {well}: {share:.0%}"


#: What the runner says besides lines, which the Analyze page draws and so does the run's window.
_DRAWN = ("zipper_start", "zipper_well", "zipper_done", "stage_total", "stage", "remote_xfer")


def _for_the_window(tracker: ProgressTracker, kind: str, value: object) -> list[tuple[str, object]]:
    """The events the Analyze page would draw for one item of the runner's queue, for ``analyze.run_window`` to draw."""
    if kind == "line":
        return [event for event in tracker.parse(str(value)) if event[0] != "workers"]
    return [(kind, value)] if kind in _DRAWN else []


def _follow(runner: PipelineRunner, job: Job) -> tuple[list[str], bool]:
    """Pass on what the run says until it has ended, and stop or suspend it when that is asked. The errors it gave, in order,
    and whether it ended as a suspended run does.

    ``attention`` in the progress names each well that failed or came out short, as soon as the run says so."""
    tracker, reasons, attention, stopping = ProgressTracker(), [], [], False
    window_tracker = ProgressTracker()
    suspended, asked_at = False, None
    while True:
        # As the Analyze page's Suspend: not before the pipeline runs and its output folder is known, since till then there
        # is nothing to leave in order. A host that could not be asked is asked again, which the page leaves to the person.
        if (job.suspend_asked() and not stopping and runner.is_running and runner.last_output_dir is not None
                and not runner.was_suspended
                and (asked_at is None or time.monotonic() - asked_at >= _ASK_TO_SUSPEND_AGAIN_S)):
            asked_at = time.monotonic()
            job.progress(stage="Suspending: finishing the images it is measuring")
            runner.suspend()
        if job.stop_asked() and not stopping:
            stopping = True
            job.progress(stage="Stopping")
            # Ends the pipeline here, or on the host with the Slurm job it runs in.
            runner.stop()
        try:
            kind, value = runner.log_q.get(timeout=_LOOK_EVERY_S)
        except queue.Empty:
            continue
        for event in _for_the_window(window_tracker, kind, value):
            job.event(*event)
        if kind == "finished":
            runner.wait_for_teardown()
            return reasons, suspended
        if kind == "suspended":
            suspended = True
        if kind == "error":
            reasons.append(str(value))
        if kind not in ("line", "error", "done"):
            continue
        if is_transient_progress(value):
            job.progress(stage=_live(value))
            continue
        job.log(value)
        for event, what in tracker.parse(value):
            if event == "well_done":
                job.progress(done=what[0])
            elif event == "sched" and what[0] in _WAITS_FOR_SLURM:
                job.progress(stage=_WAITS_FOR_SLURM[what[0]])
            short = _came_short(event, what)
            if short and short not in attention:
                attention.append(short)
                job.progress(attention=list(attention))


#: The two ends of a wait in a cluster's queue, which can last hours in which nothing else is said.
_WAITS_FOR_SLURM = {"waiting": "Waiting in the cluster's queue", "granted": "Running on the cluster"}


def _came_short(event: str, what) -> str | None:
    """A line of the run that a well failed or was measured only in part, in words."""
    if event == "well_partial":
        return f"{what[0]}: {what[1]}"
    return f"{what[0]} failed" if event == "well_stage" and what[1] == "error" else None


def _info(output: Path) -> dict | None:
    """What the last run in *output* wrote about itself."""
    return jobs.read(output / "pipeline_info.json")


def _recorded(output: Path) -> dict | None:
    """The pipeline's own record of how complete its last run in *output* was."""
    return (_info(output) or {}).get("run_check")


def _measured(worked: _Worked, before: dict | None) -> dict:
    """What the plate holds now, from the pipeline's own record of this run. A record that is not this run's says nothing."""
    block = _recorded(worked.output)
    own = block if block is not None and block != before else None
    wells = (own or {}).get("wells", {})
    asked = [*worked.kept, *worked.to_run]
    whole = [w for w in asked if wells.get(w, {}).get("health") == "complete"]
    partial = [w for w in asked if w not in whole and wells.get(w, {}).get("covered_csv")]
    # Without a record of this run, only what is not there at all is known. What is there may be from an earlier one.
    there = {canonical_well_label(w) for w in wells_with_output(worked.output, worked.settled.opts["csv_prefix"])} \
        if own is None else set()
    unjudged = [w for w in asked if w in there]
    failed = [w for w in asked if w not in whole and w not in partial and w not in unjudged]
    reached = own is not None and not own["ended_early"]
    if own is None:
        short = " ".join([
            "The pipeline left no record of how complete this run was, so it cannot be called complete.",
            *([f"Not measured: {', '.join(failed)}."] if failed else []),
            *([f"Results are there for {', '.join(unjudged)}, but nothing says that they are whole or that this run made "
               "them."] if unjudged else [])])
    elif partial or failed:
        short = "; ".join([*([f"measured only in part: {', '.join(partial)}"] if partial else []),
                           *([f"not measured: {', '.join(failed)}"] if failed else [])])
        short = f"Of {len(asked)} wells, {len(whole)} are complete. {short[0].upper()}{short[1:]}."
    elif not reached:
        short = "The run ended before its end."
    else:
        short = None
    return {
        "folder_to_open": str(worked.folder), "wells_measured": whole, "partial_wells": partial, "failed_wells": failed,
        "wells_not_judged": unjudged,
        "wells_kept": worked.kept, "error_records": own["errors"]["files"] if own else None, "reached_its_end": reached,
        "shortfall": short}
