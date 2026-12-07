"""Bring a tracked well's tracking files back from the remote host, and delete them with the well (tracker D5).

A run started with ``--track`` makes the pipeline write four files per well beside its other output, under
``<output dir>/tracks/``: the links table, the tracks table, the exchange archive and the record, in that order
(:func:`track_file_names`; the record is last, so a record never exists before the tables it describes). The Fetcher
pulls them into ``out/tracks/`` with the well (:func:`fetch_track_files`, called from ``Fetcher._fetch_one`` through
:func:`fetch_tracks_of`) and a batched run deletes them from the remote with the well's other files
(:func:`track_paths_to_delete`, appended by ``remote_fetch_nanowells.well_files_to_delete``).

Names are exact, never a pattern built on the well label: a glob on ``A1`` would also match ``A10``. There are no
transit directories (those exist for incremental fetches, and a tracked run is never incremental), so a file lands
directly in ``tracks/``.

A well whose tracking files could not be *listed* is recorded in the fetcher's ``_track_fetch_failed``: its tracking
files are then kept on the remote when the well's other files are deleted, rather than removed unseen.

This lives in its own module because ``services/remote_fetch.py`` is line-budgeted: the hooks there are single calls.
"""

from __future__ import annotations

from pathlib import Path

#: The folder of a run's output the tracking files are in, locally and on the host.
TRACKS_DIR = "tracks"


def track_file_names(well: str) -> tuple[str, str, str, str]:
    """The names of *well*'s links, tracks, exchange and record files, in that order (the record last).

    The ``.name`` of ``pipeline.track_tables``' path functions, imported inside the function so importing the fetcher
    does not import pandas.
    """
    from pipeline import track_tables as tt

    folder = Path()
    return (tt.links_path(folder, well).name, tt.tracks_path(folder, well).name,
            tt.exchange_path(folder, well).name, tt.record_path(folder, well).name)


def track_paths_to_delete(run, well: str) -> list[str]:
    """The four exact remote paths of *well*'s tracking files, for the batched run's per-well delete."""
    return [f"{run.remote_output_dir}/{TRACKS_DIR}/{name}" for name in track_file_names(well)]


def fetch_track_files(fetcher, well: str) -> int | None:
    """Pull *well*'s tracking files into ``out/tracks/``; return how many landed, or ``None`` when a remote listing
    failed and the caller must treat the well's fetch as incomplete.

    ``0`` at once for a run that is not tracked. The four exact names are listed, in order, before anything is pulled:
    if any listing fails nothing is pulled, so a record can never land without the tables it describes. A well with
    no tracking files returns ``0`` and logs nothing. After the pull the local record is read, and a record that names
    a tracked field with no links file beside it says so (the well would read as untracked in Review).
    """
    run = fetcher.run
    if not run.tracked:
        return 0
    listed: list[tuple[str, list[str]]] = []
    for name in track_file_names(well):
        host, files, _bytes = fetcher._list_remote_glob(
            f"{fetcher.host.ssh_alias}:{run.remote_output_dir}/{TRACKS_DIR}/{name}")
        if files is None:
            return None
        if files:
            listed.append((host, files))
    dest = Path(run.local_output_dir) / TRACKS_DIR
    pulled = 0
    for host, files in listed:
        dest.mkdir(parents=True, exist_ok=True)
        pulled += fetcher._pull_listed(host, files, dest)
    if pulled:
        _warn_of_a_record_without_links(fetcher, well, dest)
    return pulled


def fetch_tracks_of(fetcher, well: str) -> None:
    """``Fetcher._fetch_one``'s call: :func:`fetch_track_files`, and what a failed listing means for the well."""
    if fetcher.run.tracked and fetch_track_files(fetcher, well) is None:
        fetcher._track_fetch_failed.add(well)
        fetcher._log(f"[fetch] Well {well}: its tracking files could not be listed, so they stay on the remote; "
                     f"the well is shown as untracked until they are fetched.\n")


def _warn_of_a_record_without_links(fetcher, well: str, folder: Path) -> None:
    """Decision 15: a record naming a ``tracked`` field with no links file beside it is a well Review shows as untracked."""
    from pipeline import track_tables as tt

    record_file = tt.record_path(folder, well)
    if not record_file.is_file():
        return
    try:
        record = tt.read_record(record_file)
    except tt.TrackError as err:
        fetcher._log(f"[fetch] Well {well}: its tracking record cannot be read ({err}).\n")
        return
    fields = record.get("fields")
    statuses = [f.get("status") for f in fields.values() if isinstance(f, dict)] if isinstance(fields, dict) else []
    if "tracked" in statuses and not tt.links_path(folder, well).is_file():
        fetcher._log(f"[fetch] Well {well}: its tracking record names tracked fields but the links file did not "
                     f"arrive; Review will show the well as untracked.\n")


def pull_tracks_again(verifier, well: str, log) -> None:
    """The end-of-run retry's pull of *well*'s tracking files, once it has re-pulled the well's output.

    Each name is an optional pull (a source the host does not have is not an error), the record last, into
    ``out/tracks/``.
    """
    run = verifier._run
    if run is None or not run.tracked:
        return
    remote = f"{verifier.host.ssh_alias}:{run.remote_output_dir}/{TRACKS_DIR}"
    dest = Path(run.local_output_dir) / TRACKS_DIR
    for name in track_file_names(well):
        verifier._rsync_optional(f"{remote}/{name}", dest / name, log_fn=log)
