"""The moving average over time: each nanowell's metric averaged over a trailing window of timepoints.

Off (a window of 0 or 1), every value is the one measured at its timepoint. With a window of *N*, the value a
nanowell has at a timepoint is the mean of its own values at that timepoint and at the *N − 1* timepoints of its
well before it, in the well's timepoint order (``tp_order``). The window counts timepoints, not hours: with
unevenly spaced acquisitions it spans a different length of time at each step, and the figure says it is in
timepoints.

**A window is used only when it is complete.** A value is defined only when the nanowell has a value at every
timepoint of its window and every one of them is joinable over time (``identity_ok``; a moving average is a
comparison over time, which a value that may belong to another nanowell takes no part in). It is never averaged
over fewer timepoints than were asked for, since such a value would draw exactly like a full one. Every value
it leaves undefined keeps a reason, so the figures count it among their exclusions:

* a value already undefined at its own timepoint keeps the reason it had;
* :data:`EARLY_REASON` — the window would start before the well's first timepoint (the first *N − 1*);
* :data:`IDENTITY_REASON` — a timepoint in the window is not joinable to the nanowell's others;
* :data:`GAP_REASON` — a timepoint in the window has no value.

Only the metrics with a value per timepoint have one (``distribution_compute.PER_NANOWELL`` have none).

**Trailing or centred.** The window above is *trailing*: a timepoint's value uses only it and earlier ones, so no
later value — one that may already show a treatment — reaches it, but every change is drawn about *(N − 1) / 2*
timepoints late. A *centred* window (``centred=True``) puts the timepoint in the middle: the mean of it, the
*h = (N − 1) / 2* before it and the *h* after it, so the smoothed line does not lag. Only an odd window has a middle,
so a centred window is 3, 5, 7 or 9 (:func:`clamp_window`). It is the trailing window that ends *h* timepoints later,
so it follows the same rules — complete or nothing, every timepoint joinable, a fold change's window starting after
its baseline — and a timepoint too near the end of its well for a full window is left out with
:data:`LATE_REASON`, as one too near the start is with :data:`EARLY_REASON`. The baseline's own window
(:func:`rebase`) is centred with it: under a centred moving average the baseline is the mean of the baseline timepoint,
the *h* before it and the *h* after it.

**A fold change's window starts after its baseline.** A fold change is a value over the nanowell's baseline, so a
window over fold changes may hold only timepoints after the baseline timepoint: one that reaches the baseline would
average in its fold change of exactly 1 — a number with no noise, which damps the first windows after it towards
1 — and one that reaches before it would average in values from before the reference point. Such a value is left
out with :data:`BASELINE_REASON`. The baseline is each nanowell's own (``series_compute``: the earliest timepoint,
the first measurable one per measurement, or a named timepoint), so with a later baseline the windows start later.

**The baseline is one measured value unless it has a window of its own.** By default only the endpoint side of a
fold change is averaged. :func:`rebase` gives the baseline a separate window over the measured value (the count,
the confluence, the brightness or the fluorescence — not a fold change), of the same kind as the moving average:
under a trailing average, the baseline timepoint and the timepoints before it; under a centred one, the baseline
timepoint, the *h* before it and the *h* after it (an odd window, as the endpoint's). A centred baseline window
averages in timepoints after the baseline, which may already carry a treatment applied at it; that is what centring
means, and the trailing kind is there for a baseline that must not see them. It follows the endpoint's rule:
complete or nothing, every timepoint joinable, its shortfalls counted with :data:`BASE_EARLY_REASON`,
:data:`BASE_LATE_REASON` (centred, too near the end), :data:`BASE_GAP_REASON` or :data:`BASE_IDENTITY_REASON`. The
endpoint's windows still start after the baseline timepoint itself, so under a centred baseline window the first
endpoint values after the baseline can share timepoints with it. The Earliest baseline has nothing before it, and
the First measurable baseline is by definition the first timepoint with a value, so every timepoint before it has
none: under either a complete window can never exist, trailing or centred, and :func:`baseline_window_for` turns
the baseline's window off there rather than leaving every fold change undefined. Only a named timepoint can have one.
It is also off whenever the endpoint's moving average is off.

A count's ratio over a constant baseline averages the same whichever is divided first. ``log2_count_fc`` is
averaged as logs — the mean of log₂((n + 1) / (n₀ + 1)), a geometric mean of the ratios, not the log of their
mean — and :func:`describe` says so.

Qt-free.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from review.features.nanowell.collect import MEASURABLE as _MEASURABLE
from review.features.nanowell.series_compute import EARLIEST, FIRST_MEASURABLE, VOLUME, VOLUME_FC, zero_baseline_reason
from review.features.nanowell.size_class_compute import FC_OF

#: The largest window the page offers. The longest series seen so far are about a dozen timepoints.
MAX_WINDOW = 9

EARLY_REASON = "moving average: before the first full window"
LATE_REASON = "moving average: after the last full window"
GAP_REASON = "moving average: a timepoint in the window has no value"
IDENTITY_REASON = "moving average: a timepoint in the window is not joinable"
BASELINE_REASON = "moving average: the window does not start after the baseline"
BASE_EARLY_REASON = "baseline average: the window would start before the well's first timepoint"
BASE_GAP_REASON = "baseline average: a timepoint in the window has no value"
BASE_IDENTITY_REASON = "baseline average: a timepoint in the window is not joinable"
BASE_LATE_REASON = "baseline average: the window would end after the well's last timepoint"
#: What the endpoint's own reasons become when they describe the baseline's window.
_BASE_REASONS = {EARLY_REASON: BASE_EARLY_REASON, GAP_REASON: BASE_GAP_REASON, IDENTITY_REASON: BASE_IDENTITY_REASON,
                 LATE_REASON: BASE_LATE_REASON}

_SITE = ["well", "nw_q", "nw_r"]


def clamp_window(window, centred: bool = False) -> int:
    """*window* as the page stores it: 0 (off) or a whole number from 2 to :data:`MAX_WINDOW` — and, *centred*,
    an odd one from 3, since only an odd window has a middle timepoint: an even one is taken one down (4 is 3, 2
    is off)."""
    if isinstance(window, bool) or not isinstance(window, int) or window < 2:
        return 0
    window = min(window, MAX_WINDOW)
    if centred and window % 2 == 0:
        window -= 1
    return window if window >= 2 else 0


def max_window() -> int:
    """:data:`MAX_WINDOW`, for a caller outside this feature (Batch Export) that reaches it through a lazy proxy,
    which can only call."""
    return MAX_WINDOW


def is_on(window) -> bool:
    return clamp_window(window) >= 2


def baseline_window_for(window, baseline_window, baseline, centred: bool = False) -> int:
    """The baseline's window a figure uses: *baseline_window* clamped, and 0 when the endpoint's moving average
    (*window*) is off — the baseline's window is a refinement of it, not a control of its own — or when *baseline*
    is the Earliest, which has no timepoint before it to average, or First measurable, whose earlier timepoints are
    by definition the ones without a value, so its window could never be complete and would blank every fold
    change."""
    if not is_on(window) or baseline in (EARLIEST, FIRST_MEASURABLE):
        return 0
    return clamp_window(baseline_window, centred)          # centred, as the moving average: an odd window


def base_value(column: str) -> str | None:
    """The measured value *column* is a fold change of (``n`` for ``count_fc``, ``brightness_GFP`` for
    ``brightness_fc_GFP``), or ``None`` for a column that is not a fold change. Agrees with
    ``series_compute.metric_kinds`` for every ``fc`` kind (a test holds the two together)."""
    if column in ("count_fc", "log2_count_fc"):
        return "n"
    if column == "confluence_fc":
        return "c"
    if column in FC_OF:                                 # a size class's count, or the ratio of the two
        return FC_OF[column]
    if column == VOLUME_FC:                             # a whole-volume run's mean cell volume
        return VOLUME
    for kind in ("brightness", "signal"):
        prefix = f"{kind}_fc_"
        if column.startswith(prefix) and len(column) > len(prefix):
            return f"{kind}_{column[len(prefix):]}"
    return None


def describe(window: int, column: str = "", baseline_window: int = 0, centred: bool = False) -> str:
    """The figure's sentence for a window that is on, or ``""`` for one that is off. For a fold change *column* it
    also says the window starts after the baseline, how the baseline was taken (*baseline_window*, as
    :func:`baseline_window_for` gives it), and for ``log2_count_fc`` that logs are averaged. *centred* says the
    window is centred on its timepoint rather than ending at it."""
    window = clamp_window(window, centred)
    if not window:
        return ""
    if centred:
        half = (window - 1) // 2
        text = (f"Moving average over {window} timepoints, centred: each value is the mean of the nanowell's values "
                f"at that timepoint, the {half} before it and the {half} after it, only where all {window} have one.")
    else:
        text = (f"Moving average over {window} timepoints: each value is the mean of the nanowell's values at that "
                f"timepoint and the {window - 1} before it, only where all {window} have one.")
    if base_value(column) is None:
        return text
    text += " Each window starts after the baseline, so the baseline's own fold change of 1 is never averaged in."
    baseline_window = clamp_window(baseline_window, centred)
    if baseline_window and centred:
        h = (baseline_window - 1) // 2
        text += (f" The baseline is the mean of the nanowell's measured values at the baseline timepoint, the {h} "
                 f"before it and the {h} after it, only where all {baseline_window} have one.")
    elif baseline_window:
        text += (f" The baseline is the mean of the nanowell's measured values at the baseline timepoint and the "
                 f"{baseline_window - 1} before it, only where all {baseline_window} have one.")
    else:
        text += " The baseline is its one measured value, not averaged."
    if column == "log2_count_fc":
        text += " log₂ fold changes are averaged as logs (a geometric mean of the ratios)."
    return text


def figure_tag(window: int, column: str = "", baseline: str = "", baseline_window: int = 0,
               centred: bool = False) -> str:
    """The short phrase a figure drawn from moving averages carries on its top-left line beside the subset's name
    (``renderer.stamp_subset``), so a figure read away from the page — saved, exported, on a slide, or with its
    footer folded into the page's Details — never passes averaged values off as measured ones:
    ``Moving average over 3 timepoints (trailing)``, ``… (centred)``, and for a fold change whose baseline has a window
    of its own (*baseline_window*, as :func:`baseline_window_for` allows it under *baseline*)
    ``…; baseline over 2``. ``""`` with the moving average off. :func:`describe` is the footer's full sentence."""
    window = clamp_window(window, centred)
    if not window:
        return ""
    text = f"Moving average over {window} timepoints ({'centred' if centred else 'trailing'})"
    base = baseline_window_for(window, baseline_window, baseline, centred) if base_value(column) else 0
    return text + (f"; baseline over {base}" if base else "")


