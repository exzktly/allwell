## Summary

This pull request adds a rotatable 3-D view of a Z stack and its whole-volume cell masks: row R18 of the Z-stack tracker, the last of the stage 3 views. Stage 3 itself merged in #1419.

- **The 3-D view window** (`review/features/view_3d/`). Segmentation's band gains a 3-D view button, shown on a dataset with stacks. The track viewer gains one too. The button opens a desk-only window that draws the field's stack as a volume, with the whole-volume cells as surfaces, on OpenGL through vispy.
  - **Selection:** a cell selected elsewhere in the app is picked out in the theme's accent colour. If that cell is in another field, the window stays on its own field and says so. A cell picked in the window becomes the app's focused cell, and the Cell Browser rings it in every tile mode.
  - **Z scale:** the view starts at true scale, and *Z stretch* offers ×1, ×2, ×4 and ×8.
  - **What it refuses, and why:** an unevenly cut volume is refused with the planes it keeps. Channel, Stage and flat field follow the Segmentation page, and a channel with no stack in the field says so rather than drawing another channel.
- **No OpenGL, or a phone.** vispy ships in every build (Q173, against an opt-in profile). Where OpenGL is older than 2.1, or vispy cannot start, the window opens, says why, and points to side views and the cell inspector, and nothing imports vispy. On a phone, the button is not offered and an open window closes.
- **The GL test lane.** `scripts/test.sh --gl` runs the window on real OpenGL (Mesa's llvmpipe under Xvfb). It is a fifth gated roster, `GL_FILES`, and CI runs it when a change reaches it, with `ALLWELL_GL_REQUIRED=1` so that a skip there is a failure. The roster's triggers name the `view_3d` package outright, because the registry reaches it by a string that the import graph cannot follow.
- **Packaging.** vispy and PyOpenGL are in `requirements.txt` and the PyInstaller spec, with the hidden imports and data files vispy needs.
- **Docs.**
  - ARCHITECTURE.md describes the package, its threads and the GL lane.
  - The manual describes the window and what it refuses.
  - CLAUDE.md lists `--gl`, the fifth roster and its timing.
- **The tracker.** R18 is marked done with its evidence. The tracker itself stays, as the record of its 47 deferred rows and of your decisions on them: CLAUDE.md §6.1 deletes a tracker with its last row, and those rows are not closed.

### Not done, recorded in R18's row as follow-ups

- A channel change resets the angle the user turned to.
- The surfaces are ordered around the focused cell as it was when the read started.
- The window does not follow a Stage change made after it opens.
- With both sizes unknown, the scale line names only the Z spacing.
- The track viewer's 3-D button can lag a desk/phone switch until the next scrub.
- No slow-lane app test opens the window.

The eight Mac checks and the Windows checks (Q172, Q175) still need a Mac and a Windows machine, before the window can be relied on there.

## Test plan

- **Reviews.** Two fresh Opus reviews, each on R18 merged with its base, each re-running mutations of every fix.
  - The first (r18rev6) found four blocking defects: a channel race, rings missing on the strip and side tiles, two stale tests, and a closed window that was never freed. All four were fixed.
  - The second (r18rev7) found one: the ring was painted under the side tile's pictures. It was fixed in `5ee8e9a9e`. The new pixel test fails with the ring paint removed, and a new closed-shell test with an open 3-D window fails when the window holds its connection strongly.
- **At `836104a52`** (R18 merged with `main` at `492e6347f`):
  - fast lane, whole: 22,182 passed, 47 skipped, 0 failed;
  - GL lane: 6 passed;
  - every-page, stacks and tracked-volume on desk and phone upright: 16 passed;
  - `ruff check .`: clean.
- **After the ring fix, at `5ee8e9a9e`:** 153 test files covering the guard family, the ratchets, every test of the touched modules and every test that reads the docs: 3,805 passed, 0 failed.
- **Not run:** the whole fast lane at `5ee8e9a9e`, and the slow lane. CI runs the fast lane on this pull request. I'll start the slow lane on this branch.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
