"""The (well, timepoint) task body on rendered tiles, against the array that was drawn."""

import json
import math
from pathlib import Path

import numpy as np
import pytest

from pipeline import nanowell_measure as nm
from pipeline import nanowell_run as nr
from tests._nanowell_run_fixture import (
    build_well, paint_cell, record_for, threshold_segmenter,
)
from tests._located_once import located_once  # noqa: F401  (autouse: one detection per distinct input)

SETTINGS = nr.NanowellSettings("100um")


@pytest.fixture(scope="module")
def well():
    rendered, record = build_well()
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    return rendered, record, located


def test_a_complete_grid_is_located_and_every_detected_site_gets_the_address_it_was_drawn_with(well):
    rendered, _, located = well
    assert located.status == nr.OK and located.origin_method == "fiducial"
    truth = {tuple(map(float, s)): a for s, a in zip(rendered.sites_um, rendered.array.addresses)}
    sites = np.array(list(truth))
    wrong = unaddressed = 0
    for point, entry in zip(located.detected_common, located.indexed):
        nearest = tuple(sites[np.argmin(np.linalg.norm(sites - point, axis=1))])
        if entry.q is None:
            unaddressed += 1
        elif (entry.q, entry.r) != truth[nearest]:
            wrong += 1
    assert wrong == 0 and unaddressed <= 0.02 * len(located.indexed)
    assert located.grid["status"] == nr.OK and len(located.grid["tiles"]) == 4


def test_a_missing_tile_is_an_incomplete_grid_and_nothing_is_processed():
    rendered, _ = build_well()
    record = record_for(rendered, drop=("F3",))
    images = {k: v for k, v in rendered.images.items() if k != "F3"}
    located = nr.locate_timepoint("T0", record, "A01", images, SETTINGS)
    assert located.status == nr.INCOMPLETE_GRID and "F3" not in located.positions or located.status == nr.BAD_GRID
    assert located.fit is None and located.indexed == ()


def test_a_tile_in_the_record_without_an_image_is_named():
    rendered, record = build_well()
    images = {k: v for k, v in rendered.images.items() if k != "F2"}
    located = nr.locate_timepoint("T0", record, "A01", images, SETTINGS)
    assert located.status == nr.NO_IMAGES and "F2" in located.reason


def test_a_timepoint_the_record_does_not_hold_has_a_status_not_an_exception(well):
    rendered, record, _ = well
    located = nr.locate_timepoint("T9", record, "A01", rendered.images, SETTINGS)
    assert located.status == nr.NO_RECORD


def test_the_wrong_plate_format_is_measured_and_named(well):
    """A 100 um plate run as the 50 um format: the plate's own diameter is measured and used, and the note names both
    numbers (tracker F2). It was refused as a format mismatch while the format's diameter sized the detection."""
    rendered, record, _ = well
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, nr.NanowellSettings("50um"))
    assert located.status == nr.OK and located.diameter_um == pytest.approx(100.0, rel=0.01)
    assert located.notes == [f"The measured nanowell diameter ({located.diameter_um:.1f} um) disagrees with the 50 um "
                             f"the settings give (by {(located.diameter_um / 50 - 1) * 100:+.0f} %, beyond 25 %): "
                             "nanowells are found, fitted, owned and measured at the measured diameter; check the "
                             "plate format"]


def test_the_wrong_plate_format_is_still_refused_when_no_diameter_can_be_measured(well, monkeypatch):
    rendered, record, _ = well
    monkeypatch.setattr(nr, "MIN_DIAMETER_FITS", 10_000)
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, nr.NanowellSettings("50um"))
    assert located.status in (nr.FORMAT_MISMATCH, nr.NO_LATTICE) and located.indexed == ()


def test_every_roster_site_has_a_row_with_its_address_and_the_cell_painted_into_it_is_counted_once():
    rendered, record = build_well()
    truth = dict(zip(rendered.array.addresses, rendered.sites_um))
    target = (1, 2)
    paint_cell(rendered, truth[target], dx_um=3.0, dy_um=-2.0)
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    measured = nr.measure_timepoint(located, rendered.images, SETTINGS, located.boundary["radius_um"],
                                    segmenter=threshold_segmenter())
    rows = {(r["nw_q"], r["nw_r"]): r for r in measured.sites}
    assert set(truth) <= set(rows)                                       # no drawn site lacks a row
    assert rows[target]["n_cells"] == 1 and rows[target]["state"] == "measured"
    others = [r for a, r in rows.items() if a != target and r["state"] == "empty"]
    assert len(others) > 0.9 * len(truth) and all(r["n_cells"] == 0 for r in others)
    assert len(measured.cells["label"]) == 1
    assert (measured.cells["nw_ring"][0]) == nr.hex_ring(*target)
    assert np.hypot(measured.cells["well_x_um"][0] - truth[target][0], measured.cells["well_y_um"][0] - truth[target][1]) < 10
    assert measured.cells["fov"][0] in {"F0", "F1", "F2", "F3"}
    # Each row says how its site was levelled and how the segmenter saw it: the run's own level, and the one site
    # holding a cell reaching the segmenter at more contrast than any empty one.
    index = measured.sites.index(rows[target])
    assert (rows[target]["level_offset"], rows[target]["level_gain"]) == pytest.approx(measured.levels[index])
    empty_contrasts = [r["segmenter_contrast"] for r in others]
    assert None not in empty_contrasts and rows[target]["segmenter_contrast"] > max(empty_contrasts)
    assert all(r["segmenter_floor"] is not None for r in others)


def test_a_cell_in_the_overlap_of_two_tiles_is_counted_by_one_row_only():
    rendered, record = build_well()
    # A site on the seam between F0 and F1 (x = the second tile's left edge + half the overlap).
    seam_x = rendered.true_left_top_um["F1"][0] + 0.5 * rendered.plan.overlap * rendered.plan.extent_um[0]
    sites = np.asarray(rendered.sites_um)
    pick = int(np.argmin(np.abs(sites[:, 0] - seam_x) + 0.2 * np.abs(sites[:, 1] - rendered.plan.extent_um[1] / 2)))
    paint_cell(rendered, sites[pick])
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    measured = nr.measure_timepoint(located, rendered.images, SETTINGS, located.boundary["radius_um"],
                                    segmenter=threshold_segmenter())
    total = sum(r["n_cells"] for r in measured.sites if r["n_cells"])
    assert total == 1 and len(measured.cells["label"]) == 1


