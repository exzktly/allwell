"""The dataset's saved lists of cells through an agent (``review/features/agent/cell_lists.py``), against its own file."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from agent import open_windows
from agent.protocol import ReadCellLists, Refused, SaveCellList, encode_result, read_params
from review.core import cell_sets
from review.data.data_loading import df_included_mask, get_rows
from review.persistence import _io
from review.persistence import cell_sets as on_disk
from tests.fixtures.field_image_dataset import build_field_image_dataset
from tests.test_agent_field_image import opened

ONE, TWO = ({"well": "A01", "fov": "1", "timepoint_h": 24.0, "cell": n} for n in (1, 2))
FAR = {"well": "B02", "fov": "2", "timepoint_h": 48.0, "cell": 2}


@pytest.fixture
def plate(tmp_path):
    return build_field_image_dataset(tmp_path / "plate")


@pytest.fixture
def ctx(qtbot, plate, monkeypatch):
    """The dataset with two lists of the person's own, open as the worker has it: nothing else may be written."""
    monkeypatch.setattr("review.core.selection_controller.invalidate_stats_cache", lambda ctx: None)
    ctx = opened(qtbot, plate)
    object.__setattr__(ctx, "persistence", SimpleNamespace(schedule_save=lambda *_a: None, flush_all=lambda: None))
    cell_sets.add_set(ctx, [("A01", "1", "24h", 1), ("A01", "1", "24h", 3)], name="Lasso", source="lasso · Spatial map", note="odd ones")
    cell_sets.add_set(ctx, [("B02", "1", "48h", 4)], name="Last")
    on_disk.save_to_data_dir(ctx)
    on_disk.load_from_data_dir(ctx)
    with _io.writes_suspended(plate / "out"):
        yield ctx


def ask(ctx, **asked) -> dict:
    got = ctx.features.query("agent.save_cell_list", ctx, read_params(SaveCellList, json.loads(json.dumps(asked))))
    return json.loads(encode_result(1, got))["result"]


def read(ctx, **asked) -> dict:
    got = ctx.features.query("agent.cell_lists", ctx, read_params(ReadCellLists, asked))
    return json.loads(encode_result(1, got))["result"]


def refused(call, ctx, **asked) -> str:
    with pytest.raises(Refused) as caught:
        call(ctx, **asked)
    return str(caught.value)


def file_of(ctx) -> dict:
    return json.loads(on_disk.path_for(ctx).read_text(encoding="utf-8"))


def test_the_lists_and_the_cells_of_one(ctx):
    lasso, last = read(ctx)["lists"]
    assert (lasso["name"], lasso["cells"], lasso["wells"], lasso["source"], lasso["note"], lasso["left_out"], lasso["in_force"]) == (
        "Lasso", 2, ["A01"], "lasso · Spatial map", "odd ones", None, [])
    assert lasso["created"] and (last["name"], last["cells"]) == ("Last", 1)
    got = read(ctx, name="Lasso")
    assert got["list"] == lasso and got["cells_not_listed"] == 0
    assert got["cells"] == [{**ONE, "cell": n, "usable": True} for n in (1, 3)]
    assert read(ctx, name="Lasso", skip=1, count=1)["cells"] == [{**ONE, "cell": 3, "usable": True}]
    assert read(ctx, name="Lasso", count=1)["cells_not_listed"] == 1
    ctx.state.cell_sets.stale, ctx.state.cell_sets.exclude = {"Lasso": {"A01": 2}}, "Lasso"
    got = read(ctx, name="Lasso")
    assert got["list"]["left_out"].startswith("stale: 2 of 2 cells") and got["list"]["in_force"] == ["excluded from analysis"]
    assert [c["usable"] for c in got["cells"]] == [False, False]


@pytest.mark.parametrize("asked, says", [
    ({"name": "Mine"}, "Unknown saved list of cells 'Mine'"), ({"skip": 3}, "count and skip are of one list's cells. Name the list."),
    ({"name": "Lasso", "count": 0}, "count must be from 1 to 1000"), ({"name": "Lasso", "count": 1001}, "count must be from 1 to 1000"),
    ({"name": "Lasso", "skip": -1}, "count must be from 1 to 1000, and skip cannot be negative.")])
def test_what_cannot_be_read_is_refused(ctx, asked, says):
    assert refused(read, ctx, **asked).startswith(says)


