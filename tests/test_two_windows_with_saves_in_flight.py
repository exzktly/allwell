"""Two windows on one dataset while saves are still on their way: what a save changes is decided from the file as it is
when it is written, so another window's save that gets there first is kept, or copied, and what one window takes back
stays taken back.

Two real shells, the real savers and real files. A write "in flight" is a job handed to ``_io.background_writes`` and run
later, which is what the background writer does with it, only at a moment the test chooses.
"""

from __future__ import annotations

import random
import time

import pytest

pytest.importorskip("PySide6")

from review.core import cell_sets, load_controller  # noqa: E402
from review.persistence import _doc, _io  # noqa: E402
from review.persistence.checked_update import ABSENT, replace_blocks  # noqa: E402
from tests.test_a_damaged_curation_file_is_kept import _row, _save_line_order, triage  # noqa: E402
from tests.test_two_windows_on_one_dataset import (  # noqa: E402
    DOC, _copies, _document, _kept, _new_set, _override, _ratio, _ratio_names, _root, _save_ratio, _stored_ratio, _window,
)

SAVED_SETS = "cell_sets.json"
OVERRIDES = "cell_overrides.json"


def _fields(root, name=DOC):
    return sorted(str(row["fov"]) for row in _document(root, name).get("field_exclusions") or [])


def _nuclei(root, name=OVERRIDES):
    return sorted(str(row["nucleus_id"]) for row in _document(root, name).get("overrides") or [])


def _sets(root, name=SAVED_SETS):
    return sorted(row["name"] for row in _document(root, name).get("sets") or [])


def _exclude(ctx, window, item):
    triage.exclude_fields(ctx, [_row(fov=item)], "debris")
    ctx.persistence.flush_all()


def _restore(ctx, window, item):
    triage.restore_fields(ctx, [_row(fov=item)])
    ctx.persistence.flush_all()


def _include_again(ctx, window, item):
    ctx.runtime.review.included_overrides.pop(("A01", "1", "24", item), None)
    window._persistence.save("cell_overrides")


def _delete(ctx, window, item):
    cell_sets.delete_set(ctx, item)
    ctx.persistence.flush_all()


#: For each kind of item: how a window adds one and takes one away, what the file holds, and the file.
KINDS = {
    "sections": (_exclude, _restore, _fields, DOC),
    "cell exclusions": (_override, _include_again, _nuclei, OVERRIDES),
    "cell sets": (_new_set, _delete, _sets, SAVED_SETS),
}


def _pair(qtbot, monkeypatch, tmp_path, doc=None):
    root = _root(tmp_path, doc=doc)
    return root, _window(qtbot, monkeypatch, root), _window(qtbot, monkeypatch, root)


def _queued(jobs, act, ctx, *args):
    """*act*, with every write it hands the background writer held in *jobs* instead."""
    with pytest.MonkeyPatch.context() as m, _io.background_writes(jobs.append):
        m.setattr(ctx.persistence, "_enqueue", lambda _name, job: jobs.append(job))
        act(ctx, *args)


def _run(jobs):
    for job in jobs:
        ok, why = job()
        assert ok, why
    jobs.clear()


# ── what the other window takes back ─────────────────────────────────────────

@pytest.mark.parametrize("seeded", [False, True])
@pytest.mark.parametrize("kind", sorted(KINDS))
def test_what_the_other_window_takes_back_stays_taken_back(qtbot, monkeypatch, tmp_path, kind, seeded):
    add, remove, holds, _name = KINDS[kind]
    root = _root(tmp_path)
    one, w1, said1 = _window(qtbot, monkeypatch, root)
    if seeded:
        add(one, w1, "1")
    add(one, w1, "2")
    two, w2, said2 = _window(qtbot, monkeypatch, root)
    remove(two, w2, "2")
    left = holds(root)

    _save_line_order(one, w1, "A01")            # another section, and the file of its own saved with nothing new
    for domain in ("field_exclusions", "cell_overrides", "cell_sets"):
        w1._persistence.save(domain)
    one.persistence.flush_all()

    assert holds(root) == left and "2" not in left
    assert _copies(root) == [] and _kept(said1 + said2) == []


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_what_the_other_window_takes_back_is_copied_when_both_changed(qtbot, monkeypatch, tmp_path, kind):
    add, remove, holds, name = KINDS[kind]
    root = _root(tmp_path)
    one, w1, said1 = _window(qtbot, monkeypatch, root)
    add(one, w1, "2")
    add(one, w1, "3")
    two, w2, _said2 = _window(qtbot, monkeypatch, root)
    remove(two, w2, "3")

    add(one, w1, "4")

    assert holds(root) == ["2", "3", "4"]
    [copy] = _copies(root)
    assert holds(root, copy) == ["2"] and len(_kept(said1)) == 1 and copy in _kept(said1)[0]


