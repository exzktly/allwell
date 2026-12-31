"""An agent's run on a saved connection (``analyze/agent_run.py``), against the stand-in cluster.

``tests/_standin_remote.py`` stands in for the binaries only: the upload, the Slurm launch, the pipeline on the other side
and the fetch are the app's own. Which connections there are and what may be told of them is read from a ``remotes.toml``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from agent import jobs
from agent import protocol as P
from agent.job_process import Job, Short, Stopped
from analyze import agent_run as R
from services.remote_config import write_remote
from tests._standin_remote import FIELD_WELLS, StandinCluster, _blobs_tif, field_plate, shorten_deadlines, standin_env_ok

pytestmark = pytest.mark.skipif(not standin_env_ok(), reason="needs bash and rsync")

SETTINGS = {"plate": "ordinary", "segmentation_method": "classical_threshold"}


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("ALLWELL_REMOTES", str(tmp_path / "remotes.toml"))


@pytest.fixture
def cluster(tmp_path, monkeypatch, stop_fetchers):
    shorten_deadlines(monkeypatch)
    # Six wells two at a time, which on a real host follows from its CPUs and the plate's size.
    monkeypatch.setattr(R.PipelineRunner, "start", _in_pairs(R.PipelineRunner.start, stop_fetchers))
    c = StandinCluster(tmp_path / "remote", monkeypatch)
    write_remote(c.host())
    yield c
    c.reap()


def _in_pairs(start, stop_fetchers):
    def started(self, script, opts, **how):
        start(self, script, {**opts, "remote_batch_size": 2}, **how)
        wait = self.log_q.get

        def get(*a, **k):
            if self._run.remote_runner is not None:
                stop_fetchers(self._run.remote_runner)
            return wait(*a, **k)

        self.log_q.get = get
    return started


def _plan(plate, **how):
    return R.plan(P.PlanRun(path=str(plate), run_on=how.pop("run_on", "standin"), replace=how.pop("replace", False), keep_node=False,
                            settings=P.RunSettings(**{**SETTINGS, **how})))


def _request(plate, *, plan_id=None, run_on="standin", replace=False, approved=True, **said) -> P.StartRun:
    plan_id = plan_id or _plan(plate, run_on=run_on, replace=replace, **said)["plan_id"]
    return P.StartRun(plan_id=plan_id, path=str(plate), run_on=run_on, replace=replace, approved=approved, keep_node=False,
                      settings=P.RunSettings(**{**SETTINGS, **said}))


class _Watched(Job):
    """Keeps what the job says, and asks for a stop once *stop_on* was said."""

    def __init__(self, folder, stop_on=None):
        super().__init__(folder)
        self.lines, self.seen, self.stop_on = [], {}, stop_on

    def log(self, line):
        self.lines.append(line)

    def progress(self, **now):
        self.seen.update(now)

    def stop_asked(self):
        return self.stop_on is not None and any(self.stop_on in line for line in self.lines)


def _hashes(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir()) if p.is_file()}


# ── which connections there are ─────────────────────────────────────────────

def _save(name="hpc", **what):
    from services.remote_config import RemoteHost

    write_remote(RemoteHost(**{"name": name, "ssh_alias": f"{name}.example.org", "remote_project_dir": "~/secret-project",
                               "ssh_key_path": "/home/someone/.ssh/id_private", **what}))


def test_the_saved_connections_are_named_with_what_each_is_and_nothing_private():
    _save("bench")
    _save("hpc", compute_launcher="srun -p gpu --gres=gpu:2 --cpus-per-task=16 --time=2:00:00 --account=lab-secret")
    got = R.targets()
    assert got == {"targets": [
        {"name": "this computer", "kind": "this computer"},
        {"name": "bench", "kind": "ssh", "host": "bench.example.org"},
        {"name": "hpc", "kind": "slurm", "host": "hpc.example.org", "partition": "gpu", "time_limit": "02:00:00", "cpus": 16,
         "gpus": 2}]}
    fake = json.loads(Path(__file__).with_name("_agent_run_plan.json").read_text())["run_on"]
    assert fake.pop("keeps_a_node", 0) is None      # a run's, and no connection's
    assert {k: type(v) for k, v in fake.items()} == {k: type(v) for k, v in got["targets"][2].items()}
    assert "secret" not in json.dumps(got) and "id_private" not in json.dumps(got)


def test_a_run_goes_to_the_first_saved_connection_unless_the_person_says_where(tmp_path):
    """As the form's Run on opens."""
    inp, _out = field_plate(tmp_path, ("A01",))
    assert _plan(inp.parent, run_on=None)["run_on"]["name"] == "this computer"
    _save()
    got = _plan(inp.parent, run_on=None)
    assert got["plan_id"] and got["needs_an_answer"] == [] and got["run_on"]["name"] == "hpc"
    assert _plan(inp.parent, run_on="this computer")["run_on"]["name"] == "this computer"
    with pytest.raises(P.Refused, match="Unknown place to run 'hpcc'"):
        _plan(inp.parent, run_on="hpcc")


