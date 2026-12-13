# V11 round 2 (review REJECT of zstack/v11 b439f91fd)

Work on branch zstack/v11 from b439f91fd. First `git merge --no-edit origin/claude/kind-hypatia-zqnzam`.

1. **Map input-frame planes the way the run does.** `pipeline/auto_threshold.py:310` uses
   `held_planes(read_plane_indices(raw), None, depth)`, ignoring the dataset's kept planes. A member with no plane
   tag in a dataset whose acquisition record keeps [0,2,4,6,8] is then read as pages 0..4 = planes 0..4, so a cut
   such as `--z_range_index 0:4` (labels tagged [0,2,4]) silently samples planes 0, 4, 8. Use the run's own rule:
   `ZSpec(...).with_kept(own tag or the record's kept list)` and `page_of` (pipeline: `recorded_plane_kept(input_dir)`
   or the run's `z_spec`, as `pipeline/io.considered_pages` does; Review: `source_planes(ctx)` or the record, as
   `review/data/frame_load.py:673` does). Delete the `held.index(i)` lookup and its own "missing plane" refusal —
   `page_of`'s ValueError becomes the decode failure.
   Test: the record-only-kept dataset above (record kept [0,2,4,6,8], untagged 5-page phase input,
   `--phase_output reference`, `--z_range_index 0:4`) samples acquisition planes 0, 2, 4 — values chosen so the
   wrong pages (0, 4, 8) give a different number — through both the pipeline and Review entry points.
2. **Test Review's cut.** Mutation `planes = None` in `review/data/auto_threshold.py::_open_pair` left everything
   green. Add the phase-reference archive with a range cut through both entry points (pipeline and Review), asserting
   the same samples.
3. **Test the member's own tag.** Mutation `held = None` (map by page number) left everything green. Add a tagged
   (Subset-shaped) input, tagged [1,3,5] with labels [3,5], expecting the mean of planes 3 and 5 (40 in the review's
   probe, /tmp/claude-0/s/965629431244/scratchpad/v11probe/probe.py).
4. Minor: read and decompress the label member once (`pipeline/auto_threshold.py:374` reads it again only for
   `read_plane_indices`).
5. Break-its: for 1, pass `kept=None` again → the record-only-kept test fails; for 2, `planes = None` → the Review
   cut test fails; for 3, `held = None` → the tagged-input test fails. Report each message.
Report as before.
