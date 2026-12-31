"""A merged dataset goes on knowing which plate each well came from, through every kind of run and dataset tool.

The two plates here are imaged at different sharpness (focus about 0.43 on 48 wells, 0.36 on 12). Scored together,
the second plate's fields read as out of focus; scored against their own plate, none does. So every test that ends in
:func:`_flagged` tells a kept list from a lost one.
"""

from __future__ import annotations

import json
import logging
import random
import shutil
import zipfile
from pathlib import Path

import pytest

import process_microscopy as pm
from datasets.concatenate import apply as concat_apply, concatenate_compute as cc
from datasets.concatenate.in_place import build_append_plan
from datasets.merge_plates import apply as merge_apply, merge_plates_compute as mpc
from datasets.subset import subset_compute as sc
from pipeline import field_quality_record as fqr
from pipeline.field_quality import FOCUS_COLUMN
from pipeline.io import _safe_atomic_text_write
from pipeline.plate_sources import (
    _warn_malformed, join_over_time, plate_sources, set_plate_sources, source_finder, sources_held,
)
from review.data import field_quality_cache as cache
from review.domain.viewer_state import read_pipeline_info
from services.remote_fetch_sidecar import read_prior_blocks, restore_prior_blocks
from tests.fixtures.dataset_builder import build_dataset
from tests.test_only_wells_run import SCHEMA, _plate, _run_main, stubbed_segmenter  # noqa: F401 - a fixture
from tests._real_state import app_state, viewer_ctx

ONE = [f"{r}{c:02d}" for r in "ABCD" for c in range(1, 13)]
TWO = [f"H{c:02d}" for c in range(1, 13)]


def _records(wells, mean: float, seed: int, tp: str = "0h") -> dict:
    rng = random.Random(seed)
    return {w: {"well": w, "measured": 4, "measured_of": 4, "fields": [
        {"fov": str(f), "timepoint": tp, "focus": rng.gauss(mean, 0.01)} for f in range(4)]} for w in wells}


def _merged_info() -> dict:
    return {"available_timepoints": ["0h"],
            "field_quality": fqr.block_of({**_records(ONE, 0.43, 1), **_records(TWO, 0.36, 2)}),
            "plate_sources": [{w: ["0h"] for w in ONE}, {w: ["0h"] for w in TWO}]}


def _ctx(info: dict):
    from review.core.dataset_state import DatasetState

    dataset = DatasetState()
    dataset.pipeline_info = info
    dataset.summaries = {}
    return viewer_ctx(state=app_state(dataset=dataset))


def _flagged(info: dict) -> int:
    return len(cache.flagged_fields(_ctx(info))[0])


def test_each_plate_is_scored_against_itself_and_a_lost_list_would_show():
    info = _merged_info()
    assert _flagged(info) == 0
    del info["plate_sources"]
    assert _flagged(info) > 20


def test_one_soft_field_is_flagged_on_each_plate():
    info = _merged_info()
    for well in ("A05", "H05"):
        info["field_quality"]["wells"][well]["fields"][2]["focus"] -= 0.1
    assert {k[0] for k in cache.flagged_fields(_ctx(info))[0]} == {"A05", "H05"}
    assert sorted(cache.flagged_detail_by_well(_ctx(info))) == ["A05", "H05"]
    assert "2 of 240 fields flagged" in cache.field_quality_status(_ctx(info))[0]
    from review.features.home.triage.collect import _field_quality_rows
    assert {r.well for r in _field_quality_rows(_ctx(info))} == {"A05", "H05"}


# ── every kind of run ───────────────────────────────────────────────────────
#: name -> the wells the run measures, and whether it is incremental and forces them.
RUNS = {
    "full": (ONE + TWO, False, False),
    "only_wells, forced": (TWO + ONE[:2], False, True),
    "incremental": (TWO[:3], True, False),
    "incremental, forced wells": (TWO + ONE[:2], True, True),
}


def _measured_again(wells) -> dict:
    return {**_records([w for w in wells if w in ONE], 0.43, 3), **_records([w for w in wells if w in TWO], 0.36, 4)}


