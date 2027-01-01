"""A curation file that could not be read is copied aside before anything is saved over it, and the status line says so.

Driven through ``load_controller.load_directory`` with a production ``ViewerContext``, each layer's own edit handler and
the real save paths, on real files.
"""

from __future__ import annotations

import errno
import json
from dataclasses import fields
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from review.core import cell_sets, load_controller  # noqa: E402
from review.core.window_close import save_before_close  # noqa: E402
from review.features.crop import controller as crop  # noqa: E402
from review.features.home.triage import collect as triage_collect, controller as triage  # noqa: E402
from review.features.image_browser.review_image.controller import set_review_cell_included  # noqa: E402
from review.features.qc import controller as qc  # noqa: E402
from review.persistence import _doc, keep_copy, view_state  # noqa: E402
from review.persistence.checked_update import ABSENT  # noqa: E402
from tests.fixtures.mini_dataset import build_mini_dataset  # noqa: E402
from tests.test_a_dataset_load_that_fails_part_way import _curated, _toasts, build_shell  # noqa: E402

DOC = _doc.PERSISTENCE_FILENAME


@pytest.fixture
def shell(qtbot, monkeypatch):
    return build_shell(qtbot, monkeypatch)


def _row(well="A01", fov="1", timepoint="24h"):
    values = {f.name: "" for f in fields(triage_collect.TriageRow)}
    values.update(key=f"{well}|{fov}|{timepoint}", well=well, fov=fov, timepoint=timepoint, can_exclude=True)
    row = triage_collect.TriageRow(**values)
    assert row.can_exclude
    return row


def _edit_overrides(ctx):
    ctx.state.preview.selected_well = "A01"
    set_review_cell_included(ctx, "1", "24", "2", "0")


def _edit_sets(ctx):
    cell_sets.add_set(ctx, [("A01", "1", "24", "1")], name="new set")


def _edit_exclusions(ctx):
    assert triage.exclude_fields(ctx, [_row()], "debris") == 1


def _edit_decisions(ctx):
    assert triage.accept(ctx, [_row()], "seen") == 1


def _edit_crop(ctx):
    ctx.state.dataset.crop_region = (1, 2, 30, 40)
    crop._save_redraw_refresh(ctx)


def _edit_thresholds(ctx):
    ctx.state.qc.params = qc.get_qc_params(ctx).with_updates(min_area=7)
    qc._after_qc_params_applied(ctx)


#: A layer with a file of its own: ``(file, damaged bytes, edit, what the new file must hold)``.
OWN = {
    "cell overrides": ("cell_overrides.json", b'{"version": 2, "overrides": [{"well": "A0', _edit_overrides,
                       b'"nucleus_id": "2"'),
    "saved cells": ("cell_sets.json", b'{"version": 1, "sets": [{"name": "mine", "ce', _edit_sets, b'"new set"'),
}
#: A layer that is a section of a readable ``persistence.json``: ``(section, what is wrong with it, edit, name, new value)``.
SECTIONS = {
    "field exclusions": ("field_exclusions", {"A01": "one"}, _edit_exclusions, b'"debris"'),
    "triage decisions": ("triage_decisions", ["A01|1|0h"], _edit_decisions, b'"seen"'),
    "crop region": ("crop_region", {"region": [1, 2, "three", 4]}, _edit_crop, b'30'),
    "QC thresholds": ("qc_params", {"min_area": "large", "max_area": 900}, _edit_thresholds, b'"min_area": 7'),
}


def _unchanged(path, layer, content):
    """The damaged work is still in *path*: the whole file, or for a section of the document the section as it was (the
    view is saved into the same document, and carries the section on)."""
    if layer in OWN:
        assert path.read_bytes() == content
    else:
        section = SECTIONS[layer][0]
        assert json.loads(path.read_bytes())[section] == json.loads(content)[section], path.read_bytes()


def _damaged(tmp_path, layer):
    """A dataset with *layer* damaged; returns ``(root, file name, its bytes, edit, what an edit writes)``."""
    root = build_mini_dataset(tmp_path / "x")
    if layer in OWN:
        name, content, edit, written = OWN[layer]
        (root / name).write_bytes(content)
        return root, name, content, edit, written
    section, value, edit, written = SECTIONS[layer]
    content = json.dumps({"schema_version": 1, section: value, "line_order": {"wells": ["A01"]}}).encode()
    (root / DOC).write_bytes(content)
    return root, DOC, content, edit, written


def _copy_name(name, n=1):
    return f"{Path(name).stem}.unreadable-{n}.json"


def _copies(root):
    return sorted(p.name for p in root.glob("*.unreadable-*"))


def _what(layer, name):
    return name if layer in OWN else f"{name} ({layer})"


