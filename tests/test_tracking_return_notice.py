"""Rows L7 and L8: the return of a Motile Tracker session, offered, applied and discarded on the real page.

The page is the Tracking page ``tests/_minimal_shell.py::build_page`` builds on J13's tracked dataset with images (well
``A01``, field ``001``, the script of ``tests/fixtures/tracked_dataset.py``). The session is the real menu action with a
``FakeProcess`` behind it; the return is written to the bundle the controller wrote, as the launcher would write it, with
four edits made in Motile Tracker:

* nucleus 1 is cut at index 6 (``03h00m``), so ``cut ["001", "03h00m", 1]``;
* nucleus 8 is deleted at index 3 (``01h30m``) from the graph, its mask left in the frame, and the editor bridges
  ``01h00m`` to ``02h00m``: a track ``delete`` and one ``link``;
* nucleus 7's mask loses a pixel at index 2: one mask ``paint`` of nucleus 7's returned pixels, its track untouched
  (decision D9: a changed mask is a mask edit, never a removed track);
* a cell the editor numbered 11,000,050 is added at index 11: one mask ``paint`` of a new cell, label 50, unlinked.

Five operations, then, two for the masks and three for the tracks, and the notice says so before one is written. The
mask writer is a recording stand-in set on the offer (``rt._return.mask_writer``): the Tracking controller's own
``apply_mask_ops`` is another row's, and what is asserted here is what is handed to it, and when.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PySide6.QtCore import QProcess

from review.features.tracking import controller
from tests.fixtures.tracked_dataset import timepoint_token
from tests.test_tracking_edit_path import _edits, _lines
from tests.test_tracking_roundtrip_session import GOOD, PYTHON, _bundle, _fake, _press_send
from tests.test_tracking_viewer import _open

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")
tifffile = pytest.importorskip("tifffile")

BASE = 1_000_000
LEAD = "Corrections came back from Motile Tracker."
SCRIPTED_TEXT = (
    "A01 · field 001: 1 link removed, 1 link added, 1 cell deleted. Masks: 1 cell redrawn, 1 added."
)
SCRIPTED_APPLIED = "5 corrections applied to A01 · field 001 (1 cell redrawn, 1 added)."
NOTHING = "A01 · field 001: nothing was changed."


_PATCH: dict = {}
#: What the stand-in mask writer was handed: ``(well, ops, track edits file existed then)`` per call.
MASK_CALLS: list = []


def _mask_writer(ctx, well, ops):
    """The stand-in for the controller's ``apply_mask_ops``: it records the call and judges the operations by their
    frame checksums as the real writer will (an archive that cannot be read, or a frame that changed, applies none)."""
    from types import SimpleNamespace

    from review.data import track_join

    MASK_CALLS.append((well, [dict(op) for op in ops], (Path(ctx.state.dataset.data_dir) / "tracks" / "A01_edits.json").exists()))
    sums, problem = controller._checksums(ctx, well, track_join.load_for(ctx, well))
    applied = [] if problem else [
        op["id"] for op in ops if sums is None or all(sums.get((op["fov"], t)) == c for t, c in op["frames"].items())]
    return SimpleNamespace(applied=applied, problem=problem)


@pytest.fixture(autouse=True)
def _holder(monkeypatch):
    """Hold ``monkeypatch`` for :func:`_session`, which patches only after the page's own data has been collected (the
    page collects on a real worker thread; the synchronous ``run_off_thread`` of the session tests would stall it)."""
    from review.data import track_store

    _PATCH["mp"] = monkeypatch
    track_store.clear_memo()
    yield
    _PATCH.clear()
    MASK_CALLS.clear()
    track_store.clear_memo()


def _synchronous() -> None:
    import core.worker_bridge as bridge
    from pipeline import nanowell_parallel
    from review.features.tracking import _roundtrip_controller as rc

    def run_now(fn, *, on_done, on_failed=None, **_kw):
        try:
            result = fn()
        except Exception as exc:                        # what the real bridge turns into ``on_failed(str(exc))``
            if on_failed is not None:
                on_failed(str(exc))
        else:
            on_done(result)
        return object()

    mp = _PATCH["mp"]
    mp.setattr(bridge, "run_off_thread", run_now)
    mp.setattr(rc.RoundTrip, "motile_python", property(lambda self: PYTHON))
    mp.setattr(nanowell_parallel, "memory_available", lambda *a, **k: 64 * 2**30)


def tp(i: int) -> str:
    return timepoint_token(i)


def _with_row(links, node, t, parent):
    """*links* with one more row; the index is never reused (``loc[len(links)]`` would overwrite a row after a drop)."""
    row = pd.DataFrame({"node_id": [node], "t": [t], "parent_node_id": [parent]}).astype("Int64")
    return pd.concat([links, row], ignore_index=True)


def _scripted(links, labels):
    """The four edits of this module's docstring, made on ``links`` (``node_id``, ``t``, ``parent_node_id``) and the
    returned label stack (node ids)."""
    links = links.copy()
    links.loc[links["node_id"] == 6 * BASE + 1, "parent_node_id"] = pd.NA                       # the cut
    links = links[links["node_id"] != 3 * BASE + 8]                                              # the deletion
    links.loc[links["node_id"] == 4 * BASE + 8, "parent_node_id"] = 2 * BASE + 8                 # the bridge
    ys, xs = np.nonzero(labels[2] == 2 * BASE + 7)                                               # the repaint
    labels[2, ys[0], xs[0]] = 0
    assert not labels[11, 56:59, 56:59].any()
    labels[11, 56:59, 56:59] = 11 * BASE + 50                                                    # the added cell
    links = _with_row(links, 11 * BASE + 50, 11, pd.NA)
    return links, labels


def write_return(bundle, edit=None, *, session=None) -> None:
    """What the launcher writes on *Send back*: the sent links and labels (labels as node ids) after *edit*."""
    sent = json.loads((bundle / "bundle.json").read_text())
    links = pd.read_csv(bundle / "links.csv")[["node_id", "t", "parent_node_id"]].astype("Int64")
    labels = tifffile.imread(bundle / "labels.tif").astype(np.int64)
    labels = np.where(labels > 0, labels + np.arange(labels.shape[0])[:, None, None] * sent["node_id_base"], 0)
    if edit is not None:
        links, labels = edit(links, labels)
    folder = bundle / "returned"
    folder.mkdir(exist_ok=True)
    links.astype("Int64").to_csv(folder / "links.csv", index=False)
    tifffile.imwrite(folder / "labels.tif", labels.astype(np.int32))
    (folder / "done.json").write_text(json.dumps({"session": session or sent["session"]}))


def _session(qtbot, tmp_path, *, before=None, **kwargs):
    """The page open on ``A01``, one session sent and started: ``(ctx, rt, ds, proc)``. *before* is called with
    ``(ctx, ds)`` once the page is open and before the field is sent."""
    ctx, _st, ds = _open(qtbot, tmp_path, **kwargs)
    _synchronous()
    if before is not None:
        before(ctx, ds)
    rt = ctx.widgets.get("_tr_roundtrip")
    rt.check = GOOD
    made = _fake(rt, ctx)
    _press_send(ctx)
    [proc] = made
    proc.started.emit()
    assert rt.state == "open"
    return ctx, rt, ds, proc


def _returned(qtbot, tmp_path, edit=_scripted, **kwargs):
    """A session whose return (made with *edit*) has been found: ``(ctx, rt, ds, notice)``."""
    ctx, rt, ds, proc = _session(qtbot, tmp_path, **kwargs)
    write_return(_bundle(ds, "A01_001"), edit)
    proc.finished.emit(0, QProcess.NormalExit)
    assert rt.state == "returned"
    rt._return.mask_writer = _mask_writer
    return ctx, rt, ds, ctx.widgets.get("_tr_return_notice")


def _ops_without_ids(ds) -> list[dict]:
    return [{k: v for k, v in op.items() if k not in ("id", "written_at", "batch")} for op in _edits(ds)["ops"]]


def _frames(ds, *cells):
    from pipeline import track_tables as tt
    from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR

    sums = tt.frame_checksums(ds.out_dir / "A01_out.zip", schema=SCHEMA, sep=SEPARATOR)
    return {t: sums[(f, t)] for f, t, _n in cells}


def _runs(flat) -> list[int]:
    """``[start, length, ...]`` of the ascending flat indices *flat*, counted here with no help from the app's encoder."""
    out: list[int] = []
    for i in flat:
        if out and i == out[-2] + out[-1]:
            out[-1] += 1
        else:
            out += [int(i), 1]
    return out


