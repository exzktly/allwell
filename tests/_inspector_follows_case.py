"""Run by ``tests/test_the_inspector_follows_to_a_page_built_on_its_visit.py`` in a process of its own: the real window,
on a desk-sized screen, a dataset loaded, walked through the rail as a user (and the every-page tour) walks it.
Prints one JSON object: for each section visited, whether the inspector is open and which tabs it has. Writes its
dataset under the directory given as its one argument, which the test owns and removes."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def main() -> None:
    from PySide6.QtWidgets import QApplication

    from review.core import inspector_service as svc
    from tests._page_datasets import build
    from tests._page_render_case import start_window
    from tests._screens import SCREENS, FakeScreen, place, pump

    qapp = QApplication.instance() or QApplication([])
    rect = SCREENS["desk"]
    out: dict[str, object] = {}
    with FakeScreen(rect):
        data, wells = build("mini", Path(sys.argv[1]))
        win = start_window(qapp)
        win.show()
        pump(qapp)
        review = win._review
        review._load_path(data)
        pump(qapp, 60, 400)
        review._set_selected_wells(set(wells), commit=True)
        pump(qapp, 40, 400)
        place(win, rect, qapp)
        ctx = review._ctx
        nav = review._section_nav
        out["pending_before"] = sorted(getattr(review, "_centre_pending_builders", {}))

        def visit(key: str) -> None:
            nav.setCurrentKey(key)
            pump(qapp, 20, 250)
            insp = svc.inspector(ctx)
            out[key] = {"open": svc.is_open(ctx),
                        "tabs": [k for k, _t in svc.TABS if insp.isTabEnabled(k)]}

        visit("Plotting")
        # The band's help lines as build_centre lays them out (U24): one a line, not side by side.
        out["notes_layout"] = type(ctx.widgets.get("_plotting_notes").layout()).__name__
        out["opened_on_plotting"] = svc.open_tab(ctx, "appearance")
        pump(qapp, 10, 100)
        out["open_after_opening"] = svc.is_open(ctx)
        for key in ("Statistics", "Multivariate", "Spatial", "Image Browser"):
            visit(key)
        bar = review._page_tabs_bar_by_name.get("Image Browser")
        for i in range(bar.count() if bar is not None else 0):
            bar.setCurrentIndex(i)
            pump(qapp, 20, 250)
            insp = svc.inspector(ctx)
            out[f"Image Browser/{bar.tabText(i)}"] = {"open": svc.is_open(ctx),
                                                     "tabs": [k for k, _t in svc.TABS if insp.isTabEnabled(k)]}
        svc.close(ctx)
        visit("smFISH")
    print(json.dumps(out), flush=True)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