@pytest.mark.parametrize("run", RUNS)
def test_a_local_run_keeps_the_plates_apart(tmp_path, run):
    wells, incremental, forced = RUNS[run]
    info_path = tmp_path / "pipeline_info.json"
    prior = _merged_info()
    info_path.write_text(json.dumps(prior))
    pm.write_pipeline_info(
        tmp_path, input_dir=tmp_path, filename_schema="well:fov:timepoint", filename_sep="_", nuclear_token="DAPI",
        fluor_tokens=["GFP"], smfish_tokens=[], segmentation_method="stardist", cytoplasm_token="",
        min_nucleus_area_px=1)
    for well, record in _measured_again(wells).items():
        fqr.write_well_field_quality(tmp_path, well, fields=record["fields"], measured_of=4)
    fqr.finalize_field_quality(
        tmp_path, info_path, atomic_writer=_safe_atomic_text_write, log=logging.getLogger("t"),
        prior_block=None if run == "full" else prior["field_quality"], incremental=incremental,
        replaced_wells=wells if forced else ())
    info = read_pipeline_info(tmp_path)[3]
    assert info["field_quality"]["measured"] == 240 and info["plate_sources"] == prior["plate_sources"]
    assert _flagged(info) == 0


@pytest.mark.parametrize("run", RUNS)
def test_a_remote_run_keeps_the_plates_apart(tmp_path, run):
    wells, incremental, forced = RUNS[run]
    info_path = tmp_path / "pipeline_info.json"
    info_path.write_text(json.dumps(_merged_info()))
    prior = read_prior_blocks(info_path)
    block = fqr.read_field_quality_block(info_path)
    # The fetched sidecar is the host's, which was never told of the merge.
    info_path.write_text(json.dumps({"available_timepoints": ["0h"],
                                     "field_quality": fqr.block_of(_measured_again(wells))}))
    restore_prior_blocks(info_path, prior, tmp_path, lambda _l: None)
    fqr.merge_fetched_field_quality(info_path, block, incremental=incremental, replaced_wells=wells if forced else ())
    info = read_pipeline_info(tmp_path)[3]
    assert info["field_quality"]["measured"] == 240 and info["plate_sources"] == _merged_info()["plate_sources"]
    assert _flagged(info) == 0


@pytest.mark.parametrize("extra", [(), ("--only_wells", "C01", "--force"), ("--incremental",)])
def test_the_pipeline_command_leaves_the_list_in_place(tmp_path, monkeypatch, stubbed_segmenter, extra):  # noqa: F811
    plate = _plate(tmp_path)
    _run_main(monkeypatch, plate)
    path = plate / "out" / pm.PIPELINE_INFO_FILENAME
    info = json.loads(path.read_text())
    assert "plate_sources" not in info
    sources = [{"B02": ["0h"]}, {"C01": ["0h"]}]
    path.write_text(json.dumps({**info, "plate_sources": sources}))
    after = _run_main(monkeypatch, plate, *extra)
    assert after["plate_sources"] == sources
    rows = fqr.records_for_scoring(after["field_quality"], after)
    assert {(r["well"], r["source"]) for r in rows} == {("B02", 0), ("C01", 1)} and len(rows) == 6


# ── a merged plate imaged again, through every route ─────────────────────────
ROW_A, ROW_H = [f"A{c:02d}" for c in range(1, 10)], [f"H{c:02d}" for c in range(1, 4)]


def _imaged_again(plate: Path, tp: str) -> None:
    """Rename every image in *plate* to timepoint *tp*."""
    for path in (plate / "in").glob("*.zip"):
        with zipfile.ZipFile(path) as zf:
            members = {name.replace("_0h", f"_{tp}"): zf.read(name) for name in zf.namelist()}
        with zipfile.ZipFile(path, "w") as zf:
            for name, data in members.items():
                zf.writestr(name, data)


@pytest.fixture
def analyse(monkeypatch, stubbed_segmenter):  # noqa: F811
    """Run the pipeline command for real; row H is imaged less sharply than row A."""
    def _quantify(**k):
        meta = pm.parse_filename(Path(k["nuclear_path"]), schema=SCHEMA, sep="_")
        focus = random.Random(str(sorted(meta.items()))).gauss(0.36 if meta["well"][0] == "H" else 0.43, 0.008)
        return [{"well": meta["well"], "fov": meta["fov"], "timepoint": meta["timepoint"], "nucleus_id": 1,
                 "area": 100.0, FOCUS_COLUMN: focus}]

    monkeypatch.setattr(pm, "_quantify_image_group", _quantify)
    return lambda plate, *extra: _run_main(monkeypatch, plate, *extra)


