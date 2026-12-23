"""Statistics-tab computation helpers for ReviewApp."""

from __future__ import annotations

import math
import statistics as _pystats
from dataclasses import dataclass

import numpy as np

from review.data.data_loading import (
    get_rows,
    is_ratio_key,
)
from core.safe import swallow
from review.domain.significance import p_phrase, significance_stars
from review.features.stats import _result_rows as _rows
from review.features.stats import results_table_view as _tables
from review.features.stats._report import (
    dunnett_lines, effect_size_text, omnibus_lines, paired_lines, two_way_lines,
)
from review.domain.stats_compute import ReplicateStat, group_replicate_stats, on_cell_values
from review.domain.size_classes import class_ratio_not_per_cell, is_class_ratio_column
from widgets.color_mark import ColorMark
from ui import buttons


#: Every entry the Test combo offers, in the order it offers them, with what
#: each one needs. **One roster**, because the same three facts — is this test
#: rank-based, does it pair, does it need a sample variable — were being
#: re-derived from the label's spelling at each site that asked, and a fourth
#: site that asked differently is how a test comes to run under another test's
#: rules. ``tab_view`` fills the combo from this and nothing else.
#:
#: ``kind`` is what the run branches on; ``parametric`` picks the omnibus to
#: match, so a rank-based run is not gated by an ANOVA.
TESTS: tuple[dict, ...] = (
    {"label": "t-test (Welch, unequal var)", "kind": "pairwise",
     "parametric": True, "needs": ()},
    {"label": "t-test (Student, pooled var)", "kind": "pairwise",
     "parametric": True, "needs": ()},
    {"label": "Wilcoxon rank-sum", "kind": "pairwise",
     "parametric": False, "needs": ()},
    {"label": "Mann-Whitney U", "kind": "pairwise",
     "parametric": False, "needs": ()},
    {"label": "KS test (2 wells only)", "kind": "ks",
     "parametric": False, "needs": ()},
    {"label": "Dunnett (vs control group)", "kind": "dunnett",
     "parametric": True, "needs": ("control",)},
    {"label": "Paired t-test", "kind": "paired",
     "parametric": True, "needs": ("pairing",)},
    {"label": "Wilcoxon signed-rank", "kind": "paired",
     "parametric": False, "needs": ("pairing",)},
    {"label": "Two-way ANOVA", "kind": "two_way",
     "parametric": True, "needs": ("factor_a", "factor_b")},
    # The same table on ln(value). The interaction then tests a ratio of
    # ratios — "is Mut/WT different under the drug from under the vehicle?" —
    # where on raw values it tests a difference of differences, which is a
    # different question with a different answer on the same plate.
    {"label": "Two-way ANOVA (log scale)", "kind": "two_way",
     "parametric": True, "needs": ("factor_a", "factor_b"), "log": True},
)

TEST_LABELS: tuple[str, ...] = tuple(t["label"] for t in TESTS)


def test_labels(kind: str | None = None) -> list[str]:
    """The tests on offer, of one *kind* or of every kind, by the names the Test list shows."""
    return [t["label"] for t in TESTS if kind is None or t["kind"] == kind]


def test_spec(label: str) -> dict:
    """The roster entry for *label*, falling back to the first pairwise test.

    A label the roster does not know is a saved view state from another version
    or one edited by hand; degrading to Welch is what every other combo in the
    app does with an unknown stored value, and it beats raising while drawing.
    """
    for entry in TESTS:
        if entry["label"] == str(label):
            return entry
    return TESTS[0]


_STAT_LABELS = {
    "mean": "Mean (above threshold)",
    "mean_all": "Mean (all cells)",
    "median": "Median (above threshold)",
    "fraction": "Fraction above threshold",
}


def _statistic_words(statistic: str, cut: bool) -> str:
    """How the report names *statistic*: a mean or a median "above threshold" is of all the cells when no cutoff
    applies to the column tested (*cut*, ``core.threshold_note.cut_applies``)."""
    label = _STAT_LABELS.get(statistic, statistic)
    return label if cut or statistic not in ("mean", "median") else label.replace("(above threshold)", "(all cells)")


#: The Statistic list's entries, in its order.
STATISTIC_LABELS = tuple(_STAT_LABELS.values())


def _stats_state(ctx):
    """The tab's state slice, tolerating a context that holds none (see :func:`_stats_groups`)."""
    return getattr(getattr(ctx, "state", None), "stats", None)


def selected_test(ctx) -> str:
    """The Test the band chooses: its stored label, or the roster's first when none is stored or it is unknown."""
    label = str(getattr(_stats_state(ctx), "test", "") or "")
    return label if label in TEST_LABELS else TEST_LABELS[0]


def selected_statistic(ctx) -> str:
    """The Statistic's label the band chooses."""
    label = str(getattr(_stats_state(ctx), "statistic", "") or "")
    return label if label in STATISTIC_LABELS else STATISTIC_LABELS[0]


def timepoint_options(ctx) -> list[str]:
    """The timepoints on offer as strings, or ``["—"]`` while the dataset has none."""
    return list(getattr(_stats_state(ctx), "tp_options", ()) or ()) or ["—"]


def selected_timepoint(ctx) -> str:
    """The tested timepoint: the stored one while it is on offer, else the first on offer."""
    options = timepoint_options(ctx)
    value = str(getattr(_stats_state(ctx), "timepoint", "") or "")
    return value if value in options else options[0]


def channel_options(ctx) -> list[str]:
    """Every measurement column the Channel list offers: the fluorescence channels (upper-case, as the rest of the app
    shows them, with a ``(spots)`` entry for an smFISH channel), the ratios, and the shape features; ``["—"]`` when
    the dataset has none."""
    from review.core.channel_state_controller import ratio_label_for
    from review.domain.size_classes import shape_column_label

    options: list[str] = []
    for ch in list(ctx.state.channel.fluor_channels or []):
        # ``ch`` stays lower-case for the smFISH-channel membership test.
        options.append(ch.upper())
        if ch in ctx.state.channel.smfish_channels:
            options.append(f"{ch.upper()} (spots)")
    # Ratio "channels" and shape-class features resolve through ``_label_to_channel_key`` in
    # ``col_for_scatter_entry``, and the Property combo collapses to a single Calculated Val for them.
    options.extend(ratio_label_for(ctx, r) for r in ctx.state.channel.ratio_metrics)
    options.extend(shape_column_label(c) for c in (ctx.state.channel.shape_features or []))
    return options or ["—"]


def selected_channel(ctx) -> str:
    """The Channel the band chooses: the stored entry while it is on offer, else the active channel when that is, else
    the first (upper-case: the options display upper-case while the token is lower-case)."""
    options = channel_options(ctx)
    value = str(getattr(_stats_state(ctx), "channel", "") or "")
    if value in options:
        return value
    active = (ctx.state.channel.active_channel or "").upper()
    return active if active in options else options[0]


def control_options(ctx) -> list[tuple[str, str]]:
    """``(label, value)`` for a Dunnett control: the tab's own groups that hold wells."""
    return [(g.name, g.name) for g in _stats_groups(ctx) if g.wells]


def _effective(value, options: list[tuple[str, str]]) -> str:
    values = [v for _label, v in options]
    return value if value in values else (values[0] if values else "")


def selected_control(ctx) -> str:
    return _effective(str(getattr(_stats_state(ctx), "control", "") or ""), control_options(ctx))


def selected_variable(ctx, which: str) -> str:
    """The sample-variable id *Pair by* / *Factor* (``"a"``) or *and* (``"b"``) holds, or ``""``."""
    return _effective(str(getattr(_stats_state(ctx), f"var_{which}", "") or ""), _variable_choices(ctx))


def refresh_controls(ctx) -> None:
    """Re-read every spec-built control of the band from the state (``ui.controls.binding.Binder``)."""
    binder = ctx.widgets.get_or_none("_stats_binder")
    if binder is not None:
        binder.refresh()


def collect_group_replicates(
    ctx,
    grp,
    target_t: float,
    *,
    val_col: str | None = None,
    threshold: float | None = None,
    statistic: str = "mean",
    use_fov: bool = True,
) -> list[tuple[ReplicateStat, float | None]]:
    """Each replicate of the group that has counted cells, with its value for the test.

    The value is ``None`` where the statistic is not defined for the replicate (no cell above the cutoff has no mean),
    and a replicate without a value is not a sample. A replicate with no counted cell at all is not in the list.

    The replicate unit is decided by the SHARED :func:`replicate_unit` rule and
    the values come from the SHARED :func:`group_replicate_stats` producer — the
    exact same per-replicate values the bar/line error bars reduce — so the test's
    ``n`` and the plotted spread can never disagree.
    """
    val_col = val_col or ctx.state.channel.active_val_col
    if threshold is None:
        try:
            threshold = float(on_cutoff_for_column(
                ctx, val_col, channel=ctx.state.channel.active_channel))
        except Exception:
            threshold = float(ctx.state.channel.threshold)
    threshold = float(threshold)

    reps = group_replicate_stats(
        ctx, grp.wells, target_t, use_fov=use_fov,
        val_col=val_col, threshold=threshold,
    )
    out: list[tuple[ReplicateStat, float | None]] = []
    for r in reps:
        s = r.summary(statistic)
        out.append((r, float(s) if s is not None and np.isfinite(s) else None))
    return out


def collect_group_values(
    ctx,
    grp,
    target_t: float,
    *,
    val_col: str | None = None,
    threshold: float | None = None,
    statistic: str = "mean",
    use_fov: bool = True,
) -> list[float]:
    """The samples of the group's test: the values :func:`collect_group_replicates` could compute.

    Returns ``[]`` when there are no loaded wells; a single-well group with FOV mode off yields a single value
    (``n=1``), which the caller declines as untestable.
    """
    return [value for _rep, value in collect_group_replicates(
        ctx, grp, target_t, val_col=val_col, threshold=threshold, statistic=statistic, use_fov=use_fov)
        if value is not None]


