"""Settings saved under a label with its unit on every value (``DMSO µM``) go on applying to the member now called ``DMSO``.

The files here are written out as text, in the form the released app writes: no block of them says how its names were
made. Every plate has a dose variable whose vehicle is text among numbers, so a rule that renames everything (``10 µM``
to ``10``) and one that renames nothing are both wrong here, and every order puts the renamed member somewhere the
default order would not. ``test_agent_save_groups.py`` holds the reload after an agent's edit, and
``test_export_groups_persistence.py`` the application's own load.
"""

from __future__ import annotations

import copy
import json
import logging

import pytest

from review.domain import sample_variables as sv
from review.domain.fold_change_pairing import build_per_member_controls
from review.domain.member_names import renamed
from review.domain.plot_members import bar_member_keys, crossed_replicate_sets, line_member_keys, member_wells
from review.persistence import _doc, export_groups, line_order, nanowell
from review.core import view_state_controller as view_state
from review.core.persistence_domains import build_persistence_registry

WELL_A = {"kind": "well", "name": "A01"}


def _dose(*labels, unit="µM", vid="dose"):
    return sv.Variable(vid, vid.title(), sv.NUMBER, unit,
                       tuple(sv.VariableValue(f"{vid}{i}", x, sv.parse_number(x)) for i, x in enumerate(labels)))


def _text(vid, *labels):
    return sv.Variable(vid, vid.title(), sv.TEXT, "", tuple(sv.VariableValue(f"{vid}{i}", x) for i, x in enumerate(labels)))


#: A01 DMSO HeLa, A02 DMSO U2OS, B01 10 µM HeLa, B02 100 µM U2OS.
PLATE = sv.VariableSet((_dose("DMSO", "10", "100"), _text("line", "HeLa", "U2OS")), {
    "dose": {"A01": "dose0", "A02": "dose0", "B01": "dose1", "B02": "dose2"},
    "line": {"A01": "line0", "A02": "line1", "B01": "line0", "B02": "line1"}})


# ── which member a saved name means ─────────────────────────────────────────

def _now(vset, names, **kw):
    return [now for now, _was in renamed(vset, names, **kw)]


def test_a_label_that_is_not_a_number_is_followed_and_a_number_is_not():
    assert _now(PLATE, ["100 µM", "DMSO µM", "10 µM"]) == ["100 µM", "DMSO", "10 µM"]


def test_a_pooled_member_is_found_whichever_variable_comes_first():
    assert renamed(PLATE, ["HeLa · DMSO µM", "DMSO µM · U2OS", "10 µM · HeLa"]) == [
        ("HeLa · DMSO", "HeLa · DMSO µM"), ("DMSO · U2OS", "DMSO µM · U2OS"), ("10 µM · HeLa", "10 µM · HeLa")]


def test_a_combination_no_well_holds_is_not_a_member():
    vset = sv.VariableSet(PLATE.variables, {**PLATE.assignments, "line": {"A01": "line0"}})
    assert _now(vset, ["DMSO µM · U2OS", "DMSO µM · HeLa"]) == ["DMSO µM · U2OS", "DMSO · HeLa"]


def test_a_name_that_means_no_member_is_kept_as_it_is():
    assert _now(PLATE, ["gone", "vehicle µM", "DMSO"]) == ["gone", "vehicle µM", "DMSO"]


def test_the_persons_own_group_of_that_name_keeps_its_setting_beside_the_value():
    assert renamed(PLATE, ["10 µM", "DMSO µM", "100 µM"], groups=["DMSO µM"]) == [
        ("10 µM", "10 µM"), ("DMSO µM", "DMSO µM"), ("DMSO", "DMSO µM"), ("100 µM", "100 µM")]


def test_a_label_typed_with_the_unit_keeps_its_setting():
    typed = _text("vehicle", "DMSO µM")
    alone = sv.VariableSet((_dose("water", "10"), typed),
                           {"dose": {"A01": "dose0"}, "vehicle": {"A01": "vehicle0"}})
    assert _now(alone, ["DMSO µM", "water µM"]) == ["DMSO µM", "water"]
    # And both, when a value of another variable had been given that very name.
    both = sv.VariableSet((_dose("DMSO", "10"), typed), {"dose": {"A01": "dose0"}, "vehicle": {"B01": "vehicle0"}})
    assert _now(both, ["DMSO µM"]) == ["DMSO µM", "DMSO"]


def test_two_values_that_differ_by_the_typed_unit_are_not_swapped():
    vset = sv.VariableSet((_dose("DMSO", "DMSO µM"),), {"dose": {"A01": "dose0", "B01": "dose1"}})
    # What each was called: the second had the unit twice.
    assert renamed(vset, ["DMSO µM µM", "DMSO µM"], grouping="dose") == [
        ("DMSO µM", "DMSO µM µM"), ("DMSO", "DMSO µM")]


