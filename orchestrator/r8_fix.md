# R8 round 2 fixes (review REJECT of zstack/r8 6d67474ea)

Merge the integration branch first: `git merge --no-edit origin/claude/kind-hypatia-zqnzam`.

1. BLOCKING. Subset-cut dataset, As measured: `review/features/image_browser/playground/zbar_view.py:116-120`
   (used at :229) passes the acquisition's `measured_index` to `bar.set_planes`, but the bar steps the file's pages.
   Map it to its page exactly as the siblings do: `review_image/renderer.py:695-696`
   (`measured_index = numbers.index(measured_index + 1)`) and `smfish/controller.py:117-122`. Better still, reuse
   one shared conversion if the siblings can share it without touching their behaviour (do not change their files
   beyond calling it). Test on the row's cut fixture (`_write_cut_record`, source indices 2-6 of 11) with a
   `{"handling":"plane","plane_index":4}` run and with a best-focus run: the readout says the plane shown
   (5 / 11, not 7 / 11), and pressing `.` from As measured goes to plane 6. Also a kept count smaller than the
   measured index never points past the file.
2. Add the spec's missing test (from R2's review): swap datasets with a plane chosen; the bar and the image read
   As measured afterwards. Also make the one-plane branch (`sync_z` -> `set_unavailable(ONE_PLANE)`) re-read the
   shared view, and test it.
3. A Z step decodes on the UI thread (CLAUDE.md §5). Route the Playground's step decode through
   `review_image/worker.request_decode` (R5's worker path), throttled as the other viewers are; a stale result for
   a plane no longer shown is dropped. Test that a step does not decode on the calling thread (spy) and that the
   last requested plane wins.
Keep the rest as reviewed (zbar_view.py, the z_view helpers, the dashed-outline rule that R16 will change).
One commit, push origin zstack/r8, report per the implementer brief's step 5.
