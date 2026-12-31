"""A remote Resume never downloads a well the host left unsealed, and a CSV is the run's only under its own prefix (tracker P20).

The host holds a well part way — its archive and some rows, but no completion seal (``.aw_complete/<well>.json``). Resume
said so in its log ("also holds 1 well(s) left part way … they are run again") and then verified it as finished: the
verifier's own listing (``remote_listing.list_completed_wells``) answers "has an archive", the end-of-run retry pulled
the partial CSV, staging's local up-to-date check credited it, and the run ended "Nothing to upload" with the partial
well in the output. These tests drive the app's own sequence — a run finishes on the host and is suspended before its
download, a second run resumes it — against a host that runs its commands for real (``tests/_fake_remote.FakeRemote``;
no ssh or rsync starts).

The second half is the CSV's definition. ``remote_reuse._all_brought_home`` and the Fetcher's CSV pull matched
``*_<well>.csv*`` under any prefix while every listing reads ``<csv_prefix>_<well>``; one definition now
(``remote_finished_wells.well_of_csv``).
"""

from __future__ import annotations

import gzip
import json
import types
import zipfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests._fake_remote import FakeRemote
from tests._remote_run_fixtures import WELLS, _pipeline_runner, host, plate  # noqa: F401

SCHEMA = "experiment:channel:well:fov:timepoint"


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


def _opts(**extra):
    """The run's options; a value of ``None`` leaves that option out (a 2-D run carries no ``z_handling``)."""
    opts = {"filename_schema": SCHEMA, "filename_sep": "_", "fluor_tokens": ["GFP"], "nuclear_token": "DAPI",
            "csv_prefix": "measurements", "z_handling": "max", **extra}
    return {k: v for k, v in opts.items() if v is not None}


def _seed_well(seeded: Path, well: str, digest: str, *, sealed: bool, prefix: str = "measurements") -> None:
    with zipfile.ZipFile(seeded / f"{well}_out.zip", "w") as zf:
        zf.writestr(f"e_DAPI_{well}_1_T01_overlay.png", b"\0" * 64)
    # An unsealed well holds only the rows it got to: one field of two.
    rows = "".join(f"{well},{fov},T01,1\n" for fov in ((1, 2) if sealed else (1,)))
    (seeded / f"{prefix}_{well}.csv").write_text(f"well,fov,timepoint,nucleus_id\n{rows}")
    marker = seeded / ".aw_settings" / f"{well}.json"
    marker.parent.mkdir(exist_ok=True)
    marker.write_text(json.dumps({"well": well, "digest": digest}))
    if sealed:
        seal = seeded / ".aw_complete" / f"{well}.json"
        seal.parent.mkdir(exist_ok=True)
        seal.write_text(json.dumps({"well": well}))


def _finished_on_the_server(plate, host, remote, stop_fetchers, *, unsealed=(), **options):
    """Run one: spawned, ran every well on the host (those in *unsealed* stopped part way), suspended before any download."""
    from pipeline.cli_args import settings_key_from_argv
    from services.pipeline_service import build_pipeline_args
    from services.remote_runner import OutputFilter, stage_local_zips
    from util.settings_digest import primary_settings_key

    inp, out = plate
    opts = _opts(**options)
    r = _pipeline_runner(host, stop_fetchers)
    args = build_pipeline_args(Path("process_microscopy.py"), inp, out, opts)
    r._open_journal(inp, out, args, opts)
    zipped = stage_local_zips(inp, filename_schema=SCHEMA, filename_sep="_", prior_output_dir=out)
    r._run.remote_runner.spawn(zipped, out, args, output_filter=OutputFilter.FULL, batch_size=0)
    remote_out = r._run.remote_runner._run.remote_output_dir
    remote.spawned_run = r._run.remote_runner._run
    seeded = remote.path(remote_out)
    digest = primary_settings_key(settings_key_from_argv(args[2:]))
    seeded.mkdir(parents=True, exist_ok=True)
    (seeded / "pipeline_info.json").write_text("{}")
    for well in WELLS:
        _seed_well(seeded, well, digest, sealed=well not in unsealed, prefix=opts["csv_prefix"])
    r._run.suspend_requested.set()
    r._close_journal()
    assert not list(out.glob("*_out.zip")) + list(out.glob(f"{opts['csv_prefix']}_*")), "the fixture leaves nothing downloaded"
    return remote_out