def collect_group_per_cell_values(
    ctx, grp, target_t: float, *, val_col: str | None = None,
    threshold: float | None = None,
) -> list[float]:
    """The group's ON cells' values at *target_t*, for the KS test (distribution comparison).

    The ON population is ``stats_compute.on_cell_values``' — the one the bar,
    line and replicate statistics take their mean over: cells inside the
    thresholding gate when scatter-gate thresholding is active, cells above
    *threshold* otherwise.
    """
    val_col = val_col or ctx.state.channel.active_val_col
    if threshold is None:
        try:
            threshold = float(on_cutoff_for_column(
                ctx, val_col, channel=ctx.state.channel.active_channel))
        except Exception:
            threshold = float(ctx.state.channel.threshold)
    threshold = float(threshold)
    chunks: list[np.ndarray] = []
    for lbl in grp.wells:
        if lbl not in ctx.state.dataset.well_paths:
            continue
        df = get_rows(ctx, lbl)
        if df is None or df.empty or "timepoint_hours" not in df.columns:
            continue
        values = on_cell_values(ctx, df, target_t, val_col=val_col, threshold=threshold)
        if values.size:
            chunks.append(values)
    return np.concatenate(chunks).tolist() if chunks else []


def _channel_label_for_val_col(val_col: str) -> str:
    """Human-readable channel label for the chart title / status string."""
    if is_ratio_key(val_col):
        return val_col.split(":", 1)[-1]
    from review.data.metric_labels import split_metric_col
    parts = split_metric_col(val_col)
    if parts is None:
        return val_col
    ch, metric_key, label = parts
    if metric_key == "smfish_count":
        return f"{ch.upper()} (spots)"
    if metric_key == "mean_intensity":
        # Preserve the legacy bare-channel label for mean intensity so existing
        # chart titles ("GFP") stay unchanged when the user hasn't picked a
        # non-default property.
        return ch.upper()
    return label


def draw_ks_cdf(ctx, group_vals: list[tuple[str, list[float]]], tp_str: str, well_colors: list[str]) -> None:
    """Draw empirical CDFs for the two KS-test groups."""
    app = ctx.window  # transitional: widget-heavy body still reads app._stats_*
    ax = app._stats_ax
    ax.cla()
    colors = [well_colors[0], well_colors[1]]
    val_col = ""
    try:
        val_col = app._stats_active_val_col()
    except Exception:
        val_col = app._app_state.channel.active_val_col
    for (name, vals), color in zip(group_vals, colors):
        if not vals:
            continue
        # Arrays, not list comprehensions: the same shape the Line tab's CDF
        # panel carried, where a plate-sized group ran out of memory building
        # the y-values. ``np.concatenate`` keeps the duplicated end points that
        # make ``step(where="post")`` close the curve at 0 and 1.
        sv = np.sort(np.asarray(vals, dtype=float))
        n = sv.size
        xs = np.concatenate(([sv[0]], sv, [sv[-1]]))
        ys = np.concatenate(([0.0], np.arange(1, n + 1, dtype=float) / n, [1.0]))
        ax.step(xs, ys, where="post", label=name, color=color, linewidth=1.5)
    ax.set_xlabel(_channel_label_for_val_col(val_col) or "value", fontsize=theme.PlotType.small)
    ax.set_ylabel("Cumulative fraction", fontsize=theme.PlotType.small)
    ax.set_title(f"Empirical CDF  —  {timepoint_label(tp_str)}", fontsize=theme.PlotType.body)
    from review.core.plot_style import style_legend
    style_legend(ax.legend(fontsize=theme.PlotType.small, framealpha=0.0, facecolor="none"), ax)
    ax.tick_params(labelsize=theme.PlotType.caption)
    ax.set_ylim(-0.02, 1.05)
    try:
        app._stats_fig.tight_layout(pad=0.8)
    except Exception:
        swallowed()  # was: pass (silent except)
    app._stats_canvas_widget.draw_idle()


def _bh_adjust(pair_results) -> dict:
    """Benjamini-Hochberg FDR-adjusted p-values keyed by pair index.

    ``pair_results`` items are ``(name_a, name_b, stat_name, stat_value, p, err)``
    (``p`` at index 4). Returns ``{}`` when fewer than two p-values exist, so a
    single comparison is never labelled as adjusted.

    The arithmetic is :func:`review.domain.stats_tests.bh_adjust` — the one
    routine the Bar plot's ratio brackets and the Nanowells page also use. A
    pair with no p (``None``, or a non-finite value) is not a member of the
    family: charging the computable pairs for a comparison nobody could make
    inflates every adjusted p beside it.
    """
    from review.domain.stats_tests import bh_adjust

    adjusted = bh_adjust([r[4] for r in pair_results])
    out = {i: float(p) for i, p in enumerate(adjusted) if p is not None}
    return out if len(out) >= 2 else {}


def _run_pair_tests(group_vals, test, is_ks):
    """Run the chosen scipy test over every group pair.

    Returns ``[(name_a, name_b, stat_name, stat_value, p, err), ...]``. Pure /
    deterministic — no widgets, no app state. ``group_vals`` is ``[(name, [values]), ...]``."""
    import scipy.stats as _st
    pairs = [(group_vals[i], group_vals[j])
             for i in range(len(group_vals)) for j in range(i + 1, len(group_vals))]
    out = []
    for (name_a, vals_a), (name_b, vals_b) in pairs:
        stat_name = "?"
        stat_value = None
        p = None
        err = None
        try:
            if test.startswith("t-test"):
                pooled = ("pooled" in test.lower()) or ("student" in test.lower())
                res = _st.ttest_ind(vals_a, vals_b, equal_var=pooled)
                stat_name = "t"
            elif test.startswith(("Wilcoxon", "Mann")):
                # One test under two names, and one routine: exact whenever the
                # arrangements can be enumerated (``rank_sum_test`` says why
                # ``ranksums`` and ``mannwhitneyu`` are not used directly).
                from review.domain.stats_tests import rank_sum_test
                rank = rank_sum_test(vals_a, vals_b)
                wilcoxon = test.startswith("Wilcoxon")
                stat_name = "W" if wilcoxon else "U"
                if not rank.ok:
                    out.append((name_a, name_b, stat_name, None, None, rank.undefined))
                    continue
                out.append((name_a, name_b, stat_name,
                            float(rank.w if wilcoxon else rank.u), float(rank.p), None))
                continue
            elif is_ks:
                res = _st.ks_2samp(vals_a, vals_b)
                stat_name = "D"
            else:
                out.append((name_a, name_b, stat_name, stat_value, p, "Unknown test."))
                continue
            p = float(res.pvalue)
            stat_value = float(res.statistic)
            if not math.isfinite(p):
                # scipy answers NaN, without raising, for two groups that are
                # each constant at the same value (a fraction saturated at 1.0
                # in every well). That is a test that could not be computed, and
                # carrying the NaN on gave the pair a finite *adjusted* p. Two
                # groups constant at *different* values are left alone: scipy's
                # p of 0 with an infinite statistic is the limit of a real test.
                p = stat_value = None
                err = ("the test returned no finite result — both groups hold "
                       "the same constant value, so there is nothing to test")
        except Exception as exc:
            err = str(exc)
        out.append((name_a, name_b, stat_name, stat_value, p, err))
    return out


def _pair_effect_sizes(group_vals):
    """One :class:`EffectSize` per pair, in ``_run_pair_tests``' own order.

    A parallel list rather than a sixth element of that function's tuple: the
    tuple's shape is read positionally by ``_bh_adjust`` and by two formatters,
    and widening it to carry a quantity none of them use is how an index goes
    stale. Same pair order, built from the same list, so ``zip`` is safe.
    """
    from review.domain.stats_tests import effect_size

    return [effect_size(vals_a, vals_b)
            for i, (_na, vals_a) in enumerate(group_vals)
            for _nb, vals_b in group_vals[i + 1:]]


def collect_group_values_by_variable(ctx, grp, target_t, variable_id, *,
                                     val_col, threshold, statistic, use_fov):
    """``{value label: statistic}`` for one group, split by a sample variable.

    The pairing key for a paired test. Both it and the two-way ANOVA need to
    know *which* replicate of group A corresponds to which of group B, and that
    correspondence does not exist in the data model except as a sample variable
    the user declared — a `replicate` or `batch` axis.

    A well with no value for the variable is left out rather than pooled into a
    default bucket, and a value several of the group's wells hold takes their
    mean, because the pairing unit is the *value* and not the well.
    """
    from review.domain.batch_models import BarGroup as _BarGroup
    from review.domain.sample_variables import MIXED, roll_up

    vset = getattr(ctx.state.selection, "variables", None)
    variable = vset.by_id(variable_id) if vset is not None else None
    if variable is None:
        return {}
    well_paths = ctx.state.dataset.well_paths or {}
    by_value: dict[str, list[float]] = {}
    for well in grp.wells:
        if well not in well_paths:
            continue
        value_id = roll_up(vset, variable_id, [well])
        # ``MIXED`` cannot arise for a single well today, and is excluded
        # anyway: it is a *string* like a real value id, so an ``isinstance``
        # check alone would key a pairing bucket on "these disagree".
        if not isinstance(value_id, str) or value_id == MIXED:
            continue
        vals = collect_group_values(
            ctx, _BarGroup(grp.name, solo_wells=[well]), target_t,
            val_col=val_col, threshold=threshold, statistic=statistic,
            use_fov=use_fov)
        if vals:
            by_value.setdefault(variable.display_label(value_id), []).extend(vals)
    return {label: float(sum(vs) / len(vs)) for label, vs in by_value.items() if vs}


