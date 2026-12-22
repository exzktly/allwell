## Summary

This pull request makes local test runs draw text in the fonts CI draws it in, and fixes the two layout defects that this turned up.

**Why.** The Claude Code web container maps `sans-serif` to Inter, through a fontconfig rule (`/etc/fonts/conf.d/56-prefer-inter.conf`). It also sets `MATPLOTLIBRC=/etc/matplotlib`, whose matplotlibrc draws in Inter. CI's runner has neither, and neither does a user's machine without Inter: both draw in DejaVu Sans, which is wider and taller. Layout tests that measure text kept passing here and failing in CI. #1420 needed a second round of CI for exactly this. CLAUDE.md described a hand-made workaround, which runs seldom used.

**What changes.**

- **`scripts/test.sh`.** Where the container's Inter rule exists, the script builds a copy of the container's fontconfig under `${TMPDIR:-/tmp}/allwell-ci-fonts`, leaving out `56-prefer-inter.conf` and `51-local.conf`. It points `FONTCONFIG_FILE` at that copy and `MATPLOTLIBRC` at an empty matplotlibrc, and says so on stderr.
  - A run that passes `-m` (the full-app and slow-lane files) keeps Inter. The slow-lane workflow installs and prefers Inter, and the phone snapshot baseline was recorded in it.
  - `ALLWELL_SITE_FONTS=1` keeps Inter for any run.
  - A `FONTCONFIG_FILE` of the caller's own is kept, and so is a `MATPLOTLIBRC` other than the container's.
  - On CI and on machines without the rule, nothing changes.
- **Two defects the whole fast lane found in DejaVu.** The two tests that found them are on the UI roster, which CI never runs, so they had only ever been measured in Inter. Both defects are real for any user without Inter.
  - **The track editor's jump row clipped "Orphans · 1"** (85 px for 90 px of text). `widgets/overflow_row.OverflowRow` decided what fits by the ⋯ button's size hint (21 px), while the jump row lays its ⋯ out at a fixed 26 px. The row therefore kept one item too many, and the layout squeezed it.
    - `OverflowRow` now counts the ⋯ at the width its layout gives it, the rule it already applied to every other item.
    - The jump row's ⋯ now keeps its natural width, so all three jumps still fit the 280 px footer in DejaVu.
  - **The Tracking Detail tab scrolled 13 px sideways on the unfolded Duo phone.** The viewer's "Open in Segmentation" row needs 347 px at touch size, in a 350 px viewport with 8 px margins on each side. On a phone the button now reads "In Segmentation". The tooltip and the desk label are unchanged.
- **CLAUDE.md** describes the new default instead of the manual recipe. ARCHITECTURE.md's `OverflowRow` row says how the ⋯ is counted.

## Test plan

All runs are local.

- **The whole fast lane in DejaVu**, before the fixes (at `1b1f4db4c`): 22,040 passed, 2 failed. The failures were the two defects above.
- **The whole fast lane in DejaVu**, after the fixes (at `b94877d79`): **22,042 passed, 46 skipped, 0 failed**.
- **The two tests:**
  - with the fixes reverted, both fail in DejaVu and pass in Inter, which is why they were never caught;
  - with the fixes, both pass in both fonts.
- **The guard family, plus every test file that names the changed widgets:** 2,524 passed in DejaVu. `ruff check .` is clean.
- **The script itself:**
  - `fc-match sans-serif` gives DejaVu Sans;
  - matplotlib's `font.family` is `sans-serif`, read from the empty matplotlibrc;
  - a `-m ""` run keeps Inter.

🤖 Generated with [Claude Code](https://claude.com/claude-code)

https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
