"""A Batch Export run reads what it draws with once, at its start, and nothing the window edits while it draws reaches it.

The run draws on a worker while the window stays usable (``_run.ExportRun``), so every control and every piece of shared
state a figure reads is something the user can change between two figures of one run. What a run reads live, a later
figure draws differently from an earlier one in the same export — a deck whose last slides are in another font, a group
whose later fields are missing a well. These tests change each such thing while a run is held inside a figure and assert
that every figure of the run is the one the start asked for:

* the style (the Style preset over the source plot's Properties): ``BatchRunMixin._figure_style`` reads the run's copy;
* the export groups, and the replicate sets inside them: ``_groups_for_export`` hands the run copies;
* the Nanowells page's distribution style, beeswarm spacing and Cell Gating size classes: read into the run's settings;
* the question a large Side views export asks first, which runs a nested event loop: made without the run's
  thread-scoped statistics stores, so the window's own invalidation inside it clears the window's cache.

The Side views mode is the one driven, as in ``test_batch_export_runs_off_the_gui_thread.py``: its one group of two wells
makes six figures, and the test holds the worker inside one of them.
"""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("tifffile")

from review.domain.batch_models import BarGroup, ReplicateSet  # noqa: E402
from tests.test_batch_export_runs_off_the_gui_thread import FIGURES, Gate, _finished  # noqa: E402
from tests.test_batch_export_side_views_mode import TIMEPOINTS, _open  # noqa: E402
from tests.test_batch_export_nanowell_mode import panel  # noqa: E402,F401  (fixture)
from tests.test_nanowell_review_load import run_with_a_cell  # noqa: E402,F401  (module fixture)
from review.features.batch_export import _group_editor


@pytest.fixture
def gate(monkeypatch):
    monkeypatch.delenv("ALLWELL_EXPORT_INLINE", raising=False)
    return Gate(monkeypatch)


def _spy_prefs(monkeypatch) -> list[dict]:
    """The ``export_prefs`` every figure of a run is saved with, at the call that writes it."""
    from review.features.batch_export import base_panel

    seen: list[dict] = []
    real = base_panel.save_export_figure

    def spy(fig, path, fmt, **kw):
        seen.append(dict(kw["export_prefs"]))
        return real(fig, path, fmt, **kw)

    monkeypatch.setattr(base_panel, "save_export_figure", spy)
    return seen


def test_a_style_preset_chosen_mid_run_reaches_no_figure_of_it_and_the_preset_is_locked(qtbot, tmp_path, gate,
                                                                                        monkeypatch):
    panel, _ctx, _out = _open(qtbot, tmp_path)
    seen = _spy_prefs(monkeypatch)
    start = panel._profile_combo.currentText()
    assert start != "Helvetica 22" and panel._profile_combo.findText("Helvetica 22") >= 0
    gate.hold(2)

    panel._run_batch()
    qtbot.waitUntil(gate.reached.is_set, timeout=30000)
    assert not panel._profile_combo.isEnabled(), "the Style preset is locked for the run, as the Write to row is"
    panel._profile_combo.setCurrentText("Helvetica 22")     # set anyway, as a restored preference would
    assert panel._batch_style()["export_profile"] == "Helvetica 22", "the panel did take the new preset"
    gate.release.set()
    _finished(qtbot, panel)

    assert len(seen) == FIGURES
    assert [p.get("export_profile") for p in seen] == [start] * FIGURES, "a figure after the change took the new preset"
    assert all(p == seen[0] for p in seen), "every figure of one run is saved with the same style"
    assert panel._profile_combo.isEnabled() and panel._run_style is None


def test_a_well_taken_out_of_a_group_mid_run_is_still_drawn_by_that_run(qtbot, tmp_path, gate):
    panel, _ctx, out = _open(qtbot, tmp_path)
    panel._groups = [BarGroup("Drug A", solo_wells=["A01"]), BarGroup("Drug B", solo_wells=["A02"])]
    gate.hold(1)

    panel._run_batch()
    qtbot.waitUntil(gate.reached.is_set, timeout=30000)
    _group_editor.remove_solo(panel, 1, "A02")             # the group editor, while Drug A's first field is being drawn
    assert panel._groups[1].solo_wells == []
    gate.release.set()
    _finished(qtbot, panel)

    assert len(gate.threads) == 2 * TIMEPOINTS, "Drug B was drawn as it was when the run started"
    assert panel._prog_lbl.text().startswith("Exported 2 group(s)"), panel._prog_lbl.text()
    assert len(list(out.glob("side_views_Drug_B_A02_*.png"))) == TIMEPOINTS