def _scripted_track_ops(ds) -> list[dict]:
    """The three track operations the scripted return is, in the order they are written."""
    def op(kind, *cells, **keys):
        names = ("parent", "child") if kind == "link" else ("cell",)
        return {"op": kind, **{n: list(c) for n, c in zip(names, cells)}, **keys,
                "frames": _frames(ds, *cells), "source": "motile-tracker"}

    eight = ("001", tp(3), 8)
    return [op("delete", eight), op("cut", ("001", tp(6), 1)), op("link", ("001", tp(2), 8), ("001", tp(4), 8))]


def _scripted_mask_ops(ds) -> list[dict]:
    """The two mask operations: nucleus 7 at index 2 without its first pixel, and the new cell's 3 x 3 block at index 11."""
    frame = tifffile.imread(_bundle(ds, "A01_001") / "labels.tif")[2]
    width = frame.shape[1]
    seven = _runs(np.flatnonzero(frame == 7)[1:])                       # the repaint took the first pixel (row-major)
    block = [r * width + 56 for r in (56, 57, 58)]                      # rows 56 to 58, columns 56 to 58
    new = [x for start in block for x in (start, 3)]

    def op(timepoint, label, rle):
        cell = ("001", timepoint, label)
        return {"op": "paint", "fov": "001", "timepoint": timepoint, "label": label, "rle": rle,
                "frames": _frames(ds, cell), "source": "motile-tracker"}

    return [op(tp(2), 7, seven), op(tp(11), 50, new)]


