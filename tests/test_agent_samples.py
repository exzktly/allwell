"""The Sample Data page for an agent (``datasets/agent_sample.py``): list, plan, start, stop and resume, and the run after it.

The archives are stand-ins, served from this computer with the page's own checks of size and SHA-256 in force. The worker and
its jobs are other processes: they find the stand-ins through a ``sitecustomize`` of the test's own, so nothing in the app
knows of them. ``tests/test_demo_public.py`` compares what the catalogue says of the real samples with the real samples.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import http.server
import json
import os
import shutil
import sys
import threading
import time
import zipfile
from pathlib import Path

import pytest

from agent import jobs, links, plans
from agent import protocol as P
from agent.job_process import Failed, Job, Stopped
from agent.persons_files import APP_FOLDER_ENV
from analyze import agent_run, agent_run_settings, tracking_hook
from datasets import agent_sample as A
from datasets.demo_data import catalogue, make_compute
from datasets.demo_data.check_compute import check_result, write_answer_key
from services.remote_config import RemoteHost
from tests._agent_worker import AgentProcess
from tests._demo_argv import handed_off_form
from tests._repo_scan import REPO_ROOT
from tests.test_demo_prepare import _bbbc_zip, _cho_zip
from util import public_archives, public_data

HOLD = 4 * public_data.NET_CHUNK


class _Host:
    """A web server with files. It records each request, and with *hold* it stops after :data:`HOLD` bytes until let go."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.asked: list[dict] = []
        self.hold, self.held = threading.Event(), threading.Event()
        self.hold.set()
        host = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                host.asked.append({"path": self.path, "client": self.client_address[0], **dict(self.headers.items())})
                body = host.files.get(self.path)
                if body is None:
                    self.send_error(404)
                    return
                start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
                self.send_response(206 if start else 200)
                if start:
                    self.send_header("Content-Range", f"bytes {start}-{len(body) - 1}/{len(body)}")
                self.send_header("Content-Length", str(len(body) - start))
                self.end_headers()
                with contextlib.suppress(OSError):
                    if not host.hold.is_set():
                        for at in range(start, start + HOLD, public_data.NET_CHUNK):     # slowly, so that the status is written
                            self.wfile.write(body[at:at + public_data.NET_CHUNK])
                            self.wfile.flush()
                            time.sleep(0.3)
                        host.held.set()
                        host.hold.wait(60)
                        start += HOLD
                        for at in range(3):     # a job looks twice a second at whether it should stop
                            self.wfile.write(body[start:start + 1000])
                            self.wfile.flush()
                            start += 1000
                            time.sleep(0.7)
                    self.wfile.write(body[start:])

            def log_message(self, *_args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.hold.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(10)


@pytest.fixture
def host(tmp_path, monkeypatch):
    """The stand-in archives on a server, known to this process and to every one it starts."""
    served, made = _Host(), tmp_path / "archives"
    made.mkdir()
    stand_ins = {}
    for name, path in (("cho", _cho_zip(made)), ("bbbc050", _bbbc_zip(made))):
        with zipfile.ZipFile(path, "a") as archive:     # longer than what is held back, by a member no sample takes
            archive.writestr("padding.bin", bytes(8 * HOLD))
        body = path.read_bytes()
        served.files[f"/{path.name}"] = body
        stand_ins[name] = {"url": f"http://{served.address}/{path.name}", "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    (made / "sitecustomize.py").write_text(
        f"import dataclasses, sys\nsys.path.insert(0, {str(REPO_ROOT)!r})\nfrom util.public_archives import ARCHIVES\n"
        f"for name, said in {stand_ins!r}.items():\n    ARCHIVES[name] = dataclasses.replace(ARCHIVES[name], **said)\n")
    for name, said in stand_ins.items():
        monkeypatch.setitem(public_archives.ARCHIVES, name, dataclasses.replace(public_archives.ARCHIVES[name], **said))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (str(made), os.environ.get("PYTHONPATH")))))
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, "127.0.0.1")
    monkeypatch.delenv("ALLWELL_PUBLIC_DATA_DIR", raising=False)
    yield served
    served.close()


@pytest.fixture
def app(tmp_path, monkeypatch) -> Path:
    """The person's app folder, for work in this process, with the worker's own inside it."""
    folder = tmp_path / "state"
    (folder / "agent").mkdir(parents=True)
    monkeypatch.setenv(APP_FOLDER_ENV, str(folder))
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(folder / "agent"))
    monkeypatch.setenv("ALLWELL_DESKTOP", "1")
    monkeypatch.delenv("ALLWELL_PUBLIC_DATA_DIR", raising=False)
    return folder


