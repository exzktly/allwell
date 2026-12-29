"""The pipeline starts the tracking step for each finished well (tracker row D1, with D8's digest rows).

``pipeline.tracking_launch.track_finished_well`` runs ``python -m pipeline.tracking`` in a subprocess once a well's CSV
and archive are written and before the well is sealed. The step is stubbed here by a small executable script that
records what it was started with, prints the two progress lines and writes the four files through
``pipeline.track_tables`` (the stub may import it; the launcher may not). No Torch and no Trackastra is involved.
"""

from __future__ import annotations

import gzip
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

import pipeline.tracking_launch as tl
import process_microscopy as pm
from pipeline.run_report import seal_well_complete
from pipeline.settings_record import record_well_settings
from pipeline import track_tables as tt
from pipeline.cli_args import build_parser, tracking_options_from_args
from tests._analyze_tab import tab  # noqa: F401 — a fixture, used by name
from tests._pipeline_plate import SCHEMA, _plate, run_main, stubbed_segmenter  # noqa: F401 — a fixture, used by name

REPO = Path(__file__).resolve().parent.parent

_STUB = '''#!@PY@
import json, os, sys
from pathlib import Path

cfg = json.loads(Path("@CFG@").read_text())
args = sys.argv[1:]
if cfg.get("report"):
    Path(cfg["report"]).write_text(json.dumps(
        {"argv": args, "cwd": os.getcwd(), "pythonpath": os.environ.get("PYTHONPATH"), "env": dict(os.environ)}))
if cfg.get("quiet"):
    sys.exit(cfg.get("exit", 0))
well = args[args.index("--well") + 1]
tracks = Path(args[args.index("--tracks_dir") + 1])
from pipeline.tracking import PROGRESS_DONE, PROGRESS_FIELD
print(PROGRESS_FIELD.format(well=well, i=1, n=1), flush=True)
for i in range(1, cfg.get("lines", 0) + 1):
    print(f"output line {i}" + (cfg.get("last_extra", "") if i == cfg["lines"] else ""), flush=True)
write = cfg.get("write", "all")
if write != "none":
    from tests.test_track_tables import (
        WELL_TIMEPOINTS, _FILE_CELLS, _FILE_FIELDS, make_links, make_record, tracked)
    if write == "all":
        cells, table = tracked(_FILE_CELLS, _FILE_FIELDS)
        record = make_record(_FILE_FIELDS, well=well)
        tt_exchange = lambda path: path.write_bytes(b"PK")
    elif write == "mixed":      # field 001 tracked, 002 skipped, 003 failed with a traceback in its reason
        from pipeline import track_tables as tt
        fields = {"001": _FILE_FIELDS["001"],
                  "002": tt.untracked_field("skipped", "too large to track: the field needs 9 MB"),
                  "003": tt.untracked_field("failed", "RuntimeError: linker blew up\\nTraceback (most recent call last):\\n  boom")}
        cells, table = tracked([c for c in _FILE_CELLS if c[0] == "001"], fields)
        record = make_record(fields, well=well)
        tt_exchange = None
    else:
        from pipeline import track_tables as tt
        fields = {"001": tt.untracked_field("skipped", "Trackastra is not installed here")}
        cells = tt.derive_track_columns(make_links([]), WELL_TIMEPOINTS)
        table = tt.track_table(cells, well_timepoints=WELL_TIMEPOINTS, fields=fields)
        record = make_record(fields, well=well)
        tt_exchange = None
    from pipeline import track_tables as tt
    tt.write_well_tracks(tracks, well, cells, table, record, exchange=tt_exchange)
if cfg.get("exit", 0) in (0, 3):      # as the real step: k is the number of fields that are `tracked`
    print(PROGRESS_DONE.format(well=well, k=1 if cfg.get("exit", 0) == 0 else 0, n=1), flush=True)
sys.exit(cfg.get("exit", 0))
'''


def make_stub(tmp_path: Path, **config) -> Path:
    """An executable stand-in for the step: ``options["python"]`` points at it, and it ignores ``-m pipeline.tracking``.

    With ``quiet=True`` it prints and writes nothing and ends with its ``exit`` code."""
    (tmp_path / "stub_config.json").write_text(json.dumps(config))
    stub = tmp_path / "stub_step"
    stub.write_text(_STUB.replace("@PY@", sys.executable).replace("@CFG@", str(tmp_path / "stub_config.json")))
    stub.chmod(0o755)
    return stub


def options(python, **overrides) -> dict:
    base = {"mode": "greedy", "model": "general_2d", "drift": True, "division_filter": True, "interval_min": None, "python": str(python),
            "nuclear_token": "DAPI", "schema": "experiment:channel:well:fov:timepoint", "sep": "_"}
    return {**base, **overrides}


