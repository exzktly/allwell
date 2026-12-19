# G5 round 2 (Opus REJECT of zstack/g5 07aaedb50) — redesign, not a cut

Work on zstack/g5 from 07aaedb50 (merge origin/zstack/pr-next first). Follow round_brief.md. Row G2 (origin/zstack/g2b) edits
tile_register.py's fused_crop/plane_shifts; stay in the lattice-placement code.

The flat MIN_LATTICE_INLIERS = 20 cut is wrong: it was set on one geometry (4.3 µm/px, 600 px tiles, 172 µm pitch, ~260 sites a
tile, steps of 8–11 lattice vectors). On supported geometries with few sites per FULL tile it removes every lattice constraint and,
with overlap correlation failing, leaves every tile at its stage position — silently. Reviewer's probe
(/tmp/claude-0/-home-user-allwell/d14424ed-93a8-5454-9af6-eff5ec299f1a/scratchpad/probe2.py, output probe2.out), 3×3, 10% overlap,
15 µm jitter, seeds 1–4: 100um 1.3 µm/px 512 px: cut 0 lattice max 0.69–0.74 px → cut 20 recorded max 13–21 px; custom 300/200
2.0 µm/px 600 px: 0.68–1.05 → 8.5–10.5 px; 50um 1.0 µm/px 600 px: 0.76–0.88 → 17–21 px. It also loses the whole-vector warning
for a thin tile past half a pitch (probe3.py / probe3b.py): before, wrong by one vector with 1–4 warnings; after, wrong by 8–40 px
with none.

The error grows with the STEP |n| (lattice vectors between the tiles) times the basis error, not with the inlier count alone.
Build the specification's approach instead of the cut:
1. Remove the flat cut (MIN_LATTICE_INLIERS and its skip).
2. Give each lattice constraint a sigma that grows with |n| × the basis' uncertainty (a per-site basis uncertainty already exists:
   tests/test_tile_register.py::test_a_lattice_uncertainty_shrinks_with_the_number_of_sites_fitted), so a thin fit across a long
   step is weighted down against overlap and neighbours, and a thin fit across a short step still counts.
3. Where a thin tile's own basis is the weak part, read its phase through a basis shared by the well (pooled over the well's
   well-fitted tiles), as the spec proposes; measure whether 2 alone suffices first and say which you needed.
4. Keep choose_step/preferred and the lattice-vs-overlap disagreement check (the whole-vector warning) working for thin tiles.
Tests: the existing 4.3 µm/px plates (every lattice-placed tile within 1 px, seeds 0–9 on both grids as the spec says, or as many as
the test budget allows — say which), PLUS at least the 100um 1.3 µm/px 512 px plate and the 50um 1.0 µm/px 600 px plate from
probe2 (tiles placed by lattice, within 1 px, none left at recorded), PLUS the past-half-a-pitch thin-tile case from probe3 (the
whole-vector warning fires). Report a table like probe2's for before/after. Keep REGISTRATION_SCHEME bumped (4). The skip text in
Registration.skipped reaches no user; fix the recorded tile's note at tile_register.py ~811 if a tile with a thin fit can now
reach it. Nanowell e2e files are slow: ALLWELL_TEST_WORKERS=1, only the files you need; a new test file joins NANOWELL_E2E_FILES.
