"""A remote whole-volume run's outputs travel exactly as a 2-D well's do (Z-stack V12).

A whole-volume run (``--z_handling volume``) writes ``<well>_out.zip`` like any other run (V4): the masks as stacked
``_labels`` TIFFs, the background-corrected ``_tophat`` channels as stacks, the overlay as one PNG, each stack carrying the
acquisition plane indices of the planes it holds. So the remote layer needs no volume special case, and these tests hold that
it has none: the volume well's archive and CSV flow through the in-stream fetch, the end-of-run retry, verification, the
three listings (``list_remote_outputs``, ``list_completed_wells``, ``find_leftovers``), the reuse pre-flight and Resume, and
the fetched archive's stacks read back with their plane tags intact (``pipeline.zstack.read_plane_indices``).

A plate measured by an earlier build of this work wrote no archive for a volume well (a sealed CSV alone). Such a well is not
finished by the rule every well follows — it has no ``_out.zip`` — so a resume or re-run measures it again and it gains its
masks; ``test_a_volume_well_an_earlier_build_left_without_an_archive_is_measured_again`` holds that.

Every test drives the app's own call order against a host that runs its commands for real (``tests/_fake_remote.FakeRemote``;
no ssh or rsync starts). Nothing here keys on the run's ``--z_handling``: the 2-D well beside each volume well is the control
that the same code answers both alike.
"""

from __future__ import annotations

import gzip
import io
import json
import subprocess
import threading
import types
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

from services.remote_fetch import FetchedOutputVerifier, Fetcher
from tests._fake_remote import FakeRemote
from tests._remote_run_fixtures import WELLS, _pipeline_runner, host, plate  # noqa: F401

SCHEMA = "experiment:channel:well:fov:timepoint"

#: The acquisition planes (0-based) the volume fixture's stacks hold: an uneven cut, so a reader that renumbers them 0..n-1
#: reads something else.
KEPT_PLANES = [1, 3, 6]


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


def _stack_bytes(depth: int, *, dtype, planes) -> bytes:
    """A ZYX stack as ``pipeline.zstack.write_stack`` writes it, tagged with the acquisition ``planes`` it holds."""
    from pipeline.zstack import write_stack

    buf = io.BytesIO()
    stack = (np.arange(depth * 8 * 8) % 251).astype(dtype).reshape(depth, 8, 8)
    write_stack(buf, stack, z_step_um=0.5, plane_indices=list(planes))
    return buf.getvalue()


def _volume_members(well: str) -> dict[str, bytes]:
    """What a whole-volume well's archive holds: the stacked masks and corrected channels, and the one overlay PNG."""
    n = len(KEPT_PLANES)
    return {
        f"e_DAPI_{well}_1_T01_labels.tif": _stack_bytes(n, dtype="uint16", planes=KEPT_PLANES),
        f"e_GFP_{well}_1_T01_tophat.tif": _stack_bytes(n, dtype="uint16", planes=KEPT_PLANES),
        f"e_DAPI_{well}_1_T01_overlay.png": b"\x89PNG" + b"\0" * 60,
    }


def _write_out_zip(path: Path, well: str, *, volume: bool) -> None:
    members = _volume_members(well) if volume else {f"e_DAPI_{well}_1_T01_overlay.png": b"\0" * 64}
    with zipfile.ZipFile(path, "w") as zf:
        for name, body in members.items():
            zf.writestr(name, body)


def _planes_in(zip_path: Path, tmp: Path, suffix: str) -> list[int] | None:
    """The plane tags of the one member of ``zip_path`` ending ``suffix``, read from a copy extracted to ``tmp``."""
    from pipeline.zstack import read_plane_indices

    with zipfile.ZipFile(zip_path) as zf:
        (name,) = [n for n in zf.namelist() if n.endswith(suffix)]
        extracted = tmp / Path(name).name
        extracted.write_bytes(zf.read(name))
    return read_plane_indices(extracted)


def _seed_well(seeded: Path, well: str, digest: str, *, volume: bool = True) -> None:
    """What a finished well leaves on the host: its archive (stacks for a volume well), CSV, settings marker and seal."""
    _write_out_zip(seeded / f"{well}_out.zip", well, volume=volume)
    rows = "".join(f"{well},{fov},T01,1\n" for fov in (1, 2))
    (seeded / f"measurements_{well}.csv").write_text(f"well,fov,timepoint,nucleus_id\n{rows}")
    marker = seeded / ".aw_settings" / f"{well}.json"
    marker.parent.mkdir(exist_ok=True)
    marker.write_text(json.dumps({"well": well, "digest": digest}))
    seal = seeded / ".aw_complete" / f"{well}.json"
    seal.parent.mkdir(exist_ok=True)
    seal.write_text(json.dumps({"well": well}))