@pytest.fixture
def merged_plate(tmp_path, analyse) -> Path:
    """Rows A and H, two plates analysed apart and merged (9 and 3 wells of 3 fields each)."""
    for name, wells in (("p1", ROW_A), ("p2", ROW_H)):
        (tmp_path / name).mkdir()
        analyse(_plate(tmp_path / name, wells))
    plan = mpc.build_plate_merge_plan(tmp_path / "p1/plate", tmp_path / "p2/plate", tmp_path / "merged")
    merge_apply.execute_plan(plan, lambda _l: None)
    return tmp_path / "merged"


def _plates(info: dict) -> list[list[str]]:
    return [sorted(p) for p in info["plate_sources"]]


def _result(plate: Path) -> tuple:
    """The plates listed, how many fields are held, how many are flagged, and how many once the list is lost."""
    info = read_pipeline_info(plate / "out")[3]
    return _plates(info), info["field_quality"]["measured"], _flagged(info), _flagged({**info, "plate_sources": None})


def test_a_merged_plate_imaged_again_keeps_its_plates_whichever_way_it_is_added(tmp_path, merged_plate, analyse):
    (tmp_path / "next").mkdir()
    raw = _plate(tmp_path / "next", ROW_A + ROW_H)
    in_place, by_hand = (Path(shutil.copytree(merged_plate, tmp_path / n)) for n in ("in_place", "by_hand"))

    concat_apply.execute_plan(build_append_plan(in_place, raw, gap_hours=24.0), lambda _l: None)
    assert json.loads((in_place / "out/pipeline_info.json").read_text())["plate_sources"] == [
        {w: ["0h", "24h"] for w in row} for row in (ROW_A, ROW_H)]
    analyse(in_place, "--incremental")

    again = Path(shutil.copytree(raw, tmp_path / "again"))
    _imaged_again(again, "24h")
    for path in (again / "in").glob("*.zip"):
        with zipfile.ZipFile(path) as new, zipfile.ZipFile(by_hand / "in" / path.name, "a") as zf:
            for name in new.namelist():
                zf.writestr(name, new.read(name))
    analyse(by_hand, "--incremental")

    analyse(raw)
    plan = cc.build_merge_plan(merged_plate, raw, tmp_path / "made", gap_hours=24.0)
    concat_apply.execute_plan(plan, lambda _l: None)

    results = [_result(p) for p in (in_place, by_hand, tmp_path / "made")]
    assert [r[:3] for r in results] == [([ROW_A, ROW_H], 72, 0)] * 3
    assert all(r[3] > 0 for r in results), "the images must be ones a pooled scoring flags"


# ── what a later run adds ───────────────────────────────────────────────────
def test_a_new_timepoint_of_a_well_is_its_plate_s_and_a_new_well_is_no_plate_s():
    find = source_finder([{"A01": ["0h"]}, {"A1": ["48h"], "H01": ["0h"]}])
    assert (find("A1", "0"), find("A01", "48h"), find("A01", "72h"), find("H01", "24h"), find("H12", "0h")) == (
        0, 1, 1, 1, None)


def test_a_well_added_to_a_merged_plate_is_said_not_to_be_compared():
    info = _merged_info()
    info["field_quality"]["wells"]["G12"] = {"well": "G12", "measured": 2, "measured_of": 2, "fields": [
        {"fov": str(f), "timepoint": "0h", "focus": 0.10} for f in range(2)]}
    text, _ = cache.field_quality_status(_ctx(info))
    assert text == ("All 240 compared fields look like the rest of the plate. 2 fields were not compared, in G12: "
                    "that takes 8 fields measured for sharpness or contrast on one plate at one timepoint.")
    info["field_quality"]["wells"]["A05"]["fields"][2]["focus"] = 0.2
    text, _ = cache.field_quality_status(_ctx(info))
    assert "1 of 242 fields flagged" in text and "2 fields were not compared, in G12" in text


