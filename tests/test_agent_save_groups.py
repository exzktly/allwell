"""``agent.save_groups`` against a dataset's own ``pipeline_info.json``: what it writes, what it leaves, what it refuses.

The state, the loaders and the writer are the app's; only the window is missing. The dataset is a person's: groups with
colours of their own, one hidden, in an order that is not the plate's, a key a later version might have written, and
gates, labels, notes and a run's record beside them.
"""

from __future__ import annotations

import copy
import json
import threading
from types import SimpleNamespace

import pytest

from agent import open_windows
from agent.protocol import Group, PlateMapProposal, ReadPlateMap, Refused, SavedDefinitions, SaveGroups, jsonable, read_params
from core.open_datasets import WindowRecord
from review.core.app_state import AppState
from review.features.agent.save_groups import save_groups
from review.persistence import _io, line_order, sample_definitions, sample_variables, view_state
from review.persistence.registry import PersistenceRegistry
from tests._agent_request_case import field_image_case

WELLS = ("A01", "A02", "B01", "B02", "C01", "C02")
MINE = {"id": "m1", "name": "Mine", "color": "#123456", "hidden": True, "wells": ["B02", "A02"], "replicates": None,
        "source": "user", "name_is_verbatim": True, "a later version's": {"x": [1.5]}}
CTRL = {"id": "c1", "name": "Ctrl", "color": "#ABCDEF", "hidden": False, "wells": ["B01"], "replicates": None,
        "source": "user"}
LABEL = {"id": "p1", "name": "quick", "wells": ["A01"]}
SAVED = {
    "fluor_tokens": ["w2"], "run_report": {"wells": {"A01": 1}},
    "cell_gating": {"fluor_gates": {"gfp": 115.0}, "thresh_frac_on": {"mcherry": 61.0}},
    "sample_definitions": {"notes": "mine", "schema_version": 2, "selections": [MINE, CTRL], "current_id": "c1",
                           "well_labels": {"A01": "blank", "H12": "edge"}, "plot_groups": [LABEL]},
    "variables": {"schema_version": 1, "variables": [
        {"id": "v1", "name": "Dose", "kind": "number", "unit": "uM", "values": [{"id": "d1", "label": "10", "number": 10.0}]},
        {"id": "v2", "name": "Line", "kind": "text", "unit": "", "values": [{"id": "h", "label": "HeLa", "number": None}]}],
        "assignments": {"v1": {"B01": "d1"}, "v2": {"A01": "h", "H12": "h"}}},
    "after": [3, 1],
}
PERSISTED = {"schema_version": 1, "line_order": {"version": 1, "rsets": ["Ctrl", "Mine"], "wells": []},
             "view_state": {"fc_control": {"kind": "group", "name": "Mine"}},
             "saved_plots": [{"id": "s", "params": {"selections": [{"name": "Ctrl"}]}}]}
MAP = {"variables": [{"name": "Drug", "kind": "text", "unit": "", "values": [
           {"label": "X", "number": None, "wells": ["C02", "D09"]}, {"label": "Y", "number": None, "wells": ["C01"]}]},
           {"name": "Hours", "kind": "number", "unit": "h", "values": [{"label": "2.5", "number": 2.5, "wells": ["C01"]}]}],
       "groups": [{"name": "X", "wells": ["D09", "C02"]}, {"name": "10", "wells": ["C01"]}, {"name": "far", "wells": ["E01"]}]}


def _ctx(folder):
    """The app's state with *folder* loaded into it, as far as groups and variables go."""
    state = AppState()
    state.dataset.data_dir = folder
    state.dataset.well_paths = {w: folder / f"{w}.csv" for w in WELLS}
    ctx = SimpleNamespace(state=state, notify=SimpleNamespace(set_status=lambda _text: None),
                          widgets=SimpleNamespace(get_or_none=lambda _key: None))
    ctx.persistence = PersistenceRegistry(ctx)
    ctx.runtime = SimpleNamespace(fov=SimpleNamespace(observers=[], btns=[]), review=SimpleNamespace(override_version=0),
                                  view_state=SimpleNamespace(pending={}),
                                  batch_export=SimpleNamespace(export_groups_doc=None, inline_state={}))
    sample_definitions.load_from_pipeline_info(ctx)
    sample_variables.load_from_data_dir(ctx)
    return ctx


@pytest.fixture
def plate(tmp_path, monkeypatch):
    # The statistics cache and the window's controls are told of a change, and there are none here.
    monkeypatch.setattr("review.core.selection_controller.invalidate_stats_cache", lambda ctx: None)
    monkeypatch.setattr("review.core.ui_helpers.mirror_notes", lambda ctx, source_key: None)
    folder = tmp_path / "plate"
    folder.mkdir()
    # As the app writes it, so that putting everything back can be the same bytes.
    (folder / "pipeline_info.json").write_text(json.dumps(SAVED, indent=2))
    (folder / "persistence.json").write_text(json.dumps(PERSISTED, indent=2))
    (folder / "A01.csv").write_text("raw")
    with _io.writes_suspended(folder):
        yield folder


def _info(folder) -> dict:
    return json.loads((folder / "pipeline_info.json").read_text())


def _files(folder) -> dict:
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def _ask(ctx, **params) -> dict:
    """Through the wire and back, as the worker is asked and answers."""
    return json.loads(json.dumps(jsonable(save_groups(ctx, read_params(SaveGroups, json.loads(json.dumps(params)))))))


def _names(folder) -> list[tuple]:
    return [(g["name"], g["wells"]) for g in _info(folder)["sample_definitions"]["selections"]]


