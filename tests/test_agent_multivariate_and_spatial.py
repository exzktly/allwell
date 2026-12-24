"""``draw_multivariate`` and ``draw_spatial`` through the real worker, on cells whose answers are worked out here by hand
(``tests/_planted_cells.py``): what each view states of what it drew, what is left out and why, and what is refused.
"""

from __future__ import annotations

import base64
import io
import math

import numpy as np
import pytest

from agent.protocol import SpatialView
from tests import _planted_cells as planted
from tests._agent_worker import AgentProcess

#: Against plate order: a figure or an answer that sorted either would differ.
GROUPS = [{"name": "drug", "wells": ["B02", "B01"]}, {"name": "control", "wells": ["A02", "A01"]}]
ONE = [{"name": "drug", "wells": ["B01"]}]
AT = 24.0
#: The view of a test that names none.
VIEW = {"draw_multivariate": "Dimension reduction", "draw_spatial": "Nearest neighbour"}


@pytest.fixture(scope="module")
def worker(tmp_path_factory):
    folder = tmp_path_factory.mktemp("agent-pages")
    data = planted.build(folder / "data")
    with AgentProcess(folder) as running:
        running.folder = data
        assert running.ask("open_dataset", path=str(data))["ok"]
        yield running


@pytest.fixture
def draw(worker):
    def _draw(method, **params):
        reply = worker.ask(method, **{"groups": GROUPS, "view": VIEW[method], **params})
        assert reply["ok"], reply
        return reply["result"]["drawn"]
    return _draw


@pytest.fixture
def refused(worker):
    def _refused(method, **params):
        reply = worker.ask(method, **{"groups": GROUPS, "view": VIEW[method], **params})
        assert not reply["ok"] and reply["error"]["kind"] == "refused", reply
        return reply["error"]["message"]
    return _refused


def _matrix(columns, wells=("B02", "B01", "A02", "A01"), hour=AT):
    """The cells that have every one of *columns*, and the well of each."""
    rows = [(w, [row[c] for c in columns]) for w in wells for row in planted.cells(w, hour) if "" not in [row[c] for c in columns]]
    return np.array([values for _w, values in rows], dtype=float), np.array([w for w, _values in rows])


def _of(rows, **which):
    return next(row for row in rows if all(row[k] == v for k, v in which.items()))


# ── Multivariate ───────────────────────────────────────────────────────────

SHAPE = ["shape_area", "shape_eccentricity", "shape_solidity"]


def test_a_pca_says_where_each_well_lies_and_which_features_drive_it(draw):
    drawn = draw("draw_multivariate", features=["Eccentricity", "shape_area", "Solidity"], timepoint_h=AT)
    x, wells = _matrix(SHAPE[:2])
    r = np.corrcoef(x.T)[0, 1]
    # Two standardized features that go together: PC1 is their sum over the square root of two, and Solidity never varies.
    assert drawn["share_of_variance"]["PC1"] == pytest.approx((1 + r) / 2) and drawn["share_of_variance"]["PC2"] == pytest.approx((1 - r) / 2)
    weights = {row["feature"]: row["PC1"] for row in drawn["loadings"]}
    sign = math.copysign(1, weights["Area"])
    assert weights == {"Area": pytest.approx(sign * 2 ** -0.5), "Eccentricity": pytest.approx(sign * 2 ** -0.5), "Solidity": 0.0}
    assert drawn["loadings"][-1]["feature"] == "Solidity"
    assert "Solidity: the same value in every cell, so it has no weight." in drawn["notes"]

    pc1 = sign * ((x - x.mean(axis=0)) / x.std(axis=0)).sum(axis=1) / 2 ** 0.5
    assert [(row["group"], row["well"]) for row in drawn["wells"]] == [("drug", "B02"), ("drug", "B01"), ("control", "A02"), ("control", "A01")]
    for row in drawn["wells"]:
        mine = pc1[wells == row["well"]]
        assert row["mean"][0] == pytest.approx(mine.mean()) and row["sd_of_cells"][0] == pytest.approx(mine.std(ddof=1))
        assert row["cells"] == len(mine)
    drug = [pc1[wells == w].mean() for w in ("B02", "B01")]
    group = _of(drawn["groups_are"], group="drug")
    assert group["wells"] == 2
    assert group["mean_of_wells"][0] == pytest.approx(np.mean(drug)) and group["sd_between_wells"][0] == pytest.approx(np.std(drug, ddof=1))

    assert drawn["features"] == [{"column": c, "name": n} for c, n in zip(SHAPE, ("Area", "Eccentricity", "Solidity"), strict=True)]
    assert drawn["cells"] == {"used": 111, "left_out_without_a_value": 1, "without_a_value_of": {"Eccentricity": 1}}
    assert drawn["timepoints_h"] == [AT] and drawn["sample_is"] == "well" and drawn["randomness"].startswith("None")
    assert drawn["notes"][0].startswith("Each cell is measured on its own here, and cells of one well are not independent samples")
    assert drawn["cells_counted"]["in_words"] == ["This dataset has no gates saved, so none were applied."]