# ── a write overtaken ────────────────────────────────────────────────────────

def _second_save(root, two, w2):
    _save_line_order(two, w2, "A02")


def _mine(one, w1, kind):
    add, _remove, _holds, _name = KINDS[kind]
    add(one, w1, "7")


def _queue_mine(jobs, one, w1, kind):
    add, _remove, _holds, _name = KINDS[kind]
    _queued(jobs, add, one, w1, "7")
    assert jobs, "the write was not held back"


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_a_write_queued_before_the_other_window_saved_is_not_lost(qtbot, monkeypatch, tmp_path, kind):
    add, _remove, holds, _name = KINDS[kind]
    root, (one, w1, _), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path)
    jobs: list = []
    _queue_mine(jobs, one, w1, kind)
    _second_save(root, two, w2)
    add(two, w2, "9")

    _run(jobs)

    assert "7" in holds(root) and _document(root)["line_order"]["wells"] == ["A02"]
    [copy] = _copies(root)
    assert holds(root, copy) == ["9"]


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_a_save_made_while_the_new_file_is_being_written_is_merged_with(qtbot, monkeypatch, tmp_path, kind):
    """The other window saves after this one has read the file and before it replaces it."""
    _add, _remove, holds, _name = KINDS[kind]
    root, (one, w1, _), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path)
    real = _io._retry_on_permission_error
    meanwhile = [lambda: _second_save(root, two, w2) if kind != "sections" else _save_ratio(two, w2, "THEIRS")]
    if kind != "sections":
        meanwhile = [lambda: KINDS[kind][0](two, w2, "9")]

    def _retry(op_name, op):
        done = real(op_name, op)
        if op_name == "write_tmp" and meanwhile:
            meanwhile.pop()()
        return done

    monkeypatch.setattr(_io, "_retry_on_permission_error", _retry)
    _mine(one, w1, kind)

    assert not meanwhile and "7" in holds(root)
    if kind == "sections":
        assert _ratio_names(root) == ["THEIRS"] and _copies(root) == []
    else:
        [copy] = _copies(root)
        assert holds(root, copy) == ["9"]


def test_a_write_slower_than_the_other_window_s_next_save_keeps_both(qtbot, monkeypatch, tmp_path):
    """The real background writer, held for half a second."""
    root, (one, w1, said1), (two, w2, said2) = _pair(qtbot, monkeypatch, tmp_path)
    real, slow = _io._replace_with_text, [0.5]

    def _slowly(*args, **kwargs):
        if slow:
            time.sleep(slow.pop())
        return real(*args, **kwargs)

    monkeypatch.setattr(_io, "_replace_with_text", _slowly)
    one.state.channel.ratio_metrics = _ratios("MINE")
    one.persistence.schedule_save("ratios")
    qtbot.waitUntil(lambda: not slow, timeout=5000)
    two.state.plot.line_order_wells = ["A02"]
    w2._persistence.save("line_order")
    one.persistence.flush_all()

    assert _ratio_names(root) == ["MINE"] and _document(root)["line_order"]["wells"] == ["A02"]
    assert _copies(root) == [] and _kept(said1 + said2) == []


def _ratios(name):
    from review.domain.ratio_models import ratios_from_dict
    return ratios_from_dict(_ratio(name))


# ── a save that did not land, and what is not there to copy ──────────────────

def test_a_save_that_failed_is_made_by_the_next_save_of_anything(qtbot, monkeypatch, tmp_path):
    root, (one, w1, _), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path, doc={"ratios": _stored_ratio("SEED")})
    with monkeypatch.context() as m:
        m.setattr(_io, "_replace_with_text", _full_disk)
        _save_ratio(one, w1, "MINE")
    _save_line_order(two, w2, "A02")

    _save_line_order(one, w1, "A01")

    assert _ratio_names(root) == ["MINE"]


def _full_disk(*_args, **_kwargs):
    raise OSError(28, "No space left on device")