def _kept(layer, name, n=1):
    return (f"{_what(layer, name)} could not be read in full when this dataset was opened. It was kept as "
            f"{_copy_name(name, n)} before saving over it.")


ALL = sorted([*OWN, *SECTIONS])


@pytest.mark.parametrize("leave", ["switch", "close"])
@pytest.mark.parametrize("layer", ALL)
def test_the_first_edit_keeps_the_damaged_file_and_says_so(shell, qtbot, tmp_path, layer, leave):
    ctx, window, said = shell
    root, name, content, edit, written = _damaged(tmp_path, layer)
    load_controller.load_directory(ctx, root)
    assert _copies(root) == [], "a load alone made a copy"
    toasts = _toasts(window)

    edit(ctx)
    ctx.state.selection.notes_text = ""
    window._persistence.flush_all()
    qtbot.wait(1)

    assert _copies(root) == [_copy_name(name)]
    assert (root / _copy_name(name)).read_bytes() == content
    assert written in (root / name).read_bytes(), (root / name).read_bytes()
    assert said[-1] == _kept(layer, name), said[-3:]
    assert [t for t in toasts if t[0] == _kept(layer, name)] == [(_kept(layer, name), "warn", 12000)], toasts

    del said[:]
    edit_again = {"saved cells": lambda c: cell_sets.add_set(c, [("A02", "1", "24", "1")], name="another")}
    edit_again.get(layer, lambda c: None)(ctx)
    if leave == "switch":
        load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "y"))
    else:
        save_before_close(window)
    assert _copies(root) == [_copy_name(name)], "the same damage was copied twice"
    assert (root / _copy_name(name)).read_bytes() == content
    assert not [line for line in said if "unreadable-" in line], said


@pytest.mark.parametrize("layer", ALL)
def test_a_second_damaged_version_gets_a_copy_of_its_own(shell, tmp_path, layer):
    ctx, window, _said = shell
    root, name, content, edit, _written = _damaged(tmp_path, layer)
    other = build_mini_dataset(tmp_path / "y")
    load_controller.load_directory(ctx, root)
    edit(ctx)
    window._persistence.flush_all()
    load_controller.load_directory(ctx, other)
    second = content + b" " if layer in OWN else content.replace(b'"A01"]', b'"A02"]')
    assert second != content
    (root / name).write_bytes(second)

    load_controller.load_directory(ctx, root)
    ctx.state.dataset.field_exclusions.clear()
    ctx.state.dataset.triage_decisions.clear()
    edit(ctx)
    window._persistence.flush_all()

    assert _copies(root) == [_copy_name(name, 1), _copy_name(name, 2)]
    assert (root / _copy_name(name, 1)).read_bytes() == content
    assert (root / _copy_name(name, 2)).read_bytes() == second


@pytest.mark.parametrize("layer", ALL)
def test_without_a_copy_the_file_is_left_as_it_is_and_the_warning_says_so(shell, qtbot, tmp_path, monkeypatch, layer):
    ctx, window, said = shell
    root, name, content, edit, _written = _damaged(tmp_path, layer)
    load_controller.load_directory(ctx, root)

    def full(_path):
        raise OSError("No space left on device")

    with monkeypatch.context() as m:
        m.setattr(keep_copy, "keep_copy", full)
        edit(ctx)
        window._persistence.flush_all()
        qtbot.wait(1)
        refused = (f"WARNING — {_what(layer, name)} could not be saved to disk (it could not be read in full when this "
                   "dataset was opened, and no copy of it could be made: No space left on device). The file is left as "
                   "it is. A later save tries again; the edit is lost if none succeeds before you open a dataset or quit. "
                   "See the log.")
        assert said[-1] == refused, said[-3:]
        assert (root / name).read_bytes() == content
        # Another save of the same document may not carry the damaged section off either.
        view_state.save_to_data_dir(ctx)
        if layer in SECTIONS:
            assert (root / name).read_bytes() == content

        load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "y"))
        _unchanged(root / name, layer, content)
        assert _copies(root) == []


@pytest.mark.parametrize("layer", ALL)
def test_a_refused_save_made_while_leaving_is_said_after_the_next_load(shell, tmp_path, monkeypatch, layer):
    """The edit is still waiting for its debounce when another dataset is opened."""
    ctx, window, said = shell
    root, name, content, edit, _written = _damaged(tmp_path, layer)
    load_controller.load_directory(ctx, root)
    pending = window._persistence
    monkeypatch.setattr(pending, "save", _deferred(pending))
    edit(ctx)

    def full(_path):
        raise OSError("No space left on device")

    monkeypatch.setattr(keep_copy, "keep_copy", full)
    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "y"))

    left = (f"WARNING — {_what(layer, name)} could not be saved to disk (it could not be read in full when x was opened, "
            "and no copy of it could be made: No space left on device). The file is left as it is, and the changes made "
            "to it in x were not saved. See the log.")
    assert said[-1] == left, said[-3:]
    _unchanged(root / name, layer, content)