def test_a_plate_too_small_to_compare_is_not_said_to_look_like_itself():
    info = {"field_quality": fqr.block_of(_records(["A01"], 0.4, 1))}
    text, _ = cache.field_quality_status(_ctx(info))
    assert text.startswith("No field was flagged. 4 fields were not compared, in A01: that takes 8 fields")
    many = {"field_quality": fqr.block_of(_records(["A01"], 0.4, 1) | {
        w: {**r, "fields": [{**f, "timepoint": w} for f in r["fields"]]} for w, r in _records(ONE[1:6], 0.4, 2).items()})}
    assert "not compared, in A01, A02, A03, A04…: that" in cache.field_quality_status(_ctx(many))[0]
    info["field_quality"]["wells"]["A01"]["fields"][1:] = []
    info["field_quality"]["wells"]["A01"].update(measured=1, measured_of=1)
    assert "1 field was not compared, in A01:" in cache.field_quality_status(_ctx(info))[0]


def test_a_plate_whose_fields_all_read_the_same_was_compared():
    wells = _records(ONE, 0.4, 1)
    for record in wells.values():
        for field in record["fields"]:
            field["focus"] = 0.4
    text, _ = cache.field_quality_status(_ctx({"field_quality": fqr.block_of(wells)}))
    assert text == "All 192 measured fields look like the rest of the plate."


def test_a_field_compared_only_within_its_well_was_not_compared_with_the_plate():
    from pipeline.field_quality import BIOLOGICAL_METRICS
    from review.domain.field_quality_scores import score_fields

    rows = [{"key": n, "well": "A01", "timepoint": "0h", BIOLOGICAL_METRICS[0]: n} for n in range(9)]
    verdicts = score_fields(rows)
    assert all(any(x.z is not None for x in v.verdicts) and not v.compared for v in verdicts)


# ── the dataset tools ───────────────────────────────────────────────────────
def _dataset(root: Path, wells, tps=("0h", "24h"), sources=None) -> Path:
    block = fqr.block_of({w: {"well": w, "fields": [{"fov": "F001", "timepoint": t} for t in tps],
                              "measured": len(tps), "measured_of": len(tps)} for w in wells})
    extra = {"field_quality": block, **({"plate_sources": sources} if sources else {})}
    return build_dataset(root, wells=list(wells), timepoints=list(tps), info_extra=extra)


MERGED = [{"A01": ["0h", "24h"]}, {"B02": ["0h", "24h"]}]


def test_concatenate_puts_an_added_well_on_the_plate_it_is_on(tmp_path):
    one = _dataset(tmp_path / "d1", ["A01", "B02"], sources=MERGED)
    two = _dataset(tmp_path / "d2", ["A01", "B02", "C03", "C04"])
    info = cc.build_merge_plan(one, two, tmp_path / "made", gap_hours=24.0).merged_info
    assert info["plate_sources"] == [{"A01": ["0h", "24h", "48h", "72h"]}, {"B02": ["0h", "24h", "48h", "72h"]},
                                     {"C03": ["48h", "72h"], "C04": ["48h", "72h"]}]


def test_concatenate_gives_an_unmerged_dataset_1_the_plates_of_dataset_2(tmp_path):
    one = _dataset(tmp_path / "d1", ["A01", "B02", "C03"])
    two = _dataset(tmp_path / "d2", ["A01", "B02"], sources=MERGED)
    info = cc.build_merge_plan(one, two, tmp_path / "made", gap_hours=24.0).merged_info
    assert info["plate_sources"] == [{"A01": ["0h", "24h", "48h", "72h"]}, {"B02": ["0h", "24h", "48h", "72h"]},
                                     {"C03": ["0h", "24h"]}]


def _joined(first: list[str], second: list[str], listed=(True, True)) -> list[str]:
    """The joined plates, each written as its wells: ``"ab"`` is wells a and b on one plate."""
    return ["".join(p) for p in join_over_time(*([{w: [tp] for w in plate} for plate in side] for side, tp in
                                                 ((first, "0h"), (second, "24h"))), listed=listed)]


@pytest.mark.parametrize("first, second, expected", [
    (["ab", "h"], ["ab", "h"], ["ab", "h"]),
    (["ab", "h"], ["ac", "h"], ["abc", "h"]),        # b and c: each on the plate of a, by the one list that has it
    (["ab", "h"], ["a", "bh"], ["a", "b", "h"]),     # b with a in one list, with h in the other
    (["abc", "h"], ["a", "bh"], ["a", "b", "c", "h"]),       # c was with a and b, which the second list parts
    (["a", "h"], ["c", "d"], ["a", "h", "c", "d"]),
])
def test_two_lists_share_a_plate_only_where_both_say_so(first, second, expected):
    assert _joined(first, second) == expected