def test_a_plate_map_is_added_beside_what_the_person_saved(plate):
    ctx, files = _ctx(plate), _files(plate)
    answer = _ask(ctx, plate_map=MAP)
    info = _info(plate)
    # The person's own, to the key and in their order; the map's after them, in the map's order and without its far wells.
    assert info["sample_definitions"]["selections"][:2] == [MINE, CTRL]
    x, ten = info["sample_definitions"]["selections"][2:]
    assert (x["name"], x["wells"], x["source"], x["hidden"]) == ("X", ["C02"], "agent", False)
    # A group whose name is a value is not to be read as a generated one.
    assert (ten["name"], ten["wells"], ten["name_is_verbatim"]) == ("10", ["C01"], True)
    assert len({g["color"] for g in (MINE, CTRL, x, ten)}) == 4 and len({g["id"] for g in (MINE, CTRL, x, ten)}) == 4
    assert info["sample_definitions"]["current_id"] == "c1"
    drug, hours = info["variables"]["variables"][2:]
    assert (drug["name"], [v["label"] for v in drug["values"]]) == ("Drug", ["X", "Y"])
    assert (hours["kind"], hours["unit"], hours["values"][0]["number"]) == ("number", "h", 2.5)
    # A well with no results yet keeps its dose.
    assert info["variables"]["assignments"][drug["id"]] == {
        "C02": drug["values"][0]["id"], "D09": drug["values"][0]["id"], "C01": drug["values"][1]["id"]}
    assert info["variables"]["assignments"]["v2"] == {"A01": "h", "H12": "h"}

    assert answer["wells_only_in_map"] == ["D09", "E01"] and answer["groups_left_out_as_empty"] == ["far"]
    assert answer["changes"] == {"groups_added": ["X", "10"], "groups_removed": [], "groups_renamed": [],
                                 "groups_with_other_wells": [], "labels_changed": [], "variables_added": ["Drug", "Hours"], "variables_removed": [], "variables_changed": []}
    assert answer["still_named_elsewhere"] == [] and answer["after"]["groups"] == info["sample_definitions"]["selections"]

    # Nothing else moved: not another block, not another key of this one, not another file.
    for key in SAVED.keys() - {"sample_definitions", "variables"}:
        assert info[key] == SAVED[key]
    assert list(info) == list(SAVED) and list(info["sample_definitions"]) == list(SAVED["sample_definitions"])
    for key in ("notes", "well_labels", "plot_groups"):
        assert info["sample_definitions"][key] == SAVED["sample_definitions"][key]
    now = _files(plate)
    # The app's own log of what changed is the one file beside it.
    log = now.pop("provenance.jsonl").decode()
    assert "sample_definitions" in log and "variables" in log
    assert {k: v for k, v in now.items() if k != "pipeline_info.json"} == {
        k: v for k, v in files.items() if k != "pipeline_info.json"}
    # What the next figure is drawn with is what was saved, in the person's line order.
    assert [g["name"] for g in ctx.state.selection.selections] == ["Ctrl", "Mine", "X", "10"]
    assert [v.name for v in ctx.state.selection.variables.variables] == ["Dose", "Line", "Drug", "Hours"]


def test_before_puts_everything_back_byte_for_byte(plate):
    ctx, original = _ctx(plate), (plate / "pipeline_info.json").read_bytes()
    first = _ask(ctx, plate_map=MAP, remove=["Mine"], rename=[{"name": "Ctrl", "new_name": "C"}], remove_variables=["Dose"])
    assert (plate / "pipeline_info.json").read_bytes() != original
    # A client that is not Python writes 10.0 as 10.
    before = json.loads(json.dumps(first["before"]).replace("10.0", "10"))
    assert before != first["before"] or "10.0" not in json.dumps(before)
    undone = _ask(ctx, restore=before)
    assert (plate / "pipeline_info.json").read_bytes() == original
    assert undone["changes"]["groups_removed"] == ["X", "10"] and undone["changes"]["groups_added"] == ["Mine"]
    assert undone["changes"]["groups_renamed"] == [{"from": "C", "to": "Ctrl"}]
    assert undone["changes"]["variables_added"] == ["Dose"]
    assert undone["after"] == first["before"]
    # And the undoing can be undone.
    _ask(ctx, restore=undone["before"])
    assert _names(plate) == [("C", ["B01"]), ("X", ["C02"]), ("10", ["C01"])]


@pytest.mark.parametrize("block, left", [
    (None, None),
    # Labels a person typed since are not the groups' to take away.
    ({"schema_version": 2, "well_labels": {"A01": "blank"}, "notes": "", "plot_groups": []},) * 2,
])
def test_before_of_a_dataset_with_no_groups_leaves_none(plate, block, left):
    bare = {k: v for k, v in SAVED.items() if k not in ("sample_definitions", "variables")}
    if block:
        bare["sample_definitions"] = block
    (plate / "pipeline_info.json").write_text(json.dumps(bare, indent=2))
    original = (plate / "pipeline_info.json").read_bytes()
    ctx = _ctx(plate)
    added = _ask(ctx, plate_map=MAP)
    assert (added["before"]["groups"], added["before"]["variables"]) == (None, None)
    block = _info(plate)["sample_definitions"]
    assert block["schema_version"] == 2 and block["current_id"] == block["selections"][0]["id"]
    _ask(ctx, restore=added["before"])
    assert (plate / "pipeline_info.json").read_bytes() == original
    assert _info(plate).get("sample_definitions") == left
    assert ctx.state.selection.selections == [] and ctx.state.selection.variables.variables == ()


def test_each_edit_keeps_the_rest_of_the_group(plate):
    ctx = _ctx(plate)
    answer = _ask(ctx, replace=[{"name": "Mine", "wells": ["C01", "A02", "C01"]}],
                  rename=[{"name": "Mine", "new_name": "Ctrl"}, {"name": "Ctrl", "new_name": "Mine"}],
                  add=[{"name": "new", "wells": ["C02", "A01"]}])
    first, second, new = _info(plate)["sample_definitions"]["selections"]
    # The mark said the old name was made from the variables.
    assert first == {**{k: v for k, v in MINE.items() if k != "name_is_verbatim"}, "name": "Ctrl", "wells": ["C01", "A02"]}
    assert second == {**CTRL, "name": "Mine"}
    assert (new["name"], new["wells"], new["source"]) == ("new", ["C02", "A01"], "agent") and "name_is_verbatim" not in new
    assert answer["changes"]["groups_with_other_wells"] == [
        {"name": "Ctrl", "wells_added": ["C01"], "wells_taken_out": ["B02"]}]
    assert answer["changes"]["groups_renamed"] == [{"from": "Mine", "to": "Ctrl"}, {"from": "Ctrl", "to": "Mine"}]
    assert _info(plate)["variables"] == SAVED["variables"]


def test_the_group_marked_current_moves_only_when_it_is_gone(plate):
    ctx = _ctx(plate)
    _ask(ctx, remove=["Mine"])
    assert _info(plate)["sample_definitions"]["current_id"] == "c1"
    _ask(ctx, add=[{"name": "a", "wells": ["A01"]}], remove=["Ctrl"])
    block = _info(plate)["sample_definitions"]
    assert block["current_id"] == block["selections"][0]["id"] and _names(plate) == [("a", ["A01"])]
    _ask(ctx, remove=["a"])
    assert (_info(plate)["sample_definitions"]["selections"], _info(plate)["sample_definitions"]["current_id"]) == ([], "")
    assert ctx.state.selection.selections == []


@pytest.mark.parametrize("marked", [{"current_id": None}, {}])
def test_a_file_that_marks_no_group_current_is_put_back_as_it_was(plate, marked):
    groups = {"schema_version": 2, **marked, "selections": [MINE, CTRL], "well_labels": {}, "notes": "", "plot_groups": []}
    (plate / "pipeline_info.json").write_text(json.dumps({**SAVED, "sample_definitions": groups}, indent=2))
    ctx, original = _ctx(plate), (plate / "pipeline_info.json").read_bytes()
    first = _ask(ctx, plate_map=MAP)
    assert first["after"]["current_group_id"] is None
    _ask(ctx, restore=first["before"])
    assert (plate / "pipeline_info.json").read_bytes() == original


