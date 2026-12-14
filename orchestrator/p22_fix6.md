# P22 round 6 (Opus REJECT of zstack/p22 544efb92e)
Work on zstack/p22 from 544efb92e. Rules: impl_brief.md. Reviewer scripts: scratchpad/rv22/ (sliver.py, small.py,
faded2.py, fixproto.py, cho.py) — reuse them.

B1 (blocking). h_maxima's crop drops a border-cut nucleus reaching less than h past the band (faded plane 12,
nucleus 7: spacing seeds it, h_maxima leaves it label 0), and a lone object smaller than h anywhere (small.py:
3.2 µm object at D=30). Fix as in rv22/fixproto.py: keep the crop, then give every connected component of
mask[inner] that got no h-maximum one marker at its distance maximum, so h_maxima only ADDS splits; in 3-D the
same for any component with no h-maximum (no crop). Expected: faded plane 12 matched 5 (re-pin 4 -> 5 with an
honest comment: two band nuclei lost under both rules), CHO 01 10/10, CHO 02 8/4, pairs 16/6 unchanged — verify.
Tests: a nucleus cut by the border reaching less than h past the band is labelled under both rules (sliver
geometry, 0.4 and 0.65 µm); a lone object smaller than h is labelled (2-D and 3-D). Mutation: remove the
per-component marker -> both fail with AssertionError. Fix the docstring to say exactly what holds.

Strings (overnight: implement these proposals, list them verbatim for the user's 9am review):
1. CLASSICAL_SEEDS tooltip + README Split paragraph: replace "whatever their size" with "; nuclei much smaller
   than that diameter may stay joined".
2. CLASSICAL_NUCLEUS tooltip first sentence -> "The diameter of the smallest nuclei you need told apart."
   (README the same).
3. CLASSICAL_FOREGROUND tooltip -> "...but where Li's cut would cover more than a fifth of the image the default
   uses Otsu's instead: that catches a sparse field Li floods with background noise, and also a field crowded
   with nuclei, where Otsu loses dim ones; choose Li for crowded fields."
4. Run-log line in run_classical_seeding: no raw key in prose -> "...so touching nuclei are split by minimum
   spacing (5 pixels), as a depth in micrometres cannot be scaled; ..." (state the real px value).
Re-run the guard family as a set after the LAST commit, ruff, the classical test files and
scripts/test.sh --public-data. Report per item with mutation results and every changed string verbatim.