def test_another_place_than_was_planned_is_refused(tmp_path, monkeypatch):
    """Also the same name, once the person changed the partition behind it."""
    inp, _out = field_plate(tmp_path, ("A01",))
    _save("hpc", compute_launcher="srun -p gpu")
    _save("other")
    monkeypatch.setattr(R, "_check_sign_in", lambda host: None)
    plan_id = _plan(inp.parent, run_on="hpc")["plan_id"]
    with pytest.raises(P.Refused, match="run_on was"):
        R.start(_request(inp.parent, plan_id=plan_id, run_on="other"))
    _save("hpc", compute_launcher="srun -p debug")
    with pytest.raises(P.Refused, match="run_on was"):
        R.start(_request(inp.parent, plan_id=plan_id, run_on="hpc"))


def test_a_connections_file_that_cannot_be_read_is_said(tmp_path):
    (tmp_path / "remotes.toml").write_text("[[[")
    with pytest.raises(P.Refused, match="saved connections could not be read"):
        R.targets()


def test_the_worker_finds_the_connections_the_window_saved(tmp_path, monkeypatch):
    """It keeps its own state folder, and ``remotes.toml`` lies in the window's."""
    import allwell_agent
    from services.remote_config import default_config_path
    from util.state_dir import gui_state_dir

    monkeypatch.delenv("ALLWELL_REMOTES")
    theirs = default_config_path()
    # All four are set by the call below. Named here so that they are put back: later tests in this process read them.
    monkeypatch.setenv("ALLWELL_REMOTES", "")
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(gui_state_dir()))
    monkeypatch.setenv("ALLWELL_DESKTOP", "")
    monkeypatch.setenv("ALLWELL_OPEN_DATASETS_DIR", "")
    allwell_agent.use_own_state_folder()
    assert default_config_path() == theirs


# ── a host that will not let the app in ─────────────────────────────────────

class _Answer:
    def __init__(self, returncode, stderr=""):
        self.returncode, self.stderr, self.stdout = returncode, stderr, ""


@pytest.mark.parametrize("said, says", [
    ("me@hpc: Permission denied (publickey,password,keyboard-interactive).", "The person must sign in themselves"),
    ("Host key verification failed.", "The person must sign in themselves"),
    ("ssh: Could not resolve hostname hpc.example.org", "could not be reached: ssh: Could not resolve"),
    ("", "could not be reached: ssh ended with 255"),
])
def test_a_host_that_does_not_let_the_app_in_is_an_answer_and_no_job(tmp_path, monkeypatch, said, says):
    from services import remote_transport

    inp, out = field_plate(tmp_path, ("A01",))
    _save()
    asked = []
    monkeypatch.setattr(remote_transport, "ssh_control",
                        lambda host, argv, **how: asked.append((host.name, argv, how["timeout_s"])) or _Answer(255, said))
    monkeypatch.setattr(jobs, "start", lambda *a, **k: pytest.fail("a job was started"))
    # Before the person is asked to approve anything, and not only after.
    with pytest.raises(P.Refused, match=says):
        R.start(_request(inp.parent, run_on="hpc", approved=False))
    with pytest.raises(P.Refused, match=says):
        R.run(dataclasses.asdict(_request(inp.parent, run_on="hpc")), Job(tmp_path))
    assert asked == [("hpc", ["true"], R.SIGN_IN_LIMIT_S)] * 2 and not out.exists()


