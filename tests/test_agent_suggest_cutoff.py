"""``suggest_cutoff``: what it answers, against the CSVs and the optimizer's own arithmetic, and what it refuses. That the page's
window finds the same number is ``tests/test_agent_suggest_cutoff_app.py``."""

from __future__ import annotations

import csv
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from agent.protocol import Refused, SuggestCutoff, encode_result, read_params
from pipeline.threshold_optimize import optimize_between_populations
from review.domain.ratio_models import RatioMetric
from tests._minimal_shell import load_dataset, minimal_shell
from tests.fixtures.compare_dataset import build_compare_dataset

BRIGHT, DIM = "B02", "C04"
#: Over all timepoints together the other well is the brighter one, because the plate reverses with time.
OF_ALL = {"timepoint_h": None, "positive_well": DIM, "negative_well": BRIGHT}


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_compare_dataset(tmp_path_factory.mktemp("suggest") / "plate")


@pytest.fixture
def ctx(qtbot, plate):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, plate)
    return ctx


def ask(ctx, **asked) -> dict:
    params = {"channel": "gfp", "positive_well": BRIGHT, "negative_well": DIM, "timepoint_h": 24, **asked}
    return json.loads(encode_result(1, ctx.features.query(
        "agent.suggest_cutoff", ctx, read_params(SuggestCutoff, params))))["result"]


def refusal(ctx, **asked) -> str:
    with pytest.raises(Refused) as caught:
        ask(ctx, **asked)
    return str(caught.value)


def cells(plate, well, hours=24.0, channel="gfp") -> np.ndarray:
    with (plate / f"mini_{well}.csv").open() as fh:
        return np.array([float(r[f"{channel}_mean_intensity"]) for r in csv.DictReader(fh)
                         if hours is None or float(r["timepoint_hours"]) == hours])


@pytest.mark.parametrize("asked", [{}, {"specificity_weight": 4.0}, OF_ALL, {"value_min": 60.0}, {"value_max": 70.0}])
def test_the_cutoff_and_what_it_leaves_above_it(ctx, plate, asked):
    files = {p.name: p.read_bytes() for p in plate.iterdir() if p.is_file()}
    got = ask(ctx, **asked)
    wells = (asked.get("positive_well", BRIGHT), asked.get("negative_well", DIM))
    a, b = (cells(plate, w, asked.get("timepoint_h", 24.0)) for w in wells)
    lo, hi = asked.get("value_min", min(a.min(), b.min())), asked.get("value_max", max(a.max(), b.max()))
    want = optimize_between_populations(a, b, min_threshold=float(f"{lo:.6g}"), max_threshold=float(f"{hi:.6g}"),
                                        weight=asked.get("specificity_weight", 1.0))
    cut = got["suggested_cutoff"]
    assert cut == float(f"{want.threshold:.6g}")
    for arm, well, values in (("positive_well", wells[0], a), ("negative_well", wells[1], b)):
        assert got[arm] == {"well": well, "cells": len(values), "cells_on": int((values > cut).sum()),
                            "share_on": pytest.approx((values > cut).mean())}
    assert got["separation"]["value"] == pytest.approx(want.difference) and "95% confidence" in got["separation"]["is"]
    assert got["cutoffs_that_do_as_well"]["number"] == want.tie_count
    said = got["computed_from"]
    assert (said["timepoint_h"], said["tried_from"], said["tried_to"], said["normalized"]) == (
        asked.get("timepoint_h", 24.0), pytest.approx(lo, rel=1e-5), pytest.approx(hi, rel=1e-5), None)
    assert got["in_words"][0] == f"A cell would be ON when its gfp is > {cut:g}." and "is what was applied" not in got["in_words"][1]
    assert ("All timepoints were taken together." in got["notes"]) is ("timepoint_h" in asked)
    assert got["notes"][0] == "The dataset has no ON cutoff saved for gfp, and none was saved now."
    assert not ctx.state.cell_gating.own_cutoffs
    assert {p.name: p.read_bytes() for p in plate.iterdir() if p.is_file()} == files


@pytest.fixture
def bright(tmp_path):
    """The plate on a camera with more grey levels: a cut then has more digits than the box of Cell Gating shows."""
    folder = build_compare_dataset(tmp_path / "bright")
    for well in (BRIGHT, DIM):
        path = folder / f"mini_{well}.csv"
        table = pd.read_csv(path)
        table["gfp_mean_intensity"] = (table["gfp_mean_intensity"] * 13.7).round(4)
        table.to_csv(path, index=False)
    return folder


def test_the_number_is_the_one_the_box_would_hold(qtbot, bright):
    ctx, _window = minimal_shell(qtbot)
    load_dataset(ctx, bright)
    a, b = cells(bright, BRIGHT), cells(bright, DIM)
    cut = optimize_between_populations(a, b, min_threshold=min(a.min(), b.min()), max_threshold=max(a.max(), b.max())).threshold
    assert ask(ctx)["suggested_cutoff"] == float(f"{cut:.6g}") != cut


