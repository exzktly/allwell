"""What All-Well keeps on a host, for an AI agent: the *Storage…* window of Manage Remotes, looked at and cleaned up by name.

Everything that touches the host is ``services.remote_storage``, whose script decides again on the host, at the moment it
deletes, what is All-Well's, whose it is and what is in use. Here there is only what the window leaves to the person at it:

* **The person approves each deletion**, on a form that names every folder. ``plan_id`` is of what that form said. The folders
  are looked at again when they approve and again in the job, and anything that has changed is a refusal.
* **What a run that is going on, waits or was suspended would use is not offered**, whoever's it is (:func:`_uses`). The window
  only warns that resuming starts over.

The window's expiry dates, its *Keep* and its host rule stay the person's.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass
from pathlib import Path

from agent import jobs, plans, turns
from agent.job_process import Failed, Job, Short, Stopped
from agent.protocol import DeleteStorage, HostStorage, Refused, need
from analyze.agent_run import _check_sign_in, _saved, _target
from analyze.remote_storage_dialog import _date, delete_warnings, expiry_text, human_bytes, outcome_text
from services import remote_storage as rs
from services import run_journal
from services.job_kinds import KIND_LABEL
from services.job_lanes import WATCH, folders
from services.job_queue import JobState
from services.remote_config import RemoteHost
from services.remote_upload import DatasetCache
from services.suspend_record import same_dir

KIND = "storage-delete"
#: How long a listing may take: it measures every folder, and a client waits three minutes for an answer.
LISTING_LIMIT_S = 120.0
#: The most folders of one listing, and of one form.
MOST_LISTED, MOST_AT_ONCE = 100, 12
_NOTHING_MORE = frozenset({JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED})
_IF_IT_STOPS = "Folders it had come to are gone, and the others are as they were. list_host_storage says what is left."


# ── looking ─────────────────────────────────────────────────────────────────

def _host(name: str) -> RemoteHost:
    saved = _saved()
    need(name, list(saved), "saved connection")
    return saved[name]


def _listed(host: RemoteHost) -> rs.Listing:
    _check_sign_in(host)
    listing, why = rs.list_storage(DatasetCache(host), timeout_s=LISTING_LIMIT_S)
    if listing is None or why:
        raise Refused(f"What All-Well keeps on {host.name} could not be listed: {why or 'the host gave no answer'}. A folder with very "
                      "many files can take longer to measure than there is time here; the Storage window of Manage Remotes waits longer.")
    return listing


def _folder(item: rs.StorageItem) -> str:
    """What the tools call it: where it is in the host's staging folder."""
    return f"{'runs' if item.kind == 'run' else 'datasets'}/{item.name}"


def _told(item: rs.StorageItem, listing: rs.Listing, host: RemoteHost, uses: list[_Use]) -> dict:
    why_not = _why_not(item, uses)
    return {"folder": _folder(item), "kind": item.kind, "project": item.project or None, "bytes": item.size,
            "size": human_bytes(item.size), "created": _date(item.created), "last_used": _date(item.last_used),
            "expires": expiry_text(item, listing.now, host.storage_expiry_days)[0],
            "results_downloaded": item.fetched if item.kind == "run" else None, "local_output": item.output_dir or None,
            "run_from": item.label.get("client") or None, "can_be_deleted": why_not is None, "why_not": why_not}


def show(asked: HostStorage) -> dict:
    """The window's list, the largest folders first."""
    host = _host(asked.run_on)
    listing, uses = _listed(host), _uses(host)
    items = sorted(listing.items, key=lambda i: (-(i.size or 0), i.name))
    return {"run_on": _target(host), "staging_folder": host.remote_staging_dir, "folders_in_all": len(items),
            "size": human_bytes(sum(i.size or 0 for i in items)), "free": human_bytes(listing.free_bytes),
            "folders": [_told(i, listing, host, uses) for i in items[:MOST_LISTED]],
            "smaller_ones_not_listed": max(0, len(items) - MOST_LISTED)}


# ── what is still wanted ────────────────────────────────────────────────────

@dataclass(frozen=True)
class _Use:
    """A run that would use what the host has of it."""

    who: str
    places: frozenset[str]                       # where its images are and its results go, on this computer
    names: frozenset[tuple[str, str]] = frozenset()     # (kind, name) of the folders its journal names


def _uses(host: RemoteHost) -> list[_Use]:
    found = []
    for entry in run_journal.suspended_or_going_on():
        out = str(entry["output_dir"])
        journal = run_journal.read_journal(out)
        remote = journal.remote if journal is not None else {}
        if remote.get("host_alias") not in (None, "", host.ssh_alias):
            continue                             # what it goes on with is on another host
        said = "suspended" if entry.get("outcome") else "still going on, or was cut off"
        found.append(_Use(f"the run into {out}, which is {said}", _places([str(entry.get("input_dir") or "")], [out]),
                          frozenset({("run", str(remote.get("run_id"))), ("dataset", str(remote.get("cache_key")))})))
    for job_id in jobs.every():
        begun = jobs.asked(job_id)
        if begun["kind"] == "run" and jobs.state(job_id) in jobs.LIVE:
            found.append(_Use(f"job {job_id} ({begun['title']})", _places(begun["reads"], [begun["writes"]])))
    try:
        queued = turns.persons_jobs()
    except turns.UNREADABLE as exc:
        raise Refused("The person's own Job Queue could not be read, so what it still needs on the host is not known. They can clean up "
                      "in All-Well, in the Storage window of Manage Remotes.") from exc
    for job in queued:
        if job.kind == "analyze" and job.state not in _NOTHING_MORE:
            reads, writes = folders(job.kind, job.spec)
            found.append(_Use(f"a job of the person's own Job Queue ({job.label or KIND_LABEL['analyze']}, {job.state})",
                              _places(reads, writes)))
    return found


