"""``agent.draw_multivariate``: a view of the Multivariate page, drawn by the page and answered with what is on it.

The page collects the cells, computes and draws (``features/multivariate``). What is answered is read off the figure: a
projection's points with the well of each, the loadings', the correlations' and the profiles' heat maps, the bars of the
clusters' shares. What a well or a group comes to is an average of those, one value a well.
"""

from __future__ import annotations

import numpy as np

from agent.protocol import DrawMultivariate, ListSettings, Refused
from agent.settings import MAX_CHOICES, _unknown
from review.core.cell_picking import cells_of
from review.core.lazy import lazy, lazy_names
from review.core.timepoint_sync import plottable_timepoints
from review.domain import multivariate_compute as mvc
from util.timepoint import hours_label

from ._draw_groups import groups_asked
from ._page_figure import (
    VIEW_NOTE, About, PageFigure, a_few_wells, check_groups, common, message_on, need_page, over_wells, page_figure, the_timepoint,
    view_to_list,
)

_recompute, _refresh = lazy_names("review.features.multivariate.controller", "mv_recompute", "mv_refresh_inputs")
_render = lazy("review.features.multivariate.renderer", "render_multivariate")
_families = lazy("review.features.multivariate.collect", "available_feature_columns")
_label = lazy("review.features.multivariate.collect", "column_display_label")
_collect = lazy("review.features.multivariate.collect", "collect_feature_matrix")

#: Each view's mode on the page (``multivariate/state.py``).
MODES = {"Dimension reduction": "dimred", "Correlation": "correlation", "Clustering": "clustering", "Faceting": "facet"}
_VIEW_OF = {mode: view for view, mode in MODES.items()}
#: Rows of numbers in one table of an answer. The rest are counted, not sent.
MAX_ROWS = 400
#: More cells than this take longer to draw than a request may: 300,000 were measured at about 45 s, and the 30 pair plots of
#: 60,000 at about 35 s.
MAX_CELLS, MAX_PAIRED = 300_000, 60_000
#: The page colours clusters from a list of ten.
_CLUSTER_COLOURS = 10
NO_CHANCE = "None: the same request gives the same answer."


def _why_hidden(state, spec) -> str:
    """A control belongs to one view of the page; another of the same view can switch it off."""

    class OnView:
        def __init__(self, mode: str) -> None:
            self.mode, self.st = mode, state

        def in_mode(self, mode: str) -> bool:
            return mode == self.mode

    if spec.id == "linkage" and state.mode == MODES["Clustering"]:
        return "it is of hierarchical clustering: set cluster_method to hierarchical."
    of = [view for view, mode in MODES.items() if spec.id == "linkage" and view == "Clustering" or spec.visible(OnView(mode))]
    said = f"it is of the view {' and '.join(of)}, and this one is {_VIEW_OF[state.mode]}."
    if spec.id.startswith("cluster_"):
        said += " Clustering draws the same positions, colored by the clusters it sets."
    return said


def _load(ctx) -> None:
    """What is saved for the page, when nobody has opened it yet; once it is open its state is what it shows."""
    if not ctx.runtime.multivariate.config_loaded:
        ctx.persistence.load("multivariate")


ABOUT = About(
    kind="Multivariate", slice="multivariate", prefix="_mv", style="multivariate",
    controls="review.features.multivariate.controls", store="MultivariateStore", recompute=_recompute, render=_render, refresh_inputs=_refresh,
    fields={"features": "features", "facet_value": "features", "timepoint": "timepoint_h"}, load=_load, why_hidden=_why_hidden)


