"""The Nanowells page as a batch of figures for an agent finds it: as the dataset has it, with the rules of the request added.

Batch Export's Nanowells mode draws with the page's own choices, and so does an agent's batch: its Subset, which on a page
nobody changed is the base rules, how it draws a distribution, its cuts. For the length of a request the page's state holds
the tables of the request's wells, and the nanowells handed to a run have passed the request's own rules (``_agent_data``);
the run applies the page's Subset itself.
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


#: What of the page's state Batch Export draws with.
_DRAWN_WITH = ("subset", "thresholds", "dist_style", "violin_smooth", "hist_bins")


class BatchPlate:
    """The nanowells of a batch's groups under the rules in force."""

    def __init__(self, ctx, groups: dict[str, list[str]], rules: NanowellRules, data) -> None:
        self.data, self.groups = data, groups
        self.sizes = nwc.size_rule(ctx)
        #: The page's Subset, as a run reads it, unless the request lifts it.
        self.base = ss.Subset() if rules.lift_base_rules else ctx.state.feature_slice("nanowell").subset
        self.lifted = rules.lift_base_rules
        _base, every = nd._rules(ctx, rules, data, self.sizes)
        self.rules = [rule for rule in every if rule.source != "dataset"]        # the page's Subset, which base is
        self.wells = list(dict.fromkeys(w for wells in groups.values() for w in wells))
        self.baseline = EARLIEST
        self.verdicts = None
        self.ctx = ctx
        self.rescale = rescale_for(ctx.state.plot)
        #: What of the person's page Batch Export does not draw with, in the page's words.
        self.left_out: list[str] = []
        self.drawing = nwc.distribution_style_of(ctx)._asdict()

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
        """What a run's own reading gives (``nanowell_panel._read``), of the nanowells that pass the request's rules; the run
        applies the page's Subset itself."""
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
            return data, metrics, " ".join(filter(None, [note, self._rules_note()]))
        return kept

    def forget_the_page(self) -> None:
        """The page as All-Well starts it, until whoever made this puts it back."""
        st = self.ctx.state.feature_slice("nanowell")
        fresh = ap.fresh_state(self.data, self.groups, "distribution")
        for name in _DRAWN_WITH:
            setattr(st, name, getattr(fresh, name))

    def _rules_note(self) -> str:
        """The figure's sentence of what the request changed; the page's own Subset it says as the page does."""
        base = self.base if self.lifted else ss.DEFAULT
        return nd._rules_note(SimpleNamespace(base=base, rules=self.rules, verdicts=self.verdicts, sizes=self.sizes))

    def rules_said(self) -> dict:
        """Every rule in force, in the app's words."""
        st, said = self.ctx.state.feature_slice("nanowell"), nd.rules_said(self)
        return {"is": "A nanowell is used only if it passes the Subset of the Nanowells page and the request's rules.",
                "first_timepoint": said["first_timepoint"],
                "page": {"applied": self.base.is_active(), "conditions": nd._texts(self, self.base), "match": self.base.match,
                         "name": ss.saved_name_of(st.saved_subsets, self.base) or None,
                         "is_the_base_rules": self.base == ss.DEFAULT, "lifted_by_the_request": self.lifted},
                "request": said["request"], "saved": said["saved"]}

    def said(self) -> dict:
        """After a run: the rules, and how many nanowells each left."""
        return {"time_correction": nd.time_correction(self), "rules": self.rules_said(), "counted": nd.nanowells_said(self),
                "drawn_as_the_page_is_set": self.drawing,
                # Of the page alone: Batch Export has a setting of its own for each, or none.
                "saved_page_settings_not_applied": self.left_out}


@contextmanager
def nanowell_batch(ctx, groups: dict[str, list[str]], rules: NanowellRules, tables: dict) -> Iterator[BatchPlate]:
    """The page's state with the tables of *groups*, until the block ends. *tables* keeps what was read for the request's next
    run."""
    nd.need_nanowell_run(ctx, "the other kinds of batch_export")
    st = ctx.state.feature_slice("nanowell")
    wells = list(dict.fromkeys(w for members in groups.values() for w in members))
    if "data" not in tables:
        tables["data"] = nd.read_tables(ctx, wells)
    plate = BatchPlate(ctx, groups, rules, tables["data"])
    fresh = ap.fresh_state(plate.data, groups, "distribution")
    plate.left_out = nd.settings_left_out(ctx, SimpleNamespace(
        asked=fresh, wells=wells, baseline=EARLIEST, page=SimpleNamespace(state=SimpleNamespace(plot=ctx.state.plot))),
        SimpleNamespace(), "")
    kept = {f.name: getattr(st, f.name) for f in fields(st)}
    try:
        st.data, st.loaded_for, st.loaded_wells = plate.data, (str(ctx.state.dataset.data_dir), EARLIEST), set(wells)
        st.subset = plate.base
        yield plate
    finally:
        for name, value in kept.items():
            setattr(st, name, value)


def needs_channel(metric: str) -> bool:
    """Whether *metric* is measured in a channel."""
    return metric in dc.METRICS and dc.METRICS[metric][1]
