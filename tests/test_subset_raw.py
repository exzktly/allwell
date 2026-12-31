"""Subset of a dataset that holds only ``in/``: a converted plate nobody has analysed yet.

The fixture is converter-shaped — ``in/<WELL>.zip`` holding ``<exp>_<channel>_<well>_<field>_<timepoint>.tif``
and, unless a test says otherwise, the ``in/acquisition.json`` a packed-file converter writes beside them. Every
assertion is made on what is on disk afterwards, because the archives and their sidecars are all a raw dataset is.
"""

from __future__ import annotations

import json
import zipfile

import pytest

from datasets.core.convert_marker import GAP_RECORD, DONE_MARKER, read_gap_notes, read_gap_record, read_gap_unreadable, write_gap_record
from datasets.subset import apply_raw
from datasets.subset.apply import execute_plan
from datasets.subset.apply_raw import STAGING_SUFFIX
from datasets.subset.raw_compute import FROM_INFERRED, FROM_RECORD, FROM_TYPED
from datasets.subset.subset_compute import (
    IN_PLACE_MARKER,
    SubsetError,
    SubsetFilter,
    build_subset_plan,
)
from pipeline.converter_record import TileSource, build_record
from util.acquisition_record import read_record, validate_against_archives, write_record
from util.nanowell_anchors import Anchor, anchors_path, read_anchors, write_anchors
from datasets.core.cancellation import is_cancelled

WELLS = ("A01", "A02", "B01")
TPS = ("0h", "24h", "48h")
FIELDS = ("f0", "f1")
CHANNELS = ("DAPI", "GFP")


def _name(well, tp, field, channel, exp="E"):
    return f"{exp}_{channel}_{well}_{field}_{tp}.tif"


def _raw(root, *, wells=WELLS, timepoints=TPS, fields=FIELDS, channels=CHANNELS, record=True, namer=_name):
    (root / "in").mkdir(parents=True)
    for well in wells:
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w") as archive:
            for tp in timepoints:
                for field in fields:
                    for channel in channels:
                        archive.writestr(namer(well, tp, field, channel), f"{well}{field}{channel}{tp}".encode())
    if record:
        tiles = {(w, f, t): TileSource((1.0, 2.0), (0.5, 0.5), (8, 8))
                 for w in wells for f in fields for t in timepoints}
        write_record(root, build_record("plate.ome.tif", tiles))
    return root


def _members(root, well):
    with zipfile.ZipFile(root / "in" / f"{well}.zip") as archive:
        return sorted(archive.namelist())


def _expected(well, *, timepoints=TPS, fields=FIELDS, channels=CHANNELS):
    return sorted(_name(well, t, f, c) for t in timepoints for f in fields for c in channels)


def _run(src, dest, filt, **kwargs):
    plan = build_subset_plan(src, dest, filt, **kwargs)
    return plan, execute_plan(plan)


# ── the source is accepted, and its schema comes from the right place ────────
def test_an_in_only_dataset_is_subset_by_timepoint_from_its_acquisition_record(tmp_path):
    src = _raw(tmp_path / "src")
    plan, summary = _run(src, tmp_path / "dest", SubsetFilter(timepoint_labels=frozenset({"24h"})))
    assert plan.raw and plan.raw_source.origin == FROM_RECORD
    for well in WELLS:
        assert _members(tmp_path / "dest", well) == _expected(well, timepoints=("24h",))
    assert not (tmp_path / "dest" / "out").exists()          # still an unanalysed plate
    assert "3 well(s)" in summary
    # Each kept image carries its own bytes, not a neighbour's.
    with zipfile.ZipFile(tmp_path / "dest" / "in" / "A02.zip") as archive:
        assert archive.read(_name("A02", "24h", "f1", "GFP")) == b"A02f1GFP24h"
    # The record describes exactly the images kept, so every reader of it still trusts it.
    record = read_record(tmp_path / "dest")
    assert sorted(record["timepoints"]) == ["24h"]
    assert validate_against_archives(tmp_path / "dest", record).ok


def test_a_typed_schema_splits_names_the_converters_do_not_write(tmp_path):
    def namer(well, tp, field, channel):
        return f"{well}-{tp}-{channel}-{field}.tif"
    src = _raw(tmp_path / "src", record=False, namer=namer)
    plan, _ = _run(src, tmp_path / "dest", SubsetFilter(fovs=frozenset({"f1"})),
                   schema="well:timepoint:channel:fov", separator="-")
    assert plan.raw_source.origin == FROM_TYPED
    assert _members(tmp_path / "dest", "A01") == sorted(
        namer("A01", t, "f1", c) for t in TPS for c in CHANNELS)


