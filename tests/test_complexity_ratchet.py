"""Audit G6 — a function-level cyclomatic-complexity ratchet.

The monolith line-budgets (``test_monolith_budgets.py``) cap *file* size but not
*function* complexity, so a CC-98 function could hide under budget. This test
caps per-function cyclomatic complexity at ``THRESHOLD`` with a frozen allowlist
of the functions currently over it. The allowlist may only ever **shrink**:

  * a NEW function over the threshold fails the test (write it simpler, or —
    only with justification — add it to the allowlist), and
  * decomposing an allowlisted function below the threshold fails the test until
    you remove its now-stale entry, so the debt list stays honest.

Self-contained (no radon dependency, which CI does not install). The CC metric
here is a simple decision-point count; the absolute numbers differ from radon's
but the ratchet only cares about its own consistent baseline.
"""
from __future__ import annotations

import ast
from pathlib import Path
from tests._repo_scan import parse_source

REPO_ROOT = Path(__file__).resolve().parent.parent
THRESHOLD = 40
# Sum of the allowlisted functions' scores at the C0 baseline. The existing
# per-function guard prevents a new function crossing 40, but did not stop an
# existing debt function growing from (say) 50 to 90. This aggregate ratchet
# makes that growth visible and only moves down as debt is decomposed.
# 1192 -> 1088: apply_export_style_prefs (104) left the allowlist (C1).
# 1088 -> 985: ExportStyleSidebar._build_ui (103) left the allowlist (C2).
# 985 -> 813: collect_bar_items (95) and its _items_for_tp (77) left it (C3).
# 813 -> 805: process_microscopy.main's worker / thread / device planning moved
# to pipeline.parallelism.plan_parallelism.
# 759 -> 697: remote_staging.stage_local_zips left the allowlist; its FOLDER /
# FLAT zip-up is _zip_up_in_place.
# 696 -> 686: process_microscopy.main (52 -> 42) lost its folder-mode and
# loose-image branches when the pipeline became zips-only.
# 682 -> 681: one allowlisted function lost a point of complexity in the page-render fixes (the ratchet reports
# only the total, so no single function is named here).
# 676 -> 674: Batch Export's Bar ``_run_batch`` reads its display mode through ``_display_choice``.
# 543 -> 501: process_microscopy.main (42 -> 40) left the allowlist when the run's settings log moved to
# pipeline.run_settings_log (the Z-stack flags' row needed the lines).
# 501 -> 495: view_state.restore's selected wells moved to _restore_selected_wells.
# 495 -> 492: its error bars moved to _restore_error_bars.
TOTAL_ALLOWLISTED_CC_BUDGET = 492

_DECISION = (
    ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler,
    ast.With, ast.AsyncWith, ast.IfExp, ast.Assert, ast.comprehension,
)
_MATCH_CASE = getattr(ast, "match_case", ())


def _cc(node: ast.AST) -> int:
    score = 1
    for n in ast.walk(node):
        if isinstance(n, _DECISION):
            score += 1
        elif isinstance(n, ast.BoolOp):
            score += len(n.values) - 1
        elif _MATCH_CASE and isinstance(n, _MATCH_CASE):
            score += 1
    return score


def _iter_source_files():
    for p in REPO_ROOT.rglob("*.py"):
        s = p.relative_to(REPO_ROOT).as_posix()
        # `.claude/worktrees/*` holds throwaway git worktrees (parallel-agent
        # scratch copies of the tree). Scanning them double-counts every source
        # file under a path that is not in the frozen baseline, so exclude the
        # whole `.claude/` tree alongside tests/_Docs/.git.
        if (
            s.startswith("tests/")
            or s.startswith("_Docs/")
            or s.startswith(".claude/")
            or "/.git/" in s
        ):
            continue
        yield p, s


def _functions_over_threshold() -> dict[str, int]:
    out: dict[str, int] = {}

    class V(ast.NodeVisitor):
        def __init__(self, relpath: str):
            self.rel = relpath
            self.stack: list[str] = []

        def visit_FunctionDef(self, node):
            self.stack.append(node.name)
            cc = _cc(node)
            if cc > THRESHOLD:
                out[f"{self.rel}::{'.'.join(self.stack)}"] = cc
            for c in node.body:
                self.visit(c)
            self.stack.pop()

        visit_AsyncFunctionDef = visit_FunctionDef

        def visit_ClassDef(self, node):
            self.stack.append(node.name)
            for c in node.body:
                self.visit(c)
            self.stack.pop()

    for p, rel in _iter_source_files():
        try:
            tree = parse_source(p)
        except SyntaxError:
            continue
        V(rel).visit(tree)
    return out


