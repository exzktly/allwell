"""Every control written as a spec shows its bound state, in every home it is rendered into, on every page.

The specs are data, so one walk covers every converted control in the app without a hand-written test per control
(``tests/_spec_pages.py`` lists the pages). For each page, in each of its views, for each control the view offers
and the user could change: its bound state is set to another value through the page's store — the path a restore,
another page or a linked plot takes — and every widget rendered from that spec, in each home, must then show what
the store reads back. The write goes through ``Binder.write``, the one write path a page's own code uses. After each change the window is measured with the spec checks
(``tests/_layout_checks.SPEC_CHECKS``): labels shown and whole, values right, greyed controls saying why.
"""

from __future__ import annotations

import importlib

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests import _layout_checks as lc  # noqa: E402
from tests._spec_pages import NOT_OFFERED_BY_THE_WALK, SPEC_PAGES  # noqa: E402
from ui.controls import spec as k  # noqa: E402


def _another_value(spec, store, tmp_path):
    """A value of *spec*'s state other than the current one that a user could choose, or ``None`` when there is
    none (a choice with one entry)."""
    current = store.read(spec.bind)
    if spec.kind in (k.CHOICE, k.SEGMENTED, k.TABS):
        values = [o.value for o in spec.options_for(store) if o.enabled and not o.separator and not o.heading and o.value != current]
        return values[-1] if values else None
    if spec.kind in (k.CHECKBOX, k.SWITCH):
        return not current
    if spec.kind == k.NUMBER:
        step = spec.step_for(store)
        low, places = spec.minimum_for(store), spec.decimals_for(store)
        up = (current or low) + step
        value = up if up <= spec.maximum else (current or low) - step
        # A value a user could choose: a spin box with two decimals offers 0.15, never 0.15000000000000002.
        return round(value, places) if places else value
    if spec.kind == k.MULTI:
        # One entry ticked, not the one ticked now: never "every entry", which a store may keep as its own state.
        values = [o.value for o in spec.options_for(store) if o.enabled and not o.heading]
        if len(values) < 2:
            return None
        return values[:1] if list(current or []) != values[:1] else values[-1:]
    if spec.kind == k.PATH:
        return str(tmp_path) if current != str(tmp_path) else str(tmp_path.parent)
    if spec.kind == k.RANGE:
        # A display range a user types: ``(low, high)`` with low below high, different from the one shown (Auto is
        # ``(None, None)``).
        return (10, 200) if tuple(current or (None, None)) != (10, 200) else (20, 300)
    if spec.kind == k.TEXT:
        sample = spec.extra.get("sample")
        if sample is not None:
            return sample
        # A colour swatch holds its colour as #rrggbb: another colour a user could pick.
        if isinstance(current, str) and len(current) == 7 and current.startswith("#"):
            return "#20a0ff" if current.lower() != "#20a0ff" else "#ff8000"
        # A field that holds a number, as a number or as its text: the next one up.
        if isinstance(current, (int, float)) and not isinstance(current, bool) and current == current:
            return type(current)(current + 1)
        try:
            return f"{float(current) + 1:g}"
        except (TypeError, ValueError):
            pass
        raise AssertionError(f"{spec.id}: a text spec holding {current!r} names a sample value (extra['sample'])")
    raise AssertionError(f"{spec.id}: no walk for a {spec.kind} yet — add one here when a page first uses it")


def _settle():
    for _ in range(3):
        QApplication.processEvents()


@pytest.mark.parametrize("module", sorted(SPEC_PAGES))
def test_every_control_shows_its_state_in_every_home(module, qtbot, tmp_path, monkeypatch):
    build, views_of, binder_of, *quiet = SPEC_PAGES[module]
    if quiet:
        quiet[0](monkeypatch)       # a page whose writes redraw a figure: the walk measures controls, not plots
    # A module's ``SPECS`` when it has one; a page that builds its specs from a function (a Datasets converter whose
    # pickers take the page's own callables) declares them by rendering them, which the binder records.
    declared = getattr(importlib.import_module(module), "SPECS", ())
    ctx = build(qtbot, tmp_path)
    binder = binder_of(ctx)
    store = binder.store
    # Every spec the binder holds is walked — the module's SPECS and any the page keeps beside them — and a spec on an
    # inspector page built when it opens (``inspector_panels.make_spec_panel``) is held only while a view has it open,
    # so what was rendered is counted over the views.
    rendered = {b.spec.id: b.spec for b in binder.controls()}
    walked: set[str] = set()
    offered_once: set[str] = set()      # offered on some view, though perhaps with nothing else to choose
    for view, show in views_of(ctx):
        show()
        _settle()
        rendered.update({b.spec.id: b.spec for b in binder.controls()})
        specs = list(rendered.values())
        findings = [f for check in lc.SPEC_CHECKS for f in check(ctx.window, binder)]
        assert not findings, (view, "as shown", [str(f) for f in findings])
        dirty = False
        for spec in specs:
            if dirty:           # each control from the scenario itself, not from the change the last one made
                show()
                _settle()
                dirty = False
            homes = [b for b in binder.controls() if b.spec.id == spec.id]
            offered = [b for b in homes if b.widget.property("specWanted") and b.widget.isEnabled()]
            if not spec.valued or not offered:
                continue
            offered_once.add(spec.id)
            value = _another_value(spec, store, tmp_path)
            if value is None:
                continue
            binder.write(spec.bind, value)
            dirty = True
            _settle()
            walked.add(spec.id)
            expected = store.read(spec.bind)
            for bound in homes:
                assert bound.adapter.shown() == expected, (view, spec.id, bound.home, bound.adapter.shown(), expected)
            findings = [f for check in lc.SPEC_CHECKS for f in check(ctx.window, binder)]
            assert not findings, (view, spec.id, [str(f) for f in findings])
    missing = {s.id for s in declared} - set(rendered)
    assert not missing, f"specs the page declares that no view rendered: {sorted(missing)}"
    exempt = set(NOT_OFFERED_BY_THE_WALK.get(module, {}))
    assert exempt <= set(rendered), f"NOT_OFFERED_BY_THE_WALK names specs the page has not: {sorted(exempt - set(rendered))}"
    never = sorted({s.id for s in rendered.values() if s.valued} - offered_once - exempt)
    assert not never, f"no view offered these controls, so the walk measured nothing of them: {never}"
    if any(s.valued for s in rendered.values()):
        assert walked, "the walk changed no control's state at all"
