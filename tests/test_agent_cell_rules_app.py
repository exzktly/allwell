"""Figures drawn with rules a request gives (``cells``) on a real app: what is counted, against the fixture's formulas and against
the app with the same rules set by its own controls; the bins of a histogram; and that nothing is left behind or written."""

from __future__ import annotations

import json

import pytest

from agent.protocol import CellRules, DrawPlot, Gate, Refused, SaveCellRules
from tests.test_agent_draw_plot_app import (
    CUTOFF,
    DIMMER,
    FLOOR,
    GROUPS,
    _assert_same,
    _cells,
    _dataset,
    _files,
    _let_saves_run_out,
    _live,
)

WELLS_OF = {g.name: g.wells for g in GROUPS}


def _counted(row, keep_on, *, floor=FLOOR, less=0.0, keep=lambda _g, _m: True):
    """``(cells on, cells)`` of a row's group, from the fixture's formulas."""
    cells = [(g, m - less) for w in WELLS_OF[row["group"]] for g, m in _cells(w, row["timepoint_h"], floor=floor)]
    cells = [m for g, m in cells if keep(g, m)]
    return sum(keep_on(m) for m in cells), len(cells)


def _in_bins(edges, values):
    last = len(edges) - 2
    return [sum(lo <= v < hi or (i == last and v == hi) for v in values) for i, (lo, hi) in enumerate(zip(edges, edges[1:]))]


@pytest.mark.timeout(400)
def test_rules_of_one_request(viewer_app, tmp_path, monkeypatch):
    from review.core import channel_state_controller

    gated, plain = _dataset(tmp_path / "gated", gated=True), _dataset(tmp_path / "plain", gated=False)
    ctx = viewer_app._ctx
    viewer_app._load_path(gated)
    _let_saves_run_out()
    before, files = _live(ctx), _files(gated)

    def ask(kind="Bar Plots", settings=None, hours=(24.0,), **cells):
        params = {"channel": "mcherry", "groups": GROUPS, "timepoints_h": list(hours), "settings": settings or {}}
        return ctx.features.query("agent.draw_plot", ctx, DrawPlot(kind=kind, cells=CellRules(**cells) if cells else None, **params))

    own = ask()
    # A cutoff the dataset does not have; 50, which is where the app starts one, is the request's when it names it.
    for asked in (94.0, 50.0):
        got = ask(on_cutoffs={"mcherry": asked})
        for row in got["drawn"]["values"]:
            on, cells = _counted(row, lambda m, at=asked: m > at)
            assert (row["n_cells_on"], row["n_cells"], row["share_of_cells_on"]) == (on, cells, pytest.approx(on / cells))
            assert on != _counted(row, lambda m: m > CUTOFF)[0]
        said = got["drawn"]["cells_counted"]
        assert said["on_cutoff"] == asked and said["saved"] is True
        assert said["for_this_request"][0]["in_words"] == (
            f"A cell is ON when its mcherry is > {asked:g}. This is for this request alone. The dataset's saved ON cutoff for mcherry "
            "is 86, and it is unchanged.")
        assert got["png"] != own["png"]
        _assert_same(ctx, before)
    assert ask()["png"] == own["png"] and "for_this_request" not in ask()["drawn"]["cells_counted"]

    # The dataset's cutoff left out, and another floor, both at once.
    got = ask(on_cutoffs={"mcherry": None}, inclusion_floors={"gfp": 180.0})["drawn"]
    for row in got["values"]:
        assert (row["n_cells_on"], row["n_cells"]) == _counted(row, lambda m: m > 50, floor=180.0)
        assert row["n_cells"] != _counted(row, bool)[1]
    assert got["cells_counted"]["on_cutoff"] == 50.0 and got["cells_counted"]["in_words"] == [
        "A cell counts only when its gfp is > 180.", "A cell is ON when its mcherry is > 50.",
        "The saved ON cutoff for mcherry was left out of this request, so the one All-Well starts it at is in force."]
    _assert_same(ctx, before)

    # A histogram answers its bins, and the cells in them are the cells that count.
    for kind, settings in (("Distribution", {}), ("Distribution", {"mode": "Histogram (per group)"}), ("Bar Plots", {"show": "histogram"})):
        got = ask(kind, {"bins": 7, **settings}, inclusion_floors={"gfp": 120.0}, on_cutoffs={"mcherry": None})["drawn"]
        (bins,) = got["histograms"]
        assert len(bins["bin_edges"]) == 8 and bins["timepoint_h"] == 24.0 and "counted_in_a_sample" not in bins
        for name, wells in WELLS_OF.items():
            assert bins["cells_in_bin"][name] == _in_bins(bins["bin_edges"], [m for w in wells for _g, m in _cells(w, 24.0, floor=120.0)])
        assert "no_bars_for" not in bins
    (bins,) = ask("Distribution", {"bins": 7}, inclusion_floors={"gfp": 180.0}, on_cutoffs={"mcherry": None})["drawn"]["histograms"]
    assert list(bins["cells_in_bin"]) == ["zeta"] and bins["no_bars_for"] == ["alpha"], "no cell of alpha passes that floor"
    two = ask(settings={"show": "histogram", "bins": 7}, hours=(24.0, 48.0))["drawn"]["histograms"]
    assert [h["timepoint_h"] for h in two] == [24.0, 48.0]
    for h in two:
        for name, wells in WELLS_OF.items():
            on = [m for w in wells for _g, m in _cells(w, h["timepoint_h"], floor=FLOOR) if m > CUTOFF]
            assert h["cells_in_bin"].get(name) == (_in_bins(h["bin_edges"], on) if len(on) > 2 else None)
            assert (name in h.get("no_bars_for", [])) is (len(on) < 3)
    many = ask("Distribution", {"bins": 1500})["drawn"]["histograms"]
    assert many == [{"not_listed": f"The figure has {1500 * len(GROUPS):d} bars; ask for fewer bins to get their counts."}]
    assert "histograms" not in ask("Distribution", {"mode": "KDE only"})["drawn"]

    # Quality filters and fields.
    fields = ask(fields=["2"])["drawn"]["values"]
    assert [r["n_cells"] for r in fields] == [sum(len(_cells(w, 24.0, 2)) for w in WELLS_OF[r["group"]]) for r in fields]
    _assert_same(ctx, before)

    # As on a dataset with spot counts, whose cutoffs say nothing of a mean intensity.
    counts, ctx.state.channel.smfish_channels = ctx.state.channel.smfish_channels, {"mcherry"}
    detect = channel_state_controller.detect_smfish_channels
    monkeypatch.setattr(channel_state_controller, "detect_smfish_channels", lambda _frame: ["mcherry"])
    for cells, settings, says in (
            ({"on_cutoffs": {"gfp": 3}}, {}, "on_cutoffs names gfp, and this request is of mcherry"),
            ({"on_cutoffs": {"mcherry": 3}}, {"plotting_on_cutoff": 90.0}, "both give the ON cutoff. Give one of them."),
            ({"spot_cutoffs": {"mcherry": 3}}, {}, "spot_cutoffs changes nothing on a figure of mean_intensity"),
            ({"gates_to_count": ["x"]}, {}, "Unknown scatter gate in gates_to_count 'x'"),
            ({"quality": {"qc_enabled": True}}, {}, "no bound is set")):
        with pytest.raises(Refused, match=".*") as caught:
            ask(settings=settings, **cells)
        assert says in str(caught.value)
        _assert_same(ctx, before, says)
    ctx.state.channel.smfish_channels = counts
    monkeypatch.setattr(channel_state_controller, "detect_smfish_channels", detect)
    _let_saves_run_out()
    assert _files(gated) == files, "no request wrote anything"

    _the_app_agrees(ctx, viewer_app, ask, gated)

    # A dataset with nothing saved, opened after one with gates and cutoffs.
    viewer_app._load_path(plain)
    got = ask(on_cutoffs={"mcherry": 40.0})["drawn"]
    for row in got["values"]:
        on, cells = _counted(row, lambda m: m > 40.0, floor=None, less=DIMMER)
        assert (row["n_cells_on"], row["n_cells"]) == (on, cells)
    assert got["cells_counted"]["saved"] is False and got["cells_counted"]["inclusion_floors"] == {}
    assert got["cells_counted"]["for_this_request"][0]["in_words"].endswith(
        "The dataset has no ON cutoff saved for mcherry, and none was saved now.")
    after = ask()["drawn"]
    assert after["cells_counted"]["on_cutoff"] == 50.0
    assert [(r["n_cells_on"], r["n_cells"]) for r in after["values"]] == [
        _counted(r, lambda m: m > 50.0, floor=None, less=DIMMER) for r in after["values"]]


