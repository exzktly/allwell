"""Row L10: the one write path of corrections, used the way an in-app editor would use it.

No Motile Tracker and no bundle: the tests call ``controller.apply_track_ops``, ``preview_track_ops`` and
``withdraw_track_ops`` with operations they write themselves, on the page ``tests/_minimal_shell.py::build_page`` builds
for J13's tracked dataset with its images, and read what a person reads: the Traces view's lines, the Table view's rows,
the Lineage view's branches, the cell frame held in the dataset's cache, the viewer's track and the edits file.

The numbers are the fixture's script. Nucleus 1 is the whole-movie track 1 (twelve timepoints, ``00h00m`` to ``05h30m``);
a cut of its cell at ``03h00m`` (timepoint index 6) leaves track 1 the first six cells and a new track the last six.
Nucleus 8 is on the plate for seven timepoints and nucleus 9 for one (``01h30m``), so a ``link`` of nucleus 9 to nucleus 8's
cell at ``01h00m`` makes nucleus 8's lineage a fork at ``01h30m``.

**What follows a cut.** The viewer holds its track by a cell address (section 9.8), here the cell under the scrubber, which
is the *first* cell of the second half, so the focus follows that cell to the second half: the viewer then shows six frames,
from the cut to the end. (Row L10 words this "ends at the frame before the cut"; that is the first half, which does not
hold the anchor cell. The tests below assert what the refresh of row K1 specifies.)
"""

from __future__ import annotations

import ast
import json
import re

import pytest

from tests._repo_scan import parse_source, python_sources, rel
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR
from tests.test_tracking_viewer import _focus, _open

pytest.importorskip("tifffile")

LAST_TIMEPOINT = "05h30m"
CUT_AT = "03h00m"


@pytest.fixture(autouse=True)
def clean_memo():
    from review.data import track_store

    track_store.clear_memo()
    yield
    track_store.clear_memo()


# ── helpers: what an editor would write, and what a person reads ────────────────────────────────────────────────


def _frames(ds, *cells, well="A01"):
    """The ``frames`` of an operation naming *cells*: the checksum of each frame it was made on."""
    from pipeline import track_tables as tt

    sums = tt.frame_checksums(ds.out_dir / f"{well}_out.zip", schema=SCHEMA, sep=SEPARATOR)
    return {tp: sums[(fov, tp)] for fov, tp, _n in cells}


def _cut(ds, cell, **extra):
    return {"op": "cut", "cell": list(cell), "frames": _frames(ds, cell), **extra}


def _settled(st) -> bool:
    return st.bridge is None and st.refocus is None and st.data is not None


def _wait(qtbot, st, well="A01"):
    qtbot.waitUntil(lambda: _settled(st) and well in st.data, timeout=10000)


def _fig(ctx):
    return ctx.widgets.get("_tr_fig")


def _lines(ctx) -> dict[str, list[float]]:
    """The Traces view's lines: ``gid`` to the x-values of the line."""
    return {ln.get_gid(): ln.get_xdata().tolist() for ax in _fig(ctx).axes for ln in ax.get_lines()
            if (ln.get_gid() or "").startswith("track:")}


def _xs(ctx) -> list[list[float]]:
    return sorted(_lines(ctx).values())


def _table_ids(ctx) -> list[int]:
    from review.features.tracking import controller

    controller.set_view(ctx, "table")
    table = ctx.widgets.get("_tr_table")
    return sorted(int(table.item(r, 2).text()) for r in range(table.rowCount()))


def _branches(ctx) -> dict:
    return {c.get_gid(): [s.tolist() for s in c.get_segments()] for ax in _fig(ctx).axes for c in ax.collections
            if hasattr(c, "get_segments") and (c.get_gid() or "").startswith(("branch:", "connectors:"))}


def _edits(ds, well="A01") -> dict:
    return json.loads((ds.out_dir / "tracks" / f"{well}_edits.json").read_text(encoding="utf-8"))