def test_cells_are_put_on_and_taken_off_and_the_change_is_undone_to_the_byte(ctx):
    path = on_disk.path_for(ctx)
    was, before = path.read_bytes(), file_of(ctx)
    said = ask(ctx, name="Lasso", add=[TWO, FAR], remove=[ONE])
    now = file_of(ctx)
    assert (said["cells_before"], said["cells_added"], said["cells_removed"], said["list"]["cells"]) == (2, 2, 1, 3)
    assert said["changes_results"] is False and said["saved_to"] == str(path)
    assert now["sets"][0]["cells"] == [["A01", "1", "24", "2"], ["A01", "1", "24", "3"], ["B02", "2", "48", "2"]]
    assert set(now["sets"][0]["fingerprints"]) == {"A01", "B02"} and all(now["sets"][0]["fingerprints"].values())
    assert {k: v for k, v in now["sets"][0].items() if k not in ("cells", "fingerprints")} == {
        k: v for k, v in before["sets"][0].items() if k not in ("cells", "fingerprints")}
    assert now["sets"][1] == before["sets"][1] and [s.name for s in cell_sets.sets(ctx)] == ["Lasso", "Last"]
    assert "cells" not in said["before"]["saved"], "a long list is not sent back whole"
    undone = ask(ctx, restore=said["before"])
    assert path.read_bytes() == was and (undone["cells_added"], undone["cells_removed"]) == (1, 2)
    ask(ctx, restore=undone["before"])
    assert file_of(ctx) == now, "and undoing that is the change again"


def test_a_new_list_is_the_agents_and_goes_when_it_is_undone(ctx):
    was = on_disk.path_for(ctx).read_bytes()
    said = ask(ctx, name="Bright", add=[ONE, FAR], note="the brightest")
    row = file_of(ctx)["sets"][2]
    assert (row["name"], row["source"], row["note"], len(row["cells"])) == ("Bright", "AI assistant", "the brightest", 2)
    assert said["before"]["saved"] is None and said["cells_before"] == 0
    assert ask(ctx, restore=said["before"])["list"] is None and on_disk.path_for(ctx).read_bytes() == was


def test_a_list_left_without_cells_is_gone_and_comes_back_in_its_place(ctx):
    was = on_disk.path_for(ctx).read_bytes()
    said = ask(ctx, name="Lasso", remove=[ONE, {**ONE, "cell": 3}])
    assert said["list"] is None and [r["name"] for r in file_of(ctx)["sets"]] == ["Last"]
    ask(ctx, restore=said["before"])
    assert on_disk.path_for(ctx).read_bytes() == was


def test_the_first_list_of_a_dataset_makes_the_file(ctx):
    on_disk.path_for(ctx).unlink()
    on_disk.load_from_data_dir(ctx)
    ask(ctx, name="Bright", add=[ONE])
    assert [r["name"] for r in file_of(ctx)["sets"]] == ["Bright"] and file_of(ctx)["version"] == 1


def test_a_list_left_out_of_every_analysis_changes_the_results_and_cannot_be_emptied(ctx):
    path = on_disk.path_for(ctx)
    path.write_text(json.dumps({**file_of(ctx), "exclude": "Lasso", "highlight": "Last"}))
    on_disk.load_from_data_dir(ctx)
    said = ask(ctx, name="Lasso", add=[TWO])
    assert said["changes_results"] is True and file_of(ctx)["exclude"] == "Lasso" and file_of(ctx)["highlight"] == "Last"
    rows = get_rows(ctx, "A01")
    here = rows[(rows.fov.astype(str) == "1") & (rows.timepoint_hours == 24)]
    assert [int(n) for n, kept in zip(here.nucleus_id, df_included_mask(here)) if kept] == [], "all four are left out now"
    everything = [{**ONE, "cell": n} for n in (1, 2, 3)]
    assert refused(ask, ctx, name="Lasso", remove=everything) == (
        "This would take Lasso away, and it is excluded from analysis. The person can end that on the Saved Cells page.")
    assert "highlighted on Scatter" in refused(ask, ctx, name="Last", remove=[{**FAR, "fov": "1", "cell": 4}])