def test_a_mark_made_since_is_taken_off_by_the_before_that_had_none(plate):
    unmarked = {**SAVED["sample_definitions"], "current_id": None}
    (plate / "pipeline_info.json").write_text(json.dumps({**SAVED, "sample_definitions": unmarked}, indent=2))
    original = (plate / "pipeline_info.json").read_bytes()
    before = _ask(_ctx(plate), remove=["Ctrl"])["before"]
    marked = _info(plate)
    marked["sample_definitions"]["current_id"] = "m1"
    (plate / "pipeline_info.json").write_text(json.dumps(marked, indent=2))
    _ask(_ctx(plate), restore=before)
    assert (plate / "pipeline_info.json").read_bytes() == original


def test_a_part_that_was_not_asked_about_is_not_made_or_written_again(plate):
    """Groups alone leave the variables' block as the file has it, a key of a later version included, or not there; and
    the other way round."""
    later = {**SAVED, "variables": {**SAVED["variables"], "a later version's": 1}}
    (plate / "pipeline_info.json").write_text(json.dumps(later))
    _ask(_ctx(plate), remove=["Mine"])
    assert _info(plate)["variables"] == later["variables"]
    bare = {k: v for k, v in SAVED.items() if k not in ("sample_definitions", "variables")}
    (plate / "pipeline_info.json").write_text(json.dumps(bare))
    _ask(_ctx(plate), add=[{"name": "n", "wells": ["A01"]}])
    assert "variables" not in _info(plate)
    (plate / "pipeline_info.json").write_text(json.dumps(bare))
    _ask(_ctx(plate), plate_map={**MAP, "groups": []})
    assert "sample_definitions" not in _info(plate) and len(_info(plate)["variables"]["variables"]) == 2


def test_a_new_group_is_not_given_a_colour_the_person_uses(plate):
    ctx = _ctx(plate)
    _ask(ctx, add=[{"name": "n", "wells": ["C01"]}])
    given = _info(plate)["sample_definitions"]["selections"][2]["color"]
    theirs = {**SAVED["sample_definitions"], "selections": [MINE, {**CTRL, "color": given}]}
    (plate / "pipeline_info.json").write_text(json.dumps({**SAVED, "sample_definitions": theirs}))
    _ask(_ctx(plate), add=[{"name": "n", "wells": ["C01"]}])
    assert _info(plate)["sample_definitions"]["selections"][2]["color"] not in (given, MINE["color"])


def test_a_name_that_other_settings_still_use_is_told(plate):
    ctx = _ctx(plate)
    answer = _ask(ctx, remove=["Mine"], rename=[{"name": "Ctrl", "new_name": "C"}])
    # The saved plot has its own copy of its groups, so it is not one of them.
    # The renamed one took its settings with it; the removed one has nothing to give them to.
    assert answer["still_named_elsewhere"] == [{"group": "Mine", "in": ["line_order", "view_state"]}]
    assert answer["renamed_in_settings"] == ["line_order"]


def _set(name):
    return {"kind": "set", "name": name}


#: The settings of ``persistence.json`` that name a group, in the shapes the app writes them, with one of every kind that
#: does not name this group: a well called what the group is called, and a well's own entry.
SETTINGS = {
    "line_order": {"version": 1, "rsets": ["Mine", "gone", "Ctrl"], "wells": ["B01"], "unit_on_numbers_only": True},
    "view_state": {
        "unit_on_numbers_only": True, "group_by_variable": "", "line_order_rsets": ["Mine", "Ctrl"],
        "fold_change": {"vs_control_on": True, "control": _set("Ctrl"), "control_label": "Ctrl", "control_mode": "per_member",
                        "control_map": {"Mine": _set("Ctrl"), "Ctrl": {"kind": "well", "name": "Ctrl"}}},
        "tabs": {"Bar Plots": {"bar_order": ["Mine", "Ctrl"], "x": 1}, "Response Curves": {"control": "Ctrl"}}},
    "nanowell": {"control": "Ctrl", "unit_on_numbers_only": True},
    "export_groups": {"bar": [{"name": "Ctrl", "members": ["Ctrl", "Mine"], "unit_on_numbers_only": True}]},
    "saved_plots": [{"id": "s", "params": {"line_order_rsets": ["Ctrl"], "selections": [{"name": "Ctrl"}]}}],
}


def _settings(folder, **changes):
    (folder / "persistence.json").write_text(json.dumps({"schema_version": 1, **SETTINGS, **changes}, indent=2))
    return json.loads((folder / "persistence.json").read_text())


def test_a_renamed_group_keeps_its_place_and_its_part_in_every_saved_setting(plate):
    was = _settings(plate)
    ctx = _ctx(plate)
    # As the load of a dataset does; the rest of a view needs the window.
    view_state._apply_fold_change(ctx, was["view_state"]["fold_change"])
    answer = _ask(ctx, rename=[{"name": "Ctrl", "new_name": "Vehicle"}])
    now = json.loads((plate / "persistence.json").read_text())
    assert now["line_order"]["rsets"] == ["Mine", "gone", "Vehicle"] and now["line_order"]["wells"] == ["B01"]
    assert now["view_state"] == {
        **was["view_state"], "line_order_rsets": ["Mine", "Vehicle"],
        "fold_change": {**was["view_state"]["fold_change"], "control": _set("Vehicle"), "control_label": "Vehicle",
                        "control_map": {"Mine": _set("Vehicle"), "Vehicle": {"kind": "well", "name": "Ctrl"}}},
        "tabs": {"Bar Plots": {"bar_order": ["Mine", "Vehicle"], "x": 1}, "Response Curves": {"control": "Vehicle"}}}
    assert now["nanowell"]["control"] == "Vehicle"
    # What a person called an export group is not the name of the group in it.
    assert now["export_groups"]["bar"] == [{"name": "Ctrl", "members": ["Vehicle", "Mine"], "unit_on_numbers_only": True}]
    assert now["saved_plots"] == was["saved_plots"]
    assert answer["renamed_in_settings"] == ["export_groups", "line_order", "nanowell", "view_state"]
    # The next figure of this process is drawn with them too: the groups in the saved order, the control by its new name.
    assert [g["name"] for g in ctx.state.selection.selections] == ["Mine", "Vehicle"]
    assert ctx.state.plot.fc_control.name == "Vehicle" and set(ctx.state.plot.fc_control_map) == {"Mine", "Vehicle"}
    # And a window that opens the dataset reads the same.
    again = _ctx(plate)
    line_order.load_from_data_dir(again)
    assert again.state.plot.line_order_rsets == ["Mine", "gone", "Vehicle"]
    # Undone, the settings say what they said.
    _ask(ctx, restore=answer["before"])
    assert json.loads((plate / "persistence.json").read_text()) == was


