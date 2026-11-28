"""Send a remote nanowell run the tile registration and cell masks this computer already holds for its wells.

A nanowell well's tiles are registered (placed against each other) before anything is measured, and the result is
kept in its grid record, ``nanowells/<well>_grid.json``, keyed on everything it depends on
(``pipeline.nanowell_run.registration_key``: the algorithm, the acquisition record, every tile's pixels, the
geometry). A run reuses a stored placement whose key matches instead of registering again
(``pipeline.nanowell_task.stored_placements`` / ``nanowell_run.stored_placement``), reading it from the folder named by
``--nanowell_registration_from`` and then from its own output folder.

A remote run had neither: the host's output folder is a fresh one, and ``--nanowell_registration_from`` names a
folder on this computer, so ``RemoteRunner._build_remote_argv`` drops it. Re-running a well on a host therefore
registered every tile again, however many times the well had been registered before. So before a remote nanowell
run starts, :func:`send_registration` uploads, for each well the run sends, the grid record of the first local folder
that has one — the Reuse registration folder, then the run's own output folder, the order the pipeline reads them
in — into ``<run_dir>/reg/nanowells/``, and the run is given ``--nanowell_registration_from <run_dir>/reg``.

The well's cell masks (``<well>_masks.npz``, ``pipeline.nanowell_masks``) go the same way, chosen independently from
the same folders: each mask is keyed on the segmenter's exact input, and the host's run reads them from that folder
when its own output folder has none (``nanowell_task._masks_source``), so a re-run segments only the crops whose
input changed. The Fetcher brings them back with each well's tables (``remote_fetch_nanowells._fetch_masks``), so a
remote run's masks are here for the next one.

When a person named the Reuse registration folder, each well's located timepoints (``<well>_located.npz``,
``pipeline.nanowell_located``) are sent from it too, and the host takes them as they are, exactly as a local run
does. When nobody did, the folder is only this computer's output folder carried along, and the host is told so
(``--nanowell_registration_carried``, appended by ``RemoteRunner._build_remote_argv``): it then reuses each
placement and mask only where it fits, and locates every timepoint.

Nothing is trusted for having been sent: the host takes a stored placement only when its key matches what it would
compute from the images it has, so a record from other images, another plate or an older algorithm is ignored there
exactly as it would be here. A failed upload costs only the reuse, never the run.

What the host's run records about that folder describes the host, and its sidecar is fetched back as this
computer's: ``execution_options`` is the host's ``vars(args)``, so it names ``<run_dir>/reg`` — a folder that exists
only there — beside ``nanowell_registration_carried`` / ``nanowell_registration_identity``, which only the host is
ever given. Restored from the dataset (*Re-run anchored wells…*, *Open pipeline_info.json*), that path filled the
form's *Reuse registration from* with a folder this computer does not have, and the run was refused for it.
:func:`localize_recorded_registration` puts back this computer's own answer — the folder the person named, or none —
each time the sidecar is fetched, so the record says what a local run with the same settings would have said.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from pathlib import Path

from services.remote_fetch_nanowells import LOCATED_SUFFIX, MASKS_SUFFIX, NANOWELL_DIR
from services.remote_run_id import _parse_argv_flags
from util.aw_safe import swallow
from util.json_write import try_write_json_atomic

REG_DIR = "reg"
#: The parser destination of ``--nanowell_registration_from``, as a sidecar's ``execution_options`` records it.
REGISTRATION_FROM = "nanowell_registration_from"
#: What a host's run alone is given about the folder it reuses registration from (``RemoteRunner._build_remote_argv``):
#: never an option a run on this computer takes, so a sidecar fetched back states them as a local run would — unset.
HOST_ONLY_REGISTRATION = {"nanowell_registration_carried": False, "nanowell_registration_identity": None}
#: What is sent of each well, by suffix: its grid record (the registration) and its cell masks, each from the first
#: folder that has it, and — from a folder a person named only — its located timepoints.
SENT_SUFFIXES = ("_grid.json", MASKS_SUFFIX, LOCATED_SUFFIX)


def local_grids(pipeline_argv, wells: Iterable[str]) -> list[Path]:
    """Each of *wells*' grid record and cell masks on this computer, each from the first folder that has it: the Reuse
    registration folder (``--nanowell_registration_from``), then the run's output folder; and its located timepoints
    (``pipeline.nanowell_located``) from the Reuse registration folder alone, because the host takes those as they
    are, which only a folder a person named may be. Empty for a run that is not a nanowell run."""
    if "--nanowell_format" not in [str(a) for a in pipeline_argv]:
        return []
    flags = _parse_argv_flags(pipeline_argv, multi=set(),
                              single={"--nanowell_registration_from", "--output_dir"})
    folders = [Path(f).expanduser() for f in (flags.get("--nanowell_registration_from"), flags.get("--output_dir"))
               if f]
    found = []
    named = folders[:1] if flags.get("--nanowell_registration_from") else []
    for well in sorted(set(wells)):
        for suffix in SENT_SUFFIXES:
            for folder in (named if suffix == LOCATED_SUFFIX else folders):
                path = folder / NANOWELL_DIR / f"{well}{suffix}"
                if path.is_file():
                    found.append(path)
                    break
    return found


def send_registration(cache, run_dir: str, pipeline_argv, wells: Iterable[str],
                      log: Callable[[str], None]) -> str:
    """Upload *wells*' local grid records and masks into ``<run_dir>/reg/nanowells/``: the folder to pass the host's run as
    ``--nanowell_registration_from``, or ``""`` when there was nothing to send or it could not be sent."""
    grids = local_grids(pipeline_argv, wells)
    if not grids:
        return ""
    reg = f"{run_dir}/{REG_DIR}"
    with swallow("sending the wells' stored registration to the remote"):
        cache._ssh_run(["mkdir", "-p", f"{reg}/{NANOWELL_DIR}"], check=True)
        # No log_fn: these are not wells, and the progress view reads every "↑" line as one.
        _sent, _elapsed, rc = cache.upload_subset(grids, f"{reg}/{NANOWELL_DIR}")
        if rc == 0:
            wells_sent = len({p.name[: -len(sfx)] for p in grids for sfx in SENT_SUFFIXES if p.name.endswith(sfx)})
            masks = sum(1 for p in grids if p.name.endswith(MASKS_SUFFIX))
            located = sum(1 for p in grids if p.name.endswith(LOCATED_SUFFIX))
            log(f"[remote] stored registration sent for {wells_sent} well(s), cell masks for {masks}, located "
                f"timepoints for {located}\n")
            return reg
        log(f"[remote] warn: the wells' stored registration could not be sent (rsync rc={rc}); the host registers "
            f"their tiles again\n")
    return ""


def named_registration(pipeline_argv) -> str:
    """The Reuse registration folder a person named for this run on this computer (``--nanowell_registration_from``
    in the local *pipeline_argv*), or ``""`` when none was."""
    flags = _parse_argv_flags(pipeline_argv, multi=set(), single={"--nanowell_registration_from"})
    return str(flags.get("--nanowell_registration_from") or "")


def localize_recorded_registration(info_path: Path, registration_dir: str, named: str) -> bool:
    """Rewrite the fetched sidecar at *info_path* so its registration options are this computer's, not the host's.

    *registration_dir* is the host folder this run was given as ``--nanowell_registration_from``
    (``_RemoteRun.registration_dir``) and *named* the folder the person named here (:func:`named_registration`).
    Only a sidecar recording exactly *registration_dir* is touched — one from another run, or from a run that sent
    nothing, states its own settings and is left as it is. The folder becomes *named*, or ``None`` when nobody named
    one, and :data:`HOST_ONLY_REGISTRATION` is reset. The settings key is unchanged by it
    (``util.settings_digest._registration_value``): a carried folder was never keyed, and the named folder's
    identity is the one the host was sent. Returns whether it wrote."""
    if not registration_dir:
        return False
    try:
        info = json.loads(Path(info_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    opts = info.get("execution_options") if isinstance(info, dict) else None
    if not isinstance(opts, dict) or opts.get(REGISTRATION_FROM) != registration_dir:
        return False
    opts[REGISTRATION_FROM] = named or None
    opts.update(HOST_ONLY_REGISTRATION)
    return try_write_json_atomic(Path(info_path), info)
