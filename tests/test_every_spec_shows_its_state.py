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
from tests._repo_scan import PACKAGE_ROOTS, REPO_ROOT, parse_source, python_sources  # noqa: E402
from tests._spec_pages import SPEC_PAGES, WALK_EXEMPT  # noqa: E402
from ui.controls import spec as k  # noqa: E402


def _another_value(spec, store, tmp_path):
    """A value of *spec*'s state other than the current one that a user could choose, or ``None`` when there is
    none (a choice with one entry)."""
    current = store.read(spec.bind)
    if spec.kind in (k.CHOICE, k.SEGMENTED):
        values = [o.value for o in spec.options_for(store) if o.enabled and o.value != current]
        return values[-1] if values else None
    if spec.kind in (k.CHECKBOX, k.SWITCH):
        return not current
    if spec.kind == k.NUMBER:
        step = spec.step_for(store)
        up = (current or spec.minimum) + step
        return up if up <= spec.maximum else (current or spec.minimum) - step
    if spec.kind == k.PATH:
        return str(tmp_path) if current != str(tmp_path) else str(tmp_path.parent)
    if spec.kind == k.TEXT:
        sample = spec.extra.get("sample")
        if sample is not None:
            return sample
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
def test_every_control_shows_its_state_in_every_home(module, qtbot, tmp_path):
    build, views_of, binder_of = SPEC_PAGES[module]
    # A module's ``SPECS`` when it has one; a page that builds its specs from a function (a Datasets converter whose
    # pickers take the page's own callables) declares them by rendering them, which the binder records.
    declared = getattr(importlib.import_module(module), "SPECS", ())
    ctx = build(qtbot, tmp_path)
    binder = binder_of(ctx)
    store = binder.store
    rendered = {b.spec.id: b.spec for b in binder.controls()}
    missing = {s.id for s in declared} - set(rendered)
    assert not missing, f"specs the page declares that it never rendered: {sorted(missing)}"
    # Every spec the binder holds is walked — the module's SPECS and any the page keeps beside them.
    specs = list(rendered.values())
    walked: set[str] = set()
    offered_once: set[str] = set()      # offered on some view, though perhaps with nothing else to choose
    for view, show in views_of(ctx):
        show()
        _settle()
        findings = [f for check in lc.SPEC_CHECKS for f in check(ctx.window, binder)]
        assert not findings, (view, "as shown", [str(f) for f in findings])
        for spec in specs:
            show()              # each control from the scenario itself, not from the change the last one made
            _settle()
            homes = [b for b in binder.controls() if b.spec.id == spec.id]
            offered = [b for b in homes if b.widget.property("specWanted") and b.widget.isEnabled()]
            if not spec.valued or not offered:
                continue
            offered_once.add(spec.id)
            value = _another_value(spec, store, tmp_path)
            if value is None:
                continue
            binder.write(spec.bind, value)
            _settle()
            walked.add(spec.id)
            expected = store.read(spec.bind)
            for bound in homes:
                assert bound.adapter.shown() == expected, (view, spec.id, bound.home, bound.adapter.shown(), expected)
            findings = [f for check in lc.SPEC_CHECKS for f in check(ctx.window, binder)]
            assert not findings, (view, spec.id, [str(f) for f in findings])
    never = sorted({s.id for s in specs if s.valued} - offered_once)
    assert not never, f"no view offered these controls, so the walk measured nothing of them: {never}"
    if any(s.valued for s in specs):
        assert walked, "the walk changed no control's state at all"


def test_every_spec_module_is_walked():
    """A module that makes a ``ControlSpec`` is a converted page's: it is walked in ``tests/_spec_pages.py``, or
    exempt there with its reason. Found by the call, not by a ``SPECS`` name, so a page whose specs are built by a
    function is found too."""
    import ast

    found = set()
    for path in python_sources(roots=PACKAGE_ROOTS):
        rel = path.relative_to(REPO_ROOT)
        if rel.parts[0] == "ui" and rel.parts[1:2] == ("controls",):
            continue                    # the machinery itself
        tree = parse_source(path)
        if any(isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "ControlSpec"
               for n in ast.walk(tree)):
            found.add(".".join(rel.with_suffix("").parts))
    assert found, "the scan found no spec module at all: it is not reading what it should"
    covered = set(SPEC_PAGES) | set(WALK_EXEMPT)
    assert not set(SPEC_PAGES) & set(WALK_EXEMPT), "a module is both walked and exempt"
    assert found == covered, {"neither walked nor exempt": sorted(found - covered),
                              "listed but gone": sorted(covered - found)}