def _variable_label(ctx, variable_id: str) -> str:
    """A variable's own name, for the report — ``""`` when it is gone."""
    vset = getattr(ctx.state.selection, "variables", None)
    variable = vset.by_id(variable_id) if vset is not None else None
    return getattr(variable, "name", "") or ""


def compute_pairwise(ctx, *, groups, target_t, val_col, statistic, threshold, test,
                     use_fov: bool = True) -> list:
    """Widget-free computation of the structured pairwise results that drive the
    Bar-plot significance brackets (``StatsState.pairwise``).

    Deterministic given the same config + underlying data (scipy tests + BH-FDR;
    no randomness), so it reproduces the exact brackets. Returns ``[]`` when a
    result can't be produced (fewer than 2 non-empty groups, a group with no
    samples, invalid KS config, or scipy missing). Used by both ``run_stats``
    (live) and Saved-Plot restore (re-run)."""
    groups = [g for g in (groups or []) if g.wells]
    if len(groups) < 2:
        return []
    test = str(test)
    is_ks = test.startswith("KS")
    if is_ks and (len(groups) != 2 or any(len(g.wells) != 1 for g in groups)):
        return []
    if is_ks and is_class_ratio_column(val_col):
        return []                    # no per-cell values to compare (``size_classes.class_ratio_not_per_cell``)
    try:
        import scipy.stats  # noqa: F401  (availability probe)
    except ImportError:
        return []
    group_vals: list[tuple[str, list[float]]] = []
    for g in groups:
        if is_ks:
            vals = collect_group_per_cell_values(ctx, g, target_t,
                                                 val_col=val_col, threshold=threshold)
        else:
            vals = collect_group_values(ctx, g, target_t, val_col=val_col,
                                        threshold=threshold, statistic=statistic,
                                        use_fov=use_fov)
        # A meaningful test needs >=2 replicate values; a single-well group with
        # FOV mode off yields only 1 (no replicates) and is declined here.
        if not vals or (not is_ks and len(vals) < 2):
            return []
        group_vals.append((g.name, vals))
    pair_results = _run_pair_tests(group_vals, test, is_ks)
    adjusted = _bh_adjust(pair_results)
    group_wells = {g.name: sorted(g.wells) for g in groups}
    out: list[dict] = []
    for idx, (name_a, name_b, _sname, _sval, p, err) in enumerate(pair_results):
        if err is not None or p is None:
            continue
        out.append({
            "a": name_a,
            "b": name_b,
            "a_wells": group_wells.get(name_a, []),
            "b_wells": group_wells.get(name_b, []),
            "p": float(p),
            "p_adj": float(adjusted.get(idx, p)),
            # Whether ``p_adj`` above is an *adjusted* number or simply a copy
            # of the raw p. ``_bh_adjust`` returns an empty map when there is
            # only one comparison to make, and the record still needs a
            # ``p_adj`` for every reader that draws it — so the two cases are
            # indistinguishable from the values alone. The Bar plot's brackets
            # quote the number by name when they print it, and calling a raw p
            # ``p_BH`` would attribute a correction that was never applied.
            "p_adj_applied": bool(idx in adjusted),
            "test": test,
            "stat": str(statistic),
            "val_col": str(val_col),
            "target_t": float(target_t),
        })
    return out


def _sig_marker(p: float) -> str:
    """Significance stars for a p-value (audit A5): ``***``/``**``/``*``/``ns``.

    The ladder itself lives in ``domain/significance.py``, shared with the Bar
    plot's brackets: this report and that figure state the same comparison, and
    two private copies of the thresholds are two chances for the panel and the
    text beside it to disagree about whether a result was significant.
    """
    return significance_stars(p)


def _resolve_sample_units(is_ks: bool, use_fov: bool) -> str:
    """The 'Samples:' descriptor for the report header (audit A5)."""
    if is_ks:
        return "per-cell values"
    if use_fov:
        return "per-FOV (FOVs pooled across each group's wells)"
    return "per-well samples"


def _build_header_lines(
    *, test: str, channel_lbl: str, stat_lbl: str, threshold: float, cut: bool,
    tp_str: str, is_ks: bool, use_fov: bool,
) -> list[str]:
    """Assemble the report header block (audit A5). Pure — takes resolved
    labels and returns the lines, including the FOV-mode note."""
    sample_units = _resolve_sample_units(is_ks, use_fov)
    header_lines: list[str] = [
        f"Test:       {test}",
        f"Channel:    {channel_lbl}",
        f"Statistic:  {stat_lbl}" if not is_ks else "Statistic:  per-cell distribution",
        f"Threshold:  {threshold:.2f}" if cut else "Threshold:  none (every included cell counts)",
        f"Timepoint:  {timepoint_label(tp_str)}",
        f"Samples:    {sample_units}",
        "",
    ]
    if use_fov and not is_ks:
        header_lines.insert(-1,
            "Note:       FOV mode is ON — each field of view is one replicate, "
            "pooled across all of a group's wells (n = total FOVs per group).")
        header_lines.insert(-1, "")
    return header_lines


def _format_group_summary_lines(group_vals: list[tuple[str, list[float]]]) -> list[str]:
    """Per-group n/mean/median/sd summary block (audit A5). Pure."""
    lines: list[str] = []
    for name_a, vals_a in group_vals:
        if not vals_a:
            continue
        med = _pystats.median(vals_a)
        try:
            sd_val = _pystats.stdev(vals_a) if len(vals_a) > 1 else 0.0
        except _pystats.StatisticsError:
            sd_val = 0.0
        lines.append(
            f"{name_a}:  n={len(vals_a)}  "
            f"mean={sum(vals_a)/len(vals_a):.4g}  "
            f"median={med:.4g}  "
            f"sd={sd_val:.4g}"
        )
    lines.append("")
    return lines


def _format_pairwise_lines(pair_results, adjusted: dict, show_adjusted: bool,
                           effects=None) -> list[str]:
    """Pairwise test results + BH-adjusted p-values (audit A5). Pure.

    Both p-values go through :func:`~review.domain.significance.p_phrase`,
    which is the same assembly the Bar plot's brackets print. Sharing the ladder
    and spelling the number two ways would have left half the divergence in
    place: this line used ``:.4g`` while a bracket used ``%.3g``, so one run
    read ``p = 0.03125`` here and ``p = 0.0312`` on the panel beside it — and,
    worse, an underflowed p printed as a flat ``p = 0``, the one thing the
    shared module exists to make impossible.
    """
    lines: list[str] = []
    for idx, (name_a, name_b, stat_name, stat_value, p, err) in enumerate(pair_results):
        lines.append(f"── {name_a}  vs  {name_b} ──")
        if err is not None:
            lines.append(f"  Error: {err}")
        elif p is not None and stat_value is not None:
            line = (f"  {stat_name} = {stat_value:.4f}   "
                    f"{p_phrase(p)}   {_sig_marker(p)}")
            if show_adjusted and idx in adjusted:
                ap = adjusted[idx]
                line += f"   |   {p_phrase(ap, adjusted=True)}   {_sig_marker(ap)}"
            lines.append(line)
            # The effect size on its own line under the p, always. With three
            # replicate wells a p-value says very little on its own, and a
            # reader who is given only the p will quote only the p.
            if effects is not None and idx < len(effects):
                text = effect_size_text(effects[idx])
                if text:
                    lines.append(f"  {text}")
        lines.append("")
    if show_adjusted:
        lines.append(
            f"p_BH: Benjamini-Hochberg FDR-adjusted p-value across "
            f"{len(adjusted)} pairwise comparison(s). Report p_BH alongside "
            f"raw p when quoting significance with 3+ groups."
        )
        lines.append("")
    return lines


def _group_named(groups, name: str) -> "BarGroup | None":
    """The comparison group called *name*, or ``None``.

    ``None`` means the tab's groups moved between resolving the samples and
    formatting the report — a caller must not read it as an empty group, which
    would pair against nothing and report a test that ran on no data.
    """
    for g in groups:
        if g.name == name:
            return g
    return None


def _two_way_rows(ctx, grp, target_t, id_a, id_b, *,
                  val_col, threshold, statistic, use_fov) -> list[tuple]:
    """``(level_a, level_b, value)`` per well of *grp*, for the ANOVA.

    Per **well**, not per group: a two-way ANOVA needs replicates inside each
    cell of the two factors, and a group summarised to one number contributes a
    single observation to one cell — which is the design the domain module
    declines for having no residual degrees of freedom.

    The unit *within* a well follows the tab's shared FOV rule, like every other
    test here: with FOV mode off a well is one row, and with it on each field is
    a row. The second is pseudo-replication for this table — three fields of one
    well are not three replicates of that well's dose — so the caller says so
    above the table rather than letting the residual df imply otherwise.
    """
    from review.domain.batch_models import BarGroup as _BarGroup
    from review.domain.sample_variables import MIXED, roll_up

    vset = getattr(ctx.state.selection, "variables", None)
    var_a = vset.by_id(id_a) if vset is not None else None
    var_b = vset.by_id(id_b) if vset is not None else None
    if var_a is None or var_b is None:
        return []
    well_paths = ctx.state.dataset.well_paths or {}
    rows = []
    for well in grp.wells:
        if well not in well_paths:
            continue
        va = roll_up(vset, id_a, [well])
        vb = roll_up(vset, id_b, [well])
        if not isinstance(va, str) or va == MIXED:
            continue
        if not isinstance(vb, str) or vb == MIXED:
            continue
        for value in collect_group_values(
                ctx, _BarGroup(grp.name, solo_wells=[well]), target_t,
                val_col=val_col, threshold=threshold, statistic=statistic,
                use_fov=use_fov):
            rows.append((var_a.display_label(va), var_b.display_label(vb),
                         float(value)))
    return rows