def test_a_typed_schema_that_contradicts_the_record_is_refused(tmp_path):
    src = _raw(tmp_path / "src")
    # Fields swapped: the record's field tokens would land in the timepoint slot.
    with pytest.raises(SubsetError, match="doesn't agree with this dataset's acquisition record"):
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(timepoint_labels=frozenset({"24h"})),
                          schema="experiment:channel:well:timepoint:fov")


def test_a_typed_schema_some_names_do_not_fit_is_refused_naming_one(tmp_path):
    src = _raw(tmp_path / "src", record=False)
    with pytest.raises(SubsetError, match="don't fit the filename schema") as err:
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(fovs=frozenset({"f0"})),
                          schema="well:fov:timepoint")
    assert "E_DAPI_" in str(err.value)


def test_without_a_record_a_confident_reading_of_the_names_is_used(tmp_path):
    src = _raw(tmp_path / "src", record=False)
    plan, _ = _run(src, tmp_path / "dest", SubsetFilter(channels=frozenset({"GFP"})))
    assert plan.raw_source.origin == FROM_INFERRED
    assert _members(tmp_path / "dest", "B01") == _expected("B01", channels=("GFP",))


def test_with_no_schema_a_wells_only_subset_still_works_and_any_other_axis_is_refused(tmp_path):
    def namer(well, tp, field, channel):       # nothing the inference can be confident about
        return f"img{field[1:]}{tp[:-1]}{channel[0]}.tif"
    src = _raw(tmp_path / "src", record=False, namer=namer)
    with pytest.raises(SubsetError, match="Type the filename schema"):
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(timepoint_labels=frozenset({"24h"})))
    plan, _ = _run(src, tmp_path / "dest", SubsetFilter(wells=frozenset({"A02"})))
    assert plan.raw_source.origin == ""
    assert sorted(p.name for p in (tmp_path / "dest" / "in").glob("*.zip")) == ["A02.zip"]
    assert len(_members(tmp_path / "dest", "A02")) == len(TPS) * len(FIELDS) * len(CHANNELS)


def test_archives_that_no_longer_match_the_record_are_refused(tmp_path):
    src = _raw(tmp_path / "src")
    with zipfile.ZipFile(src / "in" / "A01.zip", "a") as archive:
        archive.writestr(_name("A01", "72h", "f0", "GFP"), b"x")
    with pytest.raises(SubsetError, match="don't match its acquisition record"):
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(timepoint_labels=frozenset({"24h"})))


def test_a_filter_that_keeps_no_value_the_archives_hold_is_refused_before_writing(tmp_path):
    src = _raw(tmp_path / "src")
    with pytest.raises(SubsetError, match="No channel"):
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(channels=frozenset({"RFP"})))
    assert not (tmp_path / "dest").exists()


# ── what an analysed dataset still refuses ───────────────────────────────────
def test_an_analysed_dataset_refuses_a_channel_filter_and_an_in_place_edit(tmp_path):
    src = _raw(tmp_path / "src")
    (src / "out").mkdir()
    (src / "out" / "pipeline_info.json").write_text(json.dumps({"schema_fields": []}))
    with pytest.raises(SubsetError, match="Choosing channels is only"):
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(channels=frozenset({"GFP"})))
    with pytest.raises(SubsetError, match="Editing in place is only"):
        build_subset_plan(src, "", SubsetFilter(wells=frozenset({"A01"})), in_place=True)


# ── sidecars ─────────────────────────────────────────────────────────────────
def test_anchors_and_the_short_well_record_follow_the_wells_and_timepoints_kept(tmp_path):
    src = _raw(tmp_path / "src")
    write_anchors(anchors_path(src / "in"), {
        ("A01", "0h"): Anchor("A01", "0h", 1.0, 2.0),
        ("A01", "24h"): Anchor("A01", "24h", 3.0, 4.0),
        ("B01", "24h"): Anchor("B01", "24h", 5.0, 6.0),
    })
    write_gap_record(src, {"A01": 2, "B01": 1})
    _run(src, tmp_path / "dest", SubsetFilter(wells=frozenset({"A01", "A02"}),
                                              timepoint_labels=frozenset({"24h", "48h"})))
    assert set(read_anchors(anchors_path(tmp_path / "dest" / "in"))) == {("A01", "24h")}
    assert read_gap_record(tmp_path / "dest") == {"A01": 2}