def _stripped(ops: list[dict]) -> list[dict]:
    return [{k: v for k, v in op.items() if k not in ("id", "written_at", "batch")} for op in ops]


# --- the notice ----------------------------------------------------------------------------------------------------


def test_the_notice_states_the_worked_summary_with_apply_and_discard_and_nothing_has_been_written(qtbot, tmp_path):
    ctx, rt, ds, proc = _session(qtbot, tmp_path)
    before = _lines(ctx)
    assert before
    write_return(_bundle(ds, "A01_001"), _scripted)
    proc.finished.emit(0, QProcess.NormalExit)
    notice = ctx.widgets.get("_tr_return_notice")
    assert (notice.severity(), notice.lead(), notice.text()) == ("information", LEAD, SCRIPTED_TEXT)
    assert notice.action_button().text() == "Apply" and not notice.action_button().isHidden()
    assert notice.close_button().toolTip() == "Discard"
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()
    assert _lines(ctx) == before                                    # the Traces view is as it was
    assert rt.state == "returned" and (_bundle(ds, "A01_001") / "bundle.json").is_file()


def test_the_notice_is_built_from_a_return_read_off_the_gui_thread(qtbot, tmp_path, monkeypatch):
    import core.worker_bridge as bridge

    from review.features.tracking import roundtrip_compute

    jobs: list = []
    inside = {"job": False}
    called_in_job: list[bool] = []
    ctx, rt, ds, proc = _session(qtbot, tmp_path)
    real = bridge.run_off_thread
    real_compare = roundtrip_compute.compare

    def spy(*args, **kwargs):
        called_in_job.append(inside["job"])
        return real_compare(*args, **kwargs)

    def recorded(fn, **kw):
        jobs.append(fn)

        def wrapped():
            inside["job"] = True
            try:
                return fn()
            finally:
                inside["job"] = False

        return real(wrapped, **kw)

    write_return(_bundle(ds, "A01_001"), _scripted)
    monkeypatch.setattr(bridge, "run_off_thread", recorded)
    monkeypatch.setattr(roundtrip_compute, "compare", spy)
    proc.finished.emit(0, QProcess.NormalExit)
    assert len(jobs) == 2                                          # the read of the return, then the comparison
    assert called_in_job == [True]                                 # and the comparison runs inside the second one
    assert ctx.widgets.get("_tr_return_notice").text() == SCRIPTED_TEXT


def test_discard_removes_the_folder_writes_no_edits_file_and_says_so(qtbot, tmp_path):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    before = _lines(ctx)
    notice.close_button().click()
    assert rt.state == "idle" and notice.isHidden()
    assert not _bundle(ds, "A01_001").exists()
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()
    assert _lines(ctx) == before
    assert rt.status_text() == "The returned corrections for A01 · field 001 were discarded."


def test_apply_writes_exactly_the_five_operations_masks_first_with_one_batch_and_removes_the_folder(qtbot, tmp_path):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    before = _lines(ctx)
    expected_masks = _scripted_mask_ops(ds)                          # reads the bundle, which Apply removes
    notice.action_button().click()
    [(well, mask_ops, edits_existed)] = MASK_CALLS
    assert well == "A01" and edits_existed is False                  # the masks were handed over before any track operation
    assert _stripped(mask_ops) == expected_masks
    assert _stripped(_edits(ds)["ops"]) == _scripted_track_ops(ds)
    ops = [*mask_ops, *_edits(ds)["ops"]]
    assert len({op["batch"] for op in ops}) == 1 and len(ops[0]["batch"]) == 32
    assert len({op["id"] for op in ops}) == 5
    assert {op["source"] for op in ops} == {"motile-tracker"}
    assert not _bundle(ds, "A01_001").exists()
    assert rt.state == "idle" and notice.isHidden()
    assert rt.status_text() == SCRIPTED_APPLIED
    assert _lines(ctx) != before                                    # the page was refreshed by the write path


