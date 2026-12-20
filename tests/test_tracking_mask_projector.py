"""Row M2: a well's saved mask edits reach every page, through the row cache (decision D10).

The Tracking feature registers a cache projector (``review/features/tracking/_mask_projector.py``) that writes the
well's mask edits onto the per-cell frame every Review page reads: a removed cell is excluded by ``MaskEdit_Pass``, a
reshaped cell's measurements are the re-measured ones and a created cell is a row. The tests below drive that through the
real cache path (``data_loading.get_rows`` / ``narrow_rows`` on a real ``AppState`` with the real registry) and read what a
page that knows nothing about tracking reads: the values the histogram's collector returns.

The dataset is ``tests/fixtures/tracked_dataset.py``'s, one well and one field, with its raw images (``in/A01.zip``) and a
``pipeline_info.json`` that records how the run measured. At ``00h00m`` nucleus 2 is a 5 x 5 square of ``1000`` centred at
``(24, 12)`` (rows 22 to 26, columns 10 to 14) on a background of ``100``, so a polygon inside it measures exactly ``1000`` and
one outside every cell exactly ``100``: the expected numbers below are counted by hand, not computed by the code under
test. The run corrected nothing (no top-hat, background ``none``), which is what makes them exact.

Every expectation names the wrong implementation it excludes (CLAUDE.md §7.8).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("pyarrow.parquet")
pytest.importorskip("tifffile")

from pipeline import track_tables as tt  # noqa: E402
from review.data import data_loading as dl  # noqa: E402
from review.data import effective_mask, track_store  # noqa: E402
from review.persistence import mask_edits as mask_file  # noqa: E402
from tests.fixtures.tracked_dataset import SCHEMA, SEPARATOR, build_tracked_dataset  # noqa: E402

WELL = "A01"
FIRST = "00h00m"
VALUE = "gfp_mean_intensity"
#: rows 22 to 24, columns 10 to 12: the top-left 3 x 3 of nucleus 2's 5 x 5 square (x, y vertices on pixel edges)
INSIDE_NUCLEUS_2 = [[10, 22], [13, 22], [13, 25], [10, 25]]
#: rows 50 to 55, columns 50 to 55: no cell at ``00h00m``
EMPTY_GROUND = [[50, 50], [56, 50], [56, 56], [50, 56]]


class World:
    """One dataset, its context, and helpers to edit it the way the editor's writers do."""

    def __init__(self, ctx, ds, csv: Path):
        self.ctx, self.ds, self.csv = ctx, ds, csv

    @property
    def out_dir(self) -> Path:
        return self.ds.out_dir

    def rows(self) -> pd.DataFrame:
        return dl.get_rows(self.ctx, WELL)

    def reload(self) -> pd.DataFrame:
        """What the editor's last step does after it writes: the store forgets the well and the frame is read again."""
        from review.features.tracking._mask_projector import refresh_well

        refresh_well(self.ctx, WELL)
        return self.rows()

    def op(self, kind: str, **keys) -> dict:
        sums = tt.frame_checksums(self.out_dir / f"{WELL}_out.zip", schema=SCHEMA, sep=SEPARATOR)
        return {"op": kind, "fov": "001", "timepoint": FIRST, "frames": {FIRST: sums[("001", FIRST)]},
                "source": "all-well", "batch": "b1", **keys}

    def write(self, *ops: dict) -> list[str]:
        return mask_file.append_ops(self.out_dir, WELL, ops)

    def next_label(self) -> int:
        archive = self.out_dir / f"{WELL}_out.zip"
        member = effective_mask.frame_index(archive, schema=SCHEMA, sep=SEPARATOR)[("1", FIRST)].member
        original = effective_mask.read_label_frame(archive, member)
        return mask_file.mint_label(self.out_dir, WELL, "001", FIRST, original)

    def values(self, frame: pd.DataFrame | None = None) -> np.ndarray:
        """What the histogram's collector returns for the well: the included cells' values of *VALUE*."""
        return dl._all_fluor_values_filtered(self.rows() if frame is None else frame, val_col=VALUE)


def _need(frame: pd.DataFrame, *columns: str) -> None:
    missing = [c for c in columns if c not in frame.columns]
    assert not missing, f"the frame has no {missing}: the mask edits were not projected onto it"