def _deferred(registry):
    """``save`` that only queues, for a handler that saves at once: what is then written is written on leaving."""
    real = registry.save

    def save(domain):
        if domain in ("field_exclusions", "triage_decisions") and not _leaving(registry):
            registry.schedule_save(domain)
        else:
            real(domain)
    return save


def _leaving(registry):
    return registry._ctx.state.dataset.persistence_doc_leaving


@pytest.mark.parametrize("layer", ALL)
def test_a_copy_kept_while_leaving_is_said_after_the_next_load(shell, tmp_path, monkeypatch, layer):
    ctx, window, said = shell
    root, name, content, edit, written = _damaged(tmp_path, layer)
    load_controller.load_directory(ctx, root)
    monkeypatch.setattr(window._persistence, "save", _deferred(window._persistence))
    edit(ctx)

    y = build_mini_dataset(tmp_path / "y")
    load_controller.load_directory(ctx, y)

    assert said[-1] == (f"{_what(layer, name)} could not be read in full when x was opened. It was kept as "
                        f"{_copy_name(name)} before saving over it."), said[-3:]
    _unchanged(root / _copy_name(name), layer, content)
    assert written in (root / name).read_bytes()
    assert _copies(y) == []


@pytest.mark.parametrize("layer", ALL)
def test_reopening_without_an_edit_copies_nothing(shell, tmp_path, layer):
    ctx, window, _said = shell
    root, name, content, _edit, _written = _damaged(tmp_path, layer)
    y = build_mini_dataset(tmp_path / "y")
    for folder in (root, y, root, y):
        load_controller.load_directory(ctx, folder)

    assert _copies(root) == []
    saved = (root / name).read_bytes()
    if layer in OWN:
        assert saved == content
    else:                                   # the view is saved into the document; the damaged section goes along as it was
        section = SECTIONS[layer][0]
        assert json.loads(saved)[section] == json.loads(content)[section]


def test_one_copy_of_the_document_holds_every_damaged_section(shell, qtbot, tmp_path):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    content = json.dumps({"field_exclusions": {"a": 1}, "triage_decisions": [1]}).encode()
    (root / DOC).write_bytes(content)
    load_controller.load_directory(ctx, root)

    _edit_exclusions(ctx)
    _edit_decisions(ctx)
    qtbot.wait(1)

    assert _copies(root) == [_copy_name(DOC)]
    assert said[-1] == _kept("field exclusions", DOC), said[-3:]

    ctx.state.dataset.triage_decisions.clear()
    window._persistence.save("triage_decisions")        # what it replaces now was written by this session
    assert _copies(root) == [_copy_name(DOC)]


def test_a_file_that_is_whole_or_absent_is_saved_with_no_copy_and_no_message(shell, qtbot, tmp_path):
    ctx, window, said = shell
    for root in (_curated(tmp_path / "whole"), build_mini_dataset(tmp_path / "absent")):
        load_controller.load_directory(ctx, root)
        del said[:]
        for edit in (_edit_overrides, _edit_sets, _edit_exclusions, _edit_decisions, _edit_crop, _edit_thresholds):
            ctx.state.dataset.field_exclusions.clear()
            ctx.state.dataset.triage_decisions.clear()
            edit(ctx)
        window._persistence.flush_all()
        qtbot.wait(1)

        assert _copies(root) == []
        assert (root / "cell_overrides.json").exists()
        assert not [line for line in said if "unreadable" in line or "WARNING" in line], said


def test_a_damaged_file_deleted_since_is_written_anew(shell, tmp_path):
    ctx, window, _said = shell
    root, name, _content, edit, written = _damaged(tmp_path, "cell overrides")
    load_controller.load_directory(ctx, root)
    (root / name).unlink()

    edit(ctx)
    window._persistence.flush_all()

    assert written in (root / name).read_bytes()
    assert _copies(root) == []


def test_a_truncated_document_is_moved_aside_and_that_is_said(shell, qtbot, tmp_path):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    content = b'{"field_exclusions": [{"well": "A0'
    (root / DOC).write_bytes(content)
    load_controller.load_directory(ctx, root)

    _edit_exclusions(ctx)
    qtbot.wait(1)

    assert (root / _copy_name(DOC)).read_bytes() == content
    assert said[-1] == ("persistence.json could not be read in full when this dataset was opened. It was kept as "
                        "persistence.unreadable-1.json before saving over it."), said[-3:]


