"""``agent.read_cells``: the measured rows themselves, as the *Review CSV* page lists them, with what they come to.

The page shows one well at a time and is read by eye. Here rows are chosen by well, field, time and range, any column of the
table can be asked for, and each column of numbers is summed up over **every** row that matched, not over the ones listed.
Like the page it shows the rows that the gates and filters leave out of the results too, and says of each whether it counts.

What compares groups or draws is not here: ``compare_groups`` and ``draw_plot`` work by replicate, where these numbers are of
cells pooled together.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from agent.protocol import ReadCells, Refused, in_any_case, jsonable, need, sort_keys
from domain.text_columns import fov_text
from domain.tp_match import tp_close_mask
from review.data.data_loading import df_included_mask, get_rows, get_timepoints_with_rows, resolve_value_series
from review.data.metric_labels import split_metric_col
from review.domain.multi_key_sort import KeyColumn, sorted_positions
from review.domain.size_classes import shape_column_label

from .describe import _gates, _notices, _quality_filters

MOST_ROWS = 200
#: Which cell a row is. Always given, so not to be asked for.
_ADDRESS = ("well", "fov", "timepoint_hours", "nucleus_id")
NOT_BY_REPLICATE = ("The summary pools the cells of all wells that matched. It is no comparison of groups: for that use compare_groups, which counts "
                    "wells and not cells.")


def _label(column: str) -> str:
    """What the pages call *column*."""
    parts = split_metric_col(column)
    return parts[2] if parts else shape_column_label(column)


class _Columns:
    """The columns of the wells asked for, by their own name or the name the pages give them, and the dataset's ratios."""

    def __init__(self, ctx, tables: dict[str, pd.DataFrame]) -> None:
        self._ratios = ctx.state.channel.ratio_index or {}
        self.offered = list(dict.fromkeys([*(c for t in tables.values() for c in t.columns if c not in _ADDRESS), *self._ratios]))
        self._by_name = {**{r.name: key for key, r in self._ratios.items()}, **{_label(c): c for c in self.offered}, **{c: c for c in self.offered}}

    def find(self, asked: str) -> str:
        hit = in_any_case(asked, list(self._by_name)) or need(asked, self.offered, "column")
        return self._by_name[hit]

    def values(self, table: pd.DataFrame, column: str) -> pd.Series:
        """*column* of *table*, as numbers where it holds any; empty where this well's table lacks it."""
        if column in self._ratios:
            return resolve_value_series(table, column, self._ratios)
        if column not in table.columns:
            return pd.Series(np.nan, index=table.index)
        numbers = pd.to_numeric(table[column], errors="coerce")
        return numbers if numbers.notna().any() or table[column].isna().all() else table[column].astype(str)


def read_cells(ctx, params: ReadCells) -> dict:
    """The rows *params* asks for, and each column summed up over all that matched."""
    if not 1 <= params.count <= MOST_ROWS:
        raise Refused(f"count must be from 1 to {MOST_ROWS}, not {params.count}. skip gives the ones after.")
    if params.skip < 0:
        raise Refused("skip cannot be negative.")
    wells = sorted(ctx.state.dataset.well_paths)
    for well in params.wells:
        need(well, wells, "well")
    tables, unread = {}, []
    for well in dict.fromkeys(params.wells or wells):
        table = get_rows(ctx, well)
        if table is None:
            unread.append(well)
        else:
            tables[well] = table
    if not tables:
        raise Refused(f"The rows of {', '.join(unread)} could not be read.")
    columns = _Columns(ctx, tables)
    ranges = [(columns.find(r.property), r) for r in params.where]
    for _column, asked in ranges:
        if asked.low is None and asked.high is None:
            raise Refused(f"where names {asked.property} without a low or a high, so it would choose nothing.")
    shown = list(dict.fromkeys(columns.find(c) for c in params.columns)) or _usual(ctx, columns)
    order = [(columns.find(key.property), key.highest_first) for key in sort_keys(params.sort_by, params.highest_first)]
    hours = _hours(ctx, params)
    _check_fields(tables, params.fovs)
    needed = list(dict.fromkeys([*shown, *(column for column, _highest_first in order)]))
    parts = [_of_one_well(columns, well, table, needed, ranges, hours, params) for well, table in tables.items()]
    rows = pd.concat([p for p in parts if len(p)] or parts[:1], ignore_index=True)
    if order:
        rows = _ordered(rows, order)
    page = rows.iloc[params.skip:params.skip + params.count]
    if rows.empty is False and page.empty:
        raise Refused(f"{len(rows)} rows match, and skip passes over {params.skip}.")
    given = ["well", "field", "timepoint_h", "cell", "counted", *shown]
    return jsonable({
        "matched": len(rows), "of_them_counted_in_results": int(rows["counted"].sum()) if len(rows) else 0,
        "matched_by_well": {w: int(n) for w, n in rows["well"].value_counts().sort_index().items()} if len(rows) else {},
        "columns": given, "rows": [[_plain(v) for v in row] for row in page[given].itertuples(index=False)],
        "rows_not_listed": len(rows) - len(page),
        "summary_of_all_matched": {c: _summary(rows[c]) for c in shown if len(rows) and pd.api.types.is_numeric_dtype(rows[c])},
        "columns_there_are": columns.offered if not params.columns else None,
        "wells_that_could_not_be_read": unread, "gates": _gates(ctx), "quality_filters": _quality_filters(ctx),
        "notes": [NOT_BY_REPLICATE, *_notices(ctx.state.dataset)]})


