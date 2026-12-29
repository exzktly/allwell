"""The entry points into Sample Data outside its page, and Analyze's "Filled from the sample" strip (tracker row D10).

The real ``DatasetsTab`` and ``AnalyzeTab``, joined by the shell's own hand-off methods as ``AllWellApp`` joins them
(``tests/test_demo_handoff.py``'s shape), with the network and the conversions faked. Each sample's settings are the
catalogue's ``preset``; until a sample has one (tracker row D7), the stand-ins of that file are injected.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMenu, QScrollArea, QToolButton

from analyze.domain.job_edit import _opts_as_pinfo_keys
from datasets.demo_data import catalogue
from datasets.demo_data.check_compute import write_answer_key
from tests.fixtures.zstack_plate import render_plate
from tests.test_demo_presets import _stacks
from tests.test_demo_handoff import _STAND_IN, _Notebook, _fake_fetch, _form_keys
from util import public_data

SAMPLES = [s.id for s in catalogue.CATALOGUE]
DOWNLOADED = [s.id for s in catalogue.CATALOGUE if s.archive]


@pytest.fixture
def rig(qtbot, monkeypatch, tmp_path):
    """``(datasets, form, shell)``, with each sample given its settings and the pane reveals counted."""
    import analyze.run_footer
    from allwell import AllWellApp
    from analyze.tab import AnalyzeTab
    from datasets.tab import DatasetsTab

    monkeypatch.delenv("ALLWELL_PUBLIC_DATA_DIR", raising=False)
    from datasets.demo_data import controller as demo_controller

    monkeypatch.setattr(demo_controller, "default_samples_root", lambda: tmp_path / "samples")
    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    monkeypatch.setattr(public_data, "fetch", _fake_fetch)
    monkeypatch.setattr(catalogue, "CATALOGUE", tuple(
        dataclasses.replace(s, preset=s.preset or {"execution_options": dict(_STAND_IN[s.id])})
        for s in catalogue.CATALOGUE))
    form = AnalyzeTab()
    qtbot.addWidget(form)
    form._apply_pipeline_info({"execution_options": {"csv_prefix": "stale", "nuclear_token": "old", "workers": "1",
                                                     "fluor_tokens": ["old"]}})
    shell = type("_Shell", (), {})()
    shell._analyze = form
    shell._nb = _Notebook()
    shell._nb.index = 0
    shell.reveals = []
    for name in ("_open_dataset_in_analyze", "_announce_analyze_handoff"):
        setattr(shell, name, getattr(AllWellApp, name).__get__(shell))
    datasets = DatasetsTab(on_open_in_analyze=shell._open_dataset_in_analyze, analyze_controller=form,
                           on_reveal_datasets=lambda: shell.reveals.append(True) or True)
    qtbot.addWidget(datasets)
    yield datasets, form, shell
    datasets.shutdown()


def _prepare(datasets, sample_id) -> str:
    """Leave *sample_id* prepared on disk, as a finished download does: a dataset and its answer key."""
    folder = datasets._controllers["demo_data"].samples_root() / sample_id
    holds = catalogue.entry(sample_id).holds
    if holds is not None and holds.z_planes == 1:   # a 2-D sample's frames are single planes, and its settings say so
        _stacks(folder, holds.channels, ("f0", "f1"), depth=1)
    else:
        render_plate(folder, z_step_um=1.0)          # the CHO settings' Z step: the record states it too
    write_answer_key(folder, sample=sample_id, expected=None)
    return str(folder)


def _pin_stand_in(datasets, sample_id) -> None:
    """Give the card *sample_id* the stand-in settings, whatever the catalogue's say: a case that turns on a Z step
    stated equal to the record's needs one that is stated."""
    controller = datasets._controllers["demo_data"]
    controller._by_id[sample_id] = dataclasses.replace(
        controller._by_id[sample_id], preset={"execution_options": dict(_STAND_IN[sample_id])})


def _reads(got, wanted) -> bool:
    """Whether the collected option *got* is the setting *wanted*: numbers come back as text, blanks as ``None``."""
    if isinstance(wanted, bool) or isinstance(got, bool):
        return bool(got) == bool(wanted)
    got, wanted = ("" if got is None else got), ("" if wanted is None else wanted)
    try:
        return float(got) == float(wanted)
    except (TypeError, ValueError):
        return got == wanted


def _root_menu(form) -> QMenu:
    button = form.findChild(QToolButton, "QueuedOutputButton")
    assert button is not None
    menu = button.menu()
    menu.aboutToShow.emit()
    return menu