def _cached_track(ctx, cell) -> int:
    """The ``track_id`` the dataset's cached frame holds for *cell* (the frame's field is the loader's normalised one)."""
    from domain.image_identity import normalize_fov

    fov, timepoint, nucleus = cell
    frame = ctx.state.dataset.cache["A01"]
    hit = frame[(frame["fov"].astype(str).map(normalize_fov) == normalize_fov(fov)) & (frame["timepoint"] == timepoint)
                & (frame["nucleus_id"] == nucleus)]
    assert len(hit) == 1
    return int(hit.iloc[0]["track_id"])


def _spy(monkeypatch, owner, name, events, snapshot=None):
    real = getattr(owner, name)

    def spy(*args, **kwargs):
        events.append((name, snapshot() if snapshot else None))
        return real(*args, **kwargs)

    monkeypatch.setattr(owner, name, spy)


def _whole_movie(qtbot, tmp_path, **kwargs):
    """The page with track 1 focused and the scrubber at ``03h00m``; ``(ctx, st, ds, viewer, cell)``."""
    ctx, st, ds = _open(qtbot, tmp_path, **kwargs)
    viewer = _focus(qtbot, ctx, "A01", 1, frames=12)
    viewer.set_position(6)
    cell = viewer.current_cell()
    assert cell == ("001", CUT_AT, 1) and viewer.focused_track() == ("A01", 1)
    return ctx, st, ds, viewer, cell


# ── (1) and (2): a cut an editor makes, and its withdrawal ──────────────────────────────────────────────────────