def test_a_family_is_all_its_features_and_the_timepoints_are_pooled_only_when_said(draw):
    drawn = draw("draw_multivariate", features=["intensity"], groups=[{"name": "a", "wells": ["B01"]}, {"name": "b", "wells": ["B02"]}])
    assert [f["column"] for f in drawn["features"]] == ["gfp_mean_intensity", "mcherry_mean_intensity", "dapi_mean_intensity"]
    assert drawn["timepoints_h"] == [0.0, 24.0] and drawn["cells"]["used"] == 112
    assert any(n.startswith("The cells of 2 timepoints are pooled (0 h, 24 h)") for n in drawn["notes"])
    assert any(n.startswith("Each group has one well here") for n in drawn["notes"])
    assert _of(drawn["groups_are"], group="a")["sd_between_wells"] == [None, None]
    one = draw("draw_multivariate", features=["intensity"], timepoint_h=AT)
    assert not any("pooled (" in n or "Each group has one well" in n for n in one["notes"])


def test_a_well_in_two_groups_is_in_the_figure_once_for_each(draw):
    drawn = draw("draw_multivariate", features=SHAPE[:2], timepoint_h=AT,
                 groups=[{"name": "a", "wells": ["B01", "B02"]}, {"name": "b", "wells": ["B01"]}])
    assert [(row["group"], row["well"], row["cells"]) for row in drawn["wells"]] == [("a", "B01", 28), ("a", "B02", 28), ("b", "B01", 28)]
    assert drawn["cells"]["used"] == 84
    assert "B01 is in more than one group, so each of its cells is in the figure once for each." in drawn["notes"]


def test_what_is_left_out_is_as_the_page_opens_and_said(worker):
    """Nobody has set anything on this dataset, so each page opens at its defaults."""
    drawn = worker.ask("draw_spatial", groups=GROUPS)["result"]["drawn"]
    assert drawn["view"] == "Cell map" and drawn["coloured_by"] == "nothing" and drawn["timepoints_h"] == [0.0]
    assert drawn["as_the_page_has_it"] == ["view", "timepoint_h", "metric"]
    assert "Each well is drawn at its first timepoint, as the page does when none is chosen." in drawn["notes"]
    every = worker.ask("draw_multivariate", groups=GROUPS, features=SHAPE)["result"]["drawn"]
    assert every["view"] == "Correlation" and every["timepoints_h"] == [0.0, 24.0] and every["as_the_page_has_it"] == ["view", "timepoint_h"]
    assert every["cells"]["used"] == 222
    pooled = worker.ask("draw_multivariate", groups=GROUPS, features=SHAPE, all_timepoints=True)["result"]["drawn"]
    assert pooled["pairs"] == every["pairs"] and pooled["as_the_page_has_it"] == ["view"]
    none = worker.ask("draw_multivariate", groups=GROUPS)["error"]["message"]
    assert none.startswith("The page has no feature chosen for this dataset, and Correlation is of two or more. Name them in features. Families: Intensity")
    # With no group and no well chosen the page draws the first well.
    alone = worker.ask("draw_spatial")["result"]["drawn"]
    assert alone["as_the_page_has_it"][0] == "groups" and [row["well"] for row in alone["wells"]] == ["A01"]