def test_a_nanowell_on_a_seam_is_counted_from_a_blended_crop():
    """A nanowell no single tile holds is counted, not left without a count (it used to be ``n_cells=None``).

    3 % overlap (90 um) is less than a nanowell (100 um) + margin, so the sites on the seam between F0 and F1 cannot
    be owned by either tile. One of them is given a cell: it must be counted once, from a blended crop, with the row
    still flagged ``fused`` and naming a real tile, and every other fused site seen whole must be counted (zero)."""
    rendered, record = build_well(overlap=0.03)
    seam_x = rendered.true_left_top_um["F1"][0] + 0.5 * 0.03 * rendered.plan.extent_um[0]
    sites = np.asarray(rendered.sites_um)
    pick = int(np.argmin(np.abs(sites[:, 0] - seam_x) + 0.2 * np.abs(sites[:, 1] - rendered.plan.extent_um[1] / 2)))
    paint_cell(rendered, sites[pick])
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    measured = nr.measure_timepoint(located, rendered.images, SETTINGS, located.boundary["radius_um"],
                                    segmenter=threshold_segmenter())
    fused = [r for r in measured.sites if r["fused"]]
    assert fused
    painted = min(fused, key=lambda r: math.hypot(r["well_x_um"] - sites[pick][0], r["well_y_um"] - sites[pick][1]))
    assert math.hypot(painted["well_x_um"] - sites[pick][0], painted["well_y_um"] - sites[pick][1]) < 30
    assert painted["n_cells"] == 1 and painted["state"] == "measured"
    assert all(r["owner"] in {"F0", "F1", "F2", "F3"} for r in fused)
    whole = [r for r in fused if r is not painted and r["visible_fraction"] >= 0.99 and r["imaged_fraction"] >= 0.99]
    assert whole and all(r["n_cells"] == 0 and r["state"] == "empty" for r in whole)
    assert sum(r["n_cells"] for r in measured.sites if r["n_cells"]) == 1
    assert len(measured.cells["label"]) == 1 and measured.cells["fov"][0] in {"F0", "F1", "F2", "F3"}


def test_a_cell_counted_on_a_seam_does_not_share_its_identity_with_a_cell_of_the_tile_it_is_reported_under():
    """A seam tile is its own image, so its segmentation numbers its cells from 1 again; its cells are reported under
    the real tile their nanowell's row names. With the seam image's labels kept, a seam cell answered to the same
    ``(fov, nucleus_id)`` as that tile's own cell of the same number — two cells, one identity in Review. Cells are
    painted on the seam and inside the tiles, so both kinds are counted under the same reported tiles."""
    import collections

    rendered, record = build_well(overlap=0.03)
    seam_x = rendered.true_left_top_um["F1"][0] + 0.5 * 0.03 * rendered.plan.extent_um[0]
    sites = np.asarray(rendered.sites_um)
    for i in np.argsort(np.abs(sites[:, 0] - seam_x))[:6]:
        paint_cell(rendered, sites[i])
    for i in range(0, len(sites), 7):
        paint_cell(rendered, sites[i])
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    measured = nr.measure_timepoint(located, rendered.images, SETTINGS, located.boundary["radius_um"],
                                    segmenter=threshold_segmenter())
    keys = collections.Counter(zip(measured.cells["fov"], measured.cells["label"]))
    assert len(keys) > 10 and all(str(f).startswith("F") for f, _label in keys)
    assert {k: n for k, n in keys.items() if n > 1} == {}, "two cells answer to one (fov, nucleus_id)"


def _loader(rendered):
    return lambda tp, tile: rendered.images.get(tile)


def test_a_well_runs_every_timepoint_against_one_shared_roster_and_joins_them_by_address():
    rendered, record = build_well()
    # The same plate imaged again after being taken out and put back: shifted and rotated a little.
    again, again_record = build_well(rotation=9.0, array_shift_um=(120.0, -80.0), seed=2, timepoint="T1")
    record["timepoints"].update(again_record["timepoints"])
    record["tiles"] += again_record["tiles"]
    images = {("T0", t): v for t, v in rendered.images.items()} | {("T1", t): v for t, v in again.images.items()}
    outcome = nr.run_well("A01", record, ["T0", "T1"], lambda tp, tile: images.get((tp, tile)), SETTINGS,
                          segmenter=threshold_segmenter())
    assert [outcome.timepoints[t]["status"] for t in ("T0", "T1")] == ["ok", "ok"]
    rows = {tp: {(r["nw_q"], r["nw_r"]) for r in outcome.sites if r["timepoint"] == tp} for tp in ("T0", "T1")}
    assert rows["T0"] == rows["T1"] and len(rows["T0"]) > 200            # one roster for the well
    truth = set(rendered.array.addresses)
    assert truth <= rows["T0"]
    assert outcome.radius["status"] == "shared" and outcome.radius["radius_um"] > 0
    assert outcome.timepoints["T1"]["consistency"] == "consistent"
    assert all(r["state"] in {"empty", "measured", "occluded", "clipped"} for r in outcome.sites)


def test_an_incomplete_timepoint_keeps_its_status_and_the_others_still_run():
    rendered, record = build_well()
    broken, broken_record = build_well(timepoint="T1")
    broken_record = record_for(broken, timepoint="T1", drop=("F3",))
    record["timepoints"].update(broken_record["timepoints"])
    record["tiles"] += broken_record["tiles"]
    images = {("T0", t): v for t, v in rendered.images.items()} | {("T1", t): v for t, v in broken.images.items()}
    outcome = nr.run_well("A01", record, ["T0", "T1"], lambda tp, tile: images.get((tp, tile)), SETTINGS,
                          segmenter=threshold_segmenter())
    assert outcome.timepoints["T0"]["status"] == "ok"
    assert outcome.timepoints["T1"]["status"] in (nr.INCOMPLETE_GRID, nr.BAD_GRID)
    assert {r["timepoint"] for r in outcome.sites} == {"T0"}


def test_an_unaddressed_timepoint_keeps_its_detected_sites_with_no_address():
    rendered, record = build_well()
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    located.status = nr.UNADDRESSED                                       # as if no origin evidence had held
    measured = nr.measure_timepoint(located, rendered.images, SETTINGS, located.boundary["radius_um"],
                                    segmenter=threshold_segmenter())
    assert measured.sites and all(r["nw_q"] is None and r["nw_r"] is None for r in measured.sites)
    assert any(r["n_cells"] == 0 for r in measured.sites)                   # still measured, just not joinable


def test_a_fixed_radius_decides_the_roster_not_the_timepoints_own_boundary():
    rendered, record = build_well(rows=1, cols=1, tile=(900, 900))
    load = lambda tp, tile: rendered.images.get(tile)           # noqa: E731
    own = nr.run_well("A01", record, ["T0"], load, SETTINGS, segmenter=threshold_segmenter())
    radius = own.radius["radius_um"]
    fixed = nr.run_well("A01", record, ["T0"], load, SETTINGS, segmenter=threshold_segmenter(),
                        fixed_radius_um=0.6 * radius)
    assert fixed.radius["radius_um"] == pytest.approx(0.6 * radius) and fixed.radius["status"] == "shared"
    assert len(fixed.sites) < 0.6 * len(own.sites)                  # ~0.36 of the area
    assert fixed.timepoints["T0"]["radius_deviation_um"] == pytest.approx(radius - 0.6 * radius, rel=0.05)


