"""A whole-volume run writes no ``<well>_out.zip``, and every remote reader that asked for one now accepts that (Z-stack V12).

V1b's whole-volume run measures a well and seals it and writes no image archive (``pipeline.zstack_volume.
writes_no_archive``). The remote layer asked for the archive in five places, and each read the missing one as a loss:

* the **listing** of what a remote output directory holds (``remote_finished_wells.list_remote_outputs`` — reuse,
  recover, re-attach; ``remote_batch_resume.find_leftovers`` — batch resume; ``remote_listing.list_completed_wells`` —
  verification's discovery of wells the host skipped), so every volume well was re-run;
* ``Fetcher._fetch_one``, which pulled the archive first and returned when it was missing, journalling the well not-fetched;
* ``Fetcher._retry_missing_wells``, which re-pulled the archive and would not credit a well without it;
* the run plate's fetch pairing (``pipeline_runner.ProgressTracker``), which turns a well "downloaded" when the zip's line
  and the CSV's both arrive, and never saw a zip line.

The signal is the run's own argv (``--z_handling volume``), read once into ``_RemoteRun.no_archive``, because the in-stream
Fetcher pulls the sidecar before the host has merged its ``z`` block. Every test drives the app's own call order against a
host that runs its commands for real (``tests/_fake_remote.FakeRemote``; no ssh or rsync starts), puts a volume well
that wrote no zip on it, and asserts what reached the output folder, the journal and the plate. Each has the 2-D well beside
it, which still needs its archive.
"""

from __future__ import annotations

import gzip
import json
import subprocess
import threading
import types
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from services.remote_fetch import FetchedOutputVerifier, Fetcher
from tests._fake_remote import FakeRemote
from tests._remote_run_fixtures import WELLS, _pipeline_runner, host, plate  # noqa: F401

SCHEMA = "experiment:channel:well:fov:timepoint"


# ── the signal ──────────────────────────────────────────────────────────────

def test_the_argv_answer_is_the_plans():
    """One predicate: the argv form and the plan form of "this run writes no archive" are the same answer."""
    from pipeline.cli_args import build_parser
    from pipeline.zstack_volume import VolumePlan, VolumeScale, args_write_no_archive, writes_no_archive
    from services.remote_finished_wells import argv_writes_no_archive

    plan = VolumePlan(volume_method="x", smfish_filter_z=None, scale=VolumeScale(None, None, None))
    volume = ["--input_dir", "i", "--output_dir", "o", "--z_handling", "volume"]
    assert writes_no_archive({"volume_plan": plan}) is True
    assert args_write_no_archive(build_parser().parse_known_args(volume)[0]) is True
    assert argv_writes_no_archive(["python", "process_microscopy.py", *volume]) is True
    assert argv_writes_no_archive(["python", "process_microscopy.py", *volume[:4], "--z_handling", "max"]) is False
    assert argv_writes_no_archive(["python", "process_microscopy.py", *volume[:4]]) is False
    assert argv_writes_no_archive(["python", "process_microscopy.py", "--no_such_flag"]) is False


# ── the host ────────────────────────────────────────────────────────────────

@pytest.fixture
def remote(tmp_path, host, monkeypatch):  # noqa: F811
    from services.remote_runner import RemoteRunner
    from services.remote_upload import DatasetCache

    fake = FakeRemote(tmp_path / "remote-host")

    def _launched(_argv):
        proc = MagicMock()
        proc.stdout = iter([])
        proc.wait.return_value = 0
        proc.returncode = 0
        proc.pid = 4242
        return proc

    fake.install(monkeypatch, host, on_launch=_launched)
    fake.uploads = []

    def _upload(self, zipped, **_k):
        fake.uploads.append(sorted(Path(w).stem for w in zipped.well_zips))
        return self.cache_key(zipped), 0, 0.01

    monkeypatch.setattr(DatasetCache, "ensure_uploaded", _upload)
    monkeypatch.setattr(RemoteRunner, "sync_required_files", lambda self, **k: None)
    return fake