def test_apply_leaves_the_store_with_the_cut_the_bridge_and_the_deleted_cell_and_no_track_removed(qtbot, tmp_path):
    from review.data import track_join

    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    notice.action_button().click()
    tracks = track_join.load_for(ctx, "A01")
    assert tracks.edit_report.deleted == frozenset([("001", tp(3), 8)])
    links = tracks.links
    cell = lambda t, n: links[(links["timepoint"] == tp(t)) & (links["nucleus_id"] == n)].iloc[0]   # noqa: E731
    assert pd.isna(cell(6, 1)["prev_nucleus_id"])                                  # the cut
    assert (cell(4, 8)["prev_timepoint"], int(cell(4, 8)["prev_nucleus_id"])) == (tp(2), 8)   # the bridge
    assert [int(cell(i, 7)["nucleus_id"]) for i in range(6)] == [7] * 6            # the track whose mask changed is all there


def test_the_edits_file_is_written_only_through_apply_track_ops(qtbot, tmp_path, monkeypatch):
    import sys

    from review.persistence import track_edits

    callers: list[str] = []
    for owner in (controller, track_edits):
        real = owner.append_ops

        def spy(*args, _real=real, **kwargs):
            callers.append(sys._getframe(1).f_code.co_name)
            return _real(*args, **kwargs)

        monkeypatch.setattr(owner, "append_ops", spy)
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    assert callers == []                                            # showing the notice wrote nothing
    notice.action_button().click()
    assert callers == ["apply_track_ops"]


def test_an_operation_that_no_longer_applies_is_counted_and_the_rest_are_applied(qtbot, tmp_path, monkeypatch):
    from pipeline import track_tables as tt

    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    # the frame the cut is made on changes after the return was read: its cut is stale, nothing else is
    real = tt.frame_checksums
    changed = ("001", tp(6))
    monkeypatch.setattr(tt, "frame_checksums",
                        lambda *a, **k: {key: value + ("x" if key == changed else "") for key, value in real(*a, **k).items()})
    notice.action_button().click()
    assert rt.status_text() == "4 corrections applied to A01 · field 001 (1 cell redrawn, 1 added). 1 could not be applied."
    assert [op["op"] for op in _edits(ds)["ops"]] == ["delete", "link"]
    assert not _bundle(ds, "A01_001").exists()


def test_a_track_file_that_cannot_be_written_after_the_masks_were_is_said_and_the_return_is_done(qtbot, tmp_path, monkeypatch):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)

    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(controller, "append_ops", refuse)
    notice.action_button().click()
    assert rt.status_text() == ("2 corrections to the masks written to A01 · field 001, but the track corrections could "
                                "not be applied: [Errno 13] Permission denied.")
    assert len(MASK_CALLS) == 1 and not (ds.out_dir / "tracks" / "A01_edits.json").exists()
    assert rt.state == "idle" and notice.isHidden() and not _bundle(ds, "A01_001").exists()     # written once, never twice


def test_a_mask_file_that_cannot_be_written_is_said_nothing_is_written_and_the_notice_and_folder_stay(qtbot, tmp_path):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)

    def refuse(ctx, well, ops):
        raise PermissionError(13, "Permission denied")

    rt._return.mask_writer = refuse
    notice.action_button().click()
    assert rt.status_text() == "The mask corrections of A01 · field 001 could not be applied: [Errno 13] Permission denied."
    assert rt.state == "returned" and not notice.isHidden()
    assert (_bundle(ds, "A01_001") / "returned" / "done.json").is_file()
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()            # the track operations wait for the masks


def test_the_controllers_mask_writer_is_used_when_none_is_set_on_the_offer(qtbot, tmp_path, monkeypatch):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    rt._return.mask_writer = None
    monkeypatch.setattr(controller, "apply_mask_ops", _mask_writer, raising=False)
    notice.action_button().click()
    assert len(MASK_CALLS) == 1 and rt.status_text() == SCRIPTED_APPLIED


# --- a return found by a press, and the ones that do not read --------------------------------------------------------


def test_pressing_send_with_an_unapplied_return_in_the_folder_shows_the_notice_and_writes_nothing(qtbot, tmp_path):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    rt._set_state("idle", "")                                       # as a restart would leave it
    assert notice.isHidden()
    made = _fake(rt, ctx)
    folder = _bundle(ds, "A01_001")
    listing = sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))
    manifest = (folder / "bundle.json").read_bytes()
    _press_send(ctx)
    assert made == []
    assert sorted(str(p.relative_to(folder)) for p in folder.rglob("*")) == listing
    assert (folder / "bundle.json").read_bytes() == manifest
    assert rt.state == "returned"
    assert (notice.lead(), notice.text()) == (LEAD, SCRIPTED_TEXT) and not notice.isHidden()
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()