def _cell(frame: pd.DataFrame, nucleus: int, timepoint: str = FIRST) -> pd.Series:
    hit = frame[(frame["timepoint"].astype(str) == timepoint) & (pd.to_numeric(frame["nucleus_id"]) == nucleus)]
    assert len(hit) == 1, f"{len(hit)} rows for nucleus {nucleus} at {timepoint}"
    return hit.iloc[0]


def _build(tmp_path: Path, **dataset) -> World:
    from review.core.app_runtime import AppRuntime
    from review.core.app_state import AppState
    from review.core.event_bus import EventBus
    from review.core.widget_registry import WidgetRegistry
    from review.data.well_repository import WellRepository
    from review.features.registry import attach_feature_state, build_feature_registry
    from review.viewer_context import ViewerContext

    from pipeline.cli_args import build_parser
    from pipeline.zstack_volume import resolve_background_radius

    ds = build_tracked_dataset(tmp_path / "ds", wells=(WELL,), fovs=("001",), n_timepoints=4, gap_fov=None,
                               with_images=True, **dataset)
    # the sidecar says how the run measured: nothing corrected, so a cell's numbers are its pixels' own
    args = build_parser().parse_args([
        "--input_dir", "x", "--output_dir", "y", "--nuclear_token", "DAPI", "--fluor_tokens", "GFP",
        "--no_tophat_nir", "--no_tophat_fluor", "--background", "none", "--no_focus_metric"])
    resolve_background_radius(args, args.input_dir)   # a real sidecar states the radii the run settled, never a blank
    info_path = ds.out_dir / "pipeline_info.json"
    info = json.loads(info_path.read_text())
    info["fluor_tokens"] = ["GFP"]
    if dataset.get("depth"):                          # a whole-volume run: its ``z`` block, as the tracked-dataset fixture writes none
        info["z"] = {"handling": "volume", "planes_total": dataset["depth"], "plane_indices": list(range(dataset["depth"]))}
    info["execution_options"] = json.loads(json.dumps(vars(args), default=str))
    info_path.write_text(json.dumps(info))
    csv = ds.out_dir / f"measurements_{WELL}.csv"
    table = pd.read_csv(csv)
    table["gfp_total_intensity"] = table["gfp_mean_intensity"] * 25.0
    table["qc_region_area"] = 25.0                    # the run's value for a cell alone in its region (a 5 x 5 square)
    table["qc_touches_border"] = 0                    # an integer column the re-measurement fills
    table["w3cy5_smfish_count"] = 3                   # an integer column it does not (counted inside the old outline)
    table.to_csv(csv, index=False)

    build_feature_registry()                          # registers the projectors and their declarations
    state = AppState()
    attach_feature_state(state)
    state.dataset.data_dir = ds.out_dir
    state.dataset.in_dir = ds.in_dir
    state.dataset.well_paths = {WELL: csv}
    state.dataset.pipeline_info = info
    state.dataset.fov_integrity = {}
    store: dict = {}
    ctx = ViewerContext(state=state, bus=EventBus(), widgets=WidgetRegistry(None, store=store),
                        runtime=AppRuntime(None, store=store))
    state.repo = WellRepository(ctx)
    dl.read_well_frame(csv)                           # fills the Parquet cache, which the narrow path needs
    return World(ctx, ds, csv)


@pytest.fixture
def world(tmp_path):
    from review.features.tracking import _mask_projector

    track_store.clear_memo()
    _mask_projector.forget()
    yield _build(tmp_path)
    track_store.clear_memo()
    _mask_projector.forget()


@pytest.fixture
def volume_world(tmp_path):
    from review.features.tracking import _mask_projector

    track_store.clear_memo()
    _mask_projector.forget()
    yield _build(tmp_path, depth=5, z_step_um=1.0, pixel_size_um=0.75)
    track_store.clear_memo()
    _mask_projector.forget()


# -- a removed cell leaves every page --------------------------------------------------------------------------------