def _resume(plate, host, stop_fetchers, **options):
    from services.pipeline_service import build_pipeline_args

    inp, out = plate
    opts = _opts(incremental=True, **options)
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


@pytest.mark.parametrize("z_handling", [None, "max", "volume"], ids=["2-D", "max", "volume"])
def test_resume_uploads_and_launches_the_well_the_host_left_unsealed(plate, host, remote, stop_fetchers, z_handling):
    """B02 has rows and an archive on the host and no seal. Resume downloads A01, never B02's partial CSV, and sends B02 up
    to be run again — the whole sequence, not a listing — for a 2-D run, a Z-max run and a Z-volume run."""
    _finished_on_the_server(plate, host, remote, stop_fetchers, unsealed={"B02"}, z_handling=z_handling)
    launches, uploads_before = len(remote.launched), len(remote.uploads)

    _r, events = _resume(plate, host, stop_fetchers, z_handling=z_handling)
    text = _text(events)
    out = plate[1]

    assert "left part way (B02)" in text, text
    assert not list(out.glob("*B02*")), f"the part-way well's files were downloaded as finished: {sorted(p.name for p in out.glob('*B02*'))}\n{text}"
    assert "Nothing to upload" not in text, text
    assert "↓ B02" not in text, text
    assert remote.uploads[uploads_before:] == [["B02"]], f"B02 alone should be uploaded: {remote.uploads}\n{text}"
    assert len(remote.launched) == launches + 1, "the pipeline was not launched again for B02"
    body = gzip.decompress((out / "measurements_A01.csv.gz").read_bytes()).decode().splitlines()[1:]
    assert [r.split(",")[1] for r in body] == ["1", "2"], "the sealed well was not downloaded"


def test_resume_of_a_custom_prefix_brings_home_its_sealed_well_and_runs_the_unsealed_one(plate, host, remote, stop_fetchers):
    """The prefix a run was given is the one its CSVs are listed, fetched and judged complete under: ``cells_A01.csv.gz``
    comes home, B02 (no seal) is uploaded alone and run again, and the log's reconciliation names it as part way."""
    _finished_on_the_server(plate, host, remote, stop_fetchers, unsealed={"B02"}, csv_prefix="cells")
    launches, uploads_before = len(remote.launched), len(remote.uploads)

    _r, events = _resume(plate, host, stop_fetchers, csv_prefix="cells")
    text = _text(events)
    out = plate[1]

    assert sorted(p.name for p in out.glob("*.csv*")) == ["cells_A01.csv.gz"], f"{sorted(p.name for p in out.iterdir())}\n{text}"
    body = gzip.decompress((out / "cells_A01.csv.gz").read_bytes()).decode().splitlines()[1:]
    assert [r.split(",")[1] for r in body] == ["1", "2"], "the sealed well was not downloaded"
    assert remote.uploads[uploads_before:] == [["B02"]], f"B02 alone should be uploaded: {remote.uploads}\n{text}"
    assert len(remote.launched) == launches + 1, "the pipeline was not launched again for B02"
    assert "Nothing to upload" not in text, text
    assert "1 fetched (of 1 finished on the remote; part way and left there: B02)" in text, text


def test_resume_still_runs_nothing_when_every_well_is_sealed(plate, host, remote, stop_fetchers):
    _finished_on_the_server(plate, host, remote, stop_fetchers)
    launches, uploads_before = len(remote.launched), list(remote.uploads)

    _r, events = _resume(plate, host, stop_fetchers)
    text = _text(events)

    assert remote.uploads == uploads_before and len(remote.launched) == launches, text
    assert ("done", "Nothing to upload: every well is already complete locally.\n") in events, text
    assert sorted(p.name for p in plate[1].glob("measurements_*")) == ["measurements_A01.csv.gz", "measurements_B02.csv.gz"]


