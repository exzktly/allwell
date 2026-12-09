"""A band row reads what it opens, after the thing it reads changes underneath it (#1385 review rows B3, C4).

B3: Multivariate's "Features: N of M ›" row was re-read on a tick and a page change, never when the feature list
was refilled for a dataset or a channel change, so it kept the last count. C4: the Plotting band's "ON threshold"
row kept the title it was built with when its page's caption became "ON spots" for a spot-count Property.
"""

from __future__ import annotations

from widgets.summary_button import summary_of  # noqa: E402

import pytest

pytest.importorskip("PySide6")


def test_the_features_row_follows_a_refill(loaded_app):
    from review.core import inspector_panels

    from review.features.multivariate import controller as mvc

    app = loaded_app
    ctx = app._ctx
    assert app._notebook.setCurrentByName("Multivariate")
    mvc.mv_refresh_inputs(ctx)
    row = ctx.widgets.get("_mv_features_btn")
    st = ctx.state.feature_slice("multivariate")
    present = list(st.feature_cols)
    st.feature_cols = present + ["a column this dataset does not have"]
    inspector_panels.refresh(row)
    stale = row.text()
    mvc.mv_refresh_inputs(ctx)     # what a load or a channel change runs
    assert st.feature_cols == present
    assert row.text() != stale, f"the row still reads {stale!r} after the list was refilled"


def test_the_on_threshold_row_is_titled_what_its_page_says(loaded_app, monkeypatch):
    import review.core.channel_state_controller as csc
    from review.core import inspector_panels

    app = loaded_app
    ctx = app._ctx
    app._notebook.setCurrentByName("Plotting")
    app._plotting_notebook.setCurrentByName("Bar Plots")
    row = ctx.widgets.get("_plotting_thresh_frac_btn")
    assert summary_of(row)[0].startswith("ON threshold")       # its caption: the band draws it above the value
    # The mini dataset has no spot-count Property, so the answer a spot count would give is given here.
    monkeypatch.setattr(csc, "quick_edit_cutoff_is_count", lambda *_a, **_k: True)
    csc.refresh_thresh_frac_quick_edit(ctx)
    assert summary_of(row)[0].startswith("ON spots") and inspector_panels.panel_of(row).title == "ON spots"
    # And the page the row opens says the same: its box is captioned "ON spots" (a spec on the band's binder, built
    # when the row is pressed).
    from tests._fold_change_page import open_row, spec_widget
    from ui.controls.binding import bound_of

    box = spec_widget(open_row(ctx, "ON spots"), "plotting_on_cutoff")
    assert bound_of(box).label.text() == "ON spots"
