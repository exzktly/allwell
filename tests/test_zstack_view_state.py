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


# ── guards: where the view must never be saved, and what a Z step must never trigger ──────────

import ast  # noqa: E402
import dataclasses  # noqa: E402

from tests import _repo_scan  # noqa: E402


def _names_the_view(tree: ast.AST) -> list[int]:
    """Lines that read ``.z_view`` off anything or name ``ZView`` / ``review.domain.z_view``."""
    hits: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ("z_view", "ZView"):
            hits.append(node.lineno)
        elif isinstance(node, ast.Name) and node.id == "ZView":
            hits.append(node.lineno)
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").endswith("z_view") or any(a.name in ("ZView", "z_view") for a in node.names):
                hits.append(node.lineno)
        elif isinstance(node, ast.Import):
            if any(a.name.endswith("z_view") for a in node.names):
                hits.append(node.lineno)
    return hits


def _saving_modules():
    root = _repo_scan.REPO_ROOT / "review"
    return sorted(set((root / "persistence").glob("*.py")) | set(root.rglob("view_state_io.py")))


def test_no_saving_module_names_the_z_view():
    """Every module that writes view state: the persistence blocks and each feature's ``view_state_io`` hook."""
    files = _saving_modules()
    assert any(p.name == "view_state_io.py" for p in files) and any(p.parent.name == "persistence" for p in files)
    found = {_repo_scan.rel(p): _names_the_view(_repo_scan.parse_source(p)) for p in files}
    offenders = {k: v for k, v in found.items() if v}
    assert offenders == {}, f"a saving module names the session-only Z view: {offenders}"


def test_the_saving_guard_bites():
    bad = "def snapshot(ctx):\n    return {'shared_z': ctx.state.image_view.z_view.kind}\n"
    bad_import = "from review.domain.z_view import ZView\n"
    clean = "def snapshot(ctx):\n    return {'lut': ctx.state.image_view.lut_by_channel}\n"
    assert _names_the_view(ast.parse(bad)) == [2]
    assert _names_the_view(ast.parse(bad_import)) == [1]
    assert _names_the_view(ast.parse(clean)) == []


def test_the_view_state_slice_holds_only_its_four_fields():
    """A bus or a ctx cannot be attached to the slice as a field."""
    assert [f.name for f in dataclasses.fields(ImageViewState)] == [
        "lut_by_channel", "tint_by_channel", "z_view", "_z_view_listeners"]


def _announces_a_plot_change(tree: ast.AST) -> list[int]:
    """Lines naming ``plot_options_changed`` or ``redraw_scopes_or_defer`` (an emit, a connect, a call)."""
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "plot_options_changed":
            hits.append(node.lineno)
        elif isinstance(node, (ast.Name, ast.Attribute)) and getattr(
                node, "id", getattr(node, "attr", "")) == "redraw_scopes_or_defer":
            hits.append(node.lineno)
        elif isinstance(node, ast.Constant) and node.value == "plot_options_changed":
            hits.append(node.lineno)
    return hits


def _step_sites(tree: ast.AST) -> list[tuple[str, list[int]]]:
    """Each function that calls ``set_z_view`` (or is it), with the plot-redraw lines inside it."""
    out = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        calls = any(isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) == "set_z_view"
                    for n in ast.walk(fn))
        if calls or fn.name == "set_z_view":
            hits = _announces_a_plot_change(fn)
            if hits:
                out.append((fn.name, hits))
    return out


def test_no_z_step_announces_a_plot_change():
    """Neither ``set_z_view`` nor any function that calls it emits ``plot_options_changed`` or redraws scopes."""
    offenders = {}
    for path, tree in _repo_scan.parsed_sources():
        found = _step_sites(tree)
        if found:
            offenders[_repo_scan.rel(path)] = found
    assert offenders == {}
    state_src = _repo_scan.parse_source(_repo_scan.REPO_ROOT / "review" / "core" / "image_view_state.py")
    assert _announces_a_plot_change(state_src) == [], "the view slice names the plot redraw path"


def test_the_step_guard_bites():
    emits = ("class S:\n    def set_z_view(self, v):\n        self.z_view = v\n"
             "        getattr(self, 'bus', None).plot_options_changed.emit(None)\n")
    caller = "def on_key(ctx):\n    ctx.state.image_view.set_z_view(1)\n    redraw_scopes_or_defer(ctx)\n"
    clean = "def on_key(ctx):\n    ctx.state.image_view.set_z_view(1)\n    refresh()\n"
    assert _step_sites(ast.parse(emits)) == [("set_z_view", [4])]
    assert _step_sites(ast.parse(caller)) == [("on_key", [3])]
    assert _step_sites(ast.parse(clean)) == []