def _the_app_agrees(ctx, app, ask, folder):
    """The same rules saved, and read again by a load, draw the figure the request drew; put back, the first one."""
    gate = Gate("Both", "gfp", "mcherry", 170.0, 230.0, 80.0, 110.0)
    rules = {"gates_to_count": ["Both"], "on_cutoffs": {"mcherry": 94.0}}
    first, was = ask()["png"], json.loads((folder / "pipeline_info.json").read_text())
    saved = ctx.features.query("agent.save_cell_rules", ctx, SaveCellRules(cells=CellRules(**rules), add_gates=[gate]))
    _let_saves_run_out()
    after = ask()
    for row in after["drawn"]["values"]:
        on, cells = _counted(row, lambda m: m > 94.0, floor=None, keep=lambda g, m: 170 <= g <= 230 and 80 <= m <= 110)
        assert (row["n_cells_on"], row["n_cells"]) == (on, cells)
    app._load_path(folder)
    _let_saves_run_out()
    assert ask()["drawn"]["values"] == after["drawn"]["values"] and ctx.state.cell_gating.scatter_gates[0]["name"] == "Both"
    one_off = ask(gates_to_count=[], inclusion_floors={"gfp": FLOOR}, on_cutoffs={"mcherry": CUTOFF})
    assert one_off["png"] == first, "the first rules, given for one request, are the first figure"
    ctx.features.query("agent.save_cell_rules", ctx, SaveCellRules(restore=_block(saved["before"])))
    _let_saves_run_out()
    assert ask()["png"] == first and json.loads((folder / "pipeline_info.json").read_text()) == was


def _block(before: dict):
    from agent.protocol import SavedCellRules

    return SavedCellRules(**before)