def _opts(handling: str, **extra):
    return {"filename_schema": SCHEMA, "filename_sep": "_", "fluor_tokens": ["GFP"], "nuclear_token": "DAPI",
            "csv_prefix": "measurements", "z_handling": handling, **extra}


def _seed_well(seeded: Path, well: str, digest: str, *, archive: bool, sealed: bool = True) -> None:
    """What a finished well leaves on the host: its CSV, its settings marker and seal, and an archive only when the run
    writes one."""
    if archive:
        with zipfile.ZipFile(seeded / f"{well}_out.zip", "w") as zf:
            zf.writestr(f"e_DAPI_{well}_1_T01_overlay.png", b"\0" * 64)
    rows = "".join(f"{well},{fov},T01,1\n" for fov in (1, 2))
    (seeded / f"measurements_{well}.csv").write_text(f"well,fov,timepoint,nucleus_id\n{rows}")
    marker = seeded / ".aw_settings" / f"{well}.json"
    marker.parent.mkdir(exist_ok=True)
    marker.write_text(json.dumps({"well": well, "digest": digest}))
    if sealed:
        seal = seeded / ".aw_complete" / f"{well}.json"
        seal.parent.mkdir(exist_ok=True)
        seal.write_text(json.dumps({"well": well}))


def _finished_on_the_server(plate, host, remote, stop_fetchers, handling: str, *, archive: bool, batch_size: int = 0):
    """Run one: spawned, finished every well on the host, suspended before a single well was downloaded. Returns the
    remote output directory it wrote to."""
    from pipeline.cli_args import settings_key_from_argv
    from services.pipeline_service import build_pipeline_args
    from services.remote_runner import OutputFilter, stage_local_zips
    from util.settings_digest import primary_settings_key

    inp, out = plate
    opts = _opts(handling)
    r = _pipeline_runner(host, stop_fetchers)
    args = build_pipeline_args(Path("process_microscopy.py"), inp, out, opts)
    r._open_journal(inp, out, args, opts)
    zipped = stage_local_zips(inp, filename_schema=SCHEMA, filename_sep="_", prior_output_dir=out)
    proc = r._remote_runner.spawn(zipped, out, args, output_filter=OutputFilter.FULL, batch_size=batch_size)
    if batch_size:
        proc.wait(timeout=30)
    remote_out = r._remote_runner._run.remote_output_dir
    seeded = remote.path(remote_out)
    digest = primary_settings_key(settings_key_from_argv(args[2:]))
    seeded.mkdir(parents=True, exist_ok=True)
    (seeded / "pipeline_info.json").write_text("{}")
    for well in WELLS:
        _seed_well(seeded, well, digest, archive=archive)
    r._suspend_requested.set()
    r._close_journal()
    assert not list(out.glob("*_out.zip")) + list(out.glob("measurements_*")), "the fixture leaves nothing downloaded"
    return remote_out


def _resume(plate, host, stop_fetchers, handling: str, **opts_extra):
    inp, out = plate
    from services.pipeline_service import build_pipeline_args

    opts = _opts(handling, incremental=True, **opts_extra)
    r = _pipeline_runner(host, stop_fetchers)
    args = build_pipeline_args(Path("process_microscopy.py"), inp, out, opts)
    r._open_journal(inp, out, args, opts)
    r._run_pipeline_remote(inp, out, args, opts)
    events = []
    while not r.log_q.empty():
        events.append(r.log_q.get_nowait())
    return r, events


def _text(events):
    return "".join(str(e[1]) for e in events if e[0] in ("line", "done", "error"))


def _csv_rows(out: Path, well: str, log=None) -> list[tuple[str, str]]:
    assert (out / f"measurements_{well}.csv.gz").is_file(), f"{well}'s CSV was not fetched: {log}"
    body = gzip.decompress((out / f"measurements_{well}.csv.gz").read_bytes()).decode().splitlines()[1:]
    return [(r.split(",")[1], r.split(",")[2]) for r in body]