def _at_base_row(frame: pd.DataFrame, value: str, series: pd.Series) -> pd.Series:
    """*series* at each nanowell's baseline row for the measurement *value* (``series_compute``'s
    ``_base_tp_<value>``), broadcast to every row of the nanowell; NaN where it has no baseline row."""
    base_tp = frame[f"_base_tp_{value}"]
    mask = base_tp.notna() & frame["timepoint"].astype(str).eq(base_tp.astype(str))
    keys = [frame[k] for k in _SITE]
    return series.where(mask).groupby(keys, sort=False).transform("first")


def baseline_order(frame: pd.DataFrame, column: str) -> pd.Series | None:
    """The ``tp_order`` of each row's baseline timepoint for the fold change *column*, NaN for a nanowell with
    none; ``None`` when *column* is not a fold change (its windows have no baseline to start after)."""
    value = base_value(column)
    if value is None:
        return None
    return _at_base_row(frame, value, frame["tp_order"].astype(float))


def moving_mean(frame: pd.DataFrame, values: pd.Series, window: int, *,
                after: pd.Series | None = None, centred: bool = False) -> tuple[pd.Series, pd.Series]:
    """``(averaged, why)`` for the rows of *frame*, aligned to its index.

    *values* is the metric as numbers on *frame*'s index, NaN where undefined. ``averaged`` is the trailing mean
    over *window* timepoints of each nanowell, NaN where the window is not complete; ``why`` is, for each row that
    has a value in *values* and none in ``averaged``, which of the module's reasons left it out, and ``""``
    elsewhere. A window of 0 or 1 returns *values* unchanged.

    *after* (a fold change's :func:`baseline_order`) is a ``tp_order`` per row that the window must start strictly
    after; a row whose window would start at or before it has no value, with :data:`BASELINE_REASON` — which wins
    over every other reason, the early one included, since no window there could ever be used. NaN sets no bound
    (a nanowell with no baseline has no fold change to average anyway).

    *centred* takes each row's window centred on it (:func:`_centred`) rather than ending at it.
    """
    window = clamp_window(window, centred)
    blank = pd.Series("", index=frame.index, dtype=object)
    if not window or not len(frame):
        return values.astype(float), blank
    if centred:
        return _centred(frame, values, window, after)
    ok = (frame["identity_ok"].fillna(True).astype(bool) if "identity_ok" in frame
          else pd.Series(True, index=frame.index))
    bound = (np.full(len(frame), np.nan) if after is None
             else pd.to_numeric(after, errors="coerce").reindex(frame.index).to_numpy(dtype=float))
    work = pd.DataFrame({"well": frame["well"].to_numpy(), "nw_q": frame["nw_q"].to_numpy(),
                         "nw_r": frame["nw_r"].to_numpy(), "tp": frame["tp_order"].to_numpy(dtype=float),
                         "v": values.to_numpy(dtype=float), "ok": ok.to_numpy(dtype=bool), "after": bound},
                        index=frame.index)
    work = work.sort_values(_SITE + ["tp"], kind="stable")
    groups = work.groupby(_SITE, sort=False)
    has = work["v"].notna()
    joinable = has & work["ok"]
    # Rolling over rows, then checking the rows span exactly *window* consecutive timepoints, so a timepoint
    # with no row at all counts as a gap rather than letting the window reach past it.
    span = work["tp"] - groups["tp"].shift(window - 1)
    full = span.eq(window - 1)
    keys = [work[k] for k in _SITE]

    def trailing_sum(series: pd.Series) -> pd.Series:
        rolled = series.astype(float).groupby(keys, sort=False).rolling(window).sum()
        return rolled.reset_index(level=list(range(len(_SITE))), drop=True).reindex(work.index)

    n_has = trailing_sum(has)
    n_ok = trailing_sum(joinable)
    total = trailing_sum(work["v"].where(joinable, 0.0))
    # The first timepoint of the window, when it is complete: it must come after the baseline, if one is given.
    reaches_baseline = (work["tp"] - (window - 1)).le(work["after"])     # False where ``after`` is NaN
    complete = full & n_ok.eq(window) & ~reaches_baseline
    averaged = (total / window).where(complete)
    why = pd.Series("", index=work.index, dtype=object)
    lost = has & ~complete
    early = lost & (work["tp"] < window - 1)
    identity = lost & ~early & full & n_has.eq(window)
    why[lost] = GAP_REASON
    why[identity] = IDENTITY_REASON
    why[early] = EARLY_REASON
    why[lost & reaches_baseline] = BASELINE_REASON
    return averaged.reindex(frame.index), why.reindex(frame.index)


