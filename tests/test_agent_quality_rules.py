"""The quality filters given with one request (``cells.quality``, ``review/features/agent/_quality_page.py``): every one of them,
what it leaves out counted from the CSVs, and the ones that would do nothing. Saving them is ``tests/test_agent_save_cell_rules``."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from agent.protocol import CompareGroups, ListSettings, Refused, encode_result, read_params
from tests._minimal_shell import minimal_shell
from tests.fixtures.compare_dataset import CTRL, DRUG
from tests.fixtures.rules_dataset import build_rules_dataset, mean, open_rules_dataset, per_well

GFP = "gfp_mean_intensity"


@pytest.fixture(scope="module")
def plate(tmp_path_factory):
    return build_rules_dataset(tmp_path_factory.mktemp("quality") / "plate")


@pytest.fixture
def ctx(qtbot, plate):
    ctx, _window = minimal_shell(qtbot)
    open_rules_dataset(ctx, plate)
    return ctx


def ask(ctx, quality: dict) -> dict:
    params = {"groups": [{"name": "Ctrl", "wells": CTRL}, {"name": "Drug", "wells": DRUG}], "channel": "gfp", "timepoint_h": 24,
              "test": "t-test (Welch, unequal var)", "replicate_unit": "well", "cells": {"quality": quality}}
    return json.loads(encode_result(1, ctx.features.query(
        "agent.compare_groups", ctx, read_params(CompareGroups, params))))["result"]


def values(got: dict) -> list[float]:
    return [r["value"] for r in got["groups"][0]["replicates"]]


def by_hand(plate, keep=lambda _c: True, **how) -> list[float]:
    return [mean(v) for v in per_well(plate, CTRL, GFP, keep=keep, **how).values()]


def refusal(ctx, quality: dict) -> str:
    with pytest.raises(Refused) as caught:
        ask(ctx, quality)
    return str(caught.value)


@pytest.mark.parametrize(("quality", "keep"), [
    ({"qc_enabled": True, "qc_min_area": 150}, lambda c: c["area_px"] >= 150),
    ({"qc_enabled": True, "qc_max_area": 220}, lambda c: c["area_px"] <= 220),
    ({"qc_enabled": True, "qc_min_solidity": 0.7}, lambda c: c["shape_solidity"] >= 0.7),
    ({"qc_enabled": True, "qc_min_circularity": 0.6}, lambda c: c["shape_circularity"] >= 0.6),
    ({"qc_enabled": True, "qc_max_circularity": 0.8}, lambda c: c["shape_circularity"] <= 0.8),
    ({"size_class_1_label": "Small", "size_class_1_max": 180, "size_class_2_label": "Large", "size_class_2_min": 181,
      "population": "Large"}, lambda c: c["area_px"] >= 181),
    ({"size_class_1_label": "Small", "size_class_1_max": 180, "size_class_2_label": "Large", "size_class_2_min": 181,
      "population": "Small"}, lambda c: c["area_px"] <= 180),
])
def test_a_filter_for_one_request_leaves_out_what_it_says(ctx, plate, quality, keep):
    before = ctx.state.qc.params
    got = ask(ctx, quality)
    assert values(got) == pytest.approx(by_hand(plate, keep)) and by_hand(plate, keep) != pytest.approx(by_hand(plate))
    assert {c["rule"] for c in got["for_this_request"]} >= set(quality)
    assert all(c["saved"] != c["value"] and "This is for this request alone." in c["in_words"] for c in got["for_this_request"])
    assert got["quality_filters"], "what was in force is stated where it always is"
    assert values(ask(ctx, {})) == pytest.approx(by_hand(plate)) and ctx.state.qc.params in (before, type(ctx.state.qc.params)())


def test_a_saved_filter_is_turned_off_for_one_request(ctx, plate):
    from review.domain.qc_params import QCParams
    from review.features.qc.controller import finish_qc_recompute, reproject_verdicts

    ctx.state.qc.params = QCParams(enabled=True, min_area=200)
    finish_qc_recompute(ctx, reproject_verdicts(ctx))
    saved = by_hand(plate, lambda c: c["area_px"] >= 200)
    assert values(ask(ctx, {})) == pytest.approx(saved)
    got = ask(ctx, {"qc_enabled": False})
    assert values(got) == pytest.approx(by_hand(plate)) and got["for_this_request"][0]["in_words"].endswith(
        "is off. This is for this request alone. In the dataset as saved it is on, and that is unchanged.")
    got = ask(ctx, {"qc_min_area": None, "qc_max_area": 250})
    assert values(got) == pytest.approx(by_hand(plate, lambda c: c["area_px"] <= 250))
    assert values(ask(ctx, {})) == pytest.approx(saved)


def test_the_cells_at_the_border_can_be_counted_for_one_request(ctx, plate):
    got = ask(ctx, {"qc_border_cells": False})
    assert values(got) == pytest.approx(by_hand(plate, border=True)) != pytest.approx(by_hand(plate))
    assert values(ask(ctx, {})) == pytest.approx(by_hand(plate))


@pytest.mark.parametrize(("quality", "says"), [
    ({"qc_nope": 1}, "qc_nope"),
    ({"qc_enabled": "yes"}, "qc_enabled takes true or false, not 'yes'."),
    ({"qc_enabled": True}, "qc_enabled would leave nothing out: no bound is set."),
    ({"qc_min_area": 150}, "qc_min_area"),
    ({"qc_min_area": "wide", "qc_enabled": True}, "qc_min_area"),
    ({"qc_enabled": True, "qc_max_region_area": 90}, "qc_max_region_area would leave nothing out: this dataset's tables have no "),
    ({"nanowell_focus": True}, "nanowell_focus"),
    ({"nanowell_focus_percent": 50}, "nanowell_focus_percent"),
    ({"population": "Large"}, "population"),
    ({"size_class_1_label": "Small", "size_class_1_max": 180, "size_class_2_label": "Large", "size_class_2_min": 181},
     "Size classes leave every cell in, so they change nothing here until population names one."),
    ({"size_class_1_label": "Small", "size_class_1_max": 180, "size_class_2_label": "Large", "size_class_2_min": 150},
     "The size classes cannot be used so."),
])
def test_a_filter_that_cannot_work_is_refused(ctx, plate, quality, says):
    said = refusal(ctx, quality)
    assert says in said, said
    assert values(ask(ctx, {})) == pytest.approx(by_hand(plate))


def test_a_border_filter_without_the_column_is_refused(ctx, plate):
    from review.data.data_loading import get_rows

    for well, summary in ctx.state.dataset.summaries.items():
        del get_rows(ctx, well)["qc_touches_border"]
        ctx.state.dataset.summaries[well] = replace(summary, columns=tuple(c for c in summary.columns if c != "qc_touches_border"))
    assert refusal(ctx, {"qc_border_cells": True}).startswith(
        "qc_border_cells would leave nothing out. This dataset was analysed before border contact was recorded")


def test_the_page_lists_what_it_takes_and_the_runs_own_values(ctx):
    def listed(**asked):
        return ctx.features.query("agent.list_settings", ctx, read_params(ListSettings, {"kind": "Quality filters", **asked}))

    ctx.state.qc.params = None
    groups = {g["group"]: [s["name"] for s in g["settings"]] for g in listed()["groups"]}
    names = [n for named in groups.values() for n in named]
    assert {"qc_enabled", "qc_min_area", "qc_border_cells", "nanowell_focus", "population", "size_class_2_max"} <= set(names)
    group = next(g for g, named in groups.items() if "nanowell_focus" in named)
    rows = {r["name"]: r for r in listed(group=group)["settings"]}
    assert "not a nanowell run" in rows["nanowell_focus"]["not_now"]
    with pytest.raises(Refused, match="does not depend on a channel"):
        listed(channel="gfp")
    with pytest.raises(Refused, match="Give them in a request's cells"):
        listed(settings={"qc_enabled": True})
