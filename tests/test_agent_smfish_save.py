"""``agent.save_spot_counts`` (``review/features/smfish/_agent_save.py``): what it writes, and that it writes all of it or nothing.

The plate is ``tests/fixtures/smfish_dataset.py``'s, with its files closed to writing as the worker holds them. That the tables are
those the page's own button writes is ``tests/test_agent_smfish_app.py``.
"""

from __future__ import annotations

import csv
import dataclasses
import gzip
import json
import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from agent.protocol import METHODS, Refused, read_params  # noqa: E402
from review.features.smfish import _agent_save, worker  # noqa: E402
from tests.fixtures.smfish_dataset import FIELDS, HOURS, WELLS, build_smfish_dataset, extra_of  # noqa: E402
from tests.test_agent_smfish_image import opened  # noqa: E402


@pytest.fixture
def plate(tmp_path):
    return build_smfish_dataset(tmp_path / "plate", smfish=("cy5",))


@pytest.fixture
def ask(qtbot, monkeypatch):
    from review.core import plot_orchestrator
    from review.persistence._io import writes_suspended

    held, drawn, flushed = [], [], []
    monkeypatch.setattr(plot_orchestrator, "redraw_app", drawn.append)       # the window's, and there is none here

    def _ask(root, **asked):
        if not held:
            ctx = dataclasses.replace(opened(qtbot, root), persistence=SimpleNamespace(flush_all=lambda: flushed.append(files(root))))
            held.append((ctx, writes_suspended(root)))
            held[0][1].__enter__()
        ctx = held[0][0]

        def send(**more):
            return ctx.features.query("agent.save_spot_counts", ctx, read_params(
                METHODS["save_spot_counts"], {"channel": "cy5", "threshold": 5, **asked, **more}))
        return send() if asked.keys() & {"approved", "plan_id"} else send(plan_id=send()["plan_id"], approved=True)
    _ask.redraws, _ask.flushed, _ask.ctx = drawn, flushed, lambda: held[0][0]
    yield _ask
    for _ctx, closed in held:
        closed.__exit__(None, None, None)


def files(root) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and ".aw_parquet" not in p.parts}


def counts(root, well, column="cy5_smfish_count") -> dict:
    path = root / "out" / f"measurements_{well}.csv"
    text = gzip.decompress(path.with_name(path.name + ".gz").read_bytes()).decode() if not path.exists() else path.read_text()
    return {(r["fov"], int(r["timepoint_hours"]), int(r["nucleus_id"])): r[column] for r in csv.DictReader(text.splitlines())}


def expected(well, first, *, extra=extra_of) -> dict:
    out = {(f, h, c): str(n) for f in FIELDS for h in HOURS for c, n in ((1, first), (2, extra(well, f, h)), (3, 0))}
    return {**out, ("1", 24, 9): ""}          # in no label map: never counted, which is not none


def refused(ask, root, **asked) -> str:
    before = files(root)
    with pytest.raises(Refused) as caught:
        ask(root, **asked)
    assert files(root) == before
    return str(caught.value)


def test_every_cell_of_every_well_is_counted_and_the_threshold_saved(ask, plate):
    before = files(plate)
    got = ask(plate)
    after = files(plate)
    assert ask.flushed == [before], "what waits to be saved meets the closed files, before these are opened"
    assert {n for n in after if after[n] != before.get(n)} == {f"out/measurements_{w}.csv" for w in WELLS} | {
        "out/pipeline_info.json", "out/provenance.jsonl"}
    for well in WELLS:
        assert counts(plate, well) == expected(well, 3)
    assert json.loads(after["out/pipeline_info.json"])["smfish_thresholds"] == {"cy5": 5}
    assert (got["wells_written"], got["wells_not_written"], got["wells_without_images"]) == (["A01", "B02"], [], [])
    assert (got["threshold"], got["threshold_before"], got["column"], got["also"]) == (5, None, "cy5_smfish_count", None)
    assert "2 cell(s) were never counted" in got["all_well_says"] and "no request takes them out again" in got["undo"]
    assert len(ask.redraws) == 1, "the app reads its tables again"
    # The threshold before is what brings the counts back.
    tables = {n: b for n, b in after.items() if n.endswith(".csv")}
    again = ask(plate, threshold=20)
    assert counts(plate, "B02") == expected("B02", 2) and again["threshold_before"] == 5 and "threshold 5 counts" in again["undo"]
    ask(plate, threshold=again["threshold_before"])
    assert {n: b for n, b in files(plate).items() if n.endswith(".csv")} == tables


