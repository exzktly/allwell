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

from tests._repo_scan import parse_source

REPO_ROOT = Path(__file__).resolve().parent.parent
ROOTS = [
    REPO_ROOT / "review",
    REPO_ROOT / "widgets",
    REPO_ROOT / "allwell.py",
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


#: Hooks that resolved to no rule while this guard could not run. Until the move of
#: ``theme`` to ``ui/theme.py`` it imported ``theme`` through ``importorskip``, which
#: then skipped on every run, and these 86 accumulated unseen. Each is a hook
#: that does nothing today: style it, mark it in ``UNSTYLED_NAMES`` with a reason,
#: or drop the name, and delete its row here. The roster only shrinks — a new
#: unresolved hook fails, and so does a row that no longer describes one.
UNRESOLVED_WHEN_REVIVED = frozenset({
    "review/core/band_fixed_actions.py: #BandTabSources",
    "review/core/fold_change_controls_view.py: #FoldChangePairsRow",
    "review/core/fold_change_pairing_view.py: #PairingEditor",
    "review/core/fold_change_variable_pairing_view.py: #fcPairByVariable",
    "review/core/fold_change_variable_pairing_view.py: #fcPairValue",
    "review/core/fold_change_variable_pairing_view.py: #fcPairVariable",
    "review/core/inspector_panels.py: #InspectorPanel",
    "review/features/barplot/ratio_baseline_view.py: #barRelValue",
    "review/features/barplot/ratio_baseline_view.py: #barRelVariable",
    "review/features/batch_export/base_panel.py: #ExportGroupCard",
    "review/features/export/style.py: #StylePark",
    "review/features/home/groups/tab_view.py: #QuickReplicatesField",
    "review/features/home/labels/tab_view.py: #LabelCell",
    "review/features/home/labels/tab_view.py: #LabelGrid",
    "review/features/home/labels/tab_view.py: #LabelGridHeader",
    "review/features/home/labels/tab_view.py: #LabelGridHost",
    "review/features/home/sample_map/_phone.py: #SampleMapScroll",
    "review/features/home/triage/tab_view.py: #TriageTable",
    "review/features/image_browser/image_table/builder_view.py: #ITBChan",
    "review/features/image_browser/image_table/builder_view.py: #ITBChip",
    "review/features/image_browser/image_table/builder_view.py: #ITBClear",
    "review/features/image_browser/image_table/builder_view.py: #ITBCombo",
    "review/features/image_browser/image_table/builder_view.py: #ITBFixed",
    "review/features/image_browser/image_table/builder_view.py: #ITBGrip",
    "review/features/image_browser/image_table/builder_view.py: #ITBHead",
    "review/features/image_browser/image_table/builder_view.py: #ITBLut",
    "review/features/image_browser/image_table/builder_view.py: #ITBLutCentre",
    "review/features/image_browser/image_table/builder_view.py: #ITBLutEdit",
    "review/features/image_browser/image_table/builder_view.py: #ITBLutFit",
    "review/features/image_browser/image_table/builder_view.py: #ITBLutPerCell",
    "review/features/image_browser/image_table/builder_view.py: #ITBLutRow",
    "review/features/image_browser/image_table/builder_view.py: #ITBNest",
    "review/features/image_browser/image_table/builder_view.py: #ITBOpt",
    "review/features/image_browser/image_table/builder_view.py: #ITBRoot",
    "review/features/image_browser/image_table/builder_view.py: #ITBRootBtn",
    "review/features/image_browser/image_table/builder_view.py: #ITBSeg",
    "review/features/image_browser/image_table/builder_view.py: #ITBSegFrame",
    "review/features/image_browser/image_table/builder_view.py: #ITBShape",
    "review/features/image_browser/image_table/builder_view.py: #ITBShelf",
    "review/features/image_browser/image_table/builder_view.py: #ITBSub",
    "review/features/image_browser/image_table/builder_view.py: #ITBTitle",
    "review/features/image_browser/image_table/builder_view.py: #ITBTray",
    "review/features/image_browser/image_table/builder_view.py: #ITBX",
    "review/features/image_browser/image_table/builder_view.py: #ITBZone",
    "review/features/image_browser/image_table/builder_view.py: #ImageTableChannelPage",
    "review/features/image_browser/image_table/colour_key_view.py: #ImageTableColourKey",
    "review/features/image_browser/image_table/tab_view.py: #ImageTableControls",
    "review/features/nanowell/anchor_queue_view.py: #NanowellQueueLabel",
    "review/features/nanowell/details_view.py: #NanowellDetails",
    "review/features/nanowell/sections_panel.py: #NanowellDisplayGroup",
    "review/features/nanowell/sections_panel.py: #NanowellDisplaySection",
    "review/features/nanowell/sections_panel.py: #NanowellValuesRow",
    "review/features/nanowell/status_view.py: #NanowellStatusLine",
    "review/features/nanowell/subset_view.py: #NanowellSubsetEditor",
    "review/features/nanowell/tab_view.py: #NanowellPopoutControls",
    "review/features/nanowell/tab_view.py: #NanowellZoomLabel",
    "review/features/nanowell/tab_view.py: #_nw_display_range_btn",
    "review/features/nanowell/window_view.py: #NanowellWindowStrip",
    "review/features/preview/panel_view.py: #ReviewImageRange",
    "widgets/card.py: #CardBody",
    "widgets/color_mark.py: #ColorButton",
    "widgets/color_mark.py: #ColorMark",
    "widgets/colour_page.py: #ColourPage",
    "widgets/control_band_form.py: #ControlSheetLabel",
    "widgets/control_band_form.py: #ControlSheetSectionTitle",
    "widgets/flow_layout.py: #FlowBreak",
    "widgets/form_grid.py: #FormGrid",
    "widgets/inspector.py: #InspectorBack",
    "widgets/inspector.py: #InspectorClose",
    "widgets/inspector.py: #InspectorCrumb",
    "widgets/inspector.py: #InspectorHeader",
    "widgets/inspector.py: #InspectorPage",
    "widgets/inspector.py: #InspectorPageBody",
    "widgets/inspector.py: #InspectorTabs",
    "widgets/inspector.py: #InspectorTitle",
    "widgets/labelled_field.py: #LabelledField",
    "widgets/lut_selector.py: #LutList",
    "widgets/mpl_toolbar.py: #MplToolbarGroup",
    "widgets/multi_select.py: #MultiSelect",
    "widgets/notice_badge.py: #NoticeBadge",
    "widgets/plate_progress.py: #PlateLegendChips",
    "widgets/range_page.py: #RangePage",
    "widgets/run_dashboard.py: #StageRailHead",
    "widgets/saved_selections_list.py: #RowDot",
    "widgets/saved_selections_list.py: #SavedSelectionsPage",
    "widgets/selection_footer.py: #SelectionFooter",
})


@lru_cache(maxsize=1)
def _offenders() -> tuple[str, ...]:
    from ui import theme
    qss = theme.qss()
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
    offenders = sorted(set(_offenders()) - UNRESOLVED_WHEN_REVIVED)
    assert not offenders, (
        "These widgets are given a style hook that no stylesheet matches, so the "
        "hook does nothing:\n  " + "\n  ".join(offenders)
        + "\n\nWrite the rule in theme.qss(), style it locally in the same module, "
          "or drop the name. Add to UNSTYLED_NAMES only for handles that are "
          "deliberately style-free (lookup markers), and say why."
    )


def test_the_unresolved_roster_only_shrinks():
    """Every row of ``UNRESOLVED_WHEN_REVIVED`` must still be an unresolved hook: a row
    whose hook was styled, exempted or dropped is deleted, so the roster cannot go on
    excusing a site that is gone (or one a later edit brings back)."""
    stale = sorted(UNRESOLVED_WHEN_REVIVED - set(_offenders()))
    assert not stale, (
        "UNRESOLVED_WHEN_REVIVED lists hooks that now resolve, or are no longer set: "
        f"{stale}. Delete those rows; the roster only shrinks."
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
