# T3 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/t3 9910f21b2). Items 1-2 of the review go to a new row (R23); here:
1. renderer.py ~803 _decode_frame: `images.array(ref, greyscale=True) if z is None else images.array(..., z=z)` — the
   branches are identical (z defaults to None; the cache key uses z). Collapse to one call with z=z and delete its ALLOWED
   entry. (This edits app code outside T3's tests-only Files line: allowed, one line.)
2. Both liveness tests skip missing files ((REPO_ROOT/path).is_file() and …), so a renamed/deleted entry stays "live"
   for ever (§7.5 #10). Fail on a missing path; add a bite case.
3. Evasions the guard misses: `repo = ctx.state.images; repo.array(ref)`, `self._repo.array(ref)`,
   `ctx.images.repo.array(ref)`, getattr(..., "array")(ref), functools.partial(load_frame_array, ctx)(...), a door call in a
   class body, under async with / match (H7's _scopes walks neither — fix in the shared helper only if it does not break
   H7's guard; else note). Smallest fix: (a) treat `.array(` on any receiver other than np/_np/numpy/pd/pandas as a door
   (today adds zero hits — verify); (b) flag any load of a door name not in a call's function position (partial, aliasing
   to a variable, passing as a callback). Bite cases for each.
4. Caller-level guard: a SHARED_VIEW_SOURCES roster holding
   review/features/image_browser/review_image/renderer.py::z_frame (reads state.image_view.z_view ~678) and
   review/features/smfish/tab_view.py::_smfish_z_of_field (~783); each must satisfy _mentions_shared_view over its own
   nodes, with the same liveness check and one bite case.
5. Docs: ARCHITECTURE §5.6 and the guard docstring say it "cannot see a keyword reached through **kwargs" — it flags such
   a call (the keyword is never named); say that. Note the known limit: a local bound from the shared view on any branch
   satisfies the rule for a door call on another branch.
6. The ALLOWED entries for playground/worker.py::build_reference_fields and review_image/collect.py::_load_arrays_from_refs
   should now name row R23 (not "OPEN FINDING"); R23 removes them.
