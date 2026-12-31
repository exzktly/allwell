"""Row J1 in the real ``ReviewApp``: the Tracking page is built when a person opens it.

The page is ``lazy_only``, so the startup drain never builds it and ``test_app_smoke.py::
test_no_tab_builder_raised_while_draining`` cannot see a builder that raises. A person builds it by choosing it on the
rail, which is what this file does, with a dataset loaded. Full-app (auto-marked ``slow`` by the ``loaded_app``
fixture): run it alone, ``scripts/test.sh tests/test_tracking_page_app.py -m ""``.
"""

from __future__ import annotations

import logging

KEYS = ("_tr_view_bar", "_tr_binder", "_tr_card", "_tr_fig", "_tr_canvas", "_tr_table", "_tr_status", "_tr_notice")


def test_choosing_the_tracking_page_builds_it_and_logs_no_builder_error(loaded_app, caplog):
    ctx = loaded_app._ctx
    pending = loaded_app._centre_pending_builders
    assert "Tracking" in pending                             # lazy_only: the startup drain left it unbuilt
    assert not any(ctx.widgets.has(key) for key in KEYS)
    with caplog.at_level(logging.ERROR, logger="review"):
        assert loaded_app._notebook.setCurrentByName("Tracking")
    failures = [r.getMessage() for r in caplog.records if "failed" in r.getMessage() and "Tracking" in r.getMessage()]
    assert failures == []
    assert "Tracking" not in pending                         # the builder ran, and was not dropped by a failure
    assert [key for key in KEYS if not ctx.widgets.has(key)] == []
    bar = ctx.widgets.get("_tr_view_bar")
    assert [bar.tabText(i) for i in range(bar.count())] == ["Traces", "Cells", "Lineage", "Divisions", "Motility", "Table"]
    # the mini dataset was not tracked, and the page says so instead of drawing
    from review.features.tracking.controller import tracking_empty_reason

    assert tracking_empty_reason(ctx).title == "This dataset has no tracks"