VEHICLE = sv.VariableSet((_dose("DMSO", "10"), _text("vehicle", "DMSO", "water")), {
    "dose": {"A01": "dose0", "B01": "dose1"}, "vehicle": {"A02": "vehicle0", "B01": "vehicle1"}})


@pytest.mark.parametrize("vset, groups", [(VEHICLE, []), (PLATE, ["DMSO"])])
@pytest.mark.parametrize("grouping", ["", "vehicle"])
def test_a_new_name_something_else_has_is_left_alone_and_logged(vset, groups, grouping, caplog):
    with caplog.at_level(logging.WARNING, logger="review"):
        assert _now(vset, ["DMSO µM", "10 µM", "DMSO"], groups=groups, grouping=grouping) == ["DMSO µM", "10 µM", "DMSO"]
        assert _now(vset, ["DMSO µM"], groups=groups, grouping=grouping) == ["DMSO µM"]
    assert caplog.text.count("'DMSO µM', which is now called 'DMSO'") == 2 and "left as it was" in caplog.text


@pytest.mark.parametrize("vset, groups", [(VEHICLE, []), (PLATE, ["DMSO"])])
def test_it_is_followed_when_the_plots_pool_by_the_renamed_members_variable(vset, groups, caplog):
    assert renamed(vset, ["DMSO", "10 µM", "DMSO µM"], groups=groups, grouping="dose") == [
        ("10 µM", "10 µM"), ("DMSO", "DMSO µM")]
    assert not caplog.records


# ── the files ───────────────────────────────────────────────────────────────

def _view(**over):
    """A ``view_state`` section of the released app, down to the keys these settings are in."""
    return {"schema_version": 1, "group_by_variable": "dose",
            "line_order_rsets": ["100 µM", "DMSO µM", "10 µM"], "line_order_wells": [],
            "fold_change": {"vs_control_on": True, "control_mode": "per_member", "control_map": {
                "DMSO µM": WELL_A, "10 µM": {"kind": "set", "name": "DMSO µM"}, "DMSO µM · HeLa": WELL_A}},
            "tabs": {"Bar Plots": {"bar_order": ["100 µM", "DMSO µM", "10 µM"]}, "Nanowells": {"control": "DMSO µM"}},
            **over}


@pytest.fixture
def opened(shell_ctx):
    """``open(variables, groups, **sections) -> ctx``: the mini dataset with those sections in its ``persistence.json``."""
    ctx, window = shell_ctx
    window._ctx, window._app_state, window._features = ctx, ctx.state, ctx.features
    object.__setattr__(ctx, "persistence", build_persistence_registry(ctx))

    def open_(vset=PLATE, groups=(), **sections):
        (ctx.state.dataset.data_dir / "persistence.json").write_text(json.dumps({"schema_version": 1, **sections}))
        ctx.state.dataset.persistence_doc = None
        ctx.state.dataset.unread.clear()        # as opening it does: the file was not there when the dataset was made
        ctx.state.selection.variables = vset
        ctx.state.selection.selections = [
            {"id": f"g{i}", "name": name, "wells": wells, "hidden": False} for i, (name, wells) in enumerate(groups)]
        return ctx

    return open_


def _section(ctx, name):
    ctx.state.dataset.persistence_doc = None
    return _doc.get_section(ctx, name)


def _outcomes(ctx):
    controls = build_per_member_controls(ctx, line_member_keys(ctx), ctx.state.plot.fc_control_map,
                                         member_wells=member_wells(ctx, "line"))
    return {key: str(controls.get(key).outcome) for key in controls.order}, [u[0] for u in controls.unused]


def test_a_saved_view_puts_each_setting_on_the_renamed_member(opened):
    ctx = opened(view_state=_view())
    path = ctx.state.dataset.data_dir / "persistence.json"
    before = path.read_bytes()
    view_state.load_from_data_dir(ctx)

    assert line_member_keys(ctx) == ["100 µM", "DMSO", "10 µM"]
    outcomes, unused = _outcomes(ctx)
    # 10 µM names a group nobody has: a control is a well or a group of the person's own, never a variable's value.
    assert outcomes == {"100 µM": "unmapped", "DMSO": "ok", "10 µM": "control_unresolved"}
    assert unused == ["DMSO · HeLa"]
    assert ctx.state.plot.fc_control_map["10 µM"].name == "DMSO µM"
    # The crossed members Response Curves draws are the ones that key names.
    assert "DMSO · HeLa" in [r.name for r in crossed_replicate_sets(ctx, ("dose", "line"))]

    pending = ctx.runtime.view_state.pending
    assert pending["Bar Plots"]["bar_order"] == ["100 µM", "DMSO", "10 µM"]
    assert pending["Nanowells"]["control"] == "DMSO"
    assert path.read_bytes() == before