def test_a_truncated_document_that_cannot_be_moved_is_left_and_that_is_said(shell, qtbot, tmp_path, monkeypatch):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    content = b'{"field_exclusions": [{"well": "A0'
    (root / DOC).write_bytes(content)
    load_controller.load_directory(ctx, root)

    def read_only(self, _target):
        raise OSError("Read-only file system")

    monkeypatch.setattr(Path, "replace", read_only)
    _edit_exclusions(ctx)
    qtbot.wait(1)

    assert (root / DOC).read_bytes() == content
    assert said[-1] == ("WARNING — persistence.json could not be saved to disk (it could not be read in full when this "
                        "dataset was opened, and no copy of it could be made: it could not be renamed). The file is left "
                        "as it is. A later save tries again; the edit is lost if none succeeds before you open a dataset "
                        "or quit. See the log."), said[-3:]


def test_a_saved_view_that_could_not_be_restored_is_copied_before_it_is_replaced(shell, tmp_path):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    content = json.dumps({"view_state": {"schema_version": 999, "use_fov_replicates": True}}).encode()
    (root / DOC).write_bytes(content)
    load_controller.load_directory(ctx, root)

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "y"))

    assert (root / _copy_name(DOC)).read_bytes() == content
    assert said[-1] == ("persistence.json (saved view) could not be read in full when x was opened. It was kept as "
                        "persistence.unreadable-1.json before saving over it."), said[-3:]


def test_a_section_of_the_wrong_type_is_copied_before_it_is_replaced(shell, tmp_path):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    content = json.dumps({"line_order": ["A01"]}).encode()
    (root / DOC).write_bytes(content)
    load_controller.load_directory(ctx, root)
    ctx.state.plot.line_order_wells = ["A02", "A01"]

    window._persistence.save("line_order")

    assert (root / _copy_name(DOC)).read_bytes() == content


def test_an_edit_after_a_failed_load_keeps_the_file_the_load_had_not_read(shell, qtbot, tmp_path, monkeypatch):
    ctx, window, said = shell
    root = _curated(tmp_path / "x")
    before = (root / "cell_overrides.json").read_bytes()

    def boom(*_a):
        raise RuntimeError("injected")

    with monkeypatch.context() as m:
        m.setattr(load_controller, "_persistence_doc_gaps", boom)
        with pytest.raises(RuntimeError):
            load_controller.load_directory(ctx, root)

    _edit_overrides(ctx)
    window._persistence.flush_all()
    qtbot.wait(1)

    assert (root / "cell_overrides.unreadable-1.json").read_bytes() == before
    assert said[-1] == ("cell_overrides.json was not read, because this dataset did not finish loading. It was kept as "
                        "cell_overrides.unreadable-1.json before saving over it."), said[-3:]


def test_the_marks_of_one_dataset_are_not_carried_to_the_next(shell, tmp_path):
    ctx, window, _said = shell
    root, _name, _content, _edit, _written = _damaged(tmp_path, "cell overrides")
    load_controller.load_directory(ctx, root)
    y = _curated(tmp_path / "y")
    load_controller.load_directory(ctx, y)

    _edit_overrides(ctx)
    window._persistence.flush_all()

    assert _copies(y) == [] and ctx.state.dataset.damaged_files == {}


def test_a_running_gating_pass_is_left_the_message_to_say_again(shell, tmp_path):
    ctx, window, _said = shell
    root, name, _content, edit, _written = _damaged(tmp_path, "cell overrides")
    load_controller.load_directory(ctx, root)
    ctx.runtime.cell_gating.worker = type("Running", (), {"isRunning": lambda self: True, "cancel": lambda self: None})()

    edit(ctx)
    window._persistence.flush_all()

    assert ctx.state.cell_gating.load_notice == _kept("cell overrides", name)
    ctx.runtime.cell_gating.worker = None


def test_a_suspended_dataset_is_neither_copied_nor_written(shell, tmp_path):
    ctx, window, _said = shell
    root, name, content, edit, _written = _damaged(tmp_path, "cell overrides")
    load_controller.load_directory(ctx, root)

    with window._persistence.writes_suspended(root):
        edit(ctx)
        window._persistence.flush_all()

    assert _copies(root) == [] and (root / name).read_bytes() == content


# ── keep_copy on its own ─────────────────────────────────────────────────────

def test_a_copy_never_writes_over_a_file(tmp_path):
    p = tmp_path / "cell_sets.json"
    (tmp_path / "cell_sets.unreadable-1.json").write_bytes(b"an older one")
    p.write_bytes(b"new damage")

    assert keep_copy.keep_copy(p).name == "cell_sets.unreadable-2.json"
    assert keep_copy.keep_copy(p).name == "cell_sets.unreadable-2.json"
    assert (tmp_path / "cell_sets.unreadable-1.json").read_bytes() == b"an older one"
    assert _copies(tmp_path) == ["cell_sets.unreadable-1.json", "cell_sets.unreadable-2.json"]