def test_a_mask_delete_removes_the_cell_from_the_values_a_page_that_knows_nothing_of_tracking_reads(world):
    """The row's evidence. The histogram's collector (``_all_fluor_values_filtered``) takes the cell out; excluding it
    in the viewer only, or deleting its row, or leaving the verdict off the chokepoint, each fail this."""
    before = world.rows()
    n_before = len(before)
    value = float(_cell(before, 2)[VALUE])
    values_before = np.sort(world.values())
    assert value in values_before and "MaskEdit_Pass" not in before.columns

    world.write(world.op("delete", label=2))
    after = world.reload()

    values_after = np.sort(world.values(after))
    expected = np.delete(values_before, int(np.flatnonzero(values_before == value)[0]))
    assert values_after.tolist() == expected.tolist()          # exactly the one value gone, every other untouched
    assert len(after) == n_before, "the cell keeps its row: it is excluded, not forgotten (its why-removed layer)"
    assert "MaskEdit_Pass" in after.columns
    assert int(_cell(after, 2)["MaskEdit_Pass"]) == 0
    assert int((after["MaskEdit_Pass"] == 0).sum()) == 1


def test_the_narrow_read_a_plate_wide_page_takes_excludes_the_same_cell(world):
    """Aggregates read narrowly (``narrow_rows``) and run the projector on that frame; a narrow frame that missed the
    verdict would count the removed cell."""
    from review.data.narrow_rows import narrow_rows

    world.write(world.op("delete", label=2))
    world.reload()
    full = np.sort(world.values())
    world.ctx.state.dataset.cache.clear()
    narrow = narrow_rows(world.ctx, WELL, {VALUE, "area_px", "timepoint_hours"})
    assert world.ctx.state.dataset.cache.get(WELL) is None, "a narrow frame never enters the row cache"
    assert len(narrow.columns) < len(world.rows().columns), "the read was narrow"
    world.ctx.state.dataset.cache.clear()
    assert np.sort(dl._all_fluor_values_filtered(narrow, val_col=VALUE)).tolist() == full.tolist()


def test_a_verdict_a_file_carries_is_read_narrowly_only_because_the_projector_declares_it(world):
    """Left by row M4: a ``MaskEdit_Pass`` column in a well file is applied by the full read, and by the narrow read only
    when a projector declares it (``narrow_rows.verdict_columns``). A projector registered without the declaration
    sends the narrow read to the whole frame, which is the safe direction, so this also asserts the read was narrow."""
    from review.data.narrow_rows import narrow_rows, verdict_columns

    table = pd.read_csv(world.csv)
    table["MaskEdit_Pass"] = 1
    table.loc[table.index[3], "MaskEdit_Pass"] = 0
    table.to_csv(world.csv, index=False)
    dl.read_well_frame(world.csv)
    world.ctx.state.dataset.cache.clear()
    full = world.rows()
    assert int((dl.df_included_mask(full) == False).sum()) == 1                       # noqa: E712
    assert "MaskEdit_Pass" in (verdict_columns(world.ctx, WELL) or ())
    world.ctx.state.dataset.cache.clear()
    narrow = narrow_rows(world.ctx, WELL, {VALUE})
    assert len(narrow.columns) < len(full.columns), "the read was narrow"
    assert int((dl.df_included_mask(narrow) == False).sum()) == 1                     # noqa: E712


# -- a reshaped cell's numbers are the re-measured ones ----------------------------------------------------------------


def test_a_redrawn_cell_s_measurements_are_overwritten_with_the_values_counted_by_hand(world):
    before = world.rows().copy()
    original = _cell(before, 2)
    assert original["area_px"] == 25 and original[VALUE] != 1000.0, "the fixture's cell is not already the redrawn one"

    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    after = world.reload()
    cell = _cell(after, 2)
    _need(after, "mask_edited")

    assert cell["area_px"] == 9                                   # 3 x 3 pixels counted on the grid
    assert cell[VALUE] == 1000.0 and cell["gfp_total_intensity"] == 9000.0   # every pixel is 1000
    assert (cell["shape_centroid_row"], cell["shape_centroid_col"]) == (23.0, 11.0)   # rows 22..24, columns 10..12
    assert int(cell["mask_edited"]) == 1
    assert int(after["mask_edited"].sum()) == 1, "only the reshaped cell is marked"
    assert "mask_created" not in after.columns and "MaskEdit_Pass" not in after.columns


