"""Subset cuts the Z-planes of an unanalysed (in-only) dataset: stacks rewritten, original indices recorded.

The fixture is a converter-shaped plate: ``in/<WELL>.zip`` holding a six-plane GFP stack per well, whose plane
``k`` is filled with ``10 * k + 1`` (so a page says which source plane it is), and a two-dimensional brightfield
image, with the acquisition record a packed-file converter writes (acquired step 0.3 um). Every assertion is
made on what is on disk afterwards.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pytest

from datasets.core import zip_passthrough
from datasets.core.containers import copy_container_members
from datasets.subset.apply import execute_plan
from datasets.subset.apply_raw import STAGING_SUFFIX
from datasets.subset.subset_compute import IN_PLACE_MARKER, SubsetError, SubsetFilter, build_subset_plan
from pipeline import zstack
from pipeline.converter_record import TileSource, build_record
from util.acquisition_record import read_record, validate_against_archives, write_record
from datasets.core.cancellation import is_cancelled

WELLS = ("A01", "A02")
DEPTH = 6
GFP = "E_GFP_{well}_f0_0h.tif"
BF = "E_BF_{well}_f0_0h.tif"
STEP = 0.3


def _source_plane(k: int) -> np.ndarray:
    return np.full((4, 4), 10 * k + 1, np.uint16)


def _stack_bytes(indices, *, step=STEP) -> bytes:
    out = io.BytesIO()
    zstack.write_stack(out, np.stack([_source_plane(k) for k in indices]), z_step_um=step)
    return out.getvalue()


def _bf_bytes() -> bytes:
    import tifffile
    out = io.BytesIO()
    tifffile.imwrite(out, np.full((4, 4), 7, np.uint16))
    return out.getvalue()


def _raw(root: Path, *, wells=WELLS, record=True) -> Path:
    (root / "in").mkdir(parents=True)
    for well in wells:
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w") as archive:
            archive.writestr(GFP.format(well=well), _stack_bytes(range(DEPTH)))
            archive.writestr(BF.format(well=well), _bf_bytes())
    if record:
        tiles = {(w, "f0", "0h"): TileSource((1.0, 2.0), (0.5, 0.5), (4, 4), STEP, DEPTH, "kept") for w in wells}
        write_record(root, build_record("plate.nd2", tiles))
    return root


def _read(root: Path, well: str, template: str) -> bytes:
    with zipfile.ZipFile(root / "in" / f"{well}.zip") as archive:
        return archive.read(template.format(well=well))


def _pages(root: Path, well: str):
    """``(the source plane each page of the GFP member is, its recorded plane indices)``."""
    data = _read(root, well, GFP)
    stack = zstack.read_stack(data)
    return [(int(page[0, 0]) - 1) // 10 for page in stack], zstack.read_plane_indices(data)


def _archive_bytes(root: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted((root / "in").glob("*.zip"))}


def _cut(src: Path, dest: Path, keep, **kwargs) -> str:
    plan = build_subset_plan(src, dest, SubsetFilter(plane_indices=frozenset(keep)), **kwargs)
    return execute_plan(plan)


def test_cutting_keeps_the_named_planes_by_original_index(tmp_path):
    src = _raw(tmp_path / "src")
    before = _archive_bytes(src)
    _cut(src, tmp_path / "dest", {1, 3, 5})
    for well in WELLS:
        assert _pages(tmp_path / "dest", well) == ([1, 3, 5], [1, 3, 5])
        assert _read(tmp_path / "dest", well, BF) == _read(src, well, BF)         # a 2-D member is never rewritten
        assert zstack.page_count(_read(tmp_path / "dest", well, GFP)) == 3
    assert _archive_bytes(src) == before                                           # the source is untouched
    # The step the cut stack records is the one its pages are now apart.
    with zstack.open_stack(_read(tmp_path / "dest", "A01", GFP)) as st:
        assert st.z_step_um == pytest.approx(0.6)


def test_cutting_a_cut_stack_again_changes_nothing(tmp_path):
    first = tmp_path / "first"
    _cut(_raw(tmp_path / "src"), first, {1, 3, 5})
    again = tmp_path / "again"
    _cut(first, again, {1, 3, 5})
    assert _archive_bytes(again) == _archive_bytes(first)
    for well in WELLS:
        assert _pages(again, well) == ([1, 3, 5], [1, 3, 5])

    # {3, 5} of the cut stack: source planes 3 and 5, found by the indices the stack records. A positional
    # cut would ask a three-page stack for its pages 3 and 5 and find neither.
    narrower = tmp_path / "narrower"
    _cut(first, narrower, {3, 5})
    for well in WELLS:
        assert _pages(narrower, well) == ([3, 5], [3, 5])


def test_a_second_cut_reads_the_indices_not_the_positions(tmp_path):
    """Where a positional read is in range: cut to {2, 3, 4, 5} (pages 0..3), then to {2, 3}. By position that is
    pages 2 and 3, source planes 4 and 5."""
    first = tmp_path / "first"
    _cut(_raw(tmp_path / "src"), first, {2, 3, 4, 5})
    second = tmp_path / "second"
    _cut(first, second, {2, 3})
    for well in WELLS:
        assert _pages(second, well) == ([2, 3], [2, 3]), f"plane 3 of {well} holds source plane {_pages(second, well)[0][1]}"


def test_the_record_follows(tmp_path):
    src = _raw(tmp_path / "src")
    _cut(src, tmp_path / "even", {1, 3, 5})
    timepoint = read_record(tmp_path / "even")["timepoints"]["0h"]
    assert timepoint["z_plane_indices_kept"] == [1, 3, 5]
    assert timepoint["z_step_um"] == pytest.approx(0.6)
    assert timepoint["z_planes"] == DEPTH                                          # the acquired depth stays
    assert validate_against_archives(tmp_path / "even", read_record(tmp_path / "even")).ok

    _cut(src, tmp_path / "ragged", {1, 2, 5})
    timepoint = read_record(tmp_path / "ragged")["timepoints"]["0h"]
    assert timepoint["z_plane_indices_kept"] == [1, 2, 5]
    assert timepoint["z_step_um"] is None
    assert "planes 2 to 3, 6" in timepoint["z_step_reason"]


def test_a_second_cut_composes_with_the_first_in_the_record(tmp_path):
    _cut(_raw(tmp_path / "src"), tmp_path / "first", {0, 1, 4})                      # uneven: no step
    first = read_record(tmp_path / "first")["timepoints"]["0h"]
    assert first["z_step_um"] is None and "planes 1 to 2, 5" in first["z_step_reason"]
    with zstack.open_stack(_read(tmp_path / "first", "A01", GFP)) as st:
        assert st.z_step_um is None
    _cut(tmp_path / "first", tmp_path / "second", {0, 4})
    timepoint = read_record(tmp_path / "second")["timepoints"]["0h"]
    assert timepoint["z_plane_indices_kept"] == [0, 4]
    assert timepoint["z_step_um"] == pytest.approx(1.2)                              # 0.3 acquired x 4
    assert timepoint["z_step_reason"] is None
    assert timepoint["z_step_acquired_um"] == pytest.approx(STEP)
    with zstack.open_stack(_read(tmp_path / "second", "A01", GFP)) as st:           # the member agrees with the record
        assert st.z_step_um == pytest.approx(1.2)
    # A cut that removes nothing leaves the record as it was.
    _cut(tmp_path / "second", tmp_path / "third", {0, 4})
    assert read_record(tmp_path / "third")["timepoints"] == read_record(tmp_path / "second")["timepoints"]


def test_a_kept_timepoint_with_no_uniform_depth_is_not_skipped():
    from util.acquisition_record import filter_record_to_planes, new_record, new_timepoint
    def record(**z):
        rec = new_record()
        meta = new_timepoint()
        meta.update(z_import="kept", z_step_um=0.3, z_step_acquired_um=0.3, **z)
        rec["timepoints"]["0h"] = meta
        return rec
    # The channels disagree on depth (z_planes is None): the deepest channel says what was held.
    cut = filter_record_to_planes(record(z_planes_by_channel={"gfp": 4, "rfp": 6}), {0, 2, 4})["timepoints"]["0h"]
    assert (cut["z_plane_indices_kept"], cut["z_step_um"]) == ([0, 2, 4], pytest.approx(0.6))
    # No depth anywhere: the step is not claimed, and the record says why.
    cut = filter_record_to_planes(record(), {0, 2})["timepoints"]["0h"]
    assert cut["z_step_um"] is None and "not uniform" in cut["z_step_reason"]
    assert cut["z_plane_indices_kept"] is None


def test_an_old_in_place_marker_still_reads():
    plain = SubsetFilter(wells=frozenset({"A01"}), timepoint_labels=frozenset({"0h"}))
    four = plain.as_json()
    assert set(four) == {"wells", "timepoints", "fovs", "channels"}                 # no plane key unless planes are cut
    assert SubsetFilter.from_json(four) == plain
    cut = SubsetFilter(plane_indices=frozenset({1, 3}))
    assert cut.as_json()["plane_indices"] == [1, 3]
    assert SubsetFilter.from_json(cut.as_json()) == cut
    for bad in ("1", [], [-1], [True], [1.5], ["1"]):
        assert SubsetFilter.from_json({**four, "plane_indices": bad}) is None, bad
    assert SubsetFilter.from_json({**four, "plane_index": [1]}) is None


def test_an_interrupted_in_place_plane_cut_finishes(tmp_path):
    src = _raw(tmp_path / "src")
    plan = build_subset_plan(src, "", SubsetFilter(plane_indices=frozenset({1, 3, 5})), in_place=True)
    calls = []

    def cancel_after_one():
        calls.append(1)
        return len(calls) > 1

    with pytest.raises(SubsetError, match="Cancelled") as stop:
        execute_plan(plan, is_cancelled=cancel_after_one, workers=1)
    assert is_cancelled(stop.value)
    marker = json.loads((src / IN_PLACE_MARKER).read_text())
    assert marker["filter"]["plane_indices"] == [1, 3, 5]
    depths = sorted(zstack.page_count(_read(src, w, GFP)) for w in WELLS)
    assert depths == [3, DEPTH]                                                     # one archive cut, the other as it was

    with pytest.raises(SubsetError, match="Z-planes 2, 4, 6"):                       # a copy is refused, naming the planes
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(wells=frozenset({"A01"})))
    resumed = build_subset_plan(src, "", SubsetFilter(plane_indices=frozenset({1, 3, 5})), in_place=True)
    assert resumed.in_place_resume
    execute_plan(resumed)
    for well in WELLS:
        assert _pages(src, well) == ([1, 3, 5], [1, 3, 5])
    timepoint = read_record(src)["timepoints"]["0h"]
    assert (timepoint["z_plane_indices_kept"], timepoint["z_step_um"]) == ([1, 3, 5], pytest.approx(0.6))
    assert not (src / IN_PLACE_MARKER).exists()
    assert not list((src / "in").glob(f".*{STAGING_SUFFIX}"))


def test_an_in_place_plane_cut_rewrites_the_sources_own_archives(tmp_path):
    src = _raw(tmp_path / "src")
    _cut(src, "", {0, 5}, in_place=True)
    for well in WELLS:
        assert _pages(src, well) == ([0, 5], [0, 5])
        assert _read(src, well, BF) == _bf_bytes()


@pytest.mark.parametrize("keep, expected", [({7}, "plane 8"), ({6, 8}, "planes 7, 9")])
def test_a_plane_the_source_lacks_is_refused_by_number(tmp_path, keep, expected):
    src = _raw(tmp_path / "src")
    with pytest.raises(SubsetError, match=f"include {expected}, which this dataset does not hold. It has planes 1 to 6"):
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(plane_indices=frozenset(keep)))


def test_no_plane_ticked_is_refused(tmp_path):
    with pytest.raises(SubsetError, match="Tick at least one Z-plane."):
        build_subset_plan(_raw(tmp_path / "src"), tmp_path / "dest", SubsetFilter(plane_indices=frozenset()))


def test_a_dataset_with_no_stacks_has_no_planes_to_cut(tmp_path):
    src = tmp_path / "flat"
    (src / "in").mkdir(parents=True)
    with zipfile.ZipFile(src / "in" / "A01.zip", "w") as archive:
        archive.writestr(GFP.format(well="A01"), _bf_bytes())
    with pytest.raises(SubsetError, match="holds no Z-stacks"):
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(plane_indices=frozenset({0})))


def test_without_a_record_the_planes_are_read_from_the_members(tmp_path):
    src = _raw(tmp_path / "src", record=False)
    _cut(src, tmp_path / "dest", {1, 3, 5})
    assert _pages(tmp_path / "dest", "A01") == ([1, 3, 5], [1, 3, 5])
    with pytest.raises(SubsetError, match="include plane 8"):
        build_subset_plan(src, tmp_path / "other", SubsetFilter(plane_indices=frozenset({7})))


def test_a_stack_left_with_no_kept_plane_is_refused_naming_the_channel(tmp_path):
    src = _raw(tmp_path / "src", record=False)
    # A01's GFP holds four planes while its RFP holds six: planes 5 and 6 exist in the dataset, just not in GFP.
    with zipfile.ZipFile(src / "in" / "A01.zip", "w") as archive:
        archive.writestr(GFP.format(well="A01"), _stack_bytes(range(4)))
        archive.writestr("E_RFP_A01_f0_0h.tif", _stack_bytes(range(DEPTH)))
        archive.writestr(BF.format(well="A01"), _bf_bytes())
    with pytest.raises(SubsetError, match=r"GFP holds planes 1 to 4 only; none of the ticked planes \(planes 5 to 6\) are in it"):
        build_subset_plan(src, tmp_path / "dest", SubsetFilter(plane_indices=frozenset({4, 5})))


def _another_depth(src, well, planes, *, deflated=False):
    out = io.BytesIO()
    zstack.write_stack(out, np.stack([_source_plane(k) for k in planes]), z_step_um=None, plane_indices=planes)
    how = zipfile.ZIP_DEFLATED if deflated else zipfile.ZIP_STORED
    with zipfile.ZipFile(src / "in" / f"{well}.zip", "w", how) as archive:
        archive.writestr(BF.format(well=well), _bf_bytes())
        archive.writestr(GFP.format(well=well), out.getvalue())


@pytest.mark.parametrize("deflated", [False, True], ids=["stored", "deflated"])
@pytest.mark.parametrize("in_place", [False, True], ids=["copy", "in_place"])
def test_wells_whose_stacks_hold_no_kept_plane_are_named_before_anything_is_written(tmp_path, in_place, deflated):
    """The planes are listed from the first archive. An edit in place that began could never have been finished."""
    src = _raw(tmp_path / "src", wells=("A01", "A02", "B01", "B02"), record=False)
    _another_depth(src, "A02", [0, 1], deflated=deflated)
    _another_depth(src, "B02", [0, 3], deflated=deflated)     # a stack that was cut before: its own planes count, not its pages
    before = _archive_bytes(src)

    def plan(planes, **more):
        return build_subset_plan(src, src if in_place else tmp_path / "dest", SubsetFilter(plane_indices=frozenset(planes), **more),
                                 in_place=in_place)

    advice = r"Keep a plane that each of them holds\. Nothing" if in_place else "holds, or leave these wells out. Nothing"
    with pytest.raises(SubsetError, match=r"2 well\(s\) hold a Z stack that would be left with no image: A02, B02\. For example, "
                                          r"E_GFP_A02_f0_0h.tif holds planes 1 to 2, and none of them is among the Z-planes to "
                                          rf"keep \(planes 5 to 6\)\. .*{advice} was changed"):
        plan({4, 5})
    with pytest.raises(SubsetError, match=r"1 well\(s\) hold .*: B02\. .* holds planes 1, 4, "):
        plan({1, 4})
    assert _archive_bytes(src) == before and not (src / IN_PLACE_MARKER).exists() and not (tmp_path / "dest").exists()
    # A well that is not kept, and a channel that goes, are not asked about.
    assert plan({4, 5}, wells=frozenset({"A01", "B01"})).wells_kept == ("A01", "B01")
    assert plan({4, 5}, channels=frozenset({"BF"})) and plan({3, 1})


def test_an_edit_that_has_begun_is_not_told_to_keep_other_planes(tmp_path):
    """What it keeps is settled. It goes as far as it can, and names the archive that stops it, which stays as it is."""
    src = _raw(tmp_path / "src", record=False)
    _another_depth(src, WELLS[-1], [0, 1])
    begun = SubsetFilter(plane_indices=frozenset({4}))
    (src / IN_PLACE_MARKER).write_text(json.dumps({"filter": begun.as_json(), "schema": "", "separator": ""}))
    plan = build_subset_plan(src, src, begun, in_place=True)
    assert plan.in_place_resume
    with pytest.raises(SubsetError, match=f"in {WELLS[-1]}.zip holds planes 1 to 2, .*Nothing was changed in this well"):
        execute_plan(plan, workers=1)
    assert zstack.read_plane_indices(_read(src, WELLS[0], GFP)) == [4]
    assert zstack.read_plane_indices(_read(src, WELLS[-1], GFP)) == [0, 1]


def test_the_planes_of_a_stored_stack_are_read_without_its_images(tmp_path, monkeypatch):
    """A plate's planning reads every stack's header, so it may not read every image."""
    src = _raw(tmp_path / "src", record=False)
    big = np.zeros((6, 512, 512), np.uint16)
    out = io.BytesIO()
    zstack.write_stack(out, big, z_step_um=1.0)
    for well in WELLS:
        with zipfile.ZipFile(src / "in" / f"{well}.zip", "w") as archive:
            archive.writestr(GFP.format(well=well), out.getvalue())
    read = []
    real = zip_passthrough._Window.readinto
    monkeypatch.setattr(zip_passthrough._Window, "readinto", lambda self, b: read.append(real(self, b)) or read[-1])
    build_subset_plan(src, tmp_path / "dest", SubsetFilter(plane_indices=frozenset({4})))
    assert 0 < sum(read) < len(WELLS) * len(out.getvalue()) / 20


def test_a_stack_whose_planes_cannot_be_read_stops_the_cut_before_it_begins(tmp_path):
    src = _raw(tmp_path / "src", record=False)
    with zipfile.ZipFile(src / "in" / "A02.zip", "w") as archive:
        archive.writestr(GFP.format(well="A02"), b"no image")
    before = _archive_bytes(src)
    with pytest.raises(SubsetError, match="E_GFP_A02_f0_0h.tif in A02.zip can't be cut by Z-plane: .*Nothing was changed"):
        build_subset_plan(src, src, SubsetFilter(plane_indices=frozenset({1})), in_place=True)
    assert _archive_bytes(src) == before


def test_a_cut_stack_that_does_not_read_back_leaves_the_original(tmp_path, monkeypatch):
    """A cut image is not the original's bytes, so it is held to what the cut made of it."""
    from datasets.subset import apply_raw
    src = _raw(tmp_path / "src")
    before, real = _archive_bytes(src), apply_raw.copy_container_members

    def swapped(dest, *args, **kwargs):
        done = real(dest, *args, **kwargs)
        with zipfile.ZipFile(dest) as archive:
            held = {name: archive.read(name) for name in archive.namelist()}
        with zipfile.ZipFile(dest, "w") as archive:
            for name, data in held.items():
                archive.writestr(name, _stack_bytes([0, 1]) if "_GFP_" in name else data)
        return done

    filt = SubsetFilter(plane_indices=frozenset({1, 4}))
    with monkeypatch.context() as m:
        m.setattr(apply_raw, "copy_container_members", swapped)
        with pytest.raises(SubsetError, match="was not replaced and is as it was: .*E_GFP_A.*is not in it as it should be"):
            execute_plan(build_subset_plan(src, src, filt, in_place=True), workers=1)
    assert _archive_bytes(src) == before
    execute_plan(build_subset_plan(src, src, filt, in_place=True), workers=1)
    assert zstack.read_plane_indices(_read(src, "A02", GFP)) == [1, 4]


def test_a_plane_cut_does_not_touch_the_unreadable_column_of_the_short_well_record(tmp_path):
    from datasets.core.convert_marker import read_gap_unreadable, write_gap_record
    src = _raw(tmp_path / "src")
    write_gap_record(src, {"A01": 2, "A02": 1}, unreadable={"A01": 2})
    _cut(src, tmp_path / "dest", {1, 3})
    assert read_gap_unreadable(tmp_path / "dest") == {"A01": 2}


def test_a_rewrite_that_returns_the_member_unchanged_keeps_the_archive_as_it_was(tmp_path):
    src = _raw(tmp_path / "src")
    seen = []

    def rewrite(container, name, data):
        seen.append((Path(container).name, name))
        return data

    copy_container_members(tmp_path / "copy.zip", [src / "in" / "A01.zip"], lambda _c, n: n, rewrite=rewrite)
    assert sorted(n for _c, n in seen) == sorted([GFP.format(well="A01"), BF.format(well="A01")])
    with zipfile.ZipFile(src / "in" / "A01.zip") as a, zipfile.ZipFile(tmp_path / "copy.zip") as b:
        assert {n: a.read(n) for n in a.namelist()} == {n: b.read(n) for n in b.namelist()}