def draw_multivariate(ctx, params: DrawMultivariate) -> dict:
    """The view as ``png`` (base64), ``drawn`` and the ``figure_id`` it can be saved by, or :class:`Refused`."""
    need_page(ctx, ABOUT.kind)
    check_groups(ctx, params)
    if params.all_timepoints and params.timepoint_h is not None:
        raise Refused("all_timepoints pools every timepoint and timepoint_h names one. Give one of them.")
    timepoint = the_timepoint(ctx, params.timepoint_h)
    with page_figure(ctx, ABOUT, params, params.groups) as page:
        page.groups = groups_asked(ctx, params.groups)
        view = _begin(ctx, page, params, timepoint)
        columns = _columns(page.state, view)
        hours_asked = list(page.state.timepoints)
        page.allow = lambda st: _need_few_enough(ctx, page.groups, st)
        page.draw(params.settings)
        state = page.state
        if state.last_error or message_on(page.figure):
            raise Refused(_why_nothing(ctx, page, columns, state.last_error or message_on(page.figure)))
        _need_as_asked(page, columns, hours_asked)
        result = state.last_result
        data = result["data"]
        hours = sorted({float(t) for t in data["timepoint"]})
        drawn = common(page, view, hours)
        if len(hours) > 1 and not (view == "Faceting" and "timepoint" in (state.facet_row, state.facet_col)):
            drawn["notes"].append(f"The cells of {len(hours)} timepoints are pooled ({', '.join(map(hours_label, hours))}), so a cell "
                                  "followed over time is in it once for each. Give timepoint_h for one.")
        every = [w for _name, wells in page.groups for w in wells]
        if twice := sorted({w for w in every if every.count(w) > 1}):
            drawn["notes"].append(f"{', '.join(twice)} {'is' if len(twice) == 1 else 'are'} in more than one group, so each of its cells is in "
                                  "the figure once for each.")
        drawn["features"] = [{"column": c, "name": n} for c, n in zip(data["feature_cols"], data["feature_labels"], strict=True)]
        drawn["cells"] = _cells(ctx, page, data, result.get("n_total") or data["n_cells"])
        numbers, said = _READ[view](page, result, drawn["notes"])
        return page.answer(params.dpi, drawn | numbers, said)


def settings_of(ctx, params: ListSettings) -> dict:
    """The page's settings, and the features a request can name."""
    need_page(ctx, ABOUT.kind)
    view, given = view_to_list(params, MODES)
    families = {name: columns for name, columns in _families(ctx).items() if columns}
    every = [c for columns in families.values() for c in columns]
    the_timepoint(ctx, None)
    if len(every) < 2:
        raise Refused("This dataset has too few measurements for the Multivariate page.", every)
    few = DrawMultivariate(groups=a_few_wells(ctx, ctx.state.dataset.well_paths), view=view)
    with page_figure(ctx, ABOUT, few, few.groups) as page:
        page.groups = groups_asked(ctx, few.groups)
        # What can be set does not depend on which features and hour, so the ones the page has are drawn if it can, or else the first.
        columns = [] if len(page.state.feature_cols) > 1 else every[:2]
        view = _begin(ctx, page, few, plottable_timepoints(ctx)[0], columns)
        out = {"kind": params.kind, "view": view, **page.listed(params.group, given), "view_note": VIEW_NOTE}
    return out if params.group else out | {"features": families}


def _begin(ctx, page: PageFigure, params: DrawMultivariate, timepoint: float | None, columns: list[str] | None = None) -> str:
    """The request's fields on the page, each left out staying as the page has it; and the view that makes."""
    state = page.state
    view = params.view or _VIEW_OF[state.mode]
    if columns is None:
        columns = features_asked(ctx, params.features, view) if params.features else []
        if not columns:
            _need_chosen(ctx, state, view)
    page.from_the_page = [name for name, left in (
        ("groups", not params.groups), ("view", params.view is None), ("features", not columns),
        ("timepoint_h", timepoint is None and not params.all_timepoints)) if left]

    def put(st) -> None:
        st.mode = MODES[view]
        if timepoint is not None or params.all_timepoints:
            st.timepoints = [] if timepoint is None else [timepoint]
        if columns and view == "Faceting":
            st.facet_value_col = columns[0]
        elif columns:
            st.feature_cols = list(columns)

    page.put = put
    with page.quiet():
        page.start()
    return view


def _columns(state, view: str) -> list[str]:
    return [state.facet_value_col] if view == "Faceting" else list(state.feature_cols)


# ── checking ───────────────────────────────────────────────────────────────