@dataclass(frozen=True)
class OtherTest:
    """What Dunnett's test, a paired test or the two-way ANOVA gave (:func:`other_test`): one of ``dunnett``, ``pairs`` and
    ``two_way``, or ``declined``, the report's lines saying why it was not run."""

    declined: tuple[str, ...] = ()
    dunnett: object = None
    #: ``(group, group, PairedResult)`` for every pair, and the variable their replicates are matched on.
    pairs: tuple = ()
    paired_by: str = ""
    two_way: object = None
    log: bool = False


def other_test(ctx, *, spec, groups, group_vals, target_t, val_col, threshold, statistic, use_fov,
               control: str, var_a: str, var_b: str) -> OtherTest:
    """Run Dunnett's test, a paired test, or the two-way ANOVA on these samples: with *control* (a group's name), or with the
    sample variables whose ids are *var_a* and *var_b*.

    One function because all three share the same shape — resolve what the test
    needs, decline in words if it is not there, otherwise hand
    pure lists to ``domain/stats_tests``. Splitting them
    into three would put three copies of the decline-with-a-reason path in three
    places, and that path is the one §7 cares about.
    """
    from review.domain import stats_tests as _st

    how = {"val_col": val_col, "threshold": threshold, "statistic": statistic, "use_fov": use_fov}
    if spec["kind"] == "dunnett":
        by_name = dict(group_vals)
        if control not in by_name:
            return OtherTest(declined=(f"Dunnett: not run — pick a control group. "
                                       f"'{control}' is not one of the groups being compared.",))
        return OtherTest(dunnett=_st.dunnett_vs_control(
            control, by_name[control], [(n, v) for n, v in group_vals if n != control]))

    if spec["kind"] == "paired":
        label = _variable_label(ctx, var_a)
        if not label:
            return OtherTest(declined=(
                "Paired test: not run — pick the variable that says which "
                "replicate of one group matches which of the other. "
                "Define one on Home → Variables (a batch or day axis).",
                "",
                "Pairing by list order is not offered: which replicate "
                "corresponds to which is a fact about the data, and a test "
                "that guessed it would produce a number with no basis."))
        # ``group_vals`` was built from ``groups`` in this same call, so every
        # name resolves; the guard is here because a silent ``None`` would
        # reach ``collect_group_values_by_variable`` as an empty map and the
        # paired test would then decline naming the *variable* rather than the
        # missing group — a true-sounding reason for the wrong cause.
        maps = {}
        for name, _vals in group_vals:
            grp = _group_named(groups, name)
            if grp is None:                                  # pragma: no cover
                continue
            maps[name] = collect_group_values_by_variable(ctx, grp, target_t, var_a, **how)
        names = [name for name, _vals in group_vals if name in maps]
        return OtherTest(paired_by=label, pairs=tuple(
            (a, b, _st.paired_test(maps[a], maps[b], parametric=spec["parametric"]))
            for i, a in enumerate(names) for b in names[i + 1:]))

    # two_way
    label_a, label_b = _variable_label(ctx, var_a), _variable_label(ctx, var_b)
    if not label_a or not label_b:
        return OtherTest(declined=("Two-way ANOVA: not run — pick two sample variables. "
                                   "Define them on Home → Variables.",))
    if var_a == var_b:
        return OtherTest(declined=(f"Two-way ANOVA: not run — both factors are '{label_a}'. "
                                   "Two-way needs two different variables.",))
    # **Each well once, however many groups hold it.** Comparison groups may
    # overlap — ``stats_apply_drag`` adds a well to the active group and never
    # removes it from another, and ``stats_refresh_map`` documents the overlap
    # as supported — so iterating groups double-counts every shared well. On a
    # balanced 2x2 with one well in two groups that halves every p-value and
    # doubles the residual df, with nothing in the table saying the n moved.
    # The ANOVA's unit is the well, so the wells are what is de-duplicated.
    seen: set[str] = set()
    rows = []
    for grp in groups:
        fresh = [w for w in grp.wells if w not in seen]
        seen.update(fresh)
        if not fresh:
            continue
        rows += _two_way_rows(ctx, BarGroup(grp.name, solo_wells=fresh), target_t, var_a, var_b, **how)
    log = bool(spec.get("log"))
    if log:
        # A value ≤ 0 has no logarithm. Dropping it would test the remaining
        # replicates as if the design were complete, so the run is declined
        # and the count named instead.
        bad = sum(1 for _a, _b, v in rows if not v > 0)
        if bad:
            return OtherTest(declined=(f"Two-way ANOVA (log scale): not run — {bad} of {len(rows)} "
                                       f"replicate values are ≤ 0, so they have no logarithm. Use "
                                       f"Two-way ANOVA on raw values, or check the background.", ""))
        rows = [(a, b, math.log(v)) for a, b, v in rows]
    return OtherTest(two_way=_st.two_way_anova(rows, factor_a=label_a, factor_b=label_b), log=log)


def _alternative_test_lines(ctx, *, use_fov, **asked) -> list[str]:
    """The report block for :func:`other_test` with what the page's pickers hold."""
    got = other_test(ctx, use_fov=use_fov, control=selected_control(ctx), var_a=selected_variable(ctx, "a"),
                     var_b=selected_variable(ctx, "b"), **asked)
    if got.declined:
        return list(got.declined)
    if got.dunnett is not None:
        return dunnett_lines(got.dunnett)
    if got.two_way is None:
        lines = [f"Paired by {got.paired_by}. Replicates are matched on the value each "
                 f"well holds for it, never on list order.", ""]
        for name_a, name_b, result in got.pairs:
            lines += paired_lines(name_a, name_b, result)
        return lines
    lines = two_way_lines(got.two_way, log=got.log)
    if use_fov and lines:
        # The same warning the pairwise header carries, on the table whose
        # residual df a reader will quote. With FOV mode on each field of view
        # is a row, so three fields of one well count as three replicates of
        # that well's dose *and* of its cell line — which is pseudo-replication,
        # and the df are exactly where it shows.
        lines.insert(1, FIELDS_IN_A_TWO_WAY)
    return lines


#: Said above a two-way table whose rows are fields.
FIELDS_IN_A_TWO_WAY = (
    "Replicates: per-FOV (FOV mode is ON). Each field of view is one row, so a single well contributes several "
    "replicates to its cell — the residual df reflect fields, not wells.")


