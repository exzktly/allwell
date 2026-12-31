"""``sort_by`` as a list of keys in ``cell_images`` and ``read_cells``, against the Cell Browser's sort rows."""

from __future__ import annotations

import pandas as pd
import pytest

from agent import protocol as P
from review.domain.multi_key_sort import KeyColumn, sorted_positions
from tests._agent_request_case import agent_case
from tests._minimal_shell import build_page, load_dataset, minimal_shell
from tests.fixtures.compare_dataset import build_compare_dataset
from tests.test_agent_cell_images import GFP, MEAN, _write, which
from tests.test_agent_field_image import opened

COL = "gfp_mean_intensity"


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    root = tmp_path_factory.mktemp("multi-sort") / "plate"
    _write(root)
    return root


@pytest.fixture
def case(qtbot, plate):
    with agent_case(opened(qtbot, plate), plate / "out") as case:
        yield case


@pytest.fixture(scope="module")
def measured(plate) -> pd.DataFrame:
    return pd.concat([pd.read_csv(f, dtype={"fov": str}) for f in sorted((plate / "out").glob("measurements_*.csv"))],
                     ignore_index=True)


def cells_in_order(case, **asked) -> list[tuple]:
    return which(case.ask("cell_images", channels=GFP, outlines=False, **asked)["drawn"])


def _key(prop: str, highest: bool) -> dict:
    return {"property": prop, "highest_first": highest}


@pytest.mark.parametrize("hours_high, mean_high", [(False, True), (True, False)])
def test_the_second_key_orders_the_cells_that_tie_on_the_first(case, measured, hours_high, mean_high):
    drawn = case.ask("cell_images", channels=GFP, outlines=False,
                     sort_by=[_key("Timepoint", hours_high), _key(MEAN, mean_high)])["drawn"]
    have = measured.sort_values(["timepoint_hours", COL], ascending=[not hours_high, not mean_high], kind="stable",
                                na_position="last")
    want = [(r.well, str(r.fov), r.timepoint_hours, r.nucleus_id) for r in have.itertuples()]
    assert which(drawn) == want[:len(which(drawn))] and len(which(drawn)) == 24
    ends = ("highest" if hours_high else "lowest", "highest" if mean_high else "lowest")
    assert drawn["order"] == f"Timepoint, {ends[0]} first; then {MEAN}, {ends[1]} first; a cell without a value comes last"
    assert COL in drawn["properties"]


def test_one_key_in_a_list_is_the_old_single_form(case):
    single = case.ask("cell_images", channels=GFP, outlines=False, sort_by=MEAN, highest_first=False)["drawn"]
    listed = case.ask("cell_images", channels=GFP, outlines=False, sort_by=[_key(MEAN, False)])["drawn"]
    assert which(single) == which(listed) and single["order"] == listed["order"] == f"{MEAN}, lowest first; a cell without a value comes last"
    plain = cells_in_order(case)
    assert cells_in_order(case, sort_by=[]) == plain and which(single) != plain


def test_named_cells_take_the_keys_too(case):
    cells = [{"well": "A01", "fov": "1", "timepoint_h": h, "cell": c} for h, c in ((48.0, 1), (24.0, 2), (24.0, 1))]
    assert cells_in_order(case, cells=cells) == [("A01", "1", 48.0, 1), ("A01", "1", 24.0, 2), ("A01", "1", 24.0, 1)]
    got = cells_in_order(case, cells=cells, sort_by=[_key("Timepoint", False), _key(MEAN, False)])
    assert got == [("A01", "1", 24.0, 2), ("A01", "1", 24.0, 1), ("A01", "1", 48.0, 1)]


def test_refusals(case):
    keys = [_key(MEAN, True)]
    for method in ("cell_images", "read_cells"):
        said = case.refused(method, sort_by=keys, highest_first=False)
        assert "In a list each key has its own" in said
        assert "sort_by must be str" in case.refused(method, sort_by=3)
        assert "sort_by[0] needs property" in case.refused(method, sort_by=[{}])
        assert "Unknown" in case.refused(method, sort_by=[_key(COL, True), _key("nope", True)])
    assert "follow says which cells" in case.refused("cell_images", sort_by=keys, follow={"well": "A01", "fov": "1", "timepoint_h": 24.0,
                                                                                        "cell": 1})
    assert "there is no sort_by" in case.refused("cell_images", sort_by=[], highest_first=False)


