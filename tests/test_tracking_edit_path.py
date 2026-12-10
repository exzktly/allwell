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
    new_id = st.focus[1]
    assert len(ids_after) == len(ids_before) + 1 and {1, new_id} <= set(ids_after) and new_id != 1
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

DISCARD = "Discard corrections of A01 · field 001"


def _asked(monkeypatch, answer: str = "yes") -> list:
    """Answer *Discard corrections*' question as a person would, and record ``(title, text)`` of each time it was asked."""
    from PySide6.QtWidgets import QMessageBox

    asked: list = []

    def question(_parent, title, text, _buttons=None, _default=None):
        asked.append((title, text))
        return QMessageBox.StandardButton.Yes if answer == "yes" else QMessageBox.StandardButton.No

    monkeypatch.setattr(QMessageBox, "question", staticmethod(question))
    return asked


def _menu(ctx) -> dict:
    menu = ctx.widgets.get("_tr_correct_btn").menu()
    menu.aboutToShow.emit()
    return {a.text(): a for a in menu.actions()}


def _link(ds, parent, child, **extra):
    return {"op": "link", "parent": list(parent), "child": list(child), "frames": _frames(ds, parent, child), **extra}


def test_discard_corrections_removes_only_the_named_fields_operations_and_says_how_many(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import controller

    asked = _asked(monkeypatch)

    ctx, st, ds = _open(qtbot, tmp_path, fovs=("001", "002"))
    assert DISCARD not in _menu(ctx)                                               # no operation yet: no action
    parent, child = ("001", "01h00m", 8), ("001", "01h30m", 9)
    cells = [("001", CUT_AT, 1), ("001", "04h00m", 1), ("002", CUT_AT, 1)]
    controller.apply_track_ops(ctx, "A01", [_cut(ds, c, source="app") for c in cells]
                               + [_link(ds, parent, child, source="app")])
    _wait(qtbot, st)
    assert len(_edits(ds)["ops"]) == 4
    actions = _menu(ctx)
    assert DISCARD in actions
    assert list(actions)[-2:] == [DISCARD, "Set Motile Tracker location…"]
    actions[DISCARD].trigger()                                                       # the link is field 001's too
    assert asked == [("Discard corrections?", "Discard the corrections of A01 · field 001?\n\n"
                      "This removes 3 track corrections and 0 outline corrections of this field. Other fields are not "
                      "touched, and what is removed cannot be brought back except by correcting the field again.")]
    _wait(qtbot, st)
    assert [(o.get("cell") or o["child"])[0] for o in _edits(ds)["ops"]] == ["002"]
    sentence = "3 corrections of A01 · field 001 were discarded."
    assert ctx.widgets.get("_tr_roundtrip").status_text() == sentence
    assert ctx.widgets.get("_tr_status").text().endswith(sentence)
    assert DISCARD not in _menu(ctx)                                               # field 001 has none left


def test_the_sentence_counts_what_was_removed_and_says_so_when_some_remain_or_have_no_id(qtbot, tmp_path, monkeypatch):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    rt = ctx.widgets.get("_tr_roundtrip")
    controller.apply_track_ops(ctx, "A01", [_cut(ds, ("001", CUT_AT, 1), source="app"),
                                            _cut(ds, ("001", "04h00m", 1), source="app")])
    _wait(qtbot, st)
    ids = [o["id"] for o in _edits(ds)["ops"]]
    real = controller.withdraw_track_ops
    monkeypatch.setattr(controller, "withdraw_track_ops", lambda ctx_, well, wanted: real(ctx_, well, list(wanted)[:1]))
    rt.discard_corrections("A01", "001", ids)                                       # the writer removed only the first
    _wait(qtbot, st)
    assert rt.status_text() == "1 of 2 corrections of A01 · field 001 could not be removed."
    assert [o["id"] for o in _edits(ds)["ops"]] == ids[1:]
    monkeypatch.setattr(controller, "withdraw_track_ops", real)
    rt.discard_corrections("A01", "001", ids[1:])
    _wait(qtbot, st)
    assert rt.status_text() == "1 correction of A01 · field 001 was discarded."
    assert _edits(ds)["ops"] == []
    # a hand-written operation with no id cannot be withdrawn by id: the menu says so
    nameless = _cut(ds, ("001", "04h00m", 1), source="app")
    doc = {"format_version": 1, "ops": [nameless, {**_cut(ds, ("001", CUT_AT, 1)), "id": "a" * 32}]}
    (ds.out_dir / "tracks" / "A01_edits.json").write_text(json.dumps(doc))
    controller.tr_refresh_well(ctx, "A01")
    _wait(qtbot, st)
    _asked(monkeypatch)
    _menu(ctx)[DISCARD].trigger()
    _wait(qtbot, st)
    assert rt.status_text() == ("1 correction of A01 · field 001 was discarded. "
                                "1 correction with no id cannot be discarded here.")
    assert [o.get("id") for o in _edits(ds)["ops"]] == [None]


def test_a_file_that_cannot_be_rewritten_is_said_in_the_status_line_and_never_reaches_the_crash_dialog(qtbot, tmp_path,
                                                                                                    monkeypatch):
    import review.persistence.track_edits as track_edits
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    controller.apply_track_ops(ctx, "A01", [_cut(ds, ("001", CUT_AT, 1), source="app")])
    _wait(qtbot, st)
    ids = [o["id"] for o in _edits(ds)["ops"]]
    rt = ctx.widgets.get("_tr_roundtrip")

    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(track_edits, "_write", refuse)
    rt.discard_corrections("A01", "001", ids)                                       # raises nothing
    assert rt.status_text() == "The corrections of A01 · field 001 could not be discarded: [Errno 13] Permission denied."
    assert [o["id"] for o in _edits(ds)["ops"]] == ids                               # nothing was removed
    monkeypatch.undo()
    doc = _edits(ds)
    (ds.out_dir / "tracks" / "A01_edits.json").write_text(json.dumps({**doc, "format_version": 2}))
    rt.discard_corrections("A01", "001", ids)
    assert rt.status_text().startswith("The corrections of A01 · field 001 could not be discarded: the corrections were "
                                       "written in format 2")


def test_discard_is_not_offered_for_the_field_a_motile_session_has_open(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path, fovs=("001", "002"))
    controller.apply_track_ops(ctx, "A01", [_cut(ds, ("001", CUT_AT, 1), source="app")])
    _wait(qtbot, st)
    rt = ctx.widgets.get("_tr_roundtrip")
    assert DISCARD in _menu(ctx)
    for state in ("starting", "open", "returned"):
        rt.state, rt.well, rt.fov = state, "A01", "001"
        assert DISCARD not in _menu(ctx), state
    rt.state, rt.well, rt.fov = "open", "A01", "002"                                 # a session on another field
    assert DISCARD in _menu(ctx)
    rt.state, rt.well, rt.fov = "idle", None, None
    assert DISCARD in _menu(ctx)


# ── the spellings underneath: an archive or an edits file the store finds under another spelling of the label ───


def _respell(ds, old, new, folder=""):
    base = ds.out_dir / folder if folder else ds.out_dir
    (base / old).rename(base / new)


def test_an_archive_spelled_a1_still_judges_staleness(qtbot, tmp_path):
    from review.data import track_store
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    stale = {**_cut(ds, ("001", CUT_AT, 1), source="app"), "frames": {CUT_AT: "deadbeef"}}
    _respell(ds, "A01_out.zip", "A1_out.zip")
    track_store.clear_memo()
    assert controller.preview_track_ops(ctx, "A01", [stale]).stale == ("#0",)
    assert controller.apply_track_ops(ctx, "A01", [stale]).applied == ()
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()


def test_an_archive_that_cannot_be_read_declines_every_operation_with_a_problem(qtbot, tmp_path, monkeypatch):
    from review.data import track_store
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    good = _cut(ds, ("001", CUT_AT, 1), source="app")
    track_store.clear_memo()
    from pipeline import track_tables as tt

    def broken(*args, **kwargs):
        raise tt.TrackFormatError("two label images for one frame")

    monkeypatch.setattr(tt, "frame_checksums", broken)
    report = controller.preview_track_ops(ctx, "A01", [good])
    assert report.applied == () and "two label images for one frame" in report.problem
    assert controller.apply_track_ops(ctx, "A01", [good]).applied == ()
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()


def test_an_edits_file_spelled_a1_is_the_file_an_apply_writes_and_a_discard_removes_from(qtbot, tmp_path, monkeypatch):
    _asked(monkeypatch)
    from review.data import track_store
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    tracks = ds.out_dir / "tracks"
    (tracks / "A1_edits.json").write_text(json.dumps({"format_version": 1, "ops": []}))
    track_store.clear_memo()
    controller.tr_refresh_well(ctx, "A01")
    _wait(qtbot, st)
    before = _xs(ctx)
    controller.apply_track_ops(ctx, "A01", [_cut(ds, ("001", CUT_AT, 1), source="app")])
    _wait(qtbot, st)
    assert not (tracks / "A01_edits.json").exists()                                  # no second file beside the first
    assert [o["cell"] for o in json.loads((tracks / "A1_edits.json").read_text())["ops"]] == [["001", CUT_AT, 1]]
    assert _xs(ctx) != before                                                         # and the page shows the cut
    _menu(ctx)[DISCARD].trigger()
    _wait(qtbot, st)
    assert json.loads((tracks / "A1_edits.json").read_text())["ops"] == []
    assert ctx.widgets.get("_tr_roundtrip").status_text() == "1 correction of A01 · field 001 was discarded."
    assert _xs(ctx) == before


def test_an_id_the_writer_would_refuse_is_declined_by_the_preview_and_never_raises(qtbot, tmp_path):
    from review.features.tracking import controller

    ctx, st, ds = _open(qtbot, tmp_path)
    cell = ("001", CUT_AT, 1)
    odd = {**_cut(ds, cell, source="app"), "id": "my-op-1"}
    blank = {**_cut(ds, cell, source="app"), "id": ""}
    report = controller.preview_track_ops(ctx, "A01", [odd, blank])
    assert report.applied == () and [i for i, _why in report.not_applicable] == ["my-op-1", "#1"]
    assert controller.apply_track_ops(ctx, "A01", [odd, blank]).applied == ()
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()
    fine = {**_cut(ds, cell, source="app"), "id": "d" * 32}
    assert controller.preview_track_ops(ctx, "A01", [odd, fine]).applied == ("d" * 32,)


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

GUARDED = ("append_ops", "remove_ops", "edits_path")
CONTROLLER = "review/features/tracking/controller.py"
TRACK_EDITS = "review/persistence/track_edits.py"
TRACK_STORE = "review/data/track_store.py"

#: Where a guarded name may be loaded, and where the literal ``_edits.json`` may be written, each with the reason. A
#: writer is allowed by function name, never by file: the controller's other 900 lines may not touch the file.
ALLOWED_USES: dict[tuple[str, str, str | None], str] = {
    ("append_ops", CONTROLLER, "apply_track_ops"): "the one place a correction is saved",
    ("remove_ops", CONTROLLER, "withdraw_track_ops"): "the one place a correction is withdrawn",
    ("append_ops", CONTROLLER, "apply_mask_ops"):
        "the one place a segmentation correction is saved (review.persistence.mask_edits.append_ops, a different file "
        "with its own writer: <WELL>_mask_corrections.json)",
    ("remove_ops", CONTROLLER, "withdraw_mask_ops"):
        "the one place a segmentation correction is withdrawn (review.persistence.mask_edits.remove_ops)",
    ("edits_path", TRACK_EDITS, None): "finds the file under any spelling of the label, for read, append and remove",
    ("edits_path", TRACK_STORE, None): "names the path an absent edits file would have, to stat it",
    ("edits_path", "datasets/core/track_files.py", None):
        "copies the tracking files between datasets; it moves the file whole and writes no correction",
}
#: The files that may spell ``_edits.json``; each is one of the owners above or the definition of the name itself.
LITERAL_OWNERS = {
    TRACK_EDITS, TRACK_STORE, "pipeline/track_tables.py",
    "datasets/core/track_files.py",
}


class _Uses(ast.NodeVisitor):
    """Every use of a guarded name in a module: ``(kind, name, line, enclosing function)``."""

    def __init__(self) -> None:
        self.found: list[tuple[str, str, int, str | None]] = []
        self._stack: list[str] = []

    def _fn(self, node) -> None:
        self._stack.append(node.name)
        self.generic_visit(node)
        self._stack.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = _fn

    def _add(self, kind: str, name: str, node) -> None:
        self.found.append((kind, name, node.lineno, self._stack[-1] if self._stack else None))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:                                  # ``as`` renames it, so the import is what is seen
            if alias.name in GUARDED:
                self._add("import", alias.name, node)

    def visit_Name(self, node: ast.Name) -> None:                # a call, a reference stored in a tuple, a default
        if isinstance(node.ctx, ast.Load) and node.id in GUARDED:
            self._add("load", node.id, node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if isinstance(node.ctx, ast.Load) and node.attr in GUARDED:
            self._add("load", node.attr, node)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and "_edits.json" in node.value:
            self._add("literal", "_edits.json", node)


def _uses(tree: ast.AST) -> list[tuple[str, str, int, str | None]]:
    visitor = _Uses()
    visitor.visit(tree)
    return visitor.found


def _allowed(name: str, path: str, function: str | None, kind: str) -> bool:
    if kind == "literal":
        return path in LITERAL_OWNERS
    if (name, path, function) in ALLOWED_USES or (name, path, None) in ALLOWED_USES:
        return True
    # the controller imports the two writers at module scope; the call is what is confined to a function
    return kind == "import" and path == CONTROLLER and name in ("append_ops", "remove_ops")


def test_no_module_writes_or_locates_the_edits_file_except_the_one_write_path():
    bad = []
    for path in python_sources():
        for kind, name, line, function in _uses(parse_source(path)):
            if not _allowed(name, rel(path), function, kind):
                where = f" in {function}()" if function else ""
                bad.append(f"{rel(path)}:{line}{where} {'writes the name' if kind == 'literal' else 'uses'} {name}")
    assert not bad, (
        "corrections are written by the tracking controller's apply_track_ops / withdraw_track_ops alone, and the edits "
        "file is located only by review/persistence/track_edits.py and review/data/track_store.py (and copied whole by "
        "datasets/core/track_files.py):\n  " + "\n  ".join(bad))


def test_every_allowed_use_is_a_real_use():
    """The roster is not stale: each row still matches a use in its file, so a row cannot outlive what it exempts."""
    seen: set[tuple[str, str, str | None]] = set()
    for path in python_sources():
        for kind, name, _line, function in _uses(parse_source(path)):
            if kind != "literal":
                seen.add((name, rel(path), function))
                seen.add((name, rel(path), None))
    missing = [row for row in ALLOWED_USES if row not in seen]
    assert not missing, f"allowed uses that no longer exist: {missing}"


def test_the_controller_is_allowed_to_write_by_function_not_by_file():
    assert _allowed("append_ops", CONTROLLER, "apply_track_ops", "load")
    assert _allowed("remove_ops", CONTROLLER, "withdraw_track_ops", "load")
    assert not _allowed("append_ops", CONTROLLER, "withdraw_track_ops", "load")     # each writer is its own function's
    assert not _allowed("remove_ops", CONTROLLER, "tr_refresh_well", "load")
    assert not _allowed("edits_path", CONTROLLER, "apply_track_ops", "load")
    assert not _allowed("append_ops", CONTROLLER, None, "load")                     # nor module scope
    # the mask writers are the same: one function each, and neither may write the other's file
    assert _allowed("append_ops", CONTROLLER, "apply_mask_ops", "load")
    assert _allowed("remove_ops", CONTROLLER, "withdraw_mask_ops", "load")
    assert not _allowed("append_ops", CONTROLLER, "withdraw_mask_ops", "load")
    assert not _allowed("remove_ops", CONTROLLER, "apply_mask_ops", "load")
    assert not _allowed("append_ops", CONTROLLER, "preview_mask_ops", "load")
