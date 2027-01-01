"""Work that was not read when its dataset was opened is on the disk or in a kept copy whatever happens after that.

A save that fails, a folder that goes away and comes back, a file removed or repaired between two saves: each through the
real ``load_controller.load_directory``, the real saves and real files, first one by one and then in random sequences.
"""

from __future__ import annotations

import json
import os
import random
from contextlib import contextmanager

import pytest

pytest.importorskip("PySide6")

from review.core import load_controller  # noqa: E402
from review.domain.ratio_models import ratios_from_dict  # noqa: E402
from review.core import view_state_controller as view_state  # noqa: E402
from review.persistence import _doc, _io, keep_copy  # noqa: E402
from review.persistence.checked_update import ABSENT, ChangedUnderneath, replace_blocks  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_damaged_curation_file_is_kept import (  # noqa: E402
    OWN, REPAIRED, _copies, _copy_name, _damaged, _edit_decisions, _edit_exclusions, _edit_overrides, _edit_sets, _repair,
    _save_line_order, _two_damaged,
)
from tests.test_a_dataset_load_that_fails_part_way import build_shell  # noqa: E402

DOC = _doc.PERSISTENCE_FILENAME


@pytest.fixture
def shell(qtbot, monkeypatch):
    return build_shell(qtbot, monkeypatch)


def _stop(*_a, **_k):
    raise OSError("injected")


@contextmanager
def _out_of_reach(root):
    """The folder is gone, as a share that dropped is: nothing is found in it and nothing can be made under its name."""
    away = root.with_name(root.name + "_away")
    root.rename(away)
    root.write_text("")
    try:
        yield
    finally:
        root.unlink()
        away.rename(root)


def _ratio(name):
    return [{"name": name, "numerator_channel": "gfp", "denominator_channel": "nir", "epsilon": 1.0}]


def _document(root):
    return json.loads((root / DOC).read_text())


# ── The file is not there for a moment ───────────────────────────────────────

@pytest.mark.parametrize("layer", ["cell overrides", "saved cells", "field exclusions"])
def test_damaged_work_is_kept_after_its_folder_was_out_of_reach(shell, tmp_path, layer):
    ctx, window, _said = shell
    root, name, content, edit, written = _damaged(tmp_path, layer)
    load_controller.load_directory(ctx, root)
    with _out_of_reach(root):
        for domain in ("cell_overrides", "cell_sets", "line_order"):
            window._persistence.save(domain)
    assert (root / name).read_bytes() == content

    edit(ctx)
    window._persistence.flush_all()

    assert (root / _copy_name(name)).read_bytes() == content
    assert written in (root / name).read_bytes()


def test_a_damaged_section_written_back_after_the_file_was_removed_is_still_kept(shell, tmp_path):
    ctx, window, _said = shell
    root, _then = _two_damaged(tmp_path)
    load_controller.load_directory(ctx, root)
    (root / DOC).unlink()
    view_state.save_to_data_dir(ctx)
    written_back = (root / DOC).read_bytes()
    assert json.loads(written_back)["field_exclusions"] == {"a": 1}

    _edit_exclusions(ctx)

    assert (root / _copy_name(DOC)).read_bytes() == written_back


