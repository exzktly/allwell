# Fix round 1 for A44 (branch claude/quality-a44, from ecde54817)

A44 is rejected: three blocking defects, all in item 1. Read /tmp/allwell-handoff-notes/A44/review1.md. The reviewer's probes
are in /tmp/allwell-handoff-notes/A44/probes/ (copy one into tests/ to run it; _app, _bar and _render need -m ""). Reproduce
each defect with them first. If the fixed A45 is on origin/claude/quality-a45 by then, merge it in first.

## Blocking
B1. The jump remains when the page's wells come from a group: `cells_view.py:114` asks `selected_wells`, which a grouped well is
    not in. Ask the page's own wells (`collect.page_wells`). Check the two other uses of `selected_wells` in `sync`, and the
    solo-wells and group-by-variable paths, which the reviewer only read.
B2. Regression: a focus moved on another view during the re-measure never reaches the editor. `_refocus` marks the cell as seen
    even when the editor was never brought to it. Mark it only if the editor had been brought to the focus held before the edit.
B3. Regression: `controller.on_app_focus` assigns the focus without the reset `set_focus` does, so a focus picked on another page
    while Tracking is hidden can be ignored.
Regression tests go through the page's real builder, with one grouped case in the real app.

## Not blocking, same round
1. N1: `test_a_replay_leaves_a_restores_line_waiting_for_the_gating_pass` passes a record where an id is wanted, so it tests
   nothing. Pass `rec.id` and watch it fail without `and not adopt_groups`.
2. N2: a plot redrawn for a report or a deck without one of its settings says so only in the log. Put the names
   `view_state.restore` returns into the report's note, and on the deck's slide, in the wording the log line uses.
3. N3: a raise while saving the view of the dataset being left is only logged. Say on the status line that it was not saved.
4. Tests for surviving mutations: `asked = path` in `_remember_if_it_loaded` (an in/ + out/ root IS remembered);
   `status_owner = None` after the joined line (the present assertion cannot fail, because build_shell replaces set_status);
   the focus on one well while the editor's own well is deselected.
5. Remove what the review found redundant: `page_cell = None` in `dataset_changed` (check again after B1) and
   `not dataset.well_paths` in `_remember_if_it_loaded`.
N4 (a long line is cut off on a phone; the tooltip holds it all) is accepted as it is.
Mutate the whole-volume merge sentence too: the review did not run it.
