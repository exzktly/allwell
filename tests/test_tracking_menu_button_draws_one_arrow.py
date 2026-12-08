"""The Tracking page's menu button draws one arrow (row L5).

Lives apart from ``tests/test_a_menu_button_draws_one_arrow.py`` because it builds the Tracking page, which a build without
the feature does not have: this file leaves with the feature (``tests/test_tracking_*.py``, row J14) and that one stays.
"""

from __future__ import annotations

from tests.test_a_menu_button_draws_one_arrow import _arrows, host  # noqa: F401


def test_the_tracking_pages_correct_tracks_button_draws_one_arrow(qtbot, tmp_path, host):
    """*Correct tracks* as the Tracking page builds it (row L5): the caret in the label from the shared factory."""
    from tests._minimal_shell import build_page
    from tests.fixtures.tracked_dataset import build_tracked_dataset

    ds = build_tracked_dataset(tmp_path / "ds", wells=("A01",), fovs=("001",), gap_fov=None)
    ctx, _window, _frame, _bands = build_page(qtbot, "Tracking", ds.out_dir)
    button = ctx.widgets.get("_tr_correct_btn")
    button.setParent(host)                             # under the application's style sheet, as in the app
    host.layout().addWidget(button)
    assert button.text() == "Correct tracks ▾" and _arrows(button) == 1