def _centred(frame: pd.DataFrame, values: pd.Series, window: int,
             after: pd.Series | None) -> tuple[pd.Series, pd.Series]:
    """:func:`moving_mean` with each row's window centred on it: the trailing window that ends *h = (window − 1) / 2*
    timepoints after the row, taken from that later row of the same nanowell.

    One set of rules for both kinds: whatever makes the trailing window ending at *t + h* incomplete — an early
    start, a gap, a timepoint not joinable, a start at or before the baseline — makes the centred window at *t*
    incomplete for the same reason. What the shift adds is the end of the series: a row with no timepoint *t + h*
    in its well has no window, with :data:`LATE_REASON`; one whose well has *t + h* but whose nanowell has no row
    there, a gap."""
    half = (window - 1) // 2
    means, why = moving_mean(frame, values, window, after=after)
    site = {k: frame[k].to_numpy() for k in _SITE}
    tp = frame["tp_order"].to_numpy(dtype=float)
    ends = pd.DataFrame({**site, "tp": tp, "mean": means.to_numpy(dtype=float), "why": why.to_numpy(dtype=object)})
    rows = pd.DataFrame({**site, "tp": tp + half, "_row": np.arange(len(frame))})
    joined = rows.merge(ends, on=_SITE + ["tp"], how="left").sort_values("_row")
    has = values.reindex(frame.index).notna().to_numpy()
    last = pd.Series(tp).groupby(frame["well"].to_numpy()).transform("max").to_numpy()
    mean = joined["mean"].to_numpy(dtype=float)
    end_why = joined["why"].fillna("").to_numpy(dtype=object)
    out_why = np.where(~has | ~np.isnan(mean), "",
                       np.where(tp + half > last, LATE_REASON,
                                np.where(end_why != "", end_why, GAP_REASON))).astype(object)
    return (pd.Series(mean, index=frame.index), pd.Series(out_why, index=frame.index, dtype=object))