def features_asked(ctx, asked: list[str], view: str) -> list[str]:
    """The columns *asked* names, in the page's own order; a family stands for all of its columns."""
    families = {name: columns for name, columns in _families(ctx).items() if columns}
    every = [c for columns in families.values() for c in columns]
    names = {c: _label(ctx, c) for c in every}
    if not every:
        raise Refused("This dataset has no measurement the Multivariate page can use.", [])
    chosen: set[str] = set()
    for name in asked:
        family = next((f for f in families if f.casefold() == name.strip().casefold()), None)
        hits = families[family] if family else [c for c in every if name == c] or [
            c for c in every if names[c].casefold() == name.strip().casefold()]
        if not hits:
            raise _unknown("feature", name, [*families, *every])
        if not family and len(hits) > 1:
            raise Refused(f"{name!r} is the name of {len(hits)} features. Give the column: {', '.join(hits)}.", hits)
        chosen |= set(hits)
    listed = _listed(families)
    if view == "Faceting" and len(chosen) != 1:
        raise Refused(f"Faceting shows one feature, and features names {len(chosen)}. {listed}", every[:MAX_CHOICES])
    if view != "Faceting" and len(chosen) < 2:
        raise Refused(f"{view} is of two features or more, and features names {len(chosen)}. {listed}", every[:MAX_CHOICES])
    return [c for c in every if c in chosen]


def _listed(families: dict[str, list[str]]) -> str:
    every = [c for columns in families.values() for c in columns]
    return (f"Families: {', '.join(families)}. Features: {', '.join(every[:MAX_CHOICES])}"
            f"{f' and {len(every) - MAX_CHOICES} more' if len(every) > MAX_CHOICES else ''}.")


def _need_chosen(ctx, state, view: str) -> None:
    """The page has features enough of its own for *view*, or the request must name some."""
    have, least = [c for c in _columns(state, view) if c], 1 if view == "Faceting" else 2
    if len(have) < least:
        families = {name: columns for name, columns in _families(ctx).items() if columns}
        raise Refused(f"The page has {'no feature' if not have else 'one feature'} chosen for this dataset, and {view} is of "
                      f"{'one' if least == 1 else 'two or more'}. Name them in features. {_listed(families)}",
                      [c for columns in families.values() for c in columns][:MAX_CHOICES])


def _need_few_enough(ctx, groups, state) -> None:
    """The table's rows say how many cells there can be, before any is read."""
    pairs = state.mode == MODES["Correlation"] and state.corr_view != "heatmap"
    most = MAX_PAIRED if pairs else MAX_CELLS
    rows = sum(ctx.state.dataset.summaries[w].n_rows for _name, wells in groups for w in wells)
    hours = len(state.timepoints)
    about = rows * min(1.0, hours / max(1, len(plottable_timepoints(ctx)))) if hours else rows
    if about > most:
        raise Refused(f"These wells have about {about:,.0f} cells{' at that timepoint' if hours == 1 else ''}, and at most "
                      f"{most:,} can be drawn {'as pair plots ' if pairs else ''}in one request. Name fewer wells"
                      f"{'' if hours == 1 else ', or one timepoint'}.")


def _why_nothing(ctx, page: PageFigure, columns: list[str], said: str) -> str:
    """The page's own message, and which features left no cell when that is why."""
    if page.state.n_cells or page.state.mode == MODES["Faceting"]:
        return said
    without = [_label(ctx, c) for c in columns
               if not _collect(ctx, feature_cols=[c], timepoints=page.state.timepoints)["n_cells"]]
    return f"{said} No counted cell has a value of {', '.join(without)}." if without and len(without) < len(columns) else said


def _need_as_asked(page: PageFigure, columns: list[str], hours: list[float]) -> None:
    from domain.tp_match import tp_close

    data, result = page.state.last_result["data"], page.state.last_result
    if _VIEW_OF[result["kind"]] != _VIEW_OF[page.state.mode] or list(data["feature_cols"]) != columns:
        raise Refused(f"The app drew something else: asked for {', '.join(columns)}, drew {', '.join(data['feature_cols'])}.")
    of = {(w, name) for name, wells in page.groups for w in wells}
    drawn = {(str(w), str(g)) for w, g in zip(data["well"], data["group"], strict=True)}
    if not drawn <= of:
        raise Refused(f"The app drew other groups: asked for {page.groups}, drew {sorted(drawn)}.")
    if hours and not all(any(tp_close(t, h) for h in hours) for t in set(data["timepoint"].tolist())):
        raise Refused(f"The app drew another timepoint than {', '.join(map(hours_label, hours))}.")