def test_a_dataset_with_no_list_does_not_part_or_pool_the_other_s_plates():
    assert _joined(["ab", "h"], ["ahxy"], (True, False)) == ["ab", "h", "xy"]
    assert _joined(["ahxy"], ["ab", "h"], (False, True)) == ["ab", "h", "xy"]
    assert _joined(["ab", "h"], ["ax"], (True, False)) == ["ab", "h", "x"], "x was beside a, but on no known plate"


def test_two_unmerged_datasets_concatenated_have_no_list(tmp_path):
    one, two = _dataset(tmp_path / "d1", ["A01"]), _dataset(tmp_path / "d2", ["A01"])
    assert "plate_sources" not in cc.build_merge_plan(one, two, tmp_path / "made", gap_hours=24.0).merged_info


@pytest.mark.parametrize("filt, expected", [
    (sc.SubsetFilter(timepoint_labels=frozenset({"24h"})), [{"A01": ["24h"]}, {"B02": ["24h"]}]),
    (sc.SubsetFilter(wells=frozenset({"B02"})), None),        # one plate is left
])
def test_a_subset_holds_the_plates_of_its_own_wells(tmp_path, filt, expected):
    src = _dataset(tmp_path / "src", ["A01", "B02"], sources=MERGED)
    assert sc.build_subset_plan(src, tmp_path / "cut", filt).merged_info.get("plate_sources") == expected


def test_a_merge_lists_the_plates_of_both_inputs_whether_or_not_they_have_records(tmp_path):
    one = _dataset(tmp_path / "d1", ["A01", "B02", "D04"], sources=MERGED)        # D04: added by a later run
    build_dataset(tmp_path / "d2", wells=["A01"], timepoints=["0h"])
    info = mpc.build_plate_merge_plan(one, tmp_path / "d2", tmp_path / "made", well_map={"A01": "C03"}).merged_info
    assert info["plate_sources"] == [*MERGED, {"D04": ["0h", "24h"]}, {"C03": ["0h"]}]


def test_a_well_without_timepoints_is_still_a_plate_s():
    assert sources_held({}, {"A01"}, []) == [{"A01": []}]


@pytest.mark.parametrize("held", [None, "text", [], [{"A01": []}], [{"A01": []}, "x"], [{"A01": []}, {"B02": "0h"}]])
def test_an_unreadable_or_single_list_is_one_plate(held):
    assert plate_sources({"plate_sources": held}) == [] and plate_sources(None) == []
    info = {"plate_sources": held}
    set_plate_sources(info, [{"A01": []}])
    assert info == {}


@pytest.mark.parametrize("held, warned", [
    ({"a": 1}, 1), ([{}, {}], 1), ([{"A01": []}, {"B02": "0h"}], 1), ([{"A01": []}, 7], 1),
    (None, 0), ([], 0), ([{"A01": []}], 0), ([{"A01": []}, {"B02": []}], 0)])
def test_a_malformed_list_is_warned_of_once(tmp_path, caplog, held, warned):
    _warn_malformed.cache_clear()
    (tmp_path / "pipeline_info.json").write_text(json.dumps({"field_quality": {"wells": {}}, "plate_sources": held}))
    info = read_pipeline_info(tmp_path)[3]
    for _ in range(3):
        fqr.records_for_scoring(info["field_quality"], info)
    assert [r.levelname for r in caplog.records if "plate_sources" in r.getMessage()] == ["WARNING"] * warned


# ── the line in Cell Gating ─────────────────────────────────────────────────
def test_the_longest_realistic_line_wraps_on_a_phone(qtbot):
    from PySide6.QtWidgets import QWidget

    from review.features.qc.tab_view import build_qc_gate_controls
    from tests.test_field_quality_reaches_the_review_pane import _panel_ctx

    name = "2026-11-03_HEK293T_doseresponse_nuclear_translocation_replicate_plate_07"
    app = _panel_ctx(fqr.combine_blocks([("one", _merged_info()["field_quality"], {}, ()),
                                         (f"{name}/{name}", None, {"G01": ["0h"]}, ())]))
    parent = QWidget()
    qtbot.addWidget(parent)
    qtbot.addWidget(build_qc_gate_controls(app._ctx, parent))
    label = app._qc_gate_widgets["field_quality_status"]
    assert name in label.text().replace("\u200b", "")
    assert label.minimumSizeHint().width() < 380, "432 px less the page's margins"
