"""Sample Data's main buttons, through the real ``DatasetsTab`` constructor, into a real Analyze form.

The Datasets pane is built as ``allwell.py`` builds it (``DatasetsTab(on_open_in_analyze=…)``), joined to a real
``AnalyzeTab`` through the shell's own hand-off methods (the shape of ``tests/test_handoff_settings_source.py``).
Each card's main button is pressed as a person presses it; the run options the Analyze form then collects must
hold the sample's suggested settings key by key, its input must be the sample's folder, and the arrival message
must name the sample, never ``pipeline_info.json``.

No network: ``util.public_data.fetch`` is faked, and CHO's and BBBC050's prepare steps are faked by a stand-in
that draws the test suite's own small plate (``tests/fixtures/zstack_plate.py``). The synthetic plate is drawn by
the app's real renderer. Each sample's settings are the catalogue's ``preset``; until a sample has one (tracker row
D7), the settings of the architecture review's §3 stand in, so the route is held either way.
"""
from __future__ import annotations

import dataclasses

import pytest

from datasets.demo_data import catalogue, demo_data_compute
from datasets.demo_data.check_compute import write_answer_key
from tests.fixtures.zstack_plate import render_plate
from util import public_data
from tests.test_demo_page_buttons import for_every_ctc_sample
from util.public_archives import ARCHIVES

_COMMON = {"filename_schema": "experiment:channel:well:fov:timepoint", "filename_sep": "_",
           "segmentation_method": "classical_threshold", "csv_prefix": "measurements", "workers": "2"}
#: Stand-ins for the presets row D7 measures (architecture review §3). Every value differs from what the fixture
#: puts on the form first, so a key that never arrives cannot pass by already being there.
_STAND_IN = {
    "synthetic": {**_COMMON, "nuclear_token": "DAPI", "fluor_tokens": ["GFP"], "z_handling": "max",
                  "background": "none", "flatfield": "none", "no_tophat_fluor": True, "no_tophat_nir": True},
    "cho": {**_COMMON, "nuclear_token": "nuc", "fluor_tokens": ["nuc"], "z_handling": "volume",
            "z_volume_method": "3d", "z_step_um": 1.0, "pixel_size_um": 0.202},
    "bbbc050": {**_COMMON, "nuclear_token": "nuc", "fluor_tokens": ["nuc"], "z_handling": "volume"},
}


class _Notebook:
    def setCurrentIndex(self, index) -> None:
        self.index = index


def _fake_fetch(name, *, dest_dir, progress=None, cancelled=None, **_kw):
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / ARCHIVES[name].filename
    path.write_bytes(b"archive")
    return path


def _fake_prepare(archive, dest, *converters, log=None, cancelled=None):
    """What a prepare step leaves: a dataset of stacks, and its answer key written last."""
    render_plate(dest)
    write_answer_key(dest, sample=dest.name, expected=None)
    return dest


@pytest.fixture
def rig(qtbot, monkeypatch):
    """``(datasets, form, shell)``: the two real panes joined as ``AllWellApp`` joins them, with the network and
    the conversions faked and each sample given its settings."""
    import analyze.run_footer
    from allwell import AllWellApp
    from analyze.tab import AnalyzeTab
    from datasets.tab import DatasetsTab

    monkeypatch.delenv("ALLWELL_PUBLIC_DATA_DIR", raising=False)
    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    monkeypatch.setattr(public_data, "fetch", _fake_fetch)
    monkeypatch.setattr(demo_data_compute, "prepare_ctc", for_every_ctc_sample(_fake_prepare))
    monkeypatch.setattr(demo_data_compute, "prepare_bbbc050", _fake_prepare)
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
    for name in ("_open_dataset_in_analyze", "_announce_analyze_handoff"):
        setattr(shell, name, getattr(AllWellApp, name).__get__(shell))
    datasets = DatasetsTab(on_open_in_analyze=shell._open_dataset_in_analyze)
    qtbot.addWidget(datasets)
    yield datasets, form, shell
    datasets.shutdown()


def _press_and_wait(qtbot, controller, card) -> None:
    card.main.click()
    assert controller._worker is not None, "the button started nothing"
    qtbot.waitUntil(lambda: controller._worker is None, timeout=60_000)