# ── reading back ───────────────────────────────────────────────────────────

def _cells(ctx, page: PageFigure, data: dict, counted: int) -> dict:
    """How many cells there are, and how many were left out for a value they do not have."""
    dropped = data["n_dropped_nan"]
    out = {"used": counted, "left_out_without_a_value": dropped}
    if dropped:
        lost = {_label(ctx, c): _collect(ctx, feature_cols=[c], timepoints=page.state.timepoints)["n_dropped_nan"]
                for c in data["feature_cols"]}
        out["without_a_value_of"] = {name: n for name, n in lost.items() if n}
    present = set(map(str, data["well"]))
    if empty := [w for _name, wells in page.groups for w in wells if w not in present]:
        # A sample of the cells can have none of a small well.
        out["wells_with_none"] = empty
    return out


def _points(page: PageFigure, result: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The projection's points as they are on the figure, and the well and the group of each."""
    ax = page.figure.axes[0]
    points = np.ma.getdata(ax.collections[0].get_offsets())
    cells = cells_of(ax)
    if cells is None or len(points) != len(cells.wells) or not np.allclose(points, result["coords"], equal_nan=True):
        raise RuntimeError("the projection's points are not the cells it was made of")
    return points, np.asarray(cells.wells, dtype=str), np.asarray(result["data"]["group"], dtype=str)


def _panel(page: PageFigure, title: str):
    return next(ax for ax in page.figure.axes if title in (ax.get_title(), ax.get_title(loc="left")))


def _matrix(ax) -> np.ndarray:
    return np.ma.filled(ax.images[0].get_array().astype(float), np.nan)


def _projection(page: PageFigure, result: dict) -> dict:
    points, of, in_group = _points(page, result)
    rows, groups = [], []
    for name, wells in page.groups:
        mine = []
        for well in wells:
            here = points[(of == well) & (in_group == name)]
            if len(here):
                mine.append(here.mean(axis=0))
                rows.append({"group": name, "well": well, "cells": len(here), "mean": mine[-1].tolist(),
                             "sd_of_cells": here.std(axis=0, ddof=1).tolist() if len(here) > 1 else None})
        first, second = (over_wells([m[i] for m in mine]) for i in (0, 1))
        groups.append({"group": name, "wells": first["wells"], "mean_of_wells": [first["mean_of_wells"], second["mean_of_wells"]],
                       "sd_between_wells": [first["sd_between_wells"], second["sd_between_wells"]]})
    return {"axes": list(result["axis_labels"]), "values_are": "positions on the two axes, in the order of axes",
            "wells": rows[:MAX_ROWS], "wells_cut": max(0, len(rows) - MAX_ROWS), "groups_are": groups}


def _constant(data: dict) -> list[str]:
    """The features that are one number in every cell."""
    return [name for name, column in zip(data["feature_labels"], np.asarray(data["X"]).T, strict=True) if np.ptp(column) == 0]


def _say_constant(data: dict, notes: list[str], what: str) -> None:
    if same := _constant(data):
        notes.append(f"{', '.join(same)}: the same value in every cell, so {what}.")


def _read_projection(page: PageFigure, result: dict, notes: list[str]) -> tuple[dict, list[str]]:
    state, data = page.state, result["data"]
    names = {"pca": "PCA", "umap": "UMAP", "tsne": "t-SNE"}
    out = {"method": names[state.dimred_method], "standardized": state.standardize, "coloured_by": state.color_by,
           **_projection(page, result)}
    if state.dimred_method == "pca":
        loadings = _matrix(_panel(page, "PCA loadings"))
        labels = [f"PC{i + 1}" for i in range(loadings.shape[1])]
        rows = [{"feature": name, **dict(zip(labels, map(float, row), strict=True))}
                for name, row in zip(data["feature_labels"], loadings, strict=True)]
        rows.sort(key=lambda row: -max(abs(row[label]) for label in labels))
        out["share_of_variance"] = dict(zip(labels, map(float, result["loadings"]["evr"]), strict=True))
        out["loadings"] = rows
        out["loadings_are"] = ("each feature's weight on an axis, the largest first. A cell high in a feature with a positive weight "
                               "lies towards the axis's positive end; which end is positive has no meaning of its own.")
        out["randomness"] = NO_CHANCE
        _say_constant(data, notes, "it has no weight")
    else:
        out["randomness"] = "The method starts at random, from the fixed seed 0: the same request gives the same answer."
        notes.append(f"Distances between groups of points in {out['method']} are not to scale, and its axes have no unit. Ask for PCA "
                     "to learn which features separate the groups.")
    if not state.standardize:
        notes.append("The features were not standardized, so one with large numbers outweighs the others.")
    if result.get("sampled_note"):
        out["drawn_from_a_sample"] = {"cells": len(data["X"]), "of": result["n_total"], "seed": 0}
        notes.append(f"{result['sampled_note']}, chosen at random with a fixed seed.")
    if state.color_by == "cluster":
        out["clusters"] = _clusters(page, result, notes)
    elif len(set(map(str, data[{"well": "well", "timepoint": "timepoint"}.get(state.color_by, "group")]))) > 24:
        notes.append("The picture has no color key: it is left out past 24 entries.")
    return out, [f"{out['method']} of {len(data['feature_cols'])} features, {result.get('n_total') or data['n_cells']:,} cells",
                 f"Axes: {', '.join(out['axes'])}"]


def _clusters(page: PageFigure, result: dict, notes: list[str]) -> dict:
    """How the cells were clustered, and each cluster's share of each well and group."""
    state, data, clusters = page.state, result["data"], result["clusters"]
    ids = list(range(clusters.n_clusters))
    counts = np.bincount(clusters.labels, minlength=len(ids))
    sampled = clusters.subsampled
    out = {"method": state.cluster_method, "asked_for": state.cluster_count, "standardized": state.standardize,
           "cells_in_cluster": {str(c): int(counts[c]) for c in ids},
           "fitted_on": clusters.n_sampled, "randomness": (
               "k-means starts at random, from the fixed seed 0: the same request gives the same clusters." if state.cluster_method == "kmeans"
               else "The sample was drawn with the fixed seed 0: the same request gives the same clusters." if sampled else
               "None: the same request gives the same clusters.")}
    if state.cluster_method == "hierarchical":
        out["linkage"] = state.linkage_method
    wells, _ids, shares = mvc.cluster_fractions(clusters.labels, data["well"], n_clusters=len(ids))
    of = dict(zip(map(str, wells), shares, strict=True))
    rows, groups = [], []
    for name, members in page.groups:
        here = [w for w in members if w in of]
        rows += [{"group": name, "well": w, "share": {str(c): float(of[w][c]) for c in ids}} for w in here]
        groups.append({"group": name, "share": {str(c): over_wells([of[w][c] for w in here]) for c in ids}})
    out |= {"wells": rows[:MAX_ROWS], "wells_cut": max(0, len(rows) - MAX_ROWS), "groups_are": groups}
    notes.append(f"The number of clusters was given, not found: any cells can be split into {state.cluster_count}. A cluster's number has "
                 "no meaning.")
    filled = int(np.count_nonzero(counts))
    if filled < state.cluster_count:
        notes.append(f"{state.cluster_count} clusters were asked for and {filled} have cells.")
    if len(ids) > _CLUSTER_COLOURS:
        notes.append(f"The picture has {_CLUSTER_COLOURS} colors for {len(ids)} clusters, so some clusters share one.")
    if sampled:
        notes.append(f"The clusters were found in {clusters.n_sampled:,} cells sampled from {len(clusters.labels):,}; every other cell was "
                     "put in the nearest one.")
    return out


_POOLED = ("Every cell of the groups is in it together, so features can go together because the wells or the groups differ, and not within "
           "any one well.")


def _read_correlation(page: PageFigure, result: dict, notes: list[str]) -> tuple[dict, list[str]]:
    names, corr = result["data"]["feature_labels"], np.asarray(result["corr"], dtype=float)
    pairs_drawn = result["view"] != "heatmap"
    out: dict = {"measure": "Pearson's r over cells"}
    if not pairs_drawn:
        corr = _matrix(page.figure.axes[0])
    elif missing := names[int(round(len(page.figure.axes) ** 0.5)):]:
        out["features_not_in_the_picture"] = missing
        notes.append(f"The picture has pair plots of the first {len(names) - len(missing)} features. The numbers are of all of them.")
    if pairs_drawn:
        notes.append("The picture shows the cells of each pair of features. The numbers beside it, r of each pair, are not drawn on it.")
    rows = [{"feature": names[i], "with": names[j], "r": float(corr[i, j])} for i in range(len(names)) for j in range(i)]
    rows.sort(key=lambda row: -abs(row["r"]) if np.isfinite(row["r"]) else 1.0)
    notes.append(_POOLED)
    _say_constant(result["data"], notes, "it has no correlation")
    return ({**out, "pairs": rows[:MAX_ROWS], "pairs_cut": max(0, len(rows) - MAX_ROWS), "randomness": NO_CHANCE},
            [f"Pearson's r of each pair of {len(names)} features, over {len(result['data']['X']):,} cells"])


def _read_clustering(page: PageFigure, result: dict, notes: list[str]) -> tuple[dict, list[str]]:
    data, clusters = result["data"], result["clusters"]
    out = _clusters(page, result, notes)
    bars = [[float(b.get_height()) for b in bar] for bar in _panel(page, "Phenotype composition").containers]
    for row in out["groups_are"]:
        if row["group"] in result["group_names"]:
            at = result["group_names"].index(row["group"])
            row["bar"] = {str(c): bars[i][at] for i, c in enumerate(result["cluster_ids"])}
    notes.append("bar is what is drawn: each cluster's share of all the group's cells together, so a well with more cells weighs more. share is "
                 "the average of its wells' own shares.")
    drawn = _matrix(_panel(page, "Cluster feature profile"))
    out["profile"] = [{"cluster": str(c), **dict(zip(data["feature_labels"], map(float, row), strict=True))}
                      for c, row in zip(result["profile"]["cluster_ids"], drawn, strict=True)]
    out["profile_is"] = ("each cluster's average of each feature, in standard deviations of all cells from the average of all cells. It says "
                         "what the cells of a cluster are like.")
    _say_constant(data, notes, "it tells no clusters apart")
    projection = _projection(page, result)
    return ({**out, "positions": {k: projection[k] for k in ("axes", "groups_are")}},
            [f"{clusters.n_clusters} clusters by {'k-means' if page.state.cluster_method == 'kmeans' else 'hierarchical clustering'} of "
             f"{len(data['feature_cols'])} features, {data['n_cells']:,} cells"])


def _read_faceting(page: PageFigure, result: dict, notes: list[str]) -> tuple[dict, list[str]]:
    pivot, data = result["pivot"], result["data"]
    rows = [{result["row_factor"]: name, result["col_factor"]: other, "value": float(value)}
            if result["row_factor"] != result["col_factor"] else {result["row_factor"]: f"{name} / {other}", "value": float(value)}
            for name, line in zip(pivot.row_labels, _matrix(page.figure.axes[0]), strict=True)
            for other, value in zip(pivot.col_labels, line, strict=True)]
    what = {"count": "number of cells", "std": "standard deviation over cells"}.get(result["agg"], f"{result['agg']} over cells")
    if "well" not in (result["row_factor"], result["col_factor"]):
        notes.append("A value here is over the cells of all wells of its group together. Set facet_row to well for a value a well.")
    if any(not np.isfinite(row["value"]) for row in rows):
        notes.append("A value of null is of no cells, or of too few for this statistic. It is not zero.")
    return ({"rows_are": result["row_factor"], "columns_are": result["col_factor"], "value_is": what, "values": rows[:MAX_ROWS],
             "values_cut": max(0, len(rows) - MAX_ROWS), "randomness": NO_CHANCE},
            [f"The {what} of {result['value_label']} by {result['row_factor']} and {result['col_factor']}, {data['n_cells']:,} cells"])


_READ = {"Dimension reduction": _read_projection, "Correlation": _read_correlation, "Clustering": _read_clustering,
         "Faceting": _read_faceting}