def test_the_correlations_are_those_of_the_picture(draw):
    drawn = draw("draw_multivariate", features=SHAPE, view="Correlation", timepoint_h=AT)
    x, _wells = _matrix(SHAPE[:2])
    assert drawn["pairs"][0] == {"feature": "Eccentricity", "with": "Area", "r": pytest.approx(np.corrcoef(x.T)[0, 1])}
    # Solidity never varies: no number, and never zero.
    assert [p["r"] for p in drawn["pairs"][1:]] == [None, None] and drawn["pairs_cut"] == 0
    assert "Solidity: the same value in every cell, so it has no correlation." in drawn["notes"]
    pairs = draw("draw_multivariate", features=["Shape", "Intensity"], view="Correlation", timepoint_h=AT, groups=ONE,
                 settings={"corr_view": "splom"})
    assert pairs["features_not_in_the_picture"] == ["Centroid (row)", "Centroid (col)"] and len(pairs["features"]) == 8
    assert any(n.startswith("The picture has pair plots of the first 6 features.") for n in pairs["notes"])


def test_planted_clusters_are_found_and_counted_by_well(draw):
    drawn = draw("draw_multivariate", features=SHAPE[:2], view="Clustering", timepoint_h=AT, settings={"cluster_count": 2})
    high = next(row["cluster"] for row in drawn["profile"] if row["Area"] > 0)
    # Of each well's cells, those of a colony that is high, and the lone cell, which copies one of the first colony.
    want = {"B02": 0.0, "B01": 1.0, "A02": 19 / 28, "A01": 9 / 27}
    assert {row["well"]: row["share"][high] for row in drawn["wells"]} == {w: pytest.approx(v) for w, v in want.items()}
    control = _of(drawn["groups_are"], group="control")
    assert control["share"][high]["mean_of_wells"] == pytest.approx((19 / 28 + 9 / 27) / 2)
    assert control["bar"][high] == pytest.approx(28 / 55)              # all its cells together, as the picture has it
    x, _wells = _matrix(SHAPE[:2])
    area = x[:, 0]
    top = area[area > 250]
    assert _of(drawn["profile"], cluster=high)["Area"] == pytest.approx((top.mean() - area.mean()) / area.std())
    assert drawn["cells_in_cluster"][high] == len(top) and drawn["asked_for"] == 2
    assert "seed 0" in drawn["randomness"]
    assert any(n.startswith("The number of clusters was given, not found") for n in drawn["notes"])
    assert drawn["settings_in_force"][0]["name"] == "cluster_count" and "changed_nothing" not in drawn["settings_in_force"][0]


def test_faceting_is_a_value_for_each_row_and_column(draw, refused):
    drawn = draw("draw_multivariate", features=["Area"], view="Faceting")
    for row in drawn["values"]:
        x, _wells = _matrix(["shape_area"], (row["well"],), float(row["timepoint"].removesuffix(" h")))
        assert row["value"] == pytest.approx(x.mean())
    assert len(drawn["values"]) == 8 and drawn["value_is"] == "mean over cells"
    assert not any("pooled" in n or "all wells of its group" in n for n in drawn["notes"])
    by_group = draw("draw_multivariate", features=["Area"], view="Faceting", timepoint_h=AT, settings={"facet_row": "group", "facet_agg": "count"})
    assert {row["group"]: row["value"] for row in by_group["values"]} == {"drug": 56.0, "control": 56.0}
    assert by_group["value_is"] == "number of cells" and any("all wells of its group" in n for n in by_group["notes"])
    assert "Faceting shows one feature, and features names 5." in refused("draw_multivariate", features=["Shape"], view="Faceting")


