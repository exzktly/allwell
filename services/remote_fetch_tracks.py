"""Bring a tracked well's tracking files back from the remote host, and delete them with the well (tracker D5).

A run started with ``--track`` makes the pipeline write four files per well beside its other output, under
``<output dir>/tracks/``: the links table, the tracks table, the exchange archive and the record, in that order
(:func:`track_file_names`; the record is last, so a record is requested after the tables it describes). The Fetcher
pulls them into ``out/tracks/`` with the well (:func:`fetch_track_files`, called from ``Fetcher._fetch_one`` through
:func:`fetch_tracks_of`) and a batched run deletes them from the remote with the well's other files
(:func:`track_paths_to_delete`, appended by ``remote_fetch_nanowells.well_files_to_delete``).

Names are exact, never a pattern built on the well label: a glob on ``A1`` would also match ``A10``. The four are
listed in **one** remote call and, when the well is first fetched, pulled in **one** rsync (one each with an rsync below
3.0, which takes a single remote source). There are no transit
directories (those exist for incremental fetches, and a tracked run is never incremental), so a file lands directly
in ``tracks/``.

**A well whose tracking files did not all arrive is not done.** It is recorded in ``_RemoteRun.tracks_unfetched``
(the listing failed, or a pull did not land): its tracking files are kept out of the batched per-well delete, and
``remote_fetch_verify.well_shortfall`` names it, so verification fails and the end-of-run cleanup, the storage
bookkeeping and the clean-up of an earlier attempt's directory all wait. The end-of-run retry
(:func:`pull_tracks_again`) lists and pulls again, and takes the well out of the set only when the listing succeeded
and every pull landed.

This lives in its own module because ``services/remote_fetch.py`` is line-budgeted: the hooks there are single calls.
"""

from __future__ import annotations

from pathlib import Path

from services import remote_listing
from services.remote_config import resolve_rsync_binary, to_rsync_path
from services.remote_transport import (
    _remote_quote, _rsync_ssh_transport, _rsync_takes_several_sources, rsync_remote,
)

#: The folder of a run's output the tracking files are in, locally and on the host.
TRACKS_DIR = "tracks"

#: What ``well_shortfall`` says of a well in ``run.tracks_unfetched``, after the well's label.
UNFETCHED = "its tracking files could not be fetched"


def track_file_names(well: str) -> tuple[str, str, str, str]:
    """The names of *well*'s links, tracks, exchange and record files, in that order (the record last).

    The ``.name`` of ``pipeline.track_tables``' path functions, imported inside the function so importing the fetcher
    does not import pandas.
    """
    # heavy: would load numpy, pandas
    from pipeline import track_tables as tt

    folder = Path()
    return (tt.links_path(folder, well).name, tt.tracks_path(folder, well).name,
            tt.exchange_path(folder, well).name, tt.record_path(folder, well).name)


def track_paths_to_delete(run, well: str) -> list[str]:
    """The four exact remote paths of *well*'s tracking files, for the batched run's per-well delete."""
    return [f"{run.remote_output_dir}/{TRACKS_DIR}/{name}" for name in track_file_names(well)]


def _glob_of(run, alias: str, well: str) -> str:
    """The four exact paths as one listing argument (``<alias>:<path> <path> …``): no pattern, so ``A1`` never lists
    ``A10``'s files."""
    return f"{alias}:{' '.join(map(_remote_quote, track_paths_to_delete(run, well)))}"


def fetch_track_files(fetcher, well: str) -> int | None:
    """Pull *well*'s tracking files into ``out/tracks/``; return how many landed, or ``None`` when the well's fetch
    is incomplete: a listing failed, or a listed file did not land.

    ``0`` at once for a run that is not tracked. A well with no tracking files returns ``0`` and logs nothing. After
    a pull the local record is read, and a record that names a tracked field with no links file beside it says so (the
    well would read as untracked in Review).
    """
    return _fetch(fetcher, well)[0]


def _fetch(fetcher, well: str) -> tuple[int | None, str]:
    """:func:`fetch_track_files`, and what went wrong when it is ``None``: ``"listed"`` or ``"pulled"``."""
    run = fetcher.run
    if not run.tracked:
        return 0, ""
    host, files, _bytes = fetcher._list_remote_glob(_glob_of(run, fetcher.host.ssh_alias, well))
    if files is None:
        return None, "listed"
    if not files:
        return 0, ""
    dest = Path(run.local_output_dir) / TRACKS_DIR
    dest.mkdir(parents=True, exist_ok=True)
    # One command for all of them where rsync can take that; else one each, in the listed order. Every one is tried,
    # as one command goes on past a file it cannot send, and any that fails leaves the well incomplete.
    groups = [files] if _rsync_takes_several_sources() else [[f] for f in files]
    landed = [fetcher._rsync([resolve_rsync_binary(), *_rsync_ssh_transport(fetcher.host), "-a", "--timeout=120",
                              *rsync_remote(host, *group), to_rsync_path(dest).rstrip("/") + "/"])
              for group in groups]
    if not all(landed):
        return None, "pulled"
    _warn_of_a_record_without_links(fetcher, well, dest)
    return len(files), ""


def fetch_tracks_of(fetcher, well: str) -> None:
    """``Fetcher._fetch_one``'s call: :func:`fetch_track_files`, and what an incomplete fetch means for the well."""
    landed, why = _fetch(fetcher, well)
    if landed is None:
        fetcher.run.tracks_unfetched.add(well)
        fetcher._log(f"[fetch] Well {well}: its tracking files could not be {why}, so they stay on the remote; "
                     f"the well is shown as untracked until they are fetched.\n")


def _warn_of_a_record_without_links(fetcher, well: str, folder: Path) -> None:
    """Decision 15: a record naming a ``tracked`` field with no links file beside it is a well Review shows as untracked."""
    # heavy: would load numpy, pandas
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
    """The end-of-run retry's pull of *well*'s tracking files.

    The four exact names are listed in one call and each listed file is an optional pull into ``out/tracks/`` (record
    last), so a well with no tracking files makes no pull and writes no note. The well leaves
    ``run.tracks_unfetched`` only when the listing succeeded and every pull landed.
    """
    run = verifier._run
    if run is None or not run.tracked:
        return
    host, files, _bytes = remote_listing.list_remote_glob(
        verifier.host, _glob_of(run, verifier.host.ssh_alias, well),
        on_failure=lambda why: log(f"[remote] end-of-run retry: {well}'s tracking files could not be listed ({why}); "
                                    f"the remote copy is kept.\n"))
    if files is None:
        return
    dest = Path(run.local_output_dir) / TRACKS_DIR
    landed = [verifier._rsync_optional(f"{host}:{f}", dest / Path(f).name, log_fn=log) for f in files]
    if all(landed):
        run.tracks_unfetched.discard(well)


def wells_with_tracks_not_here(host, remote_output_dir: str, local_output_dir) -> list[str] | None:
    """The wells whose tracking record an output directory on the remote holds and ``out/tracks/`` here does not, or
    ``None`` when the remote could not be listed. For ``remote_reuse``: an earlier attempt's directory with such a
    well still holds work this run did not bring home, and is not removed."""
    _host, files, _bytes = remote_listing.list_remote_glob(host, f"{host.ssh_alias}:{_remote_quote(f'{remote_output_dir}/{TRACKS_DIR}')}/*_record.json")
    if files is None:
        return None
    here = Path(local_output_dir) / TRACKS_DIR
    return sorted(Path(f).name.removesuffix("_record.json") for f in files if not (here / Path(f).name).is_file())