# ── reuse, recover and batch resume: the listing ────────────────────────────

def test_a_resume_downloads_the_volume_wells_the_host_finished_and_runs_nothing(plate, host, remote, stop_fetchers):
    """The listing (``list_remote_outputs``), through Resume's real sequence: run one finishes on the host and is
    suspended before its download; run two finds the wells there and downloads them, with no archive among them."""
    _finished_on_the_server(plate, host, remote, stop_fetchers, "volume", archive=False)
    launches, uploads_before = len(remote.launched), list(remote.uploads)

    _r, events = _resume(plate, host, stop_fetchers, "volume")
    text = _text(events)

    assert remote.uploads == uploads_before, f"the volume wells the host finished were uploaded again: {text}"
    assert len(remote.launched) == launches, "the pipeline was launched again"
    out = plate[1]
    for well in WELLS:
        assert _csv_rows(out, well) == [("1", "T01"), ("2", "T01")], text
        assert not (out / f"{well}_out.zip").exists(), "a volume well has no archive to fetch"
        assert (out / ".aw_settings" / f"{well}.json").is_file(), text
    assert "error" not in [e[0] for e in events], text
    assert ("done", "Nothing to upload: every well is already complete locally.\n") in events, text


def test_a_2d_well_with_no_archive_is_still_run_again(plate, host, remote, stop_fetchers):
    """The same host state under a 2-D run: the CSV and seal are there and the archive is not, so the well is not
    finished and goes up again. The change accepts no archive for a volume run and for no other."""
    remote_out = _finished_on_the_server(plate, host, remote, stop_fetchers, "max", archive=True)
    (remote.path(remote_out) / "B02_out.zip").unlink()
    uploads_before = list(remote.uploads)

    _r, events = _resume(plate, host, stop_fetchers, "max")

    assert remote.uploads[len(uploads_before):] == [["B02"]], _text(events)


@pytest.mark.parametrize("no_archive", [True, False], ids=["volume", "2-D"])
def test_the_listing_of_what_a_remote_directory_holds(tmp_path, no_archive):
    """``list_remote_outputs`` on a directory with sealed CSV-only wells: finished for a volume run, not for a 2-D one."""
    from services.remote_finished_wells import list_remote_outputs

    out = tmp_path / "runs" / "run-x" / "out"
    (out / ".aw_complete").mkdir(parents=True)
    for well in ("A01", "B02"):
        (out / f"measurements_{well}.csv.gz").write_bytes(gzip.compress(b"well\n" + well.encode()))
        (out / ".aw_complete" / f"{well}.json").write_text("{}")
    (out / "measurements_C03.csv").write_text("")                      # an empty CSV is not output
    (out / "._measurements_D04.csv").write_text("appledouble")        # a sidecar's name parses to no well
    (out / ".aw_complete" / "C03.json").write_text("{}")
    (out / "measurements_E05.csv").write_text("well\nE05\n")         # rows but no seal: the host stopped part way
    (out / "other_F06.csv").write_text("well\nF06\n")                 # another run's prefix is not this run's output

    def _ssh_script(script, *, check):
        done = subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, timeout=20)
        return subprocess.CompletedProcess(["bash"], done.returncode, done.stdout, done.stderr)

    listing = list_remote_outputs(types.SimpleNamespace(_ssh_script=_ssh_script), str(out), no_archive=no_archive)
    assert listing is not None
    if no_archive:
        assert listing.with_output == {"A01", "B02", "E05"}, sorted(listing.with_output)
        assert listing.finished == {"A01", "B02"}, "a CSV without its seal is not a finished well"
        assert listing.part_way == {"E05"}, "an unsealed CSV is a well left part way, to be run again"
    else:
        assert not listing.with_output and not listing.finished, "a 2-D well needs its archive"
    assert listing.sealed == {"A01", "B02", "C03"}


