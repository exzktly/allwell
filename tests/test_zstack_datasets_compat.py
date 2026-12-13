"""Combining datasets measured with different Z handling is refused in the user's words; Validate states the Z record.

``z_measurement`` is the key two analysed results must share. It is derived from the sidecar's ``z`` block and is
*not* the block: a range, a stride or a depth that differs narrows a measurement without changing what it is, and
those are joined (warned about by Concatenate and Merge Plates, not refused here). Every dataset below is a real
folder on disk, so what is asserted is what the tools read.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import numpy as np
import pytest

from datasets.concatenate import concatenate_compute as cc
from datasets.core import dataset_paths as dp
from datasets.core.containers import copy_container_members
from datasets.merge_plates import merge_plates_compute as mpc
from datasets.subset.apply import execute_plan
from datasets.subset.subset_compute import SubsetFilter, build_subset_plan
from datasets.validate import validate_compute as vc
from pipeline import zstack
from pipeline.converter_record import TileSource, build_record
from tests.fixtures.dataset_builder import build_dataset
from util.acquisition_record import write_record


def _z(handling="max", *, plane_index=None, indices=None, volume_method=None, page0=(), total=11, step=0.5):
    """A ``z`` block as P3 writes it (every key of §10.1's block)."""
    if indices is None:
        indices = list(range(total)) if handling in ("max", "mean", "best_focus", "volume") else []
    return {
        "handling": handling, "planes_total": total, "plane_indices": indices, "plane_index": plane_index,
        "range_index": None, "step_every": 1, "z_step_um": step, "volume_method": volume_method,
        "smfish_filter_z": None, "fallbacks": [], "page0_wells": list(page0),
    }


def _refusal(info1, info2) -> str:
    with pytest.raises(cc.ConcatError) as caught:
        cc.check_compatible(info1, info2)
    return str(caught.value)


def test_the_same_handling_with_different_ranges_is_compatible():
    wide = {"z": _z("max", indices=list(range(0, 11)), total=11)}
    narrow = {"z": _z("max", indices=list(range(0, 9)), total=11) | {"range_index": [0, 8], "step_every": 2}}
    cc.check_compatible(wide, narrow)                                    # no raise
    assert "z" not in dp.COMPAT_KEYS                                     # the block itself is not compared
    assert dp.z_measurement(wide) == dp.z_measurement(narrow) == ("max",)


def test_different_handling_is_refused_in_the_users_words():
    message = _refusal({"z": _z("max")}, {"z": _z("mean")})
    assert message == ("These datasets were measured differently: Dataset 1 on max projection, "
                       "Dataset 2 on mean projection. Re-run one so they match.")


def test_plane_differs_by_index():
    cc.check_compatible({"z": _z("plane", plane_index=2)}, {"z": _z("plane", plane_index=2)})
    try:
        cc.check_compatible({"z": _z("plane", plane_index=2)}, {"z": _z("plane", plane_index=3)})
    except cc.ConcatError as refused:
        assert "Dataset 1 on plane 3, Dataset 2 on plane 4" in str(refused)
    else:
        raise AssertionError("plane 3 and plane 4 were joined")


def test_volume_methods_and_the_other_phrases_read_in_words():
    assert dp.z_measurement_phrase(dp.z_measurement({"z": _z("volume", volume_method="3d")})) == "whole volume (3-D)"
    assert dp.z_measurement_phrase(dp.z_measurement({"z": _z("volume", volume_method="linked")})) == (
        "whole volume (linked planes)")
    assert dp.z_measurement_phrase(dp.z_measurement({"z": _z("best_focus")})) == "best-focus plane"
    message = _refusal({"z": _z("volume", volume_method="3d")}, {"z": _z("volume", volume_method="linked")})
    assert "Dataset 1 on whole volume (3-D), Dataset 2 on whole volume (linked planes)" in message


def test_an_old_dataset_against_a_new_two_d_one_is_compatible():
    cc.check_compatible({}, {"z": {"handling": None}})
    cc.check_compatible({}, {"z": _z(None, page0=[], total=None)})
    assert dp.z_measurement({}) == dp.z_measurement({"z": {"handling": None}}) == ("none",)


def test_page0_is_refused_against_max():
    message = _refusal({"z": _z(None, page0=["A01"])}, {"z": _z("max")})
    assert message == ("These datasets were measured differently: Dataset 1 on the first plane of each stack "
                       "(earlier version), Dataset 2 on max projection. Re-run one so they match.")


def test_a_plate_with_some_page_zero_wells_joins_only_the_same_handling_and_leftovers():
    mixed_max_a = {"z": _z("max", page0=["A01"])}
    mixed_max_c = {"z": _z("max", page0=["C05"])}
    cc.check_compatible(mixed_max_a, mixed_max_c)            # the same handling, a different leftover well: joined
    assert dp.z_measurement(mixed_max_a) == ("page0", "max")

    # A different handling, both with page-0 leftovers.
    message = _refusal(mixed_max_a, {"z": _z("mean", page0=["C05"])})
    assert message == ("These datasets were measured differently: Dataset 1 on max projection, with 1 well (A01) "
                       "still measured on the first plane of each stack, Dataset 2 on mean projection, with 1 well "
                       "(C05) still measured on the first plane of each stack. Re-run one so they match.")
    # A plate with a handling and one page-0 well, against a plate every well of which is read at page 0.
    pure_page0 = {"z": _z(None, page0=["A01", "B02"])}
    message = _refusal(mixed_max_a, pure_page0)
    assert message == ("These datasets were measured differently: Dataset 1 on max projection, with 1 well (A01) "
                       "still measured on the first plane of each stack, Dataset 2 on the first plane of each stack "
                       "(earlier version). Re-run one so they match.")
    # And against a pure max plate: refused, with the truth about Dataset 1 and not "the first plane" alone.
    message = _refusal(mixed_max_a, {"z": _z("max")})
    assert message == ("These datasets were measured differently: Dataset 1 on max projection, with 1 well (A01) "
                       "still measured on the first plane of each stack, Dataset 2 on max projection. "
                       "Re-run one so they match.")


def test_the_mixed_phrase_names_every_well():
    info = {"z": _z("best_focus", page0=["A01", "B02"])}
    assert dp.z_measurement_description(info) == ("best-focus plane, with 2 wells (A01, B02) "
                                                  "still measured on the first plane of each stack")


def test_a_key_difference_and_a_z_difference_are_both_reported():
    message = _refusal({"nuclear_token": "nir", "z": _z("max")}, {"nuclear_token": "gfp", "z": _z("mean")})
    assert "nuclear_token: dataset 1 = 'nir', dataset 2 = 'gfp'" in message
    assert message.endswith("These datasets were measured differently: Dataset 1 on max projection, "
                            "Dataset 2 on mean projection. Re-run one so they match.")


def test_a_projected_dataset_is_refused_against_one_with_no_z_record():
    """A two-dimensional plate and a max projection are different measurements, and the key says so."""
    message = _refusal({}, {"z": _z("max")})
    assert "Dataset 1 on one plane per image, Dataset 2 on max projection" in message


def test_concatenate_and_merge_both_refuse(tmp_path):
    """Two analysed datasets whose sidecars differ only in the ``z`` block, so the refusal can come from nothing else."""
    for name, z in (("d1", _z("max")), ("d2", _z("mean"))):
        build_dataset(tmp_path / name, wells=["A01"], timepoints=["0h", "24h"], info_extra={"z": z})
    with pytest.raises(cc.ConcatError, match="measured differently: Dataset 1 on max projection, Dataset 2 on mean"):
        cc.build_merge_plan(tmp_path / "d1", tmp_path / "d2", tmp_path / "dest")

    for name, z in (("m1", _z("max")), ("m2", _z("mean"))):
        build_dataset(tmp_path / name, wells=["A01" if name == "m1" else "B02"], timepoints=["0h"], info_extra={"z": z})
    with pytest.raises(mpc.MergePlatesError, match="measured differently: Dataset 1 on max projection, Dataset 2 on mean"):
        mpc.build_plate_merge_plan(tmp_path / "m1", tmp_path / "m2", tmp_path / "mdest")

    # The same pair with the same handling joins: the refusal above came from the handling and nothing else.
    for name, well in (("s1", "A01"), ("s2", "B02")):
        build_dataset(tmp_path / name, wells=[well], timepoints=["0h"], info_extra={"z": _z("max")})
    assert mpc.build_plate_merge_plan(tmp_path / "s1", tmp_path / "s2", tmp_path / "sdest") is not None


# ── Validate ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _validated(tmp_path, *, record_tiles=None, z=None, wells=("A01",)):
    build_dataset(tmp_path, wells=list(wells), timepoints=["0h"], info_extra={"z": z} if z else None)
    if record_tiles is not None:
        write_record(tmp_path, build_record("plate.nd2", {(w, "F001", "0h"): record_tiles for w in wells}))
    return [f for f in vc.build_report(tmp_path).findings if f.code == "z_record"]


def test_validate_states_the_z_record(tmp_path):
    found = _validated(tmp_path, record_tiles=TileSource((1.0, 2.0), (0.5, 0.5), (4, 4), 0.5, 11, "kept"),
                       z=_z("max", total=11))
    assert [(f.severity, f.message) for f in found] == [
        ("info", "Z: 11 Z-planes kept at import, 0.5 µm apart; measured on max projection of planes 1 to 11.")]


def test_validate_names_the_planes_by_number_and_the_handling(tmp_path):
    found = _validated(tmp_path, z=_z("best_focus", indices=[2, 4, 6, 8], total=11))
    assert [f.message for f in found] == ["Z: measured on best-focus plane of planes 3, 5, 7, 9."]


def test_validate_says_nothing_about_a_plate_with_no_z_record(tmp_path):
    assert _validated(tmp_path) == []
    assert _validated(tmp_path / "again", z={"handling": None}) == []


def test_validate_states_a_projection_at_import_and_page_zero_wells(tmp_path):
    found = _validated(tmp_path, record_tiles=TileSource((1.0, 2.0), (0.5, 0.5), (4, 4), None, 3, "max_projection"),
                       z=_z(None, page0=["A01"], total=3))
    assert [f.message for f in found] == [
        "Z: 3 Z-planes projected at import; measured on the first plane of each stack (earlier version)."]


def test_validate_states_the_depth_of_each_channel_when_they_differ(tmp_path):
    build_dataset(tmp_path, wells=["A01"], timepoints=["0h"], info_extra={"z": _z("max", total=11)})
    record = build_record("plate.czi", {("A01", "F001", "0h"): TileSource((1.0, 2.0), (0.5, 0.5), (4, 4), 0.5, 11, "kept")})
    for metadata in record["timepoints"].values():          # what the CZI converter writes when channels differ
        metadata["z_planes_by_channel"] = {"GFP": 11, "BF": 1}
    write_record(tmp_path, record)
    found = [f for f in vc.build_report(tmp_path).findings if f.code == "z_record"]
    assert [f.message for f in found] == [
        "Z: 11 Z-planes kept at import (GFP 11 Z-planes, BF 1 Z-plane), 0.5 µm apart; measured on max projection of planes 1 to 11."]


def test_validate_names_the_page_zero_wells_of_a_mixed_plate(tmp_path):
    found = _validated(tmp_path, z=_z("max", page0=["A01"], total=3))
    assert [f.message for f in found] == [
        "Z: measured on max projection of planes 1 to 3, with 1 well (A01) still measured on the first plane of each stack."]


def test_validate_keeps_the_plane_range_of_a_mixed_plate(tmp_path):
    found = _validated(tmp_path, z=_z("max", page0=["A01"], indices=[2, 3, 4], total=11))
    assert [f.message for f in found] == [
        "Z: measured on max projection of planes 3 to 5, with 1 well (A01) still measured on the first plane of each stack."]


def test_a_long_list_of_page_zero_wells_is_cut_to_eight_and_a_count():
    wells = [f"A{n:02d}" for n in range(1, 11)]
    assert dp.z_measurement_description({"z": _z("max", page0=wells)}) == (
        "max projection, with 10 wells (A01, A02, A03, A04, A05, A06, A07, A08 and 2 more) "
        "still measured on the first plane of each stack")


# ── Subset ───────────────────────────────────────────────────────────────────────────────────────────────────────
DEPTH = 5
GFP = "E_GFP_{well}_f0_0h.tif"
BF = "E_BF_{well}_f0_0h.tif"


def _stack_bytes(seed: int) -> bytes:
    out = io.BytesIO()
    zstack.write_stack(out, np.stack([np.full((6, 5), 100 * seed + k, np.uint16) for k in range(DEPTH)]), z_step_um=0.3)
    return out.getvalue()


def _raw_stacks(root: Path, wells=("A01", "B02")) -> dict[str, dict[str, bytes]]:
    """A raw dataset whose members are five-plane stacks, each different; returns the bytes written."""
    (root / "in").mkdir(parents=True)
    written: dict[str, dict[str, bytes]] = {}
    for n, well in enumerate(wells):
        members = {GFP.format(well=well): _stack_bytes(n + 1), BF.format(well=well): _stack_bytes(n + 5)}
        with zipfile.ZipFile(root / "in" / f"{well}.zip", "w", zipfile.ZIP_STORED) as archive:
            for name, data in members.items():
                archive.writestr(name, data)
        written[well] = members
    tiles = {(w, "f0", "0h"): TileSource((1.0, 2.0), (0.5, 0.5), (6, 5), 0.3, DEPTH, "kept") for w in wells}
    write_record(root, build_record("plate.nd2", tiles))
    return written


def _members(root: Path, well: str) -> dict[str, bytes]:
    with zipfile.ZipFile(root / "in" / f"{well}.zip") as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_subset_copies_a_stack_member_intact(tmp_path, monkeypatch):
    """Through the tool: by wells, then by channels. A kept member is the source member's bytes, page for page."""
    calls: list[int] = []
    real = copy_container_members

    def spy(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr("datasets.subset.apply_raw.copy_container_members", spy, raising=True)
    src = tmp_path / "src"
    written = _raw_stacks(src)

    by_wells = tmp_path / "by_wells"
    execute_plan(build_subset_plan(src, by_wells, SubsetFilter(wells=frozenset({"B02"}))))
    assert not (by_wells / "in" / "A01.zip").exists()
    assert _members(by_wells, "B02") == written["B02"]

    by_channel = tmp_path / "by_channel"
    execute_plan(build_subset_plan(src, by_channel, SubsetFilter(channels=frozenset({"GFP"}))))
    for well in ("A01", "B02"):
        assert _members(by_channel, well) == {GFP.format(well=well): written[well][GFP.format(well=well)]}
        assert zstack.page_count(_members(by_channel, well)[GFP.format(well=well)]) == DEPTH
    assert calls, "Subset did not copy through copy_container_members"