def test_a_copy_cut_short_is_removed(tmp_path, monkeypatch):
    p = tmp_path / "cell_sets.json"
    p.write_bytes(b"damage")

    class _Full:
        def __init__(self, fh):
            self.fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            self.fh.close()

        def write(self, _data):
            raise OSError("No space left on device")

    real = open
    monkeypatch.setattr(keep_copy, "open", lambda *a: _Full(real(*a)), raising=False)
    with pytest.raises(OSError, match="No space"):
        keep_copy.keep_copy(p)

    assert _copies(tmp_path) == []
    assert p.read_bytes() == b"damage"


# ── The line stays ───────────────────────────────────────────────────────────

def test_the_line_the_control_writes_after_the_save_does_not_replace_the_message(shell, qtbot, tmp_path):
    ctx, window, said = shell
    root, name, _content, edit, _written = _damaged(tmp_path, "field exclusions")
    load_controller.load_directory(ctx, root)

    edit(ctx)
    ctx.notify.set_status("Excluded 1 field(s): debris.")          # as ``triage/controls.py`` does after the save
    qtbot.wait(1)

    assert said[-1] == _kept("field exclusions", name), said[-3:]


def test_the_message_is_not_said_again_over_the_next_load(shell, qtbot, tmp_path):
    ctx, window, said = shell
    root, _name, _content, edit, _written = _damaged(tmp_path, "field exclusions")
    load_controller.load_directory(ctx, root)
    edit(ctx)
    y = build_mini_dataset(tmp_path / "y")

    load_controller.load_directory(ctx, y)
    qtbot.wait(1)

    assert said[-1] == f"Loaded 4 well(s) — {y}", said[-3:]


def test_the_message_is_dropped_once_another_load_has_begun(shell, qtbot, tmp_path):
    ctx, window, said = shell
    root, _name, _content, edit, _written = _damaged(tmp_path, "field exclusions")
    load_controller.load_directory(ctx, root)
    edit(ctx)

    ctx.state.dataset.begin_load(build_mini_dataset(tmp_path / "y"))
    ctx.notify.set_status("Loading the next one")
    qtbot.wait(1)

    assert said[-1] == "Loading the next one", said[-3:]


@pytest.mark.parametrize("gated", [False, True])
def test_a_copy_made_during_a_load_is_said_after_it(shell, tmp_path, monkeypatch, gated):
    """An old ``qc_params.json`` is absorbed into a document that cannot be read, which moves the document aside."""
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    (root / DOC).write_bytes(b'{"field_exclusions": [{"well": "A0')
    (root / "qc_params.json").write_text(json.dumps({"qc_params": {"min_area": 7}}))
    if gated:
        worker = type("Running", (), {"isRunning": lambda self: True, "cancel": lambda self: None})()

        def start(_ctx):
            _ctx.runtime.cell_gating.worker = worker
            return True
        monkeypatch.setattr(load_controller, "_kick_off_gating_after_load", start)

    load_controller.load_directory(ctx, root)

    kept = ("persistence.json could not be read in full when this dataset was opened. It was kept as "
            "persistence.unreadable-1.json before saving over it.")
    assert said[-1].endswith(kept), said[-3:]
    if gated:
        assert kept in ctx.state.cell_gating.load_notice, ctx.state.cell_gating.load_notice
        ctx.runtime.cell_gating.worker = None


# ── Loaders, marks and messages ──────────────────────────────────────────────

def _raise(*_a, **_k):
    raise OSError("injected")


@pytest.mark.parametrize("domain,layer", [("cell_overrides", "cell overrides"), ("qc_params", "QC thresholds")])
def test_a_layer_whose_loader_raises_is_noted(shell, qtbot, tmp_path, monkeypatch, domain, layer):
    ctx, window, said = shell
    root = _curated(tmp_path / "x")
    name = "cell_overrides.json" if domain == "cell_overrides" else DOC
    before = (root / name).read_bytes()
    if domain == "qc_params":
        (root / DOC).write_text(json.dumps({**json.loads(before), "qc_params": {"min_area": 3}}))
        before = (root / name).read_bytes()
    monkeypatch.setitem(window._persistence._load, domain, _raise)
    load_controller.load_directory(ctx, root)

    (_edit_overrides if domain == "cell_overrides" else _edit_thresholds)(ctx)
    window._persistence.flush_all()
    qtbot.wait(1)

    assert (root / _copy_name(name)).read_bytes() == before
    assert said[-1] == _kept(layer, name), said[-3:]


