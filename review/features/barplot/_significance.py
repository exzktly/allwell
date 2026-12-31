"""Which stored comparisons belong over the bars, onto which bars, and how high — drawn by ``renderer.draw_brackets``,
or said on the panel why not."""

from __future__ import annotations

import math

from domain.tp_match import tp_close
from review.core.plot_annotations import value_label_settings
from review.domain.plot_members import plot_replicate_sets
from review.domain.time_rescale import format_scaled as _rescale_tp
from review.domain.time_rescale import rescale_for as _time_rescale_for
from review.features.barplot import renderer as _draw
from review.features.barplot._annotations import user_y_ceiling as _user_y_ceiling
from review.features.barplot.collect import _bar_debug
from util.timepoint import label as timepoint_label


def _significance_label_mode(ctx) -> str:
    """Which of the three bracket labels the user asked for; the stars when the setting is empty."""
    return str(ctx.state.plot.significance_label_mode or "stars")


def _val_col_label(col: str) -> str:
    """Readable name for a value column, for the no-brackets note.

    The note names the tested column and the drawn one side by side, so it has
    to read the way the channel menus do — ``GFP Mean Intensity``, not
    ``gfp_mean_intensity``. Falls back to the raw key for anything the label
    tables don't recognise, which is still more use than nothing.
    """
    col = str(col or "")
    if not col:
        return "—"
    from review.domain.ratio_models import is_ratio_key
    if is_ratio_key(col):
        return col.split(":", 1)[-1]
    from review.data.metric_labels import split_metric_col
    parts = split_metric_col(col)
    return parts[2] if parts else col


def draw_significance_brackets(ctx, items, *, ax_mean, ax_frac=None,
                               target_ts=None) -> None:
    """Draw the stored comparisons that belong over these bars (N7).

    Only acts when the user enabled "Significance"
    (``PlotState.show_significance``). Each run is drawn on the panel matching
    the **measure that was tested**: a "Fraction above threshold" test brackets
    the On-fraction panel (using each bar's fraction height); every other
    statistic (mean / mean-all / median) brackets the Mean panel.

    **A lookup, not a gate.** ``StatsState.runs`` is keyed by
    ``(val_col, target_t, stat)``, so this asks the store for every run whose
    context fits the bars currently drawn and draws all of them. When there was
    one stored run the same three fields could only be *compared* — draw it or
    draw nothing — and running a comparison on a second channel destroyed the
    first. Now a Mean comparison and a Fraction comparison of the same bars are
    on screen together, and switching the plot to another channel shows that
    channel's own comparison instead of showing none.

    A bracket is drawn for every compared pair whose both groups map to a bar —
    by replicate-set name, else by well membership; pairs that don't line up
    with the current bars are skipped. The BH-adjusted p drives the asterisk
    where available. No-op in per-cell mode (this is only called from the
    aggregate bar path).

    **Every way of drawing nothing reports itself** through
    ``renderer.say_no_significance``. Declining is often right — the Statistics tab
    carries its own Channel, Property and Timepoint selectors, independent of
    the Plotting band's, so the two sides drift apart in ordinary use and a
    comparison drawn over the wrong bars would be worse than none. What was not
    deliberate is that it used to be silent: with the toggle reading "On", a
    plot without asterisks said nothing about why, so the feature read as
    unreliable rather than as conditional. Only the user switching the toggle
    off draws nothing and says nothing, because there the absence is what they
    asked for.
    """
    if not ctx.state.plot.show_significance:
        return
    # ``feature_slice`` rather than attribute access: Statistics is removable,
    # this renderer is not, and ``ctx.state.stats`` *raises* when the feature is
    # absent. The old spelling was ``getattr(ctx.state.stats, "pairwise", [])``,
    # which reads as defensive and is not — ``getattr``'s default only covers a
    # missing *attribute*, and its first argument is evaluated before it is ever
    # called. A profile build without Statistics raised on every bar redraw with
    # the significance toggle on.
    stats_state = ctx.state.feature_slice("stats")
    if stats_state is None:
        _draw.say_no_significance(ax_mean,
                         "the Statistics feature is not in this build.")
        return
    cur_val_col = str(ctx.state.channel.active_val_col or "")
    matching = stats_state.runs_matching(cur_val_col, target_ts)
    if not matching:
        _explain_no_matching_run(ctx, ax_mean, stats_state, cur_val_col, target_ts)
        return
    # Every run whose context fits these bars, not just one. Two runs differing
    # only in statistic are a Mean comparison and a Fraction comparison of the
    # same bars, and each belongs on its own panel — so both are drawn.
    for _records in matching:
        _draw_one_run(ctx, items, _records, ax_mean=ax_mean, ax_frac=ax_frac,
                      target_ts=target_ts)