def _finished_on_the_server(plate, host, remote, stop_fetchers, handling: str):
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
    r._run.remote_runner.spawn(zipped, out, args, output_filter=OutputFilter.FULL, batch_size=0)
    remote_out = r._run.remote_runner._run.remote_output_dir
    seeded = remote.path(remote_out)
    digest = primary_settings_key(settings_key_from_argv(args[2:]))
    seeded.mkdir(parents=True, exist_ok=True)
    (seeded / "pipeline_info.json").write_text("{}")
    for well in WELLS:
        _seed_well(seeded, well, digest, volume=handling == "volume")
    r._run.suspend_requested.set()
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


# ── Resume, through the app's real call order ───────────────────────────────

@pytest.mark.parametrize("handling", ["volume", "max"])
def test_a_resume_downloads_the_wells_the_host_finished_and_runs_nothing(plate, host, remote, stop_fetchers, tmp_path, handling):
    """Run one finishes on the host and is suspended before its download; run two finds the wells there (the listing,
    the pre-flight), uploads and launches nothing, and downloads each well's archive and CSV. A volume well's stacks arrive
    byte for byte with their plane tags; the 2-D well beside it is the control that the path is the same."""
    remote_out = _finished_on_the_server(plate, host, remote, stop_fetchers, handling)
    launches, uploads_before = len(remote.launched), list(remote.uploads)

    _r, events = _resume(plate, host, stop_fetchers, handling)
    text = _text(events)

    assert remote.uploads == uploads_before, f"wells the host finished were uploaded again: {text}"
    assert len(remote.launched) == launches, "the pipeline was launched again"
    out = plate[1]
    for well in WELLS:
        assert _csv_rows(out, well) == [("1", "T01"), ("2", "T01")], text
        assert (out / f"{well}_out.zip").read_bytes() == (remote.path(remote_out) / f"{well}_out.zip").read_bytes(), text
        assert (out / ".aw_settings" / f"{well}.json").is_file(), text
        if handling == "volume":
            for suffix in ("_labels.tif", "_tophat.tif"):
                assert _planes_in(out / f"{well}_out.zip", tmp_path, suffix) == KEPT_PLANES, (well, suffix)
    assert "error" not in [e[0] for e in events], text
    assert ("done", "Nothing to upload: every well is already complete locally.\n") in events, text


def test_a_volume_well_an_earlier_build_left_without_an_archive_is_measured_again(plate, host, remote, stop_fetchers):
    """A plate an earlier build measured whole-volume wrote a sealed CSV and no ``_out.zip``. By the rule every well
    follows, that well is not finished, so a resume sends it up and runs it again and it gains its masks. The sealed CSV
    of B02 alone is that state; A01 finished with its archive and is not sent."""
    remote_out = _finished_on_the_server(plate, host, remote, stop_fetchers, "volume")
    (remote.path(remote_out) / "B02_out.zip").unlink()
    uploads_before, launches_before = list(remote.uploads), len(remote.launched)

    _r, events = _resume(plate, host, stop_fetchers, "volume")

    assert remote.uploads[len(uploads_before):] == [["B02"]], _text(events)
    # The relaunch is a whole-well run into a directory of its own: an incremental one, or one into the old directory,
    # would let the host find B02's sealed CSV there and skip it again.
    (relaunch,) = remote.launched[launches_before:]
    command = relaunch[-1].replace('"$HOME"', "~")
    assert "--incremental" not in command.split(), command
    assert "--output_dir" in command.split(), command
    new_out = command.split()[command.split().index("--output_dir") + 1]
    # Holds by construction (the resume uploads only B02, so its address differs and re-attach never fires); it is
    # not a guard of the finished-here rule, which the launch of B02 above is.
    assert new_out != remote_out and new_out.endswith("/out"), (new_out, remote_out)


def test_a_resume_reads_a_well_the_host_left_unsealed_as_part_way(plate, host, remote, stop_fetchers):
    """A well with an archive and a CSV but no seal (the host stopped mid-well) is left part way, not finished."""
    remote_out = _finished_on_the_server(plate, host, remote, stop_fetchers, "volume")
    (remote.path(remote_out) / ".aw_complete" / "B02.json").unlink()

    _r, events = _resume(plate, host, stop_fetchers, "volume")
    text = _text(events)

    assert "also holds 1 well(s) left part way (B02) — not downloaded as finished; they are run again" in text, text
    assert "holds 1 finished well(s) never downloaded (A01)" in text, text
    assert "(B02)" not in text.split("holds 1 finished well(s) never downloaded")[1].split("\n")[0], text


# ── the listings, on a directory that holds a volume well's archive ─────────

def _ssh_script(script, *, check=False):
    done = subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, timeout=20)
    return subprocess.CompletedProcess(["bash"], done.returncode, done.stdout, done.stderr)


