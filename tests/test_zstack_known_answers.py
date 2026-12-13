"""A run of the rendered plate (``tests/fixtures/zstack_plate.py``) at every Z handling measures what the plate's
answers say, nucleus by nucleus.

The plate is two wells of two fields, two timepoints, three channels (DAPI and GFP of five planes, BF of three), and
every nucleus's GFP is ``g_cell * f(k)`` on plane *k*, so page 0, the plane asked for, the maximum, the mean and the
best-focus plane give five different numbers (§8 Q11).  The run is the real pipeline: the real group function, the real
classical segmenter and the auto-threshold pass, with the flags the fixture names (``RUN_FLAGS``) so that the measured
intensity is the raw one.  Each nucleus is found by its centroid, never by its position in the CSV.
"""
from __future__ import annotations

import csv
import io
import json

import pytest

from tests._zstack_oracle import csv_text, field_records, run_plate
from tests.fixtures import zstack_plate as plate

DEPTH = 5
CASES = {
    "page0": ((), "page0"),
    "max": (("--z_handling", "max"), "max"),
    "mean": (("--z_handling", "mean"), "mean"),
    "best_focus": (("--z_handling", "best_focus"), "best_focus"),
    "plane": (("--z_handling", "plane", "--z_plane_index", str(plate.PLANE_INDEX)), "plane"),
}


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    return plate.render_plate(tmp_path_factory.mktemp("zstack_plate"))


def _run(monkeypatch, rendered, tmp_path, flags):
    return run_plate(monkeypatch, rendered.root / "in", tmp_path / "out", fluor=("GFP", "BF"),
                     extra=(*plate.RUN_FLAGS, "--phase_token", "BF", *flags))


def _rows(out, well):
    return list(csv.DictReader(io.StringIO(csv_text(out, well))))


def _nucleus_at(field, row):
    """The plate's nucleus whose centre the CSV row's centroid is on, or ``None`` when it is on none (within 3 px)."""
    y, x = float(row["shape_centroid_row"]), float(row["shape_centroid_col"])
    near = [n for n in field.nuclei if abs(n.centre[0] - y) <= 3 and abs(n.centre[1] - x) <= 3]
    return near[0] if len(near) == 1 else None


@pytest.mark.parametrize("case", sorted(CASES))
def test_every_nucleus_measures_the_answer(case, rendered, tmp_path, monkeypatch):
    flags, handling = CASES[case]
    out = _run(monkeypatch, rendered, tmp_path, flags)
    for well in rendered.wells:
        rows = _rows(out, well)
        assert len(rows) == 4 * rendered.fovs * rendered.timepoints, f"{well}: {len(rows)} cells measured"
        seen = set()
        for row in rows:
            field = rendered.field(well, int(row["fov"][1:]), int(row["timepoint"][1:]))
            nucleus = _nucleus_at(field, row)
            assert nucleus is not None, f"{well} {row['fov']} {row['timepoint']}: a cell at ({row['shape_centroid_row']}, {row['shape_centroid_col']}) is on no nucleus"
            assert (well, row["fov"], row["timepoint"], nucleus.centre) not in seen
            seen.add((well, row["fov"], row["timepoint"], nucleus.centre))
            want = field.gfp_means(handling)[field.nuclei.index(nucleus)]
            got = float(row["gfp_mean_intensity"])
            assert plate.close(got, want), (
                f"{well} {row['fov']} {row['timepoint']} nucleus at {nucleus.centre} under {case}: GFP mean {got:.1f} "
                f"= {got / nucleus.g_cell:.3f} g, expected {want:.1f} = {want / nucleus.g_cell:.3f} g (g = {nucleus.g_cell})")
        assert len(seen) == len(rows)


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_record_says_which_planes_were_measured(case, rendered, tmp_path, monkeypatch):
    flags, handling = CASES[case]
    out = _run(monkeypatch, rendered, tmp_path, flags)
    z = json.loads((out / "pipeline_info.json").read_text())["z"]
    assert z["planes_total"] == DEPTH
    if handling == "page0":
        assert (z["handling"], z["plane_indices"], z["page0_wells"]) == (None, [0], list(rendered.wells))
    else:
        assert (z["handling"], z["page0_wells"]) == (handling, [])
        assert z["plane_indices"] == ([plate.PLANE_INDEX] if handling == "plane" else list(range(DEPTH)))
    for well in rendered.wells:
        for record in field_records(out, well):
            field = rendered.field(well, int(record["fov"][1:]), int(record["timepoint"][1:]))
            if handling == "page0":
                assert "z_planes" not in record and "best_focus_plane_index" not in record
                continue
            assert record["z_planes"] == DEPTH
            # The phase channel (BF, three planes) takes its own plane under every handling but `plane` (§8 Q9).
            assert record["phase_plane_index"] == (plate.PLANE_INDEX if handling == "plane" else field.bf_plane)
            if handling == "best_focus":
                assert record["best_focus_plane_index"] == field.best_focus_index
            else:
                assert "best_focus_plane_index" not in record


def test_best_focus_is_chosen_per_field_and_timepoint_and_half_the_fields_are_on_the_last_plane(
        rendered, tmp_path, monkeypatch):
    out = _run(monkeypatch, rendered, tmp_path, CASES["best_focus"][0])
    chosen = {}
    edge = 0
    for well in rendered.wells:
        for record in field_records(out, well):
            chosen[(well, record["fov"], record["timepoint"])] = record["best_focus_plane_index"]
            edge += bool(record["best_focus_edge"])
    # A well-wide plane would be one number per well; the plate's fields differ within a well and between timepoints.
    for well in rendered.wells:
        assert len({v for (w, _f, _t), v in chosen.items() if w == well}) == 2
    assert sorted(chosen.values()) == [3, 3, 3, 3, 4, 4, 4, 4]
    assert edge == 4
