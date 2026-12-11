"""Subset refuses to cut Z-planes from an analysed dataset, and says how the results were measured (I11b)."""

from __future__ import annotations

import pytest

from datasets.subset import subset_compute as sc
from tests.fixtures.dataset_builder import build_dataset

_TAIL = " Planes cannot be removed from under them. Subset the unanalysed dataset, or re-run after cutting."


def _z(**kw):
    base = {"handling": "max", "planes_total": 11, "plane_indices": [], "plane_index": None, "range_index": None,
            "step_every": 1, "z_step_um": 0.5, "volume_method": None, "smfish_filter_z": None, "fallbacks": [],
            "page0_wells": []}
    base.update(kw)
    return base


# (id, the dataset's ``z`` block or None for no block, the sentence's "measured ..." part)
CASES = [
    ("max", _z(range_index=[0, 10]), "on a max projection of planes 1 to 11"),
    ("mean", _z(handling="mean", range_index=[2, 8]), "on a mean projection of planes 3 to 9"),
    ("best_focus", _z(handling="best_focus"), "on the best-focus plane of planes 1 to 11"),
    ("plane", _z(handling="plane", plane_index=2), "on plane 3"),
    ("volume", _z(handling="volume"), "as a whole volume"),
    ("stepped", _z(range_index=[0, 10], step_every=2), "on a max projection of planes 1 to 11, every 2nd"),
    ("page0", {"handling": None, "page0_wells": ["A01"]}, "on the first plane of each stack (earlier version)"),
    ("plane_unnumbered", {"handling": "plane"}, "on one plane"),
    ("max_no_range", {"handling": "max", "planes_total": None}, "on a max projection of all planes"),
    ("unknown", _z(handling="planes"), "on a Z setting this version does not name"),
    ("page0_mixed", _z(range_index=[0, 10], page0_wells=["A01", "B02"]),
     "on a max projection of planes 1 to 11, with 2 wells (A01, B02) still measured on the first plane of each stack"),
    ("legacy", {"handling": None}, "on one plane per image"),
    ("no_block", None, "on one plane per image"),
]


def _analysed(root, z):
    extra = {} if z is None else {"z": z}
    return build_dataset(root, wells=["A01", "B02"], timepoints=["0h", "24h"], fovs=("F001", "F002"),
                         info_extra=extra)


@pytest.mark.parametrize("z, measured", [(c[1], c[2]) for c in CASES], ids=[c[0] for c in CASES])
def test_cutting_planes_from_an_analysed_dataset_is_refused(tmp_path, z, measured):
    src = tmp_path / "src"
    _analysed(src, z)
    filt = sc.SubsetFilter(plane_indices=frozenset({0, 1}))
    with pytest.raises(sc.SubsetError) as err:
        sc.build_subset_plan(src, tmp_path / "dest", filt)
    assert str(err.value) == f"These results were measured {measured}." + _TAIL
    assert not (tmp_path / "dest").exists()


def test_other_cuts_are_unaffected(tmp_path):
    src = tmp_path / "src"
    _analysed(src, _z(range_index=[0, 10]))
    plan = sc.build_subset_plan(src, tmp_path / "dest",
                                sc.SubsetFilter(wells=frozenset({"A01"}), plane_indices=None))
    assert plan.wells_kept == ("A01",)
    assert not plan.raw


def test_the_raw_path_is_not_refused(tmp_path):
    from tests.test_zstack_subset_raw import _raw  # noqa: PLC0415

    src = _raw(tmp_path / "raw")
    plan = sc.build_subset_plan(src, tmp_path / "dest", sc.SubsetFilter(plane_indices=frozenset({0, 2})))
    assert plan.raw
    assert plan.filt.plane_indices == frozenset({0, 2})