def test_two_groups_that_swap_names_swap_their_places(plate):
    _settings(plate)
    answer = _ask(_ctx(plate), rename=[{"name": "Ctrl", "new_name": "Mine"}, {"name": "Mine", "new_name": "Ctrl"}])
    now = json.loads((plate / "persistence.json").read_text())
    assert now["line_order"]["rsets"] == ["Ctrl", "gone", "Mine"]
    assert now["view_state"]["fold_change"]["control_map"] == {"Ctrl": _set("Mine"), "Mine": {"kind": "well", "name": "Ctrl"}}
    assert answer["still_named_elsewhere"] == []


def test_a_name_that_is_a_variables_value_is_not_the_group_s(plate):
    """A view that pools by dose names doses. One is called what a group was called, and it is still that dose."""
    pooled = copy.deepcopy(SAVED)
    pooled["sample_definitions"]["selections"][1]["name"] = "10 uM"
    (plate / "pipeline_info.json").write_text(json.dumps(pooled))
    view = {**SETTINGS["view_state"], "group_by_variable": "v1", "line_order_rsets": ["10 uM"]}
    was = _settings(plate, view_state=view)
    answer = _ask(_ctx(plate), rename=[{"name": "10 uM", "new_name": "Treated"}])
    assert json.loads((plate / "persistence.json").read_text())["view_state"] == was["view_state"]
    assert answer["still_named_elsewhere"] == [{"group": "10 uM", "in": ["view_state"]}]


def test_settings_that_cannot_be_written_leave_the_groups_saved_and_are_told(plate, monkeypatch):
    from review.features.agent import save_groups as module
    was, write = _settings(plate), module.replace_blocks

    def refuse(ctx, path, *args, **kwargs):
        if path.name == "persistence.json":
            raise OSError("disk full")
        write(ctx, path, *args, **kwargs)

    monkeypatch.setattr(module, "replace_blocks", refuse)
    answer = _ask(_ctx(plate), rename=[{"name": "Ctrl", "new_name": "Vehicle"}])
    assert _names(plate)[1][0] == "Vehicle" and json.loads((plate / "persistence.json").read_text()) == was
    assert answer["renamed_in_settings"] == []
    assert [(row["group"], sorted(row["in"])) for row in answer["still_named_elsewhere"]] == [
        ("Ctrl", ["export_groups", "line_order", "nanowell", "view_state"])]


@pytest.mark.parametrize("words, params", [
    ("Nothing was asked for", {}),
    ("No saved group is called 'Treated'. Saved groups: 'Mine', 'Ctrl'.", {"remove": ["Treated"]}),
    ("No saved group is called 'x'.", {"replace": [{"name": "x", "wells": ["A01"]}]}),
    ("No saved group is called 'x'.", {"rename": [{"name": "x", "new_name": "y"}]}),
    ("'Mine' is changed in two ways", {"remove": ["Mine"], "rename": [{"name": "Mine", "new_name": "y"}]}),
    ("'Mine' is changed in two ways", {"remove": ["Mine"], "replace": [{"name": "Mine", "wells": ["A01"]}]}),
    ("'Mine' is changed in two ways", {"remove": ["Mine", "Mine"]}),
    ("'Mine' is changed in two ways", {"replace": [{"name": "Mine", "wells": ["A01"]}, {"name": "Mine", "wells": ["A02"]}]}),
    ("'Mine' is changed in two ways", {"rename": [{"name": "Mine", "new_name": "y"}, {"name": "Mine", "new_name": "z"}]}),
    ("Group 'e' has no wells.", {"add": [{"name": "e", "wells": []}]}),
    ("The dataset has no well D09, H12, named in group 'far'.", {"add": [{"name": "far", "wells": ["H12", "A01", "D09"]}]}),
    ("The dataset has no well D09, named in group 'Mine'.", {"replace": [{"name": "Mine", "wells": ["D09"]}]}),
    ("A group needs a name.", {"add": [{"name": "  ", "wells": ["A01"]}]}),
    ("A group needs a name.", {"rename": [{"name": "Mine", "new_name": ""}]}),
    ("There would be two groups called 'Ctrl'.", {"add": [{"name": " Ctrl", "wells": ["A01"]}]}),
    ("There would be two groups called 'Ctrl'.", {"rename": [{"name": "Mine", "new_name": "Ctrl"}]}),
    ("Well B02 would be in both 'Mine' and 'n'", {"add": [{"name": "n", "wells": ["A01", "B02"]}]}),
    ("Well A02 would be in both 'Mine' and 'Ctrl'", {"replace": [{"name": "Ctrl", "wells": ["A02"]}]}),
    ("Well B01 would be in both 'Ctrl' and 'Z'", {"replace": [{"name": "Mine", "wells": ["B01"]}],
                                                  "rename": [{"name": "Mine", "new_name": "Z"}]}),
    ("Well A01 would be in both 'p' and 'q'", {"add": [{"name": "p", "wells": ["A01"]}, {"name": "q", "wells": ["A01"]}]}),
    ("No sample variable is called 'dose'. Saved variables: 'Dose', 'Line'.", {"remove_variables": ["dose"]}),
    ("The dataset already has a sample variable called 'dose'.", {"plate_map": {"groups": [], "variables": [
        {"name": "dose", "kind": "number", "unit": "", "values": []}]}}),
    ("The value 'ten' of 'New' is not one read_plate_map gives.", {"plate_map": {"groups": [], "variables": [
        {"name": "New", "kind": "number", "unit": "", "values": [{"label": "ten", "number": 10.0, "wells": ["A01"]}]}]}}),
    ("The value '1.0' of 'New' is not one read_plate_map gives.", {"plate_map": {"groups": [], "variables": [
        {"name": "New", "kind": "number", "unit": "", "values": [{"label": "1", "number": 1.0, "wells": ["A01"]},
                                                                 {"label": "1.0", "number": 1.0, "wells": ["A02"]}]}]}}),
    ("say in kind whether", {"set_variables": [{"name": "New", "values": []}]}),
    ("A variable needs a name", {"set_variables": [{"name": " ", "kind": "text"}]}),
    ("names a variable twice", {"set_variables": [{"name": "Dose"}, {"name": "dose "}]}),
    ("given more than once for A01", {"set_variables": [{"name": "Dose", "values": [{"label": "1", "wells": ["A01"]},
                                                                                   {"label": None, "wells": ["A01"]}]}]}),
    ("no well D09, named for 'Dose'", {"set_variables": [{"name": "Dose", "values": [{"label": "1", "wells": ["D09"]}]}]}),
    ("'10 nM' is in another unit than 'Dose', which is in uM", {"set_variables": [
        {"name": "Dose", "values": [{"label": "10 nM", "wells": ["A01"]}]}]}),
    ("only a number has a unit", {"set_variables": [{"name": "Line", "unit": "uM"}]}),
    ("has no label", {"set_variables": [{"name": "Line", "values": [{"label": " ", "wells": ["A01"]}]}]}),
    ("No sample variable is called 'Nope'", {"groups_from_variables": ["Nope"]}),
    ("no group to make", {"remove_variables": ["Line"], "set_variables": [{"name": "Line", "kind": "text"}],
                          "groups_from_variables": ["Line"]}),
    ("Well B01 would be in both 'Ctrl' and '10 uM'", {"groups_from_variables": ["Dose"]}),
    ("cannot be combined", {"remove": ["Mine"], "restore": {"dataset": "", "groups": None, "current_group_id": None,
                                                              "variables": None}}),
    ("restore holds the groups of /other", {"restore": {"dataset": "/other", "groups": None, "current_group_id": None,
                                                        "variables": None}}),
])
def test_what_cannot_be_made_is_refused_and_nothing_is_written(plate, words, params):
    ctx, files = _ctx(plate), _files(plate)
    live = copy.deepcopy((ctx.state.selection.selections, ctx.state.selection.variables))
    with pytest.raises(Refused) as refused:
        _ask(ctx, **params)
    assert words in str(refused.value)
    assert _files(plate) == files and (ctx.state.selection.selections, ctx.state.selection.variables) == live


