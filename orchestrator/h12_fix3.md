# H12 round 3 (review: ACCEPT WITH SMALL FIXES of zstack/h12 ac6a157b0)

1. Segmentation keeps a usable Z bar after a swap to a dataset whose z block the frame reader refuses
   (e.g. {"handling":"volume","planes_total":5}). In refresh_review_image_ctx
   (review/features/image_browser/review_image/renderer.py ~366-374) the except branch around z_frame hides the chip
   but never calls sync_z_bar, so the bar keeps its earlier visible+enabled state. Fix: in that except, sync the bar
   to a non-stacks state the same way smFISH does (tab_view.py ~785-788, sync_z_bar(stacks=False, ...)) — via the
   shared viewer Z step, not a hand bar.hide(). Add a test through the real build_review_image_panel that shows
   PLANE_RUN first (bar visible, enabled), then swaps pipeline_info to the volume block, invalidates, refreshes, and
   asserts bar.isHidden(). Prove it fails without the fix.
2. The smFISH "no z block" test does not test a missing z block: by the time z_field reads it, pipeline_info["z"] is
   {'handling': None}. Find what adds it on load; make the dataset truly have no z block (or, if the load always adds
   it, rename the test to say "no handling recorded" and say why in its docstring). Then apply the mutant
   `stacks = depth > 1 or bool(pipeline_info.get('z'))` to smFISH alone and report whether the test fails.
3. ARCHITECTURE.md ~24588: the inserted clause ", and a `z` block the frame reader refuses leaves all three viewers …"
   broke the sentence listing zbar_view.py's verbs. Move it into a sentence of its own. With fix 1 the claim is true
   for all three viewers; check it is.