def test_what_a_multivariate_request_cannot_have_is_refused_by_name(refused):
    ask = {"features": ["Area", "Eccentricity"], "timepoint_h": AT}
    for change, said in (
            ({"features": ["Area", "roundness"]}, "Unknown feature 'roundness'."),
            ({"features": ["Area"]}, "Dimension reduction is of two features or more, and features names 1. Families: Intensity, Shape."),
            ({"timepoint_h": 7}, "Unknown timepoint 7"),
            ({"all_timepoints": True}, "Give one of them."),
            ({"groups": [{"name": "a", "wells": ["Z09"]}]}, "Z09"),
            ({"groups": [{"name": "few", "wells": ["B03"]}]}, "Not enough cells to project (need at least 3)."),
            ({"settings": {"features": ["x"]}}, "features is set by the request's own features"),
            ({"settings": {"timepoint": AT}}, "timepoint is set by the request's own timepoint_h"),
            ({"settings": {"linkage": "ward"}}, "it is of the view Clustering, and this one is Dimension reduction."),
            ({"settings": {"cluster_count": 3}}, "Clustering draws the same positions, colored by the clusters it sets."),
            ({"view": "Clustering", "settings": {"linkage": "ward"}}, "set cluster_method to hierarchical"),
            ({"settings": {"facet_row": "group"}}, "it is of the view Faceting"),
            ({"cells": {"on_cutoffs": {"gfp": 3.0}}}, "on_cutoffs in cells changes nothing on the Multivariate page"),
            ({"cells": {"inclusion_floors": {"gfp": 1e6}}}, "No cells"),
            ({"dpi": 3}, "dpi")):
        assert said in refused("draw_multivariate", **{**ask, **change}), change


# ── Spatial ────────────────────────────────────────────────────────────────

def test_the_nearest_neighbour_is_found_within_a_field(draw):
    drawn = draw("draw_spatial", timepoint_h=AT)
    rows = {row["well"]: row for row in drawn["wells"]}
    assert list(rows) == ["B02", "B01", "A02", "A01"]
    # The two fields have the same coordinates, so cells pooled across them would be 0 apart.
    assert {w: row["nearest_neighbour"]["median"] for w, row in rows.items()} == {"B02": 20.0, "B01": 20.0, "A02": 10.0, "A01": 10.0}
    assert all(sum(row["histogram"]["cells_in_bin"]) == row["cells"] for row in rows.values())
    assert rows["A02"]["cells"] == 27 and rows["A02"]["counted_without_a_position"] == 1
    assert rows["A01"]["cells"] == 28 and "counted_without_a_position" not in rows["A01"]
    drug = _of(drawn["groups_are"], group="drug")
    assert drug == {"group": "drug", "wells_drawn": 2, "wells_asked": 2,
                    "median_nearest_neighbour": {"wells": 2, "mean_of_wells": 20.0, "sd_between_wells": 0.0}}
    assert drawn["unit"] == "px" and drawn["wells_not_drawn"] == [] and drawn["metric"] is None
    assert "A position is within its field, so distances are only between cells of one field." in drawn["notes"]


def test_a_well_that_cannot_be_drawn_is_named_with_the_reason(draw, refused):
    drawn = draw("draw_spatial", timepoint_h=AT, view="Ripley", groups=[{"name": "a", "wells": ["B03", "C01", "A01"]}])
    why = {row["well"]: row["why"] for row in drawn["wells_not_drawn"]}
    assert "Not enough cells for Ripley's L." in why["B03"] and why["C01"].startswith("Its table has no cell positions.")
    assert [row["well"] for row in drawn["wells"]] == ["A01"]
    assert {k: drawn["groups_are"][0][k] for k in ("wells_drawn", "wells_asked")} == {"wells_drawn": 1, "wells_asked": 3}
    assert "None of these wells can be placed." in refused("draw_spatial", timepoint_h=AT, groups=[{"name": "a", "wells": ["C01"]}])
    # A well with cells of which none counts is not a well with no cells.
    said = refused("draw_spatial", timepoint_h=AT, cells={"inclusion_floors": {"gfp": 600.0}}, groups=ONE)
    assert "None of its 28 cells at that timepoint counts, by the rules in cells_counted." in said


