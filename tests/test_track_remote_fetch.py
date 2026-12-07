"""A tracked remote run's tracking files come back with the well and go with it (tracker row D5).

Driven through the real ``Fetcher._fetch_one`` and ``FetchedOutputVerifier`` over ``tests/_fake_remote.FakeRemote``,
which runs the remote's commands for real under bash in a temporary ``$HOME``: what these assert is what the host held
and what reached the local output folder. No ``ssh`` or ``rsync`` binary is started.
"""

from __future__ import annotations

import gzip
import json
import threading
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import services.remote_fetch as rf
from services import run_journal as J
from services.remote_fetch import Fetcher, FetchedOutputVerifier
from tests._fake_remote import FakeRemote
from tests._remote_run_fixtures import host  # noqa: F401


@pytest.fixture
def remote(tmp_path):
    return FakeRemote(tmp_path / "remote-host")


@pytest.fixture
def plate(tmp_path, monkeypatch):
    monkeypatch.setattr(J, "index_path", lambda: tmp_path / "index.json")
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    for name in ("A1.zip", "A10.zip"):
        with zipfile.ZipFile(in_dir / name, "w") as zf:
            zf.writestr("Exp_A1_F001_T01_DAPI.tif", b"\0" * 256)
    (tmp_path / "out").mkdir()
    return tmp_path


def _argv(plate, *extra):
    return ["/usr/bin/python", "/local/process_microscopy.py", "--input_dir", str(plate / "in"),
            "--output_dir", str(plate / "out"), "--nuclear_token", "DAPI", *extra]


@pytest.fixture
def spawn(stop_fetchers, host, remote, monkeypatch):  # noqa: F811
    """Start a real ``RemoteRunner.spawn`` on the fake host; hand back the runner (its ``_run`` and ``_fetcher``)."""
    def _spawn(plate, *extra, batch_size=0):
        from services.remote_runner import LocalInputMode, OutputFilter, RemoteRunner, ZippedInput
        from services.remote_upload import DatasetCache

        def _launched(_argv):
            m = MagicMock()
            m.stdout = MagicMock()
            m.stdout.__iter__ = lambda self: iter([])
            m.wait.return_value = 0
            m.returncode = 0
            m.pid = 4242
            return m

        remote.install(monkeypatch, host, on_launch=_launched)
        key = "cachekey" + "0" * 24
        monkeypatch.setattr(DatasetCache, "cache_key", lambda self, z: key)
        monkeypatch.setattr(DatasetCache, "ensure_uploaded", lambda self, z, **k: (key, 0, 0.01))
        monkeypatch.setattr(DatasetCache, "upload_subset", lambda self, *a, **k: (0, 0.01, 0))
        monkeypatch.setattr(RemoteRunner, "sync_required_files", lambda self, **k: None)
        monkeypatch.setattr(FetchedOutputVerifier, "_list_remote_completed_wells", lambda self: set())
        in_dir = plate / "in"
        zipped = ZippedInput(zip_dir=in_dir, mode=LocalInputMode.ZIP,
                             well_zips=(in_dir / "A1.zip", in_dir / "A10.zip"))
        runner = RemoteRunner(host)
        stop_fetchers(runner)
        process = runner.spawn(zipped, plate / "out", pipeline_argv=_argv(plate, *extra),
                               output_filter=OutputFilter.FULL, log_fn=lambda _m: None, batch_size=batch_size)
        if runner._fetcher is None:           # a batched run's fetcher belongs to its process; stop it with the rest
            runner._fetcher = process._fetcher
        return runner

    return _spawn


def _names(well):
    """The four names, in the order they are listed and pulled: links, tracks, exchange, record last."""
    return [f"{well}_links.csv.gz", f"{well}_tracks.csv.gz", f"{well}_exchange.zip", f"{well}_record.json"]