def test_a_well_taken_out_of_a_replicate_set_mid_run_is_still_drawn_by_that_run(qtbot, tmp_path, gate):
    """The copy is deep: a group's replicate sets are the app's own objects, edited in place on Home."""
    panel, _ctx, out = _open(qtbot, tmp_path)
    rset = ReplicateSet("Pair", ["A02"])
    panel._groups = [BarGroup("Drug A", solo_wells=["A01"]), BarGroup("Drug B", members=[rset])]
    gate.hold(1)

    panel._run_batch()
    qtbot.waitUntil(gate.reached.is_set, timeout=30000)
    rset.wells.remove("A02")                      # Home's replicate editor, while Drug A's first field is being drawn
    gate.release.set()
    _finished(qtbot, panel)

    assert len(gate.threads) == FIGURES, "A02's fields were drawn: the run's replicate set is its own"
    assert len(list(out.glob("side_views_Drug_B_A02_*.png"))) == TIMEPOINTS


def test_the_large_export_question_runs_with_the_window_s_statistics_stores(qtbot, tmp_path, gate, monkeypatch):
    """The question is a modal dialog, so the window's handlers run inside its event loop — an edit's invalidation
    among them. Made with the run's thread-scoped stores adopted, that invalidation cleared the run's private cache and
    left the window's holding the answer the edit had made stale."""
    from PySide6.QtCore import QEventLoop, QTimer

    from review.domain import thread_scoped
    from review.features.batch_export import side_views_panel

    panel, ctx, out = _open(qtbot, tmp_path)
    store = ctx.state.stats_cache
    assert thread_scoped.supports(store), "the test needs the run to isolate its statistics stores"
    store.cache["window-result"] = "made stale by the edit below"
    monkeypatch.setattr(side_views_panel, "CONFIRM_ABOVE", 0)
    asked: list[int] = []

    def ask(n):
        asked.append(n)
        QTimer.singleShot(0, store.invalidate)            # the window's edit, handled while the question is open
        loop = QEventLoop()
        QTimer.singleShot(100, loop.quit)
        loop.exec()
        return True

    monkeypatch.setattr(panel, "_ask_to_go_on", ask)
    panel._run_batch()
    _finished(qtbot, panel)

    assert asked == [FIGURES]
    assert "window-result" not in store.cache, "the window's invalidation cleared the run's cache, not the window's"
    assert len(list(out.glob("*.png"))) == FIGURES


def test_the_nanowells_page_s_settings_are_read_once_for_the_run(panel, monkeypatch):  # noqa: F811
    """The page's Show, the beeswarm's Point spacing and Cell Gating's size classes, changed after the first figure of a
    run: the second figure (the next metric) is drawn with the first one's."""
    from review.domain.size_classes import SizeClassRule
    from review.features.batch_export import nanowell_panel
    from review.features.nanowell import controller

    p, ctx = panel
    st = ctx.state.feature_slice("nanowell")
    assert st is not None and st.dist_style != "violin"
    calls: list[dict] = []
    real = controller.draw_view
    changed = SizeClassRule.of(("small", 0, 10), ("large", 10, None))

    def spy(fig, view, *args, **kwargs):
        calls.append({k: kwargs[k] for k in ("dist_style", "swarm_spacing", "sizes", "violin_smooth", "hist_bins")})
        if len(calls) == 1:                                   # the page and Cell Gating edited mid-run
            st.dist_style = "violin"
            ctx.state.plot.swarm_spacing = 3.0
            monkeypatch.setattr(nanowell_panel, "_size_rule", lambda _ctx: changed)
        return real(fig, view, *args, **kwargs)

    monkeypatch.setattr(nanowell_panel, "_draw_view", spy)
    p._run_batch()

    assert len(calls) == 2, calls
    assert calls[1] == calls[0], "the second figure read the page's settings again"
    assert calls[0]["dist_style"] != "violin" and calls[0]["swarm_spacing"] != 3.0 and calls[0]["sizes"] != changed