@pytest.fixture
def worker(tmp_path, host):
    with AgentProcess(tmp_path) as process:
        def ask(method, **params):
            got = process.ask(method, **params)
            assert got["ok"], got
            return got["result"]
        ask.refused = lambda method, **params: process.ask(method, **params)["error"]
        yield ask


def _until(ask, job_id, states=None, limit_s=120) -> dict:
    deadline = time.monotonic() + limit_s
    while (got := ask("job_status", job_id=job_id))["state"] in jobs.LIVE and got["state"] not in (states or ()):
        assert time.monotonic() < deadline, got
        time.sleep(0.1)
    return got


def _listed(answer: dict) -> dict[str, dict]:
    return {sample["sample"]: sample for sample in answer["samples"]}


def _run(tmp_path, plan, job=None) -> dict:
    """The planned work, in this process."""
    folder = tmp_path / "job"
    folder.mkdir(exist_ok=True)
    return A.run({"plan_id": plan["plan_id"]}, job or Job(folder))


def _tree(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


# ── through the real worker and a real job ──────────────────────────────────

def test_a_sample_is_made_and_a_run_that_waits_for_it_finds_every_nucleus(worker, tmp_path):
    """Planned as the page suggests it, on the promise alone, and then held to the page's own check of the results."""
    dest = tmp_path / "data" / "synthetic"
    planned = worker("plan_sample", sample="synthetic", destination=str(dest))
    assert "track" not in planned["next"] and planned["download"] is None and planned["terms"] is None and planned["disk_needed"]["download_bytes"] == 0
    assert planned["makes"] == {"wells": ["A01", "A02", "B01", "B02"], "fields": 8, "channels": ["DAPI", "GFP"], "timepoints": 2,
                                "z_planes": 5}
    assert planned["folders"]["writes"] == [str(dest)] and not dest.exists(), "nothing is unpacked beside one that is drawn"
    shown = worker("start_sample", plan_id=planned["plan_id"])
    assert shown == planned and worker("job_status")["jobs"] == [] and not dest.exists()

    begun = worker("start_sample", plan_id=planned["plan_id"], approved=True)
    assert begun["kind"] == "sample" and begun["folder"] == str(dest)
    run = {"after_job": begun["job_id"], "settings": {"sample_settings": True}, "run_on": None}
    plan = worker("plan_run", **run)
    assert plan["needs_an_answer"] == [] and plan["would_do"]["runs_wells"] == ["A01", "A02", "B01", "B02"]
    said = plan["settings"]["from_the_sample"]
    assert (said["segmentation_method"], said["nuclear_token"], said["fluor_tokens"], said["z_handling"], said["background"]) == (
        "classical_threshold", "DAPI", ["GFP"], "max", "none")
    ran = worker("start_run", **run, plan_id=plan["plan_id"], approved=True)
    made = _until(worker, begun["job_id"])
    assert made["state"] == "done", made
    assert (made["result"]["folder_to_analyse"], made["result"]["sample"], made["result"]["shortfall"]) == (str(dest), "synthetic", None)
    assert made["result"]["its_own_run_settings"] == catalogue.SYNTHETIC_PRESET["execution_options"]
    ended = _until(worker, ran["job_id"])
    assert ended["state"] == "done", ended
    report = check_result(dest, dest / "out")
    assert (report.state, report.found, report.expected) == ("passed", 64, 64), report

    assert _listed(worker("list_samples"))["synthetic"]["on_this_computer"] == [str(dest)]
    again = worker.refused("plan_sample", sample="synthetic", destination=str(dest))
    assert again["message"].startswith(f"{dest} already holds this sample, whole.")
    # A recipe repeats work on other files: a sample is made once, and its settings are of no other dataset.
    refused = worker.refused("save_recipe", name="mine", job_id=begun["job_id"])
    assert "is no step a recipe can hold" in refused["message"] and "not of a sample dataset or its own settings" in refused["message"]
    again = {"path": str(tmp_path / "alone"), "settings": {"sample_settings": True}, "run_on": None}
    shutil.copytree(dest, tmp_path / "alone", ignore=shutil.ignore_patterns("out"))
    alone = worker("start_run", **again, plan_id=worker("plan_run", **again)["plan_id"], approved=True)["job_id"]
    for job_id in (alone, ran["job_id"]):
        assert "is no step a recipe can hold" in worker.refused("save_recipe", name="mine", job_id=job_id)["message"]
    assert _until(worker, alone)["state"] == "done"
    # Other work is saved as ever, although jobs that no recipe can hold are on record, one of them waiting for another.
    cut = worker("plan_subset", source=str(tmp_path / "alone"), destination=str(tmp_path / "alone_cut"), wells=["A01"])
    cut = worker("start_dataset_change", plan_id=cut["plan_id"], approved=True)["job_id"]
    assert worker("save_recipe", name="mine", job_id=cut)["saved"]["steps"] == "Subset"


def test_a_download_is_stopped_and_carried_on_from_what_had_arrived(worker, host, tmp_path):
    dest, downloads = tmp_path / "data" / "cho", tmp_path / "state" / "samples" / "downloads"
    whole = host.files["/Fluo-N3DH-CHO.zip"]
    planned = worker("plan_sample", sample="cho", destination=str(dest))
    assert planned["download"] == {
        "host": host.address, "address": f"http://{host.address}/Fluo-N3DH-CHO.zip", "from": "Cell Tracking Challenge",
        "bytes": len(whole), "bytes_already_here": 0, "kept_in": str(downloads)}
    assert "They track cells" in planned["next"]
    assert planned["terms"] == catalogue.CHO_TERMS and planned["credit"] == catalogue.CHO_ATTRIBUTION
    assert planned["disk_needed"]["download_bytes"] == len(whole) + len(whole) // 10
    assert planned["folders"]["writes"] == [str(dest), str(dest.parent)] and host.asked == [], "a plan asks the host for nothing"
    host.hold.clear()
    job_id = worker("start_sample", plan_id=planned["plan_id"], approved=True)["job_id"]
    assert host.held.wait(60)
    twice = worker.refused("start_sample", plan_id=planned["plan_id"], approved=True)
    assert job_id in twice["message"] and "already writing to that folder" in twice["message"]
    other = worker.refused("plan_sample", sample="synthetic", destination=str(dest))
    assert job_id in other["message"], other
    deadline = time.monotonic() + 30
    while not (going := worker("job_status", job_id=job_id))["progress"].get("done"):
        assert time.monotonic() < deadline, going
        time.sleep(0.1)
    assert going["progress"].items() >= {"stage": "Downloading", "total": len(whole), "unit": "bytes"}.items()
    assert going["progress"]["done"] <= HOLD
    (tmp_path / "state" / "agent" / "jobs" / job_id / "stop").touch()       # what stop_job does first, without its wait
    host.hold.set()                                                         # the host goes on, and the job looks up
    stopped = _until(worker, job_id)
    assert stopped["state"] == "stopped" and stopped["error"] == make_compute.DOWNLOAD_CANCELLED, stopped
    assert "carries on from there" in stopped["what_next"]
    held = (downloads / "Fluo-N3DH-CHO.zip.part").stat().st_size
    assert HOLD <= held < len(whole) and not dest.exists()

    planned = worker("plan_sample", sample="cho", destination=str(dest))
    assert planned["download"]["bytes_already_here"] == held
    assert planned["disk_needed"]["download_bytes"] == len(whole) - held + len(whole) // 10
    made = _until(worker, worker("start_sample", plan_id=planned["plan_id"], approved=True)["job_id"])
    assert made["state"] == "done", made
    assert [asked.get("Range") for asked in host.asked] == [None, f"bytes={held}-"]
    assert (downloads / "Fluo-N3DH-CHO.zip").read_bytes() == whole and (dest / "demo.json").is_file()
    assert sorted(p.name for p in dest.parent.iterdir()) == ["cho"], "nothing is left beside it"
    # The page's own request: nothing in it says who asks, or for what.
    for asked in host.asked:
        assert {name.lower() for name in asked} - {"range"} == {"path", "client", "accept-encoding", "host", "user-agent", "connection"}
        assert asked["User-Agent"].startswith("Python-urllib/")

    # The file is here now, and the next one of this sample asks the host for nothing.
    second = worker("plan_sample", sample="cho", destination=str(tmp_path / "data" / "cho2"))
    assert second["download"]["bytes_already_here"] == len(whole) and second["disk_needed"]["download_bytes"] == 0
    assert _until(worker, worker("start_sample", plan_id=second["plan_id"], approved=True)["job_id"])["state"] == "done"
    assert len(host.asked) == 2 and list(_tree(tmp_path / "data" / "cho2")) == list(_tree(dest))
    assert _listed(worker("list_samples"))["cho"]["on_this_computer"] == [str(tmp_path / "data" / "cho2"), str(dest)]


def test_a_file_that_is_not_the_samples_is_deleted_and_no_dataset_is_made(worker, host, tmp_path):
    whole = host.files["/Fluo-N3DH-CHO.zip"]
    host.files["/Fluo-N3DH-CHO.zip"] = whole[:-1] + bytes([whole[-1] ^ 1])
    dest = tmp_path / "data" / "cho"
    planned = worker("plan_sample", sample="cho", destination=str(dest))
    job_id = worker("start_sample", plan_id=planned["plan_id"], approved=True)["job_id"]
    ended = _until(worker, job_id)
    assert ended["state"] == "failed" and ended["error"] == make_compute.DAMAGED and not dest.exists(), ended
    assert not list((tmp_path / "state" / "samples" / "downloads").glob("*.zip*[!k]"))
    follows = worker.refused("plan_run", after_job=job_id, settings={"sample_settings": True})
    assert job_id in follows["message"] and "failed" in follows["message"], follows


# ── in this process: every sample, what is refused, how it can end ──────────

@pytest.mark.parametrize("sample_id", [s.id for s in catalogue.CATALOGUE])
def test_every_sample_of_the_catalogue_is_what_it_promises(app, host, tmp_path, sample_id):
    """The wells, names and scale a run is planned on before the dataset is there. The stand-ins' stacks are shallower."""
    dest = tmp_path / "data" / sample_id
    planned = A.plan(P.PlanSample(sample_id, str(dest)))
    promised = A._checked(P.StartSample(planned["plan_id"])).makes()
    result = _run(tmp_path, planned)
    assert result["sample"] == sample_id == A.sample_of(dest) and result["folder_to_analyse"] == str(dest)
    _in, _out, found = agent_run._read_dataset(dest, None)
    assert (promised["wells"], promised["channels"], promised["timepoints"], promised["pixel_size_um"], promised["schema"],
            promised["separator"]) == (found.wells, found.channels, found.timepoints, found.pixel_size_um, found.schema, found.separator)
    steps = {meta["z_step_um"] for meta in found.record["timepoints"].values()}
    assert steps == {promised["z_step_um"]} and promised["recorded"] and promised["sample"] == sample_id
    assert found.suggested == catalogue.entry(sample_id).preset["execution_options"]
    if sample_id == "synthetic":
        size = sum(len(b) for b in _tree(dest).values())
        assert promised["z_planes"] == found.z_planes and size <= catalogue.entry(sample_id).holds.dataset_bytes < 1.5 * size


@pytest.mark.parametrize("sample_id", [s.id for s in catalogue.CATALOGUE])
def test_the_samples_own_settings_are_those_the_page_puts_on_the_form(app, host, tmp_path, qtbot, monkeypatch, sample_id):
    """The page's own hand-off fills a real Analyze form; the agent's run has what that form then collects."""
    if catalogue.entry(sample_id).preset["execution_options"]["track"]:
        pytest.importorskip("analyze.tracking_section", reason="the Tracking feature is not in this build")     # its settings track cells
    dest = tmp_path / "data" / sample_id
    planned = A.plan(P.PlanSample(sample_id, str(dest)))
    makes = A._checked(P.StartSample(planned["plan_id"])).makes()
    _run(tmp_path, planned)
    form = handed_off_form(qtbot, monkeypatch, dest, catalogue.entry(sample_id).preset)
    collected = form._collect_run_options()
    _in, _out, data = agent_run._read_dataset(dest, None)
    settled = agent_run_settings.settle(P.RunSettings(sample_settings=True, plate="ordinary"), data, str(dest))
    assert settled.opts == collected and not settled.questions
    assert settled.opts != agent_run_settings.options_of(agent_run_settings.fresh_state(), data.z_planes)
    assert settled.in_force and {one["from"] for one in settled.in_force} <= {"the request", "the sample"}
    assert next(one for one in settled.in_force if one["name"] == "analyze_seg_method")["from"] == "the sample"
    # ... and on the promise alone.
    promised = agent_run_settings.settle(P.RunSettings(sample_settings=True), agent_run._promised(makes), str(dest))
    assert promised.opts == collected
    origins = agent_run_settings.by_origin(settled, data, remote=False)
    wanted = catalogue.entry(sample_id).preset["execution_options"]
    # A 2-D sample's settings name no Z handling (the form sends none for single planes), so none is the sample's.
    assert set(origins["from_the_sample"]) >= {"segmentation_method", "nuclear_token", "fluor_tokens", "background",
                                               "auto_threshold", "run_check"} | ({"z_handling"} if wanted["z_handling"] else set())
    assert set(origins["from_the_sample"]) <= set(catalogue.entry(sample_id).preset["execution_options"]) | {"auto_threshold", "run_check"}


def _data(**what) -> agent_run_settings.Dataset:
    makes = links.makes(Path("/d"), wells={"A01": 2, "A02": 1}, channels=["nuc"], timepoints=["t0"], z_planes=5, pixel_size_um=0.2,
                        schema="experiment:channel:well:fov:timepoint", separator="_", recorded=True, **what)
    return agent_run._promised(makes)


def test_a_samples_settings_go_with_wells_and_with_nothing_else():
    pytest.importorskip("analyze.tracking_section", reason="the Tracking feature is not in this build")
    data = _data(sample="cho", z_step_um=1.0)
    some = agent_run_settings.settle(P.RunSettings(sample_settings=True, wells=["A02"]), data, "/d")
    assert some.opts["only_wells"] == ["A02"] and some.origin["only_wells"] == "said" and some.opts["track"] == "greedy"
    for more, named in (({"channels": ["nuc"]}, "channels"), ({"plate": "nanowell"}, "plate"), ({"z_handling": "max"}, "z_handling")):
        with pytest.raises(P.Refused, match=f"^{named} cannot be combined with sample_settings"):
            agent_run_settings.settle(P.RunSettings(sample_settings=True, **more), data, "/d")
    with pytest.raises(P.Refused, match="sample_settings is for a dataset that list_samples"):
        agent_run_settings.settle(P.RunSettings(sample_settings=True), _data(), "/d")
    # With no Z step a volume is not measured in 3-D: the form would show another method, and the run would have it.
    with pytest.raises(P.Refused, match="z_volume_method 3d would not be in force"):
        agent_run_settings.settle(P.RunSettings(sample_settings=True), _data(sample="cho"), "/d")


def test_a_setting_a_later_sample_has_and_the_run_would_drop_is_refused_by_name(monkeypatch):
    later = dataclasses.replace(catalogue.entry("cho"), preset=catalogue._preset(
        nuclear_token="nuc", fluor_tokens=["nuc"], z_plane_index=2))
    monkeypatch.setattr(catalogue, "CATALOGUE", (later,))
    with pytest.raises(P.Refused, match="z_plane_index 2 would not be in force"):
        agent_run_settings.settle(P.RunSettings(sample_settings=True), _data(sample="cho", z_step_um=1.0), "/d")


def test_a_form_without_tracking_takes_a_sample_that_does_not_track_and_no_other(monkeypatch):
    spelled = agent_run_settings._opts_as_pinfo_keys
    monkeypatch.setattr(agent_run_settings, "_opts_as_pinfo_keys",
                        lambda opts: {k: v for k, v in spelled(opts).items() if k != "track" and not k.startswith("track_")})

    def settle_a_sample_with(track: str) -> agent_run_settings.Settled:
        later = dataclasses.replace(catalogue.entry("cho"), preset=catalogue._preset(
            nuclear_token="nuc", fluor_tokens=["nuc"], track=track))
        monkeypatch.setattr(catalogue, "CATALOGUE", (later,))
        return agent_run_settings.settle(P.RunSettings(sample_settings=True), _data(sample="cho", z_step_um=1.0), "/d")

    assert not settle_a_sample_with("").opts.get("track")
    with pytest.raises(P.Refused, match="track greedy, track_model general_2d.* would not be in force"):
        settle_a_sample_with("greedy")


def test_a_sample_that_does_not_track_is_still_held_to_a_tracking_setting_the_form_has(monkeypatch):
    spelled = agent_run_settings._opts_as_pinfo_keys
    monkeypatch.setattr(agent_run_settings, "_opts_as_pinfo_keys", lambda opts: {**spelled(opts), "track_model": "another"})
    later = dataclasses.replace(catalogue.entry("cho"), preset=catalogue._preset(nuclear_token="nuc", fluor_tokens=["nuc"]))
    monkeypatch.setattr(catalogue, "CATALOGUE", (later,))
    with pytest.raises(P.Refused, match="track_model general_2d would not be in force"):
        agent_run_settings.settle(P.RunSettings(sample_settings=True), _data(sample="cho", z_step_um=1.0), "/d")


def test_a_later_samples_choices_reach_the_run(monkeypatch):
    """The four no sample of today makes, each the other way round from the form's default."""
    pytest.importorskip("analyze.tracking_section", reason="the Tracking feature is not in this build")
    later = dataclasses.replace(catalogue.entry("cho"), preset=catalogue._preset(
        nuclear_token="nuc", fluor_tokens=["nuc"], no_auto_threshold=True, no_run_check=True, track="greedy", track_no_drift=True,
        track_no_division_filter=True))
    monkeypatch.setattr(catalogue, "CATALOGUE", (later,))
    opts = agent_run_settings.settle(P.RunSettings(sample_settings=True), _data(sample="cho", z_step_um=1.0), "/d").opts
    assert (opts["auto_threshold"], opts["run_check"], opts["track"], opts["track_no_drift"], opts["track_no_division_filter"]) == (
        False, False, "greedy", True, True)


def test_a_sample_added_to_the_catalogue_is_there_by_itself(app, tmp_path, monkeypatch):
    """With all that is optional left out: nothing is known of its size, and no run can be planned on it before it is made."""
    added = catalogue.SampleEntry(id="synthetic", title="Another", exercises="Something else.", size_text="Small")
    monkeypatch.setattr(catalogue, "CATALOGUE", (added,))
    (listed,) = A.listing()["samples"]
    assert (listed["title"], listed["shows"], listed["has_its_own_run_settings"], listed["they_track_cells"]) == (
        "Another", "Something else.", False, False)
    assert listed["disk_needed"] == {"download_bytes": 0, "dataset_bytes": None, "while_it_is_made_bytes": None}
    planned = A.plan(P.PlanSample("synthetic", str(tmp_path / "new")))
    assert planned["makes"] is None and "after_job" not in planned["next"] and "no run settings of its own" in planned["next"]
    assert A._checked(P.StartSample(planned["plan_id"])).makes() is None and A.suggested_options("synthetic") is None


def test_the_list_says_what_the_page_says_and_where_each_is(app, host, tmp_path):
    listed = _listed(A.listing())
    assert list(listed) == [s.id for s in catalogue.CATALOGUE]
    for sample in catalogue.CATALOGUE:
        got = listed[sample.id]
        assert (got["title"], got["shows"], got["size"], got["terms"] or "", got["credit"] or "") == (
            sample.title, sample.exercises, sample.size_text, sample.terms, sample.attribution)
        assert got["on_this_computer"] == [] and got["links"] == [url for _label, url in sample.links]
    assert {name: got["they_track_cells"] for name, got in listed.items()} == {
        "synthetic": False, "cho": True, "hela": True, "gowt1": True, "bbbc050": False}
    assert listed["synthetic"]["download"] is None and listed["bbbc050"]["download"]["host"] == host.address
    # The page's own, whole and not, and an answer key that names something else.
    write_answer_key(_dir(app / "samples" / "cho"), sample="cho", expected=None)
    _dir(app / "samples" / "bbbc050" / "in")
    (_dir(app / "samples" / "synthetic") / "demo.json").write_text("[]")
    assert [s["on_this_computer"] for s in A.listing()["samples"]] == [
        [str(app / "samples" / "cho")] if s.id == "cho" else [] for s in catalogue.CATALOGUE]
    (app / "samples" / "synthetic" / "demo.json").write_text('{"sample": "of a later version"}')
    assert _listed(A.listing())["synthetic"]["on_this_computer"] == []


def _dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def test_what_a_sample_is_not_made_in(app, host, tmp_path, monkeypatch):
    def refused(where, sample="synthetic") -> str:
        with pytest.raises(P.Refused) as said:
            A.plan(P.PlanSample(sample, str(where)))
        return str(said.value)

    with pytest.raises(P.Refused) as said:
        A.plan(P.PlanSample("tubhiswt", str(tmp_path / "new")))
    assert said.value.available == ["synthetic", "cho", "hela", "gowt1", "bbbc050"]
    assert "not an absolute path" in refused("here")
    for inside in (app / "samples", app / "samples" / "synthetic", app / "samples" / "a" / "b"):
        assert "the Sample Data page keeps its own samples in" in refused(inside)
    full = _dir(tmp_path / "full")
    (full / "notes.txt").write_text("mine")
    assert refused(full) == f"{full} already holds files. A sample is made in a new or an empty folder: choose another."
    (tmp_path / "file").write_text("")
    assert "is a file" in refused(tmp_path / "file") and "is a file" in refused(tmp_path / "file" / "new")
    other = _dir(tmp_path / "other")
    write_answer_key(other, sample="cho", expected=None)
    assert "already holds files" in refused(other) and "whole" in refused(other, "cho")
    # An empty folder that is there is filled.
    assert A.plan(P.PlanSample("synthetic", str(_dir(tmp_path / "empty"))))["plan_id"]
    # A downloaded one is unpacked beside its folder, which then has to take a new one; a drawn one is not.
    asked = []
    monkeypatch.setattr(A, "can_be_made", asked.append)
    A.plan(P.PlanSample("synthetic", str(tmp_path / "x" / "new")))
    A.plan(P.PlanSample("cho", str(tmp_path / "x" / "new")))
    assert [p.parent for p in asked] == [tmp_path / "x"] * 3
    monkeypatch.setattr(make_compute, "preparers", lambda loose: {"cho": None})
    assert "This build of All-Well cannot make the sample" in refused(tmp_path / "new", "cho")
    assert _tree(full) == {"notes.txt": b"mine"} and host.asked == []


def test_a_disk_without_room_is_refused_before_anything_is_asked_for(app, host, tmp_path, monkeypatch):
    whole = len(host.files["/BBBC050-Images.zip"])
    wanted = whole + whole // 10 + catalogue.entry("bbbc050").holds.working_bytes       # both on this one disk
    for free, enough in ((wanted - 1, False), (wanted, True)):
        monkeypatch.setattr(A.shutil, "disk_usage", lambda _p, free=free: type("U", (), {"free": free}))
        if enough:
            assert A.plan(P.PlanSample("bbbc050", str(tmp_path / "new")))["plan_id"]
            continue
        with pytest.raises(P.Refused, match=f"needs {wanted:,} bytes on the disk of .*, and {free:,} are free"):
            A.plan(P.PlanSample("bbbc050", str(tmp_path / "new")))


def test_a_folder_a_killed_job_left_is_named_and_left_as_it_is(app, host, tmp_path, monkeypatch):
    dest = tmp_path / "data" / "cho"
    planned = A.plan(P.PlanSample("cho", str(dest)))
    job = _dir(jobs.jobs_dir() / "sample-1")
    (job / "job.json").write_text(json.dumps({"kind": "sample", "writes": str(dest), "created": 1.0, "title": "t",
                                              "instructions": {"plan_id": planned["plan_id"]}}))
    (_dir(dest / "in") / "A01.zip").write_bytes(b"half")
    for ask in (lambda: A.plan(P.PlanSample("cho", str(dest))), lambda: A.start(P.StartSample(planned["plan_id"], approved=True))):
        with pytest.raises(P.Refused, match="holds what job sample-1 left when it was ended in the middle"):
            ask()
    assert _tree(dest) == {"in/A01.zip": b"half"} and jobs.every() == ["sample-1"]
    with monkeypatch.context() as now:
        # A job that ended well left a dataset, so what is there now is somebody's own.
        now.setattr(jobs, "state", lambda _job_id: jobs.DONE)
        with pytest.raises(P.Refused, match="already holds files"):
            A.plan(P.PlanSample("cho", str(dest)))
        # One that is at work is at work, and has not left anything.
        now.setattr(jobs, "writing_in", lambda _folder: "sample-1")
        for ask in (lambda: A.plan(P.PlanSample("cho", str(dest))), lambda: A.start(P.StartSample(planned["plan_id"], approved=True))):
            with pytest.raises(P.Refused, match="Job sample-1 is already writing to that folder"):
                ask()
    # What another folder holds is not that job's.
    (_dir(tmp_path / "data" / "mine") / "a").write_text("")
    with pytest.raises(P.Refused, match="already holds files"):
        A.plan(P.PlanSample("cho", str(tmp_path / "data" / "mine")))


def test_a_plan_is_for_the_file_and_the_terms_the_person_read(app, host, tmp_path, monkeypatch):
    planned = A.plan(P.PlanSample("cho", str(tmp_path / "new")))
    cho = catalogue.entry("cho")
    with monkeypatch.context() as now:
        now.setattr(catalogue, "CATALOGUE", (dataclasses.replace(cho, terms="Other terms."),))
        with pytest.raises(P.Refused, match="What would be made is not what was planned: terms was .*Other terms.*plan_sample again"):
            A.start(P.StartSample(planned["plan_id"], approved=True))
    with monkeypatch.context() as now:
        now.setitem(public_archives.ARCHIVES, "cho", dataclasses.replace(public_archives.ARCHIVES["cho"], sha256="0" * 64))
        with pytest.raises(P.Refused, match="archive was"):
            _run(tmp_path, planned)
    with pytest.raises(P.Refused, match="There is no plan"):
        A.start(P.StartSample("0123456789abcdef", approved=True))
    assert plans.recall(planned["plan_id"], "sample")["sample"] == "cho" and jobs.every() == [] and host.asked == []


@pytest.mark.parametrize("how, error, says", [
    ("gone", Failed, "did not answer"), ("stopped", Stopped, "Cancelled. Nothing was kept."), ("not a sample", Failed, "does not hold")])
def test_a_sample_that_is_not_made_leaves_nothing_and_says_why(app, host, tmp_path, monkeypatch, how, error, says):
    dest = tmp_path / "data" / "cho"
    if how == "not a sample":
        few = _cho_zip(_dir(tmp_path / "few"), frames=3, depth=30).read_bytes()
        host.files["/Fluo-N3DH-CHO.zip"] = few
        monkeypatch.setitem(public_archives.ARCHIVES, "cho", dataclasses.replace(
            public_archives.ARCHIVES["cho"], size=len(few), sha256=hashlib.sha256(few).hexdigest()))
    planned = A.plan(P.PlanSample("cho", str(dest)))
    if how == "gone":
        host.files.clear()

    class Told(Job):
        """Asked to stop once the dataset is being made."""

        def stop_asked(self):
            return how == "stopped" and self._progress.get("stage") == "Making the dataset"

    with pytest.raises(error, match=says):
        _run(tmp_path, planned, Told(_dir(tmp_path / "job")))
    assert not [p for p in tmp_path.rglob("*") if p.parent == tmp_path / "data"]


# ── tracking, which one sample's settings ask for ───────────────────────────

def _tracked(tmp_path, monkeypatch, python="", run_on=agent_run.HERE):
    """The plan of a run on CHO with its own settings, on a computer whose tracking is *python*."""
    pytest.importorskip("analyze.tracking_section", reason="the Tracking feature is not in this build")
    monkeypatch.setattr(tracking_hook, "tracking_python", lambda: python)
    monkeypatch.setattr(agent_run, "load_remotes", lambda: {"hpc": RemoteHost(name="hpc", ssh_alias="login")})
    return P.PlanRun(str(tmp_path / "data" / "cho"), settings=P.RunSettings(sample_settings=True), run_on=run_on)


def test_a_sample_that_tracks_is_not_run_here_without_tracking(app, host, tmp_path, monkeypatch):
    _run(tmp_path, A.plan(P.PlanSample("cho", str(tmp_path / "data" / "cho"))))
    # A run on a host is planned without a look at this computer's own.
    assert agent_run._tracking_python(agent_run._work_out(_tracked(tmp_path, monkeypatch, "/here", run_on="hpc"))) == ""
    with pytest.raises(P.Refused, match="Cell tracking cannot start: .*Only the person can do that, in All-Well"):
        agent_run.plan(_tracked(tmp_path, monkeypatch))
    assert agent_run.plan(_tracked(tmp_path, monkeypatch, run_on="hpc"))["settings"]["from_the_sample"]["track"] == "greedy"
    python = tmp_path / "python"
    python.write_text("")
    request = _tracked(tmp_path, monkeypatch, str(python))
    planned = agent_run.plan(request)
    assert planned["plan_id"] and planned["settings"]["from_the_sample"]["z_volume_method"] == "3d"

    # The run hands the pipeline's runner that Python, which checks it before anything is written.
    given = {}

    class Runner:
        was_stopped = stop_unconfirmed = None

        def start(self, *_args, **how):
            given.update(how)

    monkeypatch.setattr(agent_run, "PipelineRunner", Runner)
    monkeypatch.setattr(agent_run, "_follow", lambda runner, job: (["It could not be tracked."], False))
    with pytest.raises(Failed, match="It could not be tracked"):
        agent_run.run(dataclasses.asdict(P.StartRun(planned["plan_id"], request.path, settings=request.settings, run_on=request.run_on,
                                                    approved=True)), Job(_dir(tmp_path / "job")))
    assert given["local_track_python"] == str(python)


def test_this_computers_tracking_python_is_the_persons_own(monkeypatch):
    """What the Analyze form reads, and nothing in a build without the feature, whether its profile or its files leave it out."""
    local = pytest.importorskip("analyze.tracking_local", reason="the Tracking feature is not in this build")
    monkeypatch.setattr(local, "saved_python", lambda: "/opt/tracking/python")
    assert tracking_hook.tracking_python() == "/opt/tracking/python"
    with monkeypatch.context() as thin:
        thin.setattr(tracking_hook, "tracking_in_build", lambda: False)
        assert tracking_hook.tracking_python() == ""
    monkeypatch.setitem(sys.modules, "analyze.tracking_local", None)
    assert tracking_hook.tracking_python() == ""