def _explain_no_matching_run(ctx, ax_mean, stats_state, cur_val_col,
                             target_ts) -> None:
    """Say why the store held nothing drawable over these bars.

    Three different situations, and the user's next move differs in each: run a
    test, move a channel selector, or move a timepoint. Naming which one is the
    whole point of the note.
    """
    runs = getattr(stats_state, "runs", None) or {}
    if not runs:
        # "No test has been run" is the common reason and not the only one:
        # ``stats.compute_pairwise`` returns ``[]`` after a run too — under two
        # groups with wells, a group with under two replicate values, a
        # misconfigured KS test, scipy missing, or every pair erroring. In
        # several of those the Statistics tab has already printed the reason, so
        # a note denying a test happened would contradict the panel beside it.
        _draw.say_no_significance(ax_mean,
                         "no comparison is stored — run a test on the "
                         "Statistics tab, or read its results panel if you "
                         "already did.")
        return
    same_col = [k for k in runs if k is not None and k[0] == cur_val_col]
    if not same_col:
        others = sorted({_val_col_label(k[0]) for k in runs if k is not None})
        _draw.say_no_significance(ax_mean,
            f"the stored comparison{'s are' if len(others) != 1 else ' is'} on "
            f"{', '.join(others) or 'another measure'}; these bars show "
            f"{_val_col_label(cur_val_col)}.")
        return
    # Right column, wrong timepoint. Named through the Properties → Time
    # correction so the note reads in the units of the ticks beside it.
    _rs = _time_rescale_for(ctx.state.plot)
    _have = ", ".join(timepoint_label(t) for t in sorted({_rescale_tp(k[1], _rs) for k in same_col}))
    _shown = ", ".join(timepoint_label(_rescale_tp(t, _rs)) for t in (target_ts or []))
    _draw.say_no_significance(ax_mean,
        f"the stored comparison{'s' if len(same_col) != 1 else ''} for "
        f"{_val_col_label(cur_val_col)} {'are' if len(same_col) != 1 else 'is'} "
        f"at {_have}; these bars show {_shown}.")


def _match_pairs_to_bars(ctx, items, pairwise, *, xs, rec_tp, val_attr,
                         spread_attr, has_attr):
    """Resolve one run's compared pairs onto the bars actually drawn.

    Returns ``(x_by_key, top_by_key, matched)`` — where each bar sits, how
    tall it is including its spread, and the ``(p, key_a, key_b, adjusted)``
    tuples that have a bar at both ends. ``adjusted`` says whether the ``p``
    beside it is the Benjamini-Hochberg adjusted value, which the label has to
    know: printed as a number it is quoted by name, and ``p`` and ``p_BH`` are
    different claims about the same pair.

    Extracted from the drawing so that function stays under the complexity
    ratchet after the store became keyed, and because "which compared pair
    goes over which bar" is a question with no matplotlib in it.
    """
    # ``keys``/``xs`` are parallel to ``items``. In multi-timepoint mode one key
    # appears once per timepoint, so a dict built by key alone keeps only the
    # last position — and the bracket for a test run at t=0 was drawn over the
    # bars of the last timepoint on the axis. Restrict both the positions and
    # the bar heights to the timepoint the test was actually run at, when the
    # record names one.
    def _same_tp(it) -> bool:
        if rec_tp is None:
            return True
        try:
            return tp_close(float(it.tp), float(rec_tp))
        except (TypeError, ValueError):
            return True

    tested = [(it, x) for it, x in zip(items, xs) if _same_tp(it)]
    if not tested:
        tested = list(zip(items, xs))
    x_by_key = {it.key: x for it, x in tested}
    # Positions are restricted to the tested timepoint; **bar heights are
    # not**. The y-limit below is computed from ``top_by_key``, so scanning
    # only the tested timepoint shrank the axis to that timepoint's bars and
    # clipped every other timepoint's bars off the figure — measured, a panel
    # holding bars of 10, 12, 100 and 110 came back with a limit of 30.5.
    # Heights are scanned over every item so the y-limit still covers the
    # tallest bar on the axis — but only the keys that have a *position* at the
    # tested timepoint can carry a bracket, and reading a missing one raises.
    top_by_key: dict[str, float] = {}
    for it in items:
        if it.key not in x_by_key:
            continue
        val = getattr(it, val_attr, float("nan"))
        if getattr(it, has_attr, False) and not math.isnan(val):
            sp = getattr(it, spread_attr, 0.0)
            sp = sp if (sp and sp > 0) else 0.0
            top_by_key[it.key] = max(top_by_key.get(it.key, val + sp), val + sp)

    # Map each compared group to a bar. Prefer a name match (Statistics groups
    # auto-seeded from the replicate sets share their names); fall back to a
    # WELLS match so a comparison still lands on the right bar when the
    # Statistics group and the bar's replicate set are named differently.
    wells_to_key: dict[frozenset, str] = {}
    rset_names: set[str] = set()
    for rset in plot_replicate_sets(ctx):
        fw = frozenset(getattr(rset, "wells", []) or [])
        if fw:
            wells_to_key.setdefault(fw, rset.name)
            rset_names.add(rset.name)
    # Per-well bars are keyed by the well token itself, so a Statistics group
    # holding exactly that one well has no replicate set to match through. Map
    # each such bar to its own well, skipping any key that is a replicate set's
    # name — there the key stands for whatever wells that set pools, which is
    # not necessarily the single well of the same name.
    well_paths = ctx.state.dataset.well_paths
    for key in top_by_key:
        if key in rset_names or key not in well_paths:
            continue
        wells_to_key.setdefault(frozenset({key}), key)

    def _bar_key_for(name, wells) -> str | None:
        if name in top_by_key:
            return name
        fw = frozenset(wells or [])
        if fw:
            return wells_to_key.get(fw)
        return None

    matched = []  # (p_show, key_a, key_b, adjusted)
    for r in pairwise:
        ka = _bar_key_for(r.get("a"), r.get("a_wells"))
        kb = _bar_key_for(r.get("b"), r.get("b_wells"))
        if ka and kb and ka != kb and ka in top_by_key and kb in top_by_key:
            matched.append((float(r.get("p_adj", r.get("p", 1.0))), ka, kb,
                            _p_is_adjusted(r, pairwise)))

    return x_by_key, top_by_key, matched