def _places(reads, writes) -> frozenset[str]:
    """Each folder, and of a dataset the two that the host's label names: that of its images and that of its results. By name
    alone, because a dataset that was moved or cannot be read now is still the one the run would go on with."""
    places = {Path(p) for p in (*reads, *writes) if p}
    datasets = {p.parent if p.name in ("in", "out") else p for p in places}
    return frozenset(str(p) for p in places | {d / part for d in datasets for part in ("in", "out")})


def _why_not(item: rs.StorageItem, uses: list[_Use]) -> str | None:
    """Why *item* cannot be deleted here, or ``None``. The host decides the first three again."""
    if not item.ours:
        return "All-Well did not make it"
    if not item.mine:
        return "it is another user's"
    if item.active is not False:
        return f"it is in use: {item.in_use_why or 'the host did not say by what'}"
    of = [str(p) for p in (item.output_dir, item.label.get("input_dir")) if p]
    for use in uses:
        if (item.kind, item.name) in use.names or any(same_dir(p, place) for p in of for place in use.places):
            return f"{use.who} would use it"
    return None


# ── deleting ────────────────────────────────────────────────────────────────

def _chosen(run_on: str, folders: list[str]) -> tuple[RemoteHost, list[rs.StorageItem], dict]:
    """The folders to delete, and what the person approves. Refused as a whole where one of them is not to be deleted."""
    if not folders or len(folders) > MOST_AT_ONCE:
        raise Refused(f"folders: name between 1 and {MOST_AT_ONCE} folders at a time, so that the person can read each of them.")
    host = _host(run_on)
    listing = _listed(host)
    by_folder, uses = {_folder(i): i for i in listing.items}, _uses(host)
    unknown = [f for f in folders if f not in by_folder]
    if unknown:
        raise Refused(f"{host.name} has no {', '.join(unknown)}. Name each folder as list_host_storage does.")
    items = [by_folder[f] for f in dict.fromkeys(folders)]
    kept = [f"{_folder(i)}, because {why}" for i in items if (why := _why_not(i, uses))]
    if kept:
        raise Refused(f"Nothing was deleted. Not to be deleted: {'; '.join(kept)}. Leave these out, or the person can look at them in "
                      "All-Well, in the Storage window of Manage Remotes.", kept)
    told = [{k: v for k, v in _told(i, listing, host, uses).items() if k not in ("can_be_deleted", "why_not", "expires")}
            | {"kept_forever": i.expiry == rs.KEEP} for i in items]
    here = socket.gethostname()
    elsewhere = sorted({t["run_from"] for t in told if t["run_from"] and t["run_from"] != here})
    asked = {"run_on": _target(host), "staging_folder": host.remote_staging_dir, "folders": told,
             "size": human_bytes(sum(i.size or 0 for i in items)), "other_computers": elsewhere}
    plan_id = plans.plan_id({"work": KIND, **asked, "alias": host.ssh_alias, "used": [i.last_used for i in items]})
    return host, items, {**asked, "loses": delete_warnings(items, listing.now), "plan_id": plan_id}


def delete(asked: DeleteStorage) -> dict:
    """Begin the job that deletes. Without the person's approval, what would be deleted and no job."""
    host, _items, planned = _chosen(asked.run_on, asked.folders)
    if not asked.approved:
        return planned
    if planned["plan_id"] != asked.plan_id:
        raise Refused(f"What would be deleted on {host.name} is not what the person approved: a folder or the connection has changed "
                      "since. Nothing was deleted. Look with list_host_storage and ask again.")
    return jobs.start(KIND, {"run_on": host.name, "folders": asked.folders, "plan_id": asked.plan_id}, writes=None, lane=WATCH,
                      title=f"Delete {len(planned['folders'])} folder(s) on {host.name}", if_it_stops=_IF_IT_STOPS)


def run(instructions: dict, job: Job) -> dict:
    """The job: look once more, and have the host delete what the person approved."""
    job.progress(stage="Looking at the folders again")
    host, items, planned = _chosen(instructions["run_on"], instructions["folders"])
    if planned["plan_id"] != instructions["plan_id"]:
        raise Refused(f"A folder on {host.name} has changed since the person approved this. Nothing was deleted. Ask again.")
    if job.stop_asked():
        raise Stopped("It was stopped before anything was deleted.")
    job.progress(stage=f"Deleting {len(items)} folder(s)")
    outcomes, why = rs.delete_items(DatasetCache(host), items)
    gone = [_folder(i) for i in items if rs.status_of(outcomes[(i.kind, i.name)]) == "gone"]
    said = outcome_text(outcomes, why, "deleted")
    result = {"run_on": _target(host), "deleted": gone, "left": [_folder(i) for i in items if _folder(i) not in gone], "said": said}
    if len(gone) < len(items):
        raise (Short if gone else Failed)(said, result)
    return result
