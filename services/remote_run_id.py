"""Where a remote run lives, and whether an earlier one's work can be reused.

Two questions with one answer between them, which is why they share a module.
``_compute_run_id`` and ``pipeline_argv_digest`` decide the *address* a run
lands on; ``_choose_remote_output_dir`` decides whether an address a previous
run recorded may be used instead. They are keyed on the same facts, and every
defect this subsystem produced around reuse came from one of them being keyed
on less than the other.

``remote_run_dir`` / ``remote_run_paths`` are the single spelling of
``{remote_staging_dir}/runs/{run_id}``, enforced by
``tests/test_one_definition_of_the_run_dir.py`` across the whole repo.

Pure: no ssh, no filesystem, no host state beyond the fields it reads. That is
what lets the highest-stakes predicate in the remote path be tested directly
rather than through a harness — see ``tests/test_reuse_is_keyed_completely.py``,
where four critical slips once passed the entire end-to-end suite.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pipeline.well_skip import _canonical_force_wells
from services.remote_config import RemoteHost

#: The upload handshake files, named here because ``remote_run_paths`` is the
#: only thing that builds their paths. The sentinel is written into the run
#: directory once every byte of the plate has landed; the scheduled job waits
#: for it before starting the pipeline, which is what lets the allocation be
#: requested *while* the upload is still running: on a busy cluster the queue
#: wait and the transfer then overlap instead of running end to end.
UPLOAD_SENTINEL = ".aw_upload_complete"
#: The heartbeat sits in a folder of its own rather than beside everything else
#: in the run directory. The run directory is where batches are staged, renamed
#: and deleted while the pipeline runs, and many shared filesystems serialise
#: updates within one directory, so a ``touch`` there queued behind that traffic.
#: The app creates the folder with its first beat (``remote_heartbeat``); the
#: remote's probe file for "now" goes beside the heartbeat, in the same folder.
HEARTBEAT_DIR = ".aw_beat"
UPLOAD_HEARTBEAT = f"{HEARTBEAT_DIR}/alive"
#: Where an app older than the heartbeat folder beats. Read, never written: a run
#: directory claimed or cleaned up by this app may belong to a session running an
#: older one, and its fresh heartbeat there must still count as an owner.
LEGACY_UPLOAD_HEARTBEAT = ".aw_upload_alive"
#: Touched by the app to ask a running remote pipeline to suspend; the pipeline
#: is told the path with ``--suspend_file`` and polls for it.
SUSPEND_REQUEST = ".aw_suspend_request"

#: What a frozen bundle passes instead of a script path — the launcher routes
#: argv past it into ``process_microscopy.main``. It is launcher plumbing, so
#: the digest skips it exactly as it skips the script path a source run passes.
_LAUNCHER_SENTINEL = "--run-pipeline"


def _without_launcher(pipeline_argv: Sequence[str]) -> list[str]:
    """*pipeline_argv* from its first real flag onward.

    The prefix is `sys.executable` followed by either the local path to
    `process_microscopy.py` or, in a frozen bundle, `--run-pipeline`. Slicing
    at the first flag that is not the sentinel handles both without this
    function needing to know which shape it was handed.
    """
    for n, arg in enumerate(pipeline_argv):
        if arg.startswith("--") and arg != _LAUNCHER_SENTINEL:
            return list(pipeline_argv[n:])
    return []


def pipeline_argv_digest(
    pipeline_argv: list[str], *, extras: Sequence[str] = (),
) -> str:
    """Hash the arguments that decide the *bytes* a run produces.

    Split out of :func:`_compute_run_id` so the run journal can record "this
    plate, configured this way" and a later run can recognise it, without a
    second definition of which flags count. Two runs whose digests differ are
    not producing interchangeable output, whatever else they share.

    Skips the input/output paths (already implied by the cache key, which is
    computed over the input archives) and ``--force`` (a re-processing knob, not
    a change of configuration — which is what lets a forced re-run land in the
    same remote directory and overwrite it).

    Skips the **launcher** too, which is everything before the first real flag:
    ``sys.executable``, and either the local path to ``process_microscopy.py``
    or the frozen bundle's ``--run-pipeline`` sentinel. None of it reaches the
    worker — the remote runs its own interpreter against its own uploaded copy
    of the script — so hashing it keyed the reuse decision on facts about the
    client that cannot change a single byte of the result. It made the digest
    differ between the frozen app and a source run on one machine, and between
    any two machines at all; CI caught the second, which is the only reason the
    first was found. A key that churns for a reason unrelated to the output is
    re-attach dying silently and the whole plate re-uploading, with nothing
    logged anywhere.

    ``extras`` are the flags a *remote* run adds on top of the local argv —
    :meth:`RemoteRunner._host_argv_extras`. They are not in ``pipeline_argv``
    because nothing local produces them, and leaving them out made two runs
    that compute different numbers hash identically. They are appended rather
    than merged, so the digest is stable in their order.

    Skips every flag that cannot change a byte of what the remote writes —
    the ones :data:`util.settings_digest.NOT_KEYED_ON` lists as execution or
    re-processing knobs (:data:`_DIGEST_SKIP_VALUE`, :data:`_DIGEST_SKIP_FLAG`).
    ``--incremental`` and ``--incremental_prior_dir`` are the ones that
    mattered: :meth:`RemoteRunner._build_remote_argv` drops both before the
    host sees the command, yet hashing them made a resumed run (which is always
    incremental) a "differently configured" run than the one it resumed, so the
    journal's recorded address never matched it and the wells that run had
    finished on the server were uploaded and recomputed instead of downloaded
    (``services.remote_recover``). ``--allow_low_disk`` is the one "Load
    previous run" does not restore, so hashing it broke the match for anyone
    who had ticked it.

    **Which wells run, and which are redone, are not configuration either**
    (:data:`_DIGEST_SKIP_MULTI`): ``--force_wells`` and ``--only_wells`` name
    wells, and ``--no_auto_threshold`` switches only the plate-level gating
    pass, which no well's output depends on (the app recomputes the plate's
    gating itself when the host is told to skip it). A Resume adds
    ``--force_wells`` itself (``remote_finished_wells.nanowell_forced``), and a
    re-run that sends part of a plate adds ``--no_auto_threshold``; hashing
    them made the Resume a differently-configured run than the attempt it
    resumed, so it found nothing of it — its finished wells recomputed, its
    uploaded batches sent again, its held wells never re-anchored (tracker F2).
    Per-well forcing is honoured where reuse is decided instead: a forced well
    is never adopted (``remote_batch_resume.take_from_remote``) and its archive
    must be replaced (``FetchedOutputVerifier``).
    """
    return _digest(pipeline_argv, extras, _DIGEST_SKIP_VALUE, _DIGEST_SKIP_FLAG, _DIGEST_SKIP_MULTI)


#: Flags followed by a value that :func:`pipeline_argv_digest` leaves out. Paths
#: (identity, implied by the cache key), execution knobs that change only how
#: long a run takes, and the two image-storage options, which the local reuse
#: key leaves out for the reason ``util.settings_digest.NOT_KEYED_ON`` gives —
#: so the same option change is treated alike on both sides.
#:
#: ``--nanowell_registration_from`` is *not* left out: the run takes every located timepoint from the folder it names
#: as it is, so a run naming another folder, or none, is another configuration and must not land in this one's run
#: directory and be answered from its finished wells. Its stand-in on the host's argv,
#: ``--nanowell_registration_identity``, is left out, as the host's own copy of the folder is. Earlier builds left the
#: folder out; the earlier definitions below are applied with this set, so an attempt such a build recorded with a
#: folder named is deliberately not found — its address did not say which folder its results came from.
_DIGEST_SKIP_VALUE = frozenset({
    "--input_dir", "--output_dir", "--incremental_prior_dir", "--nanowell_registration_identity",
    "--workers", "--tf_threads", "--focus_min", "--focus_min_z_setting",
    "--phase_output", "--tophat_dtype",
    # The host's own interpreter path. The address is computed from the local argument list, which never carries it,
    # so this only makes the rule hold if that ever changes. --track, --track_model, --track_no_drift,
    # --track_no_division_filter and --track_interval_min are hashed like any flag: a run with tracking never re-attaches to one without it.
    "--track_python",
})
#: Bare flags :func:`pipeline_argv_digest` leaves out: re-processing knobs and
#: pre-flight / audit switches that compute nothing.
_DIGEST_SKIP_FLAG = frozenset({
    "--force", "--incremental", "--allow_low_disk", "--no_run_check", "--no_auto_threshold",
    "--nanowell_registration_carried",
})
#: Flags followed by any number of values (up to the next flag) that :func:`pipeline_argv_digest` leaves out: the
#: wells a run is limited to or told to redo.
_DIGEST_SKIP_MULTI = frozenset({"--force_wells", "--only_wells"})


@dataclass(frozen=True)
class _ArgvDefinition:
    """One way a build computed :func:`pipeline_argv_digest`: what it left out, and what changed after it."""

    changed: str
    skip_with_value: frozenset[str]
    skip_flags: frozenset[str]
    skip_multi: frozenset[str] = frozenset()


#: Every earlier definition of :func:`pipeline_argv_digest`, newest first — the argv digest's counterpart of
#: ``util.settings_digest._EARLIER_DEFINITIONS``. A change to which flags count must add its predecessor here, or
#: every address a user's journal holds stops matching and every resume starts again from nothing; each entry's
#: digest of a fixed argv is pinned in ``tests/test_reuse_is_keyed_completely.py``
#: (``test_every_earlier_argv_definition_is_pinned_and_searched``), so a definition cannot change unrecorded.
EARLIER_ARGV_DEFINITIONS: tuple[_ArgvDefinition, ...] = (
    _ArgvDefinition("the force list, the subset and --no_auto_threshold were hashed (tracker F2)",
                    _DIGEST_SKIP_VALUE, _DIGEST_SKIP_FLAG - {"--no_auto_threshold"}),
    _ArgvDefinition("the execution knobs (--workers, --incremental…) were hashed",
                    frozenset({"--input_dir", "--output_dir"}), frozenset({"--force"})),
)


def earlier_argv_digest(pipeline_argv: list[str], *, extras: Sequence[str] = ()) -> str:
    """What the build before :data:`_DIGEST_SKIP_MULTI` recorded for *pipeline_argv*: the force list, the subset and
    ``--no_auto_threshold`` all hashed. For finding an attempt it recorded, never for addressing a new run."""
    d = EARLIER_ARGV_DEFINITIONS[0]
    return _digest(pipeline_argv, extras, d.skip_with_value, d.skip_flags, d.skip_multi)


def legacy_argv_digests(pipeline_argv: list[str], *,
                        extras: Sequence[str] = ()) -> tuple[str, ...]:
    """The digests an earlier build would have recorded for this configuration.

    Only for *finding* work: a plate whose finished remote output was recorded under an earlier definition
    (:data:`EARLIER_ARGV_DEFINITIONS`) carries a digest the current one cannot produce, and without these the
    download-before-staging step and the batched resume would miss exactly the plates that are stuck on the server.
    Never used to address a new run. Each definition is asked of three shapes of the argv, because the recording run
    may differ from this one in what is not configuration: as it is; without ``--incremental`` (the recording run
    may not have been incremental); and without the force list, the subset and ``--no_auto_threshold`` (the attempt a
    Resume resumes usually had none — the Resume added its force list itself).
    """
    argv = _without_launcher(pipeline_argv)
    shapes = (argv,
              _strip(argv, frozenset({"--incremental_prior_dir"}), frozenset({"--incremental"})),
              _strip(argv, frozenset(), frozenset({"--no_auto_threshold"}), _DIGEST_SKIP_MULTI))
    current = pipeline_argv_digest(pipeline_argv, extras=extras)
    found = (_digest(shape, extras, d.skip_with_value, d.skip_flags, d.skip_multi)
             for d in EARLIER_ARGV_DEFINITIONS for shape in shapes)
    return tuple(d for d in dict.fromkeys(found) if d != current)


def _digest(pipeline_argv, extras, skip_with_value, skip_flags, skip_multi=frozenset()) -> str:
    """Hash *pipeline_argv*, launcher and skipped flags removed, plus *extras*."""
    filtered = _strip(_without_launcher(pipeline_argv), skip_with_value, skip_flags, skip_multi)
    filtered.extend(str(e) for e in extras)
    return hashlib.blake2b("|".join(filtered).encode(), digest_size=8).hexdigest()


def _strip(pipeline_argv, skip_with_value, skip_flags, skip_multi=frozenset()) -> list[str]:
    """*pipeline_argv* without the named flags (and the values that follow them: one for *skip_with_value*, every
    one up to the next flag for *skip_multi*)."""
    filtered: list[str] = []
    i = 0
    while i < len(pipeline_argv):
        a = pipeline_argv[i]
        if a in skip_with_value:
            i += 2
            continue
        if a in skip_flags:
            i += 1
            continue
        if a in skip_multi:
            i += 1
            while i < len(pipeline_argv) and not str(pipeline_argv[i]).startswith("--"):
                i += 1
            continue
        filtered.append(a)
        i += 1
    return filtered

def _choose_remote_output_dir(
    fresh: str,
    stored: str,
    *,
    forced: bool,
    remote_has_outputs: bool,
) -> tuple[str, str]:
    """Which remote output directory this run should use, and why.

    A module-level function rather than a branch inside ``spawn`` for two
    reasons: ``spawn`` is already near the complexity ratchet's ceiling, and a
    decision that cannot be called directly cannot be run against fixtures —
    only read, which is how the wrong branch gets described as the app's
    behaviour.

    ``fresh`` is the address derived the usual way, from the staged archives'
    fingerprint (``remote_scratch.fingerprint_archives``: member names, sizes
    and CRCs, so a staged rewrite of an unchanged plate keys the same on every
    attempt) and the pipeline argv. ``stored`` is the one a previous run of
    this same configuration recorded in the output directory's journal, or
    ``""``. They still differ when what was *staged* differs while the images
    and settings do not — an incremental split, which uploads only the groups
    still missing — and when the address was recorded by a build whose digest or fingerprint
    was defined differently. The work that run computed is then sitting in a
    directory the fresh address does not name.

    Returns ``(chosen, reason)``. The stored address wins only when it exists,
    differs, is not overridden by a forced run, **and** the caller has confirmed
    it still holds output: the journal says where work was sent, which is not
    the same claim as the work still being there. The journal proposes; the
    remote listing decides.
    """
    if not stored or stored == fresh:
        return fresh, ""
    if forced:
        return fresh, (
            "a recorded prior output dir was ignored: this run was asked to "
            "reprocess")
    if not remote_has_outputs:
        return fresh, (
            f"a prior run recorded {stored}, but it holds no output now — "
            f"using {fresh}")
    return stored, (
        f"re-attaching to {stored}, recorded by a prior run of this plate "
        f"(the freshly-derived address would have been {fresh})")

def _compute_run_id(
    cache_key: str, pipeline_argv: list[str], *, extras: Sequence[str] = (),
) -> str:
    """Deterministic run_id from input cache_key + pipeline-args
    hash. Same input + same pipeline config → same run_id, so
    re-running lands in the existing remote output dir and the
    pipeline's own ``output_exists_for_well`` logic skips wells
    whose ``{well}_out.zip`` already exists.

    v5.2.25: skips per-run-irrelevant flags so the cache slot stays
    stable across a forced-reprocess re-run, and so input/output
    dir paths don't churn the hash. ``--force`` users will hit the
    same dir and overwrite the cached outputs (which is what
    ``--force`` is supposed to mean).

    Which flags count is :func:`pipeline_argv_digest`'s answer, not a second
    one kept here: the run journal records that digest so a later run can
    recognise the same configuration, and two spellings of "same config"
    would have the journal offering an address the run id says belongs
    somewhere else.

    ``extras`` carries the host- and filter-level flags a remote run appends to
    the local argv, so a plate run against a CPU-only host, or with a host
    override, or with the Fetch filter changed, addresses its own directory
    instead of finding the other configuration's outputs already complete
    there."""
    return _run_id_body(cache_key, pipeline_argv_digest(pipeline_argv, extras=extras))


def _run_id_body(cache_key: str, argv_digest: str) -> str:
    """The one spelling of a run id from its two keys (``"run-"`` is prefixed by
    the caller). ``services.remote_recover`` recomputes earlier runs' directories
    from it, so the two cannot come to name different places."""
    return f"{cache_key[:16]}-{argv_digest}"

@dataclass(frozen=True)
class RemoteRunPaths:
    """Every remote path one run owns, derived once.

    ``out`` is the only one a re-attaching run ever re-points; the other three
    stay under this run's own ``run_id``, because
    :meth:`RemoteRunner._sweep_orphaned_allocation` finds a crashed session's
    scheduler job by recomputing exactly that address.
    """

    run_dir: str
    out: str
    pidfile: str
    sentinel: str
    heartbeat: str
    #: Under the run's own directory rather than ``out`` so a re-attached run,
    #: whose ``out`` is borrowed from an earlier one, still owns its request.
    suspend_request: str

def remote_run_dir(host: "RemoteHost", run_id: str) -> str:
    """``{remote_staging_dir}/runs/{run_id}`` — the one place this is spelled.

    It was spelled nine times, across three classes, while the *dataset* address
    right beside it had exactly one definition
    (:meth:`DatasetCache.remote_dataset_dir`). Every change to "where does a run
    live" was therefore an N-site sweep with no mechanical way to discover N,
    and the defects that produced were not hypothetical: a re-attaching run's
    own directory went uncreated because one of the ten was the output path and
    the ``mkdir`` used it, and the cleanup that followed named a different one
    again. ``tests/test_one_definition_of_the_run_dir.py`` holds the rule.
    """
    return f"{host.remote_staging_dir}/runs/{run_id}"

def remote_run_paths(host: "RemoteHost", run_id: str) -> RemoteRunPaths:
    """The paths a run owns, so they cannot disagree about their parent."""
    run_dir = remote_run_dir(host, run_id)
    return RemoteRunPaths(
        run_dir=run_dir,
        out=f"{run_dir}/out",
        pidfile=f"{run_dir}/run.pid",
        sentinel=f"{run_dir}/{UPLOAD_SENTINEL}",
        heartbeat=f"{run_dir}/{UPLOAD_HEARTBEAT}",
        suspend_request=f"{run_dir}/{SUSPEND_REQUEST}",
    )

def _forced_from_argv(pipeline_argv: list[str]) -> tuple[bool, frozenset[str]]:
    """The run's re-processing intent, read back off the argv it will run.

    The argv is the only place both spawn paths agree on what the user asked
    for, and the batched runner already reads ``--force`` back out of it the
    same way. Returns ``(force_all, forced_wells)``.
    """
    force_all = "--force" in pipeline_argv
    wells: list[str] = []
    if "--force_wells" in pipeline_argv:
        i = pipeline_argv.index("--force_wells") + 1
        while i < len(pipeline_argv) and not pipeline_argv[i].startswith("--"):
            wells.append(pipeline_argv[i])
            i += 1
    return force_all, _canonical_force_wells(wells)

def _local_input_dir_from_argv(argv) -> "Path | None":
    """The ``--input_dir`` the local argv named, before the remote rewrite.

    This is the user's own plate directory. For an incremental run the *staged*
    upload is a different, partial directory, and a completeness check pointed
    at that one would call a plate finished on the strength of the slice that
    happened to be re-uploaded.
    """
    argv = list(argv or [])
    for i, arg in enumerate(argv):
        if arg == "--input_dir" and i + 1 < len(argv):
            return Path(argv[i + 1])
        if arg.startswith("--input_dir="):
            return Path(arg.split("=", 1)[1])
    return None

def _parse_argv_flags(argv, multi: set[str], single: set[str]) -> dict:
    """Read *multi*- and *single*-valued flags out of a pipeline argv.

    A multi-valued flag (``--fluor_tokens GFP mCherry DAPI``) consumes entries
    until the next ``--``. A plain ``next(it)`` picks up only the FIRST, which is
    how the batched-remote threshold pass came to see one channel of many.
    """
    out: dict = {}
    argv = [str(a) for a in argv]
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in multi:
            values: list[str] = []
            i += 1
            while i < len(argv) and not argv[i].startswith("--"):
                values.append(argv[i])
                i += 1
            out[arg] = values
            continue
        if arg in single:
            out[arg] = argv[i + 1] if i + 1 < len(argv) else ""
            i += 2
            continue
        i += 1
    return out


def _pipeline_launch_is_pointless(
    pipeline_argv: list[str], expected_well_count: int, completed_remote: set[str],
    *, uploaded: set[str] | None = None, incremental: bool = False,
) -> bool:
    """Whether the remote pipeline can be replaced with a no-op.

    True only when the remote already holds output for every well **and the run
    has not been asked to reprocess anything**. That second clause is the whole
    point of this predicate existing.

    ``_compute_run_id`` deliberately leaves ``--force`` out of its hash so a
    forced re-run lands in the *same* remote output dir and overwrites it —
    which is exactly what stocks that dir with a complete set of ``_out.zip``
    files from the previous run. Without a force term here, those two reasonable
    decisions compose into a guarantee: a forced run always resolves to a dir
    that always looks like a cache hit, so the pipeline is replaced by ``true``,
    nothing is recomputed, nothing is fetched, and every local artefact keeps
    the previous run's bytes and mtime while the run reports success. The
    stronger the user's demand to reprocess, the more certain it was to be
    ignored.

    **The wells, not their number, and never an incremental run.** A count
    compared the uploaded plate with a directory that held as many *other*
    wells' outputs — a resumed run uploading C01 and D01 into a directory
    holding B01 and C01 was a "full cache hit". And an incremental run's upload
    is a split of the groups still missing, which an out.zip's existence says
    nothing about: a partial well's archive is exactly what it has to add to.
    """
    if expected_well_count <= 0 or incremental:
        return False
    force_all, forced_wells = _forced_from_argv(pipeline_argv)
    if force_all or forced_wells:
        return False
    if uploaded is not None:
        return bool(uploaded) and uploaded <= completed_remote
    return len(completed_remote) >= expected_well_count