def test_the_noted_sections_of_one_dataset_are_not_carried_to_the_next(shell, tmp_path):
    ctx, window, _said = shell
    root, _name, _content, _edit, _written = _damaged(tmp_path, "field exclusions")
    load_controller.load_directory(ctx, root)
    y = build_mini_dataset(tmp_path / "y")
    load_controller.load_directory(ctx, y)

    assert ctx.state.dataset.damaged_sections == {}
    _edit_exclusions(ctx)
    window._persistence.flush_all()
    assert _copies(y) == []


def test_a_save_refused_during_a_load_is_said_after_its_lines(shell, tmp_path, monkeypatch):
    ctx, _window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    (root / DOC).write_bytes(b'{"field_exclusions": [{"well": "A0')
    (root / "qc_params.json").write_text(json.dumps({"qc_params": {"min_area": 7}}))

    def read_only(self, _target):
        raise OSError("Read-only file system")

    monkeypatch.setattr(Path, "replace", read_only)
    load_controller.load_directory(ctx, root)

    assert said[-1].startswith("Loaded with") and said[-1].endswith(
        "The file is left as it is. A later save tries again; the edit is lost if none succeeds before you open a dataset "
        "or quit. See the log."), said[-3:]


def test_the_view_is_named_when_it_is_what_could_not_be_saved(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    root, _name, content, edit, _written = _damaged(tmp_path, "field exclusions")
    load_controller.load_directory(ctx, root)
    monkeypatch.setattr(keep_copy, "keep_copy", _raise)
    edit(ctx)

    window._persistence.save("view_state")

    assert said[-1].startswith("WARNING — persistence.json (field exclusions, saved view) could not be saved"), said[-1]


def test_leaving_with_only_the_view_refused_does_not_claim_changes(shell, tmp_path, monkeypatch):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    content = json.dumps({"view_state": {"schema_version": 999}}).encode()
    (root / DOC).write_bytes(content)
    load_controller.load_directory(ctx, root)
    monkeypatch.setattr(keep_copy, "keep_copy", _raise)

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "y"))

    assert said[-1] == ("WARNING — persistence.json (saved view) could not be saved to disk (it could not be read in full "
                        "when x was opened, and no copy of it could be made: injected). The file is left as it is, and the "
                        "saved view of x was not updated. See the log."), said[-3:]
    assert (root / DOC).read_bytes() == content


# ── A file repaired while the app is open ────────────────────────────────────

def test_a_section_repaired_by_hand_is_carried_on_by_the_next_view_save(shell, tmp_path):
    ctx, window, _said = shell
    root, name, content, _edit, _written = _damaged(tmp_path, "field exclusions")
    load_controller.load_directory(ctx, root)
    repaired = [{"well": "A01", "fov": "1", "timepoint": "24h", "reason": "repaired", "at": ""}]
    (root / name).write_text(json.dumps({**json.loads(content), "field_exclusions": repaired}))

    view_state.save_to_data_dir(ctx)

    view_state.save_to_data_dir(ctx)
    assert json.loads((root / name).read_text())["field_exclusions"] == repaired
    assert _copies(root) == []

    before_edit = (root / name).read_bytes()
    _edit_exclusions(ctx)                       # still not on screen, so the repaired file is kept before it is replaced
    window._persistence.flush_all()
    assert (root / _copy_name(name)).read_bytes() == before_edit


def test_a_section_removed_by_hand_stays_removed(shell, tmp_path):
    ctx, _window, _said = shell
    root, name, content, _edit, _written = _damaged(tmp_path, "field exclusions")
    load_controller.load_directory(ctx, root)
    doc = json.loads(content)
    del doc["field_exclusions"]
    (root / name).write_text(json.dumps(doc))

    view_state.save_to_data_dir(ctx)

    assert "field_exclusions" not in json.loads((root / name).read_text())


def test_a_file_that_has_stopped_parsing_is_copied_before_any_save(shell, tmp_path):
    ctx, _window, _said = shell
    root, name, _content, _edit, _written = _damaged(tmp_path, "field exclusions")
    load_controller.load_directory(ctx, root)
    (root / name).write_bytes(b"{half a repair")

    view_state.save_to_data_dir(ctx)

    assert (root / _copy_name(name)).read_bytes() == b"{half a repair"


def _two_damaged(tmp_path):
    """A dataset with the field exclusions and the triage decisions damaged: ``(root, its document)``."""
    root = build_mini_dataset(tmp_path / "x")
    doc = {"schema_version": 1, "field_exclusions": {"a": 1}, "triage_decisions": [1]}
    (root / DOC).write_text(json.dumps(doc))
    return root, doc


REPAIRED = [{"well": "A02", "fov": "1", "timepoint": "24h", "reason": "repaired", "at": ""}]


def _repair(root):
    (root / DOC).write_text(json.dumps({**json.loads((root / DOC).read_text()), "field_exclusions": REPAIRED}))


