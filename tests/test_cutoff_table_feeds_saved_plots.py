"""The saved plot's record of the ON cutoffs comes from the one cutoff table, bank by bank.

A saved plot prints each channel's cutoffs in its summary and snapshots the slice's gating block beside its parameters.
Both used to name the three cutoffs by hand; they now walk ``review.domain.gating_state.CUTOFF_BANKS`` and
``count_cutoff_values``, so a bank's row reaches the plot's record by being in the table. Each test gives the banks values
that differ from each other and from the defaults, so a site that read the wrong bank's row (or dropped one) shows.
"""

from __future__ import annotations


from review.core.cell_gating_state import CellGatingState
from review.domain.gating_state import CUTOFF_BANKS, count_cutoff_values
from review.core.channel_state import ChannelState
from review.core.dataset_state import DatasetState
from tests._real_state import app_state, real, viewer_ctx


def test_the_summary_prints_every_banks_cutoff_under_the_banks_own_label():
    from review.features.saved_plots.collect import build_summary

    thresholds = {"thresh_frac_on": {"gfp": 12.5}, "thresh_count_on": {"gfp": 4.0}, "thresh_spots3d_on": {"gfp": 2.0}}
    text = build_summary("Bar Plots", {"active_channel": "gfp"}, thresholds).splitlines()
    assert [ln for ln in text if ln.startswith("Thresh")] == [
        "ThreshFracOn[gfp]: 12.5", "ThreshCountOn[gfp]: 4", "ThreshSpots3DOn[gfp]: 2"]
    assert [bank.label for bank in CUTOFF_BANKS] == ["ThreshFracOn", "ThreshCountOn", "ThreshSpots3DOn"]


def test_the_gating_snapshot_carries_each_count_banks_own_row():
    from review.features.saved_plots.collect import _capture_gating_block

    cg = CellGatingState()
    cg.thresh_count_on["gfp"] = 4.0
    cg.thresh_spots3d_on["gfp"] = 2.0
    ctx = viewer_ctx(state=app_state(cell_gating=cg, channel=real(ChannelState,
        fluor_channels=["gfp"]), dataset=real(DatasetState, data_dir="")))
    assert count_cutoff_values(cg) == {"thresh_count_on": {"gfp": 4.0}, "thresh_spots3d_on": {"gfp": 2.0}}
    block = _capture_gating_block(ctx)
    assert block.get("thresh_count_on") == {"gfp": 4.0}
    assert block.get("thresh_spots3d_on") == {"gfp": 2.0}
