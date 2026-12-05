"""*All* / *None* on a list of check rows is one change of the state, not one per row.

``CheckList.setAll`` ticks each row through its own ``toggled``, and the binder wrote each tick as the user's change; a
page whose write redraws (the Nanowells Layers page: ``set_layer`` saves, refreshes and redraws) drew itself once per
row on one press. ``render_check_list`` now ticks the rows inside ``Binder.batch``, which holds the writes back and
writes them when the press is done as one ``Binder.write_many`` — through the store's own ``write_many`` where it has one,
path by path where it has not — followed by one refresh. The Nanowells page through its real builder is
``tests/test_nanowell_conditions_and_layers_rows.py::test_all_or_none_on_the_layers_redraws_the_array_once``.

Name the wrong implementation that still passes: rows ticked with their signals blocked and nothing written (the
store's values are read here); a batch that writes only its last path (every path is read).
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QVBoxLayout, QWidget  # noqa: E402

KEYS = ("a", "b", "c", "d")


class _BatchingStore:
    """A store that writes several paths as one change, and counts the changes it was asked for."""

    def __init__(self, values):
        self.values = dict(values)
        self.changes: list[dict] = []

    def read(self, path):
        return self.values.get(path)

    def write(self, path, value):
        self.write_many({path: value})

    def write_many(self, values):
        self.values.update(values)
        self.changes.append(dict(values))


def _check_list(qtbot, store):
    from ui.controls import spec as k
    from ui.controls.binding import Binder
    from ui.controls.build import render_check_list
    from ui.controls.spec import ControlSpec

    specs = [ControlSpec(id=key, kind=k.CHECKBOX, label=key.upper(), place=k.data("Layers"), bind=f"l.{key}")
             for key in KEYS]
    binder = Binder(store)
    host = QWidget()
    qtbot.addWidget(host)
    QVBoxLayout(host)
    rows, _bound = render_check_list(host, specs, binder)
    host.layout().addWidget(rows)
    binder.refresh()
    refreshes = []
    binder.after_refresh(lambda: refreshes.append(1))
    return host, rows, refreshes


def test_none_then_all_are_one_write_each_through_the_store_s_write_many(qtbot):
    store = _BatchingStore({f"l.{key}": key != "d" for key in KEYS})
    _host, rows, refreshes = _check_list(qtbot, store)

    rows.none_button.click()
    assert store.changes == [{"l.a": False, "l.b": False, "l.c": False}]
    assert len(refreshes) == 1, f"None refreshed the controls {len(refreshes)} times"

    rows.all_button.click()
    assert store.changes[1:] == [{"l.a": True, "l.b": True, "l.c": True, "l.d": True}]
    assert all(row.isChecked() for row in rows.rows())

    rows.rows()[0].click()                 # one row pressed is still its own write
    assert store.changes[2:] == [{"l.a": False}]


def test_a_store_with_no_write_many_gets_every_path_and_one_refresh(qtbot):
    from ui.controls.binding import MappingStore

    store = MappingStore({f"l.{key}": True for key in KEYS})
    _host, rows, refreshes = _check_list(qtbot, store)
    rows.none_button.click()
    assert store.writes == [(f"l.{key}", False) for key in KEYS]
    assert len(refreshes) == 1, f"None refreshed the controls {len(refreshes)} times"
