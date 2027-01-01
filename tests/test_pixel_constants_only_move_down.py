"""The named pixel widths and heights in the GUI only move down.

``tests/test_hardcoded_tokens.py`` refuses a literal in a size setter, and the
tree answered by naming the number: ``_ZOOM_LBL_W = 60`` at the top of a module
and ``setFixedWidth(_ZOOM_LBL_W)`` below. A named number states the size once,
but it is still a number. It holds its text at one type size only, and phone
layout scales the type after the widget is built. ``ui.metrics`` measures
instead: ``text_width(widget, "400%")`` for a widget that holds a known text,
``chars_width(widget, n)`` for a field sized by how many digits it takes.

This ratchet counts, per file, the integer constants outside any function (at
module level, in a class body, under an ``if``, chained or unpacked) whose names
say they are a width or height in pixels (``_W``, ``_H``, ``_WIDTH``,
``_HEIGHT``, ``_PX``), across every GUI package. A file may hold no more than
its budget. When a conversion takes one away, lower the budget to match: the
liveness test fails until you do, so the number cannot sit above what the tree
holds and quietly allow one back. A new GUI file starts at zero.

Not every such constant holds text. A plate's well pitch, a bar's thickness or
an icon's size has no text to measure, and those can stay. The budget holds
the number at today's count; it does not demand zero.
"""

from __future__ import annotations

import ast
import re

from tests._repo_scan import PACKAGE_ROOTS, parse_source, python_sources, rel

#: Packages that never draw a widget. Each is Qt-free by contract (CLAUDE.md §3 rule 4) or is dev tooling, so a
#: pixel constant there is not a widget's size. Every other root is scanned, so a new GUI package is covered the day
#: it appears.
_QT_FREE_ROOTS = frozenset({"pipeline", "util", "services", "domain", "scripts"})
GUI_ROOTS = tuple(root for root in PACKAGE_ROOTS if root not in _QT_FREE_ROOTS)

_PIXEL_NAME = re.compile(r"^_?[A-Z][A-Z0-9_]*_(W|H|WIDTH|HEIGHT|PX)$")


def _statements(body):
    """Every statement outside a function: the module's, a class body's, and those under ``if`` / ``try`` / ``with``
    at those levels — moving a constant into a class or under an ``if`` must not take it out of the count."""
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        yield node
        for name in ("body", "orelse", "finalbody", "handlers"):
            inner = getattr(node, name, None)
            if isinstance(inner, list):
                yield from _statements(inner)


def _names(target) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [n for elt in target.elts for n in _names(elt)]
    return []


def _is_int(value) -> bool:
    return isinstance(value, ast.Constant) and type(value.value) is int


def pixel_constants(tree: ast.Module) -> list[str]:
    """The names of *tree*'s integer constants named as a width or height in pixels, outside any function: at module
    level, in a class body, chained (``A_W = B_W = 56``) or unpacked from a tuple of integers."""
    names = []
    for node in _statements(tree.body):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        for target in targets:
            if isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (ast.Tuple, ast.List)):
                pairs = [(n, v) for elt, v in zip(target.elts, value.elts) for n in _names(elt)]
            else:
                pairs = [(n, value) for n in _names(target)]
            names.extend(n for n, v in pairs if _PIXEL_NAME.match(n) and _is_int(v))
    return names


def counts() -> dict[str, int]:
    """``{file: number of pixel constants}`` over the GUI packages and the root's entry points, files with none
    left out."""
    out = {}
    for path in python_sources(roots=GUI_ROOTS):
        found = pixel_constants(parse_source(path))
        if found:
            out[rel(path)] = len(found)
    return out


#: Each file's count of named pixel widths and heights today. Only ever lowered.
from tests._track_build import keep  # noqa: E402

