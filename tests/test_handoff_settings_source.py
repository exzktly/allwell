"""The Datasets-to-Analyze hand-off says where the settings it applied came from.

A caller that made the settings itself (a sample dataset's suggested settings) passes ``settings_source``; without it
the arrival message keeps naming the dataset's ``pipeline_info.json``. Driven through a real ``DatasetsTab``, a real
``AnalyzeTab`` and the shell's own hand-off methods.
"""

from __future__ import annotations

import pytest

from tests.fixtures.zstack_plate import render_plate

_SAMPLE = "the sample “CHO nuclei”"

# Every value differs from a fresh form's, or from what the fixture below puts on the form first, so a key that never
# arrives cannot pass by already being there.
_SETTINGS = {
    "filename_schema": "experiment:channel:well:fov:timepoint", "filename_sep": "_",
    "segmentation_method": "classical_threshold", "csv_prefix": "sample_run", "workers": "3",
    "nuclear_token": "DAPI", "fluor_tokens": ["GFP"], "z_handling": "volume", "z_volume_method": "3d",
    "z_step_um": 1.5, "pixel_size_um": 0.202, "background": "none", "flatfield": "none",
    "no_tophat_fluor": True, "no_tophat_nir": True,
}


class _Notebook:
    def setCurrentIndex(self, index) -> None:
        self.index = index


@pytest.fixture
def rig(qtbot, monkeypatch, tmp_path):
    """``(datasets, analyze, root)``: the two real tabs, joined as ``AllWellApp`` joins them, and a dataset of stacks."""
    import analyze.run_footer
    from allwell import AllWellApp
    from analyze.tab import AnalyzeTab
    from datasets.tab import DatasetsTab

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    render_plate(tmp_path)
    form = AnalyzeTab()
    qtbot.addWidget(form)
    form._apply_pipeline_info({"execution_options": {"csv_prefix": "stale", "nuclear_token": "old", "workers": "1"}})
    shell = type("_Shell", (), {})()
    shell._analyze = form
    shell._nb = _Notebook()
    for name in ("_open_dataset_in_analyze", "_announce_analyze_handoff"):
        setattr(shell, name, getattr(AllWellApp, name).__get__(shell))
    datasets = DatasetsTab(on_open_in_analyze=shell._open_dataset_in_analyze)
    qtbot.addWidget(datasets)
    return datasets, form, tmp_path


def _status(form) -> str:
    return form._dashboard._status.text()


@pytest.mark.parametrize("source, said", [
    (_SAMPLE, "settings filled from the sample “CHO nuclei”"),
    ("", "settings loaded from its pipeline_info.json"),
])
def test_the_arrival_message_names_the_source_and_the_settings_reach_the_form(qtbot, rig, source, said):
    datasets, form, root = rig
    extra = {"settings_source": source} if source else {}

    datasets._open_in_analyze(str(root), {"execution_options": dict(_SETTINGS)}, **extra)

    assert _status(form) == f"Opened {root.name} — {said}."

    def arrived():  # the volume method and scale are put back when the folder's Z scan answers, on a worker
        got = form._collect_run_options()
        assert {key: got.get(key) for key in _SETTINGS} == _SETTINGS

    qtbot.waitUntil(arrived, timeout=10000)
    assert form._input_edit.text() == str(root)


def test_a_named_source_with_no_settings_still_says_they_were_not_loaded(rig):
    """The source names where settings came from; with none applied there are none to credit it with."""
    datasets, form, root = rig

    datasets._open_in_analyze(str(root), {}, settings_source=_SAMPLE)

    assert "settings NOT loaded" in _status(form)
    assert "CHO nuclei" not in _status(form)