# ── the short-stack notes of INCOMPLETE_WELLS.txt ────────────────────────────
# What a CZI conversion with a short Z stack writes: counts of missing images, then per-member notes (as
# ``ExplodeResult.gap_notes`` words them). Written here with ``write_gap_record``, the call ``apply.convert`` makes.
_A01_NOTES = ["GFP, field 0, 0h: planes 1, 2, 4 of 4", "DAPI, field 1, 24h: skipped - the planes differ in shape"]
_A02_NOTES = ["GFP, field 1, 48h: plane 3 of 4"]
_B01_NOTES = ["GFP, field 0, 0h: planes 1, 2 of 4"]


def _short_stack_source(root, *, counts=True):
    src = _raw(root)
    write_gap_record(src, {"A01": 2, "B01": 1} if counts else {},
                     notes={"A01": _A01_NOTES, "A02": _A02_NOTES, "B01": _B01_NOTES})
    return src


@pytest.mark.parametrize("in_place", [False, True], ids=["copy", "in_place"])
def test_subset_keeps_the_notes_of_the_wells_kept_and_drops_those_of_the_wells_removed(tmp_path, in_place):
    src = _short_stack_source(tmp_path / "src")
    _run(src, "" if in_place else tmp_path / "dest", SubsetFilter(wells=frozenset({"A01", "A02"})),
         in_place=in_place)
    out = src if in_place else tmp_path / "dest"
    assert read_gap_record(out) == {"A01": 2}
    assert read_gap_notes(out) == {"A01": _A01_NOTES, "A02": _A02_NOTES}   # B01's note went with B01
    assert "B01" not in (out / GAP_RECORD).read_text(encoding="utf-8")
    if not in_place:        # the source's own record is not touched by a copy
        assert read_gap_notes(src) == {"A01": _A01_NOTES, "A02": _A02_NOTES, "B01": _B01_NOTES}


@pytest.mark.parametrize("in_place", [False, True], ids=["copy", "in_place"])
def test_a_record_of_notes_alone_is_cut_to_the_wells_kept_too(tmp_path, in_place):
    src = _short_stack_source(tmp_path / "src", counts=False)
    assert read_gap_record(src) == {}
    _run(src, "" if in_place else tmp_path / "dest", SubsetFilter(wells=frozenset({"A01"})), in_place=in_place)
    out = src if in_place else tmp_path / "dest"
    assert read_gap_notes(out) == {"A01": _A01_NOTES}
    assert read_gap_record(out) == {}


@pytest.mark.parametrize("in_place", [False, True], ids=["copy", "in_place"])
def test_no_record_is_left_when_no_well_with_a_note_is_kept(tmp_path, in_place):
    src = _raw(tmp_path / "src")
    write_gap_record(src, {}, notes={"B01": _B01_NOTES})
    _run(src, "" if in_place else tmp_path / "dest", SubsetFilter(wells=frozenset({"A01", "A02"})),
         in_place=in_place)
    out = src if in_place else tmp_path / "dest"
    assert not (out / GAP_RECORD).exists()


# ── in place ─────────────────────────────────────────────────────────────────
def test_in_place_removes_a_timepoint_and_a_channel_from_the_sources_own_archives(tmp_path):
    src = _raw(tmp_path / "src")
    (src / DONE_MARKER).write_text("{}")
    untouched = (src / "in" / "A01.zip").stat().st_size
    plan, summary = _run(src, "", SubsetFilter(timepoint_labels=frozenset({"0h", "24h"}),
                                               channels=frozenset({"DAPI"})), in_place=True)
    assert plan.dest.root == plan.src.root
    for well in WELLS:
        assert _members(src, well) == _expected(well, timepoints=("0h", "24h"), channels=("DAPI",))
    assert (src / "in" / "A01.zip").stat().st_size < untouched
    assert "removed 24 image(s)" in summary          # 3 wells x (2 fields x (6 - 2) images)
    record = read_record(src)
    assert sorted(record["timepoints"]) == ["0h", "24h"]
    assert validate_against_archives(src, record).ok
    assert not (src / IN_PLACE_MARKER).exists()
    assert not list((src / "in").glob(f".*{STAGING_SUFFIX}"))
    # The folder no longer holds what the conversion that built it wrote, so it may not be topped up.
    assert not (src / DONE_MARKER).exists()