def test_a_reshaped_cell_keeps_no_number_from_its_old_outline(world):
    """A column the re-measurement does not produce is NaN on the reshaped row, never the old value: ``dapi_mean_intensity``
    (the run's fluor tokens are GFP only) and the integer smFISH count, counted inside the previous outline."""
    before = world.rows().copy()
    assert _cell(before, 2)["dapi_mean_intensity"] == 50.0 and _cell(before, 2)["w3cy5_smfish_count"] == 3
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    cell = _cell(world.reload(), 2)
    assert np.isnan(cell["dapi_mean_intensity"]) and np.isnan(cell["w3cy5_smfish_count"])


def test_every_cell_a_redraw_did_not_touch_keeps_exactly_the_values_it_had(world):
    """Overwriting by position, not by column: a projector that wrote the new values into every row of the field
    (or of the frame) leaves the edited cell right and fails here."""
    before = world.rows().copy()
    n = len(before)
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    after = world.reload()
    keep = [i for i in range(n) if int(pd.to_numeric(before["nucleus_id"]).iloc[i]) != 2
            or str(before["timepoint"].iloc[i]) != FIRST]
    pd.testing.assert_frame_equal(after.iloc[keep][list(before.columns)], before.iloc[keep], check_dtype=False)   # the integer smFISH count widened to float for its NaN


# -- a created cell is a row -----------------------------------------------------------------------------------------


def _add_square(world) -> int:
    label = world.next_label()
    world.write(world.op("add", label=label, polygon=EMPTY_GROUND))
    return label


def test_a_created_cell_is_appended_with_its_measured_values_and_nan_where_nothing_was_measured(world):
    before = world.rows().copy()
    n = len(before)
    label = _add_square(world)
    after = world.reload()

    assert len(after) == n + 1
    _need(after, "mask_edited", "mask_created")
    assert after.index.tolist() == list(range(n + 1)), "appended after the CSV's rows, in place"
    row = after.iloc[-1]
    same_frame = before[before["timepoint"].astype(str) == FIRST]
    assert int(row["nucleus_id"]) == label and label not in set(pd.to_numeric(same_frame["nucleus_id"]))
    assert row["area_px"] == 36 and row[VALUE] == 100.0 and row["gfp_total_intensity"] == 3600.0   # 6 x 6 of background
    assert (row["shape_centroid_row"], row["shape_centroid_col"]) == (52.5, 52.5)
    assert row["fov"] == before["fov"].iloc[0] and row["timepoint"] == FIRST and row["well"] == WELL
    assert row["filename"] == before["filename"].iloc[0] and row["timepoint_hours"] == 0.0
    assert row["Included"] == 1
    assert np.isnan(row["dapi_mean_intensity"]) and np.isnan(row["w3cy5_smfish_count"]), "not measured is NaN, never 0"
    assert int(row["mask_created"]) == 1 and int(row["mask_edited"]) == 1
    assert int(after["mask_created"].sum()) == 1 and int(after["mask_edited"].sum()) == 1


def test_growing_the_frame_keeps_the_old_rows_and_the_dtypes_that_can_be_kept(world):
    before = world.rows().copy()
    before_dtypes = before.dtypes
    _add_square(world)
    after = world.reload()
    n = len(before)
    # the CSV's own columns: a track column is a join, and the new cell is a track of its own (the store numbers it)
    csv_columns = list(pd.read_csv(world.csv).columns)
    pd.testing.assert_frame_equal(after.iloc[:n][csv_columns], before[csv_columns], check_dtype=False)
    for column in csv_columns:
        if before_dtypes[column] != after[column].dtype:
            # the only change allowed: an integer column that had to hold a NaN is a float, old values equal
            assert pd.api.types.is_integer_dtype(before_dtypes[column]) and after[column].dtype == np.float64, column
            assert (after[column].iloc[:n].to_numpy() == before[column].to_numpy()).all(), column
        assert not (after[column].dtype == np.dtype(object) and before_dtypes[column] != np.dtype(object)), f"{column} became object"
    assert after["area_px"].dtype == before_dtypes["area_px"], "an integer column given integers stays an integer"
    assert after["qc_touches_border"].dtype == before_dtypes["qc_touches_border"]
    assert after["Included"].dtype == before_dtypes["Included"]
    assert str(after["fov"].dtype) == str(before_dtypes["fov"]), "a categorical text column stays what it was"


