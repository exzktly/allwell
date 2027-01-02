"""Two windows on one dataset: a save does not replace what the other window has saved since, and one window alone is
never told that anything was.

Two real shells, ``load_controller.load_directory``, the real savers and real files.
"""

from __future__ import annotations

import json
import random
import threading

import pytest

pytest.importorskip("PySide6")

from review.core import cell_gating_controller, cell_sets, load_controller  # noqa: E402
from review.core import view_state_controller as view_state  # noqa: E402
from review.domain.ratio_models import ratios_from_dict  # noqa: E402
from review.domain.sample_variables import from_block  # noqa: E402
from review.persistence import _doc, _io, keep_copy  # noqa: E402
from review.persistence.checked_update import ABSENT, replace_blocks  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_damaged_curation_file_is_kept import (  # noqa: E402
    _edit_exclusions, _row, _save_line_order, triage,
)
from tests.test_a_dataset_load_that_fails_part_way import build_shell  # noqa: E402
from tests.test_saved_blocks_and_rows_are_kept import GOOD_BLOCKS, _dataset, _selection  # noqa: E402

DOC = _doc.PERSISTENCE_FILENAME
INFO = "pipeline_info.json"
KEPT_DOC = "persistence.replaced-1.json"
CHANGED = "was changed by another window or program after this dataset was opened"


def _window(qtbot, monkeypatch, root):
    ctx, window, said = build_shell(qtbot, monkeypatch)
    load_controller.load_directory(ctx, root)
    return ctx, window, said


def _root(tmp_path, name="x", doc=None):
    return _dataset(tmp_path, name, doc={} if doc is None else doc)


#: A ratio and a line order in the form this build writes them, so that a window which saves one it has not changed
#: saves what it read.
def _stored_ratio(name):
    return [{"name": name, "numerator_channel": "gfp", "numerator_metric": "mean_intensity", "denominator_channel": "nir",
             "denominator_metric": "mean_intensity", "epsilon": 1.0}]


def _stored_order(*wells):
    return {"version": 1, "rsets": [], "wells": list(wells), "unit_on_numbers_only": True}


def _document(root, name=DOC):
    return json.loads((root / name).read_text())


def _copies(root):
    return sorted(p.name for p in root.glob("*.replaced-*")) + sorted(p.name for p in root.glob("*.unreadable-*"))


def _kept(said):
    return [line for line in said if "It was kept as" in line]


def _ratio(name):
    return [{"name": name, "numerator_channel": "gfp", "denominator_channel": "nir", "epsilon": 1.0}]


def _save_ratio(ctx, window, name):
    ctx.state.channel.ratio_metrics = ratios_from_dict(_ratio(name))
    window._persistence.save("ratios")
    ctx.persistence.flush_all()


def _ratio_names(root, name=DOC):
    return [r["name"] for r in _document(root, name).get("ratios") or []]


def _exclude(ctx, number):
    assert triage.exclude_fields(ctx, [_row(fov=str(number))], "debris") == 1


def _decide(ctx, number):
    assert triage.accept(ctx, [_row(fov=str(number))], "seen") == 1


def _override(ctx, window, nucleus, included="0"):
    ctx.runtime.review.included_overrides[("A01", "1", "24", str(nucleus))] = included
    window._persistence.save("cell_overrides")


def _new_set(ctx, _window, name):
    cell_sets.add_set(ctx, [("A01", "1", "24", "1")], name=name)
    ctx.persistence.flush_all()


#: The two files of their own: how a cell of one is changed, the file, and the text that shows whose change is in it.
OWN = {
    "overrides": ("cell_overrides", "cell_overrides.json", _override, ("11", "22")),
    "saved cells": ("cell_sets", "cell_sets.json", _new_set, ("FIRST", "SECOND")),
}


# ── persistence.json ─────────────────────────────────────────────────────────