def _block(ratio, **template):
    return {"status": "ok", "notes": ["kept note"],
            "template": {"source": "own", "n_sites": 10, "candidates": 40, "floor_ratio": ratio, **template}}


def test_drift_is_measured_against_the_earliest_timepoint_in_time_not_the_first_one_measured():
    """The blocks arrive kept-first or measured-first; the earliest is the first in time with a ratio of its own
    (24h fell back to an earlier template and has none). 48h's floor moved threefold: suspect, and noted once
    however often the pass runs."""
    blocks = {"48h": _block(3.0), "72h": _block(1.2), "24h": {"status": "ok", "template": {"source": "earliest"}},
              "0h": _block(1.0)}
    order = ["0h", "24h", "48h", "72h"]
    nr.flag_template_drift(blocks, order)
    nr.flag_template_drift(blocks, order)
    late, fine = blocks["48h"]["template"], blocks["72h"]["template"]
    assert (late["earliest_timepoint"], late["suspect"]) == ("0h", True)
    assert late["drift_vs_earliest"] == pytest.approx(np.log(3.0))
    assert [n for n in blocks["48h"]["notes"] if n.startswith("The empty-nanowell template departs")] == [
        "The empty-nanowell template departs from the earliest timepoint's (0h): its floor against the surround "
        "is 3.00x the earliest's (beyond a factor of two). Cells may now cover most of most nanowells' floor, so the "
        "template may be cell-colored and this timepoint's counts and confluence biased"]
    assert blocks["48h"]["notes"][0] == "kept note"
    assert fine["drift_vs_earliest"] == pytest.approx(np.log(1.2)) and "suspect" not in fine
    assert "drift_vs_earliest" not in blocks["24h"]["template"] and "earliest_timepoint" not in blocks["0h"]["template"]


def test_a_floor_that_darkens_is_flagged_as_well_as_one_that_brightens():
    blocks = {"0h": _block(1.0), "24h": _block(0.4)}
    nr.flag_template_drift(blocks, ["0h", "24h"])
    assert blocks["24h"]["template"]["suspect"] is True


def test_a_template_measured_now_carries_its_floor_ratio_for_later_runs():
    rendered, record = build_well()
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    measured = nr.measure_timepoint(located, rendered.images, SETTINGS, located.boundary["radius_um"],
                                    segmenter=threshold_segmenter())
    assert measured.template["floor_ratio"] == pytest.approx(
        nm.floor_ratio(measured.template["_object"])) and measured.template["floor_ratio"] > 0


def test_a_site_whose_interior_is_off_its_owner_tile_s_image_is_clipped_not_empty():
    """Ownership is decided on the tiles' rectangles in um; the contents are read from image pixels. When the
    image holds less than its rectangle (here F0 cut short by 50 px, 215 um, within the 301 um overlap), the
    sites F0 owns along that edge have under half their interior on the image: a count from what is left is not a count (tracker C15)."""
    rendered, record = build_well()
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    images = dict(rendered.images)
    images["F0"] = images["F0"][:, :-50]
    measured = nr.measure_timepoint(located, images, SETTINGS, located.boundary["radius_um"],
                                    segmenter=threshold_segmenter())
    width_um = images["F0"].shape[1] * located.pixel_size_um
    left = located.positions["F0"][0]
    whole = nr.measure_timepoint(located, rendered.images, SETTINGS, located.boundary["radius_um"],
                                 segmenter=threshold_segmenter())
    before = {(r["nw_q"], r["nw_r"]): r["state"] for r in whole.sites}
    # Sites F0 owns whose centre is now off its image, and which were seen whole before the cut.
    cut = [r for r in measured.sites if r["owner"] == "F0" and r["well_x_um"] - left > width_um
           and before[(r["nw_q"], r["nw_r"])] in ("empty", "measured")]
    assert cut, "no seen F0 site has its centre off the shortened image"
    assert all(r["state"] == "clipped" and r["n_cells"] is None and r["confluence"] is None for r in cut)
    kept = {(r["nw_q"], r["nw_r"]): r["state"] for r in measured.sites
            if r["owner"] == "F0" and r["well_x_um"] - left < width_um - 60}
    assert kept and all(state == before[a] for a, state in kept.items())                # nothing else moved


@pytest.mark.parametrize("true_pitch, px", [(143.0, 3.0), (86.0, 2.15)])
def test_a_50um_array_registers_on_its_lattice_whichever_pitch_it_really_has(true_pitch, px, monkeypatch):
    """The 50 µm format's nominal pitch (143 µm, tracker N25) is a guess at the plate. Seeding the per-tile fits
    with it directly made every tile's fit fail on an 86 µm array (and the old 86 µm seed did the same on a 143 µm
    one), leaving registration with no lattice constraint and saying nothing. The pitch is measured on the tiles
    first, so every tile fits and is placed on the lattice either way."""
    from tests import _nanowell_run_fixture as fx
    from tests._nanowell_synth import TilePlan, render_tiles

    monkeypatch.setattr(fx, "PX", px)
    plan = TilePlan(2, 2, (700, 700), 0.15, px)
    extent = (plan.step_um[0] + plan.extent_um[0], plan.step_um[1] + plan.extent_um[1])
    rendered = render_tiles(plan, pitch_um=true_pitch, diameter_um=50.0, radius_um=0.3 * min(extent),
                            rotation_deg=7.0, noise_sigma=0.05, blur_px=1.0, seed=1)
    located = nr.locate_timepoint("T0", record_for(rendered), "A01", rendered.images, nr.NanowellSettings("50um"))
    grid = located.grid
    assert located.status == nr.OK
    assert (grid["pitch_seed_source"], grid["tile_lattice_fits"]) == ("tiles", [4, 4])
    assert grid["pitch_seed_um"] == pytest.approx(true_pitch, rel=0.03)    # a seed: the fits keep ±20 % of it
    assert located.pitch_um == pytest.approx(true_pitch, rel=0.005)        # the fit's own pitch
    assert [t["source"] for t in grid["tiles"]] == ["lattice"] * 4 and grid["registration_warnings"] == []


def test_a_timepoint_where_no_tile_s_lattice_fits_says_so(monkeypatch):
    rendered, record = build_well()
    monkeypatch.setattr(nr, "working_pitch", lambda *a, **k: (300.0, "nominal"))      # far from the array's 172
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    assert located.grid["tile_lattice_fits"] == [0, 4]
    assert located.grid["registration_warnings"][-1].startswith(
        "No tile's lattice could be fitted (working pitch 300.0 um, nominal): every tile was placed")