def test_a_host_that_never_answers_is_an_answer_too(tmp_path, monkeypatch):
    import subprocess

    from services import remote_transport

    inp, _out = field_plate(tmp_path, ("A01",))
    _save()

    def hangs(*_a, **how):
        raise subprocess.TimeoutExpired("ssh", how["timeout_s"])

    monkeypatch.setattr(remote_transport, "ssh_control", hangs)
    with pytest.raises(P.Refused, match="could not be reached.*timed out"):
        R.start(_request(inp.parent, run_on="hpc", approved=False))


# ── a run through Slurm ─────────────────────────────────────────────────────

def test_a_slurm_run_measures_the_plate_and_a_replacing_one_measures_it_again(cluster, tmp_path):
    inp, out = field_plate(tmp_path)
    raw, job = _hashes(inp), _Watched(tmp_path)
    planned = _plan(inp.parent)
    assert planned["run_on"] == {"name": "standin", "kind": "slurm", "host": "standin", "partition": "cpu",
                                 "time_limit": "01:00:00", "cpus": None, "gpus": None, "keeps_a_node": None}
    result = R.run(dataclasses.asdict(_request(inp.parent, plan_id=planned["plan_id"])), job)
    assert result["wells_measured"] == list(FIELD_WELLS) and result["shortfall"] is None, job.lines[-30:]
    assert (job.seen["done"], job.seen["total"]) == (6, 6)
    assert _hashes(inp) == raw and cluster.jobs() == []

    with pytest.raises(P.Refused, match="nothing to run"):
        _plan(inp.parent)
    assert _plan(inp.parent, replace=True)["would_do"]["replaces_wells"] == list(FIELD_WELLS)
    old = (out / "measurements_B03.csv.gz").stat().st_mtime_ns
    result = R.run(dataclasses.asdict(_request(inp.parent, replace=True)), _Watched(tmp_path))
    assert result["wells_measured"] == list(FIELD_WELLS)
    assert (out / "measurements_B03.csv.gz").stat().st_mtime_ns != old and _hashes(inp) == raw


def test_a_stopped_slurm_run_leaves_no_job_and_goes_on_when_started_again(cluster, tmp_path):
    inp, _out = field_plate(tmp_path)
    raw = _hashes(inp)
    with pytest.raises(Stopped) as ended:
        R.run(dataclasses.asdict(_request(inp.parent)), _Watched(tmp_path, stop_on="[remote] batch 2: upload complete"))
    assert type(ended.value) is Stopped and "did not confirm" not in str(ended.value)
    # The pipeline is told to end and then Slurm is told to end its job; which of the two ends it is a race.
    assert any("scancel -u" in script for script in cluster.ssh_scripts()) and cluster.jobs() == []

    before = len(cluster.uploaded())
    would = _plan(inp.parent)["would_do"]
    assert "A01" in would["keeps_wells"] and "B03" in would["runs_wells"] and would["replaces_wells"] == []
    result = R.run(dataclasses.asdict(_request(inp.parent)), _Watched(tmp_path))
    assert result["wells_measured"] == list(FIELD_WELLS) and _hashes(inp) == raw
    sent = {name for name in cluster.uploaded()[before:] if name.endswith(".zip")}
    assert not sent & {f"{w}.zip" for w in would["keeps_wells"]}
    # ... and what the stopped run had already sent is found on the host again, not sent a second time.
    assert not sent & {"A03.zip", "B01.zip"}, sent


class _Suspends(_Watched):
    """Asks for a suspend, not a stop, once *stop_on* was said."""

    def stop_asked(self):
        return False

    def suspend_asked(self):
        return _Watched.stop_asked(self)


