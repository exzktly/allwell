# H9b round 2 fixes (review REJECT of zstack/h9b 68310dea8)

Work on branch zstack/h9b (fetch, check out origin/zstack/h9b). First `git merge --no-edit origin/claude/kind-hypatia-zqnzam`.
One fix commit on top.

1. BLOCKING. pipeline/tracking.py `_header` (~511-516) lets the reader's ValueError escape for a refused label member
   (e.g. tifffile.imwrite(buf, np.zeros((3,16,20), np.uint8), metadata={"axes":"ZYX"}) with no photometric, or a CZYX
   label). Base gave FieldSkipped naming the member; HEAD gives a bare ValueError, so the pipeline records 'failed' and
   bundle_compute (catches only FieldSkipped) gets an uncaught error. Wrap it like _raw_header:
   `except ValueError as exc: raise FieldSkipped(f"{member}: {exc}") from exc`. Add tests driving read_field_stacks with
   both label shapes, expecting FieldSkipped whose message names the member; confirm they fail without the wrap.
2. Behaviour test for nanowell_task._pattern_record: drive it (or nanowell_preview) with a non-square planar-colour tile
   and assert the (width, height) it places; confirm swapping to (height, width) at nanowell_task.py:~372 fails it.
   Remove the source-text check.
3. Remove the now-dead `len(shape) != 2` / `len(raw_shape) != 2` checks at tracking.py ~653 and ~659.
4. Naming: keep native_dtype in pipeline/zstack (the orchestrator amends §10.18 A9 to that path); re-export nothing.
5. pipeline/io.py:~268 `first_2d_plane(st.plane(0), label, axes="YXS")` in load_2d_reduced's colour branch -> use
   read_page0_2d(st, label) if it is behaviour-identical (check); if not, leave it with a one-line reason.
6. Widen the guard to catch `page.shape` on an iterated `tif.pages` and `tif.series[0].shape` outside pipeline/zstack.py
   (exempting OME converter series reads with a written reason per site), and add bite cases to tests/test_guards_bite.py.
7. full_montage_compute._tile_shape: carry the reader's reason into the "cannot be read" message.

Run: tests/test_zstack_shared_helpers.py, test_zstack_readers_read_one_plane, test_track_step, test_zstack_tracking_reads,
test_tracking_bundle, test_nanowell_pattern_record, test_nanowell_preview, the full_montage tests, test_guards_bite and
the guard family with ALLWELL_TEST_WORKERS=1 scripts/test.sh; ruff. Push origin zstack/h9b; report commit, totals, the
mutation results.
