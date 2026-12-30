"""The tracking step keeps its environment's folders out of an app run's record and log (settled decision 1).

The launcher already does this for what it writes itself (``tests/test_track_local_launch.py``). The step writes its own
reasons for a field it skipped or failed, and prints its own tracebacks, so it is checked here through the real step.
A virtual environment's traceback names files under three places, kept apart so that leaving any one out shows: the
interpreter's environment, ``sys.prefix``, and ``sys.base_prefix`` (the standard library).
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest

from pipeline import suspend, tracking_launch as tl
from pipeline import track_tables as tt
from pipeline import tracking as trk
from tests._track_well_fixture import WELL, argv, build_well, install_stubs

STANDIN = "<tracking environment>"


def _folders(tmp_path: Path) -> tuple[Path, Path, Path]:
    return tmp_path / "exe env", tmp_path / "prefix env", tmp_path / "base (3.10)"


def _set_interpreter(monkeypatch, tmp_path) -> None:
    executable, prefix, base = _folders(tmp_path)
    monkeypatch.setattr(sys, "executable", str(executable / "bin" / "python"))
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(sys, "base_prefix", str(base))


def _message(tmp_path, standin: bool = False) -> str:
    """An error naming a file in each of the three folders, or the same with each folder replaced."""
    names = [STANDIN] * 3 if standin else [str(f) for f in _folders(tmp_path)]
    return f"cannot load {names[0]}/lib/a.so, {names[1]}/lib/b.py and {names[2]}/lib/os.py"


def _raiser(error):
    def raise_(*_a, **_k):
        raise error
    return raise_


#: Where the step's error comes from, what is raised, and the status and reason a field then holds.
SITES = [
    ("weights_hash", trk.TrackingUnavailable, "skipped", ""),
    ("_track_one_field", trk.TrackingUnavailable, "skipped", ""),
    ("_track_one_field", trk.FieldSkipped, "skipped", ""),
    ("_track_one_field", tt.TrackingRefused, "failed", ""),
    ("_track_one_field", RuntimeError, "failed", "RuntimeError: "),
]


def _run(tmp_path, monkeypatch, capsys, name, error) -> tuple[int, dict, str]:
    install_stubs(monkeypatch)
    _set_interpreter(monkeypatch, tmp_path)
    in_zip, out_zip = build_well(tmp_path / "in")
    monkeypatch.setattr(trk, name, _raiser(error))
    code = trk.main(argv(in_zip, out_zip, tmp_path / "tracks"))
    record_path = tt.record_path(tmp_path / "tracks", WELL)
    record = json.loads(record_path.read_text()) if record_path.exists() else {}
    return code, record.get("fields", {}), capsys.readouterr().err


@pytest.mark.parametrize("name, kind, status, lead", SITES)
def test_an_app_run_s_field_reasons_and_tracebacks_name_no_folder(tmp_path, monkeypatch, capsys, name, kind, status,
                                                                  lead):
    monkeypatch.setenv(suspend.PARENT_ENV, "4321")
    _code, fields, err = _run(tmp_path, monkeypatch, capsys, name, kind(_message(tmp_path)))

    assert {fov: (e["status"], e["reason"]) for fov, e in fields.items()} == {
        fov: (status, lead + _message(tmp_path, standin=True)) for fov in ("1", "2")}
    assert not [f for f in _folders(tmp_path) if str(f) in err]
    if kind is RuntimeError:
        assert f"RuntimeError: {_message(tmp_path, standin=True)}\n" in err and "Traceback" in err


@pytest.mark.parametrize("name, kind, status, lead", SITES)
def test_a_run_that_is_not_the_app_s_keeps_the_paths(tmp_path, monkeypatch, capsys, name, kind, status, lead):
    monkeypatch.delenv(suspend.PARENT_ENV, raising=False)
    _code, fields, err = _run(tmp_path, monkeypatch, capsys, name, kind(_message(tmp_path)))

    assert {e["reason"] for e in fields.values()} == {lead + _message(tmp_path)}
    if kind is RuntimeError:
        assert f"RuntimeError: {_message(tmp_path)}\n" in err


@pytest.mark.parametrize("app", [True, False])
def test_a_fault_outside_a_field_prints_no_folder_in_an_app_run(tmp_path, monkeypatch, capsys, app):
    """The step's own last handler: the launcher records these lines as the reason of a failed well."""
    if app:
        monkeypatch.setenv(suspend.PARENT_ENV, "4321")
    else:
        monkeypatch.delenv(suspend.PARENT_ENV, raising=False)
    code, fields, err = _run(tmp_path, monkeypatch, capsys, "list_well_frames", RuntimeError(_message(tmp_path)))

    assert code == 1 and fields == {}
    assert err.endswith(f"\nRuntimeError: {_message(tmp_path, standin=app)}\n")
    assert "Traceback (most recent call last):" in err
    assert any(str(f) in err for f in _folders(tmp_path)) is (not app)