def test_a_restore_that_is_not_a_before_is_refused(plate):
    ctx, files = _ctx(plate), _files(plate)
    for groups in ([MINE, {**CTRL, "id": "m1"}], [{**CTRL, "name": ""}], [{"id": "z", "name": "z", "wells": "A01"}]):
        with pytest.raises(Refused, match="not as All-Well saves them"):
            save_groups(ctx, SaveGroups(restore=SavedDefinitions(str(plate), groups, None, None)))
    assert _files(plate) == files


def test_a_well_two_of_the_persons_groups_share_does_not_block_another_edit(plate):
    """All-Well keeps a well in one group, but a file can say otherwise, and that is not this request's to judge."""
    shared = {**SAVED, "sample_definitions": {**SAVED["sample_definitions"], "selections": [MINE, {**CTRL, "wells": ["A02"]}]}}
    (plate / "pipeline_info.json").write_text(json.dumps(shared))
    _ask(_ctx(plate), add=[{"name": "n", "wells": ["C01"]}])
    assert _names(plate) == [("Mine", ["B02", "A02"]), ("Ctrl", ["A02"]), ("n", ["C01"])]


@pytest.mark.parametrize("block", ["sample_definitions", "variables"])
def test_a_change_made_by_another_program_is_not_written_over(plate, block):
    ctx = _ctx(plate)
    theirs = _info(plate)
    theirs[block]["schema_version"] = 7
    (plate / "pipeline_info.json").write_text(json.dumps(theirs))
    files = _files(plate)
    with pytest.raises(Refused, match="changed by another program since it was opened here, so nothing was saved"):
        _ask(ctx, remove=["Mine"])
    assert _files(plate) == files


def test_nothing_is_saved_while_a_window_has_the_dataset_open(plate, tmp_path):
    ctx, window, files = _ctx(plate), WindowRecord(), _files(plate)
    assert open_windows.seen(plate) == {"open": False, "note": open_windows.NOT_OPEN}
    # Opened since the dataset was described, by another name.
    (tmp_path / "link").symlink_to(plate)
    window.holds(tmp_path / "link")
    assert open_windows.seen(plate) == {"open": True, "note": open_windows.OPEN}
    for params in ({"remove": ["Mine"]}, {"restore": {
            "dataset": str(plate), "groups": None, "current_group_id": None, "variables": None}}):
        with pytest.raises(Refused) as refused:
            _ask(ctx, **params)
        assert str(refused.value) == open_windows.REFUSED and _files(plate) == files
    # Another window's own dataset is no reason, and neither is one that was closed.
    window.holds(tmp_path)
    assert _ask(ctx, remove=["Mine"])["note"] == open_windows.SAVED
    window.holds(plate)
    window.close()
    _ask(ctx, remove=["Ctrl"])
    assert _names(plate) == []


def test_another_block_written_by_another_program_is_kept(plate):
    ctx, theirs = _ctx(plate), _info(plate)
    theirs["cell_gating"] = {"fluor_gates": {"gfp": 7.0}}
    (plate / "pipeline_info.json").write_text(json.dumps(theirs))
    _ask(ctx, remove=["Mine"])
    assert _info(plate)["cell_gating"] == {"fluor_gates": {"gfp": 7.0}} and _names(plate) == [("Ctrl", ["B01"])]


def test_a_dataset_that_cannot_hold_groups_says_so(plate):
    old = {"rep_sets": [{"name": "a", "wells": ["A01"]}], "schema_version": 1}
    for block in (old, {**SAVED["sample_definitions"], "rep_sets": old["rep_sets"]}):
        (plate / "pipeline_info.json").write_text(json.dumps({"sample_definitions": block}))
        files = _files(plate)
        with pytest.raises(Refused, match="saved in an older form that this request cannot edit"):
            _ask(_ctx(plate), add=[{"name": "n", "wells": ["A01"]}])
        assert _files(plate) == files
    # A block the loader could not read at all is the app's to leave alone, and so is it here.
    (plate / "pipeline_info.json").write_text(json.dumps(SAVED))
    ctx = _ctx(plate)
    ctx.state.selection.v2_writes_disabled = True
    with pytest.raises(Refused, match="saved in an older form"):
        _ask(ctx, remove=["Mine"])
    ctx.state.selection.v2_writes_disabled = False
    (plate / "pipeline_info.json").unlink()
    with pytest.raises(Refused, match="has no pipeline_info.json"):
        _ask(ctx, add=[{"name": "n", "wells": ["A01"]}])
    assert not (plate / "pipeline_info.json").exists()


def test_a_file_that_cannot_be_written_is_a_refusal_that_says_so(plate, monkeypatch):
    ctx, files = _ctx(plate), _files(plate)
    monkeypatch.setattr("review.persistence.checked_update.update_json_atomic", lambda *a, **k: False)
    with pytest.raises(Refused, match="could not be saved, and nothing was changed"):
        _ask(ctx, remove=["Mine"])
    assert _files(plate) == files and [g["name"] for g in ctx.state.selection.selections] == ["Mine", "Ctrl"]