def _p_is_adjusted(record, pairwise) -> bool:
    """Whether *record*'s drawn p is the BH-adjusted one rather than the raw p.

    ``compute_pairwise`` stamps ``p_adj_applied`` on every record it writes, so
    the answer is stored rather than guessed for every run this app produces —
    including a restored saved plot, which re-runs ``compute_pairwise`` rather
    than persisting records. The fallback covers records built by hand, which in
    practice means test fixtures, and there the count is the answer:
    ``_bh_adjust`` adjusts nothing unless there are at least two comparisons to
    adjust across, and a run's records are exactly its comparisons that produced
    a p-value. Guessing from ``p_adj != p`` would have been the wrong test —
    a single adjusted p can equal its raw value, and one comparison's *unadjusted*
    p is stored under ``p_adj`` too.
    """
    if "p_adj_applied" in record:
        return bool(record.get("p_adj_applied"))
    return "p_adj" in record and len(pairwise) > 1


def _draw_one_run(ctx, items, pairwise, *, ax_mean, ax_frac, target_ts) -> None:
    """Draw the brackets for one stored run on the panel its statistic names."""
    rec0 = pairwise[0]
    rec_tp = rec0.get("target_t")
    # Route to the panel for the tested measure. All entries in one run share the
    # same statistic, so the first entry decides the target panel + value field.
    stat = str(rec0.get("stat", "mean"))
    if stat == "fraction":
        ax, val_attr, spread_attr, has_attr = ax_frac, "frac", "frac_spread", "has_frac"
    else:
        ax, val_attr, spread_attr, has_attr = ax_mean, "mean", "spread", "has_mean"
    if ax is None:
        # The tested measure's panel isn't on this figure. Note it on the Mean
        # panel when that is the one still present, so the message has somewhere
        # to land even though its own panel does not.
        _draw.say_no_significance(ax_mean,
            "the panel this test belongs on is not on this figure.")
        return
    keys = list(ctx.runtime.barplot.xs_keys or [])
    xs = list(ctx.runtime.barplot.xs or [])
    if not keys or len(keys) != len(xs):
        _draw.say_no_significance(ax,
                         "the bar positions for this layout aren't available.")
        return

    x_by_key, top_by_key, matched = _match_pairs_to_bars(
        ctx, items, pairwise, xs=xs, rec_tp=rec_tp, val_attr=val_attr,
        spread_attr=spread_attr, has_attr=has_attr)
    if not matched:
        # Significance is on and a test has run, but no comparison lines up with
        # the current bars (e.g. per-well bars, or groups spanning several bars).
        # The one gate that already said something; it now says it on the panel
        # too, like the rest.
        _draw.say_no_significance(ax,
                         "no comparison matches the current bars — pool "
                         "replicates so each compared group is a single bar.")
        return

    # Shortest spans lowest so nested brackets stack cleanly.
    matched.sort(key=lambda m: abs(x_by_key[m[1]] - x_by_key[m[2]]))
    y0, y1 = ax.get_ylim()
    base = max(top_by_key.values())
    # The value labels, when they are on, sit at that same ``value + spread``
    # anchor — the brackets and the text would be placed on the same band, and
    # the first bracket at ``base + 8%`` of the span lands inside the label's
    # own line. Start above them instead: this is the label's offset plus its
    # cap height, converted from the points they are drawn in to the data units
    # the brackets are placed in, so the clearance holds at any panel height.
    if value_label_settings(ctx)[0]:
        base += _draw.points_to_data_y(ax, _draw.LABEL_CLEARANCE_PT)
    # Where the brackets are allowed to reach. Growing the axis to fit them
    # works only while nothing overrules the growth — and something does:
    # ``apply_export_style_to_current`` runs at the end of ``redraw_bars`` and
    # re-applies the user's own axis limits **last**. A limit set on this panel
    # therefore clipped the brackets straight back off the top, and because
    # ``clip_on`` is False they were not clipped so much as drawn outside the
    # panel entirely. Nothing had gone wrong by this function's own reckoning —
    # every gate passed, the artists exist — so nothing said anything, and the
    # asterisks simply were not there. That is the one shape of this bug the
    # notes above cannot describe, because it is not a decline.
    #
    # So the ceiling is read here instead, and the brackets are stacked to fit
    # under it. The user's limit wins: it is an explicit statement about the
    # panel, and quietly overriding it to make room would trade one silent
    # substitution for another.
    ceiling = _user_y_ceiling(ctx, ax)
    if ceiling is None:
        step = ((y1 - y0) or 1.0) * 0.08
        top = base + step * (len(matched) + 1)
    else:
        headroom = float(ceiling) - base
        if headroom <= 0:
            _draw.say_no_significance(ax,
                "the y-limit set for this panel leaves no room above the bars "
                "for the brackets — raise it or clear it in Properties → Axes.")
            return
        step = headroom / (len(matched) + 1)
        top = float(ceiling)
    # What the brackets say, and whether this panel has the room to say it.
    # Resolved once for the run rather than per bracket: the mode is a single
    # setting, and the fit is a property of the stack as a whole.
    #
    # A numeric label is a whole line of text where an asterisk is a glyph, so
    # past a certain number of comparisons the rows the stack divides the panel
    # into are shorter than the text that goes in them, and the labels print
    # through each other. Falling back to the stars keeps every bracket and
    # every verdict — what is dropped is the precision, which is exactly what
    # would have been unreadable — and the panel says so, because a figure that
    # silently shows a different label than the one that was asked for is the
    # substitution CLAUDE.md §7 forbids. Widening the step cannot help: ``top``
    # is derived from it and ``set_ylim`` below rescales the growth straight
    # back out, which is measured, not assumed.
    _mode = _significance_label_mode(ctx)
    _size = _draw.bracket_font_pt(_mode)
    if _mode in ("p", "both") and not _draw.levels_are_far_enough_apart(
            ax, step, top - y0, _size):
        _draw.say_no_significance(ax,
            f"{len(matched)} comparisons leave too little room to print the "
            "p-values, so the brackets show stars — compare fewer groups, or "
            "raise this panel's height, to read the numbers.")
        _mode, _size = "stars", _draw.bracket_font_pt("stars")
    _draw.draw_brackets(ax, matched, x_by_key, base=base, step=step, mode=_mode, size=_size)
    # Grow the y-limit so the top bracket clears the panel (keeps the floor).
    # When the user set their own ceiling this is already that number, so the
    # export-style pass re-applying it a moment later is a no-op rather than a
    # clip.
    ax.set_ylim(y0, top)
    # Opt-in diagnostic (``review_bar_debug``). Every way this function can
    # decline now says so on the figure, so a report of "the toggle is on, no
    # note appeared, and the asterisks are still missing" means the brackets
    # were drawn and something downstream removed or hid them. That is a
    # different investigation, and it needs the count this line prints — how
    # many comparisons arrived, how many resolved to bars, and where they were
    # put — rather than another round of reading.
    _bar_debug(
        f"significance drew {len(matched)}/{len(pairwise)} bracket(s) on "
        f"{'frac' if stat == 'fraction' else 'mean'} at y={base:.4g}..{top:.4g} "
        f"(ceiling={'auto' if ceiling is None else ceiling}) keys="
        + repr([m[1:3] for m in matched])
    )
