"""The phone Controls sheet is a home of every band control rendered from a spec (tracker M6): each one the sheet builds
again shows the state the band's own shows.

Every page of ``tests/_spec_pages.py`` is built through its real builder and its first view shown; each of its control
bands is then laid out as the sheet lays it out — a form in a page of its own, with ``ui.controls.sheet.
rebuild_for_sheet`` building the band's spec controls again on the page's binder — and every copy is walked: a
different value is written to its state, and the copy must show it. A sheet whose copies were built off the binder, or
read the state once, shows the value the page opened with. ``tests/test_every_spec_shows_its_state.py`` walks the
band and inspector homes; this walks the third.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QWidget  # noqa: E402

from tests._spec_pages import SPEC_PAGES  # noqa: E402
from tests.test_every_spec_shows_its_state import _another_value, _settle  # noqa: E402
from ui.controls.build import _WidgetAdapter  # noqa: E402
from ui.controls.sheet import _REBUILT, _band_record, rebuild_for_sheet  # noqa: E402
from widgets.control_band import ControlBand  # noqa: E402


@pytest.mark.parametrize("module", sorted(SPEC_PAGES))
def test_every_copy_the_sheet_builds_shows_the_state(module, qtbot, tmp_path, monkeypatch):
    build, views_of, binder_of, *quiet = SPEC_PAGES[module]
    if quiet:
        quiet[0](monkeypatch)
    ctx = build(qtbot, tmp_path)
    binder = binder_of(ctx)
    store = binder.store
    views = list(views_of(ctx))
    views[0][1]()
    _settle()
    window = ctx.window if isinstance(ctx.window, QWidget) else None
    bands = [b for b in (window.findChildren(ControlBand) if window is not None else []) if b.form() is None]
    walked = 0
    for band in bands:
        # The band's own items the sheet builds again — each a spec control of a kind it rebuilds, bound on its binder:
        # a copy of each, and of nothing else, is expected in the form.
        items = [band._scope.itemAt(i).widget() for i in range(band._scope.count())]
        items += [band._actions.itemAt(i).widget() for i in range(band._actions.count())]
        records = [_band_record(w) for w in items if w is not None]
        expected = sorted(r.spec.id for r in records
                          if r is not None and r.binder is binder and r.spec.kind in _REBUILT
                          and not isinstance(r.adapter, _WidgetAdapter))
        originals = {id(b.widget) for b in binder.controls()}       # the page's own controls, parked or moved
        page = QWidget()
        band.setForm(True, label_width=100, row_height=30, gap=4, rebuild=rebuild_for_sheet, host=page)
        try:
            _settle()
            copies = [b for b in binder.controls() if page.isAncestorOf(b.widget) and id(b.widget) not in originals]
            assert sorted(c.spec.id for c in copies) == expected, (module, sorted(c.spec.id for c in copies), expected)
            for copy in copies:
                spec = copy.spec
                if not spec.valued or not copy.widget.isEnabled():
                    continue
                value = _another_value(spec, store, tmp_path)
                if value is None:
                    continue
                binder.write(spec.bind, value)
                _settle()
                assert copy.adapter.shown() == store.read(spec.bind), (module, spec.id, copy.adapter.shown())
                walked += 1
        finally:
            band.setForm(False)
            page.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if not walked:
        pytest.skip("no band control of this page is a spec the sheet builds again")
