"""Every page that has a band ends it in one tab group: Data | Appearance | Detail | Share.

No kind of control had a fixed place; every band now ends in the same group, from one factory
(``review/core/band_fixed_actions.finish_band``): the inspector's three tabs as one connected button, with the page's
Share menu at its end (a disabled one where a page has nothing to share), and a tab the page has nothing for greyed.

Two halves, because neither covers the other:

* **Declared.** Every function that creates a band, or claims a slot of the
  Plotting page's shared band, also calls ``finish_band``. Stated against the
  source and against the feature registry, so a new Plotting leaf is covered
  by being declared (CLAUDE.md §3, *A new tab is not one edit*).
* **Measured.** Pages are built through their real builders and the group the
  row actually ends in is read off the band.
"""

from __future__ import annotations

import ast

import pytest
from review.core import band_fixed_actions as fixed
from tests import _surface_guards as scan

#: Functions that create a band and do not finish it, with the reason.
NOT_A_PAGE_BAND: dict[tuple[str, str], str] = {
    ("review/core/ui_helpers.py", "plotting_band_slot"):
        "kept: the helper that hands a Plotting leaf its slot (and builds a "
        "free-standing band for a leaf built alone); the leaf finishes the slot",
    ("review/core/centre_view.py", "build_centre._build_plotting"):
        "kept: builds the Plotting page's shared band; each leaf finishes its "
        "own slot of it, so the band itself owns none of the three",
}


def band_builders(trees) -> list[tuple[str, str, int, bool]]:
    """``(file, function, line, finishes)`` for every function that makes a
    ``ControlBand`` or claims a Plotting slot."""
    out = []
    for rel, tree in trees:
        if rel.startswith("widgets/"):
            continue

        class V(scan._Scopes):
            def _scoped(self, node):
                if not isinstance(node, ast.ClassDef):
                    calls = [n for n in ast.walk(node) if isinstance(n, ast.Call)]
                    own = [c for c in calls if scan._callee(c) in ("ControlBand", "plotting_band_slot")
                           and self._innermost(node, c)]
                    if own:
                        finishes = any(scan._callee(c) == "finish_band" for c in calls)
                        out.append((rel, ".".join([*self.stack, node.name]), own[0].lineno, finishes))
                super()._scoped(node)

            @staticmethod
            def _innermost(fn, call) -> bool:
                """Whether *call* is in *fn* itself rather than a function nested in it."""
                for inner in ast.walk(fn):
                    if inner is not fn and isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if any(c is call for c in ast.walk(inner)):
                            return False
                return True

            visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _scoped
        V().visit(tree)
    return out


def unfinished(trees=None, roster=None) -> list[str]:
    trees = scan.app_trees() if trees is None else trees
    roster = NOT_A_PAGE_BAND if roster is None else roster
    return [f"{f}:{line} {fn}()" for f, fn, line, done in band_builders(trees)
            if not done and (f, fn) not in roster]


def test_every_function_that_builds_a_band_finishes_it():
    found = unfinished()
    assert not found, (
        "a band is built here and never finished: call "
        "review.core.band_fixed_actions.finish_band(band) once the page has added its "
        "actions, so the row ends in the tab group Data · Appearance · Detail · Share:\n  " + "\n  ".join(found))


def test_the_roster_describes_only_real_band_builders():
    live = {(f, fn) for f, fn, _l, _d in band_builders(scan.app_trees())}
    gone = [f"{f} {fn}()" for (f, fn) in sorted(NOT_A_PAGE_BAND) if (f, fn) not in live]
    assert not gone, "these NOT_A_PAGE_BAND entries no longer match a band builder:\n  " + "\n  ".join(gone)


def test_every_plotting_leaf_the_registry_lists_finishes_a_slot():
    """A leaf joins this by being declared in the registry: its feature
    package must hold a function that claims a Plotting slot and finishes it."""
    from review.features.registry import build_feature_registry
    finished = {f for f, _fn, _l, done in band_builders(scan.app_trees()) if done}
    packages = {f.split("/")[2] for f in finished if f.startswith("review/features/")}
    package_of = {"Heat Map": "heatmap", "Bar Plots": "barplot", "Line Graphs": "lineplot",
                  "Response Curves": "response", "Scatter Plot": "scatter",
                  "Distribution": "distribution"}
    leaves = build_feature_registry().sub_leaves("Plotting")
    assert set(leaves) == set(package_of), "a Plotting leaf was added: name its package here"
    missing = [leaf for leaf in leaves if package_of[leaf] not in packages]
    assert not missing, f"these Plotting leaves finish no band slot: {missing}"


# ── measured ──────────────────────────────────────────────────────────────────

#: Pages built here through the registry's builder, with which of the group's tabs each has something for
#: (Data, Appearance, Detail) — nothing is picked, so no Detail — and whether its Share is a working menu. Data is every
#: page's: at the desk its band is the Data tab while the inspector is open (``desk_data_band``).
from tests._track_build import keep  # noqa: E402

PAGES = {
    "Bar Plots": ((True, True, False), True),
    "Line Graphs": ((True, True, False), True),
    "Response Curves": ((True, True, False), True),
    "Heat Map": ((True, True, False), True),
    "Distribution": ((True, True, False), True),
    "Multivariate": ((True, True, False), True),
    "Spatial": ((True, True, False), True),
    "Tracking": ((True, True, False), True),
    "Nanowells": ((True, True, False), True),
}

# A build that deleted the Tracking feature has no such page (row J14).
PAGES = keep(PAGES, tracking=lambda name: name == "Tracking")


@pytest.mark.parametrize("name", sorted(PAGES))
def test_the_row_ends_in_the_tab_group_with_share_at_its_end(name, qtbot, mini_dataset):
    """Wrong implementations: a page that never calls the factory (its row ends in whatever it added last, and
    its Display and Style buttons still stand in it), a factory that leaves Share outside the group, a tab the page
    has nothing for left pressable, or a Share placeholder left enabled."""
    from review.core import inspector_service
    from tests._minimal_shell import build_page
    ctx, _window, _frame, bands = build_page(qtbot, name, mini_dataset)
    assert bands, f"{name} built no band"
    # The row, as the page shows it with the inspector closed: at the desk the inspector opens by default and holds
    # the group in its cap and the rest of the band as its Data tab.
    inspector_service.close(ctx)
    band = bands[0]
    group = fixed.group_of(band)
    assert group is not None, f"{name}'s band has no tab group"
    shown = [w for w in band.actions() if not w.isHidden()]
    assert shown[-1] is group, "the row does not end in the tab group"
    assert not any(fixed.role_of(w) in ("appearance", "style", "share") for w in shown), \
        "a page's display, style or share button still stands in the row"
    assert [group.segment(k).text() for k in group.keys()] == ["Data", "Appearance", "Detail"]
    shares = [w for w in group.trailing() if not w.isHidden()]
    assert [fixed.role_of(w) for w in shares] == ["share"]
    tabs, share_works = PAGES[name]
    assert tuple(group.segment(k).isEnabled() for k in group.keys()) == tabs
    for k, on in zip(group.keys(), tabs):
        tip = group.segment(k).toolTip()
        why = "Nothing on this page opens in Detail." if k == "detail" else f"This page has no {k.title()} settings."
        assert (tip == why) != on, f"{name}: the {k} tab's tooltip does not say why it is greyed: {tip!r}"
    assert shares[0].isEnabled() == share_works and bool(shares[0].property(fixed.PLACEHOLDER_PROPERTY)) != share_works
    assert group.current() is None, "a segment is lit while the inspector is closed"
