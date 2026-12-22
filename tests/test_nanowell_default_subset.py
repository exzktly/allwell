"""The Subset a nanowell dataset opens with (``subset_compute.DEFAULT``): rings at 21 or less that started with more
than 5 cells.

Asked for: "include only rings at distance 21 or less, and starting number of cells for selected first timepoint should
be >5", as "the built in app default", to which other conditions are added. The plate straddles both bounds, 5 | 6 cells
and ring 21 | 22, so a rule off by one keeps other nanowells. A dataset whose page settings were saved before there was a
default keeps drawing what it drew.
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")

from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell import subset_compute as ss  # noqa: E402
from review.features.nanowell.state import NanowellState  # noqa: E402
from review.features.nanowell.views_compute import lattice_ring  # noqa: E402
from tests.test_nanowell_page import _loaded, _page, _write_nanowell_dataset  # noqa: E402
from tests.test_nanowell_rare_responders_page import _choose  # noqa: E402

ALL = {"match": "all", "conditions": []}
#: q is the ring (r is 0). At the earliest timepoint: q0 6 cells, q1 5, q2 none counted, q3 to q20 8, q21 6, q22 9. At
#: t_a, q1 has grown to 7 and q0 fallen to 4, so another Baseline keeps other nanowells.
_FIRST = [6, 5, None] + [8] * 18 + [6, 9]
_LATER = [4, 7, 8] + [8] * 18 + [6, 9]
COUNTS = {"A01": {"t_c": _FIRST, "t_a": _LATER, "t_d": _LATER}}
KEPT = {0, *range(3, 22)}


def _fresh(tmp_path):
    """The plate with no saved page settings, as a run leaves it."""
    out = _write_nanowell_dataset(tmp_path, counts=COUNTS)
    (out / "persistence.json").unlink()
    return out


def _open(qtbot, path):
    ctx = _page(qtbot, path)
    ctx.state.selection.selected_wells = {"A01"}
    return ctx, _loaded(qtbot, ctx)


def _kept(ctx, st):
    rows, _done = ss.apply(st.metrics, nwc.page_subset(ctx, st), st.baseline, ["A01"], data=st.data)
    return {int(q) for q in rows["nw_q"]}


def test_a_dataset_with_no_saved_settings_opens_with_the_default_and_keeps_the_right_nanowells(qtbot, tmp_path):
    ctx, st = _open(qtbot, _fresh(tmp_path))
    assert st.subset == ss.DEFAULT and _kept(ctx, st) == KEPT
    assert ctx.widgets.get("_nw_subset_cb").currentText() == ss.DEFAULT_LABEL
    assert lattice_ring(21, 0) == 21                       # q stands for the ring in this plate


def test_the_starting_count_is_read_at_the_timepoint_the_baseline_names(qtbot, tmp_path):
    ctx, st = _open(qtbot, _fresh(tmp_path))
    nwc.set_page_baseline(ctx, "tp:t_a")
    qtbot.waitUntil(lambda: not st.computing and st.loaded_for[1] == "tp:t_a", timeout=20000)
    assert _kept(ctx, st) == {*range(1, 22)}               # q0 has fallen to 4 there; q1 has 7 and q2 is counted


def test_the_menu_leaves_the_default_and_comes_back_to_it(qtbot, tmp_path):
    ctx, st = _open(qtbot, _fresh(tmp_path))
    _choose(ctx, "_nw_subset_cb", "any")
    assert st.subset == ss.Subset() and _kept(ctx, st) == set(range(23))
    _choose(ctx, "_nw_subset_cb", "default")
    assert st.subset == ss.DEFAULT and _kept(ctx, st) == KEPT


def test_a_plot_of_the_page_s_nanowells_offers_the_default_by_name(qtbot, tmp_path):
    from review.features.nanowell import _plot_links as links

    ctx, st = _open(qtbot, _fresh(tmp_path))
    offered = links.scope_choices(ctx)
    assert dict(offered["subsets"])[offered["subset"]] == ss.DEFAULT_LABEL
    assert links.set_subset_by_name(ctx, links.ALL_NANOWELLS) and st.subset == ss.Subset()
    assert links.set_subset_by_name(ctx, offered["subset"]) and st.subset == ss.DEFAULT


@pytest.mark.parametrize("saved, subset", [
    ({}, ss.DEFAULT),                                      # nothing saved
    ({"subset": ALL}, ss.Subset()),                        # every nanowell, as saved
    ({"metric": "n"}, ss.Subset()),                        # saved before the page had a Subset: it drew every nanowell
    ({"start_min": 2, "start_max": None}, ss.Subset.starting(2, None)),
    ({"subset": {"match": "all", "conditions": [{"field": "nonsense"}]}}, ss.Subset()),
], ids=["nothing", "all", "older", "starting-cells", "unreadable"])
def test_only_a_dataset_with_nothing_saved_takes_the_default(saved, subset):
    st = NanowellState()
    st.apply_config(saved)
    assert st.subset == subset


def test_the_default_survives_being_saved_and_read_back():
    st = NanowellState()
    block = json.loads(json.dumps(st.to_config()))
    st.subset = ss.Subset()
    st.apply_config(block)
    assert st.subset == ss.DEFAULT


def test_a_condition_added_in_the_editor_narrows_the_default(qtbot, tmp_path):
    ctx, st = _open(qtbot, _fresh(tmp_path))
    added = ss.Subset((*st.subset.conditions, ss.Condition("ring", "ge", 10)), st.subset.match)
    assert nwc.set_subset(ctx, added)
    assert _kept(ctx, st) == {*range(10, 22)}
    assert ctx.widgets.get("_nw_subset_cb").currentText() == "Custom subset…"