def test_sections_a_stopped_load_had_not_read_are_kept_after_the_file_was_removed(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    root = build_mini_dataset(tmp_path / "x")
    (root / DOC).write_text(json.dumps({"ratios": _ratio("mine")}))
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_open_wells", _stop)
        with pytest.raises(OSError, match="injected"):
            load_controller.load_directory(ctx, root)
    (root / DOC).unlink()
    _save_line_order(ctx, window, "A01")
    assert _document(root)["ratios"] == _ratio("mine") and _copies(root) == []

    window._persistence.save("ratios")

    assert _document(root)["ratios"] == []
    assert json.loads((root / _copy_name(DOC)).read_text())["ratios"] == _ratio("mine")


def test_a_document_out_of_reach_when_the_load_stopped_is_taken_over_when_it_is_back(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    content = json.dumps({"ratios": _ratio("mine"), "line_order": {"version": 1, "wells": ["A02"], "rsets": []}}).encode()
    (root / DOC).write_bytes(content)
    with _out_of_reach(root), monkeypatch.context() as m:
        m.setattr(load_controller, "glob_csvs", lambda _d: [root / "A01.csv"])
        m.setattr(load_controller, "_looks_like_well_measurement_csv", lambda _p: True)
        with pytest.raises(OSError):
            load_controller.load_directory(ctx, root)

    _save_line_order(ctx, window, "A01")

    assert _document(root)["ratios"] == _ratio("mine") and _document(root)["line_order"]["wells"] == ["A01"]
    assert (root / _copy_name(DOC)).read_bytes() == content
    assert (f"{DOC} (line order) was not there when this dataset was opened. It was kept as {_copy_name(DOC)} before saving "
            "over it.") in said


def _new_dataset(tmp_path):
    root = build_mini_dataset(tmp_path / "x")
    (root / DOC).unlink(missing_ok=True)
    return root


def _three_edits(ctx, window):
    _edit_exclusions(ctx)
    _edit_decisions(ctx)
    _save_line_order(ctx, window, "A01")
    window._persistence.flush_all()


def test_a_new_dataset_is_saved_any_number_of_times_without_a_word(shell, tmp_path):
    ctx, window, said = shell
    root = _new_dataset(tmp_path)
    load_controller.load_directory(ctx, root)
    said.clear()
    _three_edits(ctx, window)
    for wells in (["A01"], ["A02", "A01"], ["A02"]):
        _save_line_order(ctx, window, *wells)
        view_state.save_to_data_dir(ctx)
        assert _document(root)["line_order"]["wells"] == wells
        assert {"field_exclusions", "triage_decisions", "view_state"} <= set(_document(root))
        assert not [line for line in said if DOC in line] and not _copies(root)


def test_a_second_window_on_a_new_dataset_does_not_stop_the_first_from_saving(shell, qtbot, tmp_path, monkeypatch):
    ctx, window, said = shell
    root = _new_dataset(tmp_path)
    load_controller.load_directory(ctx, root)
    _save_line_order(ctx, window, "A02")

    other, other_window, _ = build_shell(qtbot, monkeypatch)
    load_controller.load_directory(other, root)
    other.state.channel.ratio_metrics = ratios_from_dict(_ratio("theirs"))
    other_window._persistence.save("ratios")
    view_state.save_to_data_dir(other)
    theirs = _document(root)

    _three_edits(ctx, window)

    after = _document(root)
    assert after["line_order"]["wells"] == ["A01"] and {"field_exclusions", "triage_decisions"} <= set(after)
    assert all(after[key] == theirs[key] for key in ("ratios", "view_state")), "what the other window saved went"
    assert not [line for line in said if DOC in line] and not _copies(root)


def test_a_section_both_windows_saved_is_kept_before_it_is_replaced(shell, qtbot, tmp_path, monkeypatch):
    ctx, window, said = shell
    root = _new_dataset(tmp_path)
    load_controller.load_directory(ctx, root)
    other, other_window, _ = build_shell(qtbot, monkeypatch)
    load_controller.load_directory(other, root)
    _save_line_order(other, other_window, "A02")
    theirs = (root / DOC).read_bytes()

    _save_line_order(ctx, window, "A01")

    assert _document(root)["line_order"]["wells"] == ["A01"] and (root / _copy_name(DOC)).read_bytes() == theirs


def test_a_repaired_document_that_another_window_used_takes_every_later_edit(shell, qtbot, tmp_path, monkeypatch):
    """The damaged file was copied at the first save. What is in its place since is another window's, and no reason to refuse."""
    ctx, window, said = shell
    root = _new_dataset(tmp_path)
    (root / DOC).write_bytes(b'{"ratios": [')
    load_controller.load_directory(ctx, root)
    _save_line_order(ctx, window, "A01")
    other, _other_window, _ = build_shell(qtbot, monkeypatch)
    load_controller.load_directory(other, root)
    view_state.save_to_data_dir(other)
    their_view = _document(root)["view_state"]
    said.clear()

    _edit_exclusions(ctx)
    _edit_decisions(ctx)
    window._persistence.flush_all()

    after = _document(root)
    assert {"field_exclusions", "triage_decisions", "line_order"} <= set(after) and after["view_state"] == their_view
    assert not [line for line in said if DOC in line] and _copies(root) == [_copy_name(DOC)]


def test_an_old_ratios_file_absorbed_at_opening_is_this_sessions_own(shell, tmp_path):
    ctx, window, said = shell
    root = _new_dataset(tmp_path)
    (root / "ratios.json").write_text(json.dumps(_ratio("old")))
    load_controller.load_directory(ctx, root)
    said.clear()

    ctx.state.channel.ratio_metrics = ratios_from_dict(_ratio("new"))
    window._persistence.save("ratios")

    assert _document(root)["ratios"][0]["name"] == "new"
    assert not _copies(root) and not [line for line in said if DOC in line]


def test_an_agents_saves_keep_only_what_others_put_in_a_new_dataset(shell, tmp_path):
    ctx, window, _said = shell
    root = _new_dataset(tmp_path)
    load_controller.load_directory(ctx, root)
    replace_blocks(ctx, root / DOC, {"ratios": _ratio("one")}, {"ratios": ABSENT}, create_missing=True)
    replace_blocks(ctx, root / DOC, {"ratios": _ratio("two")}, {"ratios": _ratio("one")})
    assert _document(root)["ratios"] == _ratio("two") and not _copies(root)

    (root / DOC).write_text(json.dumps({**_document(root), "ratios": _ratio("mine")}))
    _save_line_order(ctx, window, "A01")                    # carries the section on, without showing it
    replace_blocks(ctx, root / DOC, {"ratios": _ratio("three")}, {"ratios": _ratio("mine")})

    assert json.loads((root / _copy_name(DOC)).read_text())["ratios"] == _ratio("mine")


def test_a_document_of_another_build_that_turns_up_is_kept_whole(shell, tmp_path):
    ctx, window, _said = shell
    root = _new_dataset(tmp_path)
    load_controller.load_directory(ctx, root)
    foreign = json.dumps({"schema_version": 99, "ratios": "not as here"}).encode()
    (root / DOC).write_bytes(foreign)

    _save_line_order(ctx, window, "A01")

    assert (root / _copy_name(DOC)).read_bytes() == foreign
    assert _document(root)["schema_version"] == 1 and "ratios" not in _document(root)


def test_a_kept_copy_put_back_in_place_is_kept_again(shell, tmp_path):
    ctx, window, _said = shell
    root, name, content, edit, _written = _damaged(tmp_path, "cell overrides")
    load_controller.load_directory(ctx, root)
    edit(ctx)
    window._persistence.flush_all()
    (root / _copy_name(name)).replace(root / name)

    window._persistence.save("cell_overrides")

    assert (root / _copy_name(name)).read_bytes() == content


@pytest.mark.parametrize("layer", sorted(OWN))
def test_a_file_that_turns_up_after_the_load_is_kept(shell, tmp_path, layer):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    load_controller.load_directory(ctx, root)
    name, _damage, edit, _written = OWN[layer]
    (root / name).write_bytes(b'{"back": 1}')

    edit(ctx)
    window._persistence.flush_all()

    assert (root / _copy_name(name)).read_bytes() == b'{"back": 1}'
    assert (f"{name} was not there when this dataset was opened. It was kept as {_copy_name(name)} before saving over "
            "it.") in said, said[-3:]


# ── The save fails after the copy was made ───────────────────────────────────

#: What a person puts in each file to repair it.
REPAIRS = {"cell overrides": {"version": 2, "overrides": []}, "saved cells": {"version": 1, "sets": [], "mine": 1},
           "triage decisions": {"triage_decisions": {"mine": {"state": "accepted"}}}}


@pytest.mark.parametrize("queued", [False, True], ids=["at once", "by the background writer"])
@pytest.mark.parametrize("layer", sorted(REPAIRS))
def test_a_repair_made_after_a_save_that_failed_is_kept(shell, tmp_path, monkeypatch, layer, queued):
    ctx, window, _said = shell
    root, name, content, edit, _written = _damaged(tmp_path, layer)
    domain = {"cell overrides": "cell_overrides", "saved cells": "cell_sets", "triage decisions": "triage_decisions"}[layer]
    load_controller.load_directory(ctx, root)

    def save():
        window._persistence.schedule_save(domain) if queued else window._persistence.save(domain)
        window._persistence.flush_all()

    with monkeypatch.context() as m:
        m.setattr(_io, "_replace_with_text", _stop)
        edit(ctx)
        save()
    assert (root / name).read_bytes() == content and _copies(root) == [_copy_name(name)]
    repaired = json.dumps(REPAIRS[layer]).encode()
    (root / name).write_bytes(repaired)

    save()

    assert (root / _copy_name(name)).read_bytes() == content
    assert (root / _copy_name(name, 2)).read_bytes() == repaired
    save()
    assert _copies(root) == [_copy_name(name), _copy_name(name, 2)], "what this session wrote was copied"


def test_an_agents_save_that_was_refused_settles_nothing(shell, tmp_path):
    ctx, _window, _said = shell
    root, _then = _two_damaged(tmp_path)
    load_controller.load_directory(ctx, root)
    with pytest.raises(ChangedUnderneath):
        replace_blocks(ctx, root / DOC, {"field_exclusions": []}, {"field_exclusions": "something else"})
    _repair(root)

    view_state.save_to_data_dir(ctx)

    assert _document(root)["field_exclusions"] == REPAIRED


def test_the_damage_put_back_after_a_copy_of_the_repair_is_kept(shell, tmp_path):
    ctx, _window, _said = shell
    root, _then = _two_damaged(tmp_path)
    load_controller.load_directory(ctx, root)
    _repair(root)
    replace_blocks(ctx, root / DOC, {"triage_decisions": {}}, {})
    (root / DOC).write_text(json.dumps({**_document(root), "field_exclusions": {"a": 1}}))

    replace_blocks(ctx, root / DOC, {"field_exclusions": []}, {})

    assert json.loads((root / _copy_name(DOC, 2)).read_text())["field_exclusions"] == {"a": 1}


def test_an_agents_save_refused_by_a_file_that_does_not_parse_settles_nothing(shell, tmp_path):
    ctx, _window, _said = shell
    root, _then = _two_damaged(tmp_path)
    content = (root / DOC).read_bytes()
    load_controller.load_directory(ctx, root)
    (root / DOC).write_bytes(b"{half a repair")
    with pytest.raises(OSError):
        replace_blocks(ctx, root / DOC, {"triage_decisions": {}}, {})
    (root / DOC).write_bytes(content)

    replace_blocks(ctx, root / DOC, {"field_exclusions": []}, {})

    assert content in [(root / name).read_bytes() for name in _copies(root)]


def test_a_section_put_in_the_file_after_a_stopped_load_is_kept(shell, tmp_path, monkeypatch):
    ctx, window, _said = shell
    root = build_mini_dataset(tmp_path / "x")
    (root / DOC).write_text(json.dumps({"schema_version": 1}))
    with monkeypatch.context() as m:
        m.setattr(load_controller, "_open_wells", _stop)
        with pytest.raises(OSError, match="injected"):
            load_controller.load_directory(ctx, root)
    (root / DOC).write_text(json.dumps({"ratios": _ratio("mine")}))

    window._persistence.save("ratios")

    assert json.loads((root / _copy_name(DOC)).read_text())["ratios"] == _ratio("mine")


def test_blocks_an_agents_save_carried_on_are_not_taken_for_this_sessions(shell, tmp_path):
    ctx, window, _said = shell
    root = build_mini_dataset(tmp_path / "x")
    load_controller.load_directory(ctx, root)
    (root / DOC).write_text(json.dumps({"ratios": _ratio("mine")}))
    replace_blocks(ctx, root / DOC, {"triage_decisions": {}}, {"triage_decisions": ABSENT})

    _save_line_order(ctx, window, "A01")

    assert _document(root)["ratios"] == _ratio("mine")


# ── The last dataset's saved view ────────────────────────────────────────────

def test_page_settings_waiting_for_their_page_are_not_saved_into_the_next_dataset(shell, tmp_path):
    ctx, _window, _said = shell
    x, y = build_mini_dataset(tmp_path / "x"), build_mini_dataset(tmp_path / "y")
    (x / DOC).write_text(json.dumps({"view_state": {"schema_version": view_state.SCHEMA_VERSION,
                                                    "tabs": {"Heat Map": {"cmap": "of x"}}}}))
    load_controller.load_directory(ctx, x)
    assert ctx.runtime.view_state.pending == {"Heat Map": {"cmap": "of x"}}

    load_controller.load_directory(ctx, y)
    view_state.save_to_data_dir(ctx)

    assert "of x" not in (y / DOC).read_text()


# ── Any sequence ─────────────────────────────────────────────────────────────

SECTIONS = {"field_exclusions": (lambda m: [{"well": "A02", "fov": "1", "timepoint": "24h", "reason": m, "at": ""}],
                                 lambda m: {m: 1}),
            "triage_decisions": (lambda m: {"A02|1|24h": {"state": "accepted", "note": m, "at": ""}}, lambda m: [m]),
            "ratios": (_ratio, lambda m: {m: 1}),
            "multivariate": (lambda m: {"feature_cols": [m]}, lambda m: [m])}
FILES = {"cell_overrides.json": "cell_overrides", "cell_sets.json": "cell_sets"}
#: What may happen, as often as it is listed. The first four are the app's saves; the next are done to the files.
STEPS = (["save"] * 4 + ["view", "agent", "agent"] + ["repair", "repair", "damage", "garble", "remove"]
         + ["reopen", "other and back", "stopped load"])
TROUBLE = [None, None, "no copy", "no write", "out of reach"]


class _Sequence:
    """One dataset taken through random steps. After each step of the app, what the person had put in the files and the
    app had not read when it opened the dataset must still be in the file or in a kept copy."""

    def __init__(self, shell, monkeypatch, folder, seed):
        self.ctx, self.window, _said = shell
        self.monkeypatch, self.random, self.seed = monkeypatch, random.Random(seed), seed
        self.root, self.other = build_mini_dataset(folder / f"x{seed}"), build_mini_dataset(folder / f"y{seed}")
        self.marks, self.trace, self.copies, self.mine = 0, [], {}, set()
        bad = self.random.sample([*SECTIONS, *FILES], 3)
        self.key = bad[0]
        there = self.random.choice(["sections", "sections", "garbled", "nothing"])
        if there == "sections":
            self.put({key: make[key in bad](self.mark()) for key, make in SECTIONS.items()})
        elif there == "garbled":
            self.by_hand("garble", DOC)
        for name in FILES:
            if name in bad:
                self.put_file(name, b'{"half' + self.mark().encode())
        self.open()

    def mark(self):
        self.marks += 1
        return f"person{self.marks}"

    def put(self, doc):
        self.put_file(DOC, json.dumps(doc).encode())

    def put_file(self, name, data):
        (self.root / name).write_bytes(data)
        self.mine.add(data)

    def document(self, data=None):
        try:
            return json.loads((self.root / DOC).read_bytes() if data is None else data)
        except (OSError, ValueError):
            return None

    def open(self):
        """Open the dataset; what of it is there and of the right kind is read, the Multivariate page's included."""
        doc = self.document()
        load_controller.load_directory(self.ctx, self.root)
        self.window._persistence.load("multivariate")
        # The leaving save may have changed the file, so what the load found is asked of it again.
        doc = self.document()
        kinds = {key: type(make[0]("")) for key, make in SECTIONS.items()}
        self.unread = set(SECTIONS) if doc is None else {
            key for key, kind in kinds.items() if doc.get(key) is not None and not isinstance(doc[key], kind)}
        self.unread |= {name for name in FILES if (self.root / name).exists() and self.document((self.root / name).read_bytes()) is None
                        or not (self.root / name).exists()}

    def at_risk(self):
        """What a person wrote, was not read, and is on the disk now."""
        held = {(name, (self.root / name).read_bytes()) for name in FILES if name in self.unread and (self.root / name).exists()}
        data = (self.root / DOC).read_bytes() if (self.root / DOC).exists() else None
        doc = self.document(data) if data is not None else {}
        if doc is None and self.unread & set(SECTIONS):
            held.add((DOC, data))
        held = {(name, data) for name, data in held if data in self.mine}
        return held | {(key, json.dumps(doc[key])) for key in SECTIONS
                       if doc and key in self.unread and "person" in json.dumps(doc.get(key))}

    def kept(self):
        held = set()
        for path in self.root.glob("*.unreadable-*"):
            data = path.read_bytes()
            assert self.copies.setdefault(path.name, data) == data, f"{path.name} changed: {self.story()}"
            held.add((path.name.split(".")[0] + ".json", data))
            held |= {(key, json.dumps(value)) for key, value in (self.document(data) or {}).items()}
        assert {path.name for path in self.root.glob("*.unreadable-*")} == set(self.copies), self.story()
        return held

    def story(self):
        return f"seed {self.seed}: {self.trace}"

    def step(self):
        # Often the same part again: what loses work is a second save or a repair of the one that went wrong.
        self.key = self.random.choice([self.key, self.random.choice([*SECTIONS, *FILES])])
        what, key = self.random.choice(STEPS), self.key
        trouble = self.random.choice(TROUBLE) if what in ("save", "view", "agent") else None
        self.trace.append((what, key, trouble))
        if what in ("repair", "damage", "garble", "remove"):
            self.by_hand(what, key)
            return
        before = self.at_risk()
        if what in ("save", "view", "agent"):
            with self.trouble(trouble):
                self.by_the_app(what, key)
        elif what == "stopped load":
            self.stopped_load(out_of_reach=self.random.random() < .5)
            self.unread = {*SECTIONS, *FILES}
        else:
            if what == "other and back":
                load_controller.load_directory(self.ctx, self.other)
            self.open()
        unread, self.unread = self.unread, {*SECTIONS, *FILES}
        lost = before - self.at_risk() - self.kept()
        self.unread = unread
        assert not lost, f"{lost} lost: {self.story()}"

    def stopped_load(self, out_of_reach):
        with self.monkeypatch.context() as m:
            m.setattr(load_controller, "_open_wells", _stop)
            m.setattr(load_controller, "_looks_like_well_measurement_csv", lambda _p: True)
            m.setattr(load_controller, "glob_csvs", lambda d: [d / "A01.csv"])
            # Out of reach from the time the last dataset has been left, as its save must still find its own folder.
            leave = load_controller._save_the_outgoing_dataset
            gone = []

            def left(*args):
                said = leave(*args)
                if out_of_reach:
                    gone.append(_out_of_reach(self.root))
                    gone[0].__enter__()
                return said

            m.setattr(load_controller, "_save_the_outgoing_dataset", left)
            with pytest.raises(OSError, match="injected"):
                load_controller.load_directory(self.ctx, self.root)
            for folder in gone:
                folder.__exit__(None, None, None)

    def by_hand(self, what, key):
        name = key if key in FILES else DOC
        if what == "remove":
            (self.root / name).unlink(missing_ok=True)
        elif what == "garble" or key in FILES:
            self.put_file(name, b'{"half' + self.mark().encode())
        else:
            self.put({**(self.document() or {}), key: SECTIONS[key][what == "damage"](self.mark())})

    def by_the_app(self, what, key):
        if what == "view":
            view_state.save_to_data_dir(self.ctx)
        elif what == "agent" and key in SECTIONS:
            # As the agent's own saves do: against what it read when it opened the dataset, and then it knows the new one.
            read = _doc.read(self.ctx.state)
            with_what = SECTIONS[key][0](f"agent{len(self.trace)}")
            try:
                replace_blocks(self.ctx, self.root / DOC, {key: with_what}, {key: read.get(key, ABSENT)}, create_missing=True)
                read[key] = with_what
            except (OSError, ChangedUnderneath):
                pass
        else:
            self.edit(key)
            self.window._persistence.save(FILES.get(key, key)) if self.random.random() < .5 \
                else self.window._persistence.schedule_save(FILES.get(key, key))
            self.window._persistence.flush_all()

    def edit(self, key):
        ctx, ds = self.ctx, self.ctx.state.dataset
        if key == "ratios":
            ctx.state.channel.set_ratio_metrics(ratios_from_dict(_ratio(f"edit{len(self.trace)}")))
        elif key == "multivariate":
            ctx.state.feature_slice("multivariate").feature_cols = [f"edit{len(self.trace)}"]
        elif key == "field_exclusions":
            ds.field_exclusions.clear()
            _edit_exclusions(ctx)
        elif key == "triage_decisions":
            ds.triage_decisions.clear()
            _edit_decisions(ctx)
        else:
            (_edit_overrides if key == "cell_overrides.json" else _edit_sets)(ctx)

    @contextmanager
    def trouble(self, which):
        with self.monkeypatch.context() as m:
            if which == "no copy":
                m.setattr(keep_copy, "keep_copy", _stop)
            elif which == "no write":
                m.setattr(_io, "_replace_with_text", _stop)
            if which == "out of reach":
                with _out_of_reach(self.root):
                    yield
            else:
                yield


#: ``ALLWELL_SAVE_SEQUENCES=<n>`` runs more of them, in tests of :data:`BATCH` each.
BATCH = 25
BATCHES = range(max(1, int(os.environ.get("ALLWELL_SAVE_SEQUENCES", BATCH)) // BATCH))


@pytest.mark.parametrize("batch", BATCHES)
def test_no_random_sequence_loses_what_was_not_read(shell, tmp_path, monkeypatch, batch):
    copies = 0
    for seed in range(batch * BATCH, (batch + 1) * BATCH):
        sequence = _Sequence(shell, monkeypatch, tmp_path, seed)
        for _ in range(12):
            sequence.step()
        copies += len(sequence.copies)
    print(f"{BATCH} sequences, {copies} copies kept")
    assert copies > BATCH // 2, "the sequences hardly ever needed a copy, so they show nothing"