def test_a_checkpoint_gives_back_the_timepoint_s_own_template(tmp_path):
    """A resumed run reads its earliest timepoint back from the checkpoint; with the template object kept beside
    it, that timepoint can still be the fallback for a later, crowded one (tracker C16)."""
    from pipeline.nanowell_task import TimepointCheckpoints

    rendered, record = build_well()
    located = nr.locate_timepoint("T0", record, "A01", rendered.images, SETTINGS)
    measured = nr.measure_timepoint(located, rendered.images, SETTINGS, located.boundary["radius_um"],
                                    segmenter=threshold_segmenter())
    checkpoints = TimepointCheckpoints(tmp_path / "staging", "key")
    checkpoints.save("T0", {"k": 1}, measured)
    back = checkpoints.load("T0", {"k": 1}).template["_object"]
    original = measured.template["_object"]
    assert np.array_equal(back.array, original.array)
    assert (back.half, back.source, back.n_sites, back.used) == (original.half, original.source, original.n_sites,
                                                                 original.used)


def test_the_earliest_template_is_the_earliest_timepoint_s_even_when_it_was_not_anchored(monkeypatch):
    """T0's square was not found (unaddressed), T1's was. The run measured anchored timepoints first, so T1's
    template became "the earliest" and T0 was compared with it — the flag on the wrong timepoint. Measured in
    time, the earliest is T0's, and T1 is the one compared."""
    rendered, record = build_well()
    again, again_record = build_well(rotation=9.0, array_shift_um=(120.0, -80.0), seed=2, timepoint="T1")
    record["timepoints"].update(again_record["timepoints"])
    record["tiles"] += again_record["tiles"]
    images = {("T0", t): v for t, v in rendered.images.items()} | {("T1", t): v for t, v in again.images.items()}
    real = nr.locate_timepoint

    def t0_unaddressed(tp, *args, **kwargs):
        located = real(tp, *args, **kwargs)
        if tp == "T0":
            located.status, located.reason, located.indexed = nr.UNADDRESSED, "no square found", ()
            located.grid = dict(located.grid, status=nr.UNADDRESSED)
        return located

    monkeypatch.setattr(nr, "locate_timepoint", t0_unaddressed)
    outcome = nr.run_well("A01", record, ["T0", "T1"], lambda tp, tile: images.get((tp, tile)), SETTINGS,
                          segmenter=threshold_segmenter())
    assert outcome.earliest_template[0] == "T0"
    assert outcome.timepoints["T1"]["template"]["earliest_timepoint"] == "T0"
    assert "earliest_timepoint" not in outcome.timepoints["T0"]["template"]


@pytest.mark.parametrize("rotation_deg, seed", [(7.0, 1), (-11.0, 3), (15.0, 4)])
def test_a_bubble_over_the_central_square_does_not_refuse_the_timepoint_on_orientation(rotation_deg, seed):
    """With the square hidden, the best-scoring site is an ordinary circle whose orientation is noise. The check
    must not run against it: the timepoint is anchored from the array centre instead (roll-up review X21)."""
    from tests import _nanowell_run_fixture as F
    from tests._nanowell_synth import TilePlan, render_tiles

    plan = TilePlan(2, 2, (700, 700), 0.1, F.PX)
    uw, uh = plan.step_um[0] + plan.extent_um[0], plan.step_um[1] + plan.extent_um[1]
    rendered = render_tiles(plan, pitch_um=F.PITCH, diameter_um=F.DIAMETER, radius_um=0.3 * min(uw, uh),
                            rotation_deg=rotation_deg, noise_sigma=0.05, blur_px=1.0, seed=seed,
                            bubble=(uw / 2, uh / 2, 0.6 * F.PITCH))
    located = nr.locate_timepoint("T0", record_for(rendered), "A01", rendered.images, SETTINGS)
    assert (located.status, located.reason if located.status != nr.OK else "") == (nr.OK, "")
    assert located.origin_method != "fiducial"


def test_a_spilled_well_holds_its_montages_on_disk_and_measures_the_same(tmp_path):
    """Roll-up review X23: every timepoint is located before any is measured, so held in memory a time-course held
    every montage at once. With *spill_dir* each located montage is a memory map of a file there, and the
    numbers do not change."""
    rendered, record = build_well()
    again, again_record = build_well(rotation=9.0, array_shift_um=(120.0, -80.0), seed=2, timepoint="T1")
    record["timepoints"].update(again_record["timepoints"])
    record["tiles"] += again_record["tiles"]
    images = {("T0", t): v for t, v in rendered.images.items()} | {("T1", t): v for t, v in again.images.items()}
    run = lambda **kw: nr.run_well("A01", record, ["T0", "T1"], lambda tp, tile: images.get((tp, tile)),  # noqa: E731
                                   SETTINGS, segmenter=threshold_segmenter(), **kw)
    held, spilled = run(), run(spill_dir=tmp_path / "spill")
    for tp in ("T0", "T1"):
        montage = spilled.located[tp].montage
        assert isinstance(montage.image, np.memmap) and isinstance(montage.covered, np.memmap)
        assert Path(montage.image.filename).parent == tmp_path / "spill"
        np.testing.assert_array_equal(montage.image, held.located[tp].montage.image)
    assert spilled.sites == held.sites and spilled.cells == held.cells


@pytest.mark.parametrize("diameter_um, finding", [
    (100.0, None),                                                     # the plate's own: nothing to say
    (140.0, "The measured nanowell diameter (median over the well's timepoints) (99.6 um) disagrees with the 140 um"),
    # Past the 30 % a site fit keeps around a seed: the seed is the plate's own, so the reading does not move with
    # the setting (both read 99.6).
    (150.0, "The measured nanowell diameter (median over the well's timepoints) (99.6 um) disagrees with the 150 um"),
])
def test_the_format_s_diameter_is_checked_against_the_nanowells_fitted_at_full_resolution(diameter_um, finding):
    """Roll-up review X25: the format's diameter is checked against nanowells fitted at full resolution, and a
    finding is written on the timepoint. The fitted diameter is the one used (tracker F2), so a setting far off it
    still fits every site; it once left none fitted at 150 um."""
    from tests._nanowell_run_fixture import build_well

    rendered, record = build_well()
    settings = nr.NanowellSettings("custom", custom=(172.0, diameter_um))
    outcome = nr.run_well("A01", record, ["T0"], lambda tp, tile: rendered.images.get(tile), settings,
                          segmenter=threshold_segmenter())
    notes = outcome.timepoints["T0"]["notes"]
    format_notes = [n for n in notes if "plate format" in n or "No nanowell was fitted" in n]
    seen = [r for r in outcome.sites if r["state"] in ("empty", "measured")]
    assert sum(r["geometry"] == "fitted" for r in seen) > 0.9 * len(seen)
    assert [n[:len(finding)] for n in format_notes] == ([] if finding is None else [finding])