@pytest.fixture(scope="module")
def compare(tmp_path_factory):
    folder = build_compare_dataset(tmp_path_factory.mktemp("multi-sort-rows") / "plate")
    table = pd.read_csv(folder / "mini_B01.csv")
    table.loc[table.nucleus_id == 2, COL] = None
    table["filename"] = "a.tif"
    table.to_csv(folder / "mini_B01.csv", index=False)
    return folder


@pytest.fixture
def rows(qtbot, compare):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, compare)
    with agent_case(ctx, compare) as case:
        yield case


def _all(rows, **asked) -> list[dict]:
    out, skip = [], 0
    while True:
        got = rows.ask("read_cells", columns=["area_px", COL], count=200, skip=skip, **asked)
        out += [dict(zip(got["columns"], r, strict=True)) for r in got["rows"]]
        skip += len(got["rows"])
        if not got["rows_not_listed"]:
            return out


@pytest.mark.parametrize("highest", [True, False])
@pytest.mark.parametrize("column", ["area_px", COL])
def test_one_column_is_ordered_as_it_was_before(rows, column, highest):
    """Against what ``sort_values`` gave the single form: stable, so ties keep the table's order, and no value last."""
    was = pd.DataFrame(_all(rows)).sort_values(column, ascending=not highest, kind="stable", na_position="last")
    got = pd.DataFrame(_all(rows, sort_by=column, highest_first=highest))
    assert was[column].duplicated().any()
    pd.testing.assert_frame_equal(got.reset_index(drop=True), was.reset_index(drop=True))


@pytest.mark.parametrize("first_high, second_high", [(True, False), (False, True)])
def test_rows_that_tie_on_the_first_column_are_ordered_by_the_second(rows, first_high, second_high):
    was = pd.DataFrame(_all(rows)).sort_values(["area_px", COL], ascending=[not first_high, not second_high], kind="stable",
                                               na_position="last")
    got = pd.DataFrame(_all(rows, sort_by=[_key("area_px", first_high), _key(COL, second_high)]))
    assert was["area_px"].duplicated().any()
    pd.testing.assert_frame_equal(got.reset_index(drop=True), was.reset_index(drop=True))
    one = pd.DataFrame(_all(rows, sort_by="area_px", highest_first=first_high))
    assert list(one[COL]) != list(got[COL]), "the fixture must be one where the second key changes the order"


@pytest.mark.parametrize("first_high, second_high", [(False, True), (True, False)])
def test_the_cell_browsers_sort_rows_and_the_request_give_one_order(qtbot, plate, first_high, second_high):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton

    ctx, _window, frame, bands = build_page(qtbot, "Cell Browser", plate / "out")
    ctx.state.dataset.in_dir = plate / "in"
    browser = ctx.runtime.cell_browser
    add = next(b for w in (frame, *bands.values()) if hasattr(w, "findChildren") for b in w.findChildren(QPushButton)
               if b.text() == "Add sort key")
    for field, high in (("timepoint", first_high), (COL, second_high)):
        qtbot.mouseClick(add, Qt.LeftButton)
        combo, direction = browser.sort_rows[-1]
        combo.setCurrentIndex(combo.findData(field))
        direction.setCurrentByData("desc" if high else "asc")
    for selections in (browser.tp_selections, browser.fov_selections):
        selections.update(dict.fromkeys(selections, True))
    qtbot.mouseClick(ctx.widgets.get("_cell_browser_generate_btn"), Qt.LeftButton)
    page = [(c.well, c.fov, c.timepoint_h, int(float(c.nucleus_id))) for c in browser.state.cells]
    with agent_case(ctx, plate / "out") as case:
        asked = cells_in_order(case, sort_by=[_key("Timepoint", first_high), _key(MEAN, second_high)])
    assert len(page) == 24 and asked == page


def test_a_later_key_breaks_ties_and_no_value_is_last_in_either_direction():
    first = KeyColumn([2, 1, 2, 1, None], ascending=True)
    second = KeyColumn([5.0, float("nan"), 7.0, 3.0, 1.0], ascending=False)
    assert sorted_positions(5, [first, second]) == [3, 1, 2, 0, 4]
    assert sorted_positions(5, [second]) == [2, 0, 3, 4, 1]
    assert sorted_positions(3, []) == [0, 1, 2]