def test_counts_with_no_recorded_threshold_are_said_to_be_gone(ask, plate):
    ask(plate)
    path = plate / "out" / "pipeline_info.json"
    path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text()).items() if k != "smfish_thresholds"}))
    ask.ctx().runtime.smfish.thresholds_saved = {}          # as after opening it again
    assert "cannot be brought back" in ask(plate, threshold=20)["undo"]


def test_without_approval_it_says_what_it_would_write_and_writes_nothing(ask, plate):
    before = files(plate)
    planned = ask(plate, approved=False)
    assert planned.pop("plan_id") and planned == {
        "folder": str(plate / "out"), "channel": "cy5", "threshold": 5, "threshold_before": None, "column": "cy5_smfish_count",
        "also": None, "wells_to_write": ["A01", "B02"], "wells_with_counts": [], "wells_without_images": [],
        "undo": "There were no spot counts of cy5. These columns stay: no request takes them out again."}
    assert files(plate) == before and not ask.flushed and not ask.redraws
    ask(plate)
    (plate / "out" / "A01_out.zip").unlink()
    planned = ask(plate, approved=False, threshold=20)
    assert (planned["threshold"], planned["threshold_before"], planned["wells_with_counts"]) == (20, 5, ["B02"])


def test_an_approval_holds_only_for_what_was_shown(ask, tmp_path):
    root = build_smfish_dataset(tmp_path / "two")
    plan = ask(root, approved=False)["plan_id"]
    assert ask(root, approved=False)["plan_id"] == plan, "asking twice asks the same"
    for changed in ({"threshold": 6}, {"plan_id": None}):
        assert "not what the person approved" in refused(ask, root, **{"plan_id": plan, "approved": True, **changed})
    table = root / "out" / "measurements_B02.csv"
    table.write_bytes(table.read_bytes())           # another program wrote it, and it may hold something else
    assert "not what the person approved" in refused(ask, root, plan_id=plan, approved=True)
    # The same table, with another threshold recorded for the counts in it.
    ask(root)
    plan, runtime = ask(root, approved=False, threshold=20)["plan_id"], ask.ctx().runtime.smfish
    path = root / "out" / "pipeline_info.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "smfish_thresholds": {"cy5": 7}}))
    runtime.thresholds_saved = {"cy5": 7}
    assert "not what the person approved" in refused(ask, root, threshold=20, plan_id=plan, approved=True)


def test_a_dataset_open_in_a_window_is_refused_before_the_person_is_asked(ask, plate, monkeypatch):
    from agent import open_windows

    monkeypatch.setattr(open_windows, "windows_with", lambda *_f: 1)
    assert refused(ask, plate, approved=False) == open_windows.REFUSED
    # One opened between the first look and the writing is met by the last look before it.
    looks = iter([0, 0, 1])
    monkeypatch.setattr(open_windows, "windows_with", lambda *_f: next(looks))
    assert refused(ask, plate) == open_windows.REFUSED and next(looks, "all looked") == "all looked"


def test_a_whole_volume_run_gets_both_columns(ask, tmp_path):
    root = build_smfish_dataset(tmp_path / "v", smfish=("cy5",), volume=True)
    got = ask(root)
    assert got["also"] == "cy5_smfish_spots3d"
    assert counts(root, "B02") == expected("B02", 7) and counts(root, "B02", got["also"]) == expected("B02", 2)


