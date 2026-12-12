"""The oracle: a kept stack run with ``--z_handling max`` measures what the same plate projected at import measures.

Each synthetic source (ND2, CZI, OME-TIFF) is converted twice, once keeping every plane and once projecting at import;
the first is run with ``--z_handling max`` and the second with no Z flag, through the real per-group function, the real
classical segmenter and the real auto-threshold pass.  The comparison is of the whole decompressed per-well CSV and of
every ``_labels`` and ``_tophat`` member, byte for byte; of the field-quality records, whole, once the three keys a Z
handling adds are taken out (:data:`tests._zstack_oracle.KEYS_A_HANDLING_ADDS`); and, so that the comparison can fail, a
third run of the kept plate with no Z flag (page 0) must *differ*.  The phase channel is the one place a kept run is
meant to differ from a projected one (§8 Q9), and has a test of its own.
"""
from __future__ import annotations

import csv
import io

import pytest

from tests._zstack_oracle import (
    KEYS_A_HANDLING_ADDS, WELLS, convert, csv_text, field_records, first_difference, focus_plane, label_members,
    run_plate, write_czi_source, write_source, without_handling_keys,
)

DEPTH = 5


def _skip_without_reader(kind):
    if kind == "nd2":
        pytest.importorskip("nd2")


def _both(kind, tmp_path, monkeypatch, *, source=None, channels=("DAPI", "GFP"), fluor=("GFP",), extra=()):
    """Convert one source twice and run the kept plate with ``max`` and the projected plate with no flag."""
    _skip_without_reader(kind)
    src = source or write_source(kind, monkeypatch, tmp_path / f"source.{kind}", channels=channels, depth=DEPTH)
    for mode in ("kept", "max_projection"):
        convert(kind, src, tmp_path / mode / "in", z_import=mode)
    kept = run_plate(monkeypatch, tmp_path / "kept" / "in", tmp_path / "kept" / "out", fluor=fluor,
                     extra=("--z_handling", "max", *extra))
    projected = run_plate(monkeypatch, tmp_path / "max_projection" / "in", tmp_path / "max_projection" / "out",
                          fluor=fluor, extra=extra)
    return kept, projected


def _assert_same_plate(kept, projected, wells):
    for well in wells:
        a, b = csv_text(kept, well), csv_text(projected, well)
        assert len(a.splitlines()) > 4, f"{well}: the plate measured no cells, so there is nothing to compare"
        assert a == b, f"{well}: the per-well CSVs differ: {first_difference(a, b)}"
        for marker in ("_labels", "_tophat"):
            left, right = label_members(kept, well, marker=marker), label_members(projected, well, marker=marker)
            assert left and sorted(left) == sorted(right), f"{well}: the {marker} members are not the same set"
            for name in left:
                assert left[name] == right[name], f"{well}: {name} differs between the kept and the projected run"
        kept_fields, projected_fields = field_records(kept, well), field_records(projected, well)
        assert [without_handling_keys(r) for r in kept_fields] == projected_fields, (
            f"{well}: the field-quality records differ beyond {KEYS_A_HANDLING_ADDS}")


@pytest.mark.parametrize("kind", ["nd2", "czi", "ome"])
def test_kept_max_equals_projected(kind, tmp_path, monkeypatch):
    kept, projected = _both(kind, tmp_path, monkeypatch)
    _assert_same_plate(kept, projected, WELLS[kind])
    for well in WELLS[kind]:
        # The kept run did record that it reduced a stack, and the projected run (no handling) did not: the keys the
        # comparison drops are really there to be dropped.
        assert {r["z_planes"] for r in field_records(kept, well)} == {DEPTH}
        assert all("z_planes" not in r for r in field_records(projected, well))
    # And the answer is not page 0: the same kept plate with no Z flag reads page 0 and measures something else.
    page0 = run_plate(monkeypatch, tmp_path / "kept" / "in", tmp_path / "page0" / "out")
    well = WELLS[kind][0]
    assert csv_text(page0, well) != csv_text(projected, well)


def test_ragged_czi_channels_agree_too(tmp_path, monkeypatch):
    """A CZI whose GFP holds five planes and DAPI three: each channel is reduced over its own planes."""
    source = write_czi_source(tmp_path / "ragged.czi", depths={"DAPI": 3, "GFP": 5})
    kept, projected = _both("czi", tmp_path, monkeypatch, source=source)
    _assert_same_plate(kept, projected, WELLS["czi"])
    assert {r["z_planes"] for r in field_records(kept, "A01")} == {3}      # the segmentation channel's depth


def test_a_phase_channel_does_not_follow_max(tmp_path, monkeypatch):
    """§8 Q9: under ``max`` a phase channel takes its own best-focus plane, so a kept run measures it differently."""
    pytest.importorskip("nd2")
    kept, projected = _both("nd2", tmp_path, monkeypatch, channels=("DAPI", "GFP", "BF"), fluor=("GFP", "BF"),
                            extra=("--phase_token", "BF"))
    a, b = csv_text(kept, "B02"), csv_text(projected, "B02")
    rows_kept, rows_projected = (list(csv.DictReader(io.StringIO(text))) for text in (a, b))
    assert len(rows_kept) == len(rows_projected) > 4
    bf_columns = [c for c in rows_kept[0] if c.startswith("bf_")]
    assert bf_columns
    for rk, rp in zip(rows_kept, rows_projected):
        assert {c: v for c, v in rk.items() if c not in bf_columns} == {c: v for c, v in rp.items() if c not in bf_columns}
        assert rk["bf_mean_intensity"] != rp["bf_mean_intensity"], (
            f"{rk['filename']} cell {rk['nucleus_id']}: the phase channel was projected like the others")
    # The kept run names the plane it took, field by field, the plane the BF stack is sharp at.
    fields = field_records(kept, "B02")
    assert [(r["fov"], r["timepoint"], r["phase_plane_index"]) for r in fields] == [
        (f"f{pos}", f"t{t}", focus_plane(pos, t, DEPTH)) for pos in range(2) for t in range(2)]
    assert all("phase_plane_index" not in r for r in field_records(projected, "B02"))