@pytest.mark.parametrize("no_archive", [True, False], ids=["volume", "2-D"])
def test_verification_discovers_the_wells_the_host_skipped(tmp_path, no_archive):
    """``list_completed_wells``: verification's discovery of wells that announced nothing (a cache hit). Without it a
    volume run's skipped wells were never looked for, and verification passed over wells that had never been fetched."""
    from services.remote_listing import list_completed_wells

    out = tmp_path / "out"
    out.mkdir()
    (out / "measurements_A01.csv.gz").write_bytes(gzip.compress(b"x"))
    (out / "measurements_B02.csv").write_text("x")
    (out / "C03_out.zip").write_bytes(b"zip")
    (out / "measurements_D04.csv").write_text("")                 # an empty CSV is not output (the host's own skip)
    (out / "other_E05.csv").write_text("x")                       # nor is one under another run's prefix

    def _ssh_script(script, *, check):
        done = subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, timeout=20)
        return subprocess.CompletedProcess(["bash"], done.returncode, done.stdout, done.stderr)

    wells = list_completed_wells(_ssh_script, str(out), no_archive=no_archive)
    assert wells == ({"A01", "B02"} if no_archive else {"C03"})


@pytest.mark.parametrize("no_archive", [True, False], ids=["volume", "2-D"])
def test_a_batched_resume_adopts_the_finished_volume_wells(tmp_path, no_archive):
    """``find_leftovers`` (batch resume): a sealed CSV-only well in the output directory is finished for a volume run,
    and a measurements file elsewhere (an input folder) is never an input archive."""
    from services.remote_batch_resume import find_leftovers

    run_dir = tmp_path / "run"
    out = run_dir / "out"
    (out / ".aw_complete").mkdir(parents=True)
    (run_dir / "in").mkdir()
    (out / "measurements_A01.csv.gz").write_bytes(gzip.compress(b"x"))
    (out / ".aw_complete" / "A01.json").write_text("{}")
    (run_dir / "in" / "measurements_B02.csv").write_text("not an input archive")
    (out / "measurements_C03.csv").write_text("")               # an empty CSV is not output, sealed or not
    (out / ".aw_complete" / "C03.json").write_text("{}")
    (out / "other_D04.csv").write_text("x")                     # another run's prefix is not this run's output
    (out / ".aw_complete" / "D04.json").write_text("{}")

    def _ssh_script(script, *, check):
        done = subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, timeout=20)
        return subprocess.CompletedProcess(["bash"], done.returncode, done.stdout, done.stderr)

    found = find_leftovers(types.SimpleNamespace(_ssh_script=_ssh_script), own_run_dir=str(run_dir),
                           own_output_dir=str(out), earlier=[], log=lambda _m: None, no_archive=no_archive)
    assert set(found.finished) == ({"A01"} if no_archive else set()), (found.finished, found.part_way)
    assert not found.part_way and not found.inputs, found.inputs


# ── the in-stream fetch, its retry and the plate ────────────────────────────

@pytest.fixture
def spawn(stop_fetchers, host, remote, monkeypatch):  # noqa: F811
    """A real ``RemoteRunner.spawn`` on the fake host, for the argv given; the runner (its ``_run`` and ``_fetcher``)."""
    def _spawn(plate_dir: Path, *flags):
        from services.remote_runner import LocalInputMode, OutputFilter, RemoteRunner, ZippedInput
        from services.remote_upload import DatasetCache

        key = "cachekey" + "0" * 24
        monkeypatch.setattr(DatasetCache, "cache_key", lambda self, z: key)
        monkeypatch.setattr(DatasetCache, "ensure_uploaded", lambda self, z, **k: (key, 0, 0.01))
        monkeypatch.setattr(DatasetCache, "upload_subset", lambda self, *a, **k: (0, 0.01, 0))
        monkeypatch.setattr(RemoteRunner, "sync_required_files", lambda self, **k: None)
        monkeypatch.setattr(FetchedOutputVerifier, "_list_remote_completed_wells", lambda self: set())
        in_dir, out_dir = plate_dir / "in", plate_dir / "out"
        zipped = ZippedInput(zip_dir=in_dir, mode=LocalInputMode.ZIP, well_zips=tuple(in_dir / f"{w}.zip" for w in WELLS))
        argv = ["/usr/bin/python", "/local/process_microscopy.py", "--input_dir", str(in_dir),
                "--output_dir", str(out_dir), "--nuclear_token", "DAPI", *flags]
        runner = RemoteRunner(host)
        stop_fetchers(runner)
        runner.spawn(zipped, out_dir, pipeline_argv=argv, output_filter=OutputFilter.FULL, log_fn=lambda _m: None)
        return runner

    return _spawn