def test_a_return_of_another_bundle_is_shown_as_its_sentence_with_no_apply_and_discard_clears_it(qtbot, tmp_path):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    rt._set_state("idle", "")
    (_bundle(ds, "A01_001") / "returned" / "done.json").write_text(json.dumps({"session": "0" * 32}))
    _fake(rt, ctx)
    _press_send(ctx)
    assert (notice.severity(), notice.lead(), notice.text()) == (
        "failure", "The corrections could not be read.",
        "The returned files do not belong to this bundle and were not read.")
    assert notice.action_button().isHidden()
    notice.close_button().click()
    assert not _bundle(ds, "A01_001").exists() and rt.state == "idle"


def test_a_node_with_two_parents_rejects_the_whole_return_with_its_sentence(qtbot, tmp_path):
    def twice(links, labels):
        links = links.copy()
        links = _with_row(links, 5 * BASE + 1, 5, 4 * BASE + 4)
        return links, labels

    ctx, rt, ds, notice = _returned(qtbot, tmp_path, edit=twice)
    assert (notice.lead(), notice.text()) == (
        "The corrections could not be read.",
        f"The returned tracks give A01 · field 001, {tp(5)}, cell 1 two parents, which All-Well cannot hold. "
        "Nothing was imported.")
    assert notice.action_button().isHidden()
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()


def test_a_return_that_changed_nothing_says_so_and_has_no_apply(qtbot, tmp_path):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path, edit=None)
    assert (notice.severity(), notice.lead(), notice.text()) == ("information", LEAD, NOTHING)
    assert notice.action_button().isHidden()
    notice.close_button().click()
    assert not _bundle(ds, "A01_001").exists()
    assert rt.status_text() == "The returned corrections for A01 · field 001 were discarded."


def test_a_return_that_only_added_a_cell_offers_apply_and_paints_it_through_the_mask_writer(qtbot, tmp_path):
    def only_an_added_cell(links, labels):
        labels[11, 56:59, 56:59] = 11 * BASE + 50
        links = links.copy()
        links = _with_row(links, 11 * BASE + 50, 11, pd.NA)
        return links, labels

    ctx, rt, ds, notice = _returned(qtbot, tmp_path, edit=only_an_added_cell)
    assert notice.text() == "A01 · field 001: Masks: 1 cell added."
    assert not notice.action_button().isHidden()
    notice.action_button().click()
    assert rt.status_text() == "1 correction applied to A01 · field 001 (1 cell added)."
    [(_well, mask_ops, _existed)] = MASK_CALLS
    assert [(op["op"], op["timepoint"], op["label"]) for op in mask_ops] == [("paint", tp(11), 50)]
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()


def test_a_return_with_only_an_erased_cell_deletes_it_from_the_mask_and_touches_no_track(qtbot, tmp_path):
    def erase_eight(links, labels):
        labels[labels == 3 * BASE + 8] = 0
        return links, labels

    ctx, rt, ds, notice = _returned(qtbot, tmp_path, edit=erase_eight)
    assert notice.text() == "A01 · field 001: Masks: 1 cell erased."
    notice.action_button().click()
    [(_well, mask_ops, _existed)] = MASK_CALLS
    assert [(op["op"], op["timepoint"], op["label"]) for op in mask_ops] == [("delete", tp(3), 8)]
    assert rt.status_text() == "1 correction applied to A01 · field 001 (1 cell erased)."
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()


# --- a return after later local edits (decision D13) ----------------------------------------------------------------------


def _own_cut(ctx, ds):
    """A correction made in All-Well while the field is out in Motile Tracker."""
    controller.apply_track_ops(ctx, "A01", [{"op": "cut", "cell": ["001", tp(5), 1],
                                             "frames": _frames(ds, ("001", tp(5), 1)), "source": "app"}])


def _own_mask_op(ctx, ds):
    """A mask correction made here while the field is out: the writer of the mask file is another row's, so the file is
    written as it will be, by its persistence module."""
    from review.persistence import mask_edits

    mask_edits.append_ops(ds.out_dir, "A01", [{"op": "delete", "fov": "001", "timepoint": tp(1), "label": 2,
                                               "frames": _frames(ds, ("001", tp(1), 2)), "source": "all-well"}])


@pytest.mark.parametrize("made", ["track", "mask"])
def test_a_return_of_a_field_edited_since_it_was_sent_is_refused_and_can_only_be_discarded(qtbot, tmp_path, made):
    ctx, rt, ds, proc = _session(qtbot, tmp_path)
    (_own_cut if made == "track" else _own_mask_op)(ctx, ds)
    track_file = (ds.out_dir / "tracks" / "A01_edits.json").read_bytes() if made == "track" else None
    write_return(_bundle(ds, "A01_001"), _scripted)
    proc.finished.emit(0, QProcess.NormalExit)
    notice = ctx.widgets.get("_tr_return_notice")
    assert (notice.severity(), notice.lead()) == ("failure", "The corrections are out of date.")
    assert notice.text() == (
        "Edits were made to A01 · field 001 after it was sent to Motile Tracker (1 added), so its corrections cannot be "
        "applied: two edit histories are never merged. Discard them, then send the field again to correct it as it "
        "stands now.")
    assert notice.action_button().isHidden() and notice.close_button().toolTip() == "Discard"
    assert MASK_CALLS == []
    notice.close_button().click()
    assert rt.state == "idle" and not _bundle(ds, "A01_001").exists() and MASK_CALLS == []
    if made == "track":
        assert (ds.out_dir / "tracks" / "A01_edits.json").read_bytes() == track_file       # only the user's own cut