@pytest.mark.parametrize("asked, says", [
    ({"add": [ONE]}, "Give the list's name."), ({"name": " ", "add": [ONE]}, "Give the list's name."),
    ({"name": " Lasso", "add": [TWO]}, "Give the list's name."), ({"name": "Lasso"}, "Name cells to add or to remove."),
    ({"name": "Mine", "remove": [ONE]}, "Unknown saved list of cells 'Mine'"),
    ({"name": "Lasso", "add": [TWO], "note": "x"}, "note is of a new list, and Lasso is there already."),
    ({"name": "Lasso", "add": [ONE]}, "Cell 1 of A01, field 1, 24 h is on Lasso already."),
    ({"name": "Lasso", "remove": [TWO]}, "Cell 2 of A01, field 1, 24 h is not on Lasso."),
    ({"name": "Lasso", "add": [TWO], "remove": [TWO]}, "Cell 2 of A01, field 1, 24 h is both added and removed."),
    ({"name": "Lasso", "add": [TWO, TWO]}, "Cell 2 of A01, field 1, 24 h is named twice."),
    ({"name": "Lasso", "add": [{**ONE, "cell": 77}]}, "Cell 77 of A01, field 1, 24 h is not in the table."),
    ({"name": "Lasso", "add": [{**ONE, "well": "H12"}]}, "Unknown well 'H12'."),
    ({"name": "Lasso", "add": [{**ONE, "timepoint_h": 30}]}, "Unknown timepoint 30"),
    ({"name": "Lasso", "add": [{**ONE, "cell": n} for n in range(1001)]}, "One request changes at most 1000 cells."),
])
def test_what_cannot_be_changed_is_refused_and_nothing_is_written(ctx, asked, says):
    was = on_disk.path_for(ctx).read_bytes()
    assert refused(ask, ctx, **asked).startswith(says)
    assert on_disk.path_for(ctx).read_bytes() == was


def test_a_well_segmented_again_takes_no_more_cells(ctx):
    ctx.state.cell_sets.stale = {"Lasso": {"A01": 2}}
    assert refused(ask, ctx, name="Lasso", add=[TWO]).startswith("A01 was segmented again since Lasso was saved")


def test_a_change_drops_the_numbers_that_were_worked_out_before_it(ctx, monkeypatch):
    dropped = []
    monkeypatch.setattr("review.core.selection_controller.invalidate_stats_cache", dropped.append)
    ask(ctx, name="Lasso", add=[TWO])
    assert len(dropped) == 1 and dropped[0] is ctx


def test_a_change_made_elsewhere_is_never_written_over(ctx):
    path = on_disk.path_for(ctx)
    doc = file_of(ctx)
    theirs = json.dumps({**doc, "sets": [{**doc["sets"][0], "note": "theirs"}, doc["sets"][1]]})
    path.write_text(theirs)
    assert "were changed since this dataset was opened here" in refused(ask, ctx, name="Lasso", add=[TWO])
    path.write_text(json.dumps({**doc, "exclude": "Last"}))
    assert "were changed since this dataset was opened here" in refused(ask, ctx, name="Lasso", add=[TWO])
    path.write_text(json.dumps({**doc, "sets": [*doc["sets"], {"cells": []}]}))
    assert "is damaged" in refused(ask, ctx, name="Lasso", add=[TWO])
    path.write_text("{")
    assert "could not be read" in refused(ask, ctx, name="Lasso", add=[TWO]) and path.read_text() == "{"


def test_an_undo_is_refused_once_the_list_was_changed_again(ctx):
    first = ask(ctx, name="Lasso", add=[TWO])["before"]
    ask(ctx, name="Lasso", add=[{**ONE, "cell": 4}])
    was = on_disk.path_for(ctx).read_bytes()
    assert refused(ask, ctx, restore=first).startswith("Lasso was changed again since, so the earlier change cannot be undone by itself.")
    assert refused(ask, ctx, restore=first, name="Lasso") == "restore goes with nothing else."
    assert refused(ask, ctx, restore={**first, "dataset": "/d"}) == "This is what /d held, and another dataset is open."
    assert on_disk.path_for(ctx).read_bytes() == was


def test_an_undo_after_as_many_other_changes_is_refused_too(ctx):
    first = ask(ctx, name="Lasso", add=[TWO])["before"]
    ask(ctx, name="Lasso", add=[{**ONE, "cell": 4}], remove=[TWO])
    assert "was changed again since" in refused(ask, ctx, restore=first)
    ask(ctx, name="Mine", add=[ONE, TWO])
    first = ask(ctx, name="Mine", remove=[TWO])["before"]
    ask(ctx, name="Mine", add=[TWO], remove=[ONE])
    assert "was changed again since" in refused(ask, ctx, restore=first), "the cell to put back is there already"


def test_nothing_is_saved_while_a_window_has_the_dataset_open(ctx, monkeypatch):
    was = on_disk.path_for(ctx).read_bytes()

    def open_there(_folder):
        raise Refused("It is open.")
    monkeypatch.setattr(open_windows, "refuse_if_open", open_there)
    assert refused(ask, ctx, name="Lasso", add=[TWO]) == "It is open." and on_disk.path_for(ctx).read_bytes() == was