def _norm(value):
    """The form reads every field back as text and an unset one as ``""``, while a preset holds typed values and
    ``None``: bring both to one form so only a different *value* differs (``"10.0"`` and ``10.0`` are the same
    setting; ``"10.0"`` and ``20.0`` are not)."""
    if value is None or value == "" or value is False:
        return ""                      # unset: an unticked flag puts nothing on the command line, as an empty field does
    if value is True:
        return True
    if isinstance(value, (list, tuple)):
        return [_norm(v) for v in value]
    try:
        return float(value)
    except (TypeError, ValueError):
        return value


_TRACKING_KEYS = ("track", "track_interval_min", "track_model", "track_no_drift")


def _form_keys(settings: dict) -> dict:
    """The settings the Analyze form can hold: a build without the Tracking feature has no tracking controls, so the
    preset's tracking keys reach nothing there (Analyze refuses a tracked run with its own reason)."""
    try:
        import analyze.tracking_section  # noqa: F401
    except ImportError:
        return {key: value for key, value in settings.items() if key not in _TRACKING_KEYS}
    return settings


def _arrived(qtbot, form, settings: dict) -> None:
    settings = _form_keys(settings)
    def check():   # a whole-volume restore is put back when the folder's Z scan answers, on a worker
        got = form._collect_run_options()
        assert {key: _norm(got.get(key)) for key in settings} == {key: _norm(v) for key, v in settings.items()}
    qtbot.waitUntil(check, timeout=15_000)


@pytest.mark.parametrize("sample_id", [s.id for s in catalogue.CATALOGUE])
def test_the_main_button_fills_analyze_with_the_samples_settings(qtbot, rig, sample_id):
    datasets, form, shell = rig
    assert datasets.tool_names()[0] == "Sample Data"
    assert datasets.current_tool_name() == "Sample Data"          # the first page a fresh Datasets pane shows
    controller = datasets._controllers["demo_data"]
    card = controller.page.cards[sample_id]
    sample = catalogue.entry(sample_id)
    settings = sample.preset["execution_options"]
    folder = controller.samples_root() / sample_id

    _press_and_wait(qtbot, controller, card)

    assert shell._nb.index == 1                                    # moved to the Analyze pane
    assert form._input_edit.text() == str(folder)
    assert form._dashboard._status.text() == (
        f"Opened {sample_id} — settings filled from the sample “{sample.title}”.")
    _arrived(qtbot, form, settings)

    # Once ready, the same button hands it over again, with nothing downloaded or drawn a second time.
    form._apply_pipeline_info({"execution_options": {"csv_prefix": "stale", "nuclear_token": "old"}})
    shell._nb.index = 0
    assert card.main.text() == "Analyze with suggested settings"
    card.main.click()
    assert controller._worker is None
    assert shell._nb.index == 1
    _arrived(qtbot, form, settings)


def test_a_sample_whose_settings_track_says_what_analyze_says_stops_tracking_here(qtbot, monkeypatch):
    """The pane passes Analyze's own check into the page (ruling S3): on a form that has not set up local tracking, the
    card says so, in Analyze's words, before anything runs."""
    import analyze.run_footer
    from analyze.tab import AnalyzeTab
    UNSET_PROBLEM = pytest.importorskip(
        "analyze.tracking_section", reason="the Tracking feature is not in this build").UNSET_PROBLEM
    from datasets.tab import DatasetsTab

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    monkeypatch.setattr(catalogue, "CATALOGUE", tuple(
        dataclasses.replace(s, preset={"execution_options": {**_STAND_IN[s.id], "track": "greedy"}})
        if s.id == "cho" else s for s in catalogue.CATALOGUE))
    form = AnalyzeTab()
    qtbot.addWidget(form)
    form._form_state.track_local = "unset"
    datasets = DatasetsTab(analyze_controller=form)
    qtbot.addWidget(datasets)
    try:
        cards = datasets._controllers["demo_data"].page.cards
        assert cards["cho"].note.text() == (
            f"Its suggested settings track cells, which needs Trackastra on this computer. {UNSET_PROBLEM}")
        assert cards["synthetic"].note.text() == ""
    finally:
        datasets.shutdown()