def _submenus(menu) -> dict[str, QMenu]:
    return {a.text(): a.menu() for a in menu.actions() if a.menu() is not None}


def _pick(form, label_start: str) -> None:
    sub = _submenus(_root_menu(form))["Sample dataset"]
    [action] = [a for a in sub.actions() if a.text().startswith(label_start)]
    action.trigger()


def _settings(sample_id) -> dict:
    return _form_keys(catalogue.entry(sample_id).preset["execution_options"])


def _lead(form) -> str:
    return form._sample_strip.lead()


def _settled(qtbot, form) -> None:
    qtbot.waitUntil(lambda: form._sample_strip.action_button().isEnabled(), timeout=15_000)


def _handed_over(qtbot, rig, sample_id) -> str:
    datasets, form, shell = rig
    folder = _prepare(datasets, sample_id)
    _pick(form, catalogue.entry(sample_id).title)
    assert shell._nb.index == 1
    return folder


# ── Analyze ▸ Browse arrow ▸ Sample dataset ──────────────────────────────────
def test_the_arrow_offers_samples_above_the_queue_one_entry_each(qtbot, rig):
    datasets, form, _shell = rig
    _prepare(datasets, "cho")
    menu = _root_menu(form)
    assert [a.text() for a in menu.actions()] == ["Sample dataset", "Output of a queued job"]
    state = {s.id: "not downloaded" if s.archive else "not made yet" for s in catalogue.CATALOGUE}
    state["cho"] = "ready"
    assert [a.text() for a in _submenus(menu)["Sample dataset"].actions()] == [
        f"{s.title} — {state[s.id]}" for s in catalogue.CATALOGUE]
    assert [a.text() for a in _submenus(menu)["Output of a queued job"].actions()] == [
        "No queued job writes a dataset yet"]
    # A second opening lists the same, once each.
    assert [a.text() for a in _root_menu(form).actions()] == ["Sample dataset", "Output of a queued job"]


def test_the_samples_are_a_submenu_even_with_no_queue_list(qtbot):
    from analyze.tab import AnalyzeTab

    form = AnalyzeTab()
    qtbot.addWidget(form)
    form.offer_sample_datasets("Sample dataset", lambda: [("s", "Plate")], lambda _k: None, "none", "tip")
    assert [a.text() for a in _submenus(_root_menu(form))["Sample dataset"].actions()] == ["Plate"]


def test_a_queued_job_is_still_picked_through_its_submenu(qtbot, monkeypatch):
    from analyze.tab import AnalyzeTab

    form = AnalyzeTab()
    qtbot.addWidget(form)
    chosen: list[tuple[str, str]] = []
    form.offer_sample_datasets("Sample dataset", lambda: [("s", "Plate")], lambda k: chosen.append(("sample", k)),
                               "none", "tip")
    form.offer_queued_outputs("Output of a queued job", lambda: [("j", "Job")], lambda k: chosen.append(("job", k)),
                              "none", "tip")
    subs = _submenus(_root_menu(form))
    subs["Output of a queued job"].actions()[0].trigger()
    subs["Sample dataset"].actions()[0].trigger()
    assert chosen == [("job", "j"), ("sample", "s")]


@pytest.mark.parametrize("sample_id", SAMPLES)
def test_a_prepared_sample_is_handed_to_analyze_with_its_settings(qtbot, rig, sample_id):
    datasets, form, shell = rig
    folder = _handed_over(qtbot, rig, sample_id)
    sample = catalogue.entry(sample_id)

    assert shell.reveals == []                                     # nothing sent the user to Datasets
    assert form._input_edit.text() == folder
    assert form._dashboard._status.text() == (
        f"Opened {sample_id} — settings filled from the sample “{sample.title}”.")
    _settled(qtbot, form)
    got = _opts_as_pinfo_keys(form._collect_run_options())
    wanted = _settings(sample_id)
    record_states = {"z_step_um"}                                   # held as an empty box: the record's own value
    assert {k: (got.get(k), v) for k, v in wanted.items() if k not in record_states and not _reads(got.get(k), v)} == {}
    assert _lead(form) == f"Filled from the sample “{sample.title}”."
    assert form._sample_strip.action_button().text() == "Reset to sample"