def run_stats(ctx, *, collect_group_values_fn, draw_ks_cdf_fn) -> None:
    """Run the selected statistical test across all group pairs."""
    app = ctx.window  # transitional: widget-heavy body still reads app._stats_*
    # A run starts from empty tables: one that declines (no timepoint, too few groups, …) must not leave the
    # previous run's rows beside its reason.
    _fill_result_tables(ctx, [], [], {}, False, None)
    _stats_show_refusal(ctx, "")
    tp_str = selected_timepoint(ctx)
    if tp_str in ("—", ""):
        _stats_refuse(app._ctx, "No timepoint selected.")
        return
    try:
        target_t = float(tp_str)
    except ValueError:
        _stats_refuse(app._ctx, "Invalid timepoint.")
        return

    groups = [g for g in app._app_state.stats.groups if g.wells]
    if len(groups) < 2:
        _stats_refuse(app._ctx, "Define at least 2 non-empty groups to run a test.")
        return

    # The pickers list things that live elsewhere — the tab's groups, and the
    # plate's sample variables — and the run is the moment their contents
    # matter. Refreshing here means a control or a factor chosen before the
    # thing it names existed cannot silently be read from a stale list.
    with swallow("refresh the Statistics test inputs before a run"):
        refresh_stats_test_inputs(app._ctx)
    test = selected_test(ctx)
    spec = test_spec(test)
    kind = spec["kind"]
    is_ks = kind == "ks"

    if is_ks:
        if len(groups) != 2:
            _stats_refuse(app._ctx, "KS test requires exactly 2 groups.")
            return
        for g in groups:
            if len(g.wells) != 1:
                _stats_refuse(app._ctx,
                    "KS test requires each group to contain exactly 1 well.\n"
                    f"Group '{g.name}' has {len(g.wells)} well(s)."
                )
                return

    try:
        threshold = float(app._stats_active_threshold())
    except Exception:
        threshold = float(app._app_state.channel.threshold)
    try:
        val_col = app._stats_active_val_col()
    except Exception:
        val_col = app._app_state.channel.active_val_col
    try:
        statistic = app._stats_active_statistic()
    except Exception:
        statistic = "mean"
    use_fov = bool(app._use_fov_spread_active())
    channel_lbl = _channel_label_for_val_col(val_col)
    cut = cut_applies(app._ctx, val_col)
    stat_lbl = _statistic_words(statistic, cut)
    if is_ks and is_class_ratio_column(val_col):
        # A KS test compares two distributions of per-cell values, and a size-class ratio has none.
        _stats_refuse(app._ctx, class_ratio_not_per_cell(val_col))
        return

    group_vals: list[tuple[str, list[float]]] = []
    for g in groups:
        if is_ks:
            vals = collect_group_per_cell_values(
                app._ctx, g, target_t, val_col=val_col, threshold=threshold,
            )
            if not vals:
                _stats_refuse(app._ctx,
                    f"Group '{g.name}' has no per-cell {channel_lbl} data "
                    f"at {timepoint_label(tp_str)} in the ON population (inside the thresholding "
                    f"gate, or above threshold {threshold:.2f})."
                )
                return
        else:
            vals = collect_group_values_fn(g, target_t)
            n_wells = len([w for w in g.wells if w in app._app_state.dataset.well_paths])
            # A test needs >=2 replicate values. The replicate unit is per-FOV
            # (FOVs pooled across the group's wells) when FOV mode is on, else
            # per-well.
            if len(vals) < 2:
                if use_fov:
                    _stats_refuse(app._ctx,
                        f"Group '{g.name}' (per-FOV) has fewer than 2 FOV samples "
                        f"across its well(s) at {timepoint_label(tp_str)} (threshold {threshold:.2f})."
                    )
                elif n_wells <= 1:
                    _stats_refuse(app._ctx,
                        f"Group '{g.name}' is a single well and FOV mode is off "
                        f"— enable FOV mode (FOVs become replicates) or add "
                        f"replicate wells to run a test."
                    )
                else:
                    _stats_refuse(app._ctx,
                        f"Group '{g.name}' has fewer than 2 {channel_lbl} per-well "
                        f"samples at {timepoint_label(tp_str)} (threshold {threshold:.2f})."
                    )
                return
        group_vals.append((g.name, vals))

    try:
        import scipy.stats  # noqa: F401  (availability probe; tests run in _run_pair_tests)
    except ImportError:
        _stats_refuse(app._ctx, "scipy is required.\nInstall with: pip install scipy")
        return

    # Replicate unit is per-FOV (FOVs pooled across each group's wells) when FOV
    # mode is on, else per-well. Note it in the header.
    lines: list[str] = _build_header_lines(
        test=test, channel_lbl=channel_lbl, stat_lbl=stat_lbl,
        threshold=threshold, cut=cut, tp_str=tp_str, is_ks=is_ks, use_fov=use_fov,
    )
    lines += _format_group_summary_lines(group_vals)

    # The three tests that are not an all-pairs sweep take the report from
    # here. Each is a different question about the same samples, so each has
    # its own block and none of them runs the pairwise pass underneath.
    #
    # **No all-pairs records are stored, and none are cleared.** These produce
    # none of the pairwise comparisons the Bar plot's brackets read, so there is
    # nothing to add; and an earlier pairwise run under this key is a true
    # record of a comparison that really happened, which ``StatsState.runs``
    # keeps deliberately — its own docstring is why ``invalidate_stats_run`` is
    # a no-op. Every stored record names the test that produced it, so no
    # bracket can end up attributed to this run.
    if kind in ("dunnett", "paired", "two_way"):
        lines += _alternative_test_lines(
            app._ctx, spec=spec, groups=groups, group_vals=group_vals,
            target_t=target_t, val_col=val_col, threshold=threshold,
            statistic=statistic, use_fov=use_fov)
        app._stats_write_result("\n".join(lines))
        _fill_result_tables(app._ctx, group_vals, [], {}, False, None)
        stats_refresh_fov_indicator(app._ctx)
        app._stats_fig_frame.setVisible(False)
        return

    # Whether *anything* differs, asked once and printed above the pairwise
    # block. It never suppresses those results — which comparisons a reader may
    # look at is not this app's policy — but reporting fifteen of them without
    # first asking is the practice a BH adjustment only partly compensates for.
    from review.domain.stats_tests import omnibus as _omnibus
    lines += omnibus_lines(_omnibus(group_vals, parametric=spec["parametric"]))

    # Run every pair, then apply Benjamini-Hochberg FDR across all valid
    # p-values (shared with ``compute_pairwise`` so the live results and a
    # Saved-Plot re-run are computed by the exact same code).
    pair_results = _run_pair_tests(group_vals, test, is_ks)
    adjusted = _bh_adjust(pair_results)
    show_adjusted = len(adjusted) >= 2
    effects = None if is_ks else _pair_effect_sizes(group_vals)
    lines += _format_pairwise_lines(pair_results, adjusted, show_adjusted, effects)

    app._stats_write_result("\n".join(lines))
    _fill_result_tables(app._ctx, group_vals, pair_results, adjusted, show_adjusted, effects)

    # N7: store structured pairwise results so the Bar plot can draw significance
    # brackets from the same comparison (text output above is unchanged). Built by
    # the shared ``compute_pairwise`` so the live results are byte-identical to a
    # later Saved-Plot re-run of the same config. Each dict carries the compared
    # groups' WELLS (bar matching by membership), the tested measure (``stat`` →
    # which panel), and the run CONTEXT (``val_col`` / ``target_t``).
    app._app_state.stats.pairwise = compute_pairwise(
        app._ctx, groups=app._app_state.stats.groups, target_t=target_t,
        val_col=val_col, statistic=statistic, threshold=threshold, test=test,
        use_fov=use_fov)
    stats_refresh_fov_indicator(app._ctx)

    if is_ks:
        draw_ks_cdf_fn(group_vals, tp_str)
        app._stats_fig_frame.setVisible(True)
    else:
        app._stats_fig_frame.setVisible(False)

    # If significance brackets are enabled, nudge the Bar plot to repaint with
    # the fresh results (live in a Stats+Bar Split View; otherwise the bar scope
    # is marked dirty and repaints when next shown). Bus-only — no feature import
    # from this controller (keeps the deferred-import budget intact, G5/§5.9).
    if app._app_state.plot.show_significance:
        try:
            app._event_bus.plot_options_changed.emit(app._app_state.plot)
        except Exception:
            swallowed()


# ── Stats tab group-editor helpers (extracted from runtime_app) ──────────────

import copy as _copy

from ui import theme
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from widgets.plate_geometry import PLATE_MAX_HEIGHT, PLATE_MIN_WIDTH
from review.features.stats.group_card_view import ElidingLabel
from review.domain.plate_layout import WELL_COLORS
from review.domain.batch_models import BarGroup
from review.core.ui_helpers import ask_name_dialog as _ask_name_dialog, clear_layout as _clear_layout
from review.core.channel_state_controller import on_cutoff_for_column, refresh_stats_property_combo, set_active_metric
from review.core.threshold_note import cut_applies
from core.safe import swallowed
# A8 teardown: the stats group-editor controllers now take ``ctx`` and derive
# the loaded / visible rep-sets and their rank colours through the pure DOMAIN
# enumerators (a lower layer, so no cross-feature module import and no
# god-object reach-through — the same rule ``deserialize_stats_groups`` follows).
from review.domain.plot_members import plot_replicate_sets
from review.domain.selections_model import (
    color_for_replicate_set as _color_for_replicate_set,
)
from util.timepoint import label as timepoint_label


def _rank_color_rset(ctx, rset) -> str:
    """Rank colour for a ReplicateSet / BarGroup off ``ctx.state.selection``."""
    return _color_for_replicate_set(rset, ctx.state.selection.selections)


def _rep_sets_loaded(ctx):
    """All rep-sets with ≥1 loaded well (incl. hidden), from typed state."""
    from review.domain.plot_members import plot_replicate_sets_loaded
    return plot_replicate_sets_loaded(ctx)


def _stats_groups_from_rep_sets(ctx) -> list[BarGroup]:
    """One BarGroup per loaded selection (each wrapping its ReplicateSet)."""
    return [BarGroup(r.name, members=[r]) for r in _rep_sets_loaded(ctx)]


def _stats_groups_from_visible_rep_sets(ctx) -> list[BarGroup]:
    """One BarGroup per *visible* (non-hidden) rep-set — the traces actually
    drawn on the plots."""
    rsets = plot_replicate_sets(ctx)
    return [BarGroup(r.name, members=[r]) for r in rsets]


def stats_active_group(ctx):
    return ctx.state.stats.active_group()


def stats_apply_drag(ctx, tok: str) -> None:
    if tok in ctx.state.stats.drag_visited:
        return
    ctx.state.stats.drag_visited.add(tok)
    grp = stats_active_group(ctx)
    if grp is None or tok not in ctx.state.dataset.well_paths:
        return
    rset = next((r for r in _rep_sets_loaded(ctx) if tok in r.wells), None)
    if rset is not None:
        if ctx.state.stats.drag_adding:
            if rset not in grp.members:
                grp.members.append(rset)
        else:
            if rset in grp.members:
                grp.members.remove(rset)
    else:
        if ctx.state.stats.drag_adding:
            if tok not in grp.solo_wells:
                grp.solo_wells.append(tok)
        else:
            if tok in grp.solo_wells:
                grp.solo_wells.remove(tok)
    stats_refresh_map(ctx)


def stats_refresh_map(ctx) -> None:
    """Push group state onto the Statistics plate (a WellPlateSelector): each
    group's wells take its rank colour; the active group's wells are the plate's
    selection (sunken), which is also what a drag on the plate edits."""
    plate = ctx.widgets.get_or_none("_stats_map_plate")
    if plate is None:
        return
    avail = list(ctx.state.dataset.well_paths.keys())
    plate.setEnabledWells(avail)
    tok_color: dict = {}
    for grp in ctx.state.stats.groups:
        c = _rank_color_rset(ctx, grp)  # decision #1: colour by well-position rank
        for w in grp.wells:
            if w in ctx.state.dataset.well_paths:
                tok_color[w] = c   # last group wins — matches the other plates
    plate.clearWellColors()
    plate.setWellColors(tok_color)
    grp = stats_active_group(ctx)
    active = [w for w in grp.wells if w in ctx.state.dataset.well_paths] if grp else []
    plate.setSelectedWellIds(active)