def test_the_bars_keep_their_dragged_places(opened):
    from review.features.barplot.controller import ordered_bar_keys

    ctx = opened(view_state=_view())
    view_state.load_from_data_dir(ctx)
    ctx.state.plot.bar_order = ctx.runtime.view_state.pending["Bar Plots"]["bar_order"]
    assert ordered_bar_keys(ctx) == ["100 µM", "DMSO", "10 µM"]
    ctx.runtime.barplot.current_keys = lambda: ordered_bar_keys(ctx)
    assert bar_member_keys(ctx) == ["100 µM", "DMSO", "10 µM"]


def test_a_view_that_does_not_say_what_it_pools_by_is_read_in_the_live_grouping(opened):
    ctx = opened(VEHICLE)
    ctx.state.plot.group_by_variable = "dose"
    state = _view()
    del state["group_by_variable"]
    view_state.restore(ctx, state)
    assert ctx.state.plot.line_order_rsets == ["100 µM", "DMSO", "10 µM"]


def test_a_grouping_no_loaded_well_holds_does_not_decide(opened, caplog):
    """The plots then draw the person's groups, so ``DMSO`` is the group's."""
    vset = sv.VariableSet((_dose("DMSO", "10"),), {"dose": {"H12": "dose0"}})
    ctx = opened(vset, [("DMSO", ["A01"]), ("Other", ["B01"])])
    view_state.restore(ctx, _view())
    assert ctx.state.plot.line_order_rsets == ["100 µM", "DMSO µM", "10 µM"]
    assert "left as it was" in caplog.text


def test_a_saved_plots_record_is_not_changed_by_replaying_it(opened):
    ctx = opened()
    record = _view()
    kept = copy.deepcopy(record)
    view_state.restore(ctx, record)
    assert record == kept
    assert line_member_keys(ctx) == ["100 µM", "DMSO", "10 µM"]


def test_a_view_saved_now_is_read_as_it_is_written(opened):
    """A setting saved for a value since deleted is not handed to the value that once had that name."""
    ctx = opened()
    ctx.state.plot.group_by_variable = "dose"
    ctx.state.plot.line_order_rsets = ["DMSO µM", "100 µM", "DMSO"]
    state = view_state.snapshot(ctx)
    ctx.state.plot.line_order_rsets = []
    view_state.restore(ctx, state)
    assert ctx.state.plot.line_order_rsets == ["DMSO µM", "100 µM", "DMSO"]


def test_the_line_order_section(opened):
    old = {"version": 1, "rsets": ["100 µM", "DMSO µM", "DMSO"], "wells": ["B01", "A01"]}
    ctx = opened(groups=[("DMSO", ["A01"])], line_order=old, view_state=_view())
    line_order.load_from_data_dir(ctx)
    # The saved view pools by dose, so the place is the value's and not the group's.
    assert ctx.state.plot.line_order_rsets == ["100 µM", "DMSO"]
    assert ctx.state.plot.line_order_wells == ["B01", "A01"]
    assert _section(ctx, "line_order") == old

    ctx.state.plot.line_order_rsets = ["DMSO µM", "DMSO"]
    line_order.save_to_data_dir(ctx)
    ctx.state.dataset.persistence_doc = None
    line_order.load_from_data_dir(ctx)
    assert ctx.state.plot.line_order_rsets == ["DMSO µM", "DMSO"]


def _panel(ctx):
    from review.features.batch_export import BarBatchExportPanel
    return BarBatchExportPanel(ctx, None, use_sidebar_groups=False)


def test_an_export_group_keeps_its_member(opened):
    old = {"groups": [{"name": "Doses", "hidden": False, "members": ["100 µM", "DMSO µM"], "solo_wells": ["B01"]}]}
    ctx = opened(export_groups=old, view_state=_view())
    ctx.state.plot.group_by_variable = "dose"
    export_groups.load_from_data_dir(ctx)
    assert [(m.name, m.wells) for m in _panel(ctx)._groups[0].members] == [("100 µM", ["B02"]), ("DMSO", ["A01", "A02"])]
    assert _section(ctx, "export_groups") == old



def test_export_groups_saved_without_being_opened_are_read_as_they_were_written(opened):
    ctx = opened(groups=[("DMSO µM", ["A01"])], export_groups={"groups": [{"name": "G", "members": ["DMSO µM"]}]})

    def members():
        ctx.state.dataset.persistence_doc = None
        export_groups.load_from_data_dir(ctx)
        return ctx.runtime.batch_export.export_groups_doc["groups"][0]["members"]

    assert members() == ["DMSO µM", "DMSO"]
    export_groups.save_to_data_dir(ctx)
    # Without the mark this would be read as the value alone, now that the person's group is gone.
    ctx.state.selection.selections = []
    assert members() == ["DMSO µM", "DMSO"]