def test_ripley_says_at_which_distances_the_cells_are_clustered(draw):
    drawn = draw("draw_spatial", timepoint_h=AT, view="Ripley", groups=ONE)
    row = drawn["wells"][0]
    points = [np.array([[c["shape_centroid_col"], c["shape_centroid_row"]] for c in planted.cells("B01", AT) if c["fov"] == fov]) for fov in "12"]

    def l_minus_r(r):
        k = 0.0
        for block in points:
            between = np.hypot(*(block[:, None] - block[None]).transpose(2, 0, 1))
            pairs = np.count_nonzero(between <= r) - len(block)
            k += len(block) / 28 * np.prod(np.ptp(block, axis=0)) * pairs / (len(block) * (len(block) - 1))
        return math.sqrt(k / math.pi) - r

    assert len(row["curve"]) == 10 and all(p["value"] == pytest.approx(l_minus_r(p["distance"])) for p in row["curve"])
    above = [p["distance"] for p in row["curve"] if p["value"] > p["random_high"]]
    assert above and all(any(a <= d <= b for a, b in row["clustered_at"]) for d in above)
    below = [p["distance"] for p in row["curve"] if p["value"] < p["random_low"]]
    assert all(any(a <= d <= b for a, b in row["dispersed_at"]) for d in below)
    assert "seed 0" in drawn["randomness"] and any("20 random patterns" in n and "no test" in n for n in drawn["notes"])


def test_colonies_are_counted_as_planted_and_the_settings_that_make_them_are_said(draw):
    drawn = draw("draw_spatial", timepoint_h=AT, view="Colony size")
    want = {"B02": (3, 1, 60.0, 1600.0), "B01": (3, 1, 60.0, 1600.0), "A02": (3, 1, 30.0, 400.0), "A01": (3, 1, 30.0, 400.0)}
    assert {r["well"]: (r["colonies"], r["cells_in_no_colony"], r["joined_within"], round(r["median_area"], 6)) for r in drawn["wells"]} == want
    a02 = _of(drawn["wells"], well="A02")
    assert a02["cells_per_colony"] == {"median": 9.0, "mean": pytest.approx(26 / 3), "largest": 9}
    assert sum(a02["histogram"]["colonies_in_bin"]) == 3 and a02["histogram"]["from"] == 8.0
    assert any("within 3 times the well's own median nearest-neighbour distance are joined, from 4 cells." in n for n in drawn["notes"])
    linked = draw("draw_spatial", timepoint_h=AT, view="Colony size", groups=ONE, settings={"method": "single_linkage"})
    # Single-linkage makes the lone cell a colony of its own, which has no area.
    assert (linked["wells"][0]["colonies"], linked["wells"][0]["cells_in_no_colony"], linked["wells"][0]["colonies_with_an_area"]) == (4, 0, 3)
    assert not any("from 4 cells" in n for n in linked["notes"])


