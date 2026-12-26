"""``agent.read_cells`` against the tables themselves."""

from __future__ import annotations

import json

import pandas as pd
import pytest

from agent import protocol as P
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.compare_dataset import build_compare_dataset

GFP = "gfp_mean_intensity"


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    folder = build_compare_dataset(tmp_path_factory.mktemp("cells") / "plate")
    table = pd.read_csv(folder / "mini_B01.csv")
    table["Included"] = (table.nucleus_id != 1).astype(int)
    table["my_score"] = table.nucleus_id * 2
    table["filename"] = ["odd.tif" if k % 2 else "even.tif" for k in table.nucleus_id]
    table.loc[table.nucleus_id == 2, GFP] = None
    table.to_csv(folder / "mini_B01.csv", index=False)
    return folder


@pytest.fixture
def ctx(qtbot, plate):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, plate)
    return ctx


@pytest.fixture(scope="module")
def table(plate):
    return pd.concat([pd.read_csv(f, dtype={"fov": str}) for f in sorted(plate.glob("mini_*.csv"))], ignore_index=True)


def ask(ctx, **asked) -> dict:
    return json.loads(P.encode_result(1, ctx.features.query("agent.read_cells", ctx, P.read_params(P.ReadCells, asked))))["result"]


def records(got) -> list[dict]:
    return [dict(zip(got["columns"], row, strict=True)) for row in got["rows"]]


def test_the_rows_are_the_tables_and_the_summary_is_of_all_that_matched(ctx, table):
    got = ask(ctx, wells=["A01", "A03"], timepoints_h=[24.0], where=[{"property": GFP, "low": 60.0, "high": 80.0}], count=3)
    here = table[table.well.isin(["A01", "A03"]) & (table.timepoint_hours == 24) & table[GFP].between(60, 80)]
    assert len(here) > 4 and (got["matched"], got["rows_not_listed"]) == (len(here), len(here) - 3)
    assert got["matched_by_well"] == here.well.value_counts().to_dict()
    assert got["columns"] == ["well", "field", "timepoint_h", "cell", "counted", "area_px", GFP, "mcherry_mean_intensity", "dapi_mean_intensity"]
    for row, (_i, want) in zip(records(got), here.iterrows(), strict=False):
        assert (row["well"], row["field"], row["cell"], row[GFP]) == (want.well, want.fov, want.nucleus_id, want[GFP])
    told = got["summary_of_all_matched"][GFP]
    assert (told["n"], told["mean"], told["sd"], told["median"], told["min"], told["max"]) == pytest.approx(
        (len(here), here[GFP].mean(), here[GFP].std(), here[GFP].median(), here[GFP].min(), here[GFP].max()))
    assert (told["p10"], told["p90"]) == pytest.approx((here[GFP].quantile(0.1), here[GFP].quantile(0.9)))
    assert {GFP, "area_px"} <= set(got["columns_there_are"]) and "compare_groups" in got["notes"][0]


def test_rows_left_out_of_the_results_are_shown_and_said_or_left_out_when_asked(ctx):
    got = ask(ctx, wells=["B01"], timepoints_h=[0.0], columns=["area_px"])
    assert (got["matched"], got["of_them_counted_in_results"]) == (13, 11)
    assert [r["cell"] for r in records(got) if not r["counted"]] == [1, 1]
    assert got["columns_there_are"] is None
    only = ask(ctx, wells=["B01"], timepoints_h=[0.0], columns=["area_px"], counted_only=True)
    assert only["matched"] == only["of_them_counted_in_results"] == 11


def test_a_missing_value_is_none_in_no_range_and_last_in_the_order(ctx):
    got = ask(ctx, wells=["B01"], timepoints_h=[24.0], columns=[GFP, "filename"], sort_by="GFP Mean Intensity")
    values = [r[GFP] for r in records(got)]
    assert values[-2:] == [None, None] and values[:-2] == sorted(values[:-2], reverse=True)
    assert got["summary_of_all_matched"][GFP]["without_a_value"] == 2 and "filename" not in got["summary_of_all_matched"]
    assert {r["filename"] for r in records(got)} == {"odd.tif", "even.tif"}
    low = [r[GFP] for r in records(ask(ctx, wells=["B01"], timepoints_h=[24.0], columns=[GFP], sort_by=GFP, highest_first=False))]
    assert low[:-2] == values[:-2][::-1] and low[-2:] == [None, None]
    assert ask(ctx, wells=["B01"], timepoints_h=[24.0], where=[{"property": GFP, "low": -1e9}])["matched"] == 11


