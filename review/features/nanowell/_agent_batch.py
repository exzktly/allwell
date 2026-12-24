"""The Nanowells page as a batch of figures for an agent finds it: as All-Well starts it, with the rules of the request.

Batch Export's Nanowells mode draws the page's saved choices: its subset, its window, its size of dots. For the length of a
request the page's state holds those of a new page instead, with the tables of the request's wells, and the nanowells it is
handed have passed every rule in force: the base rules always, then the dataset's own subset and the request's, each judged
on its own (``_agent_data``), so none can let a nanowell in that the base rules leave out.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import fields
from types import SimpleNamespace

import pandas as pd

from agent.protocol import NanowellRules, Refused

from review.data.dataset_dims import dataset_is_volume
from review.domain.time_rescale import rescale_for

from . import _agent_data as nd
from . import _agent_page as ap
from . import controller as nwc
from . import distribution_compute as dc
from . import subset_compute as ss
from .series_compute import EARLIEST


class BatchPlate:
    """The nanowells of a batch's groups under the rules in force."""

    def __init__(self, ctx, groups: dict[str, list[str]], rules: NanowellRules, data) -> None:
        self.data, self.groups = data, groups
        self.sizes = nwc.size_rule(ctx)
        self.base, self.rules = nd._rules(ctx, rules, data, self.sizes)
        self.wells = list(dict.fromkeys(w for wells in groups.values() for w in wells))
        self.baseline = EARLIEST
        self.verdicts = None
        self.ctx = ctx
        self.rescale = rescale_for(ctx.state.plot)
        #: What of the person's page is not on the figures, in the page's words.
        self.left_out: list[str] = []

    def channel(self, asked: str) -> str:
        """*asked* as the tables spell it. The page would take another channel than one the plate lacks."""
        found = dc.match_channel(asked, self.data.channels)
        if found is None:
            raise Refused(f"Unknown channel with nanowell measurements {asked!r}. Available: "
                          f"{', '.join(self.data.channels) or 'none'}.", list(self.data.channels))
        return found

    def need_drawable(self, view: str, metrics: list[str], channel: str) -> None:
        """Refuse a metric *view* would draw another one in place of."""
        for metric in metrics:
            drawn, _channel, why = nwc.resolve_metric(view, metric, channel, self.data.channels, dataset_is_volume(self.ctx))
            if drawn != metric:
                raise Refused(f"{metric} cannot be drawn here: {why} Leave it out of nw_metrics, or choose another nw_view.")

    def read(self, read):
        """What a run's own reading gives (``nanowell_panel._read``), of the nanowells that pass what is added to the base rules;
        the run applies those itself."""
        def kept(baseline: str, wells):
            loaded = read(baseline, wells)
            if not isinstance(loaded, tuple):       # why it could not
                return loaded
            data, metrics, note = loaded
            self.baseline = baseline
            passes = [ss.decisions(metrics, rule.subset, data) for rule in self.rules]
            verdict = ss.combined(pd.concat([*passes, ss.decisions(metrics, self.base, data)], axis=1))
            self.verdicts = metrics[ss.SITE_KEY].assign(verdict=verdict).drop_duplicates(ss.SITE_KEY)
            if passes:
                metrics = metrics[ss.combined(pd.concat(passes, axis=1)) == 1]
            return data, metrics, " ".join(filter(None, [note, nd._rules_note(self)]))
        return kept

    def rules_said(self) -> dict:
        return nd.rules_said(self)

    def said(self) -> dict:
        """After a run: the rules, and how many nanowells each left."""
        return {"time_correction": nd.time_correction(self), "rules": nd.rules_said(self), "counted": nd.nanowells_said(self),
                "saved_page_settings_not_applied": self.left_out}


@contextmanager
def nanowell_batch(ctx, groups: dict[str, list[str]], rules: NanowellRules, tables: dict) -> Iterator[BatchPlate]:
    """The page's state as a new page's with *groups*, until the block ends. *tables* keeps what was read for the request's
    next run."""
    nd.need_nanowell_run(ctx, "the other kinds of batch_export")
    st = ctx.state.feature_slice("nanowell")
    wells = list(dict.fromkeys(w for members in groups.values() for w in members))
    if "data" not in tables:
        tables["data"] = nd.read_tables(ctx, wells)
    plate = BatchPlate(ctx, groups, rules, tables["data"])
    fresh = ap.fresh_state(plate.data, groups, "distribution", saved_subsets=st.saved_subsets, subset=plate.base,
                           loaded_for=(str(ctx.state.dataset.data_dir), EARLIEST), loaded_wells=set(wells))
    plate.left_out = nd.settings_left_out(ctx, SimpleNamespace(
        asked=fresh, wells=wells, baseline=EARLIEST, page=SimpleNamespace(state=SimpleNamespace(plot=ctx.state.plot))),
        SimpleNamespace(), "")
    kept = {f.name: getattr(st, f.name) for f in fields(st)}
    try:
        for name in kept:
            setattr(st, name, getattr(fresh, name))
        yield plate
    finally:
        for name, value in kept.items():
            setattr(st, name, value)


def needs_channel(metric: str) -> bool:
    """Whether *metric* is measured in a channel."""
    return metric in dc.METRICS and dc.METRICS[metric][1]