def _save_line_order(ctx, window, *wells):
    ctx.state.plot.line_order_wells = list(wells)
    window._persistence.save("line_order")


def test_a_repair_made_after_a_copy_for_another_section_is_carried_on(shell, tmp_path):
    ctx, window, _said = shell
    root, _doc_then = _two_damaged(tmp_path)
    load_controller.load_directory(ctx, root)
    _edit_decisions(ctx)
    assert _copies(root) == [_copy_name(DOC)]
    _repair(root)

    _save_line_order(ctx, window, "A02")

    saved = json.loads((root / DOC).read_text())
    assert saved["field_exclusions"] == REPAIRED and saved["line_order"]["wells"] == ["A02"]
    assert _copies(root) == [_copy_name(DOC)]

    before_edit = (root / DOC).read_bytes()
    _edit_exclusions(ctx)                       # the repair is in no copy yet
    assert _copies(root) == [_copy_name(DOC), _copy_name(DOC, 2)]
    assert (root / _copy_name(DOC, 2)).read_bytes() == before_edit


def test_a_repair_replaced_straight_after_a_copy_for_another_section_is_copied(shell, tmp_path):
    ctx, _window, said = shell
    root, _doc_then = _two_damaged(tmp_path)
    load_controller.load_directory(ctx, root)
    _edit_decisions(ctx)
    _repair(root)
    repaired = (root / DOC).read_bytes()

    _edit_exclusions(ctx)

    assert (root / _copy_name(DOC, 2)).read_bytes() == repaired
    assert _kept("field exclusions", DOC, 2) in said, said[-3:]


def test_a_copy_of_a_file_that_had_stopped_parsing_does_not_count_for_the_sections_it_lacks(shell, tmp_path):
    ctx, window, _said = shell
    root, _doc_then = _two_damaged(tmp_path)
    load_controller.load_directory(ctx, root)
    (root / DOC).write_bytes(b"{half a repair")
    _save_line_order(ctx, window, "A02")
    assert _copies(root) == [_copy_name(DOC)]
    assert json.loads((root / DOC).read_text())["field_exclusions"] == {"a": 1}
    before_edit = (root / DOC).read_bytes()

    _edit_exclusions(ctx)

    assert (root / _copy_name(DOC, 2)).read_bytes() == before_edit


@pytest.mark.parametrize("layer", sorted(SECTIONS))
def test_a_refused_save_names_the_section_that_was_edited(shell, tmp_path, monkeypatch, layer):
    ctx, window, said = shell
    root = build_mini_dataset(tmp_path / "x")
    content = json.dumps({"ratios": "damage"}).encode()
    (root / DOC).write_bytes(content)
    load_controller.load_directory(ctx, root)
    monkeypatch.setattr(keep_copy, "keep_copy", _raise)
    window._persistence.save("ratios")          # refused, and still to be written by the next save

    SECTIONS[layer][2](ctx)
    window._persistence.flush_all()

    assert [line for line in said if line.startswith(f"WARNING — persistence.json (ratios, {layer}) could not be saved")], said
    assert (root / DOC).read_bytes() == content


# ── A name that cannot be taken ──────────────────────────────────────────────

def test_a_link_that_leads_nowhere_is_passed_over_for_the_next_name(shell, tmp_path):
    ctx, window, _said = shell
    root, name, content, edit, written = _damaged(tmp_path, "cell overrides")
    link = root / _copy_name(name)
    link.symlink_to(root / "nowhere")
    load_controller.load_directory(ctx, root)

    edit(ctx)
    window._persistence.flush_all()

    assert link.is_symlink() and not link.exists()
    assert (root / _copy_name(name, 2)).read_bytes() == content
    assert written in (root / name).read_bytes()


# ── fsync ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("code", ["ENOSPC", "EDQUOT", "EIO"])
def test_a_copy_that_did_not_reach_the_disk_stops_the_save(tmp_path, monkeypatch, code):
    p = tmp_path / "cell_sets.json"
    p.write_bytes(b"damage")

    def fail(_fd):
        raise OSError(getattr(errno, code), code)

    monkeypatch.setattr(keep_copy.os, "fsync", fail)
    with pytest.raises(OSError, match=code):
        keep_copy.keep_copy(p)
    assert _copies(tmp_path) == []


def test_a_filesystem_without_fsync_still_keeps_the_copy(tmp_path, monkeypatch):
    p = tmp_path / "cell_sets.json"
    p.write_bytes(b"damage")

    def unsupported(_fd):
        raise OSError(errno.EINVAL, "Invalid argument")

    monkeypatch.setattr(keep_copy.os, "fsync", unsupported)

    assert keep_copy.keep_copy(p).read_bytes() == b"damage"


