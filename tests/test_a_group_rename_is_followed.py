"""A group a person renames keeps its place and its part in every setting that names it, as one an agent renames does.

The rule is one function, ``member_names.after_a_group_rename``; ``tests/test_agent_save_groups.py`` holds it on the saved
file. Here the rename is made where the Groups list makes it, over the settings the running app holds. The full app, its
file and the next opening are in ``test_a_group_rename_is_followed_app.py``.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from domain.selections_format import make_selection
from review.core.selection_controller import sel_rename
from review.domain import sample_variables as sv
from review.domain.batch_models import BarGroup
from review.domain.control_ref import ControlRef
from review.features.batch_export import BarBatchExportPanel
from review.features.barplot.controller import ordered_bar_keys
from tests._minimal_shell import minimal_shell
from review.features.batch_export import _group_editor

WELLS = ("A01", "A02", "B01", "B02")
_SET = ControlRef.for_replicate_set


@pytest.fixture
def ctx(qtbot):
    """Two groups, with *Ctrl* second in the list and first in every saved order, so that a lost place shows."""
    ctx, _window = minimal_shell(qtbot)
    ctx.state.dataset.well_paths = {w: f"/x/{w}.csv" for w in WELLS}
    ctx.state.selection.selections = [make_selection(name="Mine", wells=["A01", "A02"]),
                                      make_selection(name="Ctrl", wells=["B01", "B02"])]
    saves: list = []
    # The context is frozen; the app attaches these two after building it as well. What was asked to be saved is kept.
    object.__setattr__(ctx, "persistence", SimpleNamespace(schedule_save=saves.append, asked=saves))
    object.__setattr__(ctx, "coordinator", SimpleNamespace(rebuild_all=lambda: None))
    return ctx


def _shown(panel):
    from PySide6.QtWidgets import QLabel

    card = panel._grp_inner_layout.itemAt(0).widget()       # the cards of before are still there, waiting to be deleted
    return [w.text() for w in card.findChildren(QLabel)]


def _rename(ctx, old, new):
    sel_rename(ctx, next(s["id"] for s in ctx.state.selection.selections if s["name"] == old), new)


def test_the_bars_stay_in_the_order_they_were_dragged_into(ctx):
    ctx.state.plot.bar_order = ["Ctrl", "Mine"]
    _rename(ctx, "Ctrl", "Vehicle")
    assert ctx.state.plot.bar_order == ["Vehicle", "Mine"]
    assert ordered_bar_keys(ctx) == ["Vehicle", "Mine"]
    assert ctx.persistence.asked == ["view_state"]


def test_the_lines_and_the_fold_change_controls_follow(ctx):
    plot = ctx.state.plot
    plot.line_order_rsets = ["Ctrl", "Mine"]
    plot.fc_control = _SET("Ctrl")
    plot.fc_control_map = {"Mine": _SET("Ctrl"), "Ctrl": ControlRef.for_well("A01")}
    _rename(ctx, "Ctrl", "Vehicle")
    assert plot.line_order_rsets == ["Vehicle", "Mine"]
    assert plot.fc_control == _SET("Vehicle")
    assert plot.fc_control_map == {"Mine": _SET("Vehicle"), "Vehicle": ControlRef.for_well("A01")}
    assert ctx.persistence.asked == ["line_order", "view_state"]


@pytest.mark.parametrize("guessed", ["Ctrl", ""])
def test_the_nanowells_page_goes_on_comparing_with_the_group(ctx, guessed):
    page = ctx.state.feature_slice("nanowell")
    page.control, page.control_guessed = "Ctrl", guessed
    _rename(ctx, "Ctrl", "Vehicle")
    # A guess stays one: a choice is not made for the person by a rename.
    assert (page.control, page.control_guessed) == ("Vehicle", "Vehicle" if guessed else "")
    assert ctx.persistence.asked == ["nanowell"]


def test_a_page_that_was_not_opened_yet_finds_the_new_name(ctx):
    ctx.runtime.view_state.pending = {"Bar Plots": {"bar_order": ["Ctrl", "Mine"], "err": "sd"},
                                      "Nanowells": {"control": "Ctrl"}}
    _rename(ctx, "Ctrl", "Vehicle")
    assert ctx.runtime.view_state.pending == {"Bar Plots": {"bar_order": ["Vehicle", "Mine"], "err": "sd"},
                                              "Nanowells": {"control": "Vehicle"}}


def test_an_export_group_keeps_the_group_in_it(ctx, qtbot):
    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    ctx.runtime.batch_export.inline_state = {"panels": {"bar": panel}}
    mine, ctrl = panel._groups_from_rep_sets()
    panel._groups = [BarGroup("Ctrl", members=[ctrl.members[0], mine.members[0]])]
    _group_editor.refresh_group_list(panel)
    ctx.runtime.batch_export.export_groups_doc["line"] = [{"name": "old", "members": ["Ctrl"]}]
    _rename(ctx, "Ctrl", "Vehicle")
    doc = ctx.runtime.batch_export.export_groups_doc
    # What a person called an export group is not the name of the group in it.
    assert [(g["name"], g["members"]) for g in doc[panel._persist_key]] == [("Ctrl", ["Vehicle", "Mine"])]
    assert doc["line"] == [{"name": "old", "members": ["Vehicle"]}]
    assert "export_groups" in ctx.persistence.asked
    # The page shows it, and an edit made after the rename saves it as it is called now.
    assert [m.name for m in panel._groups[0].members] == ["Vehicle", "Mine"]
    panel._persist_groups()
    assert ctx.runtime.batch_export.export_groups_doc[panel._persist_key][0]["members"] == ["Vehicle", "Mine"]
    # Read back against the groups as they are, nothing is missing from it.
    assert [m.wells for m in panel._groups_from_persistence()[0].members] == [["B01", "B02"], ["A01", "A02"]]


def test_an_export_group_that_was_named_after_its_groups_is_named_anew(ctx, qtbot):
    panel = BarBatchExportPanel(ctx, None, use_sidebar_groups=False)
    qtbot.addWidget(panel)
    ctx.runtime.batch_export.inline_state = {"panels": {"bar": panel}}
    mine, ctrl = panel._groups_from_rep_sets()
    group = BarGroup("Ctrl, Mine", members=[ctrl.members[0], mine.members[0]])
    for member in group.members:
        member.name_is_verbatim = True
    panel._groups = [group]
    panel._auto_named_group_ids = {id(group)}
    _group_editor.refresh_group_list(panel)
    _rename(ctx, "Ctrl", "Vehicle")
    assert group.name == "Vehicle, Mine"
    assert "Vehicle, Mine" in _shown(panel)
    # A typed name is read as the Groups page reads one; the member that was not renamed keeps how it was named.
    assert [m.name_is_verbatim for m in group.members] == [False, True]


def test_a_value_of_the_variable_the_plots_pool_by_is_not_the_group(ctx):
    """A dose is called what a group is called. The settings of plots pooled by dose name the dose, and keep it."""
    vset, dose = sv.new_variable(sv.VariableSet(), "Drug")
    vset = sv.add_value(vset, dose, "Ctrl")
    ctx.state.selection.variables = sv.assign(vset, dose, ["A01"], vset.by_id(dose).values[0].id)
    ctx.state.plot.group_by_variable = dose
    ctx.state.plot.bar_order = ["Ctrl"]
    ctx.state.plot.fc_control = _SET("Ctrl")
    _rename(ctx, "Ctrl", "Vehicle")
    assert ctx.state.plot.bar_order == ["Ctrl"] and ctx.state.plot.fc_control == _SET("Ctrl")
    assert ctx.persistence.asked == []


def test_a_rename_that_no_setting_mentions_saves_no_setting(ctx):
    ctx.state.plot.bar_order = ["Mine"]
    _rename(ctx, "Ctrl", "Vehicle")
    assert ctx.persistence.asked == [] and ctx.state.plot.bar_order == ["Mine"]
