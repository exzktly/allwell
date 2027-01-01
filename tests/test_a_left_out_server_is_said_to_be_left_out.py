"""A saved server whose entry cannot be used is said to be left out, never to be unknown or gone, and no run meant for a
server starts on this computer.

Every test reads a real ``remotes.toml`` holding entries that ``services.remote_config`` leaves out; no ssh or rsync is
started (``offline_transport`` and a ``Popen`` that refuses them).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from agent import preferences
from agent import protocol as P
from analyze import agent_run as R
from services import remote_config
from services.remote_config import UNCHOSEN, left_out_refusal, why_unusable

pytestmark = pytest.mark.usefixtures("offline_transport")

GOOD = '[remote.good]\nssh_alias = "login"\n'
BAD = '[remote.bad]\nssh_alias = "-oProxyCommand=x"\n'
CLUSTER = '[remote.cluster]\nssh_alias = "-x"\ncompute_launcher = "srun -p gpu"\n'
WHY = "'ssh_alias' must not start with '-' (ssh would read it as an option)."
NO_REMOTE = ["--input_dir", "in", "--output_dir", "out"]          # the parser asks for these even to list the servers


@pytest.fixture(autouse=True)
def no_ssh(monkeypatch):
    real = subprocess.Popen.__init__

    def refuse(self, args, *a, **k):
        program = os.path.basename(str(args if isinstance(args, str) else args[0]))
        assert program not in ("ssh", "rsync", "scp", "sftp"), f"started {args}"
        real(self, args, *a, **k)

    monkeypatch.setattr(subprocess.Popen, "__init__", refuse)


@pytest.fixture
def remotes(tmp_path, monkeypatch):
    monkeypatch.setenv("ALLWELL_STATE_DIR", str(tmp_path / "state"))
    path = tmp_path / "remotes.toml"
    monkeypatch.setenv("ALLWELL_REMOTES", str(path))
    (tmp_path / "state/agent").mkdir(parents=True)

    def write(*entries: str) -> Path:
        path.write_text("\n".join(entries), encoding="utf-8")
        return path

    write.path = path
    return write


def no_longer(path, name) -> str:
    return f"'remote.{name}' is no longer in {path}. Choose another place under Run on."


def said(path, name="bad") -> str:
    return f"'remote.{name}' is in {path} but is left out: {WHY} Correct or delete that entry there."


# ── the question ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("order", [(GOOD, BAD), (BAD, GOOD)])
def test_only_a_left_out_server_is_unusable(remotes, order):
    path = remotes(*order)
    assert why_unusable("bad") == said(path) == left_out_refusal("bad")
    assert why_unusable("good") == why_unusable(None) == why_unusable(UNCHOSEN) == ""
    assert why_unusable("never") == no_longer(path, "never")
    assert left_out_refusal("good") == left_out_refusal("never") == ""


def test_the_file_is_read_again_only_when_it_changes(remotes, monkeypatch):
    path = remotes(GOOD, BAD)
    reads = []
    real = remote_config.load_remotes
    monkeypatch.setattr(remote_config, "load_remotes", lambda p=None: reads.append(1) or real(p))
    assert why_unusable("bad") and why_unusable("bad") and why_unusable("good") == ""
    assert len(reads) == 1
    remotes(GOOD, '[remote.bad]\nssh_alias = "now-fine"\n')
    assert why_unusable("bad") == "" and len(reads) == 2
    path.unlink()
    assert why_unusable("bad") == no_longer(path, "bad")


def test_a_file_that_cannot_be_read_stops_every_saved_server(remotes):
    path = remotes(GOOD, "[remote.broken\n")
    assert why_unusable("good").startswith(f"Could not load remote 'good': Cannot parse {path}: ")
    assert why_unusable(None) == ""


# ── an agent ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("order", [(GOOD, BAD), (BAD, GOOD)])
def test_a_run_an_agent_asks_for_on_a_left_out_server_is_refused_for_that(remotes, tmp_path, order):
    from tests._standin_remote import field_plate

    path = remotes(*order)
    inp, _out = field_plate(tmp_path, ("A01",))
    request = P.PlanRun(path=str(inp.parent), run_on="bad",
                        settings=P.RunSettings(plate="ordinary", segmentation_method="classical_threshold"))
    with pytest.raises(P.Refused) as refused:
        R.plan(request)
    assert str(refused.value) == said(path) and refused.value.available == ["this computer", "good"]
    with pytest.raises(P.Refused, match="Unknown place to run 'never'. Available: this computer, good."):
        R.before_the_images(P.RunSettings(), "never")
    assert R._where(None).name == "good", "a server that can be used is still the default"
    assert R._where("this computer") is None


def test_a_request_naming_no_place_does_not_run_here_when_the_only_server_is_left_out(remotes):
    path = remotes(BAD)
    with pytest.raises(P.Refused) as refused:
        R.before_the_images(P.RunSettings(), None)                  # plan_watch's way in
    assert str(refused.value) == f"{said(path)} Ask the person where this should run."
    assert refused.value.available == ["this computer"]


def test_the_place_the_person_chose_on_the_mcp_window_is_refused_for_why_it_is_left_out(remotes):
    path = remotes(GOOD, BAD)
    with preferences.in_the_agents_folder():
        preferences.save(preferences.Preferences(run_on="bad"))
        with pytest.raises(P.Refused) as refused:
            R._where(None)
        preferences.save(preferences.Preferences(run_on="never"))
        with pytest.raises(P.Refused, match="and there is no such connection any more. Ask them"):
            R._where(None)
    preferences.save(preferences.Preferences(run_on="bad"))
    with pytest.raises(P.Refused) as refused:
        R._where(None)
    assert str(refused.value) == ("The person chose bad on All-Well's MCP window as the place for runs, and it cannot be used: "
                                  f"{said(path)} Ask them where this should run.")


def test_every_tool_that_names_a_connection_refuses_a_left_out_one_for_that(remotes, tmp_path):
    from agent.job_process import Job
    from analyze import agent_connection, agent_node, agent_storage

    path = remotes(GOOD, BAD)
    asks = [lambda: agent_connection.test(P.TestConnection(run_on="bad", test="ssh")),
            lambda: agent_node.status(P.NodeStatus(run_on="bad")),
            lambda: agent_node.request(P.RequestNode(run_on="bad")),
            lambda: agent_storage.show(P.HostStorage(run_on="bad")),
            lambda: agent_connection.run({"run_on": "bad", "test": "scheduler"}, Job(tmp_path))]
    for ask in asks:
        with pytest.raises(P.Refused) as refused:
            ask()
        assert str(refused.value) == said(path)


# ── the form ────────────────────────────────────────────────────────────────

@pytest.fixture
def made(qtbot, remotes):
    def make():
        from analyze.tab import AnalyzeTab

        tab = AnalyzeTab()
        qtbot.addWidget(tab)
        return tab

    return make


def under_run(tab) -> str:
    """The line under Run as the live check draws it."""
    tab.isVisible = lambda: True
    tab._live_run_check()
    return tab._run_problems_lbl.text().split("  (+")[0]


@pytest.mark.parametrize("order", [(GOOD, BAD), (BAD, GOOD)])
def test_an_entry_that_becomes_unusable_while_the_app_is_open_stays_chosen_and_is_said(remotes, made, monkeypatch, order):
    from PySide6.QtWidgets import QMessageBox

    fixed = [e.replace("-oProxyCommand=x", "other") for e in order]
    remotes(*fixed)
    tab = made()
    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData("bad"))
    assert under_run(tab) and "left out" not in under_run(tab)

    path = remotes(*order)
    assert under_run(tab) == said(path), "said before Run is pressed, with no reload"
    tab._reload_remotes_combo()                                     # what Manage Remotes does on closing
    assert tab._form_state.remote_name == "bad" == tab._remote_cb.currentData() == tab._remote_cb.currentText()
    assert tab._collect_run_spec().remote_name == "bad"

    boxes, started = [], []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: boxes.append(a[2]))
    monkeypatch.setattr(tab._runner, "start", lambda *a, **k: started.append(1))
    tab._run()
    assert not started and tab._last_run_problems[0] == ("Run on Error", said(path))

    remotes(*fixed)                                                 # corrected: nothing left to say about the server
    assert "left out" not in under_run(tab)
    tab._reload_remotes_combo()
    assert tab._remote_cb.currentData() == "bad"


def test_a_form_whose_only_server_is_left_out_opens_on_it_and_not_on_local(remotes, made):
    path = remotes(BAD)
    tab = made()
    assert tab._form_state.remote_name == "bad" == tab._remote_cb.currentText()
    assert under_run(tab) == said(path)
    assert [tab._remote_cb.itemText(i) for i in range(tab._remote_cb.count())] == ["Local", "bad"]
    tab._remote_cb.setCurrentIndex(0)                               # the person picks Local: theirs to do
    assert tab._form_state.remote_name is None and "left out" not in under_run(tab)


def test_a_file_that_stops_parsing_does_not_move_the_choice_to_local(remotes, made):
    remotes(GOOD)
    tab = made()
    path = remotes("[remote.good\n")
    tab._reload_remotes_combo()
    assert tab._form_state.remote_name == "good" == tab._remote_cb.currentData()
    assert under_run(tab).startswith(f"Could not load remote 'good': Cannot parse {path}: ")


def test_a_queued_or_resumed_run_on_a_left_out_server_is_refused_for_that(remotes, made, tmp_path):
    from services.run_spec import RunSpec
    from tests._standin_remote import field_plate

    path = remotes(GOOD, BAD)
    inp, _out = field_plate(tmp_path, ("A01",))
    tab = made()
    tab._form_state.remote_name = None
    tab._input_edit.setText(str(inp.parent))
    spec = RunSpec.from_json({**tab._collect_run_spec().to_json(), "remote_name": "bad"})
    started = []
    tab._runner.start = lambda *a, **k: started.append(1)
    assert tab.start_run(spec) == f"Could not load remote 'bad': {said(path)}"
    ended = []
    tab.jobFinished.connect(lambda ok, message, _out: ended.append((ok, message)))
    tab.start_from_queue(spec.to_json())
    assert ended == [(False, f"Could not load remote 'bad': {said(path)}")] and not started
    assert tab._form_state.remote_name is None


def test_a_saved_job_that_names_a_left_out_server_keeps_it_and_says_why(remotes, made):
    path = remotes(GOOD, BAD)
    tab = made()
    tab._remote_cb.setCurrentIndex(0)
    problems = tab.hydrate_job({"opts": {}, "remote_name": "bad"})
    assert problems == [f"This job runs on “bad”, which cannot be used: {said(path)}"]
    assert tab._form_state.remote_name == "bad" == tab._remote_cb.currentData()
    assert under_run(tab) == said(path)
    assert tab._remote_params_widget.isVisibleTo(tab)
    gone = tab.hydrate_job({"opts": {}, "remote_name": "never"})
    assert gone == [f"This job runs on “never”, which cannot be used: {no_longer(path, 'never')}"]
    assert tab._form_state.remote_name == "never" == tab._collect_run_spec().remote_name


@pytest.mark.parametrize("left", [(GOOD,), ()])
def test_a_deleted_server_keeps_its_place_through_a_reload_and_no_run_starts(remotes, made, tmp_path, left):
    path = remotes(GOOD, '[remote.other]\nssh_alias = "elsewhere"\n')
    tab = made()
    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData("other"))
    remotes(*left)
    tab._reload_remotes_combo()

    assert tab._form_state.remote_name == "other" == tab._remote_cb.currentData()
    assert under_run(tab) == no_longer(path, "other")
    assert no_longer(path, "other") in [p.message for p in tab._run_problems(for_queue=True)]
    started = []
    tab._runner.start = lambda *a, **k: started.append(1)
    assert tab.start_run(tab._collect_run_spec()) and not started

    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData(None))      # the person picks a place
    assert under_run(tab) != no_longer(path, "other") and tab._form_state.remote_name is None


def test_a_file_that_cannot_be_read_at_the_start_chooses_no_place(remotes, made):
    path = remotes("[remote.good\n")
    tab = made()

    assert tab._form_state.remote_name == UNCHOSEN == tab._remote_cb.currentData()
    assert tab._remote_cb.currentText() == "Not chosen" and not tab._remote_params_widget.isVisibleTo(tab)
    assert under_run(tab).startswith(f"remotes.toml cannot be read, so no place is chosen under Run on: Cannot parse {path}")
    assert under_run(tab).endswith("Repair the file, or choose a place.")
    started = []
    tab._runner.start = lambda *a, **k: started.append(1)
    assert tab.start_run(tab._collect_run_spec()) and not started
    tab._reload_remotes_combo()
    assert tab._form_state.remote_name == UNCHOSEN

    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData(None))      # picking this computer is a choice
    assert "cannot be read" not in under_run(tab) and tab._form_state.remote_name is None


def test_a_repaired_file_gives_the_opening_choice(remotes, made):
    remotes("[remote.good\n")
    tab = made()
    remotes(GOOD)

    assert "cannot be read" not in under_run(tab)
    assert tab._form_state.remote_name == "good" == tab._remote_cb.currentData()
    assert tab._remote_cb.findData(UNCHOSEN) < 0


def test_no_file_at_all_opens_on_this_computer_without_a_word(remotes, made):
    tab = made()

    assert tab._form_state.remote_name is None and tab._remote_cb.currentText() == "Local"
    assert not [p for p in tab._run_problems(live=True) if p.title == "Run on Error"]


@pytest.mark.parametrize("left, said_so", [
    (None, "There is no {path} any more, so no place is chosen under Run on. Choose Local, or press Manage… to add a server."),
    ("", "{path} names no server, so no place is chosen under Run on. Choose Local, or press Manage… to add a server.")])
def test_a_file_that_goes_or_is_emptied_leaves_no_place_chosen(remotes, made, tmp_path, left, said_so):
    path = remotes("[remote.good\n")
    tab = made()
    path.unlink() if left is None else remotes(left)

    assert under_run(tab) == said_so.format(path=path)
    tab._reload_remotes_combo()
    assert tab._form_state.remote_name == UNCHOSEN and tab._remote_cb.currentText() == "Not chosen"
    assert said_so.format(path=path) in [p.message for p in tab._run_problems(for_queue=True)]
    started = []
    tab._runner.start = lambda *a, **k: started.append(1)
    tab._run()
    assert tab.start_run(tab._collect_run_spec()) and not started

    remotes(GOOD)                                                   # saved whole: now there is a server to open on
    assert "no place is chosen" not in under_run(tab) and tab._form_state.remote_name == "good"


def test_a_repaired_file_whose_only_server_is_left_out_opens_on_it(remotes, made):
    remotes("[remote.good\n")
    tab = made()
    path = remotes(BAD)
    assert under_run(tab) == said(path, "bad") and tab._form_state.remote_name == "bad"


@pytest.mark.parametrize("job", [None, "other"])
@pytest.mark.parametrize("put_back", ["queue", "resume"])
def test_a_form_put_back_after_a_job_has_no_place_chosen_again(remotes, made, job, put_back):
    remotes("[remote.good\n")
    tab = made()
    spec = {"opts": {}, "remote_name": job}
    if put_back == "queue":                                         # an edit opened and cancelled
        tab.remember_form()
        tab.hydrate_job(spec)
        tab.restore_form()
    else:                                                           # a resume that did not start
        before = tab._form_snapshot()
        tab.hydrate_job(spec)
        tab._restore_form(before)

    assert tab._form_state.remote_name == UNCHOSEN == tab._remote_cb.currentData()
    assert tab._remote_cb.currentText() == "Not chosen"
    assert under_run(tab).startswith("remotes.toml cannot be read, so no place is chosen")


def test_a_saved_job_on_a_server_added_since_the_form_was_built_says_nothing(remotes, made):
    remotes(GOOD)
    tab = made()
    remotes(GOOD, '[remote.new]\nssh_alias = "elsewhere"\n')
    assert tab.hydrate_job({"opts": {}, "remote_name": "new"}) == []
    assert tab._form_state.remote_name == "new" == tab._remote_cb.currentText()


# ── the MCP window, allwell-remote and the probe ────────────────────────────

def test_the_mcp_window_does_not_call_a_left_out_choice_unsaved(remotes, qtbot, monkeypatch):
    from agent import connecting
    from ui.mcp_window.controller import McpController

    monkeypatch.setattr(connecting, "settings_files", lambda: [])
    monkeypatch.setattr(connecting, "desktop_is_open", lambda: False)

    def opened():
        made = McpController()
        qtbot.addWidget(made.window)
        made.open()
        qtbot.waitUntil(lambda: not made._calls and not made.state.doing, timeout=10_000)
        combo = made.window.binder.widget("mcp_run_on")
        return made, [combo.itemText(i) for i in range(combo.count())], combo.currentText()

    path = remotes(CLUSTER)
    window, items, current = opened()
    assert items == ["The first saved connection (cluster, which cannot be used)", "This computer"]
    assert window.window.may_problem.text() == said(path, "cluster")

    path = remotes(GOOD, CLUSTER)
    with preferences.in_the_agents_folder():
        preferences.save(preferences.Preferences(run_on="cluster"))
    window, items, current = opened()
    assert current == "cluster (cannot be used)"
    assert window.window.may_problem.text() == said(path, "cluster")

    with preferences.in_the_agents_folder():
        preferences.save(preferences.Preferences(run_on="good"))
    window, items, current = opened()
    assert current == "good" and window.window.may_problem.text() == ""


def test_allwell_remote_does_not_say_none_is_configured(remotes, capsys):
    from scripts import allwell_remote

    path = remotes(BAD)
    assert allwell_remote.main(NO_REMOTE) == 2
    out, err = capsys.readouterr()
    assert (out, err) == ("", said(path) + "\n")

    path = remotes(BAD, GOOD)
    assert allwell_remote.main(NO_REMOTE) == 0
    out, err = capsys.readouterr()
    assert err == said(path) + "\n" and out.split()[:2] == ["good", "ssh:login"]

    remotes("")
    assert allwell_remote.main(NO_REMOTE) == 2
    assert capsys.readouterr().err.startswith("No remote hosts configured.")


def test_the_ssh_probe_does_not_say_none_is_configured(remotes, capsys):
    from scripts import ssh_command_line_probe as probe

    path = remotes(BAD)
    assert probe.main(["probe.py", "bad"]) == 2
    assert capsys.readouterr().out == said(path) + "\n"
    assert probe.main(["probe.py"]) == 2
    assert capsys.readouterr().out == f"usage: python probe.py <host>   (hosts: none can be used)\n{said(path)}\n"
    remotes("")
    assert probe.main(["probe.py"]) == 2
    assert capsys.readouterr().out == "usage: python probe.py <host>   (hosts: none configured)\n"
