"""The packaged app serving an AI agent: the launcher's two dispatches, and standard streams that are not there.

The launcher is run as a program here and never imported (its own docstring says why).
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

import allwell_agent
from agent import jobs
from agent.mcp_server.installed import WORKER_FLAG
from agent.protocol import encode_request
from tests._installed_app import installed_app
from tests._repo_scan import REPO_ROOT, parse_source

LAUNCHER = REPO_ROOT / "all_well_launcher.py"
#: As Python starts in a windowed program on Windows, with the client's pipes on the descriptors all the same.
NO_STREAMS = ("import runpy, sys; sys.argv = sys.argv[1:]; sys.stdin = sys.stdout = sys.stderr = None; "
              "runpy.run_path(sys.argv[0], run_name='__main__')")


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    return tmp_path / "state"


def _session(command: list[str], *requests: str) -> tuple[list[dict], subprocess.CompletedProcess]:
    done = subprocess.run(command, input="".join(requests), capture_output=True, text=True, timeout=120)
    return [json.loads(line) for line in done.stdout.splitlines()], done


@pytest.mark.parametrize("streams", ["", NO_STREAMS])
def test_the_launcher_serves_the_worker_and_its_output_is_the_protocols_alone(state, streams, tmp_path):
    command = [sys.executable, *(["-c", streams] if streams else []), str(LAUNCHER), WORKER_FLAG]
    replies, done = _session(command, encode_request(1, "describe_dataset", {}),
                             encode_request(2, "validate_dataset", {"path": str(tmp_path / "none")}),
                             encode_request(3, "shutdown", {}))
    assert done.returncode == 0, done.stderr
    assert "describe_dataset" in replies[0]["hello"]["methods"]
    assert [r["id"] for r in replies[1:]] == [1, 2, 3]
    assert replies[1]["error"]["message"] == allwell_agent.NO_DATASET and replies[3]["ok"] is True
    assert (state / "agent").is_dir(), "the worker's own folder"


def test_what_is_printed_goes_to_standard_error_even_when_python_had_no_streams():
    code = ("import sys; sys.stdin = sys.stdout = sys.stderr = None; import allwell_agent as A; "
            "requests, replies = A.claim_streams(); print('from the app'); print('an error', file=sys.stderr); "
            "import subprocess; subprocess.run(['echo', 'from a program']); "
            "replies.write('reply to ' + requests.readline()); replies.flush()")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, input="one\n", capture_output=True, text=True,
                          timeout=60)
    assert done.stdout == "reply to one\n", done.stderr
    assert sorted(done.stderr.splitlines()) == ["an error", "from a program", "from the app"]


def test_the_worker_serves_with_no_standard_error(state):
    line = encode_request(1, "shutdown", {}).strip()
    done = subprocess.run(["/bin/sh", "-c", f"echo '{line}' | '{sys.executable}' '{REPO_ROOT / 'allwell_agent.py'}' 2>&-"],
                          capture_output=True, text=True, timeout=60)
    assert [("hello" in r, r.get("ok")) for r in map(json.loads, done.stdout.splitlines())] == [(True, None), (False, True)]


def test_with_no_standard_error_what_is_printed_goes_nowhere(tmp_path):
    """The number 2 is free then, and a copy of the requests or of the replies would be given it."""
    code = ("import allwell_agent as A; requests, replies = A.claim_streams(); print('from the app')\n"
            "import sys, subprocess; print('an error', file=sys.stderr)\n"
            "subprocess.run('echo from a program; echo its error >&2', shell=True, check=True)\n"
            "replies.write('reply to ' + requests.readline()); replies.flush()")
    script = tmp_path / "script.py"
    script.write_text(f"import sys; sys.path.insert(0, {str(REPO_ROOT)!r})\n{code}")
    done = subprocess.run(["/bin/sh", "-c", f"echo one | '{sys.executable}' '{script}' 2>&-"],
                          capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout, done.stderr) == (0, "reply to one\n", "")


def test_started_by_hand_with_no_input_it_says_what_it_is_and_ends(state):
    done = subprocess.run(["/bin/sh", "-c", f"'{sys.executable}' '{LAUNCHER}' {WORKER_FLAG} <&-"], capture_output=True,
                          text=True, timeout=60)
    assert done.returncode == 2 and done.stdout == ""
    assert "does nothing by itself" in done.stderr and "Traceback" not in done.stderr
    neither = subprocess.run(["/bin/sh", "-c", f"'{sys.executable}' '{LAUNCHER}' {WORKER_FLAG} <&- 2>&-"],
                             capture_output=True, text=True, timeout=60)
    assert (neither.returncode, neither.stdout) == (2, ""), "the number 0 was filled in place of 2"


def test_an_error_ends_an_agents_process_instead_of_leaving_it_to_a_message_box(state, tmp_path):
    """On Windows an exception that leaves a windowed build waits for a click. A job
    that cannot write its record raises at once."""
    code = f"{NO_STREAMS.replace('sys.stdin = sys.stdout = sys.stderr = None; ', '')}; print('not reached')"
    code = code.replace("runpy.run_path(", "sys.excepthook = lambda *e: print('A MESSAGE BOX'); runpy.run_path(")
    (tmp_path / "process.json").mkdir()
    (tmp_path / "job.json").write_text('{"kind": "conversion", "instructions": {}}')
    done = subprocess.run([sys.executable, "-c", code, str(LAUNCHER), jobs.FROZEN_SENTINEL, str(tmp_path)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and "Traceback" in done.stderr
    assert "MESSAGE BOX" not in done.stdout + done.stderr


# ── a job of the packaged app ───────────────────────────────────────────────

def test_from_source_a_job_is_a_module_and_in_the_packaged_app_a_word_of_the_launcher(tmp_path, monkeypatch):
    assert jobs.job_command(tmp_path) == [sys.executable, "-u", "-m", "agent.job_process", str(tmp_path)]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "/apps/AllWell")
    assert jobs.job_command(tmp_path) == ["/apps/AllWell", "--run-agent-job", str(tmp_path)]


def test_a_job_runs_through_the_launcher_and_its_refusal_is_a_result(state, tmp_path, monkeypatch):
    """The whole path: ``jobs.start`` in the packaged app, its program, the launcher, the job, what the status then says."""
    monkeypatch.setattr(sys, "executable", str(installed_app(tmp_path / "AllWell")))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    begun = jobs.start("conversion", {"colour": "red"}, title="t", writes=tmp_path / "plate", if_it_stops=".")
    deadline = time.monotonic() + 60
    while (got := jobs.status(begun["job_id"]))["state"] in jobs.LIVE:
        assert time.monotonic() < deadline, got
        time.sleep(0.05)
    assert got["state"] == "failed" and "colour" in got["error"], got


def test_a_jobs_log_is_readable_line_by_line_while_it_runs(state, tmp_path):
    """Written to a file, Python would keep the lines in a buffer, and a job that was killed would lose them."""
    code = ("import runpy, sys, os, types; from agent import job_process\n"
            "def main(folder): print('one line'); sys.stderr.write('and another\\n'); os._exit(0)\n"
            "job_process.main = main; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')")
    log = tmp_path / "log.txt"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
    with log.open("wb") as out:
        subprocess.run([sys.executable, "-c", code, str(LAUNCHER), jobs.FROZEN_SENTINEL, str(tmp_path)], cwd=REPO_ROOT,
                       stdout=out, stderr=out, timeout=60, env=env)
    assert log.read_text().splitlines()[-2:] == ["one line", "and another"]


@pytest.mark.parametrize("start", [[str(LAUNCHER), jobs.FROZEN_SENTINEL], ["-m", "agent.job_process"]])
@pytest.mark.parametrize("there", [None, "", "not json", "{}"])
def test_a_folder_without_a_job_is_left_as_it_was(state, tmp_path, start, there):
    folder = tmp_path / "plate"
    if there is not None:
        folder.mkdir()
    if there:
        (folder / "job.json").write_text(there)
    before = sorted(tmp_path.rglob("plate*/**/*")), folder.exists()
    done = subprocess.run([sys.executable, *start, str(folder)], cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
    assert done.returncode == 1 and done.stdout == ""
    assert f"There is no job in {folder}." in done.stderr and "Traceback" not in done.stderr
    assert (sorted(tmp_path.rglob("plate*/**/*")), folder.exists()) == before


# ── Windows' own handles, and the build ─────────────────────────────────────

def test_windows_standard_handles_follow_the_descriptors(monkeypatch):
    """What is called, not that Windows then does it: no test here runs on Windows."""
    calls = []

    def set_handle(which, handle):
        calls.append((which, handle))

    fake = SimpleNamespace(windll=SimpleNamespace(kernel32=SimpleNamespace(SetStdHandle=set_handle)),
                           c_uint32=object, c_void_p=object)
    monkeypatch.setitem(sys.modules, "ctypes", fake)
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda fd: 700 + fd))
    allwell_agent._tell_windows()
    assert calls == []
    monkeypatch.setattr(allwell_agent.sys, "platform", "win32")
    allwell_agent._tell_windows()
    assert calls == [(2**32 - 10, 700), (2**32 - 11, 701), (2**32 - 12, 702)]


def test_the_build_names_what_the_launcher_reaches():
    spec = parse_source(REPO_ROOT / "_Docs" / "_Installation" / "all_well.spec")
    (hidden,) = [ast.literal_eval(n.value) for n in ast.walk(spec) if isinstance(n, ast.Assign)
                 and getattr(n.targets[0], "id", "") == "hiddenimports" and isinstance(n.value, ast.List)]
    assert {"allwell_agent", "agent.job_process"} <= set(hidden)


def test_the_launcher_makes_no_window_for_an_agent(state):
    """The sentinel is taken before ``allwell`` is imported: a missed one would open the app."""
    words = {n.value for n in ast.walk(parse_source(LAUNCHER)) if isinstance(n, ast.Constant)}
    assert {WORKER_FLAG, jobs.FROZEN_SENTINEL} <= words
    code = ("import runpy, sys; sys.argv = sys.argv[1:]\ntry: runpy.run_path(sys.argv[0], run_name='__main__')\n"
            "except SystemExit: sys.stderr.write(repr('allwell' in sys.modules))")
    done = subprocess.run([sys.executable, "-c", code, str(LAUNCHER), WORKER_FLAG], input="", capture_output=True,
                          text=True, timeout=60, env=dict(os.environ))
    assert done.stderr.endswith("False"), done.stderr
