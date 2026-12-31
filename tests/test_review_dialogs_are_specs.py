"""The Review-side dialogs are specs on a typed dialog state: the body's fields are bound to it, the foot is
``render_foot``'s (the primary is the default and Enter does it; a destructive command is red and never the default),
and what a dialog returns is read from the state. Each is opened with ``show()``, never ``exec()``."""

from __future__ import annotations

from tests._summary_text import as_read  # noqa: E402

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QDialog  # noqa: E402

from tests.test_local_storage import home, populated  # noqa: E402,F401
from tests.test_response_tab import tab  # noqa: E402,F401
from tests.test_nanowell_full_montage import montage_page  # noqa: E402,F401
from tests.test_nanowell_page_array_layers import qc_page  # noqa: E402,F401
from review.core.dataset_state import DatasetState
from tests._real_state import app_state, real, viewer_ctx


class _Fit:
    def __init__(self, key, title, status):
        self.key, self.title, self.status = key, title, status

    def describe(self):
        return f"{self.title}: {self.status}"


def test_copy_analysis_primary_is_the_default_and_the_ticks_reach_state(qtbot):
    from review.core.recipe_view import CopyAnalysisDialog

    dialog = CopyAnalysisDialog([_Fit("gating", "Gating", "clean"), _Fit("ratios", "Ratios", "clean"),
                                 _Fit("plots", "Plots", "empty")], "plateA")
    qtbot.addWidget(dialog)
    dialog.show()
    copy = dialog.foot["copy"].widget
    assert copy.isDefault() and not dialog.foot["cancel"].widget.isDefault()
    assert dialog.state.read("copy.gating") is True and dialog.state.read("copy.plots") is False
    dialog.binder.bound("copy_ratios").widget.setChecked(False)
    assert dialog.state.read("copy.ratios") is False        # reached the state, not only the box
    assert dialog.selected_keys() == ["gating"]
    QTest.keyClick(dialog, Qt.Key_Return)                   # Enter is the primary's
    assert dialog.result() == QDialog.Accepted


def test_copy_analysis_with_nothing_ticked_greys_copy_and_says_why(qtbot):
    from review.core.recipe_view import NOTHING_TICKED, CopyAnalysisDialog

    dialog = CopyAnalysisDialog([_Fit("gating", "Gating", "clean")], "plateA")
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.binder.bound("copy_gating").widget.setChecked(False)
    copy = dialog.foot["copy"].widget
    assert not copy.isEnabled() and NOTHING_TICKED in copy.toolTip()


def test_reset_analysis_reset_is_destructive_and_never_the_default(qtbot):
    from review.core.reset_scopes_view import ResetAnalysisDialog
    from review.persistence.reset_scopes import ANALYSIS_SCOPES

    dialog = ResetAnalysisDialog()
    qtbot.addWidget(dialog)
    dialog.show()
    assert not dialog._reset_btn.isDefault()
    assert dialog._reset_btn.property("variant") == "destructive"
    assert dialog.selected_keys() == [s.key for s in ANALYSIS_SCOPES]
    first = ANALYSIS_SCOPES[0].key
    dialog.binder.bound(f"reset_{first}").widget.setChecked(False)
    assert dialog.state.read(f"reset.{first}") is False and first not in dialog.selected_keys()
    QTest.keyClick(dialog, Qt.Key_Return)                   # no default: Enter discards nothing
    assert dialog.result() != QDialog.Accepted
    dialog._reset_btn.click()
    assert dialog.result() == QDialog.Accepted


def test_dataset_tools_buttons_are_action_specs_and_none_is_the_default(qtbot):
    from ui.dataset_tools import DatasetToolsList, Tool

    ran = []
    dialog = DatasetToolsList(None, [Tool("Reveal folder", "Show it.", lambda: ran.append("reveal")),
                                     Tool("Reset analysis…", "Discard.", lambda: ran.append("reset"), destructive=True)])
    qtbot.addWidget(dialog)
    dialog.show()
    assert [b.property("variant") for b in dialog.buttons.values()] == ["default", "destructive"]
    assert not any(b.isDefault() for b in dialog.buttons.values())   # a list of commands has no primary
    dialog.buttons["Reveal folder"].click()
    assert dialog.result() == QDialog.Accepted
    qtbot.waitUntil(lambda: ran == ["reveal"], timeout=2000)


