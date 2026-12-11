"""The shared Z view on ``ImageViewState``: opens as measured, session-only, heard by listeners, never by a plot."""

from __future__ import annotations

import logging
import types

import pytest

from review.core.image_view_state import ImageViewState
from review.domain.z_view import ZView


def test_the_view_opens_as_measured():
    assert ImageViewState().z_view == ZView.MEASURED


def test_reset_returns_to_as_measured():
    st = ImageViewState()
    st.set_z_view(ZView("plane", 3))
    assert st.z_view == ZView("plane", 3)
    st.reset_for_new_dataset()
    assert st.z_view == ZView("measured")


def test_a_listener_registered_before_a_reset_still_hears_after_it():
    st = ImageViewState()
    heard: list[ZView] = []
    st.add_z_view_listener(heard.append)
    st.set_z_view(ZView("max"))
    st.reset_for_new_dataset()
    st.set_z_view(ZView("plane", 5))
    assert heard == [ZView("max"), ZView("plane", 5)]


def test_a_listener_hears_a_change_once_and_not_a_repeat():
    st = ImageViewState()
    heard: list[ZView] = []
    st.add_z_view_listener(heard.append)
    st.set_z_view(ZView("plane", 2))
    st.set_z_view(ZView("plane", 2))
    assert heard == [ZView("plane", 2)]
    # Back to the default is a change too, and a different plane is not a repeat.
    st.set_z_view(ZView("plane", 3))
    st.set_z_view(ZView.MEASURED)
    assert heard == [ZView("plane", 2), ZView("plane", 3), ZView("measured")]


def test_a_failing_listener_does_not_stop_the_others(caplog):
    st = ImageViewState()
    later: list[ZView] = []

    def boom(_view):
        raise RuntimeError("viewer is gone")

    st.add_z_view_listener(boom)
    st.add_z_view_listener(later.append)
    with caplog.at_level(logging.DEBUG):
        st.set_z_view(ZView("mean"))
    assert later == [ZView("mean")]
    assert st.z_view == ZView("mean")
    assert any("viewer is gone" in (r.exc_text or "") or (r.exc_info and "viewer is gone" in str(r.exc_info[1]))
               for r in caplog.records), "the listener's failure was not logged"


def test_the_listeners_are_not_part_of_the_state():
    a, b = ImageViewState(), ImageViewState()
    a.add_z_view_listener(lambda _v: None)
    assert a == b
    assert "listener" not in repr(a)


def test_a_step_dirties_no_plot(monkeypatch):
    """Ten Z steps mark no plot scope dirty and emit no bus signal: no plot reads the Z view."""
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QObject

    from review.core import redraw_coordinator
    from review.core.event_bus import EventBus
    from review.domain import fold_change_scopes

    redraws: list[object] = []
    monkeypatch.setattr(fold_change_scopes, "redraw_scopes_or_defer", lambda app, **kw: redraws.append(app))

    owner = QObject()
    bus = EventBus()
    redraw_coordinator.RedrawCoordinator(owner, bus)
    emitted: list[str] = []
    for name in ("channel_changed", "selection_changed", "dataset_loaded", "plot_options_changed",
                 "focused_cell_changed"):
        getattr(bus, name).connect(lambda *_a, _n=name: emitted.append(_n))

    st = ImageViewState()
    for i in range(10):
        st.set_z_view(ZView("plane", i))

    assert st.z_view == ZView("plane", 9)
    assert redraws == []
    assert emitted == []
    # The control: the same coordinator does redraw when the bus is told a plot option changed.
    bus.plot_options_changed.emit(None)
    assert len(redraws) == 1


def _walk(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _walk(v)
    elif isinstance(obj, (list, tuple, set)):
        for v in obj:
            yield from _walk(v)
    else:
        yield str(obj)


def test_the_view_is_never_saved():
    from review.core.app_state import AppState
    from review.persistence import view_state

    state = AppState()
    state.image_view.set_z_view(ZView("plane", 3))
    ctx = types.SimpleNamespace(
        state=state,
        runtime=types.SimpleNamespace(view_state=types.SimpleNamespace(
            absent_wells=set(), absent_solo=set(), pending={})),
        features=types.SimpleNamespace(with_hook=lambda _h: []),
    )
    snap = view_state.snapshot(ctx)
    assert snap["schema_version"] == view_state.SCHEMA_VERSION  # the real snapshot ran
    words = list(_walk(snap))
    for needle in ("z_view", "plane", "ZView", "plane_index"):
        assert not any(needle.lower() in w.lower() for w in words), f"{needle!r} reached the saved view"


def test_the_persistence_modules_never_name_the_view():
    from pathlib import Path

    persistence = Path(__file__).resolve().parent.parent / "review" / "persistence"
    offenders = [p.name for p in persistence.glob("*.py")
                 if "z_view" in p.read_text() or "ZView" in p.read_text()]
    assert offenders == []
