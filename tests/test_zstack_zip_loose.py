"""Zip Loose Folder stacks the per-plane files of a field into one multi-page member.

The fixture is a scratch folder of per-plane TIFs: 2 wells, 2 channels, 1 field, 1 timepoint, planes ``z1`` to ``z11``
(not zero-padded, so a lexical sort puts ``z10`` second), plane ``k`` of channel ``c`` filled with ``k * 10 + c``.
Each value names the plane that holds it, so a test can say which plane landed on which page.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

import numpy as np
import pytest
import tifffile

from datasets.import_loose import apply as il_apply
from datasets.import_loose import import_loose_compute as ilc
from pipeline import zstack
from util.schema import parse_schema

SCHEMA = "experiment:channel:well:fov:timepoint:z"
SCHEMA_2D = "experiment:channel:well:fov:timepoint"
SEP = "_"
CHANNELS = {"GFP": 1, "DAPI": 2}
DEPTH = 11


def _plane_value(k: int, channel: str) -> int:
    return k * 10 + CHANNELS[channel]


def _write_planes(folder: Path, *, wells=("A01", "B01"), channels=("GFP", "DAPI"), depth=DEPTH, skip=()):
    """Per-plane TIFs ``exp_<channel>_<well>_f0_t0_z<k>.tif``; ``skip`` is ``(well, channel, k)`` triples to leave out."""
    folder.mkdir(parents=True, exist_ok=True)
    for well in wells:
        for channel in channels:
            for k in range(1, depth + 1):
                if (well, channel, k) in skip:
                    continue
                img = np.full((6, 8), _plane_value(k, channel), np.uint16)
                tifffile.imwrite(folder / f"exp_{channel}_{well}_f0_t0_z{k}.tif", img)


def _member(archive: Path, name: str) -> np.ndarray:
    with zipfile.ZipFile(archive) as zf:
        return zstack.read_stack(zf.read(name))


def _plane_numbers(stack: np.ndarray, channel: str) -> list[int]:
    """Which plane's pixels sit on each page, read back from the fill value."""
    return [int(page[0, 0]) // 10 for page in stack]


def _assert_stacked(archive: Path):
    with zipfile.ZipFile(archive) as zf:
        names = sorted(zf.namelist())
        assert all(i.compress_type == zipfile.ZIP_STORED for i in zf.infolist())
    well = archive.stem
    assert names == [f"exp_DAPI_{well}_f0_t0.tif", f"exp_GFP_{well}_f0_t0.tif"]
    for channel in CHANNELS:
        stack = _member(archive, f"exp_{channel}_{well}_f0_t0.tif")
        assert stack.shape == (DEPTH, 6, 8)
        got = _plane_numbers(stack, channel)
        for page, number in enumerate(got):
            assert number == page + 1, f"page {page} holds plane z{number}, expected z{page + 1}"
        assert [int(p[0, 0]) for p in stack] == [_plane_value(k, channel) for k in range(1, DEPTH + 1)]


def test_planes_become_one_stack_member_in_plane_order(tmp_path):
    _write_planes(tmp_path / "loose")
    summary = il_apply.convert_to_new_destination(
        tmp_path / "loose", tmp_path / "dest", filename_schema=SCHEMA, filename_sep=SEP)
    for well in ("A01", "B01"):
        _assert_stacked(tmp_path / "dest" / "in" / f"{well}.zip")
    assert "Archives follow experiment:channel:well:fov:timepoint (the z slot is now inside each file)." in summary


def test_both_modes_stack(tmp_path):
    _write_planes(tmp_path / "loose")
    il_apply.convert_in_place(tmp_path / "loose", filename_schema=SCHEMA, filename_sep=SEP, move_source_tifs=True)
    for well in ("A01", "B01"):
        _assert_stacked(tmp_path / "loose" / "in" / f"{well}.zip")
    # The originals are gone, which they are only once the archives were checked plane by plane.
    assert not list((tmp_path / "loose").rglob("*.tif"))


def _read_indices(archive: Path, name: str) -> list[int]:
    with zipfile.ZipFile(archive) as zf, tifffile.TiffFile(zf.open(name)) as tif:
        return tif.shaped_metadata[0]["plane_indices"]


def test_a_missing_plane_is_written_short_and_counted(tmp_path):
    _write_planes(tmp_path / "loose", skip={("A01", "GFP", 4)})
    lines: list[str] = []
    summary = il_apply.convert_to_new_destination(
        tmp_path / "loose", tmp_path / "dest", filename_schema=SCHEMA, filename_sep=SEP, log=lines.append)
    archive = tmp_path / "dest" / "in" / "A01.zip"
    short = _member(archive, "exp_GFP_A01_f0_t0.tif")
    assert short.shape[0] == 10
    assert _read_indices(archive, "exp_GFP_A01_f0_t0.tif") == [0, 1, 2, 4, 5, 6, 7, 8, 9, 10]
    assert [int(p[0, 0]) for p in short] == [_plane_value(k, "GFP") for k in (1, 2, 3, 5, 6, 7, 8, 9, 10, 11)]
    # The complete neighbours record every plane.
    assert _read_indices(archive, "exp_DAPI_A01_f0_t0.tif") == list(range(11))
    assert any("A01 GFP f0 t0: 10 of 11 Z-planes" in ln for ln in lines)
    assert "1 stack(s) hold fewer Z-planes than the others of their channel; none was padded." in summary
    assert not any("B01 GFP" in ln and "Z-planes" in ln for ln in lines)


def test_the_preview_counts_a_short_stack_and_names_the_depth(tmp_path):
    _write_planes(tmp_path / "loose", skip={("A01", "GFP", 4)})
    preview = ilc.scan_folder(tmp_path / "loose", filename_schema=SCHEMA, filename_sep=SEP)
    assert preview.z_planes == (10, 11)
    assert preview.short_stacks == 1
    assert preview.schema_without_z == SCHEMA_2D
    assert "10 to 11 Z-planes per image, stacked into one file each" in preview.summary()
    whole = tmp_path / "whole"
    _write_planes(whole)
    summary = ilc.scan_folder(whole, filename_schema=SCHEMA, filename_sep=SEP).summary()
    assert "11 Z-planes per image, stacked into one file each" in summary
    assert "to 11" not in summary


def test_originals_are_deleted_only_after_pixel_verification(tmp_path, monkeypatch):
    """A stack with plane 0 written twice has the right name, page count and size; only its pixels are wrong."""
    _write_planes(tmp_path / "loose", wells=("A01",), channels=("GFP",), depth=4)
    real = zstack.write_stack

    def plane_zero_twice(buffer, stack, **kwargs):
        real(buffer, np.stack([stack[0]] * len(stack)), **kwargs)

    monkeypatch.setattr(il_apply, "write_stack", plane_zero_twice)
    well = tmp_path / "loose" / "A01"
    well.mkdir()
    for f in list((tmp_path / "loose").glob("*.tif")):
        f.rename(well / f.name)
    before = sorted(p.name for p in well.iterdir())
    with pytest.raises(ValueError, match=r"page 2 of its exp_GFP_A01_f0_t0\.tif does not match exp_GFP_A01_f0_t0_z2\.tif"):
        il_apply._zip_well_folders(tmp_path / "loose", filename_schema=SCHEMA, filename_sep=SEP)
    assert sorted(p.name for p in well.iterdir()) == before

    schema = parse_schema(SCHEMA)
    groups = ilc.stack_groups(sorted(well.glob("*.tif")), schema, SEP)
    reason = il_apply.archive_falls_short(tmp_path / "loose" / "A01.zip", [], groups=groups)
    assert reason == "page 2 of its exp_GFP_A01_f0_t0.tif does not match exp_GFP_A01_f0_t0_z2.tif"


def test_the_pixel_check_passes_a_correct_stack_and_a_name_and_size_check_would_not_tell(tmp_path):
    _write_planes(tmp_path / "loose", wells=("A01",), channels=("GFP",), depth=4)
    il_apply.convert_to_new_destination(
        tmp_path / "loose", tmp_path / "dest", filename_schema=SCHEMA, filename_sep=SEP)
    groups = ilc.stack_groups(sorted((tmp_path / "loose").glob("*.tif")), parse_schema(SCHEMA), SEP)
    archive = tmp_path / "dest" / "in" / "A01.zip"
    assert il_apply.archive_falls_short(archive, [], groups=groups) == ""
    # The same group with two planes' sources swapped: same names, same page count, same sizes, different pixels.
    swapped = {m: [files[1], files[0], *files[2:]] for m, files in groups.items()}
    assert il_apply.archive_falls_short(archive, [], groups=swapped).startswith("page 1 of its exp_GFP_A01_f0_t0.tif")


def _write_multipage(folder: Path, *, with_z_token: bool):
    folder.mkdir(parents=True, exist_ok=True)
    for well in ("A01", "B01"):
        stack = np.stack([np.full((6, 8), k, np.uint16) for k in range(DEPTH)])
        suffix = "_z1" if with_z_token else ""
        tifffile.imwrite(folder / f"exp_GFP_{well}_f0_t0{suffix}.tif", stack, photometric="minisblack")


def test_multipage_files_are_counted_and_refused_under_a_z_schema(tmp_path):
    folder = tmp_path / "loose"
    _write_multipage(folder, with_z_token=False)
    plain = ilc.scan_folder(folder, filename_schema=SCHEMA_2D, filename_sep=SEP, probe_pages=True)
    assert plain.multipage_files == 2
    assert plain.multipage_planes == (DEPTH,)
    assert plain.summary().endswith("Multi-page TIFs: 11 planes each")
    assert plain.problem() == ""
    # Under the 2-D schema the files are copied as they are.
    il_apply.convert_to_new_destination(folder, tmp_path / "kept", filename_schema=SCHEMA_2D, filename_sep=SEP)
    assert _member(tmp_path / "kept" / "in" / "A01.zip", "exp_GFP_A01_f0_t0.tif").shape[0] == DEPTH

    z_folder = tmp_path / "z_loose"
    _write_multipage(z_folder, with_z_token=True)
    sentence = ("exp_GFP_A01_f0_t0_z1.tif already holds 11 planes, and the schema names a z slot. "
                "Remove z from the schema to keep these files as they are.")
    preview = ilc.scan_folder(z_folder, filename_schema=SCHEMA, filename_sep=SEP, probe_pages=True)
    assert preview.problem() == sentence
    with pytest.raises(ValueError) as caught:
        il_apply.convert_to_new_destination(
            z_folder, tmp_path / "refused", filename_schema=SCHEMA, filename_sep=SEP, workers=1)
    assert str(caught.value) == sentence
    assert not list((tmp_path / "refused" / "in").glob("*.zip"))


def test_a_schema_without_z_is_unchanged(tmp_path):
    """A 2-D folder's archives hold the files' own bytes under their own names, deflated, as they always did."""
    folder = tmp_path / "loose"
    folder.mkdir()
    rng = np.random.default_rng(3)
    for well in ("A01", "B01"):
        for channel in CHANNELS:
            tifffile.imwrite(folder / f"exp_{channel}_{well}_f0_t0.tif",
                             rng.integers(0, 4000, (6, 8), dtype=np.uint16))
    summary = il_apply.convert_to_new_destination(
        folder, tmp_path / "dest", filename_schema=SCHEMA_2D, filename_sep=SEP)
    assert summary == f"Wrote 2 well(s) into {tmp_path / 'dest' / 'in'}."
    for well in ("A01", "B01"):
        with zipfile.ZipFile(tmp_path / "dest" / "in" / f"{well}.zip") as zf:
            assert sorted(zf.namelist()) == [f"exp_DAPI_{well}_f0_t0.tif", f"exp_GFP_{well}_f0_t0.tif"]
            for info in zf.infolist():
                assert info.compress_type == zipfile.ZIP_DEFLATED
                assert zf.read(info.filename) == (folder / info.filename).read_bytes()


def test_stack_groups_orders_planes_by_number_not_by_name():
    paths = [Path(f"exp_GFP_A01_f0_t0_z{k}.tif") for k in (10, 2, 1, 11, 3)]
    groups = ilc.stack_groups(paths, parse_schema(SCHEMA), SEP)
    assert groups == {"exp_GFP_A01_f0_t0.tif": [Path(f"exp_GFP_A01_f0_t0_z{k}.tif") for k in (1, 2, 3, 10, 11)]}


def test_a_file_with_no_plane_number_is_not_guessed_into_a_stack(tmp_path):
    _write_planes(tmp_path / "loose", wells=("A01",), channels=("GFP",), depth=3)
    tifffile.imwrite(tmp_path / "loose" / "exp_GFP_A01_f0_t0_zx.tif", np.zeros((6, 8), np.uint16))
    preview = ilc.scan_folder(tmp_path / "loose", filename_schema=SCHEMA, filename_sep=SEP)
    assert [Path(p).name for p in preview.unparsed_files] == ["exp_GFP_A01_f0_t0_zx.tif"]
    assert preview.matched == 3 and preview.z_planes == (3,)
    groups, left_out = ilc.plane_groups(sorted((tmp_path / "loose").glob("*.tif")), parse_schema(SCHEMA), SEP)
    assert [p.name for p in left_out] == ["exp_GFP_A01_f0_t0_zx.tif"]
    assert [len(v) for v in groups.values()] == [3]


def test_two_files_naming_one_plane_stay_in_the_group_for_the_run_to_refuse():
    paths = [Path("exp_GFP_A01_f0_t0_z3.tif"), Path("exp_GFP_A01_f0_t0_z03.tif"), Path("exp_GFP_A01_f0_t0_z4.tif")]
    groups, left_out = ilc.plane_groups(paths, parse_schema(SCHEMA), SEP)
    assert left_out == []
    assert sorted(p.name for p in groups["exp_GFP_A01_f0_t0.tif"]) == [
        "exp_GFP_A01_f0_t0_z03.tif", "exp_GFP_A01_f0_t0_z3.tif", "exp_GFP_A01_f0_t0_z4.tif"]
    assert ilc.plane_conflicts(groups, parse_schema(SCHEMA), SEP) == [
        "exp_GFP_A01_f0_t0_z03.tif and exp_GFP_A01_f0_t0_z3.tif both hold plane 3 of exp_GFP_A01_f0_t0.tif. "
        "Remove or rename one so that each plane appears once."]


def test_zero_based_planes_get_indices_from_zero(tmp_path):
    folder = tmp_path / "loose"
    folder.mkdir()
    for k in range(3):
        tifffile.imwrite(folder / f"exp_GFP_A01_f0_t0_z{k}.tif", np.full((6, 8), k + 1, np.uint16))
    il_apply.convert_to_new_destination(folder, tmp_path / "dest", filename_schema=SCHEMA, filename_sep=SEP)
    archive = tmp_path / "dest" / "in" / "A01.zip"
    assert _read_indices(archive, "exp_GFP_A01_f0_t0.tif") == [0, 1, 2]
    assert [int(p[0, 0]) for p in _member(archive, "exp_GFP_A01_f0_t0.tif")] == [1, 2, 3]


def test_the_page_shows_the_refusal_and_keeps_run_dark(qapp, tmp_path):
    """Drives the real page: the readout says the sentence, Run is disabled, and removing the slot brings it back."""
    pytest.importorskip("PySide6")
    from datasets.import_loose import view as view_mod

    folder = tmp_path / "loose"
    _write_multipage(folder, with_z_token=True)
    page = view_mod.ImportLoosePage()
    page.set_filename_sep(SEP)
    page.set_filename_schema(SCHEMA)
    page.set_in_place(True)
    page.set_source_path(str(folder))
    page._on_source_changed()
    assert ("exp_GFP_A01_f0_t0_z1.tif already holds 11 planes, and the schema names a z slot. "
            "Remove z from the schema to keep these files as they are.") in page._readout.text()
    assert not page._run_btn.isEnabled()
    page.set_filename_schema(SCHEMA_2D)
    page._on_readout_input_changed()
    assert "Multi-page TIFs: 11 planes each" in page._readout.text()
    assert page._run_btn.isEnabled()


# ── refusals: nothing is written and nothing is deleted ──────────────────────────────────────────────────────────

_DUPLICATE = ("exp_GFP_A01_f0_t0_z03.tif and exp_GFP_A01_f0_t0_z3.tif both hold plane 3 of exp_GFP_A01_f0_t0.tif. "
              "Remove or rename one so that each plane appears once.")


def _duplicated(folder: Path) -> list[Path]:
    _write_planes(folder, wells=("A01", "B01"), channels=("GFP",), depth=4)
    tifffile.imwrite(folder / "exp_GFP_A01_f0_t0_z03.tif", np.full((6, 8), 99, np.uint16))
    return sorted(folder.glob("*.tif"))


def test_a_duplicated_plane_is_refused_by_the_preview_and_the_new_destination_run(tmp_path):
    _duplicated(tmp_path / "loose")
    preview = ilc.scan_folder(tmp_path / "loose", filename_schema=SCHEMA, filename_sep=SEP)
    assert preview.problem() == _DUPLICATE
    with pytest.raises(ValueError) as caught:
        il_apply.convert_to_new_destination(
            tmp_path / "loose", tmp_path / "dest", filename_schema=SCHEMA, filename_sep=SEP)
    assert str(caught.value) == _DUPLICATE
    assert not list((tmp_path / "dest").rglob("*.zip"))


def test_a_duplicated_plane_is_refused_in_place_before_anything_moves(tmp_path):
    before = _duplicated(tmp_path / "loose")
    with pytest.raises(ValueError) as caught:
        il_apply.convert_in_place(tmp_path / "loose", filename_schema=SCHEMA, filename_sep=SEP, move_source_tifs=True)
    assert str(caught.value) == _DUPLICATE
    assert sorted((tmp_path / "loose").glob("*.tif")) == before
    assert not list((tmp_path / "loose").rglob("*.zip"))


def test_a_duplicated_plane_in_a_well_folder_is_refused_before_any_archive_is_written(tmp_path):
    before = _duplicated(tmp_path / "loose")
    for f in before:
        well = tmp_path / "loose" / f.name.split("_")[2]
        well.mkdir(exist_ok=True)
        f.rename(well / f.name)
    with pytest.raises(ValueError) as caught:
        il_apply._zip_well_folders(tmp_path / "loose", filename_schema=SCHEMA, filename_sep=SEP)
    assert str(caught.value) == _DUPLICATE
    assert len(list((tmp_path / "loose").rglob("*.tif"))) == len(before)
    assert not list((tmp_path / "loose").rglob("*.zip"))


def test_a_run_refuses_a_multipage_file_outside_the_preview_sample_before_zipping_any_well(tmp_path):
    folder = tmp_path / "loose"
    folder.mkdir()
    wells = [f"{row}{col:02d}" for row in "ABCD" for col in range(1, 11)]        # 40 wells, one plane each
    for well in wells:
        tifffile.imwrite(folder / f"exp_GFP_{well}_f0_t0_z1.tif", np.zeros((6, 8), np.uint16))
    odd = folder / "exp_GFP_A02_f0_t0_z1.tif"                                      # second in sorted order
    tifffile.imwrite(odd, np.zeros((3, 6, 8), np.uint16), photometric="minisblack")
    # The page's capped sample does not reach it ...
    assert ilc.scan_folder(folder, filename_schema=SCHEMA, filename_sep=SEP, probe_pages=True).multipage_files == 0
    # ... and the run, which looks at every file, still refuses it before the first well is written.
    sentence = ("exp_GFP_A02_f0_t0_z1.tif already holds 3 planes, and the schema names a z slot. "
                "Remove z from the schema to keep these files as they are.")
    with pytest.raises(ValueError) as caught:
        il_apply.convert_to_new_destination(folder, tmp_path / "dest", filename_schema=SCHEMA, filename_sep=SEP)
    assert str(caught.value) == sentence
    assert not list((tmp_path / "dest").rglob("*.zip"))
    with pytest.raises(ValueError) as caught:
        il_apply.convert_in_place(folder, filename_schema=SCHEMA, filename_sep=SEP, move_source_tifs=True)
    assert str(caught.value) == sentence
    assert len(list(folder.glob("*.tif"))) == 40 and not list(folder.rglob("*.zip"))


# ── the in-place run's safety, and the numbering of planes ──────────────────────────────────────────────────────

def test_in_place_leaves_a_file_with_no_plane_number_on_disk_and_keeps_its_folder(tmp_path):
    folder = tmp_path / "loose"
    _write_planes(folder, wells=("A01",), channels=("GFP",), depth=3)
    stray = folder / "exp_GFP_A01_f0_t0_zx.tif"
    tifffile.imwrite(stray, np.zeros((6, 8), np.uint16))
    lines: list[str] = []
    il_apply.convert_in_place(folder, filename_schema=SCHEMA, filename_sep=SEP, move_source_tifs=True, log=lines.append)
    assert (folder / "A01" / stray.name).exists()
    assert not list((folder / "A01").glob("*_z[0-9]*.tif"))
    assert _member(folder / "in" / "A01.zip", "exp_GFP_A01_f0_t0.tif").shape[0] == 3
    assert any("1 file(s) have no plane number in the z position and were left as they are: "
               "exp_GFP_A01_f0_t0_zx.tif" in ln for ln in lines)


def _a_well_without_plane_zero(folder: Path):
    """A01 numbers its planes from 0 (z0..z2); B01 lacks z0 (z1..z2): one run, numbered from 0."""
    folder.mkdir(parents=True, exist_ok=True)
    for k in (0, 1, 2):
        tifffile.imwrite(folder / f"exp_GFP_A01_f0_t0_z{k}.tif", np.full((6, 8), 10 + k, np.uint16))
    for k in (1, 2):
        tifffile.imwrite(folder / f"exp_GFP_B01_f0_t0_z{k}.tif", np.full((6, 8), 20 + k, np.uint16))


def test_one_numbering_serves_the_whole_run_new_destination(tmp_path):
    _a_well_without_plane_zero(tmp_path / "loose")
    preview = ilc.scan_folder(tmp_path / "loose", filename_schema=SCHEMA, filename_sep=SEP)
    assert preview.plane_base == 0 and "planes numbered from 0" in preview.summary()
    summary = il_apply.convert_to_new_destination(
        tmp_path / "loose", tmp_path / "dest", filename_schema=SCHEMA, filename_sep=SEP)
    assert _read_indices(tmp_path / "dest" / "in" / "A01.zip", "exp_GFP_A01_f0_t0.tif") == [0, 1, 2]
    assert _read_indices(tmp_path / "dest" / "in" / "B01.zip", "exp_GFP_B01_f0_t0.tif") == [1, 2]
    assert "Planes numbered from 0." in summary


def test_one_numbering_serves_the_whole_run_in_place(tmp_path):
    _a_well_without_plane_zero(tmp_path / "loose")
    summary = il_apply.convert_in_place(
        tmp_path / "loose", filename_schema=SCHEMA, filename_sep=SEP, move_source_tifs=True)
    assert _read_indices(tmp_path / "loose" / "in" / "A01.zip", "exp_GFP_A01_f0_t0.tif") == [0, 1, 2]
    assert _read_indices(tmp_path / "loose" / "in" / "B01.zip", "exp_GFP_B01_f0_t0.tif") == [1, 2]
    assert "Planes numbered from 0." in summary


def test_the_in_place_summary_counts_short_stacks_and_names_the_numbering(tmp_path):
    _write_planes(tmp_path / "loose", skip={("A01", "GFP", 4)})
    summary = il_apply.convert_in_place(
        tmp_path / "loose", filename_schema=SCHEMA, filename_sep=SEP, move_source_tifs=True)
    assert ("1 stack(s) hold fewer Z-planes than the others of their channel; none was padded. "
            "Planes numbered from 1. Archives follow experiment:channel:well:fov:timepoint "
            "(the z slot is now inside each file).") in summary


def test_a_resumed_run_keeps_the_numbering_of_the_wells_an_earlier_attempt_zipped(tmp_path):
    """z0 exists only in A01, which an earlier attempt already zipped; B01 (z1, z2) must still be numbered from 0."""
    folder = tmp_path / "loose"
    for k in (0, 1, 2):
        (folder / "A01").mkdir(parents=True, exist_ok=True)
        tifffile.imwrite(folder / "A01" / f"exp_GFP_A01_f0_t0_z{k}.tif", np.full((6, 8), 10 + k, np.uint16))
    il_apply._zip_well_folders(folder, filename_schema=SCHEMA, filename_sep=SEP)
    assert (folder / "A01.zip").exists()
    (folder / "B01").mkdir()
    for k in (1, 2):
        tifffile.imwrite(folder / "B01" / f"exp_GFP_B01_f0_t0_z{k}.tif", np.full((6, 8), 20 + k, np.uint16))
    stats: dict = {}
    il_apply._zip_well_folders(folder, filename_schema=SCHEMA, filename_sep=SEP, stats=stats)
    assert stats["base"] == 0
    assert _read_indices(folder / "B01.zip", "exp_GFP_B01_f0_t0.tif") == [1, 2]


def test_a_resumed_run_refuses_a_plane_zero_the_earlier_wells_did_not_have(tmp_path):
    folder = tmp_path / "loose"
    (folder / "A01").mkdir(parents=True)
    for k in (1, 2):
        tifffile.imwrite(folder / "A01" / f"exp_GFP_A01_f0_t0_z{k}.tif", np.full((6, 8), k, np.uint16))
    il_apply._zip_well_folders(folder, filename_schema=SCHEMA, filename_sep=SEP)
    (folder / "B01").mkdir()
    for k in (0, 1):
        tifffile.imwrite(folder / "B01" / f"exp_GFP_B01_f0_t0_z{k}.tif", np.full((6, 8), k, np.uint16))
    with pytest.raises(ValueError, match="already zipped number their planes from 1"):
        il_apply._zip_well_folders(folder, filename_schema=SCHEMA, filename_sep=SEP)
    assert len(list((folder / "B01").glob("*.tif"))) == 2 and not (folder / "B01.zip").exists()


def test_channels_numbered_differently_are_refused_naming_them(tmp_path):
    folder = tmp_path / "loose"
    folder.mkdir()
    for k in (0, 1):
        tifffile.imwrite(folder / f"exp_GFP_A01_f0_t0_z{k}.tif", np.zeros((6, 8), np.uint16))
    for k in (1, 2):
        tifffile.imwrite(folder / f"exp_DAPI_A01_f0_t0_z{k}.tif", np.zeros((6, 8), np.uint16))
    sentence = ("Channel GFP numbers its planes from 0 but DAPI from 1. "
                "Rename the files so that one run numbers its planes one way.")
    assert ilc.scan_folder(folder, filename_schema=SCHEMA, filename_sep=SEP).problem() == sentence
    with pytest.raises(ValueError) as caught:
        il_apply.convert_to_new_destination(folder, tmp_path / "dest", filename_schema=SCHEMA, filename_sep=SEP)
    assert str(caught.value) == sentence
    assert not list((tmp_path / "dest").rglob("*.zip"))


def test_a_single_plane_channel_does_not_vote_on_the_numbering(tmp_path):
    """GFP z0..z3 beside a brightfield image taken once and named z1: accepted, GFP numbered from 0, BF written as it is."""
    folder = tmp_path / "loose"
    folder.mkdir()
    for k in range(4):
        tifffile.imwrite(folder / f"exp_GFP_A01_f0_t0_z{k}.tif", np.full((6, 8), 10 + k, np.uint16))
    bf = folder / "exp_BF_A01_f0_t0_z1.tif"
    tifffile.imwrite(bf, np.full((6, 8), 77, np.uint16))
    preview = ilc.scan_folder(folder, filename_schema=SCHEMA, filename_sep=SEP)
    assert preview.problem() == "" and preview.plane_base == 0
    summary = il_apply.convert_to_new_destination(
        folder, tmp_path / "dest", filename_schema=SCHEMA, filename_sep=SEP)
    archive = tmp_path / "dest" / "in" / "A01.zip"
    assert _read_indices(archive, "exp_GFP_A01_f0_t0.tif") == [0, 1, 2, 3]
    with zipfile.ZipFile(archive) as zf:
        assert zf.read("exp_BF_A01_f0_t0.tif") == bf.read_bytes()
    assert "Planes numbered from 0." in summary


def test_the_refusal_names_the_file_the_preview_names_whatever_order_the_disk_lists(tmp_path, monkeypatch):
    """The disk's listing order is the filesystem's choice (on CI it listed B01 first); the convert's refusal must
    still name the file the preview names, A01, not whichever multi-page file the listing happened to reach first."""
    folder = tmp_path / "z_loose"
    _write_multipage(folder, with_z_token=True)
    grouped = il_apply.group_files_by_well_counting

    def backwards(*args, **kwargs):
        by_well, unreadable = grouped(*args, **kwargs)
        return {w: list(reversed(f)) for w, f in reversed(list(by_well.items()))}, unreadable

    monkeypatch.setattr(il_apply, "group_files_by_well_counting", backwards)
    preview = ilc.scan_folder(folder, filename_schema=SCHEMA, filename_sep=SEP, probe_pages=True)
    with pytest.raises(ValueError) as caught:
        il_apply.convert_to_new_destination(
            folder, tmp_path / "refused", filename_schema=SCHEMA, filename_sep=SEP, workers=1)
    assert str(caught.value) == preview.problem()
    assert str(caught.value).startswith("exp_GFP_A01_f0_t0_z1.tif already holds 11 planes")
