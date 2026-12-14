"""Every control of the Nanowells page reaches the new volume metrics (tracker N10, review round 2; CLAUDE.md §7.11).

``test_zstack_nanowell_volume_page.py`` builds the dataset (a whole-volume run and its 2-D twin); this file takes one control
at a time and asserts that the volume metrics follow it **the way the sibling metrics do**, each on a fixture where the
right answer and the wrong one differ. The first review of N10 found six controls the metric ignored with every test
green, so each case here names the implementation it rejects:

* **Fixed cohort**: one nanowell has cells but no volume at one timepoint, so the cohort drops it at the endpoint; a metric
  that ignored the cohort keeps it.
* **Subset**: the editor's field list on a volume page offers the volume and its fold change; a list built without the
  dataset's ``is_volume`` does not.
* **Plot picker**: the metrics a plot offers, read without loading a table, hold the volume under the page's wording.
* **Well statistic**: a well's nanowells have mean volumes of 100, 100 and 700, whose mean is 300 and median 100; the
  well's value is the mean.
* **Statistics view**: the figure names the metric in the volume wording.
* **Pop-out composite**: the footprint outlines are drawn dashed, as the crops' are, and a solid outline is not.
* **Baseline**: the fold change is each timepoint over the chosen baseline, and the Baseline control is enabled for it.
"""

from __future__ import annotations

import contextlib

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("PySide6")

from matplotlib.figure import Figure  # noqa: E402
from matplotlib.text import Text  # noqa: E402

from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell import observation_compute as oc  # noqa: E402
from review.features.nanowell import summary_compute as sc  # noqa: E402
from review.features.nanowell.collect import load_nanowell_data  # noqa: E402
from review.features.nanowell.series_compute import site_metrics  # noqa: E402
from tests.test_zstack_nanowell_volume_page import TPS, _page_of, _write  # noqa: E402

LABEL = "Cell volume (mean per cell, µm³)"
#: Three nanowells, each with one cell of the same volume at every timepoint, so a well's value is not any timepoint's.
ODD_SPREAD = {(tp, q): [v] for tp in TPS for q, v in enumerate((100.0, 100.0, 700.0))}


def _draw(data, metrics, metric, view="distribution", *, baseline="earliest", cohort=False, moving=0, **kwargs):
    fig = Figure()
    hit, model = nwc.draw_view(fig, view, metrics, data, groups=kwargs.pop("groups", {"A01": ["A01"]}), metric=metric,
                               channel=None, axis="wells", timepoint="t3", control=kwargs.pop("control", ""), baseline=baseline,
                               cohort=cohort, well="A01", well_timepoint="t3", moving=moving, **kwargs)
    return fig, model


def _values_by_nanowell(model) -> dict:
    swarm = model.panels[0].swarms[0]
    return dict(zip([s[1] for s in swarm.sites], swarm.values.tolist()))


def _without_volume(out, *, q: int, timepoint: str):
    """The cell table with nanowell *q*'s cells at *timepoint* counted but carrying no volume."""
    cells = pd.read_csv(out / "measurements_A01.csv")
    cells.loc[(cells["nw_q"] == q) & (cells["timepoint"] == timepoint), "volume_um3"] = np.nan
    cells.to_csv(out / "measurements_A01.csv", index=False)


@pytest.fixture
def gappy_data(tmp_path):
    out = _write(tmp_path, volume=True)
    _without_volume(out, q=1, timepoint="t2")
    return load_nanowell_data(out)


@pytest.fixture
def odd_data(tmp_path):
    return load_nanowell_data(_write(tmp_path, volume=True, volumes_by_site=ODD_SPREAD))


# ── Fixed cohort ──────────────────────────────────────────────────────────────
def test_the_fixed_cohort_drops_a_nanowell_with_no_volume_at_one_timepoint(gappy_data):
    metrics = site_metrics(gappy_data)
    _fig, everyone = _draw(gappy_data, metrics, "volume")
    _fig, fixed = _draw(gappy_data, metrics, "volume", cohort=True)
    assert _values_by_nanowell(everyone) == {0: 700.0, 1: 150.0, 2: 150.0}
    # Nanowell 1 has no volume at t2, so it is outside the cohort at t3 as well; nanowells 0 and 2 stay.
    assert _values_by_nanowell(fixed) == {0: 700.0, 2: 150.0}
    assert any("Fixed cohort: only the 2 of 3" in alert for alert in fixed.alerts)
    # The fold change follows it too (nanowell 1's baseline is fine, its t2 is the gap).
    _fig, fixed_fc = _draw(gappy_data, metrics, "volume_fc", cohort=True)
    assert set(_values_by_nanowell(fixed_fc)) == {0, 2}