def stats_refresh_group_list(ctx) -> None:
    # Every group mutation (add / delete / rename / clear / sync) funnels through
    # here, and this tab's empty state is gated on the group count rather than on
    # the plate selection — so this is the one place that has to tell the
    # empty-state stacks a group changed. Nothing else would: Statistics is not
    # on the selection_changed path.
    try:
        from review.core.ui_helpers import refresh_empty_state_pages
        refresh_empty_state_pages(ctx.window)
    except Exception:
        swallowed()
    # **The Dunnett control picker lists these groups, so it refreshes here.**
    # This is the funnel every group mutation goes through — add, delete,
    # rename, clear-all, and the sync from Home's groups. Filling that combo
    # only when the *test* changes left it holding the groups as they were at
    # that moment: define your groups after choosing Dunnett and the combo
    # stayed empty, so "pick a control group" named an action the user could
    # not perform; rename one and the run refused a control the combo still
    # offered. The same call keeps the two variable pickers current.
    with swallow("refresh the Statistics test inputs after a group change"):
        refresh_stats_test_inputs(ctx)
    _stats_refresh_group_count(ctx)
    _stats_refresh_results_placeholder(ctx)
    container = ctx.widgets.get("_stats_grp_inner")
    layout = container.layout()
    if layout is None:
        layout = QVBoxLayout(container)
        layout.setContentsMargins(theme.Spacing.xs, theme.Spacing.xs, theme.Spacing.xs, theme.Spacing.xs)
        layout.setSpacing(theme.Spacing.xs)
    _clear_layout(layout)
    if not ctx.state.stats.groups:
        lbl = QLabel("No groups yet. Add one to start.")
        lbl.setProperty("textRole", "help")
        layout.addWidget(lbl)
        # Floors reset, not left behind. They are derived from the cards a pass
        # builds, so a pass that builds none has no basis for either — and the
        # ones from the last populated pass would otherwise sit under a "No
        # groups." label, holding a two-row height and a card's width for
        # content that is one line long.
        _stats_clear_group_list_floor(ctx)
        stats_refresh_map(ctx)
        return
    for gi, grp in enumerate(ctx.state.stats.groups):
        is_sel = (gi == ctx.state.stats.active_grp)
        color = _rank_color_rset(ctx, grp)  # decision #1: colour by well-position rank
        card = QFrame()
        card.setObjectName("StatsGroupCard")
        if is_sel:
            card.setProperty("state", "selected")
        hl = QHBoxLayout(card)
        hl.setContentsMargins(theme.Spacing.xs, theme.Spacing.xs, theme.Spacing.xs, theme.Spacing.xs)
        dot = ColorMark(color, shape="dot")          # the group's colour, painted (``widgets.color_mark``)
        hl.addWidget(dot)
        hl.addWidget(QLabel(grp.name))
        n_mem = len(grp.members)
        n_sol = len(grp.solo_wells)
        parts = []
        if n_mem: parts.append(f"{n_mem} set{'s' if n_mem!=1 else ''}")
        if n_sol: parts.append(f"{n_sol} solo well{'s' if n_sol!=1 else ''}")
        if not parts: parts = ["empty"]
        # The part of the card that gives when the column is narrower than the
        # card (``group_card_view``); the rest of the card keeps its size.
        meta = ElidingLabel(f"  ({', '.join(parts)})")
        meta.setProperty("textRole", "help")
        hl.addWidget(meta)
        # A bounded gap, not ``addStretch(1)``. On the rail, where this list was
        # 330px wide, a stretch put the rename and delete buttons at the right
        # edge and that edge was beside the label. On a page the same column is
        # up to 860px, and the two controls acting on a row ended ~640px from
        # the row they act on. The row's own width is now its content's.
        hl.addSpacing(theme.Spacing.lg)
        idx = gi
        ren_btn = buttons.icon_button("pencil", "Rename this group")
        ren_btn.clicked.connect(lambda _=False, i=idx: stats_grp_rename(ctx, i))
        hl.addWidget(ren_btn)
        del_btn = buttons.icon_button("x", "Delete this group")
        del_btn.clicked.connect(lambda _=False, i=idx: stats_grp_delete(ctx, i))
        hl.addWidget(del_btn)

        def _click_select(ev, i=idx):
            stats_select_grp(ctx, i)
        card.mousePressEvent = _click_select
        # Left-aligned rather than filling the column, so a card is as wide as
        # what is in it and the list reads as rows of content rather than as
        # full-width bands with their controls stranded at the far edge.
        layout.addWidget(card, 0, Qt.AlignLeft)
    layout.addStretch(1)
    _stats_floor_group_list(ctx, layout)
    stats_refresh_map(ctx)


def _stats_refresh_results_placeholder(ctx) -> None:
    """Say what is actually still owed before a test can run.

    The results panel is empty until a run, and its placeholder is the sentence
    a user reads while working out what to do next. Fixed at "define two
    comparison groups above", it went on saying that with both groups listed
    twenty pixels above it — the page disagreeing with itself, and the reader
    left to work out which half to believe.
    """
    box = ctx.widgets.get_or_none("_stats_result_text")
    if box is None:
        return
    n = len(ctx.state.stats.groups or [])
    if n == 0:
        text = ("Define two comparison groups above, choose a test, then click "
                "Run test to see results here.")
    elif n == 1:
        text = ("One comparison group so far. Add a second above, choose a "
                "test, then click Run test to see results here.")
    else:
        text = "Choose a test above, then click Run test to see results here."
    box.setPlaceholderText(text)


def _stats_refresh_group_count(ctx) -> None:
    """Say how many groups there are on the section header.

    The editor folds away (``CollapsibleSection``), and a folded section that
    reports nothing is one the user has to unfold to find out whether they need
    it unfolded. It is also the count the tab's own gate is on — two groups, not
    one — so the header states the same number the results panel is waiting for.
    """
    lbl = ctx.widgets.get_or_none("_stats_group_count_lbl")
    if lbl is None:
        return
    n = len(ctx.state.stats.groups or [])
    # "None yet" rather than an empty string at zero. The docstring's own
    # argument — a folded section that reports nothing is one you have to unfold
    # to find out whether you need it unfolded — is *most* true at zero, which
    # is exactly where the first version said nothing.
    lbl.setText("None yet" if n == 0 else f"{n} group{'s' if n != 1 else ''}")


def _stats_clear_group_list_floor(ctx) -> None:
    """Drop the floors when there are no cards to derive them from.

    Both are measured from a card the pass actually built (see
    :func:`_stats_floor_group_list`), so the empty state has no basis for
    either. Leaving the last pass's numbers in place is the more visible half of
    the bug: after Clear All, a one-line "No groups." label sat in a box still
    reserving two card rows and a card's width.
    """
    sa = ctx.widgets.get_or_none("_stats_grp_canvas")
    if sa is None:
        return
    sa.setMinimumHeight(0)
    sa.setMinimumWidth(0)


def _stats_floor_group_list(ctx, layout) -> None:
    """Give the group list the room two whole cards need, in both dimensions.

    **Two rows tall**, because two groups is what the tab needs to run anything
    and what its own empty state asks for — a list showing one card under a
    sentence reading "define two comparison groups" is the software disagreeing
    with itself.

    **One card wide**, because the list is the panel the editor's responsive row
    measures when it decides whether the map still fits beside it. Left to the
    widest button in the action row underneath, that minimum was about 180px and
    the row happily stayed on one line with the cards at 160 — a name, a count
    and two buttons in a strip too narrow for them. The floor is what a card
    asks for, so the row stacks when a card would be cut instead of when a
    button would.

    Both come from a card this pass actually built rather than from a number: a
    card is a dot, a name, a muted count and two buttons at whatever the current
    font and DPI make of them, and every literal here would be wrong on a
    display it was not measured on. The width is capped at the plate's own, so
    one long group name cannot push the map out of the row.

    **At the UI scale in force.** The plate's own caps grow with phone layout's
    larger text (``plate_geometry.apply_plate_caps``), and the cards grow with
    it, so the list's height cap and width cap are the plate constants times
    ``theme.ui_scale()``, and the pass runs again whenever that scale changes
    (the list's ``_aw_rescale``), measuring the cards at their new size. With
    the desk's 210 px and 220 px, on an unfolded foldable held upright — wide
    enough to keep the map and the list side by side — two touch-sized cards
    were held in a 159 px strip, each cut short sideways.
    """
    sa = ctx.widgets.get_or_none("_stats_grp_canvas")
    if sa is None:
        return
    k = theme.ui_scale()
    sa.setMaximumHeight(round(PLATE_MAX_HEIGHT * k))
    cards = [layout.itemAt(i).widget() for i in range(layout.count())]
    cards = [w for w in cards if w is not None]
    if not cards:
        return
    hints = [w.sizeHint() for w in cards]
    margins = layout.contentsMargins()
    row_h = max(h.height() for h in hints)
    floor_h = 2 * row_h + layout.spacing() + margins.top() + margins.bottom()
    sa.setMinimumHeight(min(floor_h, sa.maximumHeight()))
    card_w = max(h.width() for h in hints) + margins.left() + margins.right()
    # Capped at the *plate's* floor, not the plate's cap. This minimum is a hard
    # one — the page has horizontal scrolling off, so anything the widths add up
    # to beyond the viewport is clipped rather than reachable, and measured at a
    # 300px pane a 330px cap here overflowed by 7px: seven pixels of a page that
    # is not allowed to scroll sideways, because width is what forces the editor
    # to stack. ``PLATE_MIN_WIDTH`` is the width the page has already committed
    # to fitting for the map, so it is the most the list may ask for too. A card
    # wider than that gives the difference back from its count, which elides
    # (``group_card_view.ElidingLabel``) — a card that reads tightly; the
    # alternative was a page with content behind its own edge.
    sa.setMinimumWidth(min(card_w, round(PLATE_MIN_WIDTH * k)))