def test_the_row_a_created_cell_gets_is_the_same_after_the_well_is_evicted_and_read_again(world):
    """The scatter pools store row indices and map them back with ``df.loc[idx]``: the labels of the rows must not
    depend on when the well was read."""
    label = _add_square(world)
    first = world.reload()
    index_of = int(first.index[pd.to_numeric(first["nucleus_id"]) == label][0])
    world.ctx.state.dataset.cache.clear()
    second = world.rows()
    assert int(second.index[pd.to_numeric(second["nucleus_id"]) == label][0]) == index_of
    assert int(pd.to_numeric(second.loc[index_of, "nucleus_id"])) == label
    world.ctx.state.dataset.cache.clear()
    from review.data.narrow_rows import narrow_rows
    narrow = narrow_rows(world.ctx, WELL, {VALUE})
    assert int(narrow.index[pd.to_numeric(narrow["nucleus_id"]) == label][0]) == index_of, "narrow = full"
    assert len(narrow) == len(second)


def test_a_created_cell_leaves_the_parquet_cache_and_the_summary_describing_the_csv(world):
    from review.data.parquet_cache import read_cached
    from review.data.well_summary import summarize_frame

    csv_rows = len(pd.read_csv(world.csv))
    cached = read_cached(world.csv)
    _add_square(world)
    frame = world.reload()
    assert len(frame) == csv_rows + 1
    pd.testing.assert_frame_equal(read_cached(world.csv), cached)
    summary = summarize_frame(frame)
    assert summary.n_rows == csv_rows, "a summary is of the CSV: created rows and projected columns are left out"
    assert "mask_edited" not in summary.columns and "mask_created" not in summary.columns


def test_a_created_cell_is_counted_by_the_histogram_and_the_gates_see_it(world):
    before_values = np.sort(world.values())
    _add_square(world)
    world.reload()
    after_values = np.sort(world.values())
    assert after_values.tolist() == np.sort(np.append(before_values, 100.0)).tolist()


def test_a_created_label_the_csv_already_holds_is_refused_not_duplicated(world, caplog):
    """The run was repeated after the edit and its CSV now has the label: a second row with the same key would be two
    cells with one address."""
    label = _add_square(world)
    table = pd.read_csv(world.csv)
    clone = table.iloc[[0]].copy()
    clone["nucleus_id"], clone["timepoint"] = label, FIRST
    pd.concat([table, clone], ignore_index=True).to_csv(world.csv, index=False)
    dl.read_well_frame(world.csv)
    with caplog.at_level(logging.WARNING, logger="review"):
        frame = world.reload()
    assert len(frame) == len(table) + 1, "the CSV's row only"
    in_frame = frame[frame["timepoint"].astype(str) == FIRST]
    assert int((pd.to_numeric(in_frame["nucleus_id"]) == label).sum()) == 1
    assert "mask_created" not in frame.columns
    assert any("already have a row" in r.getMessage() for r in caplog.records)


# -- what is not shown, and what is not known --------------------------------------------------------------------------


def test_without_the_raw_images_the_edited_cells_measurements_are_nan_with_the_reason_never_the_old_numbers(world):
    from review.features.tracking import _mask_projector

    before = world.rows().copy()
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2), world.op("add", label=world.next_label(),
                                                                                  polygon=EMPTY_GROUND))
    (world.ds.in_dir / f"{WELL}.zip").unlink()
    after = world.reload()
    cell = _cell(after, 2)
    _need(after, "mask_edited")
    assert cell["mask_edited"] == 1 and len(after) == len(before) + 1, "the cells are still there, edited"
    for column in ("area_px", VALUE, "gfp_total_intensity", "shape_centroid_row", "dapi_mean_intensity",
                   "w3cy5_smfish_count"):
        assert np.isnan(cell[column]), f"{column} must not keep the old outline's value"
        assert np.isnan(after.iloc[-1][column]), column
    notes = _mask_projector.shortfall_notes(world.ctx, WELL)
    assert len(notes) == 2 and "in/A01.zip" in notes[0] and notes[0].startswith("2 edited cell(s) of A01")
    assert "qc_region_area of the other cells in 1 edited field-frame(s) of A01 is not measured" in notes[1]
    # every other cell keeps its measurements, except the one column an edit to another cell can change (see the F5 tests) keeps its measurements
    assert (after.iloc[:-1].drop(index=cell.name)[VALUE].to_numpy() == before.drop(index=cell.name)[VALUE].to_numpy()).all()


