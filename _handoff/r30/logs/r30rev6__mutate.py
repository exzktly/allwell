"""Apply one named mutation to the mutation worktree, run its tests, report, revert."""
import subprocess, sys, os
W = "/tmp/claude-0/s/965629431244/scratchpad/r30rev6/mut"
S = "/tmp/claude-0/s/965629431244/scratchpad/r30rev6"
IV = "review/features/cell_inspector/inspector_view.py"
APP = "tests/test_cell_inspector_app.py"
M = {
 "N2_renderer_no_row": ("review/features/cell_inspector/renderer.py",
    "missing = [] if data.row else [ic.NO_RUN_ROW]", "missing = []",
    [APP + "::test_a_cell_the_run_s_table_has_no_row_for_says_so_on_the_figure_and_the_card",
     APP + "::test_the_renderer_says_a_missing_row_only_when_the_row_is_missing"]),
 "N1_card_no_row": (IV, "        if not loaded.data.row:\n            said.append(ic.NO_RUN_ROW)\n", "",
    [APP + "::test_a_cell_the_run_s_table_has_no_row_for_says_so_on_the_figure_and_the_card"]),
 "P1_no_visibility": (IV, "if cell is None or cell == self.cell or not self.isVisible():",
    "if cell is None or cell == self.cell:",
    [APP + "::test_a_scatter_pick_keeps_the_scatter_popup_on_the_detail_tab_and_reads_nothing",
     APP + "::test_a_focus_while_the_card_is_hidden_is_read_when_it_is_shown_again"]),
 "P3_no_read_on_show": (IV, "        if self._pending is not None and self._pending != self.cell:\n            self.show_cell(self._pending)",
    "        if False:\n            self.show_cell(self._pending)",
    [APP + "::test_a_focus_while_the_card_is_hidden_is_read_when_it_is_shown_again"]),
 "P4_stale_pending": (IV, "        self._pending = None                # the newest focus decides", "        pass                # the newest focus decides",
    [APP + "::test_a_newer_focus_replaces_one_still_waiting_and_inspect_on_the_shown_cell_reads_no_other"]),
 "D_dataset_no_drop": (IV, "        self.st.request += 1                                    # a read still on its way",
    "        pass                                    # a read still on its way",
    [APP + "::test_a_new_dataset_during_a_read_drops_the_read"]),
 "I_empty_png": ("review/features/saved_plots/_render.py", "if reason or not png:", "if reason:",
    ["tests/test_saved_plots_render_service.py"]),
 "H1_held_guess": ("review/features/scatter/controller.py",
    "    if plots_held(ctx):\n        # Held", "    if False:\n        # Held",
    ["tests/test_scatter_show_cell_through_the_real_page.py"]),
 "S1_no_redraw": ("review/features/scatter/controller.py",
    "        return f\"{SWITCHED_TO_CELLS} {PLOT_HELD}\" if switched else PLOT_HELD\n    redraw_scatter_orchestrate(ctx)\n",
    "        return f\"{SWITCHED_TO_CELLS} {PLOT_HELD}\" if switched else PLOT_HELD\n",
    ["tests/test_scatter_show_cell_through_the_real_page.py"]),
 "C1_save_always": (IV, "        self.save_btn.setEnabled(drawn)", "        self.save_btn.setEnabled(True)",
    [APP + "::test_save_and_scatter_are_offered_only_with_something_to_act_on_and_say_why_not"]),
 "C2_scatter_always": (IV, "        self.scatter_btn.setEnabled(has_cell)", "        self.scatter_btn.setEnabled(True)",
    [APP + "::test_save_and_scatter_are_offered_only_with_something_to_act_on_and_say_why_not"]),
 "F1_scatter_hides_flat": (IV, "            self._show_standing()           # the picture's own shortfalls stay said",
    "            self.message.setText(''); self.message.setVisible(False)",
    [APP + "::test_show_in_scatter_keeps_the_flat_field_shortfall_on_the_card"]),
 "G1_gap_kept": (IV, "        self._gap = \"\"                      # the cell on show is read again", "        pass  # the cell on show is read again",
    [APP + "::test_a_stage_reload_after_a_gap_step_clears_the_gap_line"]),
 "T1_tp_text": ("domain/image_identity.py", "keep &= text_column(rows, tp_column).map(normalize_tp) == normalize_tp(timepoint)",
    "keep &= text_column(rows, tp_column) == str(timepoint)",
    [APP + "::test_cell_row_mask_compares_the_field_and_the_timepoint_normalised"]),
}
name = sys.argv[1]; n = sys.argv[2]
path, old, new, tests = M[name]
p = os.path.join(W, path); src = open(p).read()
assert src.count(old) == 1, (name, src.count(old))
open(p, "w").write(src.replace(old, new))
try:
    r = subprocess.run(["/tmp/claude-0/s/965629431244/scratchpad/gate.sh", "scripts/test.sh", *tests, f"--basetemp={S}/bt-m{n}", "-q", "-p", "no:cacheprovider"],
                       cwd=W, capture_output=True, text=True, env={**os.environ, "ALLWELL_TEST_WORKERS": "0"}, timeout=1500)
    out = r.stdout + r.stderr
    lines = [l for l in out.splitlines() if l.startswith(("FAILED", "ERROR")) or "passed" in l or "failed" in l and "==" in l or "AssertionError" in l or l.startswith("E ")]
    print(f"== {name}: exit {r.returncode}"); print("\n".join(lines[-14:]))
finally:
    open(p, "w").write(src)