def _on_the_host(remote, runner, well: str, *, archive: bool) -> None:
    seeded = remote.path(runner._run.remote_output_dir)
    seeded.mkdir(parents=True, exist_ok=True)
    (seeded / "pipeline_info.json").write_text("{}")
    _seed_well(seeded, well, "digest", archive=archive)


def _fetch_one(runner, well: str, monkeypatch) -> list[str]:
    log: list[str] = []
    fetcher = runner._fetcher
    fetcher._log = log.append
    monkeypatch.setattr(Fetcher, "_pull_settings_marker", lambda self, w: None)
    fetcher._fetch_one(well)
    return log


def test_the_fetch_pulls_a_volume_well_s_csv_with_no_archive_to_pull(plate, remote, spawn, monkeypatch):
    plate_dir = plate[0].parent
    runner = spawn(plate_dir, "--z_handling", "volume")
    assert runner._run.no_archive is True, "the run knows from its argv, before any sidecar exists"
    _on_the_host(remote, runner, "A01", archive=False)
    log = _fetch_one(runner, "A01", monkeypatch)
    out = plate[1]

    assert _csv_rows(out, "A01", log) == [("1", "T01"), ("2", "T01")], log
    assert not (out / "A01_out.zip").exists()
    assert "A01" in runner._run.fetched_wells, log
    assert "A01" not in runner._run.fetch_shortfalls, runner._run.fetch_shortfalls
    assert not any("WARN" in ln for ln in log), log
    assert "[remote] ↓ A01: no image archive to fetch (Whole-volume images are not written yet.)\n" in log
    assert not any(" MB zip " in ln for ln in log), "no zip was pulled, so none is reported"
    assert not any(t for t in remote.transfers if any("_out.zip" in s for s in t[0])), remote.transfers


def test_the_fetch_of_a_2d_well_with_no_archive_is_not_counted_fetched(plate, remote, spawn, monkeypatch):
    plate_dir = plate[0].parent
    runner = spawn(plate_dir, "--z_handling", "max")
    assert runner._run.no_archive is False
    _on_the_host(remote, runner, "A01", archive=False)
    log = _fetch_one(runner, "A01", monkeypatch)

    assert "A01" not in runner._run.fetched_wells, log
    assert any("WARN could not pull A01_out.zip" in ln for ln in log), log
    assert not list(plate[1].glob("measurements_A01*")), "the well returned before its CSV, for the retry to repair"


def test_a_volume_well_already_complete_locally_is_not_fetched_again(plate, remote, spawn, monkeypatch):
    plate_dir = plate[0].parent
    runner = spawn(plate_dir, "--z_handling", "volume")
    _on_the_host(remote, runner, "A01", archive=False)
    (plate[1] / "measurements_A01.csv").write_text("well,fov\nA01,1\n")          # an earlier run's, untouched by this one
    log = _fetch_one(runner, "A01", monkeypatch)

    assert any("already complete locally" in ln and "not re-fetched" in ln for ln in log), log
    assert runner._run.skipped_wells.get("A01"), "a 2-D run would have called this well incomplete for want of its zip"


