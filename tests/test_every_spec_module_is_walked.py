"""Every module that makes a control spec is walked by ``tests/test_every_spec_shows_its_state.py`` (through
``tests/_spec_pages.py``), or exempt there with its reason.

A guard over the whole tree, so it lives in the fast lane on its own; the walk itself builds pages (Nanowells among
them) and runs in the nanowell-features lane.
"""

from __future__ import annotations

from tests._repo_scan import PACKAGE_ROOTS, REPO_ROOT, parse_source, python_sources
from tests._spec_pages import SPEC_PAGES, WALK_EXEMPT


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