def test_a_well_with_no_applied_edit_gets_no_column_and_costs_nothing(world):
    from review.features.tracking import _mask_projector

    frame = world.rows()
    assert not {"mask_edited", "mask_created", "MaskEdit_Pass"} & set(frame.columns)
    assert _mask_projector.plan_for(world.ctx, WELL) is None
    assert _mask_projector.shortfall_notes(world.ctx, WELL) == ()


def test_an_undone_edit_returns_the_cells_original_numbers(world):
    """D5: deleting the operation file's operation returns the original. The overwritten value cannot be written back,
    so the well is read again; an implementation that re-projected the held frame would keep the redrawn numbers."""
    before = world.rows().copy()
    ids = world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2), world.op("add", label=world.next_label(),
                                                                                       polygon=EMPTY_GROUND))
    assert world.reload()["area_px"].eq(9).any()
    assert mask_file.remove_ops(world.out_dir, WELL, ids) == 2
    after = world.reload()
    pd.testing.assert_frame_equal(after, before)


def test_refreshing_a_well_bumps_the_row_version_and_loading_one_does_not(world):
    """``rows_version`` ticks on change, never on a first load (a bump strands every other well's memo)."""
    dataset = world.ctx.state.dataset
    world.rows()
    version = dataset.rows_version
    dataset.cache.clear()
    world.rows()
    assert dataset.rows_version == version
    world.write(world.op("delete", label=2))
    world.reload()
    assert dataset.rows_version == version + 1


def test_a_second_projection_of_a_held_frame_does_nothing_rather_than_grow_it_again(world):
    from review.features.tracking._mask_projector import apply_mask_edits_to_cache

    _add_square(world)
    frame = world.reload()
    n = len(frame)
    apply_mask_edits_to_cache(world.ctx, WELL)
    assert len(world.rows()) == n


# -- registration ------------------------------------------------------------------------------------------------------


def test_the_projector_is_first_and_registered_only_when_the_registry_has_tracking():
    from review.data.cache_projectors import iter_cache_projectors, iter_projector_declarations
    from review.features.registry import _register_cache_projectors, build_feature_registry

    class _Registry:
        def __init__(self, has):
            self.has = has

        def get(self, name):
            return object() if name == "Tracking" and self.has else None

    try:
        _register_cache_projectors(_Registry(False))
        assert "apply_mask_edits_to_cache" not in [p.__name__ for p in iter_cache_projectors()]
        _register_cache_projectors(_Registry(True))
        names = [p.__name__ for p in iter_cache_projectors()]
        assert names[0] == "apply_mask_edits_to_cache" and names.count("apply_mask_edits_to_cache") == 1
        declared = dict((fn.__name__, cols) for fn, cols in iter_projector_declarations())["apply_mask_edits_to_cache"]
        assert callable(declared), "a projector without a declaration sends every narrow read to the whole frame"
        assert tuple(declared(None, WELL)) == ("MaskEdit_Pass",)
    finally:
        build_feature_registry()


# -- the cells beside an edit (row F5) ---------------------------------------------------------------------------------

REGION = "qc_region_area"
#: rows 22 to 26, columns 15 to 19: a 5 x 5 square touching nucleus 2's right side (columns 10 to 14), so the two are one
#: connected bright region of 50 pixels
BESIDE_NUCLEUS_2 = [[15, 22], [20, 22], [20, 27], [15, 27]]


def test_an_add_beside_a_cell_changes_that_cells_region_area_to_the_hand_counted_value(world):
    """``qc_region_area`` reads the union of the label image, so the neighbour's own pixels do not change and its value
    does: 25 (a 5 x 5 square alone) becomes 50 (two touching 5 x 5 squares). A projector that re-measured only the
    edited cells keeps 25.0 on the page, with ``mask_edited`` 0 on the row, which is the reviewer's observation."""
    before = world.rows().copy()
    assert _cell(before, 2)[REGION] == 25.0
    world.write(world.op("add", label=world.next_label(), polygon=BESIDE_NUCLEUS_2))
    after = world.reload()
    _need(after, "mask_edited", "mask_created")
    neighbour = _cell(after, 2)
    assert neighbour[REGION] == 50.0, "cell 2 now sits in a 50 px region"
    assert neighbour["mask_edited"] == 0, "its own outline was not edited: it is not marked"
    assert after.iloc[-1][REGION] == 50.0 and after.iloc[-1]["mask_created"] == 1
    for column in ("area_px", VALUE, "gfp_total_intensity", "shape_centroid_row"):
        assert neighbour[column] == _cell(before, 2)[column], column
    others = after.iloc[:len(before)].drop(index=neighbour.name)
    assert (others[REGION] == 25.0).all(), "no other cell's region moved"