def rebase(frame: pd.DataFrame, column: str, reasons: pd.Series, baseline_window: int, centred: bool = False,
           ) -> tuple[pd.DataFrame, pd.Series]:
    """*frame* with the fold change *column* measured from a baseline averaged over *baseline_window* timepoints,
    and *reasons* (``series_compute.exclusion_reason`` for the unchanged column) brought up to date. Unchanged when
    the window is off or *column* is not a fold change.

    Each nanowell's baseline becomes the trailing mean of its measured value over the baseline timepoint and the
    ``baseline_window - 1`` before it (:func:`moving_mean`: complete and joinable, or undefined). The fold change at
    each timepoint is then worked out against that mean by the same formula and the same rules as
    ``series_compute.site_metrics`` — a row whose own value is missing or not joinable has none, a ratio needs a
    baseline above zero — and each value left undefined says why: the row's own reason, the baseline row's own
    (a baseline unmeasurable, missing, not joinable or not in the well), the window's (:data:`BASE_EARLY_REASON`,
    :data:`BASE_GAP_REASON`, :data:`BASE_IDENTITY_REASON`), or a mean at zero ("seeded later" / "empty at
    baseline" for a count, as for a single baseline)."""
    value = base_value(column)
    baseline_window = clamp_window(baseline_window, centred)
    if value is None or not baseline_window or not len(frame):
        return frame, reasons
    measured = pd.to_numeric(frame[value], errors="coerce").astype(float)
    ok = (frame["identity_ok"].fillna(True).astype(bool) if "identity_ok" in frame
          else pd.Series(True, index=frame.index))
    windowed, why = moving_mean(frame, measured, baseline_window, centred=centred)
    mean = _at_base_row(frame, value, windowed)
    base_why = _at_base_row(frame, value, why.where(why != ""))
    base_measured = _at_base_row(frame, value, measured)
    base_identity = frame[f"_base_identity_{value}"].eq(True)
    # The baseline row itself must be a usable baseline; when it is not, the single baseline's reason still holds.
    base_row_ok = base_measured.notna() & base_identity
    if column == "log2_count_fc":
        new = np.log2((measured + 1) / (mean + 1)).where(measured.notna() & mean.notna() & ok)
    else:
        usable = measured.notna() & mean.notna() & mean.gt(0)
        new = (measured / mean.where(usable)).where(usable & ok)
    out = reasons.copy()
    lost = new.isna()
    row_bad = measured.isna() | ~ok | (~frame["state"].isin(_MEASURABLE) if "state" in frame else False)
    out[~lost] = ""
    window_bad = lost & ~row_bad & base_row_ok & mean.isna()
    out[window_bad] = base_why[window_bad].map(lambda r: _BASE_REASONS.get(r, BASE_GAP_REASON))
    at_zero = lost & ~row_bad & base_row_ok & mean.notna()
    if value == "n":
        out[at_zero & measured.gt(0)] = "seeded later"
        out[at_zero & ~measured.gt(0)] = "empty at baseline"
    else:
        out[at_zero] = zero_baseline_reason(value)
    frame = frame.copy()
    frame[column] = new
    return frame, out