# ── The agent's writer (``checked_update.replace_blocks``) ───────────────────

def _replace(ctx, root, name, new):
    from review.persistence.checked_update import replace_blocks

    on_disk = json.loads((root / name).read_text())
    replace_blocks(ctx, root / name, new, {key: on_disk[key] for key in new if key in on_disk})


@pytest.mark.parametrize("new", [{"a": "b"}, ABSENT])
def test_the_agents_save_keeps_the_file_and_has_something_to_answer(shell, tmp_path, new):
    ctx, _window, _said = shell
    root, name, content, _edit, _written = _damaged(tmp_path, "triage decisions")
    load_controller.load_directory(ctx, root)

    _replace(ctx, root, name, {"triage_decisions": new})

    assert (root / _copy_name(name)).read_bytes() == content
    assert ctx.state.dataset.kept_said == [_kept("triage decisions", name)]


def test_the_agents_second_save_of_a_section_needs_no_second_copy(shell, tmp_path):
    ctx, _window, _said = shell
    root, _doc_then = _two_damaged(tmp_path)
    content = (root / DOC).read_bytes()
    load_controller.load_directory(ctx, root)

    _replace(ctx, root, DOC, {"triage_decisions": {"a": "b"}})
    _replace(ctx, root, DOC, {"triage_decisions": {"c": "d"}})
    _replace(ctx, root, DOC, {"field_exclusions": []})              # the first copy holds these as they were
    _replace(ctx, root, DOC, {"field_exclusions": REPAIRED})

    assert _copies(root) == [_copy_name(DOC)]
    assert (root / _copy_name(DOC)).read_bytes() == content
    assert ctx.state.dataset.kept_said == [_kept("triage decisions", DOC)]


def test_what_was_kept_of_the_last_dataset_is_not_answered_for_the_next(shell, tmp_path):
    ctx, _window, _said = shell
    root, name, _content, _edit, _written = _damaged(tmp_path, "triage decisions")
    load_controller.load_directory(ctx, root)
    _replace(ctx, root, name, {"triage_decisions": {"a": "b"}})
    assert ctx.state.dataset.kept_said

    load_controller.load_directory(ctx, build_mini_dataset(tmp_path / "y"))

    assert ctx.state.dataset.kept_said == []


def test_the_agents_save_of_another_section_needs_no_copy(shell, tmp_path):
    ctx, _window, _said = shell
    root, name, _content, _edit, _written = _damaged(tmp_path, "triage decisions")
    load_controller.load_directory(ctx, root)

    _replace(ctx, root, name, {"line_order": {"wells": ["B01"]}})

    assert _copies(root) == []


def test_the_agents_save_without_a_copy_writes_nothing(shell, tmp_path, monkeypatch):
    ctx, _window, _said = shell
    root, name, content, _edit, _written = _damaged(tmp_path, "triage decisions")
    load_controller.load_directory(ctx, root)
    monkeypatch.setattr(keep_copy, "keep_copy", _raise)

    with pytest.raises(OSError, match="persistence.json \\(triage decisions\\) could not be read in full when this dataset "
                                      "was opened, and no copy of it could be made: injected"):
        _replace(ctx, root, name, {"triage_decisions": {}})

    assert (root / name).read_bytes() == content


def test_the_agents_save_of_a_damaged_file_of_its_own_keeps_it(shell, tmp_path):
    from review.persistence.checked_update import replace_blocks

    ctx, _window, _said = shell
    root = build_mini_dataset(tmp_path / "x")
    content = b'{"version": 1, "sets": [{"name": 5}], "highlight": "gone"}'
    (root / "cell_sets.json").write_bytes(content)
    load_controller.load_directory(ctx, root)

    replace_blocks(ctx, root / "cell_sets.json", {"sets": []}, {})

    assert (root / "cell_sets.unreadable-1.json").read_bytes() == content
    assert ctx.state.dataset.damaged_files == {}


def test_the_agent_answers_with_what_was_kept_once(monkeypatch):
    import allwell_agent
    from review.core import headless_session

    said = ["x was kept"]
    ctx = SimpleNamespace(state=SimpleNamespace(dataset=SimpleNamespace(kept_said=said)),
                          features=SimpleNamespace(query=lambda *_a: {"ok": 1}),
                          persistence=SimpleNamespace(flush_all=lambda: None))
    monkeypatch.setattr(headless_session, "settle", lambda _ctx: None)
    worker = allwell_agent.Worker(build=lambda: SimpleNamespace(_ctx=ctx))
    worker.is_open = True

    assert worker.ask("agent.save_ratios", SimpleNamespace(image=None)) == {"ok": 1, "kept_copies": ["x was kept"]}
    assert worker.ask("agent.save_ratios", SimpleNamespace(image=None)) == {"ok": 1}
