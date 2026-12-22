"""The Tracking film's Side views on a phone: the Detail tab asks for no more width than the Controls sheet has (CLAUDE.md §7.10).

The every-page tour found the Traces page, with Side views ticked, 534 px wide in the 374 px sheet of an unfolded Duo held upright
(and 425 px held sideways): the *Side views show* choice and its caption, kept on one line, were as wide as the choice's longest entry: the Detail tab scrolled sideways. The page is built by its real builder on a whole-volume dataset,
held as each phone is, with the box ticked and the figure drawn."""

from __future__ import annotations

import pytest

pytest.importorskip("tifffile")
pytest.importorskip("review.features.tracking", reason="the Tracking feature is not in this build")

from PySide6.QtWidgets import QAbstractScrollArea  # noqa: E402

from review.features.tracking import controller  # noqa: E402
from tests._screens import pump  # noqa: E402
from tests.test_tracking_fits_a_phone import _phone, phone_layout_on  # noqa: E402, F401
from tests.test_zstack_tracking_film import CUT, clean_memo  # noqa: E402, F401
from tests.test_zstack_tracking_film_side_views import _drawn  # noqa: E402
from tests.test_zstack_tracking_phone import phone_shell  # noqa: E402, F401


def _measure(phone, viewer) -> dict:
    """The least width the viewer asks for, and how far the sheet's own scroll areas (not the filmstrip, which scrolls sideways by
    design) scroll sideways."""
    scrolls = [a.horizontalScrollBar().maximum() for a in phone.sheet.holder.findChildren(QAbstractScrollArea)
               if a is not viewer._scroll and a.isVisibleTo(phone.sheet.holder)]
    return {"least": viewer.minimumSizeHint().width(), "scroll": max(scrolls, default=0)}


@pytest.mark.parametrize("held", ("upright", "sideways", "duo"))
def test_the_detail_tab_with_side_views_ticked_is_no_wider_than_the_sheet(held, qtbot, qapp, tmp_path, phone_layout_on, phone_shell):
    with _phone(qtbot, qapp, tmp_path, held, wells=("A01",), depth=len(CUT), plane_indices=CUT, z_step_um=1.0, pixel_size_um=0.75) as phone:
        ctx = phone.ctx
        ctx.state.dataset.pipeline_info["z"] = {"handling": "volume", "planes_total": len(CUT), "plane_indices": list(CUT)}
        controller.set_focus(ctx, "A01", 3)
        viewer = ctx.widgets.get("_tr_viewer")
        qtbot.waitUntil(lambda: viewer.loaded_count() == 6, timeout=10000)
        pump(qapp, 20, 150)
        before = _measure(phone, viewer)                 # the Detail tab as the page leaves it: what the page asks for without side views
        viewer._sv.box.setChecked(True)
        _drawn(qtbot, viewer)
        pump(qapp, 20, 150)
        after = _measure(phone, viewer)
        limit = phone.sheet.holder.width()
        # Side views leave the tab fitting the sheet, in whatever font the run draws in (Inter here, DejaVu Sans, which is wider, on CI):
        # what the tab asks for is the sheet's width at most, or what it already asked for without them, and it scrolls sideways no
        # further than it did without them (the harness's sheet scrolls 13 px in DejaVu on the unfolded Duo before the box is ticked).
        assert after["least"] <= max(before["least"], limit), (held, limit, before, after)
        assert after["scroll"] <= before["scroll"], (held, limit, before, after)
        # And nothing in the row is cut off at its edge: the *Side views show* pair lies inside its line, its caption shortened
        # where the line is narrower than caption and pop-up together (the unfolded Duo in DejaVu Sans), never run past it.
        combo = viewer._sv.combo
        row = combo.parentWidget().parentWidget()
        right = combo.mapTo(row, combo.rect().topRight()).x()
        assert right < row.contentsRect().right() + 1, (held, right, row.contentsRect().right())