@pytest.mark.parametrize("sample_id", SAMPLES)
def test_no_setting_reads_as_changed_after_the_hand_off_or_a_reset(qtbot, rig, sample_id):
    """On the catalogue's own measured settings: a number the form reads back as text is not a change."""
    _handed_over(qtbot, rig, sample_id)
    _datasets, form, _shell = rig
    _settled(qtbot, form)
    whole = f"Filled from the sample “{catalogue.entry(sample_id).title}”."
    qtbot.wait(700)                                                # a few re-reads of the form
    assert (_lead(form), form._sample_changes()) == (whole, 0)

    form._csv_prefix_edit.setText("mine")
    qtbot.waitUntil(lambda: _lead(form).endswith("with 1 setting changed."))
    form._sample_strip.action_button().click()
    qtbot.wait(700)
    assert (_lead(form), form._sample_changes()) == (whole, 0)


def test_a_re_ticked_detection_box_is_a_change_and_reset_unticks_it(qtbot, rig):
    _handed_over(qtbot, rig, "synthetic")
    _datasets, form, _shell = rig
    _settled(qtbot, form)
    assert not form._auto_detect_cb.isChecked()                    # the hand-off unticks it
    form._auto_detect_cb.setChecked(True)
    qtbot.waitUntil(lambda: _lead(form).endswith("with 1 setting changed."))
    form._sample_strip.action_button().click()
    assert not form._auto_detect_cb.isChecked()
    assert _lead(form) == f"Filled from the sample “{catalogue.entry('synthetic').title}”."


def test_the_strip_reads_a_stated_number_and_its_text_as_one_setting():
    from analyze.domain.run_options import same_setting as same

    assert same("10.0", 10.0) and same("", None) and same(None, False) and same(["0"], [0.0])
    assert not same("10.0", 20.0) and not same("", 0) and not same("0", True)


@pytest.mark.parametrize("sample_id", DOWNLOADED)
def test_an_unprepared_sample_opens_its_card(qtbot, rig, sample_id):
    datasets, form, shell = rig
    datasets.show_tool("Automation")
    datasets.resize(700, 260)
    datasets.show()
    qtbot.wait(50)

    _pick(form, catalogue.entry(sample_id).title)

    assert shell.reveals == [True]
    assert datasets.current_tool_name() == "Sample Data"
    card = datasets._controllers["demo_data"].page.cards[sample_id]
    area = card.parentWidget()
    while not isinstance(area, QScrollArea):
        area = area.parentWidget()

    def in_view():
        bar = area.verticalScrollBar()
        assert bar.maximum() > 0
        assert bar.value() == min(card.mapTo(area.widget(), card.rect().topLeft()).y(), bar.maximum())
    qtbot.waitUntil(in_view, timeout=5_000)
    assert shell._nb.index == 0 and form._input_edit.text() == ""   # nothing reached Analyze


def test_the_cards_own_button_shows_the_strip_too(qtbot, rig):
    datasets, form, _shell = rig
    _prepare(datasets, "cho")
    controller = datasets._controllers["demo_data"]
    controller.refresh()
    controller.page.cards["cho"].main.click()
    assert _lead(form) == f"Filled from the sample “{catalogue.entry('cho').title}”."


def test_a_sample_with_no_settings_shows_no_strip(qtbot, rig, monkeypatch):
    datasets, form, _shell = rig
    _prepare(datasets, "synthetic")
    datasets._controllers["demo_data"]._by_id["synthetic"] = dataclasses.replace(
        catalogue.entry("synthetic"), preset=None)
    datasets._controllers["demo_data"].hand_off("synthetic")
    assert form._sample_strip is None


# ── the strip ────────────────────────────────────────────────────────────────
def test_the_strip_counts_nothing_until_the_z_scan_has_answered(qtbot, rig):
    """CHO's volume settings are put back when the folder's Z scan answers: a baseline read before that would count
    the scan's own emptying of the Z step box as the reader's change."""
    _pin_stand_in(rig[0], "cho")
    _handed_over(qtbot, rig, "cho")
    _datasets, form, _shell = rig
    assert not form._sample_strip.action_button().isEnabled()
    form._csv_prefix_edit.setText("early")
    assert _lead(form) == f"Filled from the sample “{catalogue.entry('cho').title}”."
    form._csv_prefix_edit.setText("measurements")
    _settled(qtbot, form)
    qtbot.wait(700)
    assert _lead(form) == f"Filled from the sample “{catalogue.entry('cho').title}”."