def test_in_place_deletes_the_wells_left_out_and_keeps_the_rest_byte_for_byte(tmp_path):
    src = _raw(tmp_path / "src")
    (src / DONE_MARKER).write_text("{}")
    write_anchors(anchors_path(src / "in"), {("B01", "0h"): Anchor("B01", "0h", 1.0, 2.0)})
    before = (src / "in" / "A01.zip").read_bytes()
    _run(src, "", SubsetFilter(wells=frozenset({"A01", "A02"})), in_place=True)
    assert sorted(p.name for p in (src / "in").glob("*.zip")) == ["A01.zip", "A02.zip"]
    assert (src / "in" / "A01.zip").read_bytes() == before          # nothing to cut: not rewritten
    assert {t["well"] for t in read_record(src)["tiles"]} == {"A01", "A02"}
    assert not anchors_path(src / "in").exists()                     # the one anchor was B01's
    assert (src / DONE_MARKER).exists()                              # wells only: still that conversion's


def test_in_place_with_nothing_to_remove_is_refused(tmp_path):
    src = _raw(tmp_path / "src")
    with pytest.raises(SubsetError, match="Nothing to remove"):
        build_subset_plan(src, "", SubsetFilter(), in_place=True)


def test_an_interrupted_in_place_edit_finishes_when_run_again_and_blocks_a_copy_meanwhile(tmp_path):
    src = _raw(tmp_path / "src")
    filt = SubsetFilter(timepoint_labels=frozenset({"48h"}))
    plan = build_subset_plan(src, "", filt, in_place=True)
    calls = []

    def cancel_after_one():
        calls.append(1)
        return len(calls) > 1

    with pytest.raises(SubsetError, match="Cancelled") as stop:
        execute_plan(plan, is_cancelled=cancel_after_one, workers=1)
    assert is_cancelled(stop.value)
    assert (src / IN_PLACE_MARKER).exists()
    cut = [w for w in WELLS if _members(src, w) == _expected(w, timepoints=("48h",))]
    assert len(cut) == 1                                 # one archive cut, the others as they were

    with pytest.raises(SubsetError, match="interrupted in-place edit"):
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(wells=frozenset({"A01"})))
    with pytest.raises(SubsetError, match="Run that same edit again"):
        build_subset_plan(src, "", SubsetFilter(timepoint_labels=frozenset({"0h"})), in_place=True)

    # The archives no longer match the record; the stored schema carries the resume past that.
    plan = build_subset_plan(src, "", filt, in_place=True)
    assert plan.in_place_resume
    execute_plan(plan)
    for well in WELLS:
        assert _members(src, well) == _expected(well, timepoints=("48h",))
    assert validate_against_archives(src, read_record(src)).ok
    assert not (src / IN_PLACE_MARKER).exists()


def test_a_timepoint_token_that_does_not_read_as_hours_is_still_chosen_by_its_name(tmp_path):
    src = _raw(tmp_path / "src", record=False, timepoints=("pre", "post"))
    _run(src, tmp_path / "dest", SubsetFilter(timepoint_labels=frozenset({"post"})),
         schema="experiment:channel:well:fov:timepoint", separator="_")
    assert _members(tmp_path / "dest", "A01") == _expected("A01", timepoints=("post",))


def test_a_copy_with_no_destination_is_refused_rather_than_written_to_the_working_directory(tmp_path):
    src = _raw(tmp_path / "src")
    with pytest.raises(SubsetError, match="Choose a destination folder"):
        build_subset_plan(src, "", SubsetFilter(wells=frozenset({"A01"})))


def test_a_filter_read_back_from_an_in_place_marker_is_the_one_written_or_none():
    """The filter an interrupted edit is finished with decides what is deleted, so reading it back is exact: what
    ``as_json`` wrote comes back equal, and anything else is ``None`` rather than "keep everything" on an axis."""
    filt = SubsetFilter(wells=frozenset({"A01", "B01"}), timepoint_labels=frozenset({"pre", "48h"}),
                        channels=frozenset({"GFP"}))
    assert SubsetFilter.from_json(filt.as_json()) == filt
    assert SubsetFilter.from_json(filt.as_json()).channel_tokens == frozenset({"gfp"})
    full = filt.as_json()
    for broken in ({}, None, [], {k: v for k, v in full.items() if k != "fovs"}, {**full, "extra": None},
                   {**full, "wells": "A01"}, {**full, "timepoints": [24]}):
        assert SubsetFilter.from_json(broken) is None, broken