def _bash_cache():
    return types.SimpleNamespace(_ssh_script=_ssh_script)


def _host_dir(root: Path) -> Path:
    out = root / "runs" / "run-x" / "out"
    (out / ".aw_complete").mkdir(parents=True)
    for well in ("A01", "B02"):
        _write_out_zip(out / f"{well}_out.zip", well, volume=True)
        (out / ".aw_complete" / f"{well}.json").write_text("{}")
    return out


def test_the_listing_of_what_a_remote_directory_holds(tmp_path):
    """``list_remote_outputs``: a volume well's archive and seal make it finished, as a 2-D well's do; a seal with no
    archive (an earlier build's volume well) is sealed but not finished."""
    from services.remote_finished_wells import list_remote_outputs

    out = _host_dir(tmp_path)
    (out / "B02_out.zip").unlink()
    (out / "measurements_B02.csv").write_text("well\nB02\n")

    listing = list_remote_outputs(_bash_cache(), str(out))

    assert listing is not None
    assert listing.finished == {"A01"}, sorted(listing.finished)
    assert listing.sealed == {"A01", "B02"}


def test_verification_discovers_the_wells_the_host_skipped(tmp_path):
    """``list_completed_wells``: the wells with an archive, volume or not."""
    from services.remote_listing import list_completed_wells

    out = _host_dir(tmp_path)
    (out / "measurements_C03.csv").write_text("x")           # a CSV with no archive is not a completed well

    assert list_completed_wells(_ssh_script, str(out)) == {"A01", "B02"}


def test_a_batched_resume_adopts_the_finished_volume_wells(tmp_path):
    """``find_leftovers`` (batch resume): a sealed volume well with its archive is finished output; one with no archive is not."""
    from services.remote_batch_resume import find_leftovers

    run_dir = tmp_path / "runs" / "run-x"
    out = _host_dir(tmp_path)
    (out / "B02_out.zip").unlink()
    (run_dir / "in").mkdir()

    found = find_leftovers(_bash_cache(), own_run_dir=str(run_dir), own_output_dir=str(out), earlier=[],
                           log=lambda _m: None)

    assert set(found.finished) == {"A01"}, (found.finished, found.part_way)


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


def _fetch_one(runner, well: str, monkeypatch) -> list[str]:
    log: list[str] = []
    fetcher = runner._fetcher
    fetcher._log = log.append
    monkeypatch.setattr(Fetcher, "_pull_settings_marker", lambda self, w: None)
    fetcher._fetch_one(well)
    return log


@pytest.fixture(params=["volume", "max"])
def handling(request):
    return request.param


def _on_the_host(remote, runner, well: str, handling: str) -> Path:
    seeded = remote.path(runner._run.remote_output_dir)
    seeded.mkdir(parents=True, exist_ok=True)
    (seeded / "pipeline_info.json").write_text("{}")
    _seed_well(seeded, well, "digest", volume=handling == "volume")
    return seeded


def test_the_fetch_pulls_a_well_s_archive_and_csv(plate, remote, spawn, monkeypatch, tmp_path, handling):
    runner = spawn(plate[0].parent, "--z_handling", handling)
    seeded = _on_the_host(remote, runner, "A01", handling)
    log = _fetch_one(runner, "A01", monkeypatch)
    out = plate[1]

    assert _csv_rows(out, "A01", log) == [("1", "T01"), ("2", "T01")], log
    assert (out / "A01_out.zip").read_bytes() == (seeded / "A01_out.zip").read_bytes(), log
    assert "A01" in runner._run.fetched_wells, log
    assert "A01" not in runner._run.fetch_shortfalls, runner._run.fetch_shortfalls
    assert not any("WARN" in ln for ln in log), log
    if handling == "volume":
        for suffix in ("_labels.tif", "_tophat.tif"):
            assert _planes_in(out / "A01_out.zip", tmp_path, suffix) == KEPT_PLANES


def test_a_well_with_no_archive_on_the_host_is_not_counted_fetched(plate, remote, spawn, monkeypatch, handling):
    """The host has the CSV and no ``_out.zip`` (an earlier build's volume well, or a 2-D well whose archive failed): the
    fetch warns, counts nothing fetched and leaves the CSV for the retry, the same for both."""
    runner = spawn(plate[0].parent, "--z_handling", handling)
    seeded = _on_the_host(remote, runner, "A01", handling)
    (seeded / "A01_out.zip").unlink()
    log = _fetch_one(runner, "A01", monkeypatch)

    assert "A01" not in runner._run.fetched_wells, log
    assert any("WARN could not pull A01_out.zip" in ln for ln in log), log
    assert not list(plate[1].glob("measurements_A01*")), "the well returned before its CSV, for the retry to repair"