def launch(tmp_path: Path, python, *, well="A1", log=None, **overrides) -> str:
    return tl.track_finished_well(
        well=well, in_zip=tmp_path / "in" / f"{well}.zip", out_zip=tmp_path / "out" / f"{well}_out.zip",
        output_dir=tmp_path / "out", options=options(python, **overrides), log=log or logging.getLogger("test.launch"))


@pytest.fixture(autouse=True)
def _a_node_local_folder_of_its_own(tmp_path, monkeypatch):
    """The tracking lock lives on the node's own disk, shared by every process; one test's turn is not another's."""
    monkeypatch.setattr(tl, "_node_local_folder", lambda: tmp_path / "node-local")
    (tmp_path / "node-local").mkdir()


@pytest.fixture(autouse=True)
def _a_fresh_unavailable_warning(monkeypatch):
    monkeypatch.setattr(tl, "_warned_unavailable", False)


# (1) ---------------------------------------------------------------------------------------------------------------


def test_the_step_is_started_with_exactly_the_documented_argument_list(tmp_path, monkeypatch):
    import pipeline.nanowell_parallel as parallel

    monkeypatch.setattr(parallel, "gpu_in_use", lambda *a, **k: False)     # a run whose segmentation is not on a GPU
    report = tmp_path / "report.json"
    stub = make_stub(tmp_path, report=str(report))
    assert launch(tmp_path, stub, drift=False, division_filter=False, interval_min=30.0, mode="ilp",
                  model="ctc") == "tracked"
    assert json.loads(report.read_text())["argv"] == [
        "-m", "pipeline.tracking",
        "--in_zip", str(tmp_path / "in" / "A1.zip"), "--out_zip", str(tmp_path / "out" / "A1_out.zip"),
        "--tracks_dir", str(tmp_path / "out" / "tracks"), "--well", "A1",
        "--filename_schema", "experiment:channel:well:fov:timepoint", "--filename_sep", "_",
        "--nuclear_token", "DAPI", "--mode", "ilp", "--model", "ctc",
        "--no_drift", "--no_division_filter", "--interval_min", "30.0"]


def test_the_run_s_z_request_and_phase_channel_reach_the_step_s_argv(tmp_path):
    z = {"handling": "plane", "plane_index": 3, "range_index": "1:4", "step_every": 2}
    argv = tl._step_argv(well="A1", in_zip=tmp_path / "in.zip", out_zip=tmp_path / "out.zip",
                         tracks_dir=tmp_path / "tracks", options=options("py", z=z, phase_token="BF"))
    assert argv[argv.index("--z_handling"):] == [
        "--z_handling", "plane", "--z_plane_index", "3", "--z_range_index", "1:4", "--z_step_every", "2",
        "--phase_token", "BF"]


def test_a_request_with_no_handling_adds_no_z_flag_and_neither_does_an_options_dict_without_one(tmp_path):
    literal = ["py", "-m", "pipeline.tracking", "--in_zip", str(tmp_path / "in.zip"), "--out_zip",
               str(tmp_path / "out.zip"), "--tracks_dir", str(tmp_path / "tracks"), "--well", "A1",
               "--filename_schema", "experiment:channel:well:fov:timepoint", "--filename_sep", "_",
               "--nuclear_token", "DAPI", "--mode", "greedy", "--model", "general_2d"]
    kwargs = dict(well="A1", in_zip=tmp_path / "in.zip", out_zip=tmp_path / "out.zip", tracks_dir=tmp_path / "tracks")
    for extra in ({}, {"z": {"handling": None, "plane_index": None, "range_index": None, "step_every": None},
                       "phase_token": ""}):
        got = tl._step_argv(options=options("py", **extra), **kwargs)
        assert [a for a in got if a not in ("--device", "cpu")] == literal


def test_a_run_that_segments_on_a_gpu_tracks_on_the_cpu(tmp_path, monkeypatch):
    """Decision (user, review round): the linker runs on the CPU whenever this worker's Cellpose is on a GPU, so it
    cannot collide with the segmenter's memory. Not measured on a real GPU host."""
    import pipeline.nanowell_parallel as parallel

    monkeypatch.setattr(parallel, "gpu_in_use", lambda *a, **k: True)
    report = tmp_path / "report.json"
    stub = make_stub(tmp_path, report=str(report))
    assert launch(tmp_path, stub, drift=False, interval_min=30.0, mode="ilp", model="ctc") == "tracked"
    assert json.loads(report.read_text())["argv"] == [
        "-m", "pipeline.tracking",
        "--in_zip", str(tmp_path / "in" / "A1.zip"), "--out_zip", str(tmp_path / "out" / "A1_out.zip"),
        "--tracks_dir", str(tmp_path / "out" / "tracks"), "--well", "A1",
        "--filename_schema", "experiment:channel:well:fov:timepoint", "--filename_sep", "_",
        "--nuclear_token", "DAPI", "--mode", "ilp", "--model", "ctc",
        "--no_drift", "--interval_min", "30.0", "--device", "cpu"]


