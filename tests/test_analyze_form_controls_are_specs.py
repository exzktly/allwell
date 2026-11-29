"""The Analyze form's converted cards are specs on a typed state (``analyze/form_controls.py``, ``form_state.py``).

Driven through the real ``AnalyzeTab``, and read at the boundary the run reads: ``_collect_run_spec().opts``, whose
keys (``raw``, ``nuclear_token``, ``fluor_tokens``, ``smfish_tokens``, ``phase_token``, ``segmentation_method``) are the
ones presets, *Copy from a run* and queued jobs serialize.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from ui.controls.binding import bound_of  # noqa: E402


@pytest.fixture
def tab(qtbot, monkeypatch):
    import analyze.run_footer
    from analyze.tab import AnalyzeTab

    monkeypatch.setattr(analyze.run_footer, "load_remotes", lambda: {})
    t = AnalyzeTab(parent=None)
    qtbot.addWidget(t)
    return t


# ── A1: the Input card ────────────────────────────────────────────────────────

def test_browse_is_a_spec_and_presses_the_pick(tab, monkeypatch):
    assert bound_of(tab._browse_btn).spec.id == "analyze_input_browse"
    pressed = []
    monkeypatch.setattr(type(tab), "_browse_input", lambda self: pressed.append(True))
    tab._browse_btn.click()
    assert pressed == [True]


def test_the_input_folder_is_state_however_the_display_was_set(tab, tmp_path):
    tab._input_edit.setText(str(tmp_path))                            # a pick, a preset, a sidecar or a queued job
    assert tab._form_state.input_dir == str(tmp_path)
    assert tab._collect_run_spec().opts["raw"] == Path(str(tmp_path))
    tab._input_edit.setText("")
    assert tab._form_state.input_dir == "" and tab._collect_run_spec().opts["raw"] == ""