def test_a_delete_alone_is_measured_too_so_its_neighbours_are_judged_and_unmoved_ones_keep_their_values(world):
    """A removed cell changes its neighbours' region the way an added one does (the fixture's cells are too far apart
    for a pair to share a region, so the hand count here is that nothing moves): the field-frame of a delete is
    re-measured and the plan holds no neighbour, and with the raw images gone it holds the frame as unmeasured."""
    from review.features.tracking import _mask_projector

    before = world.rows().copy()
    world.write(world.op("delete", label=1))
    after = world.reload()
    plan = _mask_projector.built_plan(world.ctx, WELL)
    assert plan is not None and not plan.neighbours and not plan.neighbours_unmeasured
    assert (after.iloc[:len(before)][REGION] == 25.0).all()
    (world.ds.in_dir / f"{WELL}.zip").unlink()
    after = world.reload()
    plan = _mask_projector.built_plan(world.ctx, WELL)
    assert list(plan.neighbours_unmeasured) == [("1", FIRST)], "the delete's own field-frame, whose neighbours are unknown"
    assert np.isnan(_cell(after, 2)[REGION]) and _cell(after, 2)[VALUE] == _cell(before, 2)[VALUE]


def test_without_the_raw_images_the_cells_beside_an_edit_have_no_region_area_rather_the_old_one(world):
    """The neighbours cannot be re-measured, and their region area may be the value the edit changed: ``NaN``, never the
    number measured before the edit. A projector that kept it shows 25.0 beside a cell it may now share a region with."""
    before = world.rows().copy()
    world.write(world.op("add", label=world.next_label(), polygon=BESIDE_NUCLEUS_2))
    (world.ds.in_dir / f"{WELL}.zip").unlink()
    after = world.reload()
    neighbour = _cell(after, 2)
    assert np.isnan(neighbour[REGION]) and neighbour[VALUE] == _cell(before, 2)[VALUE], "only the region area is dropped"
    other_frame = after[after["timepoint"].astype(str) != FIRST]
    assert (other_frame[REGION] == 25.0).all(), "a field-frame no edit touched keeps its values"


# -- the filename parameters (row F9) --------------------------------------------------------------------------------------


def test_a_sidecar_without_schema_and_separator_is_read_as_the_store_reads_it(world):
    """``schema`` and ``separator`` fall back to the well's record in the store and in ``effective_frame``; the projector
    must agree, or the store applies the edit and the projector cannot find the frame to measure it in."""
    info = world.ctx.state.dataset.pipeline_info
    info.pop("schema", None)
    info.pop("separator", None)
    world.rows()
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    after = world.reload()
    assert _cell(after, 2)[VALUE] == 1000.0 and _cell(after, 2)["area_px"] == 9, "measured in its new outline"


# -- the memo is only touched under its lock (row F6) ----------------------------------------------------------------------


class _LockedDict(dict):
    """A ``dict`` that fails when it is touched without the module's lock held."""

    def __init__(self, lock):
        super().__init__()
        self._lock = lock
        self.touches = 0

    def _held(self):
        self.touches += 1
        assert self._lock.locked(), "the memo was touched without its lock"

    def get(self, *a):
        self._held()
        return super().get(*a)

    def __setitem__(self, k, v):
        self._held()
        super().__setitem__(k, v)

    def __iter__(self):
        self._held()
        return super().__iter__()

    def pop(self, *a):
        self._held()
        return super().pop(*a)


def test_every_touch_of_the_memo_holds_its_lock(world, monkeypatch):
    """``plan_for`` wrote the memo under a well's lock while ``forget`` iterated it under another: a concurrent insert could
    raise "dictionary changed size during iteration". Each entry point below touches it, with a dict that checks."""
    from review.features.tracking import _mask_projector as mp

    guarded = _LockedDict(mp._LOCK)
    monkeypatch.setattr(mp, "_MEMO", guarded)
    world.rows()
    world.write(world.op("delete", label=2))
    world.reload()
    assert mp.built_plan(world.ctx, WELL) is not None
    mp.prepare(world.ctx, WELL)
    mp.forget(world.out_dir, WELL)
    mp.forget_other_datasets(world.out_dir)
    mp.forget()
    assert guarded.touches >= 6, "the entry points were not all reached"