def averaged(frame: pd.DataFrame, column: str, values: pd.Series, window: int,
             centred: bool = False) -> tuple[pd.Series, pd.Series]:
    """:func:`moving_mean` of *values* (the metric *column* as numbers), with a fold change's windows starting
    after its baseline (:func:`baseline_order`); *centred* as :func:`moving_mean` takes it."""
    return moving_mean(frame, values, window, after=baseline_order(frame, column) if is_on(window) else None,
                       centred=centred)


def apply(frame: pd.DataFrame, column: str, reasons: pd.Series, window: int, centred: bool = False,
          ) -> tuple[pd.DataFrame, pd.Series]:
    """*frame* with *column* replaced by its moving average (:func:`averaged`), and *reasons* with a reason for
    each value it left out (an exclusion reason already there is kept). Unchanged when *window* is off."""
    if not clamp_window(window, centred):
        return frame, reasons
    values = pd.to_numeric(frame[column], errors="coerce")
    means, why = averaged(frame, column, values, window, centred)
    frame = frame.copy()
    frame[column] = means
    reasons = reasons.copy()
    reasons[why != ""] = why[why != ""]
    return frame, reasons


#: Why a moving average left nothing, by the reason most of the values went under (:func:`nothing_left_text`).
_WHY_NOTHING = {
    EARLY_REASON: "each value needs its own timepoint and the {before} before it, and {where_early}",
    LATE_REASON: "each value needs the {half} before it and the {half} after it, and {where_late}",
    BASELINE_REASON: "a fold change's window must start after the baseline, so it needs {window} timepoints after "
                     "the baseline, and {where_baseline}",
    GAP_REASON: "every window holds a timepoint with no value",
    IDENTITY_REASON: "every window holds a timepoint whose nanowells are not joinable to the others",
}
#: The same for a centred window, which reaches *h* timepoints each way: a value too near the start of its well
#: misses timepoints *before* it, not the *N − 1* a trailing window needs, and a fold change's value is drawn from
#: the *(h + 1)*-th timepoint after the baseline, not the *N*-th.
_WHY_NOTHING_CENTRED = {
    **_WHY_NOTHING,
    EARLY_REASON: "each value needs the {half} before it and the {half} after it, and {where_early}",
    BASELINE_REASON: "a fold change's window must start after the baseline, and a centred window reaches back "
                     "{half}, so {where_baseline_centred}",
}


