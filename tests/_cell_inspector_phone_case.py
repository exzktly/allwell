"""Run by ``tests/test_cell_inspector_phone.py`` in a process of its own: the real window on one screen of
``tests._screens.SCREENS`` (``python -m tests._cell_inspector_phone_case <screen> <dir>``), the ``tracked-volume`` dataset
loaded, the Cell Inspector opened on a cell through its service as the Scatter popup's button opens it, and the window
measured with the every-page checks (``tests._layout_checks.check_window``). Prints one JSON object. The case opens no
modal dialog; it writes its dataset under *dir*, which the test owns."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path


def _off_figure(fig, canvas) -> list[str]:
    canvas.draw()
    r = canvas.get_renderer()
    from matplotlib.text import Text

    w, h = fig.bbox.width, fig.bbox.height
    out = []
    for t in fig.findobj(Text):
        if not t.get_text() or not t.get_visible():
            continue
        e = t.get_window_extent(r)
        if e.x0 < -1 or e.y0 < -1 or e.x1 > w + 1 or e.y1 > h + 1:
            out.append(f"{t.get_text()!r} at y {e.y0:.0f}..{e.y1:.0f}, x {e.x0:.0f}..{e.x1:.0f} of {w:.0f} x {h:.0f}")
    return out


def main() -> None:
    from PySide6.QtWidgets import QApplication

    from review.core import inspector_service as svc
    from review.core.focus_state import FocusedCell
    from review.data.data_loading import get_rows
    from tests._layout_checks import check_window
    from tests._page_datasets import build
    from tests._page_render_case import start_window
    from tests._screens import SCREENS, FakeScreen, is_phone, place, pump

    screen, root = sys.argv[1], Path(sys.argv[2])
    qapp = QApplication.instance() or QApplication([])
    rect = SCREENS[screen]
    out: dict[str, object] = {"screen": screen}
    with FakeScreen(rect):
        data, wells = build("tracked-volume", root)
        win = start_window(qapp)
        win.show()
        pump(qapp)
        win._review._load_path(data)
        pump(qapp, 60, 400)
        win._review._set_selected_wells(set(wells), commit=True)
        pump(qapp, 40, 400)
        shell = win._phone if is_phone(screen) else None
        if shell is not None:
            shell.desk_button.click()
            pump(qapp, 60, 300)
        place(win, rect, qapp)
        ctx = win._review._ctx
        well = sorted(wells)[0]
        row = get_rows(ctx, well).iloc[0]
        cell = FocusedCell(well=well, fov=str(row["fov"]), tp=str(row["timepoint"]), nucleus_id=int(row["nucleus_id"]))
        out["opened"] = bool(ctx.features.query("cell_inspector.open", ctx, cell, default=False))
        card = ctx.widgets.get("_cell_inspector_card")
        t0 = time.time()
        while card._drawn is None and time.time() - t0 < 60:
            pump(qapp, 5, 50)
        pump(qapp, 20, 300)
        if shell is not None:
            shell._sweep(force=False)
            pump(qapp, 10, 100)
        out["drawn"] = card._drawn is not None
        out["on_detail"] = svc.inspector(ctx).tabWidget("detail") is card
        out["buttons_only"] = card._buttons_only
        out["inner_scroll_max"] = card.scroll.verticalScrollBar().maximum()
        glyphs = (card.left_btn, card.right_btn, card.prev_btn, card.next_btn)
        out["glyph_widths"] = [b.width() for b in glyphs if b.isVisible()]
        out["findings"] = [str(f) for f in check_window(win, shell)]
        out["off_figure"] = _off_figure(card.figure, card.canvas)
    print(json.dumps(out))


if __name__ == "__main__":
    import os
    import traceback

    try:
        main()
    except BaseException:                       # the app's exception hook would keep the process alive: say so and leave
        print(json.dumps({"error": traceback.format_exc()}))
        sys.stdout.flush()
        os._exit(1)
    sys.stdout.flush()
    os._exit(0)