def test_an_export_group_saved_now_is_not_read_as_an_older_one(opened):
    ctx = opened()
    ctx.state.selection.selections = [{"id": "g", "name": "DMSO µM", "wells": ["A01"], "hidden": False}]
    from review.domain.plot_members import plot_replicate_sets_loaded
    from review.features.batch_export._saved_groups import deserialize_groups

    panel = _panel(ctx)
    panel._groups = deserialize_groups([{"name": "G", "members": ["DMSO µM"], "solo_wells": []}],
                                       plot_replicate_sets_loaded(ctx), ctx.state.dataset.well_paths)
    panel._save_export_groups_now()
    ctx.state.dataset.persistence_doc = None
    export_groups.load_from_data_dir(ctx)
    assert ctx.runtime.batch_export.export_groups_doc["groups"][0]["members"] == ["DMSO µM"]


@pytest.mark.parametrize("grouping, groups, saved, now", [
    ("dose", [], "DMSO µM", "DMSO"),
    ("dose", [], "10 µM", "10 µM"),
    # Pooled by the person's groups: theirs is what the page draws under that name.
    ("", [("DMSO µM", ["A01", "A02"])], "DMSO µM", "DMSO µM"),
    ("dose", [("DMSO µM", ["A01", "A02"])], "DMSO µM", "DMSO"),
    # Neither is drawn, and it was the name of both.
    ("line", [("DMSO µM", ["A01", "A02"])], "DMSO µM", "DMSO µM"),
    # The page draws a well in no group by what it holds, with the well after it when another holds the same.
    ("", [], "DMSO µM · HeLa", "DMSO · HeLa"),
    ("", [], "DMSO µM · HeLa (A01)", "DMSO · HeLa (A01)"),
    # A group with a generated name is drawn by its wells' labels.
    ("", [("Replicate 2", ["A01", "B01"])], "DMSO µM · HeLa,10 µM · HeLa", "DMSO · HeLa,10 µM · HeLa"),
    # One of another grouping, and one of nothing.
    ("line", [], "DMSO µM", "DMSO"),
    ("line", [], "gone", "gone"),
    ("dose", [], "", ""),
])
def test_the_nanowells_control(opened, grouping, groups, saved, now):
    old = {"view": "statistics", "control": saved}
    ctx = opened(groups=groups, nanowell=old)
    ctx.state.plot.group_by_variable = grouping
    st = ctx.state.feature_slice("nanowell")
    nanowell.load_from_data_dir(ctx)
    assert (st.control, st.view) == (now, "statistics")
    assert _section(ctx, "nanowell") == old

    st.control = "DMSO µM"
    nanowell.save_to_data_dir(ctx)
    ctx.state.dataset.persistence_doc = None
    nanowell.load_from_data_dir(ctx)
    assert st.control == "DMSO µM"


def test_a_group_is_the_control_before_a_lone_well_that_was_called_the_same(opened):
    ctx = opened(sv.VariableSet((_dose("DMSO", "10"),), {"dose": {"A01": "dose0", "B01": "dose1"}}),
                 [("DMSO µM", ["B01"])], nanowell={"control": "DMSO µM"})
    nanowell.load_from_data_dir(ctx)
    assert ctx.state.feature_slice("nanowell").control == "DMSO µM"


def test_a_control_that_could_be_either_of_two_is_left_alone(opened, caplog):
    """Neither is drawn, and one saved name was both: ``A B C`` is ``A B`` with the unit C, and ``A`` with the unit B C."""
    vset = sv.VariableSet((_dose("A B", unit="C", vid="one"), _dose("A", unit="B C", vid="two"), _text("line", "HeLa")),
                          {"one": {"A01": "one0"}, "two": {"A02": "two0"}, "line": {"B01": "line0"}})
    ctx = opened(vset, nanowell={"control": "A B C"})
    ctx.state.plot.group_by_variable = "line"
    # Wells in no group would be named by what they hold; typed labels leave the two names to the variables alone.
    ctx.state.dataset.well_labels = {"A01": "x", "A02": "y"}
    nanowell.load_from_data_dir(ctx)
    assert ctx.state.feature_slice("nanowell").control == "A B C"
    assert "could now be any of" in caplog.text


def test_a_plate_whose_names_did_not_change_is_not_looked_at(opened, monkeypatch):
    from review.persistence import member_names

    monkeypatch.setattr(member_names, "renamed", lambda *a, **k: pytest.fail("nothing to rename"))
    ctx = opened(sv.VariableSet((_dose("1", "10"),), {"dose": {"A01": "dose0"}}))
    state = _view()
    assert member_names.for_view(ctx, state) is state