def test_an_edit_made_while_the_notice_is_up_refuses_apply_and_writes_nothing_of_the_return(qtbot, tmp_path):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    assert not notice.action_button().isHidden()
    _own_cut(ctx, ds)
    notice.action_button().click()
    assert MASK_CALLS == []
    assert [op["source"] for op in _edits(ds)["ops"]] == ["app"]                    # the user's cut, and nothing of the return
    assert (notice.severity(), notice.lead()) == ("failure", "The corrections are out of date.")
    assert notice.action_button().isHidden() and not notice.isHidden()
    assert rt.state == "returned" and rt.status_text().startswith("Edits were made to A01 · field 001 after it was sent")
    assert (_bundle(ds, "A01_001") / "returned" / "done.json").is_file()


def test_a_bundle_records_the_ids_of_the_operations_the_field_had_when_it_was_sent(qtbot, tmp_path):
    def both(ctx, ds):
        _own_cut(ctx, ds)
        _own_mask_op(ctx, ds)

    ctx, rt, ds, proc = _session(qtbot, tmp_path, before=both)
    manifest = json.loads((_bundle(ds, "A01_001") / "bundle.json").read_text())
    assert manifest["track_op_ids"] == [op["id"] for op in _edits(ds)["ops"]] and len(manifest["track_op_ids"]) == 1
    assert manifest["mask_op_ids"] == [op["id"] for op in json.loads(
        (ds.out_dir / "tracks" / "A01_mask_corrections.json").read_text())["ops"]] and len(manifest["mask_op_ids"]) == 1


def test_an_operation_withdrawn_since_the_send_refuses_the_return_too(qtbot, tmp_path):
    ctx, rt, ds, proc = _session(qtbot, tmp_path, before=_own_cut)               # the field is sent with one correction
    [made] = [op["id"] for op in _edits(ds)["ops"]]
    controller.withdraw_track_ops(ctx, "A01", [made])                           # which is withdrawn while it is out
    write_return(_bundle(ds, "A01_001"), _scripted)
    proc.finished.emit(0, QProcess.NormalExit)
    notice = ctx.widgets.get("_tr_return_notice")
    assert "Motile Tracker (1 withdrawn), so its corrections cannot be applied" in notice.text()
    assert notice.action_button().isHidden() and MASK_CALLS == []


# --- the next return -------------------------------------------------------------------------------------------------


def _second_return(ds):
    """A second bundle folder, for field ``002``, holding an unchanged return."""
    import shutil

    first = _bundle(ds, "A01_001")
    second = _bundle(ds, "A01_002")
    shutil.copytree(first, second)
    manifest = json.loads((second / "bundle.json").read_text())
    manifest["fov"] = "002"
    (second / "bundle.json").write_text(json.dumps(manifest))
    write_return(second)                                     # nothing changed in it


@pytest.mark.parametrize("button, result", [
    ("action", SCRIPTED_APPLIED),
    ("close", "The returned corrections for A01 · field 001 were discarded."),
])
def test_the_next_waiting_return_is_offered_beside_the_result_of_this_one(qtbot, tmp_path, button, result):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    _second_return(ds)
    getattr(notice, f"{button}_button")().click()
    assert (rt.state, rt.well, rt.fov) == ("returned", "A01", "002")
    assert (notice.lead(), notice.text()) == (LEAD, "A01 · field 002: nothing was changed.")
    assert not notice.isHidden()
    assert rt.status_text() == f"{result} Corrections for A01 · field 002 came back from Motile Tracker."
    notice.close_button().click()
    assert rt.state == "idle" and not _bundle(ds, "A01_002").exists()


# --- an Apply that wrote nothing keeps the return --------------------------------------------------------------------


def _kept(ctx, rt, ds, notice, sentence):
    assert rt.status_text() == sentence
    assert rt.state == "returned" and not notice.isHidden()
    assert (_bundle(ds, "A01_001") / "returned" / "done.json").is_file()
    assert not (ds.out_dir / "tracks" / "A01_edits.json").exists()