def test_the_verifier_credits_only_the_finished_wells_it_was_given(tmp_path):
    """The verifier's listing is "has an archive"; held to the sealed wells it names only those."""
    from services.remote_fetch import FetchedOutputVerifier

    out = tmp_path / "out"
    out.mkdir()
    for well in ("A01", "B02"):
        (out / f"{well}_out.zip").write_bytes(b"zip")

    def _ssh_script(script, *, check):
        import subprocess
        done = subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, timeout=20)
        return types.SimpleNamespace(returncode=done.returncode, stdout=done.stdout, stderr=done.stderr)

    cache = types.SimpleNamespace(_ssh_script=_ssh_script)
    every = FetchedOutputVerifier(None, None, cache, None)._list_completed_wells_in(str(out))
    sealed = FetchedOutputVerifier(None, None, cache, None, finished_only=frozenset({"A01"}))._list_completed_wells_in(str(out))
    assert (every, sealed) == ({"A01", "B02"}, {"A01"})


# ── the CSV's definition ────────────────────────────────────────────────────

@pytest.mark.parametrize("name, prefix, well", [
    ("measurements_A01.csv", "measurements", "A01"),
    ("measurements_A1.csv.gz", "measurements", "A01"),
    ("other_A01.csv", "measurements", None),                  # another prefix's file
    ("old_measurements_A01.csv.gz", "measurements", None),    # a longer name that merely ends the same way
    ("._measurements_A01.csv", "measurements", None),         # an AppleDouble sidecar
    ("measurements_A01.csv.part", "measurements", None),      # rsync's half
    ("run_2_B02.csv", "run_2", "B02"),
    ("Measurements_A01.csv", "measurements", None),           # the prefix is matched exactly, as completeness does
    ("measurements_A01.CSV.GZ", "measurements", "A01"),       # the suffix without regard to case, as completeness does
])
def test_well_of_csv(name, prefix, well):
    from services.remote_finished_wells import well_of_csv

    assert well_of_csv(name, prefix) == well


def test_the_fetchers_csv_listing_keeps_only_the_runs_prefix():
    from services.remote_csv import csvs_of_well

    listed = ["/r/out/measurements_A01.csv.gz", "/r/out/other_A01.csv.gz", "/r/out/measurements_B02.csv.gz"]
    assert csvs_of_well(listed, "A01", "measurements") == ["/r/out/measurements_A01.csv.gz"]
    assert csvs_of_well(None, "A01", "measurements") is None


def test_an_earlier_attempts_output_is_not_brought_home_by_another_prefixs_csv(tmp_path, monkeypatch):
    """``_all_brought_home``: the well's CSV here is the run's own, so a file of another prefix does not stand in for it."""
    from services import remote_finished_wells as fin
    from services import remote_reuse

    local = tmp_path / "out"
    local.mkdir()
    (local / "other_A01.csv.gz").write_bytes(b"x")
    monkeypatch.setattr(fin, "list_remote_outputs",
                        lambda _cache, _out: fin.RemoteOutputs(frozenset({"A01"}), frozenset({"A01"})))
    runner = types.SimpleNamespace(
        _cache=None, host=None,
        _run=types.SimpleNamespace(local_output_dir=local, tracked=False, csv_prefix="measurements"))
    lines: list[str] = []

    assert remote_reuse._all_brought_home(runner, "/r/out", log=lines.append) is False
    assert "not downloaded here (A01)" in "".join(lines)
    (local / "measurements_A01.csv.gz").write_bytes(b"x")
    assert remote_reuse._all_brought_home(runner, "/r/out", log=lines.append) is True


# ── the local checks read the same definition ───────────────────────────────

def test_the_local_csv_of_a_well_is_the_runs_only(tmp_path):
    """``local_csvs_of_well`` is ``csvs_of_well``'s twin on disk: another prefix's file, a sidecar and a half-pulled
    partial are not the well's CSV, and each logical file is named once."""
    from services.remote_csv import local_csvs_of_well

    for name in ("other_A01.csv", "measurements_A01.csv.gz", "measurements_A1.csv", "._measurements_A01.csv",
                 "measurements_A01.csv.part", "measurements_B02.csv.gz"):
        (tmp_path / name).write_bytes(b"x")

    found = sorted(p.name for p in local_csvs_of_well(tmp_path, "A01", "measurements"))

    assert found == ["measurements_A01.csv.gz", "measurements_A1.csv"]