def _timepoints(n: int) -> str:
    return f"{n} timepoint{'' if n == 1 else 's'}"


def _values_at(frame: pd.DataFrame, values: pd.Series, timepoint: str) -> int:
    if timepoint:
        values = values[frame["timepoint"].astype(str).eq(str(timepoint))]
    return int(values.notna().sum())


def baseline_nothing_left_text(frame: pd.DataFrame, column: str, baseline_window: int, *, timepoint: str = "",
                                centred: bool = False) -> str:
    """The sentence a figure shows instead of an empty plot when the **baseline's** window (:func:`rebase`, of the kind
    *centred* says) leaves no fold change of the values *frame* holds, or ``""`` when it leaves some (or is off, or
    *column* is no fold change, or there was nothing to rebase). *frame* is taken before the baseline's window;
    *timepoint*, when given, is the one timepoint the figure draws.

    :func:`nothing_left_text` cannot say this: it is measured on the frame the baseline's window has already emptied,
    where there is nothing to average, so it stays silent and the figure is drawn with every value excluded and no
    reason. Said with the reason most fold changes went under, the baseline timepoint(s), and the longest baseline
    window of the same kind that would leave a value."""
    baseline_window = clamp_window(baseline_window, centred)
    value = base_value(column)
    if not baseline_window or value is None or column not in frame or not len(frame):
        return ""
    if not _values_at(frame, pd.to_numeric(frame[column], errors="coerce"), timepoint):
        return ""
    blank = pd.Series("", index=frame.index, dtype=object)
    rebased, why = rebase(frame, column, blank, baseline_window, centred)
    if _values_at(rebased, pd.to_numeric(rebased[column], errors="coerce"), timepoint):
        return ""
    drawn = why if not timepoint else why[frame["timepoint"].astype(str).eq(str(timepoint))]
    counts = drawn[drawn != ""].value_counts()
    reason = str(counts.index[0]) if len(counts) else BASE_GAP_REASON
    bases = sorted({str(t) for t in frame.get(f"_base_tp_{value}", pd.Series(dtype=object)).dropna()})
    named = ", ".join(bases) if bases else "the baseline timepoint"
    where = f" at {timepoint}" if timepoint else ""
    half = (baseline_window - 1) // 2
    kind = f"{baseline_window} timepoints, centred" if centred else f"{baseline_window} timepoints"
    if reason in (BASE_EARLY_REASON, BASE_LATE_REASON) and centred:
        side = "before" if reason == BASE_EARLY_REASON else "after"
        because = (f"the baseline's window is centred on the baseline ({named}) and reaches {_timepoints(half)} each "
                   f"way, but no nanowell's well has {_timepoints(half)} {side} its baseline")
    elif reason == BASE_EARLY_REASON:
        because = (f"the baseline's window ends at the baseline ({named}) and reaches back "
                   f"{_timepoints(baseline_window - 1)}, but no nanowell's well has that many before its baseline")
    elif reason == BASE_GAP_REASON:
        because = "every baseline window holds a timepoint with no value"
    elif reason == BASE_IDENTITY_REASON:
        because = "every baseline window holds a timepoint whose nanowells are not joinable to the others"
    else:
        because = f"every fold change went under “{reason}”"
    step = 2 if centred else 1
    for shorter in range(baseline_window - step, 1, -step):
        kept = rebase(frame, column, blank, shorter, centred)[0]
        if _values_at(kept, pd.to_numeric(kept[column], errors="coerce"), timepoint):
            fix = f" Set Baseline average to {shorter} or less, or choose another Baseline."
            break
    else:
        fix = " Set Baseline average to 1 (off), or choose another Baseline."
    return f"Baseline average over {kind}: no fold change is left to draw{where} — {because}.{fix}"