def test_the_narrow_read_of_a_redrawn_cell_carries_the_re_measured_values_not_the_old_ones(world):
    """Row G4: a plate-wide page reads one measurement column through ``narrow_rows``. The redrawn cell's overwritten
    numbers must be in that narrow frame too (an overwrite done only on a full frame would leave 25 and the old mean)."""
    from review.data.narrow_rows import narrow_rows

    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2))
    world.reload()
    world.ctx.state.dataset.cache.clear()
    narrow = narrow_rows(world.ctx, WELL, {VALUE, "area_px"})
    assert world.ctx.state.dataset.cache.get(WELL) is None, "a narrow frame never enters the row cache"
    assert len(narrow.columns) < len(world.rows().columns), "the read was narrow"
    world.ctx.state.dataset.cache.clear()
    cell = _cell(narrow, 2)
    assert cell["area_px"] == 9 and cell[VALUE] == 1000.0         # the 3 x 3 counted by hand, not the 25-pixel square


# -- a whole-volume run's stacks ----------------------------------------------------------------------------------------


def test_a_volume_run_reads_the_whole_label_stack_and_plans_each_page_at_its_own_plane(volume_world):
    """``_labels`` on a volume: the original is the ``ZYX`` stack (every page, not page 0) and the effective one has a plane edit at
    that plane only."""
    from review.features.tracking import _mask_projector

    world = volume_world
    original, effective, why = _mask_projector._labels(world.ctx, WELL, "001", FIRST)
    assert why == "" and original.ndim == 3 and original.shape[0] == 5
    assert (original[2] == 2).sum() == 25
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2, plane_index=2))
    original, effective, why = _mask_projector._labels(world.ctx, WELL, "001", FIRST)
    assert why == ""
    changed = [p for p in range(5) if not np.array_equal(original[p], effective[p])]
    assert changed == [2] and (effective[2] == 2).sum() == 9 and (effective[1] == 2).sum() == 25


def test_a_volume_plan_measures_the_edited_cell_in_3d_and_names_what_it_could_not_count(volume_world):
    """``_build_plan`` on a stack: the redrawn cell is re-measured (a row, not ``unmeasured``), and a saved smFISH threshold is a
    named shortfall (counting a volume's spots is not done), said by the sentence a figure draws, rather than a count in the wrong
    cell, a raise, or a reason about array shapes."""
    import io
    import zipfile

    import tifffile

    from review.features.tracking import _mask_projector
    from review.persistence import smfish as smfish_persist

    world = volume_world
    image = np.zeros((64, 64), dtype=np.float32)
    image[22, 10] = 9000
    buf = io.BytesIO()
    tifffile.imwrite(buf, image)
    with zipfile.ZipFile(world.out_dir / f"{WELL}_out.zip", "a") as archive:
        archive.writestr(f"exp_W3CY5_{WELL}_001_{FIRST}_smfish.tif", buf.getvalue())
    smfish_persist.save_threshold(world.ctx, "w3cy5", 5000.0)
    world.write(world.op("redraw", label=2, polygon=INSIDE_NUCLEUS_2, plane_index=2))
    plan = _mask_projector.plan_for(world.ctx, WELL)
    assert plan is not None and ("1", FIRST, 2) in plan.reshaped
    assert not plan.unmeasured, plan.unmeasured                     # the edited cell was measured, whole-volume
    assert ("1", FIRST, 2) in plan.measured
    assert plan.shortfalls["w3cy5_smfish_count"] == "counting smFISH spots in a whole volume's edited cells is not done", plan.shortfalls
    assert "w3cy5_smfish_count" not in plan.measured[("1", FIRST, 2)]
    from review.features.tracking import _mask_notice

    page = _mask_notice.edit_notice(world.ctx)                      # the sentence a figure draws; no word about array shapes
    assert ("The w3cy5_smfish_count of A01's edited cells is not measured: counting smFISH spots in a whole volume's edited "
            "cells is not done.") in page, page
    assert "(64, 64)" not in page and "label image" not in page
