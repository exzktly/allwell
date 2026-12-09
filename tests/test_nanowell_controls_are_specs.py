"""The Nanowells page's band and Data-page rows are rendered from specs (``review/features/nanowell/controls.py``),
driven through the real page builder (CLAUDE.md §7.8 rule 3) in the minimal shell.

Every assertion is on what a widget shows or what reached the state, never on the spec alone, and each fixture is
built so the broken implementation reads differently: the state's metric is not the combo's first entry, the
reason a control is greyed is one a hand-written ``setEnabled(False)`` would not write.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from review.features.nanowell import controller as nwc  # noqa: E402
from review.features.nanowell import controls as nwcontrols  # noqa: E402
from tests.test_nanowell_page import _loaded  # noqa: E402
from ui.controls.binding import bound_of  # noqa: E402

pytest_plugins = ()


@pytest.fixture
def page(qtbot, tmp_path):
    from tests.test_nanowell_page import _page, _write_nanowell_dataset

    ctx = _page(qtbot, _write_nanowell_dataset(tmp_path))
    ctx.state.selection.selected_wells = {"A01", "B01"}
    _loaded(qtbot, ctx)
    return ctx


def test_every_spec_is_rendered_under_the_name_the_page_always_used(page):
    """Each spec is rendered, and its registry name holds a widget bound to it. A setting shared by several homes —
    the crop settings beside the strip, in Extremes, in the pop-out and on the Array view — is rendered once per home
    (``_section_controls.render_setting``), each widget on the one binder; every other spec is rendered once."""
    from review.features.nanowell.tab_view import _popout_window

    _popout_window(page)                     # the pop-out renders its own specs when it is first opened
    binder = page.widgets.get("_nw_binder")
    rendered = [b.spec.id for b in binder.controls()]
    shared = {"crop_cells", "image_channel"}
    for spec in nwcontrols.SPECS:
        widget = page.widgets.get(spec.registry)
        bound = bound_of(widget)
        assert bound is not None and bound.spec is spec, spec.id
        if spec.id in shared:
            assert rendered.count(spec.id) >= 2, spec.id
        else:
            assert rendered.count(spec.id) == 1, (spec.id, rendered.count(spec.id))


def test_the_metric_combo_writes_the_state_and_follows_a_change_made_elsewhere(page):
    st = page.state.feature_slice("nanowell")
    combo = page.widgets.get("_nw_metric_cb")
    assert st.metric != "c"
    combo.setCurrentIndex(combo.findData("c"))           # the user's choice
    assert st.metric == "c"
    st.metric = "count_fc"                               # a restore, a linked plot
    nwc._call(page, "_nw_refresh_controls")
    assert combo.currentData() == "count_fc" and combo.currentText() == "Count fold change"
    assert st.metric == "count_fc", "re-reading the state wrote the combo's old value back"


def test_the_metric_greyed_on_an_array_with_no_value_layer_says_why(page):
    from dataclasses import replace

    st = page.state.feature_slice("nanowell")
    nwc.set_view(page, "array")
    st.layers = replace(st.layers, nanowells=False, values=False)
    nwc._call(page, "_nw_refresh_controls")
    combo = page.widgets.get("_nw_metric_cb")
    assert not combo.isEnabled()
    assert combo.toolTip().endswith("\n\n" + nwcontrols.NO_LAYER_DRAWS_VALUES)
    st.layers = replace(st.layers, values=True)
    nwc._call(page, "_nw_refresh_controls")
    assert combo.isEnabled() and nwcontrols.NO_LAYER_DRAWS_VALUES not in combo.toolTip()


def test_the_channel_greyed_for_a_metric_with_no_channel_says_why(page):
    """The case the design critique's screenshot showed (tracker P20): Metric *Cell count*, Channel greyed. The reason
    is the greyed combo's tooltip, and a tap's on a phone; a fluorescence metric enables it and drops the reason."""
    st = page.state.feature_slice("nanowell")
    channel = page.widgets.get("_nw_channel_cb")
    st.metric = "n"                                      # Cell count
    nwc._call(page, "_nw_refresh_controls")
    assert not channel.isEnabled()
    assert channel.toolTip().endswith("\n\n" + nwcontrols.METRIC_HAS_NO_CHANNEL)
    st.metric = "brightness"
    nwc._call(page, "_nw_refresh_controls")
    assert channel.isEnabled() and nwcontrols.METRIC_HAS_NO_CHANNEL not in channel.toolTip()


def test_a_per_nanowell_metric_greys_time_and_shows_wells_on_along_x(page):
    st = page.state.feature_slice("nanowell")
    seg = page.widgets.get("_nw_axis_seg")
    assert st.axis == "time" and seg.currentData() == "time"
    nwc.set_metric(page, "growth_rate")
    assert seg.currentData() == "wells"
    assert not seg._buttons[0].isEnabled()
    assert st.axis == "time", "showing Wells for a per-nanowell metric wrote it into the page's axis"


def test_a_centred_average_steps_its_windows_by_two(page):
    nwc.set_view(page, "distribution")
    kind = page.widgets.get("_nw_moving_kind_cb")
    spin = page.widgets.get("_nw_moving_spin")
    assert spin.singleStep() == 1
    kind.setCurrentIndex(kind.findData(True))
    assert page.state.feature_slice("nanowell").moving_centred is True
    assert spin.singleStep() == 2 and page.widgets.get("_nw_baseline_moving_spin").singleStep() == 2


def test_the_where_item_holds_well_and_timepoint_as_the_view_draws_them(page):
    group = page.widgets.get("_nw_where_group")
    well, tp = page.widgets.get("_nw_well_cb"), page.widgets.get("_nw_tp_cb")
    nwc.set_view(page, "trajectories")
    assert group.isHidden()
    nwc.set_view(page, "position")
    assert not group.isHidden() and not well.isVisibleTo(group) and tp.isVisibleTo(group)
    nwc.set_view(page, "array")
    assert well.isVisibleTo(group) and tp.isVisibleTo(group)
    assert well.currentData() == nwc.page_well(page)