def test_both_changed_and_the_other_removed_it_is_said(qtbot, monkeypatch, tmp_path):
    root, (one, w1, said1), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path, doc={"ratios": _stored_ratio("SEED")})
    two.state.channel.ratio_metrics = []
    w2._persistence.save("ratios")
    two.persistence.flush_all()
    assert not _document(root).get("ratios")

    _save_ratio(one, w1, "MINE")

    assert _ratio_names(root) == ["MINE"] and _copies(root) == []
    [line] = [line for line in said1 if "had been removed there" in line]
    assert line == ("persistence.json (ratios) was changed by another window or program after this dataset was "
                    "opened. It had been removed there, and what is on screen was saved.")


def test_nothing_is_said_of_a_section_that_was_never_there_to_remove(qtbot, monkeypatch, tmp_path):
    root, (one, w1, said1), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path)
    two.state.channel.ratio_metrics = []
    w2._persistence.save("ratios")
    two.persistence.flush_all()

    _save_ratio(one, w1, "MINE")

    assert _ratio_names(root) == ["MINE"] and _copies(root) == []
    assert not [line for line in said1 if "had been removed there" in line]


def test_a_file_that_vanishes_is_written_with_what_the_other_window_had_added(qtbot, monkeypatch, tmp_path):
    root, (one, w1, said1), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path, doc={"ratios": _stored_ratio("SEED")})
    _save_ratio(two, w2, "THEIRS")
    _save_line_order(one, w1, "A01")            # reads the file and leaves theirs in it
    (root / DOC).unlink()

    _save_line_order(one, w1, "A02")

    assert _ratio_names(root) == ["THEIRS"] and _document(root)["line_order"]["wells"] == ["A02"]
    assert _kept(said1) == []


@pytest.mark.parametrize("kind", ["cell exclusions", "cell sets"])
def test_a_cell_file_that_vanishes_is_written_again(qtbot, monkeypatch, tmp_path, kind):
    add, _remove, holds, name = KINDS[kind]
    root, (one, w1, said1), _two = _pair(qtbot, monkeypatch, tmp_path)
    add(one, w1, "1")
    (root / name).unlink()

    w1._persistence.save(name.removesuffix(".json"))
    one.persistence.flush_all()

    assert holds(root) == ["1"] and _kept(said1) == []


def test_a_copy_already_made_is_not_announced_again(qtbot, monkeypatch, tmp_path):
    root, (one, w1, said1), _two = _pair(qtbot, monkeypatch, tmp_path, doc={"ratios": _stored_ratio("SEED")})
    (root / DOC).write_bytes(b"{half")
    with monkeypatch.context() as m:
        m.setattr(_io, "_replace_with_text", _full_disk)
        _save_line_order(one, w1, "A01")

    _save_line_order(one, w1, "A02")

    assert len(_copies(root)) == 1 and len(_kept(said1)) == 1


# ── a dataset switch, and an agent ───────────────────────────────────────────

def _saved_in(folder):
    return {name: (folder / name).read_bytes() for _a, _r, _h, name in KINDS.values() if (folder / name).exists()}

@pytest.mark.parametrize("kind", sorted(KINDS))
def test_writes_queued_before_another_dataset_is_opened_land_in_their_own(qtbot, monkeypatch, tmp_path, kind):
    _add, _remove, holds, _name = KINDS[kind]
    root, (one, w1, said1), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path)
    other = _root(tmp_path, "y")
    jobs: list = []
    _queue_mine(jobs, one, w1, kind)
    _second_save(root, two, w2)
    load_controller.load_directory(one, other)
    before = _saved_in(other)

    _run(jobs)

    assert holds(root) == ["7"] and _document(root)["line_order"]["wells"] == ["A02"]
    assert _saved_in(other) == before and _kept(said1) == []


def test_an_agent_s_checked_write_between_two_windows_is_kept(qtbot, monkeypatch, tmp_path):
    root, (one, w1, said1), (two, w2, said2) = _pair(qtbot, monkeypatch, tmp_path)
    _exclude(one, w1, "1")
    held = _document(root)["field_exclusions"]
    replace_blocks(two, root / DOC, {"ratios": _stored_ratio("AGENT")}, {"ratios": ABSENT})

    _save_line_order(one, w1, "A01")
    _exclude(one, w1, "2")

    assert _ratio_names(root) == ["AGENT"] and _document(root)["field_exclusions"][:1] == held
    assert _copies(root) == [] and _kept(said1 + said2) == []
    _save_ratio(one, w1, "MINE")                # now both have changed it
    [copy] = _copies(root)
    assert _ratio_names(root, copy) == ["AGENT"] and len(_kept(said1)) == 1


# ── any order ────────────────────────────────────────────────────────────────