def test_the_maps_have_every_cell_and_say_what_their_colors_are(draw):
    plain = draw("draw_spatial", timepoint_h=AT, view="Cell map", metric="GFP Mean Intensity",
                 groups=[{"name": "a", "wells": ["B01", "B03"]}])
    assert plain["metric"] == plain["coloured_by"] == "gfp_mean_intensity"
    assert _of(plain["wells"], well="B01")["metric"] == {"median": 234.0, "lowest": 224.0, "highest": 524.0, "cells": 28}
    assert _of(plain["wells"], well="B03")["metric"]["cells"] == 2
    assert any(n.startswith("Each well has a color scale of its own") for n in plain["notes"])
    assert any(n.endswith("The fields of a well are drawn over each other.") for n in plain["notes"])
    short = draw("draw_spatial", timepoint_h=AT, view="Cell map", metric="shape_eccentricity", groups=[{"name": "a", "wells": ["A01"]}])
    assert short["wells"][0]["cells_without_a_value"] == 1 and short["wells"][0]["metric"]["cells"] == 27
    assert not any("color scale of its own" in n for n in short["notes"])
    colonies = draw("draw_spatial", timepoint_h=AT, view="Colony map", groups=ONE)
    assert colonies["coloured_by"] == "colony" and colonies["wells"][0]["colonies"] == 3
    assert "Cells in no colony are gray." in colonies["notes"]
    inside = draw("draw_spatial", timepoint_h=AT, view="Intra-colony map", groups=ONE)
    assert inside["coloured_by"].startswith("distance from the middle") and inside["wells"][0]["cells_in_no_colony"] == 1


def test_a_measurement_is_compared_between_and_within_colonies(draw):
    drawn = draw("draw_spatial", timepoint_h=AT, view="Colony distribution", metric="gfp_mean_intensity", groups=ONE)
    row = drawn["wells"][0]
    # Colony medians 10 apart; in each, eight cells at one value and the middle one 50 above.
    assert row["colony_values"] == [{"colony": i, "cells": 9, "median": 224.0 + 10 * i} for i in range(3)] and row["colony_values_cut"] == 0
    assert row["variance_between_colonies"] == pytest.approx(200 / 3) and row["variance_within_colonies"] == pytest.approx(2500 * 8 / 81)
    between, within = 200 / 3 * 27 / 2, 2500 * 8 / 81 * 27 / 24
    assert row["icc"] == pytest.approx((between - within) / (between + 8 * within))
    assert drawn["groups_are"][0]["icc"]["mean_of_wells"] == pytest.approx(row["icc"])

    profile = draw("draw_spatial", timepoint_h=AT, view="Radial profile", metric="gfp_mean_intensity", groups=ONE)
    bins = {p["position"]: p for p in profile["wells"][0]["profile"]}
    assert (bins[0.05]["mean"], bins[0.05]["cells"]) == (284.0, 3) and bins[0.05]["sem_of_cells"] == pytest.approx(10 / 3 ** 0.5)
    assert (bins[0.75]["mean"], bins[0.75]["cells"]) == (234.0, 12) and bins[0.95]["mean"] == 234.0
    assert (bins[0.35]["mean"], bins[0.35]["sem_of_cells"], bins[0.35]["cells"]) == (None, None, 0)      # no cell there, which is not zero
    assert profile["groups_are"][0]["mean_at_0.05"]["mean_of_wells"] == 284.0 and profile["groups_are"][0]["mean_at_0.35"]["wells"] == 0

    edge = draw("draw_spatial", timepoint_h=AT, view="Boundary vs interior", metric="gfp_mean_intensity", groups=ONE)["wells"][0]
    # The three middle cells and, as the page counts them, the lone cell.
    assert edge["interior"] == {"mean": (274 + 284 + 294 + 524) / 4, "cells": 4} and edge["boundary"] == {"mean": 234.0, "cells": 24}
    assert edge["boundary_minus_interior"] == 234.0 - 344.0