def test_the_fewest_cutoffs_to_try(ctx, plate):
    a, b = cells(plate, BRIGHT), cells(plate, DIM)
    few, every = (optimize_between_populations(a, b, min_threshold=min(a.min(), b.min()), max_threshold=max(a.max(), b.max()),
                                               max_candidates=n, weight=5.0).threshold for n in (10, 20001))
    assert ask(ctx, max_points=10, specificity_weight=5.0)["suggested_cutoff"] == pytest.approx(few) != pytest.approx(every)


def test_a_ratios_cutoff_is_suggested_as_a_channels_is(ctx, plate):
    ctx.state.channel.set_ratio_metrics([RatioMetric("G/D", "gfp", "mean_intensity", "dapi", "mean_intensity")])
    got = ask(ctx, channel="ratio:G/D")
    a = cells(plate, BRIGHT) / cells(plate, BRIGHT, channel="dapi")
    assert got["positive_well"]["cells_on"] == int((a > got["suggested_cutoff"]).sum())
    assert not any("only by the person" in said for said in got["notes"]), "save_cell_rules takes a ratio's too"
    ctx.state.cell_gating.thresh_frac_on["ratio:G/D"] = 0.25
    assert ask(ctx, channel="ratio:G/D")["notes"][0] == "The dataset's saved ON cutoff for ratio:G/D is 0.25, and it is unchanged."


def test_wells_with_no_value_at_all(ctx, monkeypatch):
    from review.features.home.cell_gating import optimize_compute

    monkeypatch.setattr(optimize_compute, "_well_value_extent", lambda *_a: None)
    assert refusal(ctx, positive_well="B03").startswith("No cutoff of gfp from 0 to 1 can be suggested: B03 has no valid finite")
    monkeypatch.setattr(optimize_compute, "_well_value_extent", lambda *_a: (5.0, 5.0))
    assert optimize_compute.fitted_range(ctx, "gfp", BRIGHT, DIM, None) == (5.0, 6.0)


def test_a_scan_that_is_cancelled_or_cannot_read_its_control(ctx, monkeypatch):
    from review.domain import fold_change
    from review.features.home.cell_gating import optimize_compute as opt

    report = SimpleNamespace(cancelled=True, stage=lambda _said: None)
    assert opt.scan(ctx, "gfp", BRIGHT, DIM, lo=0.0, hi=200.0, report=report) is None
    assert opt.scan(ctx, "gfp", BRIGHT, DIM, lo=0.0, hi=200.0, timepoint=("hours", 24.0)) is not None

    def gone(*_a):
        raise OSError("no such file")
    monkeypatch.setattr(fold_change, "resolve_control_wells", gone)
    with pytest.raises(opt.InputsNotReady, match="no such file"):
        opt.scan(ctx, "gfp", BRIGHT, DIM, lo=0.0, hi=200.0, fold_change={**opt.NO_FOLD_CHANGE, "ctrl_label": "C01"})


def test_the_saved_cutoff_is_told_and_stays(ctx):
    ctx.state.cell_gating.thresh_frac_on["gfp"] = 61.0
    assert ask(ctx)["notes"][0] == "The dataset's saved ON cutoff for gfp is 61, and it is unchanged."
    assert ctx.state.cell_gating.thresh_frac_on == {"gfp": 61.0}


def test_the_shares_can_be_normalized(ctx):
    plain = ask(ctx)
    got = ask(ctx, baseline_first=True, baseline_operator="subtract")
    assert got["computed_from"]["normalized"] == "fold change vs t0" and set(got["positive_well"]) == {
        "well", "cells", "normalized_share_on"}
    assert got["separation"]["is"] == "the difference of the two normalized shares, over the larger of them"
    a, b = (got[arm]["normalized_share_on"] for arm in ("positive_well", "negative_well"))
    assert got["separation"]["value"] == pytest.approx(abs(a - b) / max(abs(a), abs(b)))
    assert ask(ctx, baseline_h=0, baseline_operator="subtract")["suggested_cutoff"] == got["suggested_cutoff"]
    late = ask(ctx, baseline_h=48, baseline_operator="subtract")
    assert late["computed_from"]["normalized"] == "fold change vs 48 h"
    assert got["cutoffs_that_do_as_well"]["number"] > 1 and got["in_words"][1].endswith("the lowest of them is what was suggested.")
    turned = ask(ctx, baseline_first=True, baseline_operator="subtract", positive_well=DIM, negative_well=BRIGHT)
    assert turned["suggested_cutoff"] == got["suggested_cutoff"] and turned["notes"][0] == (
        f"At this cutoff {DIM}, the positive well, has the smaller share ON, so the two wells may be the wrong way round.")
    assert got["notes"][0].startswith("The dataset has no ON cutoff")
    beside, over = (ask(ctx, control="C01", control_operator=how) for how in ("subtract", "ratio"))
    assert beside["positive_well"] != over["positive_well"]
    both = {"control": "C01", "control_operator": "subtract", "baseline_first": True}
    assert ask(ctx, **both)["positive_well"] != ask(ctx, **both, order="t0_first")["positive_well"]
    assert beside["computed_from"]["normalized"].startswith("fold change vs C01")
    assert beside["positive_well"]["normalized_share_on"] != plain["positive_well"]["share_on"]


