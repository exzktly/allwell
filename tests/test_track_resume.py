"""A resumed tracked run goes by whole wells, and an incremental run is never tracked (tracker row D6).

``--track`` combined with ``--incremental`` is refused by the pipeline's parser. ``resume_aware_spec`` (an unfinished
run behind the input) and the resume banner (``_resume_suspended``) both turn a spec incremental after the form's own
checks have passed, so ``analyze.run_spec._tracked_resume_by_well`` drops the incremental on a tracked run before the
run starts, on a remote host or on this computer: the wells finished here are skipped by the usual rule and every
other well is analysed again in full and tracked (on a host, after being sent whole).

The step's own per-field skip (rule 3 and rule 4 of the row) is proved in ``tests/test_track_step.py``
(``test_a_second_run_with_nothing_changed_links_nothing``,
``test_changing_one_field_s_labels_relinks_that_field_only``); a sealed well never reaching the launcher is proved in
``tests/test_track_launch.py``.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from analyze.run_spec import _tracked_resume_by_well  # noqa: E402
from services.run_spec import RunSpec  # noqa: E402
from tests._analyze_tab import tab  # noqa: E402,F401 — a fixture, used by name
from tests._remotes import add_remote  # noqa: E402
from tests._track_section import require_section  # noqa: E402

NOTE = ("[resume] A tracked run cannot add to a well part-way, so this one goes well by well: every well finished "
        "here under these settings is skipped, and every other well is sent whole, analysed again in full and "
        "tracked.\n")
LOCAL_NOTE = ("[resume] A tracked run cannot add to a well part-way, so this one goes well by well: every well finished "
              "here under these settings is skipped, and every other well is analysed again in full and tracked.\n")


def _spec(**opts) -> RunSpec:
    return RunSpec(opts={"raw": "/d", **opts})


# (1) ---------------------------------------------------------------------------------------------------------------


def test_a_tracked_remote_incremental_run_goes_by_whole_wells_with_that_note():
    spec = _spec(track="greedy", incremental=True, force=False)
    out, note = _tracked_resume_by_well(spec, object())
    assert note == NOTE
    assert out.opts == {**spec.opts, "incremental": False} and out.opts["track"] == "greedy"
    assert spec.opts["incremental"] is True, "the spec that was passed in was changed"


def test_a_tracked_local_incremental_run_goes_by_whole_wells_with_the_local_note():
    spec = _spec(track="greedy", incremental=True, force=False)
    out, note = _tracked_resume_by_well(spec, None)
    assert note == LOCAL_NOTE
    assert out.opts == {**spec.opts, "incremental": False}


@pytest.mark.parametrize("opts, remote", [
    ({"track": "", "incremental": True}, object()),          # not tracked
    ({"incremental": True}, object()),                       # no track key at all
    ({"track": "  ", "incremental": True}, object()),        # a blank one
    ({"track": "greedy", "incremental": False}, None),       # nothing to drop on this computer either
    ({"track": "greedy", "incremental": False}, object()),   # nothing to drop
])
def test_anything_else_is_returned_unchanged_with_no_note(opts, remote):
    spec = _spec(**opts)
    out, note = _tracked_resume_by_well(spec, remote)
    assert out is spec and note == ""


# (2) ---------------------------------------------------------------------------------------------------------------


@pytest.fixture
def tracked_remote_run(tab, tmp_path, monkeypatch):  # noqa: F811
    """The form set up for a tracked run on a remote, the runner replaced by a recorder of what it is handed."""
    import services.remote_config as remote_config

    require_section()          # the form's tracking checkbox ships with the Tracking feature (row J14)
    plate = tmp_path / "plate"
    plate.mkdir()
    tab._input_edit.setText(str(plate))
    add_remote(tab, "bench-box")
    tab._remote_cb.setCurrentIndex(tab._remote_cb.findData("bench-box"))
    tab._track_on_cb.setChecked(True)
    monkeypatch.setattr(remote_config, "get_remote", lambda name: remote_config.RemoteHost(name=name, ssh_alias=name))
    logged: list[str] = []
    monkeypatch.setattr(tab, "_log_line", lambda text, tag="INFO": logged.append(text))
    sent: list[dict] = []
    monkeypatch.setattr(tab, "_set_running_ui_state", lambda **_k: None)
    monkeypatch.setattr(tab._runner, "start", lambda _pipeline, opts, **_k: sent.append(dict(opts)))
    return tab, sent, logged


def test_a_resume_the_app_makes_incremental_reaches_the_runner_by_whole_wells(tracked_remote_run, monkeypatch):
    tab, sent, logged = tracked_remote_run

    def made_incremental(spec):
        return dataclasses.replace(spec, opts={**spec.opts, "incremental": True})

    monkeypatch.setattr(tab, "resume_aware_spec", made_incremental)
    assert tab.start_run(tab._collect_run_spec()) is None
    assert len(sent) == 1
    assert sent[0]["track"] == "greedy"
    assert not sent[0].get("incremental"), "the runner was handed --incremental beside --track"
    assert logged.count(NOTE) == 1


def test_the_resume_banner_reaches_the_runner_by_whole_wells(tracked_remote_run, monkeypatch):
    """``_resume_suspended`` sets ``incremental`` itself, on a spec recorded when the run began."""
    tab, sent, logged = tracked_remote_run
    offer = SimpleNamespace(spec=tab.collect_spec(), headline="suspended", title="", output_dir="")
    monkeypatch.setattr(type(tab), "_resumable", lambda self, *a, **k: offer)
    monkeypatch.setattr(type(tab), "_forget_resumable", lambda self, o: None)
    tab._resume_suspended()
    assert len(sent) == 1, logged
    assert sent[0]["track"] == "greedy" and not sent[0].get("incremental")
    # What the user is told is what runs: the headline's "computing only the missing groups" is the incremental
    # sentence, and a tracked resume is not incremental.
    from analyze.suspend import _INCREMENTAL_NOTE

    monkeypatch.setattr(type(tab), "refresh_resume_banner", lambda self: None)
    offer.headline = f"It was suspended. {_INCREMENTAL_NOTE}"
    logged.clear()
    sent.clear()
    tab._resume_suspended()
    assert len(sent) == 1
    assert logged == [f"\n[Resuming] It was suspended. {NOTE[len('[resume] '):].strip()}\n"], logged
    assert _INCREMENTAL_NOTE not in logged[0]


def test_the_resume_banner_does_not_fill_the_form_incremental_beside_tracking(tracked_remote_run, monkeypatch):
    tab, sent, logged = tracked_remote_run
    offer = SimpleNamespace(spec=tab.collect_spec(), headline="suspended", title="", output_dir="")
    monkeypatch.setattr(type(tab), "_resumable", lambda self, *a, **k: offer)
    monkeypatch.setattr(type(tab), "_forget_resumable", lambda self, o: None)
    shown: list[dict] = []
    monkeypatch.setattr(type(tab), "_show_resumed_settings", lambda self, spec: shown.append(dict(spec.opts)) or [])
    tab._resume_suspended()
    assert len(shown) == 1 and shown[0]["track"] == "greedy"
    assert not shown[0].get("incremental"), "the form was filled with Incremental ticked beside Track cells"


def test_an_unfinished_run_behind_a_tracked_input_is_not_made_incremental_and_the_log_says_so(
        tracked_remote_run, monkeypatch):
    tab, sent, logged = tracked_remote_run
    monkeypatch.setattr(type(tab), "_input_has_unfinished_work", lambda self, raw: "an unfinished run")
    monkeypatch.setattr(type(tab), "_unfinished_output_dirs", lambda self, raw: [])
    spec = tab._collect_run_spec()
    out = tab.resume_aware_spec(spec)
    assert not out.opts.get("incremental")
    assert logged == ["[resume] This input has an unfinished run behind it. " + NOTE[len("[resume] "):]], logged
    assert not any("processing incrementally" in line for line in logged)


def test_an_untracked_resume_stays_incremental(tracked_remote_run, monkeypatch):
    tab, sent, logged = tracked_remote_run
    tab._track_on_cb.setChecked(False)
    monkeypatch.setattr(tab, "resume_aware_spec",
                        lambda spec: dataclasses.replace(spec, opts={**spec.opts, "incremental": True}))
    assert tab.start_run(tab._collect_run_spec()) is None
    assert sent[0]["incremental"] is True and NOTE not in logged