def test_the_count_follows_edits_and_reset_puts_the_sample_back(qtbot, rig):
    _handed_over(qtbot, rig, "cho")
    _datasets, form, _shell = rig
    _settled(qtbot, form)
    title = catalogue.entry("cho").title
    before = form._collect_run_options()

    form._csv_prefix_edit.setText("mine")                           # one of the sample's settings
    qtbot.waitUntil(lambda: _lead(form) == f"Filled from the sample “{title}”, with 1 setting changed.")
    form._qc_min_area_edit.setText("12")                            # not one of them
    qtbot.waitUntil(lambda: _lead(form) == f"Filled from the sample “{title}”, with 2 settings changed.")

    form._sample_strip.action_button().click()

    assert form._csv_prefix_edit.text() == "measurements" and form._qc_min_area_edit.text() == before["qc_min_area"]
    assert _lead(form) == f"Filled from the sample “{title}”."
    after = form._collect_run_options()
    assert {k: (before[k], after[k]) for k in before if before[k] != after[k]} == {}


def test_typing_the_value_the_record_states_is_not_a_change(qtbot, rig):
    _pin_stand_in(rig[0], "cho")
    _handed_over(qtbot, rig, "cho")
    _datasets, form, _shell = rig
    _settled(qtbot, form)
    form._z_step_um_edit.setText("1.0")
    qtbot.wait(700)
    assert _lead(form) == f"Filled from the sample “{catalogue.entry('cho').title}”."
    form._z_step_um_edit.setText("2.0")
    qtbot.waitUntil(lambda: _lead(form).endswith("with 1 setting changed."))


def test_the_strip_goes_when_another_dataset_is_loaded(qtbot, rig, tmp_path):
    folder = _handed_over(qtbot, rig, "cho")
    _datasets, form, shell = rig
    _settled(qtbot, form)

    other = tmp_path / "other"
    render_plate(other)
    shell._open_dataset_in_analyze(other)                           # another tool's hand-off
    assert form._sample_strip.isHidden()
    assert not form._sample_timer.isActive()

    shell._open_dataset_in_analyze(Path(folder))                    # the same folder again is not a sample hand-off
    assert form._sample_strip.isHidden()


def test_a_tracking_sample_says_before_the_run_that_it_needs_trackastra(qtbot, rig, monkeypatch):
    UNSET = pytest.importorskip("analyze.tracking_section", reason="the Tracking feature is not in this build").UNSET_PROBLEM
    datasets, form, _shell = rig
    monkeypatch.setattr(catalogue, "CATALOGUE", tuple(
        dataclasses.replace(s, preset={"execution_options": {**s.preset["execution_options"], "track": "greedy"}})
        if s.id == "cho" else s for s in catalogue.CATALOGUE))
    form._form_state.track_local = "unset"
    _prepare(datasets, "cho")
    datasets._open_sample_in_analyze(str(datasets._controllers["demo_data"].samples_root() / "cho"),
                                     catalogue.entry("cho").preset, settings_source="the sample")
    strip = form._sample_strip
    note = f"Its settings track cells, which needs Trackastra on this computer. {UNSET}"
    assert form._form_state.track_on                                 # tracking stays on (ruling S3)
    assert strip.text() == f"You can change any setting before you run. {note}"
    assert strip.severity() == "attention"
    assert form._tracking_validation_error(check_input=False) == UNSET      # the refusal still applies

    form._form_state.track_local = "ready"
    form._form_state.track_local_result = type("_Ok", (), {"problem_for": lambda *a, **k: None})()
    qtbot.waitUntil(lambda: strip.text() == "You can change any setting before you run.")
    assert strip.severity() == "information"

    form._form_state.track_local = "unset"
    form._form_state.track_on = False
    form._update_sample_strip()
    assert strip.text() == "You can change any setting before you run."
    form._form_state.track_on = True
    monkeypatch.setattr(form, "_local_tracking_problem", None)      # a build without Tracking
    form._update_sample_strip()
    assert strip.text().endswith("which this build of All-Well cannot do on this computer.")


def test_a_sample_that_does_not_track_says_nothing_of_tracking(qtbot, rig):
    _handed_over(qtbot, rig, "synthetic")
    _datasets, form, _shell = rig
    form._form_state.track_local = "unset"
    form._form_state.track_on = True                                # the reader's own tick, not the sample's
    form._update_sample_strip()
    assert form._sample_strip.text() == "You can change any setting before you run."