def _settle(qtbot, condition, timeout: int = 10000) -> None:
    """Wait for *condition*, and return either way: the assertion after it says what was not so (a timed-out wait raises
    a ``TimeoutError``, which names no value)."""
    from pytestqt.exceptions import TimeoutError as WaitTimedOut

    with contextlib.suppress(WaitTimedOut):
        qtbot.waitUntil(condition, timeout=timeout)


# ── Baseline ──────────────────────────────────────────────────────────────────
def test_the_baseline_control_is_enabled_for_the_volume_fold_change_and_it_measures_from_the_baseline(
        qtbot, tmp_path_factory):
    ctx, st = _page_of(qtbot, tmp_path_factory.mktemp("vol"), volume=True)
    metric_cb, baseline_cb = ctx.widgets.get("_nw_metric_cb"), ctx.widgets.get("_nw_baseline_cb")
    metric_cb.setCurrentIndex(metric_cb.findData("volume"))
    _settle(qtbot, lambda: not baseline_cb.isEnabled())
    assert not baseline_cb.isEnabled()                                           # a raw volume has no baseline
    metric_cb.setCurrentIndex(metric_cb.findData("volume_fc"))
    _settle(qtbot, baseline_cb.isEnabled)
    assert baseline_cb.isEnabled()
    assert metric_cb.currentText() == "Cell volume fold change"
    baseline_cb.setCurrentIndex(baseline_cb.findData("tp:t1"))
    _settle(qtbot, lambda: st.baseline == "tp:t1" and st.loaded_for is not None and st.loaded_for[1] == "tp:t1"
            and not st.computing, timeout=20000)
    nanowell_0 = st.metrics[st.metrics["nw_q"] == 0].sort_values("tp_order")
    # Nanowell 0's volumes are 100, 200, 300, 700: over the t1 baseline of 200 they are 0.5, 1, 1.5 and 3.5 (over the
    # earliest, 1, 2, 3 and 7).
    assert nanowell_0["volume_fc"].tolist() == pytest.approx([0.5, 1.0, 1.5, 3.5])


# ── Subset ────────────────────────────────────────────────────────────────────
def test_the_subset_editor_offers_the_volume_fields_on_a_volume_page_only(qtbot, tmp_path_factory):
    ctx, _st = _page_of(qtbot, tmp_path_factory.mktemp("vol"), volume=True)
    offered = {name: label for name, label, _group in ctx.widgets.get("_nw_subset_editor").fields("")}
    assert (offered.get("volume"), offered.get("volume_fc")) == ("Cell volume (mean per cell)", "Cell volume fold change")
    twin, _st = _page_of(qtbot, tmp_path_factory.mktemp("twin"), volume=False)
    assert not {"volume", "volume_fc"} & {name for name, _l, _g in twin.widgets.get("_nw_subset_editor").fields("")}


# ── Plot picker ───────────────────────────────────────────────────────────────
def test_a_plots_metric_list_holds_the_volume_metrics_in_the_pages_words(qtbot, tmp_path_factory):
    ctx, _st = _page_of(qtbot, tmp_path_factory.mktemp("vol"), volume=True)
    picker = {m.key: m for m in oc.nanowell_metric_specs(ctx, ["A01"])}
    assert [(k, picker[k].label) for k in ("volume", "volume_fc") if k in picker] == [
        ("volume", LABEL), ("volume_fc", "Cell volume fold change")]
    assert picker["volume"].well_statistic == "mean"
    twin, _st = _page_of(qtbot, tmp_path_factory.mktemp("twin"), volume=False)
    assert not {"volume", "volume_fc"} & {m.key for m in oc.nanowell_metric_specs(twin, ["A01"])}


# ── Well statistic ────────────────────────────────────────────────────────────
def test_a_wells_volume_is_the_mean_of_its_nanowells_not_the_median(odd_data):
    metrics = site_metrics(odd_data)
    at_t0 = metrics[metrics["timepoint"] == "t0"]
    assert sorted(at_t0["volume"]) == [100.0, 100.0, 700.0]            # mean 300, median 100
    summary = sc.well_summary(metrics, "volume")
    row = summary[summary["timepoint"] == "t0"].iloc[0]
    assert row["statistic"] == "mean" and row["median"] == 300.0
    assert sc.well_value(at_t0["volume"], "volume") == 300.0
    # the same dataset's brightness is a median, so the fixture does tell the two reductions apart
    assert sc.well_value(at_t0["volume"], "brightness_GFP") == 100.0


