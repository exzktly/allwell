"""A press flushes a text field only when its text differs from what the state shows.

``Binder.flush_text`` (run before every ACTION and page-row press) once compared values: a blank Heat Map limit reads
back as ``nan`` (``limit_from_text``) against a state of ``None`` — or ``nan``, which is not equal to itself — so every
press anywhere on the page wrote the blank limit into the state, saved the Heat Map's settings and redrew it. The
every-page render test then found the limit fields showing ``nan`` over a state of ``nan`` on every phone tour.

Name the wrong implementation that still passes: one that skips ``None`` only (the ``nan`` state is read here too),
and one that never flushes (the typed case is asserted beside them).
"""

from __future__ import annotations

import math

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QVBoxLayout, QWidget  # noqa: E402

from review.features.heatmap.controls import limit_from_text, limit_text  # noqa: E402


def _page(qtbot, stored):
    from ui.controls import spec as k
    from ui.controls.binding import Binder, MappingStore
    from ui.controls.build import ColumnRows, render_rows
    from ui.controls.spec import ControlSpec

    store = MappingStore({"h.vmin": stored})
    binder = Binder(store)
    host = QWidget()
    qtbot.addWidget(host)
    rows = ColumnRows(host, QVBoxLayout(host))
    spec = ControlSpec(id="vmin", kind=k.TEXT, label="vmin", place=k.appearance("Colour"), bind="h.vmin",
                       to_text=limit_text, from_text=limit_from_text)
    bound = render_rows(rows, [spec], binder)
    binder.refresh()
    store.writes.clear()
    return store, binder, bound, host


@pytest.mark.parametrize("stored", [None, float("nan")], ids=["none", "nan"])
def test_a_blank_limit_is_not_written_by_a_press(qtbot, stored):
    store, binder, _bound, host = _page(qtbot, stored)
    assert [b.spec.id for b in binder.controls()] == ["vmin"]
    assert binder.flush_text() is False
    assert store.writes == [], f"a press wrote the blank limit over {stored!r}: {store.writes}"


def test_a_typed_limit_is_still_written_by_a_press(qtbot):
    from PySide6.QtWidgets import QLineEdit

    store, binder, bound, host = _page(qtbot, None)
    edit = bound["vmin"].widget
    assert isinstance(edit, QLineEdit)
    edit.setText("2.5")
    edit.setModified(True)
    assert binder.flush_text() is True
    assert store.values["h.vmin"] == 2.5 and not math.isnan(store.values["h.vmin"])