def _everything_held(root):
    held = set()
    for _add, _remove, holds, name in KINDS.values():
        paths = [name] + [copy for copy in _copies(root) if copy.startswith(name.removesuffix(".json") + ".")]
        held |= {(name, item) for path in paths if (root / path).exists() for item in holds(root, path)} \
            if name != DOC else {(name, str(row["fov"])) for path in paths if (root / path).exists()
                                 for row in _document(root, path).get("field_exclusions") or []}
    return held


def _in_the_files(root):
    return {(name, item) for _add, _remove, holds, name in KINDS.values() if (root / name).exists()
            for item in holds(root)}


@pytest.mark.parametrize("seed", range(4))
def test_any_order_of_two_windows_with_saves_in_flight_loses_nothing(qtbot, monkeypatch, tmp_path, seed):
    """Every item either window added and neither took away is in the file or a copy, and one that was taken away is
    back only when somebody was told."""
    chance = random.Random(seed)
    root = _root(tmp_path)
    windows = [_window(qtbot, monkeypatch, root) for _ in range(2)]
    queues: list[list] = [[], []]
    mine: list[dict] = [{kind: [] for kind in KINDS} for _ in range(2)]
    added: set = set()
    removed: set = set()
    for step in range(30):
        who = chance.randrange(2)
        ctx, window, _said = windows[who]
        kind = chance.choice(sorted(KINDS))
        add, remove, _holds, name = KINDS[kind]
        if mine[who][kind] and chance.random() < .4:
            item = mine[who][kind].pop(chance.randrange(len(mine[who][kind])))
            removed.add((name, item))
            _queued(queues[who], remove, ctx, window, item)
        else:
            item = str(100 + step)
            mine[who][kind].append(item)
            added.add((name, item))
            _queued(queues[who], add, ctx, window, item)
        for other in (0, 1):                    # each writer runs its jobs in order, when it gets to them
            if chance.random() < .4:
                _run(queues[other])
        if step % 10 == 9:
            _run(queues[0])
            _run(queues[1])
            assert added - removed <= _everything_held(root), (seed, step)
            told = _kept(windows[0][2] + windows[1][2])
            assert told or not (removed & _in_the_files(root)), (seed, step)


@pytest.mark.parametrize("seed", range(3))
def test_one_window_with_saves_in_flight_is_never_told(qtbot, monkeypatch, tmp_path, seed):
    chance = random.Random(seed)
    root, other = _root(tmp_path), _root(tmp_path, "y")
    ctx, window, said = _window(qtbot, monkeypatch, root)
    held: dict = {root: {kind: set() for kind in KINDS}, other: {kind: set() for kind in KINDS}}
    jobs: list = []
    here = root
    for step in range(40):
        kind = chance.choice(sorted(KINDS))
        add, remove, _holds, _name = KINDS[kind]
        if chance.random() < .1:
            here = chance.choice([root, other])
            _run(jobs)                          # what opening a dataset waits for
            load_controller.load_directory(ctx, here)
        elif held[here][kind] and chance.random() < .4:
            item = chance.choice(sorted(held[here][kind]))
            held[here][kind].discard(item)
            _queued(jobs, remove, ctx, window, item)
        else:
            held[here][kind].add(str(100 + step))
            _queued(jobs, add, ctx, window, str(100 + step))
        if chance.random() < .3:
            _run(jobs)
    _run(jobs)

    for folder, kinds in held.items():
        for kind, items in kinds.items():
            _add, _remove, holds, name = KINDS[kind]
            assert (holds(folder) if (folder / name).exists() else []) == sorted(items), (seed, folder.name, kind)
        assert _copies(folder) == []
    assert _kept(said) == [] and not [line for line in said if "had been removed there" in line]


# ── a reset, or a setup copied in, is an edit ────────────────────────────────

def test_clearing_curation_reaches_what_the_other_window_excluded_since(qtbot, monkeypatch, tmp_path):
    from review.core import reset_scopes

    root, (one, w1, said1), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path)
    _exclude(two, w2, "2")

    reset_scopes.clear_curation(one)
    one.persistence.flush_all()

    assert _fields(root) == []
    [copy] = _copies(root)
    assert _fields(root, copy) == ["2"] and len(_kept(said1)) == 1


def test_resetting_the_gates_drops_the_qc_thresholds_the_other_window_set_since(qtbot, monkeypatch, tmp_path):
    from review.core import reset_scopes
    from tests.test_a_damaged_curation_file_is_kept import _edit_thresholds

    root, (one, w1, said1), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path)
    _edit_thresholds(two)
    w2._persistence.save("qc_params")
    two.persistence.flush_all()
    assert _document(root)["qc_params"]

    reset_scopes._clear_gating(one)
    one.persistence.flush_all()

    assert "qc_params" not in _document(root) and len(_copies(root)) == 1 and len(_kept(said1)) == 1