def nothing_left_text(frame: pd.DataFrame, column: str, window: int, *, timepoint: str = "",
                      baseline_window: int = 0, centred: bool = False) -> str:
    """The sentence a figure shows instead of an empty plot when the moving average over *window* leaves none of
    the values *frame* holds, or ``""`` when it leaves some (or is off, or there was nothing to average).

    *frame* is what the average is taken over (the baseline's own window and the fixed cohort already applied);
    *timepoint*, when given, is the one timepoint the figure draws (*Along x: Wells*, Statistics). The average
    never shortens a window (the module docstring says why), so a window longer than the drawn series allows
    leaves an empty figure — a short time course, a fold change whose baseline leaves few timepoints after it, an
    early timepoint along wells. Said in place of the plot, with the reason most values went under and the
    longest window that would leave something, so it is not read as a dataset with no values; then
    :func:`describe`'s sentence without its lead-in (*baseline_window* as it takes it), which the plot's footer would have carried."""
    window = clamp_window(window, centred)
    if not window or column not in frame or not len(frame):
        return ""
    values = pd.to_numeric(frame[column], errors="coerce")
    if not _values_at(frame, values, timepoint):
        return ""
    means, why = averaged(frame, column, values, window, centred)
    if _values_at(frame, means, timepoint):
        return ""
    drawn = why if not timepoint else why[frame["timepoint"].astype(str).eq(str(timepoint))]
    counts = drawn[drawn != ""].value_counts()
    reason = str(counts.index[0]) if len(counts) else GAP_REASON
    half = (window - 1) // 2
    why_nothing = _WHY_NOTHING_CENTRED if centred else _WHY_NOTHING
    because = why_nothing.get(reason, why_nothing[GAP_REASON]).format(
        before=window - 1, window=window, half=_timepoints(half),
        where_early=(f"{timepoint} has fewer than {window - 1 if not centred else half} before it in its well"
                     if timepoint else f"no well has {window} timepoints"),
        where_late=(f"{timepoint} has fewer than {half} after it in its well" if timepoint
                    else f"no well has {window} timepoints"),
        where_baseline=f"{timepoint} has fewer" if timepoint else "no nanowell has that many",
        where_baseline_centred=(f"it draws only timepoints at least {half + 1} after the baseline, and {timepoint} "
                                "is not" if timepoint else
                                f"it needs {window} timepoints after the baseline, and no nanowell has that many"))
    where = f" at {timepoint}" if timepoint else ""
    kind = ", centred" if centred else ""
    text = f"Moving average over {window} timepoints{kind}: no value is left to draw{where} — {because}."
    for shorter in range(window - (2 if centred else 1), 1, -(2 if centred else 1)):
        kept = _values_at(frame, averaged(frame, column, values, shorter, centred)[0], timepoint)
        if kept:
            text += f" A window of {shorter} leaves {kept:,} value{'' if kept == 1 else 's'}."
            break
    else:
        text += " No shorter window leaves one either; set the window to 1 to turn the average off."
    how = describe(window, column, baseline_window, centred).split(": ", 1)[1]    # the window is named above
    return text + "\n\n" + how[:1].upper() + how[1:]
