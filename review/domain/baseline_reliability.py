"""Which fold changes rest on a baseline too small to trust, so a figure and a file can mark them.

A fold change against a baseline divides by it, and a baseline that is a real but very small number turns any value
into a huge one: a sample 30 above its control reads 1.0 over a baseline of 30, and 300 over a baseline of 0.1. Where
the baseline is smaller than its **own SEM** it cannot be told from zero, so neither can the size of the ratio. Such a
value is still drawn and still exported, unchanged; it is marked (:data:`MARK`), and :data:`NOTE` says why.

The comparison always reads the SEM, whatever the error bars show, so switching between SD and SEM never changes which
values are marked. With one replicate there is no SEM and nothing is marked. Subtracting a baseline divides by nothing,
so it is never marked either.

Nothing here changes a number. The baseline judged is the one the value was divided by: the timepoint comes from the
collector (``baseline_ts``), and the statistic from the producers the plots reduce. Qt-free.
"""

from __future__ import annotations

from domain.tp_match import tp_close
from review.domain import fold_change as _fc
from review.domain import stats_compute as _stats
from review.domain.numeric import is_number

#: What a marked value carries beside its name.
MARK = "†"
#: What a file's cell says for a marked value.
REASON = "baseline smaller than its own SEM"
#: The sentence a figure with a marked value carries.
NOTE = f"{MARK} {REASON}: fold change unreliable"
#: No panel marked: ``(mean, fraction, events)``.
NONE_WEAK = (False, False, False)


def below_its_sem(value, sem) -> bool:
    """Whether a baseline is a number that its own SEM exceeds. Zero divides nothing, so its value is blank already.

    Equal is not smaller, up to rounding: when one replicate of *n* holds a value and the others are 0, the mean and the
    SEM are the same number worked out two ways, and the last digit must not decide the mark."""
    if not (is_number(value) and is_number(sem)) or value == 0:
        return False
    return abs(float(value)) < float(sem) * (1 - 1e-9)


def weak_baseline(member, control, *, op_ctrl: str, op_t0: str, order: str) -> bool:
    """Whether the baseline one panel was divided by is smaller than its own SEM.

    *member* and *control* are their ``(value, SEM)`` at the baseline timepoint, *control* ``None`` with no control.
    Under *Control first* the divisor is the member's baseline after its control, with both errors in it; under
    *Baseline first* the member and its control are each divided by their own baseline, and either can be too small.
    """
    if op_t0 == "subtract" or member is None:
        return False
    if control is None:
        return below_its_sem(*member)
    if order == "t0_first":
        return below_its_sem(*member) or below_its_sem(*control)
    return below_its_sem(*_fc._apply_axis(*member, *control, op_ctrl))


def unreliable_cell(weak: bool) -> str:
    """A ``*_unreliable`` cell: why the value beside it is marked on the figure, blank for one that is not."""
    return REASON if weak else ""


def weak_at(series, t: float, panel: int = 0) -> bool:
    """Whether a drawn curve's value at *t* is marked: not at the baseline itself, which is 1 by construction."""
    at = series.baseline_ts[panel]
    return bool(series.weak[panel]) and not (at is not None and tp_close(t, at))


def _pair(value, spread) -> tuple[float, float] | None:
    """A panel's ``(value, SEM)``: an undefined SEM is no evidence, and counts as 0 as in every propagation here."""
    return (float(value), float(spread) if is_number(spread) else 0.0) if is_number(value) else None


class BaselineCheck:
    """Judges the baselines of one collection pass: *denoms* says which control each member was divided by."""

    def __init__(self, ctx, denoms, fc, *, threshold: float, val_col: str, per_fov: bool, fluor_gates) -> None:
        self._ctx, self._denoms = ctx, denoms
        self._kw = dict(threshold=threshold, val_col=val_col)
        self._per_fov, self._gates = bool(per_fov), fluor_gates
        self._ops = dict(op_ctrl=_fc.parse_fc_op_ctrl(ctx), op_t0=_fc.parse_fc_op_t0(ctx),
                         order=_fc.parse_fc_order(ctx))
        self._on = bool(fc.vs_t0_on) and self._ops["op_t0"] != "subtract"
        self._controls = denoms.controls_with_sem() if self._on else None
        self._memo: dict = {}

    def panels(self, key: str, baseline_ts, *, rset=None) -> tuple[bool, ...]:
        """``(mean, fraction, events)`` for the member *key*: a replicate set when *rset* is given, else one well.

        *baseline_ts* is the timepoint each panel's baseline was taken at; a panel with ``None`` is not looked up."""
        if not self._on:
            return NONE_WEAK
        ref, _outcome = self._denoms.control_for(key)
        read = (self._controls.stats_at, self._controls.frac_at, self._controls.n_at)
        return tuple(t is not None and weak_baseline(self._member(key, rset, t, panel),
                                                     None if ref is None else read[panel](ref, t), **self._ops)
                     for panel, t in enumerate(baseline_ts))

    def at(self, key: str, baseline_ts, t: float, *, rset=None) -> tuple[bool, ...]:
        """:meth:`panels` for the value drawn at *t*: a member at its own baseline is that baseline over itself."""
        baseline_ts = tuple(baseline_ts)
        return tuple(weak and not tp_close(t, b)
                     for weak, b in zip(self.panels(key, baseline_ts, rset=rset), baseline_ts))

    def _member(self, key: str, rset, t: float, panel: int) -> tuple | None:
        """The member's ``(value, SEM)`` in one panel. The mean and the fraction come from one reading."""
        events = panel == _fc.PANEL_EVENTS
        if (key, t, events) not in self._memo:
            read = self._well_at(key, t) if rset is None else self._set_at(rset, t, events)
            self._memo[key, t, events] = read
        return self._memo[key, t, events][panel]

    def _set_at(self, rset, t: float, events: bool) -> tuple:
        ctx, cut, col = self._ctx, self._kw["threshold"], self._kw["val_col"]
        loaded = sum(1 for w in rset.wells if w in ctx.state.dataset.well_paths)
        if _stats.replicate_unit(loaded, self._per_fov) == "fov":
            m, me, f, fe, n, ne = _stats.compute_rep_per_fov_stats(ctx, rset, t, cut, True, val_col=col)[:6]
            return _pair(m, me), _pair(f, fe), _pair(n, ne)
        if events:
            return None, None, _pair(*_stats.compute_rep_n_above_stats(ctx, rset, t, True, cut, val_col=col)[:2])
        m, me, f, fe = _stats.compute_rep_stats(ctx, rset, t, cut, True, val_col=col)[:4]
        return _pair(m, me), _pair(f, fe), None

    def _well_at(self, label: str, t: float) -> tuple:
        points = _stats.aggregate_well_cached(self._ctx, label, use_sem=True, fluor_gates=self._gates,
                                              per_fov_spread=self._per_fov, **self._kw)
        pt = next((p for p in points if tp_close(p[0], t)), None)
        if pt is None:
            return None, None, None
        return (_pair(pt[1], pt[2]), _pair(pt[3], pt[6] if len(pt) > 6 else 0.0),
                _pair(*_fc._pt_n_above(pt, self._per_fov)))