def test_a_setup_copied_in_reaches_the_file_though_it_is_what_this_window_read(qtbot, monkeypatch, tmp_path):
    from review.persistence import recipe

    root, (one, w1, said1), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path, doc={"ratios": _stored_ratio("SEED")})
    source = _root(tmp_path, "source", doc={"ratios": _stored_ratio("SEED")})
    _save_ratio(two, w2, "THEIRS")

    result = recipe.apply_recipe(one, recipe.read_dataset_blocks(source), ["ratios"])

    assert result.applied == ["ratios"] and _ratio_names(root) == ["SEED"]
    [copy] = _copies(root)
    assert _ratio_names(root, copy) == ["THEIRS"]


# ── the sidecar a remote run fetches ─────────────────────────────────────────

def test_a_fetched_sidecar_that_cannot_take_the_local_one_s_place_leaves_it(tmp_path, monkeypatch):
    from services import remote_fetch_sidecar as sidecar

    info = tmp_path / "pipeline_info.json"
    info.write_text('{"variables": {"a": 1}}')

    def _refused(*_args):
        raise PermissionError(13, "held open")

    monkeypatch.setattr(sidecar.os, "replace", _refused)
    monkeypatch.setattr("util.retry_io.DEFAULT_BASE_DELAY_S", 0)

    _prior, pulled = sidecar.fetch_over_sidecar(info, lambda to: to.write_text("{}") > 0)

    assert not pulled and info.read_text() == '{"variables": {"a": 1}}'
    assert sorted(path.name for path in tmp_path.iterdir()) == ["pipeline_info.json"]


def test_a_transfer_that_raises_leaves_nothing_beside_the_sidecar(tmp_path):
    from services.remote_fetch_sidecar import fetch_over_sidecar

    info = tmp_path / "pipeline_info.json"
    info.write_text("{}")

    def _cut(to):
        to.write_text("{")
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError):
        fetch_over_sidecar(info, _cut)

    assert sorted(path.name for path in tmp_path.iterdir()) == ["pipeline_info.json"]


def test_a_copy_made_after_another_dataset_was_opened_names_the_one_it_is_of(qtbot, monkeypatch, tmp_path):
    root, (one, w1, said1), (two, w2, _said) = _pair(qtbot, monkeypatch, tmp_path)
    jobs: list = []
    _queue_mine(jobs, one, w1, "cell exclusions")   # a file nothing saves on the way out
    _override(two, w2, "9")
    load_controller.load_directory(one, _root(tmp_path, "y"))

    _run(jobs)

    [line] = _kept(said1)
    assert f"when {root.name} was opened" in line


# ── what a queued or repeated reading goes by ────────────────────────────────

def test_a_queued_write_keeps_what_was_not_read_in_its_own_dataset(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path)
    (root / "cell_overrides.json").write_bytes(b"{half")
    one, w1, _said = _window(qtbot, monkeypatch, root)
    jobs: list = []
    _queue_mine(jobs, one, w1, "cell exclusions")
    other = _root(tmp_path, "y")                    # which has the file, so nothing is noted of it there
    (other / "cell_overrides.json").write_text('{"version": 1, "overrides": []}')
    load_controller.load_directory(one, other)

    _run(jobs)

    assert _copies(root) == ["cell_overrides.unreadable-1.json"]


def test_a_section_read_again_while_a_save_of_it_is_owed_is_still_saved(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    one, w1, _said = _window(qtbot, monkeypatch, root)
    with monkeypatch.context() as m:
        m.setattr(_io, "_replace_with_text", _full_disk)
        _save_ratio(one, w1, "MINE")
    w1._persistence.load("ratios")

    _save_line_order(one, w1, "A01")

    assert _ratio_names(root) == ["MINE"]


def test_a_file_read_again_once_damaged_does_not_lose_what_had_been_seen_in_it(qtbot, monkeypatch, tmp_path):
    root = _root(tmp_path, doc={"ratios": _stored_ratio("SEED")})
    one, w1, _said = _window(qtbot, monkeypatch, root)
    (root / DOC).write_bytes(b"{half")
    one.state.dataset.persistence_doc = None        # as a save for an agent does
    _doc.read(one.state)

    _save_line_order(one, w1, "A01")

    assert _ratio_names(root) == ["SEED"]