def _track_files(well: str) -> dict[str, bytes]:
    """What the step leaves for *well*: tables, the exchange archive and a record naming one tracked field."""
    record = {"format_version": 1, "well": well, "fields": {"001": {"status": "tracked"}}}
    bodies = [gzip.compress(b"links of " + well.encode()), gzip.compress(b"tracks of " + well.encode()),
              b"PK-exchange-" + well.encode(), json.dumps(record).encode()]
    return dict(zip(_names(well), bodies, strict=True))


def _seed_well(remote, run, well: str, *, tracks: dict[str, bytes] | None) -> None:
    """The well's output as a finished remote run leaves it, with *tracks* under ``tracks/``."""
    out = remote.path(run.remote_output_dir)
    (out / "tracks").mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out / f"{well}_out.zip", "w") as zf:
        zf.writestr(f"Exp_{well}_F001_T01_DAPI_overlay.png", b"\0" * 64)
    (out / f"measurements_{well}.csv.gz").write_bytes(gzip.compress(f"well,fov\n{well},1\n".encode()))
    for name, body in (tracks or {}).items():
        (out / "tracks" / name).write_bytes(body)


def _fetch(runner, well, monkeypatch, log):
    """``Fetcher._fetch_one(well)`` against the fake host; the remote listings it asked for, in order."""
    fetcher = runner._fetcher
    fetcher._log = log.append
    listed: list[str] = []
    real = Fetcher._list_remote_glob

    def spy(self, src_glob):
        listed.append(src_glob)
        return real(self, src_glob)

    monkeypatch.setattr(Fetcher, "_list_remote_glob", spy)
    monkeypatch.setattr(Fetcher, "_pull_settings_marker", lambda self, w: None)
    fetcher._fetch_one(well)
    return listed


def _local_tracks(plate):
    folder = plate / "out" / "tracks"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def _track_listings(listed):
    """The tracking names asked of the remote, in order, as ``tracks/<name>`` (the CSV listing is not tracking's)."""
    return [src.split("/out/", 1)[1] for src in listed if "/out/tracks/" in src]


def _tracking_pulls(remote):
    """The names of the tracking files rsync was asked to move, in order."""
    return [Path(srcs[0]).name for srcs, _dest in remote.transfers if "/tracks/" in srcs[0]]


def _fetch_lines(log):
    return [ln for ln in log if ln.startswith("[fetch]")]


def test_a_well_s_four_tracking_files_arrive_with_the_well_and_a_neighbour_s_do_not(plate, spawn, remote, monkeypatch):
    runner = spawn(plate, "--track", "greedy")
    _seed_well(remote, runner._run, "A1", tracks=_track_files("A1"))
    _seed_well(remote, runner._run, "A10", tracks=_track_files("A10"))
    log: list[str] = []
    listed = _fetch(runner, "A1", monkeypatch, log)
    assert _local_tracks(plate) == sorted(_names("A1"))                       # exactly A1's four, none of A10's
    assert _track_listings(listed) == [f"tracks/{n}" for n in _names("A1")]    # exact names, not "tracks/A1*"
    assert _tracking_pulls(remote) == _names("A1")                            # the record last
    assert _fetch_lines(log) == []                                            # a whole, tracked well says nothing


def test_a_well_with_no_tracking_files_returns_zero_and_logs_nothing(plate, spawn, remote):
    from services.remote_fetch_tracks import fetch_track_files

    runner = spawn(plate, "--track", "greedy")
    _seed_well(remote, runner._run, "A1", tracks=None)
    log: list[str] = []
    runner._fetcher._log = log.append
    assert fetch_track_files(runner._fetcher, "A1") == 0
    assert log == [] and _local_tracks(plate) == []


def test_a_run_that_is_not_tracked_makes_no_listing_call_and_pulls_nothing(plate, spawn, remote, monkeypatch):
    runner = spawn(plate)
    assert runner._run.tracked is False
    _seed_well(remote, runner._run, "A1", tracks=_track_files("A1"))        # the host has them; the run did not ask
    listed = _fetch(runner, "A1", monkeypatch, [])
    assert _track_listings(listed) == [] and _local_tracks(plate) == []