def test_a_suspended_slurm_run_brings_its_wells_back_and_is_resumed(cluster, tmp_path):
    from analyze import agent_resume
    from agent.job_process import Suspended

    inp, out = field_plate(tmp_path)
    raw, job = _hashes(inp), _Suspends(tmp_path, stop_on="[remote] batch 2: upload complete")
    with pytest.raises(Suspended) as ended:
        R.run(dataclasses.asdict(_request(inp.parent)), job)
    kept = ended.value.result["wells_measured"]
    assert kept and set(kept) < set(FIELD_WELLS) and cluster.jobs() == [], job.lines[-20:]
    assert any("suspend requested on the host" in line for line in job.lines)

    planned = agent_resume.plan(P.PlanResume(str(inp.parent)))
    assert planned["run_on"]["name"] == planned["start_with"]["run_on"] == "standin"
    assert planned["would_do"]["keeps_wells"] == kept and planned["resumes"]["run"] == "Suspended run"
    done = {w: (out / f"measurements_{w}.csv.gz").stat().st_mtime_ns for w in kept}
    result = R.run({"plan_id": planned["plan_id"], "approved": True, **planned["start_with"]}, _Watched(tmp_path))
    assert result["wells_measured"] == list(FIELD_WELLS) and _hashes(inp) == raw
    assert done == {w: (out / f"measurements_{w}.csv.gz").stat().st_mtime_ns for w in kept}


def test_an_unfinished_well_is_named_and_measured_again_without_being_forced(cluster, tmp_path):
    """Forced wells change the run's address on the host, and with it the way back to a run that is still going."""
    inp, out = field_plate(tmp_path, ("A01", "A02"))
    R.run(dataclasses.asdict(_request(inp.parent)), _Watched(tmp_path))
    (out / "A02_out.zip").unlink()
    would = _plan(inp.parent)["would_do"]
    assert (would["keeps_wells"], would["replaces_wells"], would["runs_wells"]) == (["A01"], ["A02"], ["A02"])
    assert not R._checked(_request(inp.parent)).spec.opts.get("force_wells")
    old = {w: (out / f"measurements_{w}.csv.gz").stat().st_mtime_ns for w in ("A01", "A02")}
    R.run(dataclasses.asdict(_request(inp.parent)), _Watched(tmp_path))
    now = {w: (out / f"measurements_{w}.csv.gz").stat().st_mtime_ns for w in ("A01", "A02")}
    assert now["A02"] != old["A02"] and now["A01"] == old["A01"]


def test_why_a_field_failed_on_the_host_is_told_from_what_came_back(cluster, tmp_path):
    """The record was written there and fetched; the check that names the well short was made here, after the fetch."""
    from agent.run_errors import run_errors

    inp, out = field_plate(tmp_path, ("A01", "A02"))
    with zipfile.ZipFile(inp / "A02.zip", "w") as zf:
        for fov, good in {"1": True, "2": False}.items():
            for channel in ("NIR", "GFP"):
                zf.writestr(f"exp_{channel}_A02_{fov}_T01.tif", _blobs_tif(1) if good else b"II*\0 not an image")
    with pytest.raises(Short) as ended:
        R.run(dataclasses.asdict(_request(inp.parent)), _Watched(tmp_path))
    assert ended.value.result["partial_wells"] == ["A02"] and ended.value.result["error_records"] == 1
    got = run_errors(P.RunErrors(path=str(inp.parent)))
    (cause,) = got["errors"]
    assert (cause["belongs_to"], cause["wells"]["names"], cause["fields"]["examples"]) == (
        "the latest run", ["A02"], [{"well": "A02", "field": "2", "timepoint": "T01"}])
    assert cause["exception_type"] in cause["traceback_end"] and str(tmp_path) not in json.dumps(cause)
    assert got["latest_run"]["started_at"] and [w["well"] for w in got["wells_not_whole"]["wells"]] == ["A02"]


def test_a_node_that_dies_leaves_a_partial_run(cluster, tmp_path):
    inp, _out = field_plate(tmp_path)
    job = _Watched(tmp_path)
    log = job.log

    def dies(line):
        log(line)
        if "[remote] batch 2: upload complete" in line:
            cluster.node_failure()

    job.log = dies
    with pytest.raises(Exception) as ended:
        R.run(dataclasses.asdict(_request(inp.parent)), job)
    assert isinstance(ended.value, (Short, R.Failed)), ended.value
    assert "B03" not in ended.value.result["wells_measured"] and ended.value.result["shortfall"]