def stats_refloor_group_list(ctx) -> None:
    """Measure the group list's floors again from the cards it holds — after a
    UI-scale change has resized them (see :func:`_stats_floor_group_list`)."""
    inner = ctx.widgets.get_or_none("_stats_grp_inner")
    lay = inner.layout() if inner is not None else None
    if lay is not None:
        _stats_floor_group_list(ctx, lay)


def stats_select_grp(ctx, idx: int) -> None:
    ctx.state.stats.select_group(idx)
    stats_refresh_group_list(ctx)


def stats_grp_add(ctx) -> None:
    ctx.state.stats.add_group()
    stats_refresh_group_list(ctx)


def stats_grp_delete(ctx, idx: int) -> None:
    if ctx.state.stats.delete_group(idx):
        stats_refresh_group_list(ctx)


def stats_grp_rename(ctx, idx: int) -> None:
    stats = ctx.state.stats
    if not (0 <= idx < len(stats.groups)):
        return
    old = stats.groups[idx].name
    name = _ask_name_dialog(ctx.window, title="Rename group", prompt="Group name:", default=old)
    if name and stats.rename_group(idx, name):
        stats_refresh_group_list(ctx)


def stats_grp_clear_all(ctx) -> None:
    ctx.state.stats.clear_groups()
    stats_refresh_group_list(ctx)


def stats_sync_from_app(ctx, *, visible_only_in_split: bool = True) -> None:
    # On *auto-populate* (first visit) in Split View, seed the comparison groups
    # from only the rep-sets currently *visible* on the plots (non-hidden) so the
    # comparison matches what the user is looking at. The explicit "Load from
    # Home → Groups" action passes visible_only_in_split=False to load every
    # defined grouping regardless of visibility. Falls back to all groups outside
    # Split View, or when nothing is visible.
    if visible_only_in_split and ctx.runtime.split.active:
        groups = _stats_groups_from_visible_rep_sets(ctx) or _stats_groups_from_rep_sets(ctx)
    else:
        groups = _stats_groups_from_rep_sets(ctx)
    ctx.state.stats.set_groups(_copy.deepcopy(groups))
    stats_refresh_group_list(ctx)