@pytest.mark.parametrize(("asked", "says"), [
    ({"channel": "cy5"}, "Unknown channel 'cy5'. Available: gfp, mcherry"),
    ({"positive_well": "H12"}, "Unknown well 'H12'."),
    ({"negative_well": BRIGHT}, "Choose two different wells."),
    ({"max_points": 9}, "max_points must be at least 10"),
    ({"specificity_weight": 0.0}, f"specificity_weight must be greater than 0 — it is what a cell counted ON in {DIM} costs relative "
                                  f"to a cell missed in {BRIGHT}."),
    ({"timepoint_h": 5}, "Unknown timepoint in hours 5"),
    ({"positive_well": "B03"}, "No cutoff of gfp from 32"),
    ({"positive_well": DIM, "negative_well": BRIGHT}, "No cutoff of gfp from "),
    ({"timepoint_h": None}, "No cutoff of gfp from "),
    ({"value_min": 500.0, "value_max": 600.0}, "No cutoff of gfp from 500 to 600 can be suggested: the scanned range holds no "
                                               "threshold"),
    ({"control": "Nope"}, "Unknown control 'Nope'."),
    ({"control": "B03"}, "B03 has no cell measured in gfp there, so nothing can be normalized to it."),
    ({"control_operator": "subtract"}, "control_operator changes nothing without a control."),
    ({"baseline_operator": "subtract"}, "baseline_operator changes nothing without a baseline."),
    ({"order": "t0_first", "control": "C01"}, "order changes nothing without a control and a baseline."),
    ({"order": "t0_first", "baseline_h": 0}, "order changes nothing without a control and a baseline."),
    ({"baseline_first": True, "baseline_h": 0}, "Give either baseline_h or baseline_first, not both."),
    ({"baseline_h": 24}, "The baseline and the timepoint are both 24 h"),
    ({"baseline_h": 7}, "Unknown timepoint in hours 7"),
])
def test_what_cannot_be_answered_is_refused(ctx, asked, says):
    assert refusal(ctx, **asked).startswith(says)


def test_a_reason_names_the_wells(ctx):
    said = refusal(ctx, positive_well=DIM, negative_well=BRIGHT)
    assert f"more of {DIM} above it than {BRIGHT}" in said and "well A" not in said
    assert refusal(ctx, positive_well="B03").endswith("B03 has no valid finite values for the selected channel.")
    assert "Widen value_min and value_max to span the data." in refusal(ctx, value_min=500.0, value_max=600.0)


def test_the_controls_are_asked_for_and_never_guessed():
    for missing in ("channel", "positive_well", "negative_well"):
        given = {"channel": "gfp", "positive_well": "A01", "negative_well": "A02"}
        del given[missing]
        with pytest.raises(Refused, match=missing):
            read_params(SuggestCutoff, given)


def test_every_control_of_the_window_is_an_argument():
    """The window's fields, and what each starts at, are what an agent can give."""
    from pipeline.threshold_optimize import DEFAULT_MAX_CANDIDATES, DEFAULT_SPECIFICITY_WEIGHT
    from review.features.home.cell_gating.optimizer_view import FIELD_SPECS

    argument = {"opt_channel": "channel", "opt_well_a": "positive_well", "opt_well_b": "negative_well",
                "opt_timepoint": "timepoint_h", "opt_min": "value_min", "opt_max": "value_max", "opt_control": "control",
                "opt_baseline": "baseline_h", "opt_weight": "specificity_weight", "opt_steps": "max_points",
                "opt_ctrl_op": "control_operator", "opt_t0_op": "baseline_operator", "opt_order": "order"}
    assert set(argument) == {s.id for s in FIELD_SPECS}
    fields = SuggestCutoff.__dataclass_fields__
    assert set(argument.values()) | {"baseline_first"} == set(fields)
    assert (fields["specificity_weight"].default, fields["max_points"].default) == (DEFAULT_SPECIFICITY_WEIGHT, DEFAULT_MAX_CANDIDATES)
    for spec in FIELD_SPECS:
        if isinstance(spec.options, tuple) and spec.options:
            for option in spec.options:
                given = {"channel": "gfp", "positive_well": "A01", "negative_well": "A02", argument[spec.id]: option.value}
                assert getattr(read_params(SuggestCutoff, given), argument[spec.id]) == option.value