def test_storage_ticks_live_in_state_and_clear_is_destructive_and_not_the_default(populated, home, qtbot):  # noqa: F811
    from ui.local_storage_view import StorageDialog

    dialog = StorageDialog(None, dataset_dir=home / "plate")
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: dialog._clear_btn.isEnabled(), timeout=10_000)
    assert dialog._clear_btn.property("variant") == "destructive" and not dialog._clear_btn.isDefault()
    keys = dialog.selected_keys()
    assert keys == [k for k in keys if dialog.state.read(f"storage.{k}")] and keys
    dialog.binder.bound(f"area_{keys[0]}").widget.setChecked(False)
    assert dialog.state.read(f"storage.{keys[0]}") is False and keys[0] not in dialog.selected_keys()


def test_popout_window_controls_are_specs_and_a_choice_reaches_the_page_state(qc_page):  # noqa: F811
    from review.features.nanowell import tab_view

    ctx = qc_page
    window = tab_view._popout_window(ctx)
    window.show()                                           # non-modal, as it is used
    state = ctx.state.feature_slice("nanowell")
    source = ctx.widgets.get("_nw_popout_source_cb")
    assert source.property("specId") == "popout_source"
    source.setCurrentIndex(source.findData("window"))
    assert state.popout_source == "window"                  # the spec's write went through the controller
    go_to = ctx.widgets.get("_nw_popout_go_to_btn")
    assert go_to.property("specId") == "go_to_popout" and not go_to.isDefault()
    assert not go_to.isVisibleTo(window)                    # one nanowell's button: none over many


def test_optimizer_window_optimize_is_the_default_and_typed_fields_reach_state(loaded_app, qtbot):
    from tests.test_cell_gating_layout import _build

    ctx = loaded_app._ctx
    _build(ctx, qtbot)
    win = ctx.runtime.cell_gating.optimizer_window
    win.show()                                              # non-modal, as it is used
    optimize = ctx.widgets.get("_cell_gating_opt_btn")
    assert optimize.isDefault() and optimize.property("variant") == "primary"
    # The measured check every converted dialog is asked (tracker M4): this one needs a loaded app, so it is asked here.
    from tests._layout_checks import dialog_primary_is_default

    from PySide6.QtWidgets import QDialog

    assert isinstance(win, QDialog), "the check measures a dialog only; the optimizer must be one for it to mean anything"
    assert dialog_primary_is_default(win) == [], "the optimizer's one primary is not its default"
    weight = ctx.widgets.get("_cell_gating_opt_weight_edit")
    weight.setText("10")
    assert ctx.widgets.get("_cell_gating_opt_binder").store.read("opt.weight") == "10"
    order = ctx.widgets.get("_cell_gating_opt_fc_order_combo")
    order.setCurrentIndex(order.findData("t0_first"))
    assert ctx.widgets.get("_cell_gating_opt_binder").store.read("opt.order") == "t0_first"


def test_quick_replicates_apply_is_the_primary_and_the_settings_reach_runtime_state(qapp, qtbot):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QWidget

    from review.features.home.groups.tab_view import build_replicate_groups_centre
    from review.core.selection_state import SelectionState

    class _Registry:
        def __init__(self):
            self._d = {}

        def register(self, name, widget):
            self._d[name] = widget
            return widget

        def get_or_none(self, name):
            return self._d.get(name)

        def get(self, name):
            return self._d[name]

    groups = SimpleNamespace(pair_dir=None, iter_order=None, rep_size=None)
    ctx = viewer_ctx(
        widgets=_Registry(), window=None, runtime=SimpleNamespace(groups=groups),
        state=app_state(selection=SelectionState(), dataset=real(DatasetState, well_paths={})),
        persistence=SimpleNamespace(schedule_save=lambda *_: None), bus=SimpleNamespace(emit=lambda *a, **k: None))
    frame = QWidget()
    qtbot.addWidget(frame)
    build_replicate_groups_centre(ctx, frame)
    frame.show()
    assert ctx.widgets.get("_rep_quick_apply").property("variant") == "primary"
    size = ctx.widgets.get("_rep_quick_size_var")
    size.setValue(3)
    assert groups.rep_size == 3                              # the setting reached the state, not only the box
    pair = ctx.widgets.get("_rep_quick_pair_dir_var")
    pair.setCurrentIndex(pair.findData("col"))
    assert groups.pair_dir == "col"