def test_a_well_already_complete_locally_is_not_fetched_again(plate, remote, spawn, monkeypatch, handling):
    runner = spawn(plate[0].parent, "--z_handling", handling)
    _on_the_host(remote, runner, "A01", handling)
    (plate[1] / "measurements_A01.csv").write_text("well,fov\nA01,1\n")        # an earlier run's, untouched by this one
    _write_out_zip(plate[1] / "A01_out.zip", "A01", volume=handling == "volume")
    log = _fetch_one(runner, "A01", monkeypatch)

    assert any("already complete locally" in ln and "not re-fetched" in ln for ln in log), log
    assert runner._run.skipped_wells.get("A01")


def test_the_end_of_run_retry_recovers_a_well_with_its_archive(plate, remote, spawn, tmp_path, handling):
    runner = spawn(plate[0].parent, "--z_handling", handling)
    _on_the_host(remote, runner, "A01", handling)
    verifier = FetchedOutputVerifier(runner.host, runner._run, runner._cache, threading.Event())
    log: list[str] = []

    tried = verifier._retry_missing_wells(["missing CSV for A01"], log=log.append)

    assert tried == {"A01"}
    out = plate[1]
    assert _csv_rows(out, "A01", log) == [("1", "T01"), ("2", "T01")], log
    assert (out / "A01_out.zip").is_file(), log
    assert "A01" in runner._run.fetched_wells, log
    assert not any("still not complete" in ln for ln in log), log
    if handling == "volume":
        assert _planes_in(out / "A01_out.zip", tmp_path, "_labels.tif") == KEPT_PLANES
    assert verifier._verify_local_manifest(log=lambda _m: None) == [], "verification accepts the well the retry brought"


def test_the_plate_turns_a_well_downloaded_on_the_fetch_s_own_lines(plate, remote, spawn, monkeypatch, handling):
    """The fetch's lines, as the Fetcher wrote them, through the tracker the run plate is painted from."""
    from services.pipeline_runner import ProgressTracker

    runner = spawn(plate[0].parent, "--z_handling", handling)
    _on_the_host(remote, runner, "A01", handling)
    log = _fetch_one(runner, "A01", monkeypatch)
    tracker = ProgressTracker()
    events = [e for line in log for e in tracker.parse(line)]
    assert events.count(("well_stage", ("A01", "download"))) == 1, (log, events)


@pytest.mark.parametrize("sealed", [True, False], ids=["sealed", "unsealed"])
def test_the_preflight_calls_a_plate_of_finished_wells_a_cache_hit(plate, remote, spawn, handling, sealed):
    """Reuse: ``remote_reuse.preflight_cache_hit`` decides the pipeline need not launch. Both wells are on the host with their
    archive and CSV; sealed, volume and 2-D alike are a hit, and without the seal neither is."""
    from services.remote_reuse import preflight_cache_hit
    from services.remote_runner import LocalInputMode, ZippedInput

    runner = spawn(plate[0].parent, "--z_handling", handling)
    seeded = remote.path(runner._run.remote_output_dir)
    for well in WELLS:
        _on_the_host(remote, runner, well, handling)
        if not sealed:
            (seeded / ".aw_complete" / f"{well}.json").unlink()
    in_dir = plate[0]
    zipped = ZippedInput(zip_dir=in_dir, mode=LocalInputMode.ZIP, well_zips=tuple(in_dir / f"{w}.zip" for w in WELLS))
    argv = ["/usr/bin/python", "/local/process_microscopy.py", "--input_dir", str(in_dir), "--output_dir",
            str(plate[1]), "--nuclear_token", "DAPI", "--z_handling", handling]
    log: list[str] = []

    assert preflight_cache_hit(runner, zipped, argv, runner._run.remote_output_dir, log.append) is sealed, (seeded, log)


def test_a_reattach_to_a_directory_of_volume_wells_holding_archives(tmp_path, monkeypatch):
    """``reattach_output_dir``: the journal's address holds finished wells with archives; a volume run re-attaches to it
    as a 2-D run would."""
    from services import run_journal
    from services.remote_reuse import reattach_output_dir

    stored = _host_dir(tmp_path)
    fresh = str(tmp_path / "runs" / "run-fresh" / "out")
    monkeypatch.setattr(run_journal, "stored_remote_address", lambda *a, **k: {"remote_output_dir": str(stored)})
    runner = types.SimpleNamespace(_cache=_bash_cache())
    log: list[str] = []

    for flags in (("--z_handling", "volume"), ("--z_handling", "max")):
        got = reattach_output_dir(runner, fresh, tmp_path, ["python", "pm.py", *flags], argv_digest="d",
                                  source_key="s", host_alias="h", log=log.append)
        assert got == str(stored), (flags, log)