def test_without_a_shared_radius_an_unaddressed_timepoint_is_a_failed_one_too(monkeypatch):
    """Roll-up review X27: with no roster radius to share, the addressed timepoints were marked ``no_lattice`` and the
    unaddressed ones kept their status — with no rows, outside what the caller counts as failed."""
    from types import SimpleNamespace

    from pipeline import nanowell_lattice as lattice
    from tests._nanowell_run_fixture import build_well

    rendered, record = build_well()
    real_resolve = lattice.resolve_origin

    def no_origin(fit, *, fiducial=None, array_centre=None, plate_rigid=None, **rest):
        return real_resolve(fit, fiducial=None, array_centre=None, plate_rigid=plate_rigid, **rest)

    monkeypatch.setattr(lattice, "resolve_origin", no_origin)
    monkeypatch.setattr(nr, "_shared_radius", lambda *a, **k: SimpleNamespace(
        radius_um=None, status="none", deviations_um={}, flags={}))
    outcome = nr.run_well("A01", record, ["T0"], lambda tp, tile: rendered.images.get(tile), SETTINGS,
                          segmenter=threshold_segmenter())
    assert outcome.located["T0"].status == nr.UNADDRESSED
    assert outcome.timepoints["T0"]["status"] == nr.NO_LATTICE and outcome.sites == []
    assert outcome.timepoints["T0"]["status"] in nr.TERMINAL_WITHOUT_ROWS


@pytest.mark.parametrize("pitch_um, diameter_um, px, fmt", [
    (172.0, 100.0, 1.3, "100um"),       # the 100 um plate at a finer pixel size than the other tests use
    (143.0, 50.0, 1.3, "50um"),
    (120.0, 70.0, 1.3, "custom"),       # a plate no preset describes
    (300.0, 200.0, 2.0, "custom"),
])
def test_a_plate_is_located_at_its_own_pitch_and_pixel_size(pitch_um, diameter_um, px, fmt):
    """Tracker X34: the fixture's record wrote 4.3 um/px whatever the tiles' pixel size, so no test ever placed
    tiles at another one — and a probe that looked like the pipeline failing at 2 um/px was the fixture. A plate of
    any hex geometry, given as the custom format, is located and its addresses are the ones drawn."""
    from tests._nanowell_run_fixture import record_for
    from tests._nanowell_synth import TilePlan, render_tiles

    extent_um = 3000.0
    tile = int(round(extent_um / 1.9 / px))
    plan = TilePlan(2, 2, (tile, tile), 0.1, px)
    full = (plan.step_um[0] + plan.extent_um[0], plan.step_um[1] + plan.extent_um[1])
    rendered = render_tiles(plan, pitch_um=pitch_um, diameter_um=diameter_um, radius_um=0.3 * min(full),
                            rotation_deg=5.0, noise_sigma=0.05, blur_px=1.0, seed=3)
    settings = (nr.NanowellSettings("custom", custom=(pitch_um, diameter_um)) if fmt == "custom"
                else nr.NanowellSettings(fmt))
    located = nr.locate_timepoint("T0", record_for(rendered), "A01", rendered.images, settings)
    assert (located.status, located.reason) == (nr.OK, "")
    assert located.fit.pitch == pytest.approx(pitch_um, rel=0.01)
    truth = {tuple(map(float, s)): a for s, a in zip(rendered.sites_um, rendered.array.addresses)}
    sites = np.array(list(truth))
    addressed = wrong = 0
    for point, entry in zip(located.detected_common, located.indexed):
        if entry.q is None:
            continue
        addressed += 1
        wrong += (entry.q, entry.r) != truth[tuple(sites[np.argmin(np.linalg.norm(sites - point, axis=1))])]
    assert wrong == 0 and addressed >= 0.9 * len(located.indexed)


# ── tracker X35a: the circle's roster holds the drawn sites and no others ────
def _x34_plate(pitch_um, diameter_um, px):
    from tests._nanowell_run_fixture import record_for
    from tests._nanowell_synth import TilePlan, render_tiles

    plan = TilePlan(2, 2, (900, 900), 0.1, px)
    rendered = render_tiles(plan, pitch_um=pitch_um, diameter_um=diameter_um,
                            radius_um=0.26 * (plan.step_um[0] + plan.extent_um[0]), rotation_deg=7.0,
                            noise_sigma=0.05, blur_px=1.0, seed=1)
    return rendered, record_for(rendered)


@pytest.mark.parametrize("make, settings", [
    (lambda: build_well(), SETTINGS),                                         # 283 rows by the disk rule
    (lambda: build_well(rotation=13.0, seed=3), SETTINGS),
    (lambda: build_well(rotation=-20.0, seed=3), SETTINGS),
    (lambda: build_well(array_shift_um=(1500.0, 0.0), radius_fraction=0.3), SETTINGS),   # cut by the image
    (lambda: _x34_plate(143.0, 50.0, 1.3), nr.NanowellSettings("50um")),       # disk rule lost 6 detected corners
    (lambda: _x34_plate(120.0, 70.0, 1.3), nr.NanowellSettings("custom", custom=(120.0, 70.0))),
    (lambda: _x34_plate(300.0, 200.0, 2.0), nr.NanowellSettings("custom", custom=(300.0, 200.0))),
], ids=["fixture", "rot13", "rot-20", "clipped", "50um-1.3", "custom-120-1.3", "custom-300-2.0"])
def test_a_circular_array_s_roster_is_every_drawn_site_and_no_other(make, settings):
    """Tracker X35a. The disk rule (the shared radius plus a quarter pitch) wrote 18 rows of floor beyond the rim of the
    265-site fixture, every one ``occluded``, and on the 50 um plate left out six corner nanowells it had detected.
    No tolerance on the radius separates the two (a drawn site of the cut array lies 0.24 pitch beyond the fitted
    radius, a phantom elsewhere 0.15), so the rim is decided by evidence: detected, or never wholly imaged."""
    rendered, record = make()
    outcome = nr.run_well("A01", record, ["T0"], _loader(rendered), settings, segmenter=threshold_segmenter())
    assert outcome.timepoints["T0"]["status"] == nr.OK
    assert {(r["nw_q"], r["nw_r"]) for r in outcome.sites} == set(rendered.array.addresses)
    assert outcome.radius["roster_rule"] == nr.ROSTER_RULE_EVIDENCE
    assert sorted(map(tuple, outcome.radius["roster"])) == sorted(rendered.array.addresses)