# ── the unreadable column of INCOMPLETE_WELLS.txt, which decides its first line ──────────────────────────────
def _header(root) -> str:
    return (root / GAP_RECORD).read_text(encoding="utf-8").splitlines()[0]


@pytest.mark.parametrize("in_place", [False, True], ids=["copy", "in_place"])
def test_subset_keeps_the_unreadable_counts_of_the_wells_kept_and_the_header_true(tmp_path, in_place):
    src = _raw(tmp_path / "src")
    # A01 and B01 were short only because their images could not be read; A02 simply had no plane.
    write_gap_record(src, {"A01": 2, "A02": 1, "B01": 3}, unreadable={"A01": 2, "B01": 3})
    out = src if in_place else tmp_path / "dest"
    _run(src, "" if in_place else out, SubsetFilter(wells=frozenset({"A01", "B01"})), in_place=in_place)
    assert read_gap_record(out) == {"A01": 2, "B01": 3}
    assert read_gap_unreadable(out) == {"A01": 2, "B01": 3}
    assert _header(out) == "Some images could not be read from the source and were skipped."
    if not in_place:
        assert read_gap_unreadable(src) == {"A01": 2, "B01": 3}


@pytest.mark.parametrize("in_place", [False, True], ids=["copy", "in_place"])
def test_subset_to_the_wells_that_were_only_missing_says_missing(tmp_path, in_place):
    src = _raw(tmp_path / "src")
    write_gap_record(src, {"A01": 2, "A02": 1}, unreadable={"A01": 2})
    out = src if in_place else tmp_path / "dest"
    _run(src, "" if in_place else out, SubsetFilter(wells=frozenset({"A02", "B01"})), in_place=in_place)
    assert read_gap_record(out) == {"A02": 1}
    assert read_gap_unreadable(out) == {}          # A01's count went with A01
    assert _header(out) == "Some images were missing from the source and were skipped."


# ── one name twice in one archive ───────────────────────────────────────────

def _corrected(src, well="A01", tp="0h"):
    """The archive a corrected image was added to under the same name: every reader gives the later one."""
    name = _name(well, tp, "f0", "GFP")
    with pytest.warns(UserWarning, match="Duplicate name"), zipfile.ZipFile(src / "in" / f"{well}.zip", "a") as archive:
        archive.writestr(name, b"corrected")
    return name


@pytest.mark.parametrize("filt", [{"timepoint_labels": frozenset({"0h"})}, {"channels": frozenset({"GFP"})}])
def test_in_place_never_deletes_the_later_of_two_files_with_one_name(tmp_path, filt):
    """The rewrite kept the first of them, so the edit deleted an image that was to stay, and the one a reader sees."""
    src = _raw(tmp_path / "src")
    name = _corrected(src)
    before = {p.name: p.read_bytes() for p in (src / "in").iterdir()}
    with pytest.raises(SubsetError, match=f"A01.zip holds two different files called '{name}'.*Nothing was changed"):
        build_subset_plan(src, src, SubsetFilter(**filt), in_place=True)
    assert {p.name: p.read_bytes() for p in (src / "in").iterdir()} == before


@pytest.mark.parametrize("filt", [{}, {"timepoint_labels": frozenset({"0h"})}])
def test_a_copy_never_takes_the_earlier_of_two_files_with_one_name(tmp_path, filt):
    """It took the first of them without a word, and every reader of the source sees the other one."""
    src = _raw(tmp_path / "src")
    name = _corrected(src)
    with pytest.raises(SubsetError, match=f"Well A01's archive A01.zip holds two different files called '{name}'. The new dataset "
                                          "would hold only one of them. Take one of the two out .* Nothing was changed"):
        build_subset_plan(src, tmp_path / "new", SubsetFilter(**filt))
    # A well that is not copied is not looked at, and neither is an image that is left out.
    _run(src, tmp_path / "wells", SubsetFilter(wells=frozenset({"A02"})))
    _run(src, tmp_path / "times", SubsetFilter(timepoint_labels=frozenset({"24h"})))
    assert _members(tmp_path / "times", "A01") == _expected("A01", timepoints=("24h",))


