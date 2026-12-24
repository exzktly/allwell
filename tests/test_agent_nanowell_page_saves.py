"""``agent.save_nanowell_settings``: how the Nanowells page opens, saved in the dataset and put back
(``review/features/nanowell/_agent_save.py``).

What was saved is read back by a page of its own, opened on the folder as the app opens it.
"""

from __future__ import annotations

import hashlib
import json
import shutil

import pytest

pytest.importorskip("PySide6")

from tests._minimal_shell import load_dataset, minimal_shell  # noqa: E402
from tests.fixtures import nanowell_address_dataset as painted  # noqa: E402
from tests.test_agent_nanowells import answer, page_state, refused  # noqa: E402

BLOCK = {"view": "array", "metric": "n", "moving": 5, "windows": {"n|time": {"kept": "as it is"}}, "subset": {"match": "all", "conditions": [
    {"field": "ring", "op": "le", "a": 4}]}, "a key of a later version": [1, 2]}


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return painted.build(tmp_path_factory.mktemp("saves"))


@pytest.fixture
def folder(plate, tmp_path):
    return shutil.copytree(plate, tmp_path / "copy") / "out"


@pytest.fixture
def opens(qtbot, folder):
    def open_it():
        from review.persistence.registry import PersistenceRegistry

        ctx, _window = minimal_shell(qtbot, saves=True)
        object.__setattr__(ctx, "persistence", PersistenceRegistry(ctx))
        load_dataset(ctx, folder)
        return ctx
    return open_it


def held(folder) -> dict:
    return json.loads((folder / "persistence.json").read_text())


def write(folder, **blocks) -> bytes:
    path = folder / "persistence.json"
    path.write_text(json.dumps({"schema_version": 1, **blocks}, indent=2))
    return path.read_bytes()


def save(ctx, settings=None, **asked) -> dict:
    return answer(ctx, "save_nanowell_settings", **({"settings": settings} if settings else {}), **asked)


def digest(root) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(root.rglob("*")) if p.is_file()}


def test_what_is_saved_is_how_the_page_opens_and_nothing_else_is_written(opens, folder):
    ctx, before = opens(), digest(folder.parent)
    got = save(ctx, {"metric": "count_fc", "moving": 3, "cohort": True})
    assert {(c["name"], c["was"], c["is"]) for c in got["changes"]} >= {("metric", "n", "count_fc"), ("cohort", False, True)}
    assert got["before"] == {"dataset": str(folder), "settings": None} and got["restored"] is False
    after = digest(folder.parent)
    assert {k for k in after if after[k] != before.get(k)} == {"out/persistence.json"}
    st = page_state(opens())
    assert (st.metric, st.moving, st.cohort) == ("count_fc", 3, True)
    assert page_state(ctx).metric == "count_fc", "the program that saved it goes on with what it saved"
    # A block without a Subset opens with every nanowell, so the first one saved holds the page's default.
    from review.features.nanowell import subset_compute as ss

    assert st.subset == ss.DEFAULT and st.view == page_state(ctx).view == "distribution"


def test_a_block_that_is_there_keeps_all_that_was_not_set(opens, folder):
    others = {"view_state": {"x": 1}, "saved_plots": [{"id": "s"}]}
    before = write(folder, nanowell=BLOCK, **others)
    got = save(opens(), {"cohort": True})
    now = held(folder)
    assert {k: v for k, v in now.items() if k in others} == others
    assert {k: v for k, v in now["nanowell"].items() if k in BLOCK} == BLOCK and now["nanowell"]["cohort"] is True
    assert got["before"]["settings"] == BLOCK
    back = save(opens(), restore=got["before"])
    assert back["restored"] is True and back["changes"] is None
    assert json.loads(before) == held(folder)


def test_a_dataset_with_no_settings_can_be_put_back_to_none(opens, folder):
    write(folder, view_state={"x": 1})
    ctx = opens()
    first = save(ctx, {"cohort": True})
    second = save(ctx, {"moving": 3})
    save(ctx, restore=second["before"])
    assert (page_state(opens()).cohort, page_state(opens()).moving) == (True, page_state(ctx).__class__().moving)
    save(ctx, restore=first["before"])
    assert held(folder) == {"schema_version": 1, "view_state": {"x": 1}}
    assert "as they were before that change already" in refused(save, ctx, restore=first["before"])