def _plate_of(tmp_path, items, record):
    """``plate/in`` holding one well archive of every ``(token, rendered)`` in *items*, and *record*."""
    import zipfile

    from tifffile import imwrite

    from util.acquisition_record import write_record_file

    plate = tmp_path / "plate"
    (plate / "in").mkdir(parents=True, exist_ok=True)
    tif = tmp_path / "frame.tif"
    with zipfile.ZipFile(plate / "in" / "A01.zip", "w") as zf:
        for token, rendered in items:
            for fov, image in rendered.images.items():
                for channel, frame in (("PHASE", image), ("GFP", image * 0 + 10.0)):
                    imwrite(str(tif), frame.astype("float32"))
                    zf.write(tif, f"exp_{channel}_A01_{fov}_{token}.tif")
    write_record_file(plate / "in" / "acquisition.json", record)
    return plate


def test_a_well_analysed_with_the_disk_rule_keeps_it_for_its_new_timepoints(tmp_path, monkeypatch):
    """An incremental run of a dataset analysed before X35a (its record holds a radius and no roster) addresses the new
    timepoint onto the roster its old timepoints have — the disk rule's 283 sites — not a different count; a fresh run
    of the same plate writes 265 at both."""
    from tests.test_nanowell_cli import _rows, _run_main

    first, record = build_well(timepoint="0h")
    second, later = build_well(rotation=9.0, array_shift_um=(120.0, -80.0), seed=2, timepoint="24h")
    plate = _plate_of(tmp_path, [("0h", first)], record)
    with monkeypatch.context() as old_code:                 # the disk rule, as the code before X35a ran it
        old_code.setattr(nr, "_circle_roster", lambda *a, **k: (None, None, None))
        out = _run_main(monkeypatch, plate, "--nanowell_format", "100um")
    assert "roster" not in json.loads((out / "nanowells" / "A01_grid.json").read_text())["array_radius"]
    record["timepoints"].update(later["timepoints"])
    record["tiles"] += later["tiles"]
    _plate_of(tmp_path, [("0h", first), ("24h", second)], record)
    _run_main(monkeypatch, plate, "--nanowell_format", "100um", "--incremental")
    rows = _rows(out, "A01.csv")
    assert [sum(r["timepoint"] == tp for r in rows) for tp in ("0h", "24h")] == [283, 283]
    assert "roster_rule" not in json.loads((out / "nanowells" / "A01_grid.json").read_text())["array_radius"]
    fresh = _run_main(monkeypatch, _plate_of(tmp_path / "fresh", [("0h", first), ("24h", second)], record),
                      "--nanowell_format", "100um")
    assert [sum(r["timepoint"] == tp for r in _rows(fresh, "A01.csv")) for tp in ("0h", "24h")] == [265, 265]


class _Checkpoints:
    """A checkpoint store that gives a timepoint back only under the key it was saved with, as the real one does."""

    def __init__(self):
        self.saved = {}

    def save(self, tp, key, measured):
        self.saved[tp] = (json.dumps(key, sort_keys=True, default=str), measured)

    def load(self, tp, key):
        stored = self.saved.get(tp)
        return stored[1] if stored and stored[0] == json.dumps(key, sort_keys=True, default=str) else None


def test_a_disk_rule_checkpoint_is_not_taken_back_into_an_evidence_rule_well():
    """X35a's reuse key: a timepoint measured under the disk rule (killed before X35a, resumed after) has the same
    radius and record digest, and must not come back with its 283 rows into a well whose roster is 265."""
    rendered, record = build_well()
    checkpoints = _Checkpoints()
    run = lambda: nr.run_well("A01", record, ["T0"], _loader(rendered), SETTINGS,     # noqa: E731
                              segmenter=threshold_segmenter(), checkpoint=checkpoints)
    with pytest.MonkeyPatch.context() as old_code:
        old_code.setattr(nr, "_circle_roster", lambda *a, **k: (None, None, None))
        assert len(run().sites) == 283
    assert len(run().sites) == 265


def test_a_checkpoint_of_a_timepoint_measured_under_another_registration_step_is_not_taken_back():
    """Tracker X35-R5. A resumed inferred well whose registration step for a timepoint differs from the one it was
    checkpointed under (the reference timepoint's evidence changed between kill and resume) has the same radius,
    roster and record digest; the step alone tells the stale measurement apart, so it is in the key."""
    from tests.test_nanowell_infer import INFER, _SQUARE, _corner, _timepoints

    clean, _ = build_well(rotation=-15.0, timepoint="T0", seed=1, **_SQUARE)
    record, sources = _timepoints(_corner(clean))
    load = lambda tp, tile: sources[tp].images.get(tile)                                 # noqa: E731
    checkpoints = _Checkpoints()
    first = nr.run_well("A01", record, list(sources), load, INFER, segmenter=threshold_segmenter(),
                        checkpoint=checkpoints)
    assert first.timepoints["T1"]["origin_shift"] == [-1, -1]
    key, measured = checkpoints.saved["T1"]
    # The key that timepoint was checkpointed under when its step was (0, 0): everything the same but the step, where
    # the key carries one (a key without it cannot tell the two apart, which is the defect this pins).
    stale = json.loads(key)
    if "origin_shift" in stale:
        stale["origin_shift"] = [0, 0]
    marker = nr.Measured("T1", sites=[{"timepoint": "T1", "nw_q": 99, "nw_r": 99}], template=measured.template)
    checkpoints.saved["T1"] = (json.dumps(stale, sort_keys=True, default=str), marker)
    again = nr.run_well("A01", record, list(sources), load, INFER, segmenter=threshold_segmenter(),
                        checkpoint=checkpoints)
    assert (99, 99) not in {(r["nw_q"], r["nw_r"]) for r in again.sites if r["timepoint"] == "T1"}


# ── review X35a-R1..R3: the rim decided over every timepoint, whichever run sees it ─
def _rim(rendered, n=6):
    """The *n* drawn sites farthest from the array's centre."""
    basis = np.column_stack((rendered.array.a1, rendered.array.a2))
    return sorted(rendered.array.roster, key=lambda a: -np.linalg.norm(basis @ np.asarray(a, float)))[:n]


def _rim_dark_well():
    """T0 with its six outermost nanowells dark (a bubble along the rim), T1 the plate clean: ``(record, sources)``."""
    probe, _ = build_well(rotation=7.0, timepoint="T0")
    first, record = build_well(rotation=7.0, timepoint="T0", cells=10, dark_sites=_rim(probe))
    second, later = build_well(rotation=9.0, timepoint="T1", seed=2, cells=10)
    record["timepoints"].update(later["timepoints"])
    record["tiles"] += later["tiles"]
    return record, {"T0": first, "T1": second}, _rim(probe)