def test_a_record_naming_a_tracked_field_with_no_links_file_says_so_once(plate, spawn, remote, monkeypatch):
    runner = spawn(plate, "--track", "greedy")
    files = _track_files("A1")
    del files["A1_links.csv.gz"]
    _seed_well(remote, runner._run, "A1", tracks=files)
    log: list[str] = []
    _fetch(runner, "A1", monkeypatch, log)
    assert _fetch_lines(log) == [
        "[fetch] Well A1: its tracking record names tracked fields but the links file did not arrive; Review will "
        "show the well as untracked.\n"]


@pytest.mark.parametrize("record", [
    {"format_version": 1, "well": "A1", "fields": {"001": {"status": "skipped"}, "002": {"status": "failed"}}},
    {"format_version": 1, "well": "A1", "fields": {}, "not_tracked": {"status": "skipped", "reason": "no environment"}},
], ids=["every field skipped or failed", "the launcher's not-tracked record"])
def test_a_record_with_nothing_tracked_is_silent(plate, spawn, remote, monkeypatch, record):
    runner = spawn(plate, "--track", "greedy")
    _seed_well(remote, runner._run, "A1", tracks={"A1_record.json": json.dumps(record).encode()})
    log: list[str] = []
    _fetch(runner, "A1", monkeypatch, log)
    assert _local_tracks(plate) == ["A1_record.json"]
    assert _fetch_lines(log) == []


def test_a_record_that_cannot_be_read_says_so(plate, spawn, remote, monkeypatch):
    runner = spawn(plate, "--track", "greedy")
    _seed_well(remote, runner._run, "A1", tracks={"A1_record.json": b"{not json"})
    log: list[str] = []
    _fetch(runner, "A1", monkeypatch, log)
    (line,) = _fetch_lines(log)
    assert line.startswith("[fetch] Well A1: its tracking record cannot be read (A1_record.json cannot be read as JSON")


def test_a_failed_listing_returns_none_warns_pulls_nothing_and_keeps_the_files_on_the_remote(
        plate, spawn, remote, monkeypatch):
    from services.remote_fetch_tracks import fetch_track_files

    runner = spawn(plate, "--track", "greedy")
    fetcher = runner._fetcher
    _seed_well(remote, runner._run, "A1", tracks=_track_files("A1"))
    real = Fetcher._list_remote_glob
    monkeypatch.setattr(
        Fetcher, "_list_remote_glob",
        lambda self, src: ("test-host", None, None) if src.endswith("A1_tracks.csv.gz") else real(self, src))
    assert fetch_track_files(fetcher, "A1") is None
    assert _local_tracks(plate) == []                         # nothing pulled, so no record without its tables
    log: list[str] = []
    fetcher._log = log.append
    monkeypatch.setattr(Fetcher, "_pull_settings_marker", lambda self, w: None)
    deleted: list[list[str]] = []
    monkeypatch.setattr(rf, "delete_remote_paths", lambda host_, paths, **k: deleted.append(list(paths)) or True)
    fetcher._delete_after_download = True
    fetcher._fetch_one("A1")
    assert _fetch_lines(log) == [
        "[fetch] Well A1: its tracking files could not be listed, so they stay on the remote; the well is shown as "
        "untracked until they are fetched.\n"]
    (paths,) = deleted
    assert any(p.endswith("/A1_out.zip") for p in paths)       # its other files go
    assert not any("/tracks/" in p for p in paths)             # its tracks stay


def test_a_batched_run_deletes_a_well_s_four_tracking_files_with_its_other_files(plate, spawn, remote, monkeypatch):
    runner = spawn(plate, "--track", "greedy", batch_size=2)
    run = runner._run
    assert run.tracked is True and runner._fetcher._delete_after_download is True
    _seed_well(remote, run, "A1", tracks=_track_files("A1"))
    deleted: list[list[str]] = []
    monkeypatch.setattr(rf, "delete_remote_paths", lambda host_, paths, **k: deleted.append(list(paths)) or True)
    _fetch(runner, "A1", monkeypatch, [])
    out, rin = run.remote_output_dir, run.remote_input_dir
    assert deleted == [[f"{rin}/A1.zip", f"{out}/A1_out.zip", f"{out}/*_A1.csv", f"{out}/*_A1.csv.gz",
                        *[f"{out}/tracks/{n}" for n in _names("A1")]]]