def stats_resync_from_sample_defs(ctx) -> None:
    """Re-pull the comparison groups from the shared Sample-Definition sets.

    Statistics auto-seeds its groups from the Sample-Definition replicate sets
    on first visit (tab_controller); this is the explicit "do it again" so a
    user who edited the sample definitions can refresh without rebuilding them by
    hand. Confirm first when existing groups would be discarded.
    """
    from PySide6.QtWidgets import QMessageBox

    rsets = _stats_groups_from_rep_sets(ctx)
    if not rsets:
        ctx.notify.set_status("No sample-definition groups to load — define them on Home → Sample Map → Replicates.")
        return
    existing = [g for g in ctx.state.stats.groups if g.wells]
    if existing:
        resp = QMessageBox.question(
            ctx.window,
            "Load from Home → Replicates",
            f"Replace the current {len(existing)} comparison group(s) with the "
            f"{len(rsets)} Sample-Definition group(s)?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if resp != QMessageBox.Yes:
            return
    # Explicit "load all from Home → Groups" — never filter to the
    # split-visible subset (the dialog above promised all rsets groups).
    stats_sync_from_app(ctx, visible_only_in_split=False)
    ctx.notify.set_status(f"Loaded {len(rsets)} comparison group(s) from Home → Replicates.")


def refresh_stats_test_inputs(ctx) -> None:
    """Show the pickers the chosen test needs, and fill them.

    Driven off the roster's ``needs``, so adding a test that wants a new input
    is one roster entry and one widget rather than a condition repeated at every
    site that asks — the shape that let three band controls ship connected to
    nothing on another tab.

    The **control** list is the tab's own comparison groups, and deliberately
    not the shared fold-change control picker. That picker names a
    ``ControlRef`` over replicate sets and plate wells — what a plot divides
    by — and a Dunnett control must be one of the k+1 groups actually being
    compared. Offering a control that is not in the comparison would not be a
    second way to name the same thing; it would be a control the test cannot
    use. The reuse the workplan asked for is declined for that reason, here and
    in the row.
    """
    if ctx.widgets.get_or_none("_stats_test_cb") is None:
        return
    # Which pickers are shown, what each lists and what the shared one is called ("Pair by" for a paired test, "Factor" for
    # a two-way one) are the specs' predicates, option providers and label (``controls.py``).
    refresh_controls(ctx)


def _stats_groups(ctx):
    """The tab's comparison groups, tolerating a context with no stats slice.

    Same tolerance, and the same reason, as ``plot_members._group_by_variable``:
    this runs while the panel is being *built*, and several callers construct a
    context holding only the slices they read. A missing slice honestly means
    "no groups to offer yet", and a builder that needed a ``swallow`` to survive
    it is a builder that would fail silently in production instead.

    ``tests/test_stats_h_tests_are_wired`` pins that the real ``AppState``
    always carries both slices, so the tolerance cannot hide a production
    context that has quietly stopped providing one.
    """
    return list(getattr(getattr(ctx.state, "stats", None), "groups", ()) or ())


def _variable_choices(ctx) -> list[tuple[str, str]]:
    """``(display name, variable id)`` for every sample variable on the plate.

    Tolerates a missing ``selection`` slice for the reason :func:`_stats_groups`
    records.
    """
    vset = getattr(getattr(ctx.state, "selection", None), "variables", None)
    return [(v.name, v.id) for v in (getattr(vset, "variables", ()) or ())]


def stats_on_test_change(ctx) -> None:
    """Invalidate the last run when the test configuration changes.

    Every control that decides *what gets tested* — Channel, Property,
    Statistic, Test, Timepoint — lands here. Changing one makes the stored
    result a description of a test the tab is no longer offering, so the result
    text and the structured ``pairwise`` records go together.

    They did not, before: only the text was cleared, and ``pairwise`` survived
    to keep drawing significance brackets on the Bar plot. The Bar renderer's
    context gate compares the stored run against the **bars**, not against the
    Statistics tab, so a run invalidated here still drew its asterisks for as
    long as the bar plot happened to show the column it was run on. In Split
    View that is plainly visible and plainly wrong: an empty result panel beside
    a plot carrying asterisks attributed to it. Clearing both leaves the bar
    plot saying "no test has been run yet" instead, which is true.
    """
    _stats_write_result(ctx, "")
    invalidate_stats_run(ctx)
    # The pickers follow the test: choosing Two-way ANOVA has to make its two
    # factor combos appear, or the test can only ever decline.
    with swallow("refresh the Statistics test inputs"):
        refresh_stats_test_inputs(ctx)
    # Keep the stats Property combo in sync with the channel (ratio
    # channels collapse the metric set to "Calculated Val").
    try:
        refresh_stats_property_combo(ctx)
    except Exception:
        swallowed()  # was: pass (silent except)


def invalidate_stats_run(ctx) -> None:
    """Changing the test configuration no longer discards past comparisons.

    It used to, and had to: ``StatsState`` held a single run, so a stored
    comparison that no longer matched the tab's selectors was a comparison
    nobody could account for — an empty results panel beside a plot still
    carrying its asterisks. Clearing it was the only way to keep the two halves
    honest.

    ``StatsState.runs`` is keyed by ``(val_col, target_t, stat)``, which changes
    the answer. A run stored under GFP/t=24/mean is a true comparison of GFP at
    t=24 whatever the Statistics tab's selectors have since been moved to, and
    the Bar plot only ever draws it over bars of that column and timepoint. It
    is not orphaned by the tab moving on; it is simply not the run the tab is
    about to produce.

    Clearing here would also make the feature impossible. Running a second
    comparison *requires* changing a selector, so a handler that emptied the
    store on every change would delete the first run on the way to the second,
    and no two comparisons could ever coexist.

    The results *text* still clears — that panel shows one run, and the run it
    shows is the one the current configuration produced. That is
    :func:`stats_on_test_change`'s job, and it is unaffected.

    Kept as a named no-op rather than deleted so both call sites keep saying
    what they mean at the point they say it, and so this reasoning sits where
    the next person looks for it.
    """
    return None


def _fill_result_tables(ctx, group_vals, pair_results, adjusted, show_adjusted, effects) -> None:
    """The Groups and Comparisons tables of a run (``results_table_view``), from the values its report used."""
    _tables.fill_table(ctx, _tables.GROUPS_KEY, _rows.group_rows(group_vals))
    _tables.fill_table(ctx, _tables.PAIRS_KEY, _rows.pair_rows(pair_results, adjusted, show_adjusted, effects))


def _stats_show_refusal(ctx, text: str) -> None:
    """Show why the test did not run as an attention notice above the results, or hide the notice for ``""``.

    A reason the test cannot run is something to act on, so it is a notice (``widgets/notice.py``), not a line of
    plain text in the report's box where it read as a result (design tracker P18)."""
    notice = ctx.widgets.get_or_none("_stats_refusal_notice")
    if notice is None:
        return
    if text:
        notice.setMessage("The test did not run.", text)
    notice.setVisible(bool(text))


def _stats_refuse(ctx, text: str) -> None:
    """A run that declined: the reason as a notice, and in the report too, which stays the run's whole record."""
    _stats_show_refusal(ctx, text)
    _stats_write_result(ctx, text)


def _stats_write_result(ctx, text: str) -> None:
    """Write *text* into the registered stats result panel (no-op if absent). Clearing it clears the tables too,
    so a cleared or declined run shows none of the previous run's rows."""
    txt = ctx.widgets.get_or_none("_stats_result_text")
    if txt is None:
        return
    if not text:
        _fill_result_tables(ctx, [], [], {}, False, None)
    txt.setReadOnly(False)
    txt.setPlainText(text or "")
    txt.setReadOnly(True)


def stats_update_tp_menu(ctx) -> None:
    """Re-read what the dataset offers for the Timepoint and Channel lists, keeping the user's choices where they
    survive, and show it."""
    from review.data.data_loading import get_timepoints_with_rows

    st = _stats_state(ctx)
    if st is None:
        return
    # Every acquired timepoint, included or not, from the plate's one memoized narrow timepoint scan — the one
    # Distribution's menu reads too — rather than a whole-frame read of every well on each repopulate.
    options = [f"{t:.4g}" for t in get_timepoints_with_rows(ctx)] or ["—"]
    st.tp_options = options
    # **The tested timepoint is kept while it is still on offer.** A repopulate used to reset it to the earliest one on
    # every channel switch or arrival on the tab, so the user ran a test at a timepoint they had not chosen and the
    # Bar plot's significance brackets, gated on the tested timepoint matching the bars, drew nothing. It moves to the
    # first only when the previous choice is genuinely gone — and then the change counts: the tested timepoint really
    # has moved (a different dataset, a channel with different acquisitions), the stored result describes something no
    # longer on offer, and ``stats_on_test_change`` clearing it is the right outcome. A repopulate that keeps the
    # choice changes nothing, so it is not a change of the test.
    moved = st.timepoint not in options
    if moved:
        st.timepoint = options[0]
    # The Channel list: every measurement column, so the user can pick any value to compare. A choice that is gone
    # falls back to the active channel (``selected_channel``).
    st.channel = selected_channel(ctx)
    refresh_controls(ctx)
    # The channel may now resolve to a ratio key -- refresh the Property combo's item set accordingly.
    try:
        refresh_stats_property_combo(ctx)
    except Exception:
        swallowed()  # was: pass (silent except)
    if moved:
        stats_on_test_change(ctx)


def stats_refresh_colors(ctx) -> None:
    """Refresh matplotlib figure facecolor on theme change.

    Widget colours are driven by the app-level QSS stylesheet; only the
    embedded matplotlib figure needs an explicit repaint.
    """
    from ui import theme
    app = ctx.window  # transitional: figure handles still on app._stats_*

    if hasattr(app, "_stats_fig"):
        app._stats_fig.set_facecolor(theme.Colors.canvas)
    if hasattr(app, "_stats_canvas_widget"):
        app._stats_canvas_widget.draw()


def threshold_for_val_col(ctx, val_col: str) -> float:
    """The ON cutoff for a value column (the per-channel Cell-Gating cut).

    Ratio columns have no per-channel cut → the global threshold. Everything
    else defers to ``on_cutoff_for_column``, which picks ThreshFracOn or
    ThreshCountOn from what the column measures. Keyed off the passed
    ``val_col`` (not the live widget) so it's reusable at Saved-Plot re-run
    time."""
    if is_ratio_key(val_col):
        return float(ctx.state.channel.threshold)
    return float(on_cutoff_for_column(ctx, val_col))


def stats_active_threshold(ctx) -> float:
    """The per-channel ON cutoff for the currently-selected stats value column."""
    return threshold_for_val_col(ctx, stats_active_val_col(ctx))


def serialize_stats_groups(groups) -> list:
    """Serialise a list of stats ``BarGroup`` for a saved plot.

    Each member replicate set stores BOTH its name and its wells so the group is
    self-contained: a restored plot reproduces the exact same well composition
    even if the live replicate set was later renamed or deleted (matching by name
    alone would silently drop it). Solo wells are stored directly."""
    out = []
    for g in groups or []:
        out.append({
            "name": g.name,
            "members": [
                {"name": rs.name, "wells": list(getattr(rs, "wells", []) or [])}
                for rs in getattr(g, "members", []) or []
            ],
            "solo_wells": list(getattr(g, "solo_wells", []) or []),
        })
    return out


def deserialize_stats_groups(ctx, data) -> list:
    """Rebuild stats ``BarGroup`` objects from :func:`serialize_stats_groups`
    output.

    Each member is reconstructed by name when a live replicate set still matches,
    otherwise from the wells stored alongside it (so a renamed/deleted set is
    reproduced by composition, not dropped). Only wells that still load are kept;
    a member with no loaded wells is dropped. Accepts the legacy name-only member
    format (``members: [name, ...]``) for plots saved before wells were stored."""
    from review.domain.batch_models import BarGroup, ReplicateSet
    paths = ctx.state.dataset.well_paths
    # One ReplicateSet per selection with >=1 loaded well — the same rule as
    # ``domain.selections_model.replicate_sets_loaded``, inlined off
    # ``ctx.state`` so this stays free of the app god-object.
    rep_by_name: dict = {}
    for s in ctx.state.selection.selections:
        s_wells = s.get("wells") or []
        if any(w in paths for w in s_wells):
            rs = ReplicateSet(s.get("name") or "", list(s_wells),
                               name_is_verbatim=bool(s.get("name_is_verbatim")))
            rep_by_name[rs.name] = rs
    out = []
    for item in data or []:
        if not isinstance(item, dict):
            continue
        members = []
        for m in item.get("members", []) or []:
            if isinstance(m, dict):
                name = str(m.get("name", "") or "")
                wells = [w for w in (m.get("wells") or []) if w in paths]
            else:  # legacy: bare replicate-set name, resolved against live sets
                name, wells = str(m), None
            live = rep_by_name.get(name)
            if live is not None:
                members.append(live)
            elif wells:
                members.append(ReplicateSet(name, wells))
        solos = [w for w in item.get("solo_wells", []) if w in paths]
        out.append(BarGroup(str(item.get("name", "Group")),
                            members=members, solo_wells=solos))
    return out



def stats_refresh_fov_indicator(ctx) -> None:
    """Update the Statistics tab's replicate-mode label from the FOV toggle, so
    the tab acknowledges which unit of replication the test will use."""
    lbl = ctx.widgets.get_or_none("_stats_fov_indicator")
    if lbl is None:
        return
    try:
        on = bool(ctx.state.plot.use_fov_replicates)
    except Exception:
        return
    text = ("Replicates: per-FOV — FOVs pooled across each group's wells (FOV mode ON)"
            if on else
            "Replicates: per-well (enable FOV mode to use FOVs as replicates)")
    # The tests are of the cells the Population layer keeps, like every number in the app, so the line names it.
    from review.core.population_band import population_line

    population = population_line(ctx)
    lbl.setText(f"{text}\n{population}" if population else text)


def stats_collect_group_values_shim(
    ctx, grp: BarGroup, target_t: float
) -> list[float]:
    return collect_group_values(
        ctx, grp, target_t,
        val_col=stats_active_val_col(ctx),
        threshold=stats_active_threshold(ctx),
        statistic=stats_active_statistic(ctx),
        use_fov=ctx.window._use_fov_spread_active(),
    )



def stats_active_val_col(ctx) -> str:
    """Resolve the selected channel-dropdown entry to a value-column key."""
    entry = stats_active_channel_entry(ctx)
    if not entry:
        return ctx.state.channel.active_val_col
    try:
        return ctx.window._col_for_scatter_entry(entry)
    except Exception:
        return ctx.state.channel.active_val_col



def stats_active_channel_entry(ctx) -> str:
    text = selected_channel(ctx).strip()
    return text if text and text != "—" else (ctx.state.channel.active_channel or "")



def stats_active_statistic(ctx) -> str:
    label = selected_statistic(ctx)
    return {text: key for key, text in _STAT_LABELS.items()}.get(label, "mean")



def stats_run_shim(ctx) -> None:
    app = ctx.window
    run_stats(
        ctx,
        collect_group_values_fn=app._stats_collect_group_values,
        draw_ks_cdf_fn=app._stats_draw_ks_cdf,
    )
    open_the_report_when_it_holds_the_result(ctx)


def open_the_report_when_it_holds_the_result(ctx) -> None:
    """Unfold the Full report when a run put rows in no Comparisons table but wrote text.

    The report is folded under the tables because, for a pairwise test, the tables are what a reader scans. A run
    that declined (one group, no timepoint, too few samples, scipy missing) writes only its reason, and Dunnett,
    the paired tests and the two-way ANOVA write their whole result as prose with no Comparisons rows: for those
    the text is the result, and folded away it is a run that appears to have done nothing. The report is never
    folded by a run; a reader who opened it keeps it open."""
    report = ctx.widgets.get_or_none("_stats_report_section")
    text = ctx.widgets.get_or_none("_stats_result_text")
    pairs = ctx.widgets.get_or_none(_tables.PAIRS_KEY)
    if report is None or text is None or not text.toPlainText().strip():
        return
    if pairs is None or pairs.rowCount() == 0:
        report.setExpanded(True)



def stats_draw_ks_cdf_shim(
    ctx,
    group_vals: list[tuple[str, list[float]]],
    tp_str: str,
) -> None:
    draw_ks_cdf(ctx, group_vals, tp_str, WELL_COLORS)



def on_stats_property_change(ctx, label: str) -> None:
    """The Statistics Property the user chose (its label) → the app's active metric."""
    from review.data.metric_labels import METRIC_LABEL_TO_KEY
    from review.domain.metric_registry import channel_supports_metric
    metric = METRIC_LABEL_TO_KEY.get(str(label or ""), "mean_intensity")
    if not channel_supports_metric(metric, ctx.state.channel.active_channel, ctx.state.channel):
        metric = "mean_intensity"
    # The Property decides what gets measured, so the previous run no longer
    # describes the test on offer — same rule as every other control on the
    # band, reached through the shared half rather than through
    # ``stats_on_test_change``, which would re-enter this combo's own refresh.
    _stats_write_result(ctx, "")
    invalidate_stats_run(ctx)
    set_active_metric(ctx, metric)