def test_the_quality_filters_and_the_pages_settings_are_saved_beside_each_other(opens, folder):
    """They lie in one file and are saved by two requests: neither loses, or puts back, what the other wrote."""
    from tests.test_agent_nanowells import draw

    ctx = opens()
    where = "save_cell_rules saves it, as the quality filters nanowell_focus and nanowell_focus_percent"
    assert where in refused(save, ctx, {"rim_focus": False})
    used = lambda **kw: draw(ctx, groups=[{"name": "One", "wells": ["A01"]}], metric="n", timepoint_h=24, **kw)["values"][0]["nanowells"]  # noqa: E731
    focused = used()
    page = save(ctx, {"excluded_wells": ["A02"]})
    rules = answer(ctx, "save_cell_rules", cells={"quality": {"nanowell_focus": False}})
    assert held(folder)["nanowell"]["excluded_wells"] == ["A02"]
    unfocused = used()
    assert unfocused > focused, "the figure counts by the filter now saved"
    assert used(settings={"rim_focus": True}) == focused, "a figure's own setting goes before the dataset's"
    second = save(ctx, {"baseline": "First measurable"})
    assert "Nanowell" not in second["changes"][0]["name"] and used() == unfocused
    answer(ctx, "save_cell_rules", restore=rules["before"])
    assert used() == focused and held(folder)["nanowell"]["baseline"] == "first_measurable"
    save(ctx, restore=page["before"])
    assert "nanowell" not in held(folder) and page_state(opens()).excluded_wells == []


def test_the_settings_of_each_picture_are_saved_by_its_kind(opens, folder):
    ctx = opens()
    save(ctx, {"layer_cells": True, "array_image": "tiles"}, kind="Nanowell array")
    save(ctx, {"popout_layout": "hex", "popout_sort": "n"}, kind="Nanowell gallery")
    save(ctx, {"extremes_n": 2, "image_channel": "GFP"}, kind="Nanowell extremes")
    save(ctx, {"stats_test": "ks", "stats_unit": "wells"}, kind="Nanowell test")
    save(ctx, {"excluded_wells": ["A02"]})
    st = page_state(opens())
    assert (st.layers.cells, st.layers.image, st.popout_layout, st.composite_sort) == (True, "tiles", "hex", "n")
    assert (st.extremes_n, st.image_channel, st.stats_test, st.stats_unit, st.excluded_wells) == (2, "GFP", "ks", "wells", ["A02"])
    assert (st.view, st.popout_source) == ("distribution", "selected"), "saving a setting of a view does not turn the page to it"


def test_the_first_setting_saved_of_the_gallery_leaves_the_rest_of_the_page_as_it_opens(opens, folder):
    save(opens(), {"popout_layout": "hex"}, kind="Nanowell gallery")
    from review.features.nanowell.state import NanowellState

    now = {k: v for k, v in held(folder)["nanowell"].items() if v != NanowellState().to_config().get(k)}
    assert {k: v for k, v in now.items() if k in NanowellState().to_config()} == {"popout_layout": "hex"}


def test_a_display_range_is_saved_and_is_then_the_saved_window(opens):
    ctx = opens()
    got = save(ctx, {"image_channel": "GFP", "display_range_value": [100, 9000]}, kind="Nanowell extremes")
    assert {"name": "display_range_value", "label": "Display range", "was": [], "is": [100.0, 9000.0]} in got["changes"]
    crop = {"nanowells": [{"well": "A01", "q": 0, "r": 0}], "timepoints_h": [24]}
    fresh = opens()
    window = answer(fresh, "nanowell_image", channel="GFP", **crop)["drawn"]["window"]
    assert (window["low"], window["high"]) == (100.0, 9000.0)
    assert "No Display range is saved" in refused(answer, fresh, "nanowell_image", channel="phase", saved_window=True, **crop)
    save(fresh, {"image_channel": "GFP", "display_range_value": []}, kind="Nanowell extremes")
    assert not page_state(opens()).display_ranges