def test_the_end_of_run_retry_recovers_a_volume_well_without_an_archive(plate, remote, spawn):
    plate_dir = plate[0].parent
    runner = spawn(plate_dir, "--z_handling", "volume")
    _on_the_host(remote, runner, "A01", archive=False)
    verifier = FetchedOutputVerifier(runner.host, runner._run, runner._cache, threading.Event())
    log: list[str] = []

    tried = verifier._retry_missing_wells(["missing CSV for A01"], log=log.append)

    assert tried == {"A01"}
    out = plate[1]
    assert _csv_rows(out, "A01", log) == [("1", "T01"), ("2", "T01")], log
    assert "A01" in runner._run.fetched_wells, log
    assert not any("still not complete" in ln for ln in log), log
    assert not any(t for t in remote.transfers if any("_out.zip" in s for s in t[0])), remote.transfers
    assert "[remote] ↓ A01: no image archive to fetch (Whole-volume images are not written yet.) (end-of-run retry)\n" in log
    assert verifier._verify_local_manifest(log=lambda _m: None) == [], "verification accepts the well the retry brought"


def test_the_end_of_run_retry_of_a_2d_well_still_needs_the_archive(plate, remote, spawn):
    plate_dir = plate[0].parent
    runner = spawn(plate_dir, "--z_handling", "max")
    _on_the_host(remote, runner, "A01", archive=False)
    verifier = FetchedOutputVerifier(runner.host, runner._run, runner._cache, threading.Event())
    log: list[str] = []

    verifier._retry_missing_wells(["missing CSV for A01"], log=log.append)

    assert "A01" not in runner._run.fetched_wells, log
    assert any("A01 is still not complete (missing A01_out.zip locally)" in ln for ln in log), log


def test_the_plate_turns_a_volume_well_downloaded_on_the_fetch_s_own_lines(plate, remote, spawn, monkeypatch):
    """The fetch's lines, as the Fetcher wrote them, through the tracker the run plate is painted from."""
    from services.pipeline_runner import ProgressTracker

    runner = spawn(plate[0].parent, "--z_handling", "volume")
    _on_the_host(remote, runner, "A01", archive=False)
    log = _fetch_one(runner, "A01", monkeypatch)
    tracker = ProgressTracker()
    events = [e for line in log for e in tracker.parse(line)]
    assert events.count(("well_stage", ("A01", "download"))) == 1, (log, events)


def test_a_csv_line_alone_does_not_turn_a_well_downloaded():
    """A 2-D well's CSV line is half a download. The no-archive line stands in for the zip's, and for nothing else."""
    from services.pipeline_runner import ProgressTracker

    csv_line = "[remote] ↓ A01: 2 CSV file(s) in 1s\n"
    no_zip = "[remote] ↓ A01: no image archive to fetch (Whole-volume images are not written yet.)\n"
    tracker = ProgressTracker()
    assert ("well_stage", ("A01", "download")) not in tracker.parse(csv_line)
    assert ("well_stage", ("A01", "download")) in tracker.parse(no_zip), "the second half arrived"
    assert ("well_stage", ("B02", "download")) not in ProgressTracker().parse(no_zip), "the zip's half alone is not enough"


def test_the_verification_of_a_volume_well_does_not_wait_for_the_sidecar(plate, remote, spawn):
    """``well_shortfall`` reads the run's argv, not only the sidecar's ``z`` block, which the first retry may precede."""
    from services.remote_fetch_verify import well_shortfall

    plate_dir = plate[0].parent
    runner = spawn(plate_dir, "--z_handling", "volume")
    out = plate[1]
    (out / "measurements_A01.csv").write_text("well,fov\nA01,1\n")
    assert not (out / "pipeline_info.json").exists()
    assert well_shortfall(runner._run, "A01", replace=False) == []
    runner2 = spawn(plate_dir, "--z_handling", "max")
    assert well_shortfall(runner2._run, "A01", replace=False) == ["missing A01_out.zip locally"]