def test_the_strip_fits_a_phone(qtbot, rig, monkeypatch):
    from core import phone_layout
    from tests._layout_checks import clipped_text
    from ui import theme

    monkeypatch.setattr(phone_layout, "is_on", lambda: True)
    _handed_over(qtbot, rig, "cho")
    _datasets, form, _shell = rig
    _settled(qtbot, form)
    form._csv_prefix_edit.setText("mine")
    form.setStyleSheet(theme.qss())
    form.resize(432, 818)
    form.show()
    qtbot.waitUntil(lambda: _lead(form).endswith("with 1 setting changed."))
    qtbot.wait(100)
    strip = form._sample_strip
    assert strip.minimumSizeHint().width() <= 360, strip.minimumSizeHint().width()
    assert strip.width() <= 432
    assert strip.height() >= strip.heightForWidth(strip.width())
    assert [f for f in clipped_text(strip)] == []
    button = strip.action_button()
    assert button.width() >= button.sizeHint().width()


# ── the rail dataset menu ────────────────────────────────────────────────────
def test_the_dataset_menu_offers_sample_datasets_under_open(qtbot):
    from types import SimpleNamespace

    from review.core import app_shell_view
    from review.core.widget_registry import WidgetRegistry

    registry = WidgetRegistry()
    win = SimpleNamespace(_ctx=None, _browse=lambda: None)
    menu = QMenu()
    app_shell_view._fill_dataset_menu(win, menu)
    assert "Sample datasets…" not in [a.text() for a in menu.actions()]     # a window without the Datasets pane

    shown: list[bool] = []
    registry.register(app_shell_view.SAMPLE_DATASETS_KEY, lambda: shown.append(True))
    win._ctx = SimpleNamespace(widgets=registry)
    menu = QMenu()
    app_shell_view._add_sample_datasets(win, menu)
    [action] = menu.actions()
    assert action.text() == "Sample datasets…"
    action.trigger()
    assert shown == [True]


@pytest.mark.slow
def test_the_apps_dataset_menu_opens_sample_data(qtbot):
    from allwell import AllWellApp

    app = AllWellApp()
    qtbot.addWidget(app)
    app._datasets.show_tool("Automation")
    app._nb.setCurrentIndex(0)
    menu = app._review._dataset_menu
    menu.aboutToShow.emit()
    labels = [a.text() for a in menu.actions()]
    assert labels[:2] == ["Open…", "Sample datasets…"]
    menu.actions()[1].trigger()
    assert app._nb.currentIndex() == 2
    assert app._datasets.current_tool_name() == "Sample Data"


def test_the_arrow_s_tooltip_names_both_lists_whichever_is_offered_last(qtbot):
    """The queue's offer, made after the samples', once overwrote the tooltip that names both lists."""
    import types

    from analyze.run_spec import AnalyzeRunMixin

    for order in (("sample", "queue"), ("queue", "sample")):
        parent = QToolButton()
        qtbot.addWidget(parent)
        button = QToolButton(parent)
        host = types.SimpleNamespace(_browse_lists=[], _browse_menu=(button, QMenu(button)),
                                     _browse_btn=QToolButton(parent))
        for which in order:
            AnalyzeRunMixin._offer_browse_list(host, which, list, print, "", f"{which} tip", submenu=which == "sample")
        assert button.toolTip() == "sample tip", order


def test_the_cho_card_asks_about_cho_s_own_tracking_settings_not_the_form_s(qtbot, rig):
    """This computer has the 2-D model and not the 3-D one; the form holds 2-D settings (greedy, ``general_2d``, a maximum
    projection) and CHO's settings link a whole volume with ``ctc``. The CHO card names the missing volume model, through the
    real Datasets tab and Analyze's own check. Wrong implementation: asking about the form's settings, which can track, so the
    card says nothing and the run is then refused (WEEKLY_REVIEW_DEC26_TRACKER.md S4)."""
    pytest.importorskip("analyze.tracking_section", reason="the Tracking feature is not in this build")
    from services.tracking_env import LocalTracking

    datasets, form, _shell = rig
    state = form._form_state
    state.track_local = "ready"
    state.track_local_result = LocalTracking(python="3.10.14", weights={"general_2d": True, "ctc": False},
                                             self_test="passed")
    state.track_mode, state.track_model = "greedy", "general_2d"
    assert form._local_tracking_problem() is None                       # the form's own settings can track
    cho = next(s for s in catalogue.CATALOGUE if s.id == "cho")
    said = form._local_tracking_problem(cho.preset["execution_options"])
    assert said, "CHO's whole-volume settings need the 3-D model this computer lacks"
    ctrl = datasets._controllers["demo_data"]
    ctrl.refresh()
    assert said in ctrl.page.cards["cho"].note.text()