def test_a_column_that_only_some_wells_have_is_empty_in_the_others(ctx):
    got = ask(ctx, wells=["A01", "B01"], timepoints_h=[24.0], columns=["my_score"], count=200)
    assert {r["my_score"] for r in records(got) if r["well"] == "A01"} == {None}
    assert {r["my_score"] for r in records(got) if r["well"] == "B01"} >= {2, 4}


def test_fields_pages_and_nothing_found(ctx, table):
    got = ask(ctx, wells=["C01"], fovs=["2"], timepoints_h=[24.0], count=2, skip=1)
    assert [(r["field"], r["cell"]) for r in records(got)] == [("2", 2), ("2", 3)] and (got["matched"], got["rows_not_listed"]) == (4, 2)
    none = ask(ctx, where=[{"property": GFP, "low": 1e9}])
    assert (none["matched"], none["rows"], none["summary_of_all_matched"], none["matched_by_well"]) == (0, [], {}, {})
    assert ask(ctx, count=1)["matched"] == len(table)


@pytest.mark.parametrize("asked, says", [
    ({"wells": ["H12"]}, "Unknown well 'H12'"), ({"columns": ["nope"]}, "Unknown column 'nope'"), ({"timepoints_h": [7.0]}, "Unknown timepoint"),
    ({"fovs": ["9"]}, "Unknown field '9'"), ({"count": 0}, "from 1 to 200"), ({"count": 201}, "from 1 to 200"), ({"skip": -1}, "negative"),
    ({"skip": 10000}, "passes over"), ({"where": [{"property": GFP}]}, "choose nothing"),
    ({"wells": ["B01"], "where": [{"property": "filename", "low": 1.0}]}, "holds words"),
    ({"wells": ["B01"], "sort_by": "filename"}, "gives no order"),
])
def test_what_cannot_be_read_is_refused(ctx, asked, says):
    with pytest.raises(P.Refused, match=says):
        ask(ctx, **asked)


def test_a_well_that_cannot_be_read_is_named(ctx, monkeypatch):
    from review.features.agent import read_cells as R

    was = R.get_rows
    monkeypatch.setattr(R, "get_rows", lambda ctx, well: None if well == "A01" else was(ctx, well))
    assert ask(ctx, wells=["A01", "A02"])["wells_that_could_not_be_read"] == ["A01"]
    with pytest.raises(P.Refused, match="A01 could not be read"):
        ask(ctx, wells=["A01"])


def test_a_ratio_is_a_column_by_its_name(ctx, table, monkeypatch):
    from review.domain.ratio_models import RatioMetric

    ratio = RatioMetric("G/R", "gfp", "mean_intensity", "mcherry", "mean_intensity", epsilon=1.0)
    monkeypatch.setattr(ctx.state.channel, "ratio_index", {ratio.key(): ratio})
    got = ask(ctx, wells=["A01"], timepoints_h=[24.0], columns=["G/R"], count=200)
    here = table[(table.well == "A01") & (table.timepoint_hours == 24)]
    assert [r[ratio.key()] for r in records(got)] == pytest.approx(list(here[GFP] / here.mcherry_mean_intensity.clip(lower=1.0)))



def test_a_column_without_any_value_says_so(ctx):
    got = ask(ctx, wells=["A01", "B01"], timepoints_h=[24.0], columns=["my_score"], where=[{"property": "area_px", "low": 0.0}], fovs=["1"])
    empty = _summary_of([float("nan")] * 3)
    assert got["summary_of_all_matched"]["my_score"]["without_a_value"] == got["matched_by_well"]["A01"]
    assert empty == {"n": 0, "without_a_value": 3}


def _summary_of(values) -> dict:
    from review.features.agent.read_cells import _summary

    return _summary(pd.Series(values))