BUDGET: dict[str, int] = {
    "allwell.py": 2,
    "analyze/bg_map.py": 3,
    "analyze/form_chrome.py": 9,
    "analyze/seg_params.py": 2,
    "analyze/slurm_job_view.py": 1,
    "core/phone_layout.py": 3,
    "datasets/concatenate/controls.py": 1,
    "datasets/concatenate/dashboard.py": 3,
    "datasets/core/channel_roles_row.py": 1,
    "datasets/core/equation_row.py": 1,
    "datasets/core/packed_page.py": 2,
    "datasets/job_queue/recipes_view.py": 1,
    "datasets/job_queue/row.py": 3,
    "datasets/job_queue/runs_view.py": 1,
    "datasets/ome_import/view.py": 2,
    "review/core/cell_viewer_view.py": 2,
    "review/core/fold_change_controls_view.py": 4,
    "review/core/fold_change_pairing_view.py": 2,
    "review/core/inspector_service.py": 2,
    "review/core/split_view.py": 1,
    "review/core/status_view.py": 2,
    "review/data/cell_crop.py": 1,
    # ``MIN_STRIP_PX``: the thinnest a drawn image strip (a Z cut, which holds no text) is allowed to be, in screen pixels,
    # before Z is stretched. A readability threshold for a picture, the kind the docstring says can stay; the module is
    # Qt-free (``review/domain``) so it cannot measure a widget, and nothing in it is text.
    "review/domain/side_views.py": 1,
    "review/features/barplot/_annotations.py": 1,
    "review/features/batch_export/_axes_block.py": 3,
    "review/features/batch_export/_fold_change_row.py": 3,
    "review/features/batch_export/_output.py": 2,
    "review/features/batch_export/bar_panel.py": 1,
    "review/features/batch_export/base_panel.py": 2,
    "review/features/batch_export/response_panel.py": 1,
    "review/features/batch_export/variable_select_panel.py": 1,
    "review/features/export/_order_lists_view.py": 1,
    "review/features/export/_pref_controls.py": 1,
    "review/features/heatmap/layout_view.py": 2,
    "review/features/heatmap/tab_view.py": 2,
    "review/features/home/cell_gating/fov_view.py": 1,
    "review/features/home/cell_gating/optimizer_view.py": 5,
    "review/features/home/cell_gating/tab_view.py": 2,
    "review/features/home/groups/controller.py": 2,
    "review/features/home/labels/tab_view.py": 5,
    "review/features/home/pipeline_info/tab_view.py": 1,
    "review/features/home/ratios/tab_view.py": 1,
    "review/features/home/tab_view.py": 3,
    "review/features/home/variables/controls.py": 1,
    "review/features/home/variables/editor_view.py": 3,
    "review/features/home/variables/plate_view.py": 3,
    "review/features/home/variables/tab_view.py": 1,
    "review/features/image_browser/cell_browser/criteria_view.py": 1,
    "review/features/image_browser/cell_browser/sort_view.py": 1,
    "review/features/image_browser/cell_browser/state.py": 1,
    "review/features/image_browser/cell_browser/tab_view.py": 2,
    "review/features/image_browser/image_table/_colour_key.py": 4,
    "review/features/image_browser/image_table/_phone_fit.py": 1,
    "review/features/image_browser/image_table/builder_view.py": 4,
    "review/features/image_browser/image_table/colour_key_view.py": 1,
    "review/features/image_browser/image_table/export.py": 1,
    "review/features/image_browser/image_table/facet_view.py": 2,
    "review/features/image_browser/image_table/image_compose.py": 1,
    "review/features/image_browser/image_table/tab_view.py": 4,
    "review/features/image_browser/playground/controls.py": 2,
    "review/features/image_browser/playground/nanowell_view.py": 2,
    "review/features/image_browser/playground/tab_view.py": 1,
    "review/features/multivariate/tab_view.py": 1,
    "review/features/nanowell/_resolve_render.py": 1,
    "review/features/nanowell/controller.py": 1,
    "review/features/nanowell/controls.py": 2,
    "review/features/nanowell/renderer.py": 1,
    "review/features/nanowell/window_view.py": 1,
    "review/features/preview/frame_scope_view.py": 1,
    "review/features/preview/panel_view.py": 1,
    "review/features/qc/controls.py": 1,
    "review/features/qc/size_class_view.py": 1,
    "review/features/qc/tab_view.py": 2,
    "review/features/saved_plots/tab_view.py": 3,
    "review/features/scatter/_layout.py": 1,
    "review/features/smfish/controls.py": 1,
    # The track viewer's frame and thumbnail sides and its narrow breakpoint: image sizes with no text to measure,
    # the kind the docstring says can stay.
    "review/features/tracking/_viewer_phone.py": 2,
    "review/features/tracking/viewer_view.py": 3,
    "ui/nanowell_sites.py": 1,
    "ui/phone_shell.py": 2,
    "widgets/collapsible_section.py": 1,
    "widgets/color_picker_popover.py": 2,
    "widgets/colour_page.py": 3,
    "widgets/control_band.py": 1,
    "widgets/gradient_strip.py": 1,
    "widgets/lut_selector.py": 2,
    "widgets/mode_bar.py": 1,
    "widgets/mpl_toolbar.py": 1,
    "widgets/notice.py": 1,
    "widgets/path_field.py": 1,
    "widgets/plate_geometry.py": 5,
    "widgets/plate_progress.py": 6,
    "widgets/rail_nav.py": 1,
    "widgets/removable_row.py": 1,
    "analyze/run_dashboard.py": 5,
    "widgets/saved_selections_list.py": 2,
    "widgets/schema_picker.py": 5,
    "widgets/stepper.py": 1,
    "widgets/well_plate_selector.py": 2,
}

BUDGET = keep(BUDGET, tracking=lambda f: f.startswith("review/features/tracking/"))   # row J14


def test_no_file_holds_more_pixel_constants_than_its_budget():
    over = {f: (n, BUDGET.get(f, 0)) for f, n in counts().items() if n > BUDGET.get(f, 0)}
    assert not over, (
        "These files name more pixel widths or heights than their budget (found, budget). Size a widget that holds "
        "text with ui.metrics.text_width / chars_width instead of a number:\n"
        + "\n".join(f"  {f}: {n} > {b}" for f, (n, b) in sorted(over.items())))


def test_every_budget_is_the_count_the_tree_holds():
    """A budget above the count would let a constant back in unnoticed: lower it to what the file holds now."""
    found = counts()
    slack = {f: (b, found.get(f, 0)) for f, b in BUDGET.items() if b > found.get(f, 0)}
    assert not slack, (
        "These budgets are above what their file now holds (budget, found). Lower each to the count:\n"
        + "\n".join(f"  {f}: {b} -> {n}" for f, (b, n) in sorted(slack.items())))