# ── Statistics view ───────────────────────────────────────────────────────────
def test_the_statistics_view_names_the_volume_metric(volume_data_two_groups):
    metrics, data, groups = volume_data_two_groups
    fig, _model = _draw(data, metrics, "volume", "statistics", groups=groups, control="ctrl", stats_test="welch")
    texts = " ".join(t.get_text() for t in fig.findobj(Text))
    assert LABEL in texts


@pytest.fixture
def volume_data_two_groups(tmp_path):
    data = load_nanowell_data(_write(tmp_path, volume=True))
    return site_metrics(data), data, {"ctrl": ["A01"], "drug": ["A01"]}


# ── Pop-out composite ─────────────────────────────────────────────────────────
def test_the_popout_composites_footprint_outlines_are_dashed_and_a_solid_outline_is_not():
    from review.features.nanowell import composite_compute as cc
    from review.features.nanowell._composite_render import render_composite
    from review.features.nanowell.cell_outline_compute import FOOTPRINT_CAPTION
    from review.features.nanowell.image_compute import Crop
    from tests.test_nanowell_composite_render import _rows
    from ui.dash_mask import LOOK_ONLY_LINESTYLE

    square = [np.array([[1.0, 1.0], [3.0, 1.0], [3.0, 3.0], [1.0, 3.0], [1.0, 1.0]])]
    comp = cc.composite(_rows())

    def drawn(footprint: bool):
        crop = Crop(np.zeros((10, 10)), "tile", "", np.array([[2.0, 2.0]]), outlines=[square], footprint=footprint)
        fig = Figure(figsize=(9.0, 6.0))
        render_composite(fig, comp, {t.source: {"T1": crop} for t in comp.tiles}, "T1", n_total=7, cells=True)
        ax = fig.axes[0]
        outlines = {c.get_gid(): c for c in ax.collections if c.get_gid().startswith("nw-composite-outlines")}
        caption = " ".join(t.get_text() for t in fig.findobj(Text) if t.get_gid() == "nw-composite-caption")
        return outlines, caption

    from matplotlib.collections import LineCollection

    for gid, linewidth in (("nw-composite-outlines", 0.6), ("nw-composite-outlines-rim", 1.2)):
        dashed, caption = drawn(True)
        expected = LineCollection([[(0, 0), (1, 1)]], linestyles=LOOK_ONLY_LINESTYLE,
                                  linewidths=linewidth).get_linestyle()[0]
        assert dashed[gid].get_linestyle()[0] == expected and expected[1] is not None
        assert FOOTPRINT_CAPTION in caption
        solid, caption = drawn(False)
        assert solid[gid].get_linestyle()[0][1] is None and FOOTPRINT_CAPTION not in caption


# ── Subset: a condition on the fold change depends on the Baseline ──────────────
def test_a_subset_condition_on_the_volume_fold_change_depends_on_the_baseline_and_one_on_the_volume_does_not():
    from review.features.nanowell import subset_compute as ss

    def uses(field):
        return ss.Subset((ss.Condition(field, "ge", 2.0),)).uses_baseline()

    assert uses("volume_fc") is True            # a fold change is measured from the Baseline
    assert uses("volume") is False              # the raw mean volume is not
    assert uses("brightness_fc_GFP") is True    # the sibling it follows


# ── Extremes: Cell volume is ranked by its fold change ──────────────────────────
#: Raw volumes at t3 are 1100, 400 and 500 (nanowell 0 largest); over t0 (1000, 100, 500) the fold changes are 1.1, 4 and 1
#: (nanowell 1 largest). Every nanowell holds one cell throughout, so the fallback (count fold change, all 1) ties and
#: ranks by address, which puts nanowell 0 first as the raw volume does: only the volume fold change puts nanowell 1 first.
RANKING = {("t0", 0): [1000.0], ("t0", 1): [100.0], ("t0", 2): [500.0],
           **{(tp, q): [v] for tp in TPS[1:] for q, v in enumerate((1100.0, 400.0, 500.0))}}


@pytest.mark.parametrize("metric", ["volume", "volume_fc"])
def test_extremes_ranks_cell_volume_by_its_fold_change(tmp_path, metric):
    from review.features.nanowell import extremes_compute as ec

    data = load_nanowell_data(_write(tmp_path, volume=True, volumes_by_site=RANKING))
    metrics = site_metrics(data)
    column = nwc.resolve_metric("extremes", metric, None, data.channels, True)[0]    # what the page ranks by
    assert column == "volume_fc"
    model = ec.extremes(metrics, "A01", "t3", column, 1, data.channels)
    assert [row.site for row in model.largest] == [("A01", 1, 0)]
    assert [row.value for row in model.largest] == pytest.approx([4.0])