def test_only_the_one_file_passes_the_suspension(plate):
    info, other = plate / "pipeline_info.json", plate / "persistence.json"
    assert _io.is_suspended(info)
    with _io.writes_allowed(info):
        assert not _io.is_suspended(info) and _io.is_suspended(other)
        with _io.writes_allowed(info):
            pass
        assert not _io.is_suspended(info), "an inner use closed the outer one's"
    assert _io.is_suspended(info)


def test_a_save_that_was_waiting_does_not_land_with_it(plate, monkeypatch):
    """The app's saves are written by a thread of their own, and one aimed at this file while it is open to this request
    would put the window's state in it."""
    ctx, info = _ctx(plate), plate / "pipeline_info.json"
    opened, tried = threading.Event(), threading.Event()

    def the_windows_save():
        opened.wait(1)
        try:
            info.write_text("the window's") if not _io.is_suspended(info) else None
        finally:
            tried.set()

    def write_slowly(*args, **kwargs):
        opened.set()
        assert tried.wait(5)
        return _io.update_json_atomic(*args, **kwargs)

    monkeypatch.setattr("review.persistence.checked_update.update_json_atomic", write_slowly)
    ctx.persistence._enqueue("notes", the_windows_save)
    _ask(ctx, remove=["Mine"])
    assert _info(plate)["after"] == [3, 1] and _names(plate) == [("Ctrl", ["B01"])]


def test_a_far_well_that_only_a_variable_names_is_listed_too(plate):
    drug = {"name": "Drug", "kind": "text", "unit": "", "values": [{"label": "X", "number": None, "wells": ["C02", "G07"]}]}
    answer = _ask(_ctx(plate), plate_map={"variables": [drug], "groups": [{"name": "X", "wells": ["C02"]}]})
    assert answer["wells_only_in_map"] == ["G07"]


def test_a_setting_kept_under_the_groups_name_is_told_too(plate):
    (plate / "persistence.json").write_text(json.dumps({"schema_version": 1, "view_state": {"colours": {"Mine": "#111111"}}}))
    assert _ask(_ctx(plate), remove=["Mine"])["still_named_elsewhere"] == [{"group": "Mine", "in": ["view_state"]}]


def test_the_proposal_a_map_gives_is_the_one_that_is_taken(plate, tmp_path):
    """Read and saved with nothing in between but the wire, decimal commas and a dose that is not a number included."""
    from review.features.agent.plate_map import read_plate_map

    path = tmp_path / "map.csv"
    path.write_text("Well;Drug;Dose (uM)\nC2;X;0,5\nC1;X;DMSO\nA1;Y;10\n")
    ctx = _ctx(plate)
    asked = ReadPlateMap(path=str(path), decimal_mark=",")
    proposal = jsonable(read_plate_map(ctx, asked)["proposal"])
    assert isinstance(read_params(PlateMapProposal, proposal), PlateMapProposal)
    _ask(ctx, plate_map=proposal, remove_variables=["Dose"])
    now = {v.name: v for v in ctx.state.selection.variables.variables}
    assert [(v.label, v.number) for v in now["Dose"].values if v.number is not None] == [("0.5", 0.5), ("10", 10.0)]
    assert [(g["name"], g["wells"]) for g in proposal["groups"]] == _names(plate)[2:]
    assert Group(**proposal["groups"][0]).wells


def test_the_saved_order_is_read_against_the_variables_just_put_back(plate):
    """The order was saved when a unit was written on every value, and the variable it names comes back in this request."""
    dose = {"id": "v1", "name": "Dose", "kind": "number", "unit": "uM", "values": [
        {"id": "d0", "label": "DMSO", "number": None}, {"id": "d1", "label": "10", "number": 10.0}]}
    (plate / "pipeline_info.json").write_text(json.dumps({**SAVED, "variables": {
        "schema_version": 1, "variables": [dose], "assignments": {"v1": {"A01": "d0", "B01": "d1"}}}}))
    (plate / "persistence.json").write_text(json.dumps({**PERSISTED, "line_order": {
        "version": 1, "rsets": ["10 uM", "DMSO uM"], "wells": []}}))
    ctx = _ctx(plate)
    removed = _ask(ctx, remove_variables=["Dose"])
    assert ctx.state.plot.line_order_rsets == ["10 uM", "DMSO uM"]
    _ask(ctx, restore=removed["before"])
    assert ctx.state.plot.line_order_rsets == ["10 uM", "DMSO"]


def _values(folder, name) -> dict:
    """``well -> label`` of a saved variable, read from the file."""
    block = _info(folder)["variables"]
    (variable,) = [v for v in block["variables"] if v["name"] == name]
    labels = {v["id"]: v["label"] for v in variable["values"]}
    return {well: labels[i] for well, i in block["assignments"].get(variable["id"], {}).items()}


def test_a_variable_told_in_words_is_made_and_a_saved_one_changes_on_the_wells_named(plate):
    ctx, before = _ctx(plate), _files(plate)
    got = _ask(ctx, set_variables=[
        {"name": "Drug", "kind": "text", "values": [{"label": "DMSO", "wells": ["A01", "A02"]}, {"label": "TNF", "wells": ["C01"]}]},
        # As describe_dataset spells the saved value, as a new amount with the unit, and as no value.
        {"name": "dose", "values": [{"label": "10 uM", "wells": ["A02"]}, {"label": "0.5 µM", "wells": ["C02"]},
                                    {"label": "vehicle", "wells": ["A01"]}, {"label": None, "wells": ["B01"]}]}])
    assert _values(plate, "Drug") == {"A01": "DMSO", "A02": "DMSO", "C01": "TNF"}
    assert _values(plate, "Dose") == {"A02": "10", "C02": "0.5", "A01": "vehicle"}
    assert _values(plate, "Line") == {"A01": "HeLa", "H12": "HeLa"}, "one that was not named is left"
    (dose,) = [v for v in _info(plate)["variables"]["variables"] if v["name"] == "Dose"]
    assert [(v["label"], v["number"]) for v in dose["values"]] == [("10", 10.0), ("0.5", 0.5), ("vehicle", None)]
    assert got["changes"]["variables_added"] == ["Drug"]
    assert got["changes"]["variables_changed"] == [{"name": "Dose", "kind": "number", "unit": "uM", "wells": [
        {"well": "A01", "from": None, "to": "vehicle"}, {"well": "A02", "from": None, "to": "10 uM"},
        {"well": "B01", "from": "10 uM", "to": None}, {"well": "C02", "from": None, "to": "0.5 uM"}]}]
    assert _names(plate) == [("Mine", ["B02", "A02"]), ("Ctrl", ["B01"])]
    _ask(ctx, restore=got["before"])
    assert _files(plate)["pipeline_info.json"] == before["pipeline_info.json"]