def test_a_summary_has_every_timepoint_of_every_well(draw, refused):
    drawn = draw("draw_spatial", view="Summary", groups=[*GROUPS, {"name": "few", "wells": ["B03", "C01"]}],
                 settings={"summary_metric": "n_colonies"})
    assert [(r["well"], r["timepoint_h"], r["value"]) for r in drawn["values"][:4]] == [
        ("B02", 0.0, 3.0), ("B02", 24.0, 3.0), ("B01", 0.0, 3.0), ("B01", 24.0, 3.0)]
    few = [r for r in drawn["values"] if r["group"] == "few"]
    assert [(r["value"], r["cells"]) for r in few] == [(0.0, 2), (0.0, 2), (None, None), (None, None)]     # no colony is a count; no cells is none
    assert drawn["wells_not_drawn"] == [{"well": "C01", "why": NO_POSITIONS}]
    assert _of(drawn["groups_are"], group="few", timepoint_h=0.0)["wells"] == 1
    assert drawn["timepoints_h"] == [0.0, 24.0] and drawn["value_is"] == "Colony count"
    lines = draw("draw_spatial", view="Summary", metric="gfp_mean_intensity", groups=ONE,
                 settings={"summary_metric": "nnd_median", "summary_display": "line"})
    assert [r["value"] for r in lines["values"]] == [20.0, 20.0] and lines["unit"] == "px"
    assert "metric is used by ICC alone, and this figure shows another number." in lines["notes"]
    assert "metric must name one" in refused("draw_spatial", view="Summary", settings={"summary_metric": "icc"})
    assert "Summary draws every timepoint" in refused("draw_spatial", view="Summary", timepoint_h=AT)
    assert "Summary has nothing on it" in refused("draw_spatial", view="Summary", groups=[{"name": "few", "wells": ["B03"]}],
                                                  settings={"summary_metric": "hull_area_median"})


NO_POSITIONS = "Its table has no cell positions. They are measured with the shape features of a run."


def test_what_a_spatial_request_cannot_have_is_refused_by_name(refused):
    for change, said in (
            ({"metric": "gfp_mean_intensity"}, "Nearest neighbour does not use metric"),
            ({"view": "Intra-colony map", "metric": "gfp_mean_intensity"}, "it colors each cell by where in its colony it is"),
            ({"view": "Radial profile"}, "metric must name one. Available: gfp_mean_intensity"),
            ({"view": "Cell map", "metric": "brightness"}, "Unknown metric 'brightness'"),
            ({"settings": {"eps": 4}}, "it is of the views Colony map, Colony size,"),
            ({"settings": {"boundary": 4}}, "it is of the view Boundary vs interior, and this one is Nearest neighbour."),
            ({"settings": {"distances": "3d"}}, "only a dataset measured as whole Z volumes has distances in 3-D."),
            ({"settings": {"level": "colony"}}, "level is set by the request's own view"),
            ({"view": "Colony size", "settings": {"method": "single_linkage", "min_samples": 3}}, "single-linkage never leaves a cell out"),
            ({"view": "Colony size", "groups": [{"name": "few", "wells": ["B03"]}]}, "No colonies detected"),
            ({"cells": {"gates_to_be_on": ["g"]}}, "gates_to_be_on in cells changes nothing on the Spatial page")):
        assert said in refused("draw_spatial", **{"timepoint_h": AT, **change}), change


# ── what both share ────────────────────────────────────────────────────────

def test_cells_of_one_request_are_said_and_gone_at_the_next(draw):
    floor = {"inclusion_floors": {"gfp": 230.0}}
    # Of the last two colonies all cells, of the first the bright middle one, and the lone cell.
    few = draw("draw_spatial", timepoint_h=AT, groups=ONE, cells=floor)
    assert few["wells"][0]["cells"] == 20 and few["cells_counted"]["in_words"] == ["A cell counts only when its gfp is > 230."]
    assert few["cells_counted"]["for_this_request"][0]["value"] == 230.0
    assert draw("draw_multivariate", features=SHAPE[:2], timepoint_h=AT, groups=ONE, cells=floor)["cells"]["used"] == 20
    after = draw("draw_spatial", timepoint_h=AT, groups=ONE)
    assert after["wells"][0]["cells"] == 28 and "for_this_request" not in after["cells_counted"]