def test_an_apply_that_could_not_check_anything_says_why_and_keeps_the_notice_and_the_folder(qtbot, tmp_path, monkeypatch):
    from pipeline import track_tables as tt

    ctx, rt, ds, notice = _returned(qtbot, tmp_path)

    def unreadable(*args, **kwargs):
        raise tt.TrackFormatError("boom")

    monkeypatch.setattr(tt, "frame_checksums", unreadable)
    notice.action_button().click()
    _kept(ctx, rt, ds, notice, "A01_out.zip cannot be read (boom), so corrections to A01 cannot be checked.")


def test_an_apply_whose_every_operation_is_stale_says_so_and_keeps_the_notice_and_the_folder(qtbot, tmp_path, monkeypatch):
    from pipeline import track_tables as tt

    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    real = tt.frame_checksums
    monkeypatch.setattr(tt, "frame_checksums", lambda *a, **k: {key: value + "x" for key, value in real(*a, **k).items()})
    notice.action_button().click()
    _kept(ctx, rt, ds, notice, "None of the 2 corrections to the masks of A01 · field 001 could be applied, so nothing was "
                               "written: the images may have changed since they were sent. Discard the return to dismiss it.")
    notice.close_button().click()                                   # and Discard is the way out
    assert rt.state == "idle" and not _bundle(ds, "A01_001").exists()


# --- a folder that cannot be removed ----------------------------------------------------------------------------------


@pytest.mark.parametrize("button, sentence", [
    ("action", SCRIPTED_APPLIED),
    ("close", "The returned corrections for A01 · field 001 were discarded."),
])
def test_a_folder_that_cannot_be_removed_is_not_offered_again_and_the_sentence_stays(qtbot, tmp_path, monkeypatch, button, sentence):
    import util.safe_delete as safe_delete

    ctx, rt, ds, notice = _returned(qtbot, tmp_path)

    def refuse(*args, **kwargs):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(safe_delete, "safe_rmtree", refuse)
    getattr(notice, f"{button}_button")().click()
    folder = _bundle(ds, "A01_001")
    assert rt.state == "idle" and notice.isHidden()
    assert rt.status_text() == f"{sentence} The working folder {folder} could not be removed."
    assert folder.is_dir()
    assert not (folder / "returned" / "done.json").exists() and (folder / "returned" / "consumed.json").is_file()
    assert rt.offer_waiting_return() is False                         # not offered again
    rt.dataset_changed()                                              # nor after a restart
    assert rt.state == "idle" and notice.isHidden()
    if button == "action":
        assert len(_edits(ds)["ops"]) == 3 and len(MASK_CALLS) == 1       # and never applied twice


# --- the write and what follows it ---------------------------------------------------------------------------------------


def test_a_refresh_that_fails_after_the_write_is_said_as_written_and_the_return_is_done(qtbot, tmp_path, monkeypatch):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)

    def refresh_fails(*args, **kwargs):
        raise ValueError("boom")

    monkeypatch.setattr(controller, "tr_refresh_well", refresh_fails)
    notice.action_button().click()
    assert len(_edits(ds)["ops"]) == 3
    assert rt.status_text() == "5 corrections written to A01 · field 001, but the page could not be refreshed: boom."
    assert rt.state == "idle" and notice.isHidden() and not _bundle(ds, "A01_001").exists()


# --- a read that lands after the offer it was for is over ------------------------------------------------------------------


class Deferred:
    """A ``run_off_thread`` that holds each job until the test lands it, as a real thread would finish later."""

    def __init__(self) -> None:
        self.jobs: list = []

    def __call__(self, fn, *, on_done, on_failed=None, **_kw):
        self.jobs.append((fn, on_done, on_failed))
        return object()

    def land(self, i: int) -> None:
        fn, done, _failed = self.jobs[i]
        done(fn())

    def fail(self, i: int, message: str) -> None:
        self.jobs[i][2](message)


def _waiting(qtbot, tmp_path):
    """The page with a return in the folder, state ``idle`` and the offer's read held: ``(ctx, rt, ds, notice, held)``."""
    import core.worker_bridge as bridge

    ctx, rt, ds, notice = _returned(qtbot, tmp_path)
    rt._set_state("idle", "")
    _fake(rt, ctx)
    held = Deferred()
    _PATCH["mp"].setattr(bridge, "run_off_thread", held)
    _press_send(ctx)
    assert rt.state == "returned" and len(held.jobs) == 1 and notice.isHidden()
    return ctx, rt, ds, notice, held


def test_a_read_that_lands_after_the_session_left_returned_shows_no_notice(qtbot, tmp_path):
    ctx, rt, ds, notice, held = _waiting(qtbot, tmp_path)
    rt._set_state("idle", "")
    held.land(0)
    assert notice.isHidden() and rt.state == "idle" and rt._return.offer_made is None


def test_a_failed_read_that_lands_after_the_session_left_returned_shows_no_notice(qtbot, tmp_path):
    ctx, rt, ds, notice, held = _waiting(qtbot, tmp_path)
    rt._set_state("idle", "")
    held.fail(0, "boom")
    assert notice.isHidden() and rt.state == "idle"