def test_the_kind_and_unit_of_a_saved_variable_can_change(plate):
    ctx = _ctx(plate)
    _ask(ctx, set_variables=[{"name": "Dose", "unit": "nM"}])
    assert [v["unit"] for v in _info(plate)["variables"]["variables"]] == ["nM", ""]
    _ask(ctx, set_variables=[{"name": "Dose", "kind": "text"}])
    (dose, _line) = _info(plate)["variables"]["variables"]
    assert (dose["kind"], dose["unit"], dose["values"][0]["number"]) == ("text", "", None)


def test_groups_follow_from_the_variables_named(plate):
    ctx = _ctx(plate)
    lines = {"name": "Line", "values": [{"label": "U2OS", "wells": ["C01", "C02", "B02"]}, {"label": "HeLa", "wells": ["A02", "B01"]}]}
    doses = {"name": "Dose", "values": [{"label": "1", "wells": ["B02", "A02"]}, {"label": "10", "wells": ["C02", "C01"]}]}
    got = _ask(ctx, set_variables=[lines, doses], remove=["Mine", "Ctrl"], groups_from_variables=["Line"])
    assert _names(plate) == [("HeLa", ["A01", "A02", "B01"]), ("U2OS", ["B02", "C01", "C02"])] and got["wells_without_a_value"] == []
    # Doses are told apart once they are named, in the order of the variables' values; A01 has a line and no dose.
    _ask(ctx, remove=["HeLa", "U2OS"], groups_from_variables=["Dose", "Line"])
    assert dict(_names(plate)) == {"10 uM · HeLa": ["B01"], "10 uM · U2OS": ["C01", "C02"], "1 uM · HeLa": ["A02"],
                                   "1 uM · U2OS": ["B02"], "HeLa (A01)": ["A01"]}
    got = _ask(ctx, remove=[name for name, _wells in _names(plate)], groups_from_variables=["dose"])
    assert dict(_names(plate)) == {"10 uM": ["B01", "C01", "C02"], "1 uM": ["A02", "B02"]}
    assert got["wells_without_a_value"] == ["A01"]


def test_groups_from_every_variable_are_the_pages(plate):
    """What *Make replicates from variables* makes of the same dataset."""
    from review.features.home.groups.controller import replicates_from_variables

    ctx = _ctx(plate)
    _ask(ctx, set_variables=[{"name": "Dose", "values": [{"label": "1", "wells": ["B02", "A02", "A01"]}]}])
    sets, left_out = replicates_from_variables(ctx)
    got = _ask(ctx, remove=["Mine", "Ctrl"], groups_from_variables=["Dose", "Line"])
    assert _names(plate) == [(s.name, s.wells) for s in sets] and len(sets) == 3 and got["wells_without_a_value"] == left_out == ["C01", "C02"]
    assert [g.get("name_is_verbatim", False) for g in _info(plate)["sample_definitions"]["selections"]] == [
        s.name_is_verbatim for s in sets]


# ── well labels ──────────────────────────────────────────────────────────────
def test_labels_are_set_and_taken_away_and_put_back_with_nothing_else_moved(plate):
    was = _info(plate)
    answer = _ask(_ctx(plate), set_labels={"B01": "  WT,  24 h ", "A01": ""})
    now = _info(plate)
    assert now["sample_definitions"]["well_labels"] == {"H12": "edge", "B01": "WT, 24 h"}
    assert {**now["sample_definitions"], "well_labels": 0} == {**was["sample_definitions"], "well_labels": 0} and now["variables"] == was["variables"]
    assert answer["changes"]["labels_changed"] == [{"well": "A01", "from": "blank", "to": None}, {"well": "B01", "from": None, "to": "WT, 24 h"}]
    _ask(_ctx(plate), restore=answer["before"])
    assert _info(plate) == was


def test_a_label_is_what_the_app_then_calls_the_well(plate):
    from review.domain.selections_model import well_display_label

    ctx = _ctx(plate)
    _ask(ctx, set_labels={"B01": "WT"})
    assert well_display_label(ctx, "B01") == "WT" and ctx.state.dataset.well_labels["A01"] == "blank"
    _ask(ctx, set_labels={"B01": "", "H12": ""})
    assert ctx.state.dataset.well_labels == {"A01": "blank"}, "one taken away is gone from the open dataset too"


def test_a_before_from_a_version_without_labels_leaves_them(plate):
    before = _ask(_ctx(plate), remove=["Ctrl"])["before"]
    del before["well_labels"]
    _ask(_ctx(plate), restore=before)
    assert _info(plate)["sample_definitions"]["well_labels"] == SAVED["sample_definitions"]["well_labels"]


@pytest.mark.parametrize("asked, says", [({"Z9": "x"}, "Unknown well in set_labels 'Z9'"), ({"B01": ""}, "B01 has no label to take away")])
def test_a_label_for_no_well_or_none_to_take_is_refused(plate, asked, says):
    before = _files(plate)
    with pytest.raises(Refused, match=says):
        _ask(_ctx(plate), set_labels=asked)
    assert _files(plate) == before


# ── removing a value and ordering the values ───────────────────────────────

def _four_doses(folder) -> None:
    """Dose gets four values, two of them used, in an order that is neither by number nor by label."""
    info = copy.deepcopy(SAVED)
    dose = info["variables"]["variables"][0]
    dose["values"] = [{"id": i, "label": label, "number": number} for i, label, number in
                      (("d1", "10", 10.0), ("d2", "1", 1.0), ("d3", "100", 100.0), ("d4", "vehicle", None))]
    info["variables"]["assignments"]["v1"] = {"B01": "d1", "A01": "d2", "C02": "d2", "A02": "d4"}
    (folder / "pipeline_info.json").write_text(json.dumps(info, indent=2))


def _dose(folder) -> list[str]:
    (dose,) = [v for v in _info(folder)["variables"]["variables"] if v["name"] == "Dose"]
    return [v["label"] for v in dose["values"]]


def test_the_values_of_a_variable_are_put_in_the_order_given_and_put_back(plate):
    _four_doses(plate)
    ctx, before = _ctx(plate), _files(plate)
    got = _ask(ctx, set_variables=[{"name": "dose", "value_order": ["vehicle", "100", "1", "10 µM"]}])
    assert _dose(plate) == ["vehicle", "100", "1", "10"]
    assert _values(plate, "Dose") == {"B01": "10", "A01": "1", "C02": "1", "A02": "vehicle"}, "no well changes"
    assert got["changes"]["variables_changed"] == [{
        "name": "Dose", "kind": "number", "unit": "uM", "wells": [],
        "values_before": ["10", "1", "100", "vehicle"], "values": ["vehicle", "100", "1", "10"]}]
    _ask(ctx, restore=got["before"])
    assert _files(plate)["pipeline_info.json"] == before["pipeline_info.json"]