def test_the_gpu_decision_is_the_workers_own_not_a_setting(monkeypatch):
    """A StarDist run (no Cellpose model on a GPU in this process) is left at ``--device`` auto."""
    import pipeline.nanowell_parallel as parallel

    monkeypatch.setattr(parallel, "_loaded_segmenter_on_gpu", lambda: False)
    monkeypatch.delenv("ALLWELL_CELLPOSE_WORKERS_PER_DEVICE", raising=False)
    argv = tl._step_argv(well="A1", in_zip=Path("i"), out_zip=Path("o"), tracks_dir=Path("t"),
                         options=options("py"))
    assert "--device" not in argv
    monkeypatch.setattr(parallel, "_loaded_segmenter_on_gpu", lambda: True)
    argv = tl._step_argv(well="A1", in_zip=Path("i"), out_zip=Path("o"), tracks_dir=Path("t"),
                         options=options("py"))
    assert argv[-2:] == ["--device", "cpu"]


def test_drift_on_and_no_interval_add_neither_optional_flag(tmp_path, monkeypatch):
    import pipeline.nanowell_parallel as parallel

    monkeypatch.setattr(parallel, "gpu_in_use", lambda *a, **k: False)
    report = tmp_path / "report.json"
    stub = make_stub(tmp_path, report=str(report))
    launch(tmp_path, stub)
    argv = json.loads(report.read_text())["argv"]
    assert argv[-4:] == ["--mode", "greedy", "--model", "general_2d"]
    assert "--no_drift" not in argv and "--interval_min" not in argv


# (2) ---------------------------------------------------------------------------------------------------------------


def test_the_step_runs_in_the_repository_root_with_it_first_on_pythonpath(tmp_path, monkeypatch):
    report = tmp_path / "report.json"
    stub = make_stub(tmp_path, report=str(report))
    monkeypatch.setenv("PYTHONPATH", "/an/existing/entry")
    launch(tmp_path, stub)
    seen = json.loads(report.read_text())
    assert Path(seen["cwd"]).resolve() == REPO
    assert seen["pythonpath"] == str(REPO) + os.pathsep + "/an/existing/entry"
    monkeypatch.delenv("PYTHONPATH")
    launch(tmp_path, stub)
    assert json.loads(report.read_text())["pythonpath"] == str(REPO)


# (3) ---------------------------------------------------------------------------------------------------------------


def test_through_main_the_record_exists_before_the_well_is_sealed(tmp_path, monkeypatch, stubbed_segmenter, caplog):
    """The app's own sequence: ``main`` -> ``process_well_zip_task`` -> the launcher -> the seal -> the done line."""
    plate = _plate(tmp_path)
    stub = make_stub(tmp_path)
    real_seal = seal_well_complete
    real_settings = record_well_settings
    sealed: list[tuple[str, bool]] = []
    settings: list[tuple[str, bool]] = []

    def seal(output_dir, well, **kw):
        sealed.append((well, (Path(output_dir) / "tracks" / f"{well}_record.json").is_file()))
        return real_seal(output_dir, well, **kw)

    def record_settings(output_dir, well, *a, **kw):
        settings.append((well, (Path(output_dir) / "tracks" / f"{well}_record.json").is_file()))
        return real_settings(output_dir, well, *a, **kw)

    monkeypatch.setattr(pm, "seal_well_complete", seal)
    monkeypatch.setattr(pm, "record_well_settings", record_settings)
    with caplog.at_level(logging.INFO):
        run_main(monkeypatch, plate, extra=("--track", "greedy", "--track_python", str(stub)))
    assert sealed == [("C01", True)], "the well was sealed before its record existed, or not sealed once"
    assert settings == [("C01", True)], "the well's settings were recorded before its record existed, or not once"
    texts = [r.getMessage() for r in caplog.records]
    progress = next(i for i, t in enumerate(texts) if t.startswith("Well C01: tracking field 1 of 1"))
    done = next(i for i, t in enumerate(texts) if t.startswith("Well C01") and t.endswith("done."))
    assert progress < done, "the step's lines must come before the well's done line"
    names = sorted(p.name for p in (plate / "out" / "tracks").iterdir())
    assert names == sorted(tl.track_file_names("C01"))