def test_a_copy_takes_an_image_that_is_there_twice_once(tmp_path):
    src = _raw(tmp_path / "src")
    with pytest.warns(UserWarning), zipfile.ZipFile(src / "in" / "A01.zip", "a") as archive:
        archive.writestr(_name("A01", "0h", "f0", "GFP"), b"A01f0GFP0h")
    _run(src, tmp_path / "new", SubsetFilter())
    assert _members(tmp_path / "new", "A01") == _expected("A01")


@pytest.mark.parametrize("archive", ["in/A01.zip", "out/A01_out.zip"])
def test_a_copy_of_an_analysed_dataset_refuses_two_files_of_one_name_too(tmp_path, archive):
    from tests.fixtures.dataset_builder import build_dataset
    src = tmp_path / "src"
    build_dataset(src, wells=["A01", "B02"], timepoints=["0h", "24h"])
    with pytest.warns(UserWarning), zipfile.ZipFile(src / archive, "a") as held:
        name = held.namelist()[0]
        held.writestr(name, b"corrected")
    with pytest.raises(SubsetError, match=f"{archive.split('/')[1]} holds two different files called '{name}'"):
        build_subset_plan(src, tmp_path / "new", SubsetFilter())
    assert build_subset_plan(src, tmp_path / "new", SubsetFilter(wells=frozenset({"B02"}))).wells_kept == ("B02",)


# ── what takes an archive's place is read back first ──

def _damaged(monkeypatch, damage, well="A01"):
    """*damage* is done to the file that is to take *well*'s place, once it has been written whole."""
    real = apply_raw.copy_container_members

    def damaging(dest, *args, **kwargs):
        done = real(dest, *args, **kwargs)
        if dest.name.startswith(f".{well}.zip"):
            damage(dest)
        return done
    monkeypatch.setattr(apply_raw, "copy_container_members", damaging)


def _flip(staged):
    data = bytearray(staged.read_bytes())
    data[data.index(b"A01f0GFP0h")] ^= 1        # inside an image: the archive opens and lists all it should
    staged.write_bytes(data)


def _cut_short(staged):
    staged.write_bytes(staged.read_bytes()[:-30])


def _another_image(staged):
    """Whole in itself, with an image that is not the original's."""
    with zipfile.ZipFile(staged) as archive:
        held = {name: archive.read(name) for name in archive.namelist()}
    with zipfile.ZipFile(staged, "w") as archive:
        for name, data in held.items():
            archive.writestr(name, b"other" if name == _name("A01", "0h", "f0", "GFP") else data)


def _one_less(staged):
    with zipfile.ZipFile(staged) as archive:
        held = {name: archive.read(name) for name in archive.namelist()}
    held.pop(_name("A01", "0h", "f0", "GFP"))
    with zipfile.ZipFile(staged, "w") as archive:
        for name, data in held.items():
            archive.writestr(name, data)


@pytest.mark.parametrize("damage", [_flip, _cut_short, _another_image, _one_less])
def test_a_cut_archive_that_does_not_read_back_never_takes_the_originals_place(tmp_path, monkeypatch, damage):
    src = _raw(tmp_path / "src")
    original = (src / "in" / "A01.zip").read_bytes()
    filt = SubsetFilter(timepoint_labels=frozenset({"0h"}), wells=frozenset({"A01", "A02"}))
    with monkeypatch.context() as m:
        _damaged(m, damage)
        with pytest.raises(SubsetError, match="Well A01's archive A01.zip was not replaced and is as it was: .* did not read back "
                                              r"whole \(.+\)\. .* Run the same edit again to finish it"):
            _run(src, src, filt, in_place=True)
    assert (src / "in" / "A01.zip").read_bytes() == original and (src / IN_PLACE_MARKER).exists()
    assert not list((src / "in").glob(f"*{STAGING_SUFFIX}*"))
    _run(src, src, filt, in_place=True)
    assert _members(src, "A01") == _expected("A01", timepoints=("0h",)) and not (src / "in" / "B01.zip").exists()
    with zipfile.ZipFile(src / "in" / "A01.zip") as archive:
        assert archive.read(_name("A01", "0h", "f0", "GFP")) == b"A01f0GFP0h"
    assert not (src / IN_PLACE_MARKER).exists()