def _ordered(rows: pd.DataFrame, order: list[tuple[str, bool]]) -> pd.DataFrame:
    """*rows* in the order of *order*, each ``(column, highest first)``, as the Cell Browser orders its cells."""
    keys = []
    for column, highest_first in order:
        if len(rows) and not pd.api.types.is_numeric_dtype(rows[column]):
            raise Refused(f"{column} holds words, so it gives no order.")
        keys.append(KeyColumn(rows[column].to_numpy(dtype=float, na_value=np.nan), not highest_first))
    return rows.iloc[sorted_positions(len(rows), keys)]


def _usual(ctx, columns: _Columns) -> list[str]:
    """What is listed when no column is named: the cell's size and the mean of each channel."""
    usual = ["area_px", *(f"{c}_mean_intensity" for c in ctx.state.channel.fluor_channels)]
    return [c for c in usual if c in columns.offered]


def _hours(ctx, params: ReadCells) -> list[float]:
    held = get_timepoints_with_rows(ctx)
    for asked in params.timepoints_h:
        if not tp_close_mask(pd.Series(held, dtype=float), asked).any():
            need(asked, held, "timepoint")
    return list(params.timepoints_h)


def _check_fields(tables: dict[str, pd.DataFrame], fovs: list[str]) -> None:
    there = sorted({str(f) for t in tables.values() for f in pd.unique(fov_text(t))}) if fovs else []
    for asked in fovs:
        need(asked, there, "field")


def _of_one_well(columns: _Columns, well: str, table: pd.DataFrame, needed: list[str], ranges: list, hours: list[float],
                 params: ReadCells) -> pd.DataFrame:
    at = pd.to_numeric(table["timepoint_hours"], errors="coerce")
    fields = fov_text(table)
    counted = df_included_mask(table).astype(bool).to_numpy()
    keep = np.ones(len(table), dtype=bool)
    if hours:
        keep &= np.logical_or.reduce([np.asarray(tp_close_mask(at, h)) for h in hours])
    if params.fovs:
        keep &= fields.isin(params.fovs).to_numpy()
    if params.counted_only:
        keep &= counted
    for column, asked in ranges:
        values = columns.values(table, column)
        if not pd.api.types.is_numeric_dtype(values):
            raise Refused(f"{column} holds words, so it has no range.")
        # A cell without a value is in no range.
        keep &= values.between(-np.inf if asked.low is None else asked.low, np.inf if asked.high is None else asked.high).to_numpy()
    held = table[keep]
    made = pd.DataFrame({"well": well, "field": fields[keep].to_numpy(), "timepoint_h": at[keep].to_numpy(),
                         "cell": held["nucleus_id"].to_numpy() if "nucleus_id" in held else None, "counted": counted[keep]})
    for column in needed:
        made[column] = columns.values(table, column)[keep].to_numpy()
    return made


def _plain(value) -> str | float | int | bool | None:
    """*value* as JSON has it: a number that is missing is ``None``, and a whole one is written without a point."""
    if value is None or value is pd.NA or (isinstance(value, (float, np.floating)) and not np.isfinite(value)):
        return None
    return int(value) if isinstance(value, float) and value.is_integer() and abs(value) < 2**53 else value


def _summary(values: pd.Series) -> dict:
    held = values[np.isfinite(values.astype(float))].astype(float)
    if held.empty:
        return {"n": 0, "without_a_value": len(values)}
    return {"n": len(held), "without_a_value": len(values) - len(held), "mean": held.mean(), "sd": held.std() if len(held) > 1 else None,
            "min": held.min(), "p10": held.quantile(0.1), "median": held.median(), "p90": held.quantile(0.9), "max": held.max()}