def test_a_request_leaves_the_dataset_and_the_next_answer_alone(worker, draw):
    def files():
        return {p: p.read_bytes() for p in worker.folder.rglob("*") if p.is_file() and ".aw_parquet" not in p.parts}

    before = files()
    first = draw("draw_spatial", timepoint_h=AT, view="Colony size", groups=ONE)
    changed = draw("draw_spatial", timepoint_h=AT, view="Colony size", groups=ONE, settings={"eps": 2.0, "tick_label_size": 14})
    assert changed["wells"][0]["joined_within"] == 40.0 and [r["name"] for r in changed["settings_in_force"]] == ["eps", "tick_label_size"]
    assert draw("draw_spatial", timepoint_h=AT, view="Colony size", groups=ONE) == first
    pca = draw("draw_multivariate", features=SHAPE, timepoint_h=AT)
    draw("draw_multivariate", features=SHAPE, view="Clustering", timepoint_h=0.0, settings={"standardize": False})
    assert draw("draw_multivariate", features=SHAPE, timepoint_h=AT) == pca
    assert files() == before


def test_a_setting_that_changes_nothing_says_so(draw):
    drawn = draw("draw_spatial", timepoint_h=AT, view="Cell map", groups=ONE, settings={"time_shift": 3.0, "title_size": 20})
    said = {row["name"]: row.get("changed_nothing", False) for row in drawn["settings_in_force"]}
    assert said == {"time_shift": True, "title_size": False}


def test_what_can_be_set_is_listed_for_the_view_asked_for(worker, refused):
    def listed(kind, **params):
        reply = worker.ask("list_settings", kind=kind, **params)
        assert reply["ok"], reply
        return reply["result"]

    page = listed("Multivariate")
    assert page["features"]["Shape"][:2] == SHAPE[:2] and page["view"] == "Correlation"
    assert page["set_by_a_field"] == {"features": "features", "facet_value": "features", "timepoint": "timepoint_h"}
    rows = {r["name"]: r for r in listed("Multivariate", group="What is plotted", settings={"view": "Dimension reduction"})["settings"]}
    assert "not_now" in rows["cluster_count"] and "not_now" not in rows["color_by"] and rows["color_by"]["value"] == "group"
    there = {r["name"]: r for r in listed("Multivariate", group="What is plotted", settings={"view": "Clustering"})["settings"]}
    assert "not_now" not in there["cluster_count"] and there["cluster_count"]["default"] == 4
    assert listed("Spatial")["metrics"][0] == "gfp_mean_intensity"
    spatial = {r["name"]: r for r in listed("Spatial", group="What is plotted", settings={"view": "Colony size"})["settings"]}
    assert "not_now" not in spatial["eps"] and spatial["eps"]["value"] == 3.0 and "not_now" in spatial["boundary"]
    for params, said in (({"channel": "gfp"}, "Spatial does not depend on a channel"), ({"settings": {"view": "x"}}, "Unknown view 'x'")):
        reply = worker.ask("list_settings", kind="Spatial", **params)
        assert said in reply["error"]["message"]


def test_every_view_is_a_picture_that_save_plot_keeps(worker):
    from typing import get_args

    from PIL import Image

    needs = {"Colony distribution", "Radial profile", "Boundary vs interior"}
    seen = set()
    for view in get_args(SpatialView):
        reply = worker.ask("draw_spatial", groups=ONE, view=view, timepoint_h=None if view == "Summary" else AT,
                           metric="gfp_mean_intensity" if view in needs else None)
        picture = base64.b64decode(reply["result"]["png"])
        assert Image.open(io.BytesIO(picture)).width > 300
        seen.add(picture)
    assert len(seen) == 10                  # ten views, ten pictures
    drawn = worker.ask("draw_multivariate", features=SHAPE, groups=GROUPS, view="Dimension reduction", timepoint_h=AT, settings={"color_by": "well"})["result"]
    saved = worker.ask("save_plot", figure_id=drawn["figure_id"], title="Shapes")
    assert saved["ok"], saved
    caption = saved["result"].get("caption") or str(saved["result"])
    for part in ("Multivariate: Dimension reduction, at 24 h", "drug (B02, B01)", "PCA of 3 features, 111 cells", "Color by"):
        assert part in caption, (part, caption)
    assert worker.ask("remove_saved_plot", plot_id=saved["result"]["plot_id"])["ok"]
