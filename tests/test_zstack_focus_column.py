"""The per-cell focus column is kept under every Z handling and says what it was measured on.

Measured: on a max or mean projection the column still orders cells sharp to soft, but on another scale
than on a plane (in-focus cells read about 0.5 to 0.8 of the plane value under max, 0.3 to 0.75 under mean), so a cut
set on a plane run misjudges a projection run. Review therefore labels the column with the Z setting the dataset's own
``z`` record names (never the one an Analyze form currently shows), and Analyze fills the remembered cut in only while
the Z card reads as it did when the cut was set.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pipeline.field_quality_record import FOCUS_COLUMN
from pipeline.zstack_record import FOCUS_CUT_STAMP_KEY
from review.data.focus_gate import (
    focus_effect_text, focus_label, focus_measured_on, focus_status, recorded_cut_note, well_focus_distribution,
)
from review.domain.qc_params import QCParams
from tests._analyze_tab import tab  # noqa: F401
from tests._real_state import app_state, real, viewer_ctx
from review.core.dataset_state import DatasetState
from review.core.qc_state import QcState
from review.features.image_browser.playground.state import PlaygroundState


def _frame(values):
    df = pd.DataFrame({"nucleus_id": list(range(1, len(values) + 1)), "area_px": [100] * len(values)})
    df[FOCUS_COLUMN] = [np.nan if v is None else v for v in values]
    return df


class _Ctx:
    def __init__(self, info, params, cache=None):
        cache = cache if cache is not None else {"A01": _frame([0.30, 0.02, 0.25])}
        self.state = app_state(dataset=real(DatasetState, cache=cache, well_paths=dict.fromkeys(cache),
                                            pipeline_info=info),
                               qc=real(QcState, params=params))


def _z(handling, depth=5, **more):
    return {"z": {"handling": handling, "planes_total": depth, **more}}


CUT = QCParams(focus_min=0.10)
SHARP = [0.30, 0.40, 0.25]            # nothing below the 0.1 cut


# ── Review: every stack handling is named, nothing else is ──────────────────

@pytest.mark.parametrize("info, words", [
    (_z("max"), "on the max projection"),
    (_z("mean"), "on the mean projection"),
    (_z("best_focus"), "on the best-focus plane"),
    (_z("plane", plane_index=2), "on plane 3"),
    (_z("max", range_index=[2, 8]), "on the max projection of planes 3 to 9"),
])
def test_every_stack_handling_is_named(info, words):
    """Excludes naming only the projections, and a plane named by its index instead of its number."""
    ctx = _Ctx(info, CUT)
    assert focus_measured_on(ctx) == words
    assert focus_label(ctx) == f"Focus ({words})"
    assert focus_status(ctx)[0] == f"Focus ({words}): 1 cell of 3 read below 0.1."


@pytest.mark.parametrize("info", [_z(None), {}, {"z": {"handling": "max", "planes_total": 1}},
                                  {"z": {"handling": "plane", "plane_index": 0, "planes_total": 1}},
                                  {"z": {"handling": "max"}}])
def test_a_dataset_with_no_stack_or_no_record_is_unlabelled(info):
    ctx = _Ctx(info, CUT)
    assert focus_measured_on(ctx) == ""
    assert focus_label(ctx) == "Focus"
    assert focus_status(ctx)[0] == "1 cell of 3 read below 0.1."
    assert focus_status(ctx)[0] == focus_status(_Ctx({}, CUT))[0]


def test_the_no_threshold_sentence_is_qualified():
    text = focus_status(_Ctx(_z("max"), QCParams()))[0]
    assert text.startswith("Focus (on the max projection) measured for 3 cells. No threshold set")


def test_the_at_or_above_sentence_is_qualified():
    """The branch where nothing is below the cut. Removing ``_qualified`` from it reads as an unqualified sentence."""
    cache = {"A01": _frame(SHARP)}
    assert focus_status(_Ctx(_z("mean"), CUT, cache))[0] == \
        "Focus (on the mean projection): All 3 cells measured are at or above 0.1."
    assert focus_status(_Ctx(_z("plane", plane_index=0), CUT, cache))[0] == \
        "Focus (on plane 1): All 3 cells measured are at or above 0.1."
    assert focus_status(_Ctx({}, CUT, cache))[0] == "All 3 cells measured are at or above 0.1."


def test_the_effect_line_and_the_recorded_cut_note_are_qualified():
    on = QCParams(focus_min=0.10, exclude_soft_cells=True)
    ctx = _Ctx({**_z("max"), "qc_options": {"focus_min": 0.08}}, on)
    assert focus_effect_text(ctx) == "Focus (on the max projection): Currently excluding 1 cell across the plate."
    assert recorded_cut_note(ctx) == "Yours, not the run's: this dataset's run recorded 0.08, set on the max projection."
    plain = _Ctx({"qc_options": {"focus_min": 0.08}}, on)
    assert focus_effect_text(plain) == "Currently excluding 1 cell across the plate."
    assert recorded_cut_note(plain) == "Yours, not the run's: this dataset's run recorded 0.08."


def test_the_distribution_names_what_it_was_measured_on():
    dist = well_focus_distribution(_Ctx(_z("mean"), CUT), "A01")
    assert dist.subject.endswith("focus on the mean projection")
    assert "focus on" not in well_focus_distribution(_Ctx({}, CUT), "A01").subject


def test_the_track_inspector_names_what_edge_focus_was_measured_on():
    pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")
    from review.features.tracking import inspector_compute as ic

    row = {"qc_edge_focus": 0.31}
    label = focus_label(_Ctx(_z("best_focus"), CUT), "Edge focus")
    assert label == "Edge focus (on the best-focus plane)"
    shown, _ = ic.measures_of(row, None, label)
    assert [m.name for m in shown] == ["Edge focus (on the best-focus plane)"]
    assert [m.name for m in ic.measures_of(row)[0]] == ["Edge focus"]


def test_the_playground_says_the_cut_applies_to_the_runs_setting():

    from review.features.image_browser.playground.controller import _focus_caveats

    def ctx(info):
        c = _Ctx(info, CUT)
        c.state.playground = real(PlaygroundState, channel="")
        c.state.dataset.pipeline_info = info
        return c

    said = _focus_caveats(ctx(_z("max")))
    assert any("focus measured on the max projection, as the run measured it" in c for c in said), said
    assert not any("as the run measured it" in c for c in _focus_caveats(ctx({})))


def test_the_cell_gating_panel_shows_the_qualified_label(qtbot):
    """Through the real builder: a dataset recorded ``max`` shows the qualified sentence, one recorded ``plane`` its
    own plane; the record is the only source Review has."""
    from PySide6.QtWidgets import QWidget

    from review.features.qc.tab_view import build_qc_gate_controls
    from tests.test_focus_gate import _live_ctx

    texts = {}
    for handling, extra in (("max", {}), ("plane", {"plane_index": 2}), (None, {})):
        ctx = _live_ctx({"A01": _frame([0.30, 0.02, 0.25])}, CUT, _z(handling, **extra))
        ctx.app._ctx = ctx
        parent = QWidget()
        qtbot.addWidget(parent)
        row = build_qc_gate_controls(ctx, parent)
        qtbot.addWidget(row)
        ctx.app._parent, ctx.app._row = parent, row
        texts[handling] = ctx.app._qc_gate_widgets["focus_status"].text()
    assert texts["max"] == "Focus (on the max projection): 1 cell of 3 read below 0.1."
    assert texts["plane"] == "Focus (on plane 3): 1 cell of 3 read below 0.1."
    assert texts[None] == "1 cell of 3 read below 0.1."


def test_the_projection_sentence_fits_the_panel_width_or_wraps(qtbot):
    """The longest qualified sentence in a word-wrapped label at the panel's own text width, in the font the test runs
    in: it wraps, never truncates. Narrowing the label until it wraps shows the qualifier is real text that costs width
    (the plain sentence needs fewer pixels), and the longest of them still holds one line at the panel's width."""
    from PySide6.QtWidgets import QLabel

    from review.features.qc.tab_view import _FQ_TEXT_W
    from tests.test_focus_gate import _live_ctx

    cache = {"A01": _frame([0.30, 0.02, 0.25])}
    long = focus_status(_live_ctx(cache, CUT, _z("max", range_index=[2, 8])))[0]
    plain = focus_status(_live_ctx(cache, CUT))[0]

    def label(text):
        lbl = QLabel(text)
        qtbot.addWidget(lbl)
        lbl.setWordWrap(True)
        return lbl

    one_line = label(plain).fontMetrics().lineSpacing()
    wide, narrow = label(long), label(long)
    natural = wide.fontMetrics().horizontalAdvance(long)
    assert natural > wide.fontMetrics().horizontalAdvance(plain)
    assert wide.heightForWidth(natural + 10) <= one_line + 2                # one line when there is room
    assert narrow.heightForWidth(natural // 2) > one_line + 2               # it wraps rather than truncating
    assert wide.heightForWidth(_FQ_TEXT_W) <= one_line + 2, (
        f"{long!r} no longer holds one line at the panel's {_FQ_TEXT_W}px")


def test_the_cut_is_tied_to_the_setting_it_was_set_on(monkeypatch):
    """P9's mechanism, reused: a cut saved on a plane run is dropped once the output is a projection."""
    from review.persistence import qc_params as mod
    from review.persistence.qc_params import _drop_a_stale_focus_cut

    stamp_plane = {"handling": "plane", "plane_index": 2, "range_index": None, "step_every": 1}
    saved = {}
    ctx = type("C", (), {})()
    ctx.state = type("S", (), {})()
    ctx.state.dataset = type("D", (), {})()
    ctx.state.dataset.pipeline_info = _z("max")
    ctx.state.qc = type("Q", (), {})()
    data = {"focus_min": 0.2, FOCUS_CUT_STAMP_KEY: stamp_plane}
    monkeypatch.setattr(mod._doc, "set_section", lambda c, name, payload: saved.update(payload))
    _drop_a_stale_focus_cut(ctx, data)
    assert "focus_min" not in data and "focus_min" not in saved
    assert ctx.state.qc.focus_cut_reset_from == "plane 3"


# ── Review: the recorded cut is for a setting ──────────────────────────────

def _sidecar(stamp=None, z=None, cut=0.08):
    qc = {"focus_min": cut}
    if stamp is not None:
        qc["focus_min_z_setting"] = stamp
    return {"qc_options": qc, "z": z if z is not None else {"handling": "max", "planes_total": 5}}


MAX_SETTING = {"handling": "max", "plane_index": None, "range_index": None, "step_every": 1}


def test_review_seeds_a_recorded_cut_only_for_the_setting_it_was_typed_for():
    """Excludes seeding whatever the run recorded: a cut typed on plane 3 and run on Max is on another scale."""
    assert QCParams.from_pipeline_info(_sidecar(PLANE_3)).focus_min is None
    assert QCParams.from_pipeline_info(_sidecar(MAX_SETTING)).focus_min == 0.08
    assert QCParams.from_pipeline_info(_sidecar(None)).focus_min == 0.08       # no stamp: the run's own setting
    assert QCParams.from_pipeline_info(_sidecar(PLANE_3, z={"handling": "max", "planes_total": 1})).focus_min == 0.08


def test_a_cut_not_seeded_shows_home_the_reset_notice():
    from review.persistence.qc_params import _note_a_recorded_cut_not_seeded

    ctx = _Ctx(_sidecar(PLANE_3), CUT)
    ctx.state.qc.focus_cut_reset_from = None
    _note_a_recorded_cut_not_seeded(ctx)
    assert ctx.state.qc.focus_cut_reset_from == "plane 3"
    ctx = _Ctx(_sidecar(MAX_SETTING), CUT)
    ctx.state.qc.focus_cut_reset_from = None
    _note_a_recorded_cut_not_seeded(ctx)
    assert ctx.state.qc.focus_cut_reset_from is None


def test_the_recorded_cut_note_names_the_recorded_setting():
    on = QCParams(focus_min=0.2)
    assert recorded_cut_note(_Ctx(_sidecar(MAX_SETTING), on)) == \
        "Yours, not the run's: this dataset's run recorded 0.08, set on the max projection."
    assert recorded_cut_note(_Ctx(_sidecar(MAX_SETTING, z={"handling": "max", "planes_total": 1}), on)) == \
        "Yours, not the run's: this dataset's run recorded 0.08."


def test_the_recorded_cut_note_names_a_setting_the_dataset_was_not_measured_on():
    """A cut the run recorded for plane 3 on a dataset measured on Max is not in force, and the note says which setting it
    was set on and which the focus was measured on. Naming the dataset's own setting (``focus_measured_on``) instead
    says "set on the max projection", which is the wrong half of the sentence."""
    text = recorded_cut_note(_Ctx(_sidecar(PLANE_3), QCParams(focus_min=0.2)))
    assert text == ("This dataset's run recorded a cut of 0.08, set on plane 3, so it is not in force: the focus here "
                    "was measured on the max projection.")


def test_opening_a_dataset_whose_cut_is_for_another_setting_shows_the_reset_notice(monkeypatch):
    """Through ``load_from_data_dir``, the call the app makes: the cut is not seeded and Home's notice names plane 3.
    Dropping the call from the loader leaves ``focus_cut_reset_from`` unset."""
    from types import SimpleNamespace

    from review.persistence import qc_params as mod

    def opened(info):
        qc = SimpleNamespace(focus_cut_reset_from="unset", params="unset")
        dataset = SimpleNamespace(data_dir="/d", pipeline_info=info)
        state = app_state(dataset=dataset, qc=qc)
        ctx = viewer_ctx(state=state, window=SimpleNamespace(_app_state=state))
        monkeypatch.setattr(mod._doc, "take_section", lambda c, name: None)
        monkeypatch.setattr(mod, "_absorb_legacy_sidecar", lambda app: None)
        mod.load_from_data_dir(ctx)
        return qc

    assert opened(_sidecar(PLANE_3)).focus_cut_reset_from == "plane 3"
    assert opened(_sidecar(MAX_SETTING)).focus_cut_reset_from is None


# ── Analyze: a cut is valid only for the Z setting it was set on ────────────

def _remember(cut: str, setting: dict | None) -> None:
    from core.app_settings import app_settings

    s = app_settings()
    s.setValue("analyze/focus_min", cut)
    if setting is not None:
        s.setValue("analyze/focus_min_z_setting", json.dumps(setting))


PLANE_3 = {"handling": "plane", "plane_index": 2, "range_index": None, "step_every": 1}
NOTE = "The cut you used before was set on plane 3, so it is not filled in."


def _argv(tab):
    from services.pipeline_service import build_pipeline_args

    return build_pipeline_args(Path("pm.py"), Path("in"), Path("out"), tab._collect_run_spec().opts)


def _flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def _on_plane_3(tab, qtbot, tmp_path):
    from tests.test_zstack_card import _choose, _land

    _land(tab, qtbot, tmp_path)
    _choose(tab, "plane")
    tab._form_binder.write("analyze.z_plane", "3")


def test_the_remembered_cut_follows_the_z_card(tab, qtbot, tmp_path):  # noqa: F811
    """A cut remembered for plane 3 is filled in while the card reads One plane 3, taken out, with the note, when the
    card goes to Max, and what reaches the argv is no cut. Removing the comparison fills it under Max."""
    from tests.test_zstack_card import _choose

    _remember("0.27", PLANE_3)
    _on_plane_3(tab, qtbot, tmp_path)
    assert tab._focus_min_edit.text() == "0.27"
    argv = _argv(tab)
    assert _flag(argv, "--focus_min") == "0.27" and json.loads(_flag(argv, "--focus_min_z_setting")) == PLANE_3
    assert tab._focus_z_note.isHidden()

    _choose(tab, "max")
    assert tab._focus_min_edit.text() == ""
    assert "--focus_min" not in (argv := _argv(tab)) and "--focus_min_z_setting" not in argv
    assert not tab._focus_z_note.isHidden() and tab._focus_z_note.text() == NOTE

    _choose(tab, "plane")                         # back at the setting it was set on: the cut returns
    assert tab._focus_min_edit.text() == "0.27" and tab._focus_z_note.isHidden()


def test_a_cut_typed_on_one_plane_never_reaches_a_max_run(tab, qtbot, tmp_path):  # noqa: F811
    """The invariant, through the argv: ``--focus_min`` and ``--focus_min_z_setting`` never disagree with the run's Z
    setting. Typed on One plane 3, the cut leaves the form when the card goes to Max, and returns with the plane."""
    from tests.test_zstack_card import _choose

    _on_plane_3(tab, qtbot, tmp_path)
    tab._focus_min_edit.setText("0.09")
    tab._focus_min_edit.editingFinished.emit()
    argv = _argv(tab)
    assert _flag(argv, "--focus_min") == "0.09" and json.loads(_flag(argv, "--focus_min_z_setting")) == PLANE_3
    _choose(tab, "max")
    argv = _argv(tab)
    assert "--focus_min" not in argv and "--focus_min_z_setting" not in argv
    assert tab._focus_z_note.text() == NOTE
    tab._focus_min_edit.setText("0.12")           # typed on Max: stamped with Max
    tab._focus_min_edit.editingFinished.emit()
    assert json.loads(_flag(_argv(tab), "--focus_min_z_setting"))["handling"] == "max"
    _choose(tab, "plane")                         # the Max cut leaves, the plane cut is gone with the new one
    assert "--focus_min" not in _argv(tab)
    from pipeline.cli_args import build_parser, qc_options_from_args

    ns = build_parser().parse_args(["--input_dir", "i", "--output_dir", "o", "--focus_min", "0.09",
                                    "--focus_min_z_setting", json.dumps(PLANE_3)])
    assert qc_options_from_args(ns)["focus_min_z_setting"] == PLANE_3


def test_a_box_the_user_cleared_stays_empty_after_a_refresh_that_leaves_z_alone(tab, qtbot, tmp_path):  # noqa: F811
    """Clearing the box refreshes the form before the box commits. Removing ``_sync_focus_min_for_z``'s changed-setting
    guard refills the cut from the one still held."""
    _remember("0.27", PLANE_3)
    _on_plane_3(tab, qtbot, tmp_path)
    assert tab._focus_min_edit.text() == "0.27"
    tab._focus_min_edit.setText("")
    tab._form_binder.refresh()
    assert tab._focus_min_edit.text() == ""
    tab._focus_min_edit.editingFinished.emit()
    tab._form_binder.refresh()
    assert tab._focus_min_edit.text() == "" and "--focus_min" not in _argv(tab)


def _job(cut, setting, plane_index=2):
    return {"execution_options": {"input_dir": "/in", "output_dir": "/out", "z_handling": "plane",
                                  "z_plane_index": plane_index, "focus_min": cut,
                                  "focus_min_z_setting": json.dumps(setting)}}


def test_a_restored_cut_comes_with_its_card_and_follows_it(tab, qtbot, tmp_path):  # noqa: F811
    """Restoring a job sets the Z card and the cut together, so the cut is kept; changing Z clears it with the note,
    changing back refills it. A restored cut wrongly marked as the remembered one fails the second half: nothing is
    remembered here, so only the form's own slot can bring it back."""
    from tests.test_zstack_card import _choose, _land

    _land(tab, qtbot, tmp_path)
    tab._apply_pipeline_info(_job(0.31, PLANE_3), set_input_path=False)
    assert tab._form_state.z_handling == "plane" and tab._form_state.z_plane == "3"
    assert tab._focus_min_edit.text() == "0.31"
    assert _flag(_argv(tab), "--focus_min") == "0.31"
    _choose(tab, "max")
    assert tab._focus_min_edit.text() == "" and tab._focus_z_note.text() == NOTE
    assert "--focus_min" not in _argv(tab)
    _choose(tab, "plane")
    assert tab._focus_min_edit.text() == "0.31" and tab._focus_z_note.isHidden()
    assert _flag(_argv(tab), "--focus_min") == "0.31"


def test_a_cut_remembered_before_settings_were_kept_is_not_filled_under_a_projection(tab, qtbot, tmp_path):  # noqa: F811
    from tests.test_zstack_card import _land

    _remember("0.27", None)
    _land(tab, qtbot, tmp_path)
    assert tab._focus_min_edit.text() == ""
    assert "Plane 1 (earlier version)" in tab._focus_z_note.text()


def test_a_restored_cut_recorded_for_another_setting_is_not_filled(tab, qtbot, tmp_path):  # noqa: F811
    """A job at Max whose cut was typed for plane 3: the box stays empty, the note names plane 3, and the argv carries no
    ``--focus_min``. A restore that reads the cut as the card's own setting (ignoring the recorded stamp) fills it."""
    from tests.test_zstack_card import _land

    _land(tab, qtbot, tmp_path)
    info = _job(0.31, PLANE_3)
    info["execution_options"].update({"z_handling": "max", "z_plane_index": None})
    tab._apply_pipeline_info(info, set_input_path=False)
    assert tab._form_state.z_handling == "max"
    assert tab._focus_min_edit.text() == ""
    assert tab._focus_z_note.text() == NOTE and not tab._focus_z_note.isHidden()
    assert "--focus_min" not in _argv(tab)


def test_a_typed_cut_not_yet_committed_belongs_to_the_setting_the_card_read_before(tab, qtbot, tmp_path):  # noqa: F811
    """Typing and then changing the card before the box commits: the cut is for plane 3 (what the card read when it was
    typed), so it leaves with the card and returns with it. Stamping it with the new card setting would carry a plane
    cut into a Max run."""
    from tests.test_zstack_card import _choose

    _on_plane_3(tab, qtbot, tmp_path)
    tab._focus_min_edit.setText("0.09")                     # no editingFinished: typed, not committed
    _choose(tab, "max")
    assert tab._focus_min_edit.text() == "" and tab._focus_z_note.text() == NOTE
    assert "--focus_min" not in _argv(tab)
    _choose(tab, "plane")
    assert tab._focus_min_edit.text() == "0.09"
    assert json.loads(_flag(_argv(tab), "--focus_min_z_setting")) == PLANE_3