def test_a_figure_is_what_the_page_would_draw_with_what_was_saved(opens):
    ctx = opens()
    asked = {"groups": [{"name": "g", "wells": ["A01", "A02"]}], "metric": "count_fc", "timepoint_h": 24}
    plain = answer(ctx, "draw_nanowells", **asked)["drawn"]
    save(ctx, {"excluded_wells": ["A02"]})
    for opened in (ctx, opens()):
        got = answer(opened, "draw_nanowells", **asked)["drawn"]
        assert got["values"] == [r for r in plain["values"] if r["well"] == "A01"] and len(plain["values"]) == 2
        assert {(r["name"], r["from"]) for r in got["settings_in_force"]} == {("excluded_wells", "the dataset")}


@pytest.mark.parametrize("asked, words", [
    ({}, "Nothing was asked for"),
    ({"settings": {"cohort": False}}, "The page has these settings already"),
    ({"settings": {"movin": 3}}, "Unknown setting of Nanowells 'movin'"),
    ({"settings": {"moving": 99}}, "moving must be from 1"),
    ({"settings": {"layer_cells": True}}, 'nanowell_view with view "array"'),
    ({"settings": {"rim_focus": False}}, "it is a quality filter of the dataset"),
    ({"settings": {"subset_choice": "Everything"}}, "for the person to choose on the page"),
    ({"settings": {"decor_colour_by": "Dose"}}, "decor_colour_by"),
    ({"settings": {"cohort": True}, "restore": {"dataset": "here", "settings": None}}, "cannot be combined"),
    ({"kind": "Nanowell test", "restore": {"dataset": "here", "settings": None}}, "cannot be combined"),
    ({"restore": {"dataset": "/elsewhere", "settings": None}}, "restore holds the settings of /elsewhere"),
    ({"restore": {"dataset": "here", "settings": {"bins": 3}}}, "it holds no setting of the Nanowells page"),
])
def test_what_cannot_be_saved_is_refused_and_nothing_is_written(opens, folder, asked, words):
    ctx, before = opens(), digest(folder)
    if asked.get("restore", {}).get("dataset") == "here":
        asked = asked | {"restore": asked["restore"] | {"dataset": str(folder)}}
    assert words in refused(save, ctx, **asked)
    assert digest(folder) == before


def test_settings_another_program_changed_meanwhile_are_not_written_over(opens, folder):
    write(folder, nanowell=BLOCK)
    ctx = opens()
    now = write(folder, nanowell=BLOCK | {"metric": "c"})
    assert "changed by another program" in refused(save, ctx, {"cohort": True})
    assert (folder / "persistence.json").read_bytes() == now


def test_nothing_is_saved_under_an_open_window(opens, folder, monkeypatch):
    from agent import open_windows
    from agent.protocol import Refused

    def shown(_folder):
        raise Refused("open in a window")

    ctx, before = opens(), digest(folder)
    monkeypatch.setattr(open_windows, "refuse_if_open", shown)
    assert "open in a window" in refused(save, ctx, {"cohort": True})
    assert digest(folder) == before


def test_a_file_this_version_cannot_read_is_left_alone(opens, folder):
    (folder / "persistence.json").write_text('{"schema_version": 999, "nanowell": {}}')
    ctx, before = opens(), digest(folder)
    assert "cannot be read by this version" in refused(save, ctx, {"cohort": True})
    assert digest(folder) == before


def test_a_write_that_fails_says_nothing_was_saved(opens, folder, monkeypatch):
    from review.features.nanowell import _agent_save

    def full(*_a, **_k):
        raise OSError("No space left on device")

    ctx = opens()
    monkeypatch.setattr(_agent_save, "replace_blocks", full)
    assert "could not be written, so nothing was saved: No space left" in refused(save, ctx, {"cohort": True})
    assert page_state(ctx).cohort is False