def test_an_archive_with_a_folder_entry_reads_back_as_whole(tmp_path):
    src = _raw(tmp_path / "src")
    with zipfile.ZipFile(src / "in" / "A01.zip", "a") as archive:
        archive.writestr("sub/", b"")
    _run(src, src, SubsetFilter(timepoint_labels=frozenset({"0h"})), in_place=True)
    assert _members(src, "A01") == _expected("A01", timepoints=("0h",))


def test_in_place_leaves_a_well_it_does_not_rewrite_as_it_is_whatever_its_names(tmp_path):
    src = _raw(tmp_path / "src")
    name = _corrected(src)
    _run(src, src, SubsetFilter(wells=frozenset({"A01"})), in_place=True)
    with zipfile.ZipFile(src / "in" / "A01.zip") as archive:
        assert archive.read(name) == b"corrected"
    # What goes may be there twice, and so may the same image.
    src = _raw(tmp_path / "again")
    gone = _corrected(src, tp="48h")
    with pytest.warns(UserWarning), zipfile.ZipFile(src / "in" / "A02.zip", "a") as archive:
        archive.writestr(_name("A02", "0h", "f0", "GFP"), b"A02f0GFP0h")
    _run(src, src, SubsetFilter(timepoint_labels=frozenset({"0h", "24h"})), in_place=True)
    assert gone not in _members(src, "A01") and len(_members(src, "A02")) == 8


def test_in_place_refuses_an_archive_it_cannot_read_before_it_changes_any(tmp_path):
    src = _raw(tmp_path / "src", record=False)
    schema = {"schema": "experiment:channel:well:fov:timepoint", "separator": "_"}
    (src / "in" / "B01.zip").write_bytes(b"not a zip")
    before = {p.name: p.read_bytes() for p in (src / "in").iterdir()}
    with pytest.raises(SubsetError, match="B01"):
        build_subset_plan(src, src, SubsetFilter(timepoint_labels=frozenset({"0h"})), in_place=True, **schema)
    assert {p.name: p.read_bytes() for p in (src / "in").iterdir()} == before


# ── who is at an edit in place ──────────────────────────────────────────────

def test_an_edit_another_process_is_at_is_not_finished_beside_it(tmp_path):
    import os
    import socket

    from datasets.subset.subset_compute import this_process
    from util.process_identity import process_started

    src, filt = _raw(tmp_path / "src"), SubsetFilter(timepoint_labels=frozenset({"0h"}))
    marker = {"schema": "", "separator": "_", "filter": filt.as_json()}
    alive = {"pid": os.getppid(), "started": process_started(os.getppid()), "host": socket.gethostname()}

    def ask(process):
        (src / IN_PLACE_MARKER).write_text(json.dumps({**marker, "schema": "experiment:channel:well:fov:timepoint", "process": process}))
        return build_subset_plan(src, src, filt, in_place=True)

    with pytest.raises(SubsetError, match=f"editing this dataset in place now, in another process \\({os.getppid()}\\)"):
        ask(alive)
    for gone in (None, this_process(), {**alive, "started": "linux:1"}, {**alive, "host": "another"}):
        assert ask(gone).in_place_resume


def test_an_edit_that_is_given_up_can_be_finished_while_its_process_lives_on(tmp_path):
    src, filt = _raw(tmp_path / "src"), SubsetFilter(timepoint_labels=frozenset({"0h"}))
    plan = build_subset_plan(src, src, filt, in_place=True)
    looked = iter([False, True, True, True])
    with pytest.raises(SubsetError, match="Cancelled") as stop:
        execute_plan(plan, is_cancelled=lambda: next(looked))
    assert is_cancelled(stop.value)
    marker = json.loads((src / IN_PLACE_MARKER).read_text())
    assert "process" not in marker and marker["filter"] == filt.as_json()


def test_what_a_killed_edit_was_writing_is_swept_when_it_is_finished(tmp_path):
    src, filt = _raw(tmp_path / "src"), SubsetFilter(timepoint_labels=frozenset({"0h"}))
    left = src / "in" / f"__aw_tmp_.A01.zip{STAGING_SUFFIX}.pid12"
    left.write_bytes(b"half")
    _run(src, src, filt, in_place=True)
    assert not left.exists() and len(_members(src, "A01")) == 4