def test_the_bytes_landed_count_the_runs_csv_and_its_partials_only(tmp_path):
    from services.remote_csv import csv_bytes_landed

    (tmp_path / "measurements_A01.csv.gz").write_bytes(b"x" * 100)
    (tmp_path / ".measurements_A01.csv.gz.Xy12Ab").write_bytes(b"x" * 10)      # rsync's temporary name
    (tmp_path / "other_A01.csv.gz").write_bytes(b"x" * 1000)
    (tmp_path / "measurements_B02.csv.gz").write_bytes(b"x" * 10000)

    assert csv_bytes_landed(tmp_path, "A01", "measurements") == 110


def test_a_folder_holding_another_prefixs_csv_does_not_verify_the_well(tmp_path):
    """Verification's local check: ``other_A01.csv`` is no CSV for A01 of a ``measurements`` run."""
    from services.remote_fetch_verify import well_shortfall
    from services.remote_run_state import _RemoteRun
    from services.remote_runner import LocalInputMode

    (tmp_path / "other_A01.csv").write_text("well\nA01\n")
    run = _RemoteRun(run_id="r", cache_key="k", remote_input_dir="/r/in", remote_output_dir="/r/out",
                     remote_pidfile="/r/pid", local_output_dir=tmp_path, local_input_mode=LocalInputMode.ZIP)

    assert well_shortfall(run, "A01", replace=False) == ["missing CSV for A01"]
    (tmp_path / "measurements_A01.csv").write_text("well\nA01\n")
    assert "missing CSV for A01" not in well_shortfall(run, "A01", replace=False)


def test_resume_into_a_folder_holding_another_prefixs_csv_still_downloads_the_well(plate, host, remote, stop_fetchers):
    """A folder that already holds ``other_A01.csv.gz`` is not one where A01 is "already complete locally"."""
    _finished_on_the_server(plate, host, remote, stop_fetchers)
    out = plate[1]
    (out / "other_A01.csv.gz").write_bytes(gzip.compress(b"well,fov\nA01,9\n"))
    (out / "A01_out.zip").write_bytes(b"")

    _r, events = _resume(plate, host, stop_fetchers)

    assert (out / "measurements_A01.csv.gz").is_file(), _text(events)
    assert (out / "other_A01.csv.gz").is_file()


# ── every place a run is built carries its prefix ───────────────────────────
# The Resume path builds its run in ``remote_recover``; a plain run in ``RemoteRunner.spawn`` and a batched one in
# ``_BatchedRemoteProcess``. A site that drops ``csv_prefix=`` leaves the default, and that run then lists, fetches and
# judges ``measurements_<well>`` while its pipeline wrote ``cells_<well>``.

def test_a_spawned_run_carries_its_csv_prefix(plate, host, remote, stop_fetchers):
    _finished_on_the_server(plate, host, remote, stop_fetchers, csv_prefix="cells")

    assert remote.spawned_run.csv_prefix == "cells"


def test_a_batched_run_carries_its_csv_prefix(tmp_path, monkeypatch):
    import services.remote_process as rp

    class _Stop(Exception):
        pass

    def _stop(*_a, **_k):
        raise _Stop

    monkeypatch.setattr(rp, "reattach_output_dir", lambda runner, d, keys, legacy, *, fresh, forced, log: fresh)
    monkeypatch.setattr(rp, "_run_prepared", _stop)         # the run exists by here; nothing is sent
    runner = types.SimpleNamespace(
        _cache=types.SimpleNamespace(cache_key=lambda zipped: "k" * 32, _ssh_run=lambda *a, **k: None),
        _host_argv_extras=lambda _f: [],
        host=types.SimpleNamespace(remote_staging_dir="~/.allwell-staging", ssh_alias="h"))
    argv = ["process_microscopy.py", "--input_dir", str(tmp_path), "--output_dir", str(tmp_path / "out"),
            "--csv_prefix", "cells"]
    with pytest.raises(_Stop):
        rp._BatchedRemoteProcess(runner, types.SimpleNamespace(well_zips=(), mode=None, incremental=False),
                                 tmp_path / "out", argv, 2, output_filter=None)

    assert runner._run.csv_prefix == "cells"