@pytest.mark.parametrize("handling, hit", [("volume", True), ("max", False)], ids=["volume", "2-D"])
def test_the_preflight_calls_a_plate_of_finished_volume_wells_a_cache_hit(plate, remote, spawn, handling, hit):
    """Reuse: ``remote_reuse.preflight_cache_hit`` decides the pipeline need not launch at all. Both wells are sealed
    with their CSV and no archive; only a volume run counts that as output."""
    from services.remote_reuse import preflight_cache_hit
    from services.remote_runner import LocalInputMode, ZippedInput

    runner = spawn(plate[0].parent, "--z_handling", handling)
    seeded = remote.path(runner._run.remote_output_dir)
    for well in WELLS:
        _on_the_host(remote, runner, well, archive=False)
    in_dir = plate[0]
    zipped = ZippedInput(zip_dir=in_dir, mode=LocalInputMode.ZIP, well_zips=tuple(in_dir / f"{w}.zip" for w in WELLS))
    argv = ["/usr/bin/python", "/local/process_microscopy.py", "--input_dir", str(in_dir), "--output_dir",
            str(plate[1]), "--nuclear_token", "DAPI", "--z_handling", handling]
    log: list[str] = []

    assert preflight_cache_hit(runner, zipped, argv, runner._run.remote_output_dir, log.append) is hit, (seeded, log)
    assert any(("have 2/2" in ln or "2/2 well(s) finished" in ln) for ln in log) is hit, log


# ── the rest of the listings: a prefix, an unsealed well, the readers that act on them ──────────────────────

def _bash_cache():
    def _ssh_script(script, *, check=False):
        done = subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, timeout=20)
        return subprocess.CompletedProcess(["bash"], done.returncode, done.stdout, done.stderr)

    return types.SimpleNamespace(_ssh_script=_ssh_script)


def test_a_well_is_named_by_the_prefix_the_run_wrote_it_under():
    """``well_of_csv`` with a prefix reads only ``<prefix>_<well>``; ``wells_with_csvs`` is the same question on a local
    folder, so the two answer alike."""
    from pipeline.run_report import well_of_csv

    assert well_of_csv("measurements_A01.csv", "measurements") == "A01"
    assert well_of_csv("measurements_A01.csv.gz", "measurements") == "A01"
    assert well_of_csv("other_A01.csv", "measurements") is None
    assert well_of_csv("my_run_A01.csv", "my_run") == "A01"
    assert well_of_csv("other_A01.csv") == "A01", "no prefix asked for: any prefix counts"
    assert well_of_csv("measurements_A01.txt", "measurements") is None


def test_wells_with_csvs_agrees_with_the_remote_reading(tmp_path):
    from pipeline.run_report import well_of_csv
    from services.remote_finished_wells import wells_with_csvs

    names = ["measurements_A01.csv", "measurements_B02.csv.gz", "other_C03.csv", "measurements_notawell.csv",
             "measurements_D04.csv.tmp", "._measurements_E05.csv"]
    for n in names:
        (tmp_path / n).write_text("x")
    expected = sorted({w for n in names if (w := well_of_csv(n, "measurements"))})
    assert expected == ["A01", "B02"]
    assert wells_with_csvs(tmp_path, "measurements") == expected
    assert wells_with_csvs(tmp_path, "other") == ["C03"]


def test_the_run_s_csv_prefix_is_what_a_listing_reads(tmp_path):
    from services.remote_finished_wells import argv_csv_prefix, list_remote_outputs

    assert argv_csv_prefix(["python", "pm.py", "--csv_prefix", "mine"]) == "mine"
    assert argv_csv_prefix(["python", "pm.py"]) == "measurements"
    out = tmp_path / "out"
    (out / ".aw_complete").mkdir(parents=True)
    (out / "mine_A01.csv").write_text("x")
    (out / "measurements_B02.csv").write_text("x")
    listing = list_remote_outputs(_bash_cache(), str(out), no_archive=True, csv_prefix="mine")
    assert listing.with_output == {"A01"}, sorted(listing.with_output)