# Frozen baseline (CC > 40 as of the code-review remediation). SHRINK ONLY.
# The audit's prime decomposition targets — A4 (find_well_images_and_masks),
# A5 (redraw_line_plots, run_stats) — are all DONE (see notes below). Remove an
# entry when you take it under 40.
ALLOWLIST = {
    # C3 DONE: collect_bar_items (was CC 95) and its nested _items_for_tp
    # (was 77) split into a request snapshot, a per-redraw _BarCollector and
    # typed intermediates (_Panels, _Denominators) with one shared fold-change
    # step; collect_bar_items is CC 2, the largest stage 15. Both removed.
    # A4 DONE: find_well_images_and_masks (was CC 98) decomposed into
    # _merge_scan / _discover_from_layouts / _scan_raw_disk_files /
    # _raw_file_well_passes / _log_find_result — main orchestrator now CC 13,
    # every helper < 40. Removed from the allowlist.
    # Moved verbatim out of view_state.py to the Image Table feature (the
    # feature now owns its own view-state serialization via the ``view_state_io``
    # registry hook); CC unchanged, so it stays allowlisted at the new path.
    "review/features/image_browser/image_table/view_state_io.py::apply_image_table",
    # C1 DONE: apply_export_style_prefs (was CC 104) split into one pass per
    # preference family (typography, tick angle, lines, marker collections,
    # grid, scale + limits, ticks, legends, layout); coordinator CC 6, every
    # pass <= 13. Removed from the allowlist.
    "review/core/centre_view.py::build_centre",
    # C2 DONE: ExportStyleSidebar._build_ui (was CC 103) split into one builder
    # per Properties section over a module-level _SectionGrid; coordinator
    # CC 2, the largest builder (Statistics) 32. Removed from the allowlist.
    "review/persistence/view_state.py::restore",
    # A5 DONE: redraw_line_plots (was CC 69) decomposed — the per-series painter
    # (_paint_series) and the legend/CDF finalizer (_finalize_line_axes) were
    # extracted; the function is now CC 28. Removed from the allowlist.
    "review/features/barplot/collect.py::collect_bar_items_for_group",
    # DONE: stage_local_zips's FOLDER / FLAT zip-up moved to _zip_up_in_place
    # when that path stopped filtering the user's archives in place (remote
    # review S1). Removed from the allowlist.
    "review/features/heatmap/controller.py::_draw_heatmap",
    "review/features/image_browser/cell_browser/collect.py::collect_cells",
    # DONE: the pipeline's Otsu estimator (was CC 55) moved to
    # pipeline/auto_threshold.py as estimate_thresholds_from_outputs and was
    # decomposed on the way — _SchemaReader (member-name → FOV-group),
    # _index_members, _sample_one_well and _otsu_per_channel are each separately
    # testable. Removed from the allowlist.
    "review/core/channel_state_controller.py::update_channel_selector",
    # DONE: refresh_sidebar_map_now dropped under the threshold when its
    # per-mode plate colouring moved into _plate_colors. Removed.
    # A5 DONE: run_stats (was CC 52) decomposed — the pure report formatters
    # (_build_header_lines / _format_group_summary_lines / _format_pairwise_lines
    # / _resolve_sample_units / _sig_marker) were extracted and unit-tested; the
    # function is now CC 30. Removed from the allowlist.
    # The body of the load, behind ``load_directory``'s plot hold (``core/plot_hold.py``).
    "review/core/load_controller.py::_load_directory_held",
    # DONE: collect_line_series dropped below the threshold once the control
    # denominators moved behind ``fold_change_pairing.ControlDenominators`` and
    # the per-member normalize call became ``normalize_member_pts``, shared with
    # the batch line runner. Removed from the allowlist.
    # DONE: draw_per_cell_bar_mode dropped below the threshold once the "Pool replicates"
    # toggle unified the two rset base-column branches (the old pool_rset_cells
    # and pool_reps branches merged into one). Removed from the allowlist.
    "review/features/batch_export/bar_panel.py::BarBatchExportPanel._run_batch",
    # Was CC 40 (right at the line); the audit-E9 decode-failure counting +
    # bias WARN (mandatory correctness surfacing, mirroring the pipeline-side
    # estimator) nudged it to 42. The Review-side twin of the decompose noted
    # above is still owed.
}


def test_no_new_high_complexity_functions():
    over = _functions_over_threshold()
    new = set(over) - ALLOWLIST
    assert not new, (
        "New function(s) exceed cyclomatic complexity "
        f"{THRESHOLD} — decompose them (or, with justification, add to "
        f"ALLOWLIST):\n" + "\n".join(f"  {k} (CC {over[k]})" for k in sorted(new))
    )


def test_complexity_allowlist_has_no_stale_entries():
    over = _functions_over_threshold()
    resolved = ALLOWLIST - set(over)
    assert not resolved, (
        "These allowlisted functions are now under the threshold (or were "
        "renamed/removed) — delete them from ALLOWLIST so the ratchet stays "
        "tight:\n" + "\n".join(f"  {k}" for k in sorted(resolved))
    )


def _allowlisted_cc_total() -> int:
    over = _functions_over_threshold()
    # The stale-entry test gives the normal diagnostic. Keep this helper strict
    # too so invoking either total-budget test alone cannot undercount a renamed
    # or newly-resolved allowlist entry.
    missing = ALLOWLIST - set(over)
    assert not missing, (
        "Allowlisted complexity entries are missing:\n  "
        + "\n  ".join(sorted(missing))
    )
    return sum(over[name] for name in ALLOWLIST)


def test_total_allowlisted_complexity_does_not_grow():
    total = _allowlisted_cc_total()
    assert total <= TOTAL_ALLOWLISTED_CC_BUDGET, (
        "Allowlisted cyclomatic-complexity debt grew from "
        f"{TOTAL_ALLOWLISTED_CC_BUDGET} to {total}. Decompose the function "
        "rather than spending another debt function's improvement."
    )


def test_complexity_debt_budget_is_not_slack():
    total = _allowlisted_cc_total()
    assert total >= TOTAL_ALLOWLISTED_CC_BUDGET, (
        f"Allowlisted complexity fell to {total}; lower "
        f"TOTAL_ALLOWLISTED_CC_BUDGET from {TOTAL_ALLOWLISTED_CC_BUDGET} so "
        "the improvement cannot be spent later."
    )