def test_the_other_window_s_exclusion_stays_when_a_line_order_is_saved(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path)
    one, w1, said1 = _window(qtbot, monkeypatch, root)
    _save_line_order(one, w1, "A01")
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    _edit_exclusions(one)
    one.persistence.flush_all()
    theirs = _document(root)["field_exclusions"]

    _save_line_order(two, w2, "A02")

    assert _document(root)["field_exclusions"] == theirs and _document(root)["line_order"]["wells"] == ["A02"]
    assert _copies(root) == [] and _kept(said1 + said2) == []


def test_windows_that_save_sections_of_their_own_lose_nothing_and_are_told_nothing(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path)
    one, w1, said1 = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)

    for number in range(3):
        _save_ratio(one, w1, f"R{number}")
        _save_line_order(two, w2, "A02")
        _decide(one, number)
        one.persistence.flush_all()
        _exclude(two, number)
        two.persistence.flush_all()
        assert _ratio_names(root) == [f"R{number}"] and _document(root)["line_order"]["wells"] == ["A02"]
        assert {"triage_decisions", "field_exclusions"} <= set(_document(root))

    assert _copies(root) == [] and _kept(said1 + said2) == []


def test_a_section_left_as_it_was_read_stays_the_other_window_s_however_often_it_is_saved(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    _save_ratio(one, w1, "THEIRS")

    for _ in range(3):
        w2._persistence.save("ratios")
        two.persistence.flush_all()
        assert _ratio_names(root) == ["THEIRS"]

    assert _copies(root) == [] and _kept(said2) == []


@pytest.mark.parametrize("between", [False, True], ids=["at once", "after a save that carried theirs on"])
def test_a_section_both_windows_changed_is_copied_before_it_is_replaced(qtbot, monkeypatch, tmp_path, between):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    _save_ratio(one, w1, "THEIRS")
    if between:
        _save_line_order(two, w2, "A02")

    _save_ratio(two, w2, "MINE")

    assert _ratio_names(root) == ["MINE"] and _ratio_names(root, KEPT_DOC) == ["THEIRS"]
    assert _copies(root) == [KEPT_DOC]
    assert _kept(said2) == [f"{DOC} (ratios) {CHANGED}. It was kept as {KEPT_DOC} before saving over it."]
    _save_ratio(two, w2, "MINE_AGAIN")
    assert _copies(root) == [KEPT_DOC] and len(_kept(said2)) == 1


def test_no_copy_can_be_made_of_a_section_both_changed_so_the_file_stays(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path)
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    _save_ratio(one, w1, "THEIRS")
    theirs = (root / DOC).read_bytes()

    def _refuse(_p, _tag="unreadable"):
        raise OSError("full")

    monkeypatch.setattr(keep_copy, "keep_copy", _refuse)
    _save_ratio(two, w2, "MINE")

    assert (root / DOC).read_bytes() == theirs
    assert any("could not be saved" in line and CHANGED.split(" after")[0] in line for line in said2), said2


def test_a_section_put_back_as_this_window_once_had_it_is_not_written_over(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    one, w1, _ = _window(qtbot, monkeypatch, root)
    as_opened = (root / DOC).read_bytes()
    _save_ratio(one, w1, "MINE")
    _save_line_order(one, w1, "A01")
    (root / DOC).write_bytes(as_opened)                    # another writer puts the file back

    _save_line_order(one, w1, "A02")

    assert _ratio_names(root) == ["SEED"]


def test_saves_queued_before_the_first_has_landed_keep_both_and_the_other_window_s(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path)
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    _edit_exclusions(one)
    one.persistence.flush_all()
    jobs: list = []

    with _io.background_writes(jobs.append):
        two.state.channel.ratio_metrics = ratios_from_dict(_ratio("MINE"))
        w2._persistence.save("ratios")
        two.state.plot.line_order_wells = ["A02"]
        w2._persistence.save("line_order")
    assert [job()[0] for job in jobs] == [True, True]

    after = _document(root)
    assert _ratio_names(root) == ["MINE"] and after["line_order"]["wells"] == ["A02"] and after["field_exclusions"]
    assert _copies(root) == [] and _kept(said2) == []


def test_a_section_read_again_is_what_the_window_then_changes(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    _save_ratio(one, w1, "THEIRS")
    _save_line_order(two, w2, "A02")
    w2._persistence.load("ratios")

    _save_ratio(two, w2, "MINE")

    assert _ratio_names(root) == ["MINE"] and _copies(root) == [] and _kept(said2) == []


def test_reading_the_file_again_does_not_make_old_state_count_as_a_change(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"line_order": _stored_order("A01")})
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    w2._persistence.save("line_order")                      # in this build's form, which is what is then unchanged
    _save_line_order(one, w1, "A02")
    two.state.dataset.persistence_doc = None                # as a process that saves for an agent does
    w2._persistence.load("ratios")

    w2._persistence.save("line_order")
    two.persistence.flush_all()

    assert _document(root)["line_order"]["wells"] == ["A02"] and _copies(root) == []


def test_a_file_that_cannot_be_read_any_more_is_copied_before_it_is_replaced(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path)
    one, w1, said1 = _window(qtbot, monkeypatch, root)
    (root / DOC).write_bytes(b'{"ratios": [')

    _save_ratio(one, w1, "MINE")

    assert (root / KEPT_DOC).read_bytes() == b'{"ratios": [' and _ratio_names(root) == ["MINE"]
    assert len(_kept(said1)) == 1


def test_another_build_s_file_written_since_is_copied_before_it_is_replaced(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path)
    one, w1, _ = _window(qtbot, monkeypatch, root)
    theirs = json.dumps({"schema_version": 99, "ratios": "a form this build does not know"}).encode()
    (root / DOC).write_bytes(theirs)

    _save_line_order(one, w1, "A01")

    assert (root / KEPT_DOC).read_bytes() == theirs and "ratios" not in _document(root)


def test_on_a_dataset_that_had_no_file_a_section_left_alone_stays_the_other_window_s(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path)
    (root / DOC).unlink()
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    _save_ratio(two, w2, "MINE")
    _save_ratio(one, w1, "THEIRS")
    kept = _copies(root)

    w2._persistence.save("ratios")
    two.persistence.flush_all()

    assert _ratio_names(root) == ["THEIRS"] and len(kept) == 1 and _copies(root) == kept and _kept(said2) == []


def test_the_saved_view_of_a_window_that_closes_second_keeps_the_first_one_s_work(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path)
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, _w2, _ = _window(qtbot, monkeypatch, root)
    _save_ratio(one, w1, "THEIRS")

    view_state.save_to_data_dir(two)

    assert _ratio_names(root) == ["THEIRS"] and "view_state" in _document(root)


def test_what_an_agent_s_save_wrote_is_the_session_s_own(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    one, w1, said1 = _window(qtbot, monkeypatch, root)
    replace_blocks(one, root / DOC, {"ratios": _stored_ratio("AGENT")}, {"ratios": _stored_ratio("SEED")})
    one.state.dataset.persistence_doc = None
    w1._persistence.load("ratios")

    _save_ratio(one, w1, "NEXT")

    assert _ratio_names(root) == ["NEXT"] and _copies(root) == [] and _kept(said1) == []


def test_a_section_the_agent_removed_and_wrote_stays_when_left_alone(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    one, w1, said1 = _window(qtbot, monkeypatch, root)
    replace_blocks(one, root / DOC, {"ratios": ABSENT}, {"ratios": _stored_ratio("SEED")})
    _save_line_order(one, w1, "A01")

    assert "ratios" not in _document(root) and _copies(root) == [] and _kept(said1) == []


# ── the two cell files ───────────────────────────────────────────────────────

@pytest.mark.parametrize("layer", sorted(OWN))
def test_a_cell_file_this_window_did_not_change_is_left_as_the_other_wrote_it(qtbot, monkeypatch, tmp_path, layer):
    domain, name, change, (first, second) = OWN[layer]
    root = _root(tmp_path)
    seed, seed_window, _ = _window(qtbot, monkeypatch, root)
    change(seed, seed_window, first)
    seed.persistence.flush_all()
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    change(one, w1, second)
    one.persistence.flush_all()
    theirs = (root / name).read_bytes()

    for _ in range(2):
        w2._persistence.save(domain)
        two.persistence.flush_all()

    assert (root / name).read_bytes() == theirs and _copies(root) == [] and _kept(said2) == []


@pytest.mark.parametrize("layer", sorted(OWN))
@pytest.mark.parametrize("seeded", [False, True], ids=["no file at opening", "a file at opening"])
def test_a_cell_file_both_windows_changed_is_copied_once(qtbot, monkeypatch, tmp_path, layer, seeded):
    domain, name, change, (first, second) = OWN[layer]
    root = _root(tmp_path)
    if seeded:
        seed, seed_window, _ = _window(qtbot, monkeypatch, root)
        change(seed, seed_window, "99" if layer == "overrides" else "SEED")
        seed.persistence.flush_all()
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    change(one, w1, first)
    one.persistence.flush_all()
    theirs = (root / name).read_bytes()

    change(two, w2, second)
    two.persistence.flush_all()

    kept = _copies(root)
    assert len(kept) == 1 and (root / kept[0]).read_bytes() == theirs
    assert second in (root / name).read_text() and len(_kept(said2)) == 1
    w2._persistence.save(domain)
    two.persistence.flush_all()
    assert _copies(root) == kept and len(_kept(said2)) == 1


# ── one window alone ─────────────────────────────────────────────────────────

def _name_variable(ctx, window, name):
    block = json.loads(json.dumps(GOOD_BLOCKS["variables"]))
    block["variables"][0]["name"] = name
    ctx.state.selection.variables = from_block(block)
    window._persistence.save("sample_variables")


def _name_selection(ctx, window, name):
    ctx.state.selection.selections = [_selection(name, "A02")]
    window._persistence.save("sample_definitions")


def _gates(ctx, _window_, number):
    ctx.state.cell_gating.thresh_frac_on = {"gfp": float(number)}
    cell_gating_controller.save_to_pipeline_info(ctx)


@pytest.mark.parametrize("seed", range(12))
def test_one_window_is_never_told_and_never_copies(qtbot, monkeypatch, tmp_path, seed):
    rng = random.Random(seed)
    roots = [_root(tmp_path, "a", doc={"ratios": _stored_ratio("SEED")}), build_mini_dataset(tmp_path / "b")]
    (roots[1] / DOC).unlink(missing_ok=True)
    ctx, window, said = _window(qtbot, monkeypatch, roots[0])
    names = sorted(window._persistence._save)
    steps = {
        "ratio": lambda n: _save_ratio(ctx, window, f"R{n}"),
        "order": lambda n: _save_line_order(ctx, window, rng.choice(["A01", "A02"])),
        "exclude": lambda n: _exclude(ctx, 100 * len(done) + n),
        "decide": lambda n: _decide(ctx, 100 * len(done) + n),
        "override": lambda n: _override(ctx, window, n, rng.choice("01")),
        "cells": lambda n: _new_set(ctx, window, f"S{n}"),
        "variable": lambda n: _name_variable(ctx, window, f"V{n}"),
        "selection": lambda n: _name_selection(ctx, window, f"G{n}"),
        "gates": lambda n: _gates(ctx, window, n),
        "any": lambda n: window._persistence.save(rng.choice(names)),
        "later": lambda n: window._persistence.schedule_save(rng.choice(names)),
        "flush": lambda n: ctx.persistence.flush_all(),
        "reopen": lambda n: load_controller.load_directory(ctx, ctx.state.dataset.data_dir),
        "switch": lambda n: load_controller.load_directory(ctx, rng.choice(roots)),
        "read again": lambda n: (ctx.persistence.flush_all(), setattr(ctx.state.dataset, "persistence_doc", None)),
    }
    done = []

    for number in range(60):
        step = rng.choice(sorted(steps))
        done.append(step)
        steps[step](number)
        qtbot.wait(0)
    ctx.persistence.flush_all()
    qtbot.wait(1)

    assert [_copies(root) for root in roots] == [[], []], done
    assert _kept(said) == [], done
    assert not [line for line in said if "could not be saved" in line], done


@pytest.mark.parametrize("seed", range(8))
def test_two_windows_in_any_order_lose_nothing_either_saved(qtbot, monkeypatch, tmp_path, seed):
    rng = random.Random(seed)
    root = _root(tmp_path)
    windows = [_window(qtbot, monkeypatch, root), _window(qtbot, monkeypatch, root)]
    last: dict = {}

    for number in range(30):
        who = rng.randrange(2)
        ctx, window, _ = windows[who]
        what = rng.choice(["ratios", "order", "plot_groups", "overrides"])
        token = f"T{seed}_{number}"
        if what == "ratios":
            _save_ratio(ctx, window, token)
        elif what == "order":
            _save_line_order(ctx, window, token)
        elif what == "plot_groups":
            ctx.state.selection.plot_groups = [{"id": token, "name": token, "wells": ["A01"]}]
            window._persistence.save("plot_groups")
        else:
            _override(ctx, window, f"{1000 * seed + number + 100}")
            token = f'"{1000 * seed + number + 100}"'
        ctx.persistence.flush_all()
        last[who, what] = token
        everything = "".join(p.read_text() for p in root.glob("*.json"))
        lost = {key: value for key, value in last.items() if value not in everything}
        assert not lost, (number, lost)


# ── a block of pipeline_info.json written while it is being saved ────────────

def _with_a_bad_row(tmp_path, name="x"):
    variables = {**GOOD_BLOCKS["variables"], "variables": [*GOOD_BLOCKS["variables"]["variables"], 5]}
    return _dataset(tmp_path, name, {**GOOD_BLOCKS, "variables": variables})


def _variable_name(root, name=INFO):
    return _document(root, name)["variables"]["variables"][0]["name"]


def _written_after_the_check(monkeypatch, root, name):
    """Another writer names the variable *name* after the save has asked whether it may replace the block."""
    real = keep_copy.may_replace_block

    def _then_theirs(ctx, data_dir, block):
        said = real(ctx, data_dir, block)
        info = _document(root, INFO)
        info["variables"] = {**GOOD_BLOCKS["variables"],
                             "variables": [{**GOOD_BLOCKS["variables"]["variables"][0], "name": name}]}
        (root / INFO).write_text(json.dumps(info))
        return said

    monkeypatch.setattr(keep_copy, "may_replace_block", _then_theirs)


@pytest.mark.parametrize("debounced", [False, True], ids=["inline", "on the background writer"])
def test_a_block_written_between_the_check_and_the_write_is_copied(qtbot, monkeypatch, tmp_path, debounced):
    root = _with_a_bad_row(tmp_path)
    ctx, window, said = _window(qtbot, monkeypatch, root)
    _name_variable(ctx, window, "MINE")
    ctx.persistence.flush_all()
    qtbot.wait(1)
    assert _copies(root) == ["pipeline_info.unreadable-1.json"]
    _written_after_the_check(monkeypatch, root, "THEIRS")
    threads: list = []
    real = keep_copy.say_kept
    monkeypatch.setattr(keep_copy, "say_kept", lambda *a: (threads.append(threading.current_thread()), real(*a)))
    said.clear()

    if debounced:
        block = json.loads(json.dumps(GOOD_BLOCKS["variables"]))
        block["variables"][0]["name"] = "LAST"
        ctx.state.selection.variables = from_block(block)
        ctx.persistence.schedule_save("sample_variables")
        ctx.persistence.flush_all()
    else:
        _name_variable(ctx, window, "LAST")
    qtbot.waitUntil(lambda: bool(_kept(said)))

    assert _variable_name(root) == "LAST"
    assert _variable_name(root, "pipeline_info.unreadable-2.json") == "THEIRS"
    assert threads and all(thread is threading.main_thread() for thread in threads)
    assert _kept(said)[0].startswith(f"{INFO} (") and "unreadable-2" in _kept(said)[0]


def test_a_block_written_meanwhile_that_no_copy_can_be_made_of_is_left(qtbot, monkeypatch, tmp_path):
    root = _with_a_bad_row(tmp_path)
    ctx, window, _ = _window(qtbot, monkeypatch, root)
    _name_variable(ctx, window, "MINE")
    ctx.persistence.flush_all()
    _written_after_the_check(monkeypatch, root, "THEIRS")

    def _refuse(_p, _tag="unreadable"):
        raise OSError("full")

    monkeypatch.setattr(keep_copy, "keep_copy", _refuse)
    _name_variable(ctx, window, "LAST")

    assert _variable_name(root) == "THEIRS"


def test_resetting_the_gates_looks_once_more_too(qtbot, monkeypatch, tmp_path):
    root = _dataset(tmp_path, "x", {**GOOD_BLOCKS, "cell_gating": {"thresh_frac_on": {"gfp": 11.0, "nir": "high"}}})
    ctx, _window_, _ = _window(qtbot, monkeypatch, root)
    real = keep_copy.may_replace_block

    def _then_theirs(c, data_dir, block):
        said = real(c, data_dir, block)
        info = _document(root, INFO)
        info["cell_gating"] = {"thresh_frac_on": {"gfp": 77.0}}
        (root / INFO).write_text(json.dumps(info))
        return said

    monkeypatch.setattr(keep_copy, "may_replace_block", _then_theirs)

    assert cell_gating_controller.clear_from_pipeline_info(ctx)
    qtbot.wait(1)

    assert "cell_gating" not in _document(root, INFO)
    assert _document(root, "pipeline_info.unreadable-2.json")["cell_gating"]["thresh_frac_on"] == {"gfp": 77.0}


def test_a_queued_variables_write_lands_in_the_dataset_it_was_made_for(qtbot, monkeypatch, tmp_path):
    a, b = _with_a_bad_row(tmp_path, "a"), _dataset(tmp_path, "b", GOOD_BLOCKS)
    ctx, window, said = _window(qtbot, monkeypatch, a)
    jobs: list = []
    with _io.background_writes(jobs.append):
        _name_variable(ctx, window, "FOR_A")
    load_controller.load_directory(ctx, b)          # the write outlived the wait for it
    info = _document(a, INFO)
    info["variables"]["variables"][0]["name"] = "THEIRS"
    (a / INFO).write_text(json.dumps(info))
    before = (b / INFO).read_bytes()
    said.clear()

    assert [job()[0] for job in jobs] == [True]

    assert _variable_name(a) == "FOR_A" and (b / INFO).read_bytes() == before
    assert _variable_name(a, "pipeline_info.unreadable-2.json") == "THEIRS"
    assert len(_kept(said)) == 1 and "after this dataset" not in _kept(said)[0] and " a was " in _kept(said)[0]
    assert ctx.state.dataset.wrote.isdisjoint({keep_copy.section_mark("pipeline_info.json:variables",
                                                                       _document(a, INFO)["variables"])})


def test_a_loader_s_reading_is_what_the_window_has_not_changed(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    _save_ratio(one, w1, "THEIRS")
    _save_line_order(two, w2, "A02")
    w2._persistence.load("ratios")                          # it now shows theirs
    _save_ratio(one, w1, "THEIRS_LATER")

    w2._persistence.save("ratios")
    two.persistence.flush_all()

    assert _ratio_names(root) == ["THEIRS_LATER"] and _copies(root) == [] and _kept(said2) == []


def test_a_window_alone_reads_nothing_twice_when_it_saves(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    other, w0, _ = _window(qtbot, monkeypatch, root)
    one, w1, _ = _window(qtbot, monkeypatch, root)
    parsed, marked = [], []
    real_parsed, real_mark = _doc.parsed, keep_copy.section_mark
    monkeypatch.setattr(_doc, "parsed", lambda *a: (parsed.append(a), real_parsed(*a))[1])

    _save_ratio(one, w1, "MINE")                            # the file is still as it was read
    assert parsed == []

    _save_ratio(other, w0, "THEIRS")                        # theirs, which the next save carries on
    _save_line_order(one, w1, "A02")
    parsed.clear()
    _save_ratio(one, w1, "MINE2")
    _save_ratio(one, w1, "MINE3")
    parsed.clear()
    monkeypatch.setattr(keep_copy, "section_mark", lambda *a: (marked.append(a), real_mark(*a))[1])
    _save_ratio(one, w1, "MINE4")

    assert parsed == [] and len(marked) == 1


@pytest.mark.parametrize("layer", sorted(OWN))
def test_a_cell_file_that_appears_stays_when_the_window_without_it_saves_nothing_new(qtbot, monkeypatch, tmp_path,
                                                                                     layer):
    domain, name, change, (first, _second) = OWN[layer]
    root = _root(tmp_path)
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    change(one, w1, first)
    one.persistence.flush_all()
    theirs = (root / name).read_bytes()

    w2._persistence.save(domain)
    two.persistence.flush_all()

    assert (root / name).read_bytes() == theirs and _copies(root) == [] and _kept(said2) == []


@pytest.mark.parametrize("layer", sorted(OWN))
def test_what_a_window_last_saved_to_a_cell_file_is_what_it_has_not_changed(qtbot, monkeypatch, tmp_path, layer):
    domain, name, change, (first, second) = OWN[layer]
    root = _root(tmp_path)
    one, w1, said1 = _window(qtbot, monkeypatch, root)
    change(one, w1, first)
    one.persistence.flush_all()
    two, w2, _ = _window(qtbot, monkeypatch, root)
    change(two, w2, second)
    two.persistence.flush_all()
    theirs, kept = (root / name).read_bytes(), _copies(root)

    w1._persistence.save(domain)
    one.persistence.flush_all()

    assert (root / name).read_bytes() == theirs and _copies(root) == kept and _kept(said1) == []


def test_a_section_an_agent_wrote_is_not_taken_for_another_writer_s(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    one, w1, said1 = _window(qtbot, monkeypatch, root)
    replace_blocks(one, root / DOC, {"ratios": _stored_ratio("AGENT")}, {"ratios": _stored_ratio("SEED")})

    _save_ratio(one, w1, "MINE")                            # before the window has read what the agent wrote

    assert _ratio_names(root) == ["MINE"] and _copies(root) == [] and _kept(said1) == []


@pytest.mark.parametrize("layer", sorted(OWN))
def test_a_save_that_did_not_land_still_counts_as_a_change(qtbot, monkeypatch, tmp_path, layer):
    domain, name, change, (first, second) = OWN[layer]
    root = _root(tmp_path)
    one, w1, _ = _window(qtbot, monkeypatch, root)
    two, w2, _ = _window(qtbot, monkeypatch, root)

    def _full(*_a, **_k):
        raise OSError("full")

    with monkeypatch.context() as m:
        m.setattr(_io, "_replace_with_text", _full)
        change(one, w1, first)                              # written at once, and it fails
        one.persistence.flush_all()
    change(two, w2, second)
    two.persistence.flush_all()

    w1._persistence.save(domain)
    one.persistence.flush_all()

    assert first in (root / name).read_text() and len(_copies(root)) == 1