def test_a_rim_nanowell_hidden_at_one_timepoint_and_seen_at_another_is_in_the_roster():
    """X35a-R3: every earlier case was one timepoint, so the union of detections over timepoints was untested."""
    record, sources, rim = _rim_dark_well()
    outcome = nr.run_well("A01", record, ["T0", "T1"], lambda tp, tile: sources[tp].images.get(tile), SETTINGS,
                          segmenter=threshold_segmenter())
    drawn = set(sources["T0"].array.addresses)
    assert sorted(map(tuple, outcome.radius["roster"])) == sorted(drawn)
    rows = {(r["timepoint"], r["nw_q"], r["nw_r"]): r for r in outcome.sites}
    assert all(rows[("T0", *a)]["state"] == "occluded" and rows[("T1", *a)]["detected"] for a in rim)


def test_an_incremental_run_gives_the_rim_a_run_over_every_timepoint_gives(tmp_path, monkeypatch):
    """X35a-R1: T0 alone (rim dark) then T1 added incrementally kept T0's 259-site roster for T1, silently different
    from the full run's 265. The new timepoint's evidence changes the kept roster, so the well is analysed again over
    every timepoint, and its record says why."""
    from tests.test_nanowell_cli import _rows, _run_main

    record, sources, rim = _rim_dark_well()
    tokens = {"T0": "0h", "T1": "24h"}
    for block in record["tiles"]:
        block["timepoint"] = tokens[block["timepoint"]]
    record["timepoints"] = {tokens[k]: v for k, v in record["timepoints"].items()}
    first_only = {"timepoints": {"0h": record["timepoints"]["0h"]}, **{k: v for k, v in record.items()
                                                                        if k not in ("timepoints", "tiles")},
                  "tiles": [t for t in record["tiles"] if t["timepoint"] == "0h"]}
    plate = _plate_of(tmp_path, [("0h", sources["T0"])], first_only)
    out = _run_main(monkeypatch, plate, "--nanowell_format", "100um")
    assert len(json.loads((out / "nanowells" / "A01_grid.json").read_text())["array_radius"]["roster"]) == 259
    _plate_of(tmp_path, [("0h", sources["T0"]), ("24h", sources["T1"])], record)
    _run_main(monkeypatch, plate, "--nanowell_format", "100um", "--incremental")
    full = _run_main(monkeypatch, _plate_of(tmp_path / "full", [("0h", sources["T0"]), ("24h", sources["T1"])],
                                            record), "--nanowell_format", "100um")
    grid = json.loads((out / "nanowells" / "A01_grid.json").read_text())
    full_grid = json.loads((full / "nanowells" / "A01_grid.json").read_text())
    assert grid["array_radius"]["roster"] == full_grid["array_radius"]["roster"]
    assert len(grid["array_radius"]["roster"]) == 265 and "6 nanowell(s) added, 0 removed" in grid["array_radius"]["reanalysed_because"]
    pick = lambda rows: sorted((r["timepoint"], r["nw_q"], r["nw_r"], r["state"]) for r in rows)  # noqa: E731
    assert pick(_rows(out, "A01.csv")) == pick(_rows(full, "A01.csv"))


def test_a_timepoint_anchored_a_step_off_neither_widens_the_rim_nor_keeps_its_neighbours_addresses(monkeypatch):
    """X35a-R2: T1's origin moved one step (as a wrong fiducial would). Taken at face value its detections put 17 rows
    of floor into every timepoint and every timepoint read consistent, because each was compared on the shared roster.
    This test then pinned T1 as a ``roster_mismatch`` whose rows kept the wrong addresses, which was itself the defect
    (each nanowell joined with its neighbour in Review): T1 is now moved back onto T0 and T2's frame, which two
    timepoints share against its one (``tests/test_nanowell_timepoint_frames.py`` follows the cells)."""
    from pipeline.nanowell_lattice import index_points

    a, record = build_well(rotation=7.0, timepoint="T0", cells=5)
    b, later = build_well(rotation=9.0, timepoint="T1", seed=2, cells=5)
    c, third = build_well(rotation=9.0, timepoint="T2", seed=3, array_shift_um=(500.0, 0.0), cells=5)
    for extra in (later, third):
        record["timepoints"].update(extra["timepoints"])
        record["tiles"] += extra["tiles"]
    images = {"T0": a.images, "T1": b.images, "T2": c.images}
    real = nr.locate_timepoint

    def a_step_off(tp, *args, **kwargs):
        located = real(tp, *args, **kwargs)
        if tp == "T1" and located.status == nr.OK:
            located.origin_montage = tuple(np.asarray(located.origin_montage) + np.asarray(located.fit.a1))
            located.indexed = index_points(located.detected_common - np.asarray(located.montage.origin_um),
                                           located.fit, located.origin_montage)
        return located

    monkeypatch.setattr(nr, "locate_timepoint", a_step_off)
    outcome = nr.run_well("A01", record, ["T0", "T1", "T2"], lambda tp, tile: images[tp].get(tile), SETTINGS,
                          segmenter=threshold_segmenter())
    assert sorted(map(tuple, outcome.radius["roster"])) == sorted(a.array.addresses)
    assert [outcome.timepoints[tp]["consistency"] for tp in ("T0", "T1", "T2")] == ["consistent"] * 3
    assert outcome.timepoints["T1"]["origin_shift"] == [1, 0]
    assert any("Addresses moved by (1, 0) lattice steps" in n for n in outcome.timepoints["T1"]["notes"])


# ── review X35a-R6..R9: re-analysis only when the roster really changes, and said where it is seen ─
_CLIPPED_RIM = [dict(rotation=7.0, timepoint=tp, seed=seed, cells=10, radius_fraction=0.47, array_shift_um=shift)
                for tp, seed, shift in (("T0", 1, (-120.0, 0.0)), ("T1", 2, (250.0, 0.0)), ("T2", 3, (250.0, 0.0)))]