def test_a_login_refused_in_the_middle_is_said_as_one(tmp_path, monkeypatch, cluster):
    inp, _out = field_plate(tmp_path, ("A01",))
    monkeypatch.setattr(R, "_follow", lambda runner, job: (["standin: Permission denied (publickey)."], False))
    monkeypatch.setattr(R.PipelineRunner, "start", lambda *a, **k: None)
    with pytest.raises(R.Failed, match="The person must sign in themselves"):
        R.run(dataclasses.asdict(_request(inp.parent)), Job(tmp_path))


def test_a_slurm_run_works_with_the_settings_a_request_gave(cluster, tmp_path):
    """Read back from what the host recorded beside the results, and for the housekeeping, from the host itself."""
    inp, out = field_plate(tmp_path, ("A01", "A02", "A03"))
    raw = _hashes(inp)
    how = {"other": {"analyze_background": "none", "analyze_shape_metrics": ["area"], "analyze_skip_wells": "A02",
                     "analyze_cleanup_remote": False}}
    planned = _plan(inp.parent, **how)
    assert planned["would_do"]["runs_wells"] == ["A01", "A03"]
    told = {one["name"]: one["changes_results"] for one in planned["settings_in_force"]}
    assert told["analyze_background"] is True and told["analyze_cleanup_remote"] is False
    job = _Watched(tmp_path)
    result = R.run(dataclasses.asdict(_request(inp.parent, plan_id=planned["plan_id"], **how)), job)
    assert result["wells_measured"] == ["A01", "A03"] and result["shortfall"] is None, job.lines[-30:]
    assert not list(out.glob("measurements_A02*")) and _hashes(inp) == raw
    left = "leaving everything in place"
    assert any(left in line for line in job.lines), "the host was tidied, and the person had asked for it not to be"
    # The same settings find those wells finished, and one of them left out finds them made another way.
    assert _plan(inp.parent, wells=["A01", "A02", "A03"], other={k: v for k, v in how["other"].items()
                 if k != "analyze_skip_wells"})["would_do"]["keeps_wells"] == ["A01", "A03"]
    del how["other"]["analyze_background"], how["other"]["analyze_cleanup_remote"]
    assert _plan(inp.parent, **how)["would_do"]["replaces_wells"] == ["A01", "A03"]
    job = _Watched(tmp_path)
    R.run(dataclasses.asdict(_request(inp.parent, **how)), job)
    assert not any(left in line for line in job.lines)


def test_a_slurm_run_fills_in_what_is_missing_and_names_the_well_it_adds_to(cluster, tmp_path):
    """A timepoint was added to A02 after both wells were measured."""
    import pandas as pd

    inp, out = field_plate(tmp_path, ("A01", "A02"))
    R.run(dataclasses.asdict(_request(inp.parent)), _Watched(tmp_path))
    fill_in = {"other": {"analyze_existing_output": "incremental"}}
    with pytest.raises(P.Refused, match="nothing is left to fill in"):
        _plan(inp.parent, **fill_in)
    with zipfile.ZipFile(inp / "A02.zip", "a") as zf:
        for n, channel in enumerate(("NIR", "GFP")):
            zf.writestr(f"exp_{channel}_A02_1_T02.tif", _blobs_tif(n))
    raw, old = _hashes(inp), pd.read_csv(out / "measurements_A02.csv.gz")
    would = _plan(inp.parent, **fill_in)["would_do"]
    assert (would["keeps_wells"], would["adds_to_wells"], would["replaces_wells"]) == (["A01"], ["A02"], [])
    with pytest.raises(P.Refused, match="cannot add to A01, A02: they were measured with other settings"):
        _plan(inp.parent, other={**fill_in["other"], "analyze_shape_metrics": ["area"]})
    job = _Watched(tmp_path)
    result = R.run(dataclasses.asdict(_request(inp.parent, **fill_in)), job)
    now = pd.read_csv(out / "measurements_A02.csv.gz")
    assert result["shortfall"] is None, job.lines[-30:]
    assert (old["timepoint"].nunique(), now["timepoint"].nunique()) == (1, 2) and _hashes(inp) == raw