def test_a_removed_value_leaves_its_wells_without_one_and_is_put_back(plate):
    _four_doses(plate)
    ctx, before = _ctx(plate), _files(plate)
    # By another spelling of the same amount, and two at once, one of them in use by two wells.
    got = _ask(ctx, set_variables=[{"name": "Dose", "remove_values": ["1 uM", "100", "1"]}])
    assert _dose(plate) == ["10", "vehicle"]
    assert _info(plate)["variables"]["assignments"]["v1"] == {"B01": "d1", "A02": "d4"}
    assert _info(plate)["variables"]["assignments"]["v2"] == {"A01": "h", "H12": "h"}
    assert got["changes"]["variables_changed"] == [{
        "name": "Dose", "kind": "number", "unit": "uM",
        "wells": [{"well": "A01", "from": "1 uM", "to": None}, {"well": "C02", "from": "1 uM", "to": None}],
        "values_before": ["10", "1", "100", "vehicle"], "values": ["10", "vehicle"]}]
    _ask(ctx, restore=got["before"])
    assert _files(plate)["pipeline_info.json"] == before["pipeline_info.json"]


def test_the_last_value_can_be_removed_and_the_variable_stays(plate):
    ctx, before = _ctx(plate), _files(plate)
    got = _ask(ctx, set_variables=[{"name": "Line", "remove_values": ["hela"]}])
    (_dose_, line) = _info(plate)["variables"]["variables"]
    assert (line["name"], line["values"]) == ("Line", [])
    assert _info(plate)["variables"]["assignments"]["v2"] == {}
    _ask(ctx, restore=got["before"])
    assert _files(plate)["pipeline_info.json"] == before["pipeline_info.json"]


def test_removing_adding_and_ordering_in_one_request(plate):
    _four_doses(plate)
    ctx = _ctx(plate)
    _ask(ctx, set_variables=[{"name": "Dose", "remove_values": ["10", "100"], "value_order": ["5", "vehicle", "1"],
                              "values": [{"label": "5", "wells": ["B01"]}]}])
    assert _dose(plate) == ["5", "vehicle", "1"]
    assert _values(plate, "Dose") == {"B01": "5", "A01": "1", "C02": "1", "A02": "vehicle"}


@pytest.mark.parametrize("asked, said", [
    ({"remove_values": ["7"]}, "'Dose' has no value '7'. It has: '10', '1', '100', 'vehicle'."),
    ({"remove_values": ["10 nM"]}, "'Dose' has no value '10 nM'."),
    ({"remove_values": ["10"], "values": [{"label": "10 uM", "wells": ["A02"]}]}, "is both removed and given to wells"),
    ({"value_order": ["1", "10", "100"]}, "name every value of 'Dose' once"),
    ({"value_order": ["1", "1", "10", "100"]}, "name every value of 'Dose' once"),
    ({"value_order": ["1", "10", "100", "vehicle", "7"]}, "has no value '7'"),
    ({"remove_values": ["10"], "value_order": ["10", "1", "100", "vehicle"]}, "has no value '10'"),
])
def test_an_order_or_a_removal_that_cannot_be_made_saves_nothing(plate, asked, said):
    _four_doses(plate)
    ctx, before = _ctx(plate), _files(plate)
    with pytest.raises(Refused) as caught:
        _ask(ctx, set_variables=[{"name": "Dose", **asked}])
    assert said in str(caught.value)
    assert _files(plate) == before


def test_an_undo_sent_after_another_change_puts_back_what_it_holds(plate):
    _four_doses(plate)
    ctx, files = _ctx(plate), _files(plate)
    first = _ask(ctx, set_variables=[{"name": "Dose", "remove_values": ["1"]}])
    _ask(ctx, set_variables=[{"name": "Line", "remove_values": ["HeLa"]}])
    _ask(ctx, restore=first["before"])
    assert _files(plate)["pipeline_info.json"] == files["pipeline_info.json"], "the later change goes too"


def test_the_pages_buttons_and_the_request_save_the_same(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QWidget

    from review.features.home.variables.tab_view import build_variables_subtab
    from tests.test_one_plate_on_the_sample_map import _Registry

    monkeypatch.setattr("review.core.selection_controller.invalidate_stats_cache", lambda ctx: None)
    monkeypatch.setattr("review.core.ui_helpers.mirror_notes", lambda ctx, source_key: None)
    folders = [tmp_path / "pressed", tmp_path / "asked"]
    for folder in folders:
        folder.mkdir()
        _four_doses(folder)
        (folder / "persistence.json").write_text(json.dumps(PERSISTED))

    pressed = _ctx(folders[0])
    pressed.persistence.register("sample_variables", save=sample_variables.save_to_data_dir)
    pressed.widgets = _Registry()
    pressed.features = SimpleNamespace(call=lambda *a, **k: None)
    frame = QWidget()
    qtbot.addWidget(frame)
    build_variables_subtab(pressed, frame)
    w = pressed.widgets.get_or_none
    w("_var_list").setCurrentRow(0)
    for row, button in ((3, "_var_value_up"), (2, "_var_value_up"), (2, "_var_value_remove")):
        w("_var_values").setCurrentRow(row)
        w(button).click()
    pressed.persistence.flush_all()

    with _io.writes_suspended(folders[1]):
        _ask(_ctx(folders[1]), set_variables=[
            {"name": "Dose", "remove_values": ["1"], "value_order": ["10", "vehicle", "100"]}])

    assert _dose(folders[0]) == ["10", "vehicle", "100"]
    assert json.dumps(_info(folders[0])["variables"]) == json.dumps(_info(folders[1])["variables"])


def test_the_values_are_ordered_and_removed_through_the_workers_dispatch(qtbot, tmp_path):
    with field_image_case(qtbot, tmp_path / "plate") as case:
        one, two = sorted(case.ctx.state.dataset.well_paths)[:2]
        case.ask("save_groups", set_variables=[{"name": "Drug", "kind": "text", "values": [
            {"label": "a", "wells": [one]}, {"label": "b", "wells": [two]}, {"label": "c", "wells": []}]}])
        info = tmp_path / "plate" / "out" / "pipeline_info.json"
        was = info.read_bytes()
        got = case.ask("save_groups", set_variables=[{"name": "Drug", "remove_values": ["b"], "value_order": ["c", "a"]}])
        (drug,) = json.loads(info.read_text())["variables"]["variables"]
        assert [v["label"] for v in drug["values"]] == ["c", "a"]
        assert got["changes"]["variables_changed"][0]["wells"] == [{"well": two, "from": "b", "to": None}]
        assert "has no value 'b'" in case.refused("save_groups", set_variables=[{"name": "Drug", "remove_values": ["b"]}])
        case.ask("save_groups", restore=got["before"])
        assert info.read_bytes() == was