def test_the_read_of_an_earlier_offer_is_dropped_when_a_later_one_was_made(qtbot, tmp_path):
    ctx, rt, ds, notice, held = _waiting(qtbot, tmp_path)
    rt._return.offer()
    assert len(held.jobs) == 2
    held.land(0)
    assert notice.isHidden() and rt._return.offer_made is None
    held.land(1)
    assert not notice.isHidden() and notice.text() == SCRIPTED_TEXT


def test_a_dataset_change_drops_the_read_in_flight_and_the_offer_it_makes_stands(qtbot, tmp_path):
    ctx, rt, ds, notice, held = _waiting(qtbot, tmp_path)
    rt.dataset_changed()                                           # the folder still holds the return: offered again
    assert rt.state == "returned" and len(held.jobs) == 2
    held.land(0)
    assert notice.isHidden()
    held.land(1)
    assert not notice.isHidden() and notice.text() == SCRIPTED_TEXT


def test_an_operation_that_was_not_applied_when_the_field_was_sent_neither_is_recorded_nor_refuses_the_return(qtbot, tmp_path):
    """The bundle holds the masks the applied operations made, so it records only those ids; the return is checked
    against the applied ids of now, so a stale operation that was already on file at the send is on neither side."""
    from review.persistence import mask_edits

    def stale(ctx, ds):
        mask_edits.append_ops(ds.out_dir, "A01", [{"op": "delete", "fov": "001", "timepoint": tp(1), "label": 3,
                                                   "frames": {tp(1): "deadbeef"}, "source": "all-well"}])

    ctx, rt, ds, notice = _returned(qtbot, tmp_path, before=stale)
    manifest = json.loads((_bundle(ds, "A01_001") / "bundle.json").read_text())
    assert manifest["mask_op_ids"] == []
    assert len(json.loads((ds.out_dir / "tracks" / "A01_mask_corrections.json").read_text())["ops"]) == 1
    assert notice.lead() != "The corrections are out of date." and not notice.action_button().isHidden()


def _seven_erased(links, labels):
    """Nucleus 7 at ``01h30m`` removed, as a deleted node is: its pixels, its row, and its child's parent."""
    links = links.copy()
    labels[3][labels[3] == 3 * BASE + 7] = 0
    links.loc[links["parent_node_id"] == 3 * BASE + 7, "parent_node_id"] = pd.NA
    return links[links["node_id"] != 3 * BASE + 7], labels


def test_an_applied_return_says_which_cells_it_left_without_their_parent(qtbot, tmp_path):
    """In the editor's own words (``track_store.removal_notes``): the mask writer is the controller's, not a stand-in."""
    ctx, rt, ds, notice = _returned(qtbot, tmp_path, edit=_seven_erased)
    rt._return.mask_writer = None
    assert not (ds.out_dir / "A01_mask_corrections.json").exists()

    notice.action_button().click()

    assert rt.status_text() == ("1 correction applied to A01 · field 001 (1 cell erased). "
                                "Cell 7 at 02h00m now has no parent and starts a track of its own.")


def test_an_applied_return_that_orphans_no_cell_adds_no_sentence(qtbot, tmp_path):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path)

    notice.action_button().click()

    assert rt.status_text() == SCRIPTED_APPLIED


def test_a_return_whose_track_corrections_fail_still_says_what_its_masks_orphaned(qtbot, tmp_path, monkeypatch):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path, edit=_seven_erased_and_eight_cut)
    rt._return.mask_writer = None

    def refuse(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(controller, "apply_track_ops", refuse)
    notice.action_button().click()

    assert rt.status_text() == ("1 correction to the masks written to A01 · field 001, but the track corrections could "
                                "not be applied: disk full. Cell 7 at 02h00m now has no parent and starts a track of "
                                "its own.")


def _seven_erased_and_eight_cut(links, labels):
    links, labels = _seven_erased(links, labels)
    links.loc[links["node_id"] == 5 * BASE + 8, "parent_node_id"] = pd.NA
    return links, labels


def test_a_return_whose_page_refresh_fails_still_says_what_its_masks_orphaned(qtbot, tmp_path, monkeypatch):
    ctx, rt, ds, notice = _returned(qtbot, tmp_path, edit=_seven_erased_and_eight_cut)
    rt._return.mask_writer = None
    real = controller.apply_track_ops

    def written_then_raises(*args, **kwargs):
        real(*args, **kwargs)
        raise OSError("boom")

    monkeypatch.setattr(controller, "apply_track_ops", written_then_raises)
    notice.action_button().click()

    status = rt.status_text()
    assert status.endswith("but the page could not be refreshed: boom. Cell 7 at 02h00m now has no parent and starts a "
                           "track of its own."), status