def test_the_well_s_csv_is_the_same_with_tracking_on_and_off(tmp_path, monkeypatch, stubbed_segmenter):
    off = _plate(tmp_path / "off")
    run_main(monkeypatch, off)
    on = _plate(tmp_path / "on")
    run_main(monkeypatch, on, extra=("--track", "greedy", "--track_python", str(make_stub(tmp_path / "on"))))
    def rows(plate):      # decompressed: a gzip header carries the second it was written in
        return gzip.open(next((plate / "out").glob("*_C01.csv*")), "rb").read()

    assert rows(off), "the well wrote no rows, so equality below would compare nothing to nothing"
    assert rows(on) == rows(off)
    assert not (off / "out" / "tracks").exists(), "a run without --track wrote a tracks folder"
    assert (on / "out" / "tracks").is_dir()


# (4) ---------------------------------------------------------------------------------------------------------------


def test_without_options_nothing_is_started(tmp_path, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("Popen was called for a run that is not tracked")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    assert tl.track_finished_well(well="A1", in_zip=tmp_path / "i.zip", out_zip=tmp_path / "o.zip",
                                  output_dir=tmp_path, options=None, log=logging.getLogger("x")) == "off"
    assert not (tmp_path / "tracks").exists()


def test_a_well_with_no_cell_is_not_handed_to_the_launcher(tmp_path, monkeypatch, stubbed_segmenter):
    """The launcher is called only when ``records`` is non-empty; a stub segmenter that finds nothing reaches no step."""
    plate = _plate(tmp_path)
    called: list[str] = []
    monkeypatch.setattr(pm, "track_finished_well", lambda **kw: called.append(kw["well"]) or "tracked")
    monkeypatch.setattr(pm, "_quantify_image_group", lambda **k: [])
    run_main(monkeypatch, plate, extra=("--track", "greedy", "--track_python", "/nowhere"))
    assert called == []


# (5) ---------------------------------------------------------------------------------------------------------------


_BASE = ["--input_dir", "/x", "--output_dir", "/y", "--nuclear_token", "DAPI",
         "--filename_schema", "experiment:channel:well:fov:timepoint", "--filename_sep", "_"]


class _Refused(Exception):
    pass


def _refuse(message):
    raise _Refused(message)


def _options(*extra):
    return tracking_options_from_args(build_parser().parse_args([*_BASE, *extra]), _refuse)


def test_without_track_there_are_no_options():
    assert _options() is None
    assert _options("--track_model", "ctc", "--track_python", "/p") is None


def test_the_options_are_the_documented_dict():
    assert _options("--track", "greedy_nodiv", "--track_model", "ctc", "--track_no_drift",
                    "--track_no_division_filter", "--track_interval_min", "30", "--track_python", "/h/python") == {
        "mode": "greedy_nodiv", "model": "ctc", "drift": False, "division_filter": False, "interval_min": 30.0, "python": "/h/python",
        "nuclear_token": "DAPI", "schema": "experiment:channel:well:fov:timepoint", "sep": "_",
        "z": _NO_Z, "phase_token": "", "z_step_um": None, "pixel_size_um": None}
    assert _options("--track", "ilp") == {
        "mode": "ilp", "model": "general_2d", "drift": True, "division_filter": True, "interval_min": None,
        "python": "",
        "nuclear_token": "DAPI", "schema": "experiment:channel:well:fov:timepoint", "sep": "_",
        "z": _NO_Z, "phase_token": "", "z_step_um": None, "pixel_size_um": None}


_NO_Z = {"handling": None, "plane_index": None, "range_index": None, "step_every": None}


def test_the_options_carry_the_runs_z_request_and_phase_channel():
    args = build_parser().parse_args([*_BASE, "--track", "greedy", "--z_handling", "plane", "--z_plane_index", "3",
                                      "--z_range_index", "1:4", "--z_step_every", "2", "--phase_token", "BF"])
    assert tracking_options_from_args(args, _refuse)["z"] == {
        "handling": "plane", "plane_index": 3, "range_index": "1:4", "step_every": 2}
    assert tracking_options_from_args(args, _refuse)["phase_token"] == "BF"


@pytest.mark.parametrize("extra, sentence", [
    (("--nanowell_format", "100um"), "--track cannot be combined with --nanowell_format: nanowell runs are not tracked"),
    (("--incremental",), "--track cannot be combined with --incremental: a run that fills in what is missing adds to wells without running them again, and a well that gained timepoints can only be tracked whole. Choose a full re-run (Redo it), or leave tracking off."),
    (("--track_interval_min", "0"), "--track_interval_min"),
    (("--track_interval_min", "-5"), "--track_interval_min"),
    (("--track_interval_min", "nan"), "--track_interval_min"),
])
def test_each_refusal_calls_error_with_its_sentence(extra, sentence):
    with pytest.raises(_Refused) as err:
        _options("--track", "greedy", *extra)
    assert sentence in str(err.value)


def test_the_parser_refuses_a_mode_it_does_not_have(capsys):
    with pytest.raises(SystemExit):
        build_parser().parse_args([*_BASE, "--track", "fast"])
    assert "invalid choice: 'fast'" in capsys.readouterr().err


# (6) ---------------------------------------------------------------------------------------------------------------


def test_importing_the_launcher_loads_nothing_heavy(tmp_path):
    code = (
        "import sys, logging\n"
        f"sys.path.insert(0, {str(REPO)!r})\n"
        "BANNED = ('torch', 'trackastra', 'pandas', 'pipeline.track_tables', 'fcntl')\n"
        "def loaded(): return [m for m in BANNED if m in sys.modules]\n"
        "import pipeline.tracking_launch as tl\n"
        "assert not loaded(), loaded()\n"
        "assert tl.track_finished_well(well='A1', in_zip=None, out_zip=None, output_dir=None, options=None,\n"
        "                              log=logging.getLogger('x')) == 'off'\n"
        "assert not loaded(), loaded()\n")
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr


# (7) ---------------------------------------------------------------------------------------------------------------


def test_the_file_names_are_the_ones_track_tables_writes():
    here = Path("tracks")
    assert tl.track_file_names("A1") == tuple(
        f(here, "A1").name for f in (tt.links_path, tt.tracks_path, tt.exchange_path, tt.record_path))
    assert tl.RECORD_FORMAT_VERSION == tt.RECORD_FORMAT_VERSION


# (8) ---------------------------------------------------------------------------------------------------------------


def test_an_unavailable_step_is_skipped_keeps_its_record_and_the_well_is_sealed(
        tmp_path, monkeypatch, stubbed_segmenter, caplog):
    plate = _plate(tmp_path)
    stub = make_stub(tmp_path, exit=3, write="skipped")
    real_seal = seal_well_complete
    sealed: list[str] = []
    monkeypatch.setattr(pm, "seal_well_complete", lambda out, well, **kw: sealed.append(well) or real_seal(out, well, **kw))
    with caplog.at_level(logging.INFO):
        run_main(monkeypatch, plate, extra=("--track", "greedy", "--track_python", str(stub)))
    assert sealed == ["C01"]
    record = tt.read_record(tt.record_path(plate / "out" / "tracks", "C01"))
    assert record["fields"]["001"]["status"] == "skipped" and "not_tracked" not in record
    texts = [r.getMessage() for r in caplog.records]
    assert sum(t.startswith("Tracking is not available on this host") for t in texts) == 1
    assert any(t.startswith("Well C01: not tracked (") for t in texts)


def test_the_unavailable_warning_is_once_per_process_and_the_info_line_per_well(tmp_path, caplog):
    stub = make_stub(tmp_path, exit=3, write="skipped")
    with caplog.at_level(logging.INFO):
        assert launch(tmp_path, stub, well="A1") == "skipped"
        assert launch(tmp_path, stub, well="B2") == "skipped"
    texts = [r.getMessage() for r in caplog.records]
    assert sum(t.startswith("Tracking is not available on this host") for t in texts) == 1
    assert [t for t in texts if t.startswith("Well ") and ": not tracked" in t] == [
        "Well A1: not tracked (Well A1: tracked 0 of 1 fields).",
        "Well B2: not tracked (Well B2: tracked 0 of 1 fields)."]


# (9) ---------------------------------------------------------------------------------------------------------------


def test_a_failed_step_replaces_an_earlier_run_s_record(tmp_path):
    tracks = tmp_path / "out" / "tracks"
    tracks.mkdir(parents=True)
    for name in tl.track_file_names("A1"):
        (tracks / name).write_text(json.dumps({"format_version": 1, "earlier": "run"}))
    stub = make_stub(tmp_path, exit=2, write="none")
    assert launch(tmp_path, stub) == "failed"
    record = tt.read_record(tracks / "A1_record.json")
    assert "earlier" not in record
    assert record["not_tracked"]["status"] == "failed"
    assert record["not_tracked"]["reason"].startswith("exit code 2: ")
    assert sorted(p.name for p in tracks.iterdir()) == ["A1_record.json"], "the earlier run's tables were kept"


def test_a_failure_carries_the_last_twenty_lines_and_removes_what_the_step_wrote(tmp_path, caplog):
    stub = make_stub(tmp_path, exit=1, lines=25, last_extra=" errors/failed/x.tif")
    with caplog.at_level(logging.INFO):
        assert launch(tmp_path, stub) == "failed"
    tracks = tmp_path / "out" / "tracks"
    reason = tt.read_record(tracks / "A1_record.json")["not_tracked"]["reason"]
    lines = reason[len("exit code 1: "):].split(" | ")
    assert reason.startswith("exit code 1: ") and len(lines) == 20
    assert lines[0] == "output line 6" and "output line 5" not in lines
    assert lines[-1] == "output line 25 errors/failed/x.tif"
    assert sorted(p.name for p in tracks.iterdir()) == ["A1_record.json"], "the links the stub wrote before failing stayed"
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert [w.getMessage() for w in warnings] == [
        "Well A1: tracking failed (output line 25 errors/failed/x.tif). Measurements are complete."]


def test_a_step_that_exits_zero_and_writes_nothing_is_a_failure_naming_the_record(tmp_path):
    stub = make_stub(tmp_path, write="none")
    assert launch(tmp_path, stub) == "failed"
    reason = tt.read_record(tmp_path / "out" / "tracks" / "A1_record.json")["not_tracked"]["reason"]
    assert reason.startswith("exit code 0: ") and "record" in reason


def test_an_interpreter_that_cannot_be_run_is_a_failure_and_does_not_raise(tmp_path):
    plain = tmp_path / "not_executable"
    plain.write_text("print('x')\n")
    plain.chmod(0o644)
    assert launch(tmp_path, plain) == "failed"
    assert tt.read_record(tmp_path / "out" / "tracks" / "A1_record.json")["not_tracked"]["status"] == "failed"


def test_a_failure_through_main_still_seals_the_well_and_the_run_exits_cleanly(
        tmp_path, monkeypatch, stubbed_segmenter):
    plate = _plate(tmp_path)
    stub = make_stub(tmp_path, exit=1, write="none")
    run_main(monkeypatch, plate, extra=("--track", "greedy", "--track_python", str(stub)))
    from pipeline.run_report import complete_seal_path

    assert complete_seal_path(plate / "out", "C01").is_file()
    assert tt.read_record(tt.record_path(plate / "out" / "tracks", "C01"))["not_tracked"]["status"] == "failed"


# The app's real call order -------------------------------------------------------------------------------------------


def test_the_flags_survive_the_form_the_remote_command_and_the_pipeline_s_parser(tab):
    """``AnalyzeTab._collect_run_spec`` -> the local argument list -> ``RemoteRunner._build_remote_argv`` -> what the
    host's ``process_microscopy`` parses -> ``tracking_options_from_args``.

    The form's own tracking control and ``_emit_tracking_flags`` are row E1; until it lands the local argument list
    takes the flags it will emit by hand, in its order. Every other leg is the app's. The tracking flags go in exactly
    as the form puts them (no ``--track_python``: only the remote leg may add the host's interpreter, row D2).
    """
    from pathlib import Path as _P

    from services.pipeline_service import build_pipeline_args
    from services.remote_config import RemoteHost
    from services.remote_runner import LocalInputMode, OutputFilter, RemoteRunner

    spec = tab._collect_run_spec()
    assert spec.opts.get("track") in (None, ""), "the form turned tracking on by itself"
    local = build_pipeline_args(_P("process_microscopy.py"), _P("/local/in"), _P("/local/out"), spec.opts)
    assert "--track" not in local
    local = [*local, "--track", "greedy_nodiv", "--track_model", "ctc", "--track_no_drift", "--track_interval_min", "30"]
    runner = RemoteRunner(RemoteHost(name="h", ssh_alias="h"))
    remote = runner._build_remote_argv(local, "/r/in", "/r/out", OutputFilter.FULL, LocalInputMode.ZIP)
    host_flags = remote[remote.index("--input_dir"):]
    assert host_flags[host_flags.index("--track"):host_flags.index("--track") + 7] == [
        "--track", "greedy_nodiv", "--track_model", "ctc", "--track_no_drift", "--track_interval_min", "30"]
    args = build_parser().parse_args([*host_flags, "--track_python", "/host/env/bin/python"])
    got = tracking_options_from_args(args, _refuse)
    assert got is not None
    assert (got["mode"], got["model"], got["drift"], got["interval_min"], got["python"]) == (
        "greedy_nodiv", "ctc", False, 30.0, "/host/env/bin/python")
    assert got["schema"] == args.filename_schema and got["sep"] == args.filename_sep
    assert got["nuclear_token"] == args.nuclear_token


# An empty interpreter (row D2's rule, built with D1) -----------------------------------------------------------------


@pytest.mark.parametrize("python", ["", "missing"])
def test_without_an_interpreter_nothing_is_spawned_and_the_well_is_marked_skipped(tmp_path, monkeypatch, caplog, python):
    def refuse(*a, **k):
        raise AssertionError("Popen was called with no interpreter")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    with caplog.at_level(logging.INFO):
        status = launch(tmp_path, tmp_path / python if python else "")
    assert status == "skipped"
    tracks = tmp_path / "out" / "tracks"
    record = tt.read_record(tracks / "A1_record.json")
    assert record == {"format_version": tt.RECORD_FORMAT_VERSION, "well": "A1", "timepoints": [], "provenance": {},
                      "parameters": {}, "columns": {}, "fields": {},
                      "not_tracked": {"status": "skipped",
                                      "reason": "the tracking environment is not ready on this host (run Bootstrap)"}}
    assert [p.name for p in tracks.iterdir()] == ["A1_record.json"]
    texts = [r.getMessage() for r in caplog.records]
    assert "Well A1: not tracked (the tracking environment is not ready)." in texts
    assert sum(t.startswith("Tracking is not available on this host") for t in texts) == 1


def test_a_failure_removes_the_staging_files_of_this_well_and_no_other(tmp_path):
    tracks = tmp_path / "out" / "tracks"
    tracks.mkdir(parents=True)
    mine = ["__aw_tmp_A1_links.csv.gz.pid4242", "__aw_tmp_A1_tracks.csv.gz.pid4242",
            "__aw_tmp_A1_exchange.zip.pid4242", "__aw_tmp_A1_record.json.abc123.tmp"]
    others = ["__aw_tmp_A10_links.csv.gz.pid4242", "__aw_tmp_A10_record.json.abc123.tmp", "A10_record.json"]
    for name in mine + others:
        (tracks / name).write_text("x")
    stub = make_stub(tmp_path, exit=1, write="none")
    assert launch(tmp_path, stub) == "failed"
    assert sorted(p.name for p in tracks.iterdir()) == sorted(["A1_record.json", *others])


# D7: a failure is the well's, never the run's -----------------------------------------------------------------------


def test_the_warning_is_a_warning_and_the_step_s_line_naming_errors_is_info(tmp_path, caplog):
    """``classify_log_line`` trusts a line's stated level; the step's lines name ``errors/failed/`` and say "failed"."""
    from services.pipeline_runner import classify_log_line

    stub = make_stub(tmp_path, exit=1, lines=25, last_extra=" errors/failed/x.tif")
    with caplog.at_level(logging.INFO):
        assert launch(tmp_path, stub) == "failed"
    formatter = logging.Formatter("%(asctime)s  %(levelname)-8s  %(message)s", "%Y-%m-%d %H:%M:%S")   # the pipeline's own
    lines = {r.getMessage(): formatter.format(r) for r in caplog.records}
    warning = lines["Well A1: tracking failed (output line 25 errors/failed/x.tif). Measurements are complete."]
    passthrough = lines["output line 25 errors/failed/x.tif"]
    assert classify_log_line(warning) == "WARNING"
    assert classify_log_line(passthrough) == "INFO"
    # Without its level the same sentence would read as an error, which is what the stated level is protecting.
    assert classify_log_line(warning.split("  ", 2)[2]) == "ERROR"


def test_a_failed_step_through_main_does_not_change_the_exit_code_or_the_run_report(
        tmp_path, monkeypatch, stubbed_segmenter):
    from pipeline.run_report import read_run_report_block, well_is_whole

    plate = _plate(tmp_path)
    stub = make_stub(tmp_path, exit=1, write="none")
    assert run_main(monkeypatch, plate, extra=("--track", "greedy", "--track_python", str(stub))) == 0
    from pipeline.run_report import complete_seal_path

    assert complete_seal_path(plate / "out", "C01").is_file(), "a well whose tracking failed was left unsealed"
    report = read_run_report_block(plate / "out" / "pipeline_info.json")
    assert report is not None and list(report["wells"]) == ["C01"]
    assert well_is_whole(report["wells"]["C01"]) and report["incomplete_wells"] == []
    assert tt.read_record(tt.record_path(plate / "out" / "tracks", "C01"))["not_tracked"]["status"] == "failed"


def test_an_exit_of_three_without_a_record_is_a_failure(tmp_path):
    stub = make_stub(tmp_path, exit=3, write="none")
    assert launch(tmp_path, stub) == "failed"
    not_tracked = tt.read_record(tmp_path / "out" / "tracks" / "A1_record.json")["not_tracked"]
    assert not_tracked["status"] == "failed" and not_tracked["reason"].startswith("exit code 3: ")


def test_a_step_that_cannot_be_started_carries_the_oserror_text(tmp_path, monkeypatch, caplog):
    def cannot(*a, **k):
        raise OSError("exec format error from the test")

    monkeypatch.setattr(subprocess, "Popen", cannot)
    with caplog.at_level(logging.WARNING):
        assert launch(tmp_path, make_stub(tmp_path)) == "failed"
    record = tt.read_record(tmp_path / "out" / "tracks" / "A1_record.json")
    assert record["not_tracked"] == {"status": "failed", "reason": "exec format error from the test"}
    assert [r.getMessage() for r in caplog.records] == [
        "Well A1: tracking failed (exec format error from the test). Measurements are complete."]


def test_an_exception_in_the_launcher_itself_is_a_failure_that_names_it(tmp_path, monkeypatch, caplog):
    def odd(*a, **k):
        raise RuntimeError("odd")

    monkeypatch.setattr(tl, "_run_step", odd)
    with caplog.at_level(logging.WARNING):
        assert launch(tmp_path, make_stub(tmp_path)) == "failed"
    assert tt.read_record(tmp_path / "out" / "tracks" / "A1_record.json")["not_tracked"] == {
        "status": "failed", "reason": "RuntimeError: odd"}
    assert [r.getMessage() for r in caplog.records] == [
        "Well A1: tracking failed (RuntimeError: odd). Measurements are complete."]


def test_a_failure_record_that_cannot_be_written_is_logged_and_the_status_is_still_failed(
        tmp_path, monkeypatch, caplog):
    def disk_full(*a, **k):
        raise OSError("no space left (test)")

    monkeypatch.setattr(tl, "write_not_tracked_record", disk_full)
    with caplog.at_level(logging.WARNING):
        assert launch(tmp_path, make_stub(tmp_path, exit=1, write="none")) == "failed"
    texts = [r.getMessage() for r in caplog.records]
    assert any("writing the not-tracked record of well A1" in t for t in texts), texts
    assert "Well A1: tracking failed (Well A1: tracking field 1 of 1). Measurements are complete." in texts


# D6: a sealed well is not tracked again ------------------------------------------------------------------------------


def test_a_sealed_well_is_skipped_before_the_launcher_is_reached(tmp_path, monkeypatch, stubbed_segmenter, caplog):
    """A re-attached run directory holds a finished well: the pool skips it, and the step is not started for it.

    The skip is the real pool's (``_run_well_worker_pool``), which the shared harness replaces by a serial loop over
    ``process_well_zip_task``, so the second run keeps the real pool: every well is skipped, no worker is started.
    """
    plate = _plate(tmp_path)
    run_main(monkeypatch, plate)                                  # a first run, without tracking, seals C01
    from pipeline.run_report import complete_seal_path

    assert complete_seal_path(plate / "out", "C01").is_file()
    called: list[str] = []
    monkeypatch.setattr(pm, "track_finished_well", lambda **kw: called.append(kw["well"]) or "tracked")
    with caplog.at_level(logging.INFO):
        run_main(monkeypatch, plate, serial_pool=False,
                 extra=("--track", "greedy", "--track_python", "/nowhere"))
    assert any(r.getMessage().startswith("SKIP well C01") for r in caplog.records), "the well was not skipped"
    assert called == [], "a sealed well reached the launcher"
    assert not (plate / "out" / "tracks").exists()


def test_the_shared_harness_reports_a_well_that_raised_instead_of_returning_no_failures(
        tmp_path, monkeypatch, stubbed_segmenter):
    """``run_main``'s serial pool answers as the real one: a raising well is a failed well, so an exit-0 assertion
    through it can fail."""
    plate = _plate(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("the well broke")

    monkeypatch.setattr(pm, "process_well_zip_task", boom)
    assert run_main(monkeypatch, plate) != 0


@pytest.mark.parametrize("z_flags", [(), ("--z_handling", "volume")], ids=["2d", "volume"])
def test_the_script_refuses_track_with_a_nanowell_run_before_it_writes_anything(tmp_path, z_flags):
    """``python process_microscopy.py`` with ``--nanowell_format 100um --phase_token BF --track greedy``, on a plate that is there,
    exits 2 with that one sentence on stderr and leaves the output folder with no file in it, in a 2-D run and under
    ``--z_handling volume`` alike: the refusal is made before the first well is touched, so no results file, record or
    error file holds a run that was never meant to start (a refusal made after the run would leave its CSVs behind)."""
    plate = _plate(tmp_path)
    out = plate / "out"
    done = subprocess.run(
        [sys.executable, str(REPO / "process_microscopy.py"), "--input_dir", str(plate / "in"), "--output_dir", str(out),
         "--scratch_dir", str(plate / "scratch"), "--phase_token", "BF", "--fluor_tokens", "GFP",
         "--filename_schema", ":".join(SCHEMA), "--workers", "1", "--nanowell_format", "100um", "--track", "greedy", *z_flags],
        capture_output=True, text=True, timeout=120, cwd=tmp_path)
    assert done.returncode == 2, done.stderr
    assert done.stderr.strip().splitlines()[-1] == (
        "process_microscopy.py: error: --track cannot be combined with --nanowell_format: nanowell runs are not tracked."), done.stderr
    assert not out.exists() or [p for p in out.rglob("*") if p.is_file()] == []
