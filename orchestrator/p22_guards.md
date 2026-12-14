# P22 follow-up: two guards fail on zstack/pr-next 15ff9ad63 (found by the fast lane; the P22 reviews ran only the
# 12-file guard family, which does not include these)
Work on a new branch zstack/p22g from origin/zstack/pr-next (15ff9ad63). Rules: impl_brief.md.

1. tests/test_hand_built_inputs_only_move_down.py: "analyze/seg_params.py: QComboBox 5 > 3". P22 hand-built
   `_classical_foreground_cb` and `_classical_seeds_cb` as ValueCombo + adopt (analyze/seg_params.py ~189-202).
   Build both from their specs (CLASSICAL_FOREGROUND / CLASSICAL_SEEDS in analyze/form_controls.py) with the
   form's `_spec_control` (analyze/form_chrome.py:431), like other spec controls. Never raise the budget.
   Every reader of these two widgets must go through the form store / binder rather than ValueCombo.value()/
   setValue: analyze/pinfo.py (combo("_classical_foreground_cb"...), `_restore_classical_seeds`), the
   `_form_state.classical_*` seeding lines, and tests/test_analyze_form_controls_are_specs.py (~401-502), which
   must keep driving the real control (select an entry, assert state and the argv) — not a seam under it.
   Keep the default Split option's value "" sending no flag, and the pinfo restore of "" / None as the default.
2. tests/test_hardcoded_tokens.py::test_no_inline_pixel_sizes: seg_params.py:192,199 `setMaximumWidth(2 *
   self._SEG_METHOD_CB_W)`. If the spec build no longer needs a width, drop it; otherwise name the ceiling as a
   module-level constant per the guard's message (precedent analyze.form_chrome._ROW_LABEL_W).
Run: those two guard files, test_analyze_form_controls_are_specs, test_analyze_job_edit, test_analyze_pipeline_info*
(whatever restores pinfo), the classical files, the full 12-file guard family as a set, test_every_page_renders is NOT
needed, ruff. Also run the UI files touching the Analyze seg page (grep tests for seg_params / _seg_param_stack).
Mutation: restore one hand-built ValueCombo -> the budget guard fails. Commit, push zstack/p22g after each item.
Report commits, tests, mutation, any user-visible change (there should be none).