_WRAPPER = '''#!{python}
import sys
from pathlib import Path

sys.path.insert(0, {repo!r})
from pipeline import tracking as trk
from tests._track_well_fixture import Linker, apply_stubs

sys.executable, sys.prefix, sys.base_prefix = {executable!r}, {prefix!r}, {base!r}
apply_stubs(setattr, Linker(raises={{10: RuntimeError({message!r})}}))
sys.exit(trk.main(sys.argv[3:]))
'''


@pytest.mark.parametrize("app", [True, False])
def test_through_the_launcher_the_record_log_and_summary_name_no_folder(tmp_path, monkeypatch, caplog, app):
    """The real step as its own process, started by the real launcher: field ``"1"`` fails, field ``"2"`` is tracked."""
    if app:
        monkeypatch.setenv(suspend.PARENT_ENV, "4321")
    else:
        monkeypatch.delenv(suspend.PARENT_ENV, raising=False)
    monkeypatch.setattr(tl, "_node_local_folder", lambda: tmp_path)
    executable, prefix, base = _folders(tmp_path)
    python = tmp_path / "wrapper" / "tracking_python"
    python.parent.mkdir()
    python.write_text(_WRAPPER.format(python=sys.executable, repo=str(Path(__file__).resolve().parent.parent),
                                      executable=str(executable / "bin" / "python"), prefix=str(prefix),
                                      base=str(base), message=_message(tmp_path)))
    python.chmod(0o755)
    in_zip, out_zip = build_well(tmp_path / "in")
    options = {"python": str(python), "schema": "experiment:channel:well:fov:timepoint", "sep": "_",
               "nuclear_token": "DAPI", "mode": "greedy", "model": "general_2d", "drift": False,
               "division_filter": True, "interval_min": None}

    with caplog.at_level(logging.INFO, logger="test.launch"):
        status = tl.track_finished_well(well=WELL, in_zip=in_zip, out_zip=out_zip, output_dir=tmp_path / "out",
                                        options=options, log=logging.getLogger("test.launch"))

    shown = _message(tmp_path, standin=app)
    reason = f"RuntimeError: {shown}"
    record = json.loads((tmp_path / "out" / "tracks" / f"{WELL}_record.json").read_text())
    logged = [r.getMessage() for r in caplog.records if r.name == "test.launch"]
    assert status == "tracked", logged
    assert record["fields"]["1"]["reason"] == reason and record["fields"]["2"]["status"] == "tracked"
    assert tl.UNTRACKED_FIELD_LINE % (WELL, "1", reason) in logged
    assert tl.untracked_field_lines(tmp_path / "out") == [tl.UNTRACKED_FIELD_LINE % (WELL, "1", reason)]
    leaked = [line for line in logged if any(str(f) in line for f in _folders(tmp_path))]
    assert bool(leaked) is (not app), leaked