def test_a_cut_made_through_apply_track_ops_splits_every_view_and_the_edits_file_holds_one_app_operation(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds, viewer, cell = _whole_movie(qtbot, tmp_path)
    well, _track = viewer.focused_track()
    before = _xs(ctx)
    assert [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5] in before
    ids_before = _table_ids(ctx)
    controller.set_view(ctx, "traces")
    cached_before = _cached_track(ctx, cell)

    report = controller.apply_track_ops(ctx, well, [_cut(ds, viewer.current_cell(), source="app")])
    _wait(qtbot, st)

    first, second = [0.0, 0.5, 1.0, 1.5, 2.0, 2.5], [3.0, 3.5, 4.0, 4.5, 5.0, 5.5]
    assert _xs(ctx) == sorted([x for x in before if x != first + second] + [first, second])
    ids_after = _table_ids(ctx)
    assert len(ids_after) == len(ids_before) + 1 and set(ids_before) <= set(range(1, len(ids_after) + 1))
    controller.set_view(ctx, "traces")

    doc = _edits(ds)
    [op] = doc["ops"]
    assert (op["op"], op["cell"], op["source"]) == ("cut", list(cell), "app")
    assert re.fullmatch(r"[0-9a-f]{32}", op["id"]) and op["written_at"] and op["frames"] == _frames(ds, cell)
    assert report.applied == (op["id"],) and report.not_applicable == ()

    new = _cached_track(ctx, cell)
    assert new != cached_before and cached_before == 1
    # the focus follows the cell under the scrubber (the first cell of the second half), and the viewer is rebuilt on it
    assert st.focus == ("A01", new) and viewer.focused_track() == ("A01", new)
    qtbot.waitUntil(lambda: viewer.loaded_count() == 6, timeout=10000)
    viewer.set_position(0)
    assert viewer.current_timepoint() == CUT_AT and viewer.current_cell() == cell
    viewer.set_position(99)
    assert viewer.current_timepoint() == LAST_TIMEPOINT


def test_withdrawing_the_cut_restores_the_first_drawing_and_leaves_an_empty_edits_file(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds, viewer, cell = _whole_movie(qtbot, tmp_path)
    before = _lines(ctx)
    report = controller.apply_track_ops(ctx, "A01", [_cut(ds, cell, source="app")])
    _wait(qtbot, st)
    assert _lines(ctx) != before

    after = controller.withdraw_track_ops(ctx, "A01", report.applied)
    _wait(qtbot, st)
    assert _lines(ctx) == before
    assert _edits(ds) == {"format_version": 1, "ops": []}
    assert after.applied == () and st.focus == ("A01", 1) and viewer.focused_track() == ("A01", 1)
    qtbot.waitUntil(lambda: viewer.loaded_count() == 12, timeout=10000)
    assert _cached_track(ctx, cell) == 1


# ── (3): a link, a delete, and a delete of the whole focused track ──────────────────────────────────────────────


def test_a_link_makes_a_second_daughter_and_the_lineage_view_forks_at_the_daughters_timepoint(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    controller.set_view(ctx, "lineage")
    ctx.widgets.get("_tr_binder").write("lineage", "A01:4")
    assert sorted(_branches(ctx)) == ["branch:A01:4"] and len(_branches(ctx)["branch:A01:4"]) == 7
    parent, child = ("001", "01h00m", 8), ("001", "01h30m", 9)
    report = controller.apply_track_ops(ctx, "A01", [
        {"op": "link", "parent": list(parent), "child": list(child), "source": "app", "frames": _frames(ds, parent, child)}])
    _wait(qtbot, st)
    assert len(report.applied) == 1
    branches = _branches(ctx)
    # the root runs to 01h00m (three cells), then two daughters start at 01h30m: nucleus 8's other cells and nucleus 9's one
    assert sorted(branches) == ["branch:A01:4", "branch:A01:5", "branch:A01:6", "connectors:A01"]
    assert len(branches["branch:A01:4"]) == 3 and len(branches["branch:A01:5"]) == 4 and len(branches["branch:A01:6"]) == 1
    assert branches["branch:A01:5"][0][0][0] == branches["branch:A01:6"][0][0][0] == 1.25
    assert [[1.0, 0.0], [1.0, 1.0]] in branches["connectors:A01"]               # the fork's vertical, at the parent's end


def test_a_delete_of_one_mid_track_cell_removes_exactly_that_cell_s_segment(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    before = _lines(ctx)
    cell = ("001", CUT_AT, 1)
    report = controller.apply_track_ops(ctx, "A01", [{"op": "delete", "cell": list(cell), "source": "app", "frames": _frames(ds, cell)}])
    _wait(qtbot, st)
    assert len(report.applied) == 1 and report.deleted == frozenset({cell})
    # nucleus 1 was track 1; its cell at 3 h is gone and the cells after it are a new track, as decision 8 defines
    taken = sorted(x for xs in before.values() for x in xs)
    taken.remove(3.0)                                                               # one point, and only one, is gone
    assert sorted(x for xs in _lines(ctx).values() for x in xs) == taken
    assert [0.0, 0.5, 1.0, 1.5, 2.0, 2.5] in _xs(ctx) and [3.5, 4.0, 4.5, 5.0, 5.5] in _xs(ctx)
    assert _cached_track(ctx, ("001", "02h30m", 1)) == 1
    frame = ctx.state.dataset.cache["A01"]
    gone = frame[(frame["timepoint"] == CUT_AT) & (frame["nucleus_id"] == 1) & (frame["fov"].astype(str) == "1")]
    assert gone["track_id"].isna().all() and gone["track_edited"].all()


def test_a_delete_of_every_cell_of_the_focused_track_clears_the_focus_and_closes_the_viewer(qtbot, tmp_path):
    from review.core import inspector_service
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    track = controller.track_of(ctx, "A01", "001", "00h00m", 7)
    viewer = _focus(qtbot, ctx, "A01", track, frames=6)                           # nucleus 7: six timepoints, no relatives
    cells = [("001", tp, 7) for tp in ("00h00m", "00h30m", "01h00m", "01h30m", "02h00m", "02h30m")]
    report = controller.apply_track_ops(
        ctx, "A01", [{"op": "delete", "cell": list(c), "source": "app", "frames": _frames(ds, c)} for c in cells])
    qtbot.waitUntil(lambda: _settled(st) and st.focus is None, timeout=10000)
    assert len(report.applied) == 6
    assert viewer.focused_track() is None and st.frame is None
    assert inspector_service.inspector(ctx).tabWidget("detail") is None


# ── (4): an operation that cannot apply is never saved ──────────────────────────────────────────────────────────


def test_a_link_whose_parent_is_later_than_its_child_is_declined_and_nothing_is_written_or_refreshed(qtbot, tmp_path, monkeypatch):
    from review.domain.track_edits import REASON_NOT_EARLIER
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    parent, child = ("001", "02h00m", 1), ("001", "01h00m", 1)
    op = {"op": "link", "parent": list(parent), "child": list(child), "source": "app", "frames": _frames(ds, parent, child)}
    assert controller.preview_track_ops(ctx, "A01", [op]).not_applicable == (("#0", REASON_NOT_EARLIER),)
    refreshed = []
    monkeypatch.setattr(controller, "tr_refresh_well", lambda *a, **k: refreshed.append(a))
    report = controller.apply_track_ops(ctx, "A01", [op])
    assert report.applied == () and refreshed == []
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()


def test_only_the_operations_that_apply_are_saved_when_a_list_mixes_them(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    good = _cut(ds, ("001", CUT_AT, 1), source="app")
    stale = {**_cut(ds, ("001", "03h30m", 1), source="app"), "frames": {"03h30m": "deadbeef"}}
    nowhere = _cut(ds, ("001", CUT_AT, 1), source="app")
    nowhere["cell"] = ["001", CUT_AT, 99]
    report = controller.apply_track_ops(ctx, "A01", [nowhere, stale, good])
    _wait(qtbot, st)
    [saved] = _edits(ds)["ops"]
    assert saved["cell"] == ["001", CUT_AT, 1] and report.applied == (saved["id"],)
    preview = controller.preview_track_ops(ctx, "A01", [nowhere, stale])
    assert [i for i, _why in preview.not_applicable] == ["#0"] and preview.stale == ("#1",)


def test_source_batch_and_a_caller_s_id_reach_the_file_unchanged(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    batch, mine = "b" * 32, "c" * 32
    cells = [("001", CUT_AT, 1), ("001", "04h00m", 1)]
    ops = [{**_cut(ds, c, source="app", batch=batch), **({"id": mine} if i == 0 else {})} for i, c in enumerate(cells)]
    report = controller.apply_track_ops(ctx, "A01", ops)
    _wait(qtbot, st)
    saved = _edits(ds)["ops"]
    assert [(o["source"], o["batch"]) for o in saved] == [("app", batch)] * 2
    assert saved[0]["id"] == mine and re.fullmatch(r"[0-9a-f]{32}", saved[1]["id"]) and report.applied == (mine, saved[1]["id"])
    controller.withdraw_track_ops(ctx, "A01", [mine])                              # by id, one of the batch
    assert [o["id"] for o in _edits(ds)["ops"]] == [saved[1]["id"]]


# ── (5): the menu's Discard corrections ─────────────────────────────────────────────────────────────────────────


def _menu(ctx) -> dict:
    menu = ctx.widgets.get("_tr_correct_btn").menu()
    menu.aboutToShow.emit()
    return {a.text(): a for a in menu.actions()}


def test_discard_corrections_removes_only_the_named_fields_operations_and_says_how_many(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path, fovs=("001", "002"))
    DISCARD = "Discard corrections of A01 · field 001"
    assert DISCARD not in _menu(ctx)                                               # no operation yet: no action
    cells = [("001", CUT_AT, 1), ("001", "04h00m", 1), ("002", CUT_AT, 1)]
    controller.apply_track_ops(ctx, "A01", [_cut(ds, c, source="app") for c in cells])
    _wait(qtbot, st)
    assert len(_edits(ds)["ops"]) == 3
    actions = _menu(ctx)
    assert DISCARD in actions
    assert list(actions)[-2:] == [DISCARD, "Set Motile Tracker location…"]
    actions[DISCARD].trigger()
    _wait(qtbot, st)
    assert [o["cell"][0] for o in _edits(ds)["ops"]] == ["002"]
    sentence = "2 corrections of A01 · field 001 were discarded."
    assert ctx.widgets.get("_tr_roundtrip").status_text() == sentence
    assert ctx.widgets.get("_tr_status").text().endswith(sentence)
    assert DISCARD not in _menu(ctx)                                               # field 001 has none left


# ── (6): the call order, and the app's own sequence through the viewer ──────────────────────────────────────────


def test_apply_and_withdraw_write_then_invalidate_then_project_then_refresh_and_the_viewer_keeps_its_cell(qtbot, tmp_path,
                                                                                                          monkeypatch):
    from review.data import track_join, track_store
    from review.features.tracking import controller

    ctx, st, ds, viewer, cell = _whole_movie(qtbot, tmp_path)
    events: list[tuple[str, int]] = []

    def written() -> int:
        path = ds.out_dir / "tracks" / "A01_edits.json"
        return len(json.loads(path.read_text())["ops"]) if path.exists() else 0

    _spy(monkeypatch, track_store, "invalidate", events, written)
    _spy(monkeypatch, track_join, "apply_tracks_to_cache", events, written)
    _spy(monkeypatch, controller, "tr_refresh_well", events, written)

    report = controller.apply_track_ops(ctx, "A01", [_cut(ds, cell, source="app")])
    assert events == [("invalidate", 1), ("apply_tracks_to_cache", 1), ("tr_refresh_well", 1)]    # after the write
    _wait(qtbot, st)
    second = st.focus
    assert second is not None and second != ("A01", 1) and viewer.focused_track() == second
    qtbot.waitUntil(lambda: viewer.loaded_count() == 6, timeout=10000)
    assert viewer.current_cell() == cell

    events.clear()
    controller.withdraw_track_ops(ctx, "A01", report.applied)
    assert events == [("invalidate", 0), ("apply_tracks_to_cache", 0), ("tr_refresh_well", 0)]    # after the removal
    _wait(qtbot, st)
    assert st.focus == ("A01", 1) and viewer.focused_track() == ("A01", 1)
    qtbot.waitUntil(lambda: viewer.loaded_count() == 12, timeout=10000)
    assert viewer.current_cell() == cell

    events.clear()
    controller.withdraw_track_ops(ctx, "A01", ["f" * 32])                           # nothing to remove: nothing refreshed
    controller.apply_track_ops(ctx, "A01", [])
    assert events == []


def test_two_calls_in_a_row_before_the_first_refresh_lands_keep_the_focus_on_the_first_anchor(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds, viewer, cell = _whole_movie(qtbot, tmp_path)
    other = ("001", "04h30m", 1)
    controller.apply_track_ops(ctx, "A01", [_cut(ds, cell, source="app")])
    controller.apply_track_ops(ctx, "A01", [_cut(ds, other, source="app")])        # the first one's page data is gone
    _wait(qtbot, st)
    assert [o["cell"] for o in _edits(ds)["ops"]] == [list(cell), list(other)]
    # three tracks of nucleus 1 now: 00h00m-02h30m, 03h00m-04h00m, 04h30m-05h30m; the anchor (03h00m) is in the middle one
    assert st.focus is not None and st.focus == ("A01", _cached_track(ctx, cell)) and viewer.focused_track() == st.focus
    qtbot.waitUntil(lambda: viewer.loaded_count() == 3, timeout=10000)
    assert viewer.current_cell() == cell


# ── (7): nothing else writes the file ───────────────────────────────────────────────────────────────────────────

CONTROLLER = "review/features/tracking/controller.py"
WRITERS = {"append_ops": {CONTROLLER}, "remove_ops": {CONTROLLER}}
PATH_OWNERS = {"review/persistence/track_edits.py", "review/data/track_store.py"}


def _called(tree: ast.AST) -> list[tuple[str, int]]:
    """``(name, line)`` of every call whose callee is one of the guarded names, bare or as an attribute."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
            if name in (*WRITERS, "edits_path"):
                found.append((name, node.lineno))
    return found


def test_no_module_writes_or_locates_the_edits_file_except_the_one_write_path():
    bad = []
    for path in python_sources(roots=("review", "analyze")):
        for name, line in _called(parse_source(path)):
            allowed = WRITERS.get(name, PATH_OWNERS)
            if rel(path) not in allowed:
                bad.append(f"{rel(path)}:{line} calls {name}()")
    assert not bad, (
        "corrections are written by the tracking controller's apply_track_ops / withdraw_track_ops alone, and the edits "
        "file is located only by review/persistence/track_edits.py and review/data/track_store.py:\n  " + "\n  ".join(bad))


def test_the_writers_are_called_by_the_controller_and_the_path_by_its_two_owners():
    """The guard above is not vacuous: each allowed file really makes the calls it is allowed."""
    seen: dict[str, set[str]] = {}
    for path in python_sources(roots=("review",)):
        for name, _line in _called(parse_source(path)):
            seen.setdefault(name, set()).add(rel(path))
    assert seen["append_ops"] == {CONTROLLER} and seen["remove_ops"] == {CONTROLLER}
    assert seen["edits_path"] == PATH_OWNERS