def test_a_compressed_table_stays_compressed(ask, plate, monkeypatch):
    for well in WELLS:
        path = plate / "out" / f"measurements_{well}.csv"
        path.with_name(path.name + ".gz").write_bytes(gzip.compress(path.read_bytes()))
        path.unlink()
    monkeypatch.setattr(_agent_save, "MAX_TABLE_BYTES", 2 * sum(p.stat().st_size for p in plate.glob("out/*.gz")))
    assert "takes longer than one request can wait" in refused(ask, plate), "it is written uncompressed first"
    monkeypatch.undo()
    monkeypatch.setattr("review.core.plot_orchestrator.redraw_app", lambda _ctx: None)
    ask(plate)
    assert counts(plate, "B02") == expected("B02", 3) and not list(plate.glob("out/*.csv"))


def test_counting_that_takes_too_long_writes_nothing_then_or_later(ask, plate, monkeypatch):
    go, real = threading.Event(), worker._process_well
    monkeypatch.setattr(_agent_save, "COUNT_S", 0.3)
    monkeypatch.setattr(worker, "_process_well", lambda **kw: (kw["well"] == "A01" or go.wait(20)) and real(**kw))
    said = refused(ask, plate)
    assert "Counting 2 wells takes longer" in said and "1 were done" in said and "Nothing was written" in said
    before = files(plate)
    running = [t for t in threading.enumerate() if "_run_guarded" in t.name]
    go.set()
    for thread in running:
        thread.join(20)
    time.sleep(0.1)
    assert running and files(plate) == before


def test_the_time_passing_while_it_writes_stops_nothing(ask, plate, monkeypatch):
    real = worker.atomic_write_text
    monkeypatch.setattr(_agent_save, "COUNT_S", 1.5)
    monkeypatch.setattr(worker, "atomic_write_text", lambda *a: (time.sleep(1.6), real(*a)))
    assert ask(plate)["wells_written"] == ["A01", "B02"]
    assert counts(plate, "B02") == expected("B02", 3)


def test_a_table_that_cannot_be_written_is_named(ask, plate, monkeypatch):
    real = worker.atomic_write_text

    def locked(path, text):
        if "B02" in path.name:
            raise PermissionError("held")
        real(path, text)
    monkeypatch.setattr(worker, "atomic_write_text", locked)
    got = ask(plate)
    assert (got["wells_written"], got["wells_not_written"]) == (["A01"], ["B02"]) and "wrote 1 of 2" in got["all_well_says"]
    monkeypatch.setattr(worker, "atomic_write_text", lambda *_a: locked(plate / "B02", ""))
    assert "No table was written" in refused(ask, plate, threshold=20)


def test_what_cannot_be_right_or_in_time_is_refused_and_changes_nothing(ask, plate, monkeypatch):
    from agent import open_windows

    assert "smFISH channel" in refused(ask, plate, channel="cy3")
    with monkeypatch.context() as m:
        m.setattr(open_windows, "windows_with", lambda *_f: 1)
        assert refused(ask, plate) == open_windows.REFUSED
    with monkeypatch.context() as m:
        m.setattr(_agent_save.mask_source, "edited_wells", lambda _ctx, wells: wells[1:])
        assert "Cells of B02 were corrected by hand" in refused(ask, plate)
    with monkeypatch.context() as m:
        m.setattr(_agent_save, "MAX_TABLE_BYTES", 100)
        assert "takes longer than one request can wait" in refused(ask, plate)


def test_the_second_smfish_channel_gets_the_counts_of_its_own_images(ask, tmp_path):
    root = build_smfish_dataset(tmp_path / "two")
    ask(root, channel="cy3")
    for well in WELLS:
        assert counts(root, well, "cy3_smfish_count") == expected(well, 3, extra=lambda *f: extra_of(*f, "cy3"))


def test_the_clock_that_gave_up_stays_given_up_when_the_writing_begins():
    clock = _agent_save._Clock(0)
    clock.progress(0, 2)
    assert clock.is_set()
    clock.progress(0, 2)            # the worker had passed its last look before the time was over
    assert clock.is_set() and not clock._writing


def test_a_dataset_without_images_is_refused(ask, plate):
    for well in WELLS:
        (plate / "out" / f"{well}_out.zip").unlink()
    assert "there is nothing to count" in refused(ask, plate)


def test_a_well_without_images_is_named(ask, plate):
    (plate / "out" / "A01_out.zip").unlink()
    got = ask(plate)
    assert (got["wells_written"], got["wells_without_images"]) == (["B02"], ["A01"])