def test_playground_nanowell_window_copy_is_the_default_and_follows_the_suggestion(qapp, qtbot):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication

    from review.features.image_browser.playground import nanowell_view as nv

    ctx = SimpleNamespace(window=None, runtime=SimpleNamespace(playground=SimpleNamespace(nanowell_popup=None)))
    popup = nv._build_popup(ctx)
    qtbot.addWidget(popup)
    popup.show()                                            # non-modal, as it is used
    assert popup._copy.isDefault() and popup._copy.property("variant") == "primary"
    assert not popup._copy.isEnabled() and nv.NOTHING_TO_COPY in popup._copy.toolTip()   # nothing found yet
    popup._text = "Array geometry: Infer from the image"
    popup.state.context["ok"] = True
    popup.binder.refresh()
    assert popup._copy.isEnabled()
    popup._copy.click()
    assert QApplication.clipboard().text() == "Array geometry: Infer from the image"


def test_optimizer_pickers_are_listed_by_the_controller_on_the_window_state(loaded_app, qtbot):
    from tests.test_cell_gating_layout import _build

    ctx = loaded_app._ctx
    _build(ctx, qtbot)
    state = ctx.widgets.get("_cell_gating_opt_state")
    wells = [o.value for o in state.context["well_options"]]
    assert len(wells) >= 2
    well_a, well_b = ctx.widgets.get("_cell_gating_opt_well_a_combo"), ctx.widgets.get("_cell_gating_opt_well_b_combo")
    assert [well_a.itemText(i) for i in range(well_a.count())] == wells      # the binder shows what the state lists
    assert state.read("opt.well_a") == wells[0] and state.read("opt.well_b") == wells[1]
    well_b.setCurrentIndex(0)                                              # a person's choice reaches the state
    assert state.read("opt.well_b") == wells[0]
    ctx.widgets.get("_cell_gating_opt_min_edit").setText("7")
    assert state.read("opt.min") == "7"


def test_popout_pickers_follow_the_stores_rules_for_none_all_and_the_image_channel(qc_page):  # noqa: F811
    from review.features.nanowell import controller as nwc
    from review.features.nanowell import tab_view

    ctx = qc_page
    window = tab_view._popout_window(ctx)
    window.show()
    state = ctx.state.feature_slice("nanowell")
    tps = ctx.widgets.get("_nw_popout_tps_btn")
    every = [d for d, _t in tps.items()]
    assert every, "the page has no timepoints to pick from"
    tps.setCheckedData([])                                  # None: said on the figure, not All
    assert state.popout_tps_none is True and state.popout_tps == []
    tps.setCheckedData(every)                               # every one ticked is stored as the empty list
    assert state.popout_tps_none is False and state.popout_tps == []
    channels = ctx.widgets.get("_nw_popout_channels_btn")
    first = nwc.popout_channels(state)[0]
    channels.setCheckedData([])                             # unticking all keeps the image channel drawn
    assert first in channels.checkedData() and first not in state.popout_channels


def test_response_series_write_keeps_the_pick_order_the_list_does_not(tab):  # noqa: F811
    """The Series list hands its ticks back in the variable list's order; the store keeps the user's."""
    from review.features.response import controller as rctl
    from review.features.response.controls import ResponseStore
    from tests.test_response_tab import _load_two_rnas

    _load_two_rnas(tab)
    store = ResponseStore(tab.ctx)
    store.write("response.series", ["rna"])                     # rna first
    store.write("response.series", ["cl", "rna"])              # the list's order: cl before rna
    assert rctl.selected_series_ids(tab.ctx) == ["rna", "cl"]  # rna keeps its place, cl goes to the end
    assert store.read("response.series") == ["rna", "cl"]


def test_bar_timepoint_picker_is_bound_and_keeps_its_face(qtbot, mini_dataset):
    """A plain button: it reads exactly the words the page gives it, and a tick reaches the page's own dict."""
    from review.features.barplot import controls as bar_controls
    from tests._minimal_shell import build_page

    ctx, _window, _frame, _bands = build_page(qtbot, "Bar Plots", mini_dataset)
    button = ctx.widgets.get("_bar_tp_button")
    sels = ctx.state.bar.tp_selections
    sels.clear()
    sels.update({"0": True, "6": False, "24": True})
    bar_controls.binder_for(ctx).refresh()
    assert [d for d, _t in button.items()] == ["0", "6", "24"]
    assert button.checkedData() == ["0", "24"]
    button.setCheckedData(["6"])                            # a tick reaches the dict, through the store
    assert sels == {"0": False, "6": True, "24": False}
    assert as_read(button) == "Timepoints: 1 of 3 ›"        # the caption above the button, the value and its chevron in it
    assert button.text() == "1 of 3 ›"
