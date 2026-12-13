# K1 round 2 (review REJECT of zstack/k1 e60cd6daa)

Work on branch zstack/k1 from e60cd6daa. First `git merge --no-edit origin/claude/kind-hypatia-zqnzam`.

1. **One A6 rule.** In `pipeline/tracking.py::_volume_frame_plan` do not re-implement acquisition index → page.
   Use `spec = considered_pages(rst, z_spec, raw_member)[0]` and
   `pages = tuple(spec.page_of(i, rst.depth) for i in indices)`, turning `page_of`'s ValueError into
   `FieldSkipped(f"{raw_member}: {exc}")`. Compute `considered_pages` once per raw member and pass it to
   `_label_plane_indices` rather than calling it twice. Update the test that matched the old sentence to the
   `page_of` sentence.
2. **Test every refusal.** One test each for: (a) a frame whose label plane set differs (label_indices=(2, 4), T3's
   label retagged plane_indices=[0, 1] → field skipped naming both sets); (b) a frame whose label shape differs;
   (c) raw (rows, cols) differing from the label's. Each test must fail with an AssertionError when its check is
   disabled (`if False and …`) — do that break-it for each and report the messages. The reviewer's probe is
   /tmp/claude-0/s/965629431244/scratchpad/k1_probe.py.
3. **`z_planes` (orchestrator ruling, from the review):** `FieldStacks.z_planes` is the deepest raw member's depth in
   every handling, volume included (K0's definition, §10.15; the label depth lives in K5's `shape_vox[0]`). Set it
   from the raw depth `_volume_frame_plan` already reads (now discarded as `_rdepth`); fix the class docstring and
   the ARCHITECTURE.md sentence. Add a test: a volume field whose raw members hold 5 planes and labels 3 records
   z_planes == 5. Also correct K1's spec sentence in the tracker? NO — do not edit the tracker; the orchestrator does.
4. **Q59's Tracking-page half (orchestrator ruling: K1 owns it; K1's Files line is extended to
   `review/data/track_store.py` and the Tracking page's notice).** When a well's track record is format 1 and the
   next run relinks it (the record format changed with K0/K1), saved hand edits from the track editor must be kept
   if they still apply, else reported — never silently dropped. First read `review/data/track_store.py`'s edit
   replay (`applied` / `not_applicable` / `stale`, ~lines 83 and 219–245): if it already keeps-or-reports, the work
   is the page sentence and a test. The Tracking page states, for such a well, that it was relinked once because
   the record format changed, and how many saved edits were applied / not applicable (proposed words; list them for
   approval). Test through the real store: a format-1 well relinked with two saved edits, one still applicable and
   one not, shows the sentence with 1 applied and 1 not applicable, and the edit data is unchanged on disk.
   If this cannot be done within those files, stop and report why rather than widening further.
Report as before.
