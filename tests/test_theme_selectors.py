"""Guardrail: no widget is given a style hook that nothing styles.

Two hooks carry the app's styling vocabulary:

* ``setObjectName("X")`` — matched by a ``#X`` selector.
* ``setProperty("variant", "y")`` — matched by a ``[variant="y"]`` selector.

Both are silent when they miss. A label named ``Muted`` whose selector does not
exist renders at full primary emphasis and looks deliberate; a button given
``variant="primary"`` with no rule renders as a plain default button. Before this
test existed, ``Muted`` had 89 call sites and no rule, and only one of eight
``variant`` values resolved — so the app's secondary text tier and its primary
buttons did not exist on screen at all.

A name is considered styled if it appears either in ``theme.qss()`` (app-wide) or
in a stylesheet string inside the same module (widgets that style themselves).
The remainder are listed in ``UNSTYLED_NAMES`` below: those are structural
markers used for lookup and layout rather than appearance. The list only ever
shrinks — adding to it means adding a hook that does nothing, which is the bug
this test exists to prevent.
"""

import ast
from functools import lru_cache
from pathlib import Path

from tests._repo_scan import parse_source, parsed_sources, rel

REPO_ROOT = Path(__file__).resolve().parent.parent
ROOTS = [
    REPO_ROOT / "review",
    REPO_ROOT / "widgets",
    REPO_ROOT / "allwell.py",
    # Analyze's run dashboard, a PlateProgress subclass whose object names are styled with the widgets'.
    REPO_ROOT / "analyze" / "run_dashboard.py",
]

#: Object names that are deliberately style-free. Each is a handle the code
#: looks up or reasons about, not a request for appearance. Do not add to this
#: list to silence a failure — either write the rule or drop the name.
UNSTYLED_NAMES = frozenset({
    # Data-gating marker: ui_helpers._DATA_GATED_OBJECT_NAMES walks the widget
    # tree for this to disable controls while no dataset is loaded. Giving it a
    # rule would turn behaviour-neutral markup into styling.
    "TabCtrl",
    # Structural handles used by findChild / split view / view-state restore.
    "CentralHost", "CentreSplit", "CentreTabs", "PlotEmptyStateStack",
    # The shell band's slot for the current page's tab strip: a QStackedWidget
    # that only swaps which bar is shown. The bars carry their own styled names.
    "PageTabsHost",
    # One Plotting sub-tab's claim on the shared control band: a child of the
    # band that is never put in a layout, so it is never shown and never
    # painted. It exists to own the widgets a sub-tab parents to it and to
    # remember which of the band's items are that sub-tab's.
    "ControlBandSlot",
    "PlotGroupsDrawer", "PlotToolbar", "Sidebar", "VersionPill",
    # Widget-internal handles; these widgets paint themselves in code rather
    # than through a stylesheet string the scan can see.
    "MultiSelectButton", "MultiSelectButtonFace", "MultiSelectWindow", "HueStrip", "SvSquare",
    "KbdHintWrap", "PlateProgress", "PlotCardThemeToggle", "RailNavRowGlyph",
    "RowEditor", "RunDashboard", "SavedSelectionsList",
    # Per-feature handles read back by their controllers.
    "MvFeatureList", "StatsGroupCard",
    # Found by name in application code: Home's Quick Replicates field pairs
    # (home/groups/tab_view.py), the run rail's stage headings
    # (widgets/plate_progress.py), and the Nanowells display-range button, which
    # the page's same-button check reads.
    "QuickReplicatesField", "StageRailHead", "_nw_display_range_btn",
    # Found by name in the tests that drive these widgets: each test reaches its
    # widget through the name rather than through a private attribute.
    "ImageTableChannelPage", "ImageTableControls", "ImageTableColourKey", "ReviewImageRange",
    "fcPairValue", "fcPairVariable", "fcPairByVariable", "FoldChangePairsRow", "ITBLutCentre",
    "barRelValue", "barRelVariable",
    # Deliberately rule-free: tests/test_segmented_control_is_styled.py holds
    # that naming the inspector's tab strip changes nothing it draws.
    "InspectorTabs",
    # Painted in code (paintEvent), like the widget-internal handles above.
    "ColorButton", "ColorMark", "RowDot", "NoticeBadge",
    # Named in the phone layout snapshot's widget paths
    # (tests/fixtures/phone_snapshot_baseline.json): the name is how the
    # snapshot tells the widget from its siblings.
    "CardBody", "FormGrid", "PlateLegendChips", "SampleMapScroll", "TriageTable",
})


def _py_files():
    for root in ROOTS:
        if root.is_file():
            yield root
        else:
            yield from sorted(root.rglob("*.py"))


def _string_literals(tree):
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }


def _hooks(tree):
    """Yield ``(selector, name)`` for every literal style hook in *tree*."""
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        args = node.args
        if (node.func.attr == "setObjectName" and args
                and isinstance(args[0], ast.Constant)
                and isinstance(args[0].value, str)):
            yield f"#{args[0].value}", args[0].value
        if (node.func.attr == "setProperty" and len(args) == 2
                and isinstance(args[0], ast.Constant) and args[0].value == "variant"
                and isinstance(args[1], ast.Constant)
                and isinstance(args[1].value, str)):
            yield f'variant="{args[1].value}"', args[1].value


def _generated_names(tree):
    """Names handed to a ``theme`` QSS generator, which styles them at runtime.

    A rule can reach Qt without its selector ever appearing as text beside the
    widget: ``theme.link_row_qss("EmptyStateEntry")`` returns the four rules for
    that name, so the module's source carries the *name* and never the
    ``#name`` selector this scan looks for. Text-matching alone therefore
    reports a hook as unstyled when it is styled — and the fix for that must not
    be to exempt the name, which would stop anyone noticing if the rule really
    did go away.

    Keyed on the shape rather than on one function: a call into ``theme`` whose
    single string argument is the hook's own name is a generator being asked to
    style it. What actually reaches Qt is asserted separately, by
    ``tests/test_theme_roles_render.py``, which renders both sheets.
    """
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if getattr(node.func.value, "id", None) not in {"theme", "_theme"}:
            continue
        if not node.func.attr.endswith("qss"):
            continue
        if (len(node.args) == 1 and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            yield node.args[0].value



def _import_every_pane_sheet() -> None:
    """Add every page's rules to the application sheet, as the shell does before it applies it.

    A page adds its rules to ``theme.qss()`` only when its sheet module is imported (``ui/`` may not import a pane),
    so without this the sheet holds only the pages this process happened to import already — in a lane, whatever
    earlier files on the same worker loaded — and the guard's answer depended on test order. The shell calls
    ``review.register_pane_sheets()`` first (``allwell.AllWellApp._apply_stylesheet``); the guard calls the same."""
    from review import register_pane_sheets

    register_pane_sheets()


@lru_cache(maxsize=1)
def _offenders() -> tuple[str, ...]:
    from ui import theme
    _import_every_pane_sheet()
    # The phone's touch sheet too: it is part of the application sheet whenever phone layout is on, and a rule there
    # (``QCheckBox#CheckRow::indicator``, the touch-sized box of a check row) styles its hook as truly as one at the desk.
    qss = theme.qss() + theme._touch_qss(1.0)
    out = []
    for path in _py_files():
        tree = parse_source(path)
        local = _string_literals(tree)
        generated = set(_generated_names(tree))
        for selector, name in sorted(set(_hooks(tree))):
            if name in UNSTYLED_NAMES:
                continue
            if selector in qss:
                continue
            if any(selector in text for text in local):
                continue  # styled by a stylesheet in its own module
            if name in generated:
                continue  # styled by a theme QSS generator in its own module
            out.append(f"{path.relative_to(REPO_ROOT)}: {selector}")
    return tuple(out)


def test_every_style_hook_resolves():
    offenders = sorted(_offenders())
    assert not offenders, (
        "These widgets are given a style hook that no stylesheet matches, so the "
        "hook does nothing:\n  " + "\n  ".join(offenders)
        + "\n\nWrite the rule in theme.qss(), style it locally in the same module, "
          "or drop the name. Add to UNSTYLED_NAMES only for handles that are "
          "deliberately style-free (lookup markers), and say why."
    )


def test_unstyled_allowlist_only_shrinks():
    """Every allowlisted name must still be in use — no stale entries."""
    in_use = set()
    for path in _py_files():
        tree = parse_source(path)
        in_use.update(name for _selector, name in _hooks(tree))
    stale = sorted(UNSTYLED_NAMES - in_use)
    assert not stale, (
        f"UNSTYLED_NAMES lists names nothing sets any more: {stale}. "
        "Remove them — the list is a ratchet and only shrinks."
    )


def test_no_widget_is_given_a_role_property_nothing_reads():
    """No stylesheet rule and no code reads a ``role`` dynamic property. The inspector's crumb and title carried one,
    styled nothing, and drew as one heading wrapped onto two lines (design tracker P24)."""
    sites = []
    for path, tree in parsed_sources():
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "setProperty" and node.args
                    and isinstance(node.args[0], ast.Constant) and node.args[0].value == "role"):
                sites.append(f"{rel(path)}:{node.lineno}")
    assert not sites, ("no stylesheet rule or code reads a ``role`` property, so these style nothing; use "
                       f"``textRole`` (ui/text_roles.py): {sites}")