def _a_run(**kw):
    from services.remote_run_state import _RemoteRun
    from services.remote_runner import LocalInputMode

    return _RemoteRun(run_id="r", cache_key="k", remote_input_dir="/r/in", remote_output_dir="/r/out",
                      remote_pidfile="/r/pid", local_output_dir=Path("out"), local_input_mode=LocalInputMode.ZIP, **kw)


def test_the_delete_list_has_the_tracking_paths_only_for_a_tracked_run_whose_files_were_seen():
    from services.remote_fetch_nanowells import well_files_to_delete

    plain = ["/r/in/A1.zip", "/r/out/A1_out.zip", "/r/out/*_A1.csv", "/r/out/*_A1.csv.gz"]
    assert well_files_to_delete(_a_run(), "A1") == plain
    assert well_files_to_delete(_a_run(tracked=True), "A1", keep_tracks=True) == plain
    assert well_files_to_delete(_a_run(tracked=True), "A1") == plain + [f"/r/out/tracks/{n}" for n in _names("A1")]
    assert well_files_to_delete(_a_run(nanowell=True), "A1") == []


# ── the flag, through each of the three places a run is built ───────────────────────────────────────

@pytest.mark.parametrize("batch_size", [0, 2], ids=["RemoteRunner.spawn", "the batched process"])
def test_a_run_built_by_spawn_or_by_the_batched_process_knows_whether_it_is_tracked(plate, spawn, batch_size):
    assert spawn(plate, "--track", "greedy", batch_size=batch_size)._run.tracked is True
    assert spawn(plate, batch_size=batch_size)._run.tracked is False


def test_a_recovered_run_knows_whether_it_is_tracked(plate, spawn, monkeypatch):
    import services.remote_recover as rr
    from services.remote_runner import OutputFilter

    seen = []

    class _Stop(Exception):
        pass

    def _verifier(host_, run, *a, **k):
        seen.append(run)
        raise _Stop

    runner = spawn(plate)
    monkeypatch.setattr(rr, "FetchedOutputVerifier", _verifier)
    for argv, tracked in ((_argv(plate, "--track", "greedy"), True), (_argv(plate), False)):
        with pytest.raises(_Stop):
            rr._recover_from(runner, "~/somewhere/out", plate / "out", argv, OutputFilter.FULL,
                             log=lambda _m: None, stop=threading.Event())
        assert seen[-1].tracked is tracked


# ── the end-of-run retry ────────────────────────────────────────────────────────────────────────────

def test_a_well_the_end_of_run_retry_recovers_has_its_four_tracking_files_locally(plate, spawn, remote):
    runner = spawn(plate, "--track", "greedy")
    _seed_well(remote, runner._run, "A10", tracks=_track_files("A10"))
    _seed_well(remote, runner._run, "A01", tracks=_track_files("A01"))
    logs: list[str] = []
    verifier = FetchedOutputVerifier(runner.host, runner._run, runner._cache, threading.Event())
    verifier._retry_missing_wells(["missing CSV for A10"], log=logs.append)
    assert (plate / "out" / "A10_out.zip").is_file() and (plate / "out" / "measurements_A10.csv.gz").is_file()
    assert _local_tracks(plate) == sorted(_names("A10"))                    # its four, and not the other well's
    assert _tracking_pulls(remote) == _names("A10")                         # in order, the record last


def test_the_names_are_the_ones_the_launcher_and_the_tables_module_write():
    from pipeline.tracking_launch import track_file_names as launcher_names
    from services.remote_fetch_tracks import track_file_names

    for well in ("A1", "A10", "B03"):
        assert list(track_file_names(well)) == _names(well) == list(launcher_names(well))