def test_a_reattach_to_a_directory_of_volume_wells_that_wrote_no_zip(tmp_path, monkeypatch):
    """``reattach_output_dir``: the journal's address holds a sealed CSV and no archive. A volume run re-attaches to it
    (it holds output); the same directory under a 2-D run holds none, and the run keeps its fresh one."""
    from services import run_journal
    from services.remote_reuse import reattach_output_dir

    stored = tmp_path / "runs" / "run-stored" / "out"
    (stored / ".aw_complete").mkdir(parents=True)
    (stored / "measurements_A01.csv").write_text("well\nA01\n")
    (stored / ".aw_complete" / "A01.json").write_text("{}")
    fresh = str(tmp_path / "runs" / "run-fresh" / "out")
    monkeypatch.setattr(run_journal, "stored_remote_address", lambda *a, **k: {"remote_output_dir": str(stored)})
    runner = types.SimpleNamespace(_cache=_bash_cache())
    log: list[str] = []

    def chosen(*flags):
        return reattach_output_dir(runner, fresh, tmp_path, ["python", "pm.py", *flags], argv_digest="d",
                                   source_key="s", host_alias="h", log=log.append)

    assert chosen("--z_handling", "volume") == str(stored), log
    assert chosen("--z_handling", "max") == fresh, log


def test_an_earlier_attempt_is_kept_until_its_volume_wells_are_downloaded(tmp_path):
    """``remote_reuse._all_brought_home``: a volume well's output is its CSV, so an earlier attempt's directory holding
    one not downloaded here is kept, and removable once it is."""
    from services.remote_reuse import _all_brought_home

    remote_out, local = tmp_path / "remote-out", tmp_path / "local"
    remote_out.mkdir()
    local.mkdir()
    (remote_out / "measurements_A01.csv").write_text("well\nA01\n")
    run = types.SimpleNamespace(no_archive=True, csv_prefix="measurements", local_output_dir=local, tracked=False)
    runner = types.SimpleNamespace(_cache=_bash_cache(), _run=run)
    log: list[str] = []

    assert _all_brought_home(runner, str(remote_out), log=log.append) is False, "A01 was never downloaded"
    assert "1 well(s) not downloaded here (A01)" in "".join(log), log
    (local / "measurements_A01.csv.gz").write_bytes(gzip.compress(b"x"))
    assert _all_brought_home(runner, str(remote_out), log=log.append) is True


def test_a_resume_reads_a_volume_well_the_host_left_unsealed_as_part_way(plate, host, remote, stop_fetchers):
    """Resume's real sequence with a CSV that has rows and no seal (the host stopped mid-well): the listing reads it as left
    part way, not finished, so the resume neither adopts it as finished output nor counts it a cache hit. (What follows is the
    2-D path's, unchanged: verification then pulls whatever output the directory holds.)"""
    remote_out = _finished_on_the_server(plate, host, remote, stop_fetchers, "volume", archive=False)
    (remote.path(remote_out) / ".aw_complete" / "B02.json").unlink()

    _r, events = _resume(plate, host, stop_fetchers, "volume")
    text = _text(events)

    assert "also holds 1 well(s) left part way (B02) — not downloaded as finished; they are run again" in text, text
    assert "holds 1 finished well(s) never downloaded (A01)" in text, text


def test_the_dial_of_a_volume_well_counts_its_csv_bytes(plate, remote, spawn, monkeypatch):
    """With no zip, the CSVs' byte total is the whole of the well's download, so it is the dial's denominator; with a zip it
    is added to the zip's size."""
    runner = spawn(plate[0].parent, "--z_handling", "volume")
    _on_the_host(remote, runner, "A01", archive=False)
    seen: list[int | None] = []
    real = Fetcher._transfer_heartbeat

    def spy(self, label, dest_path, *a, total_bytes=None, **k):
        seen.append(total_bytes)
        return real(self, label, dest_path, *a, total_bytes=total_bytes, **k)

    monkeypatch.setattr(Fetcher, "_transfer_heartbeat", spy)
    _fetch_one(runner, "A01", monkeypatch)
    size = (plate[1] / "measurements_A01.csv.gz").stat().st_size       # what was pulled: the host gzips it first

    assert seen and seen[-1] == size, (seen, size)