# Three real pipeline runs over an 890-site well, five timepoints located and measured: 77 s alone on a quiet
# 4-CPU container, nearly all of it in `measure_timepoint` (refine_sites, the owned geometries, rim focus), which is
# the code under test. Against the lane's 90 s hang guard it timed out whenever the parallel lane loaded the
# machine, so it carries a budget sized to its work; a hang still fails it.
@pytest.mark.timeout(300)
def test_a_timepoint_added_to_a_clipped_rim_well_is_analysed_alone_unless_the_roster_really_changes(
        tmp_path, monkeypatch):
    """X35a-R6. The rim is cut by the image's edge and the plate moves between timepoints. A band site a kept
    timepoint saw whole and empty has no row, so the incremental estimate put it back whenever a new timepoint did not
    image it whole, and every run re-analysed the well to the same roster with a reason saying it had grown. Now:
    T0 alone keeps 890 sites; adding T1 really removes one (T1 sees it empty), so the well is analysed again and the
    reason says 1 removed, 0 added; adding T2 changes nothing, so only T2 is located."""
    from tests.test_nanowell_cli import _run_main

    located = []
    real = nr.locate_timepoint
    monkeypatch.setattr(nr, "locate_timepoint", lambda tp, *a, **k: (located.append(tp), real(tp, *a, **k))[1])
    built = [build_well(**spec) for spec in _CLIPPED_RIM]
    record = None
    for _rendered, rec in built:
        if record is None:
            record = json.loads(json.dumps(rec))
        else:
            record["timepoints"].update(rec["timepoints"])
            record["tiles"] += rec["tiles"]
    items = [(spec["timepoint"], rendered) for spec, (rendered, _rec) in zip(_CLIPPED_RIM, built)]

    def upto(n):
        keep = {tp for tp, _ in items[:n]}
        return {**record, "timepoints": {k: v for k, v in record["timepoints"].items() if k in keep},
                "tiles": [t for t in record["tiles"] if t["timepoint"] in keep]}

    plate = _plate_of(tmp_path, items[:1], upto(1))
    out = _run_main(monkeypatch, plate, "--nanowell_format", "100um")
    grid = lambda: json.loads((out / "nanowells" / "A01_grid.json").read_text())["array_radius"]  # noqa: E731
    assert len(grid()["roster"]) == 890
    located.clear()
    from pipeline import nanowell_task as nt

    warned = []
    monkeypatch.setattr(nt.log, "warning", lambda message, *args: warned.append(message % args))
    _plate_of(tmp_path, items[:2], upto(2))
    _run_main(monkeypatch, plate, "--nanowell_format", "100um", "--incremental")
    assert located == ["T1", "T0", "T1"] and len(grid()["roster"]) == 889
    assert "0 nanowell(s) added, 1 removed" in grid()["reanalysed_because"]
    assert any("every timepoint was analysed again" in w for w in warned)       # said as a warning in the run log
    located.clear()
    _plate_of(tmp_path, items, upto(3))
    _run_main(monkeypatch, plate, "--nanowell_format", "100um", "--incremental")
    assert located == ["T2"] and len(grid()["roster"]) == 889


def test_a_new_timepoint_anchored_a_step_off_is_named_without_re_analysing_the_well(tmp_path, monkeypatch):
    """X35a-R7. Kept T0 and T2; T1 added incrementally with its origin a step off. Judged only among the run's own
    timepoints (one), it was caught only by a full re-analysis whose reason said 17 nanowells had been added. Judged
    against the kept detections, it was named and its detections decided nothing — but its rows kept addresses a
    site off. Now it is moved onto the kept frame, which two square-anchored timepoints outrank it with."""
    from pipeline import nanowell_task as nt
    from pipeline.nanowell_lattice import index_points

    specs = [dict(rotation=7.0, timepoint="T0", cells=5), dict(rotation=9.0, timepoint="T1", seed=2, cells=5),
             dict(rotation=9.0, timepoint="T2", seed=3, array_shift_um=(500.0, 0.0), cells=5)]
    images, record = {}, None
    for spec in specs:
        rendered, rec = build_well(**spec)
        images[spec["timepoint"]] = rendered.images
        if record is None:
            record = rec
        else:
            record["timepoints"].update(rec["timepoints"])
            record["tiles"] += rec["tiles"]
    real = nr.locate_timepoint

    def a_step_off(tp, *args, **kwargs):
        located = real(tp, *args, **kwargs)
        if tp == "T1" and located.status == nr.OK:
            located.origin_montage = tuple(np.asarray(located.origin_montage) + np.asarray(located.fit.a1))
            located.indexed = index_points(located.detected_common - np.asarray(located.montage.origin_um),
                                           located.fit, located.origin_montage)
        return located

    monkeypatch.setattr(nr, "locate_timepoint", a_step_off)
    run = lambda todo, **k: nr.run_well("A01", record, todo, lambda tp, tile: images[tp].get(tile), SETTINGS,  # noqa: E731
                                        segmenter=threshold_segmenter(), **k)
    first = run(["T0", "T2"])
    nt.write_sites_csv(tmp_path / "sites.csv", first.sites, [])
    kept = nt._kept_evidence({"grid": {"array_radius": first.radius, "timepoints": first.timepoints},
                              "kept": {"T0", "T2"}, "sites": nt._read_rows(tmp_path / "sites.csv")})
    block = first.timepoints["T0"]
    reference = {"timepoint": "T0", "pitch_um": block["pitch_um"], "angle_deg": block["angle_deg"],
                 "roster_size": block["roster_size"]}
    added = run(["T1"], fixed_radius_um=first.radius["radius_um"], fixed_roster=first.radius["roster"],
                kept_evidence=kept, reference=reference)
    assert (added.roster_change, added.frame_change) == ("", "")
    # Two kept square-anchored timepoints outrank its one: moved onto their frame, with no re-analysis of the well.
    t1 = added.timepoints["T1"]
    assert (t1["consistency"], t1.get("origin_shift"), t1.get("origin_registered_to")) == ("consistent", [1, 0], "T0")


def test_a_kept_timepoint_flagged_a_roster_mismatch_says_nothing_about_the_rim():
    """X35a-R9: its rows' addresses may name its neighbours' sites, so they are not read as evidence."""
    from pipeline import nanowell_task as nt

    rows = [{"timepoint": "T0", "nw_q": "3", "nw_r": "0", "detected": "True", "imaged_fraction": "1.0",
             "consistency": "consistent"},
            {"timepoint": "T1", "nw_q": "4", "nw_r": "0", "detected": "True", "imaged_fraction": "1.0",
             "consistency": "roster_mismatch"}]
    kept = nt._kept_evidence({"grid": {"array_radius": {"roster_rule": "evidence"}}, "sites": rows})
    assert kept == {"detected": {(3, 0)}, "imaged": {(3, 0)}, "origins": {}}


def test_each_kept_timepoint_s_tile_positions_reach_the_layout_agreement():
    """Tracker U9b: an incremental run's new timepoints are checked against the kept ones' registered tiles."""
    from pipeline import nanowell_task as nt

    tiles = [{"tile": "F0", "left_um": 0.0, "top_um": 0.0, "source": "lattice"},
             {"tile": "F1", "left_um": "2709.5", "top_um": 1.25, "source": "lattice"}]
    prior = {"kept": ["T0", "T1", "T2"], "grid": {"timepoints": {
        "T0": {"tiles": tiles}, "T1": {"status": "no_images"}, "T2": {"tiles": [{"tile": "F0"}]}}}}
    assert nt._kept_layouts(prior) == {"T0": {"F0": (0.0, 0.0), "F1": (2709.5, 1.25)}, "T1": {}}
    assert nt._kept_layouts(None) is None
