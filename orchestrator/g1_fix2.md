# G1 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/g1 31aa8c890)

Merge origin/claude/kind-hypatia-zqnzam into zstack/g1 first. ALLWELL_TEST_WORKERS=1, scripts/test.sh only, no whole
lane, no git checkout/reset in mutation proofs.

1. REQUIRED. tests/test_zstack_nanowell_geometry.py::test_locating_receives_two_d_geometry_images (~line 261) runs under
   `--z_handling max`, where the measured phase image is already the best-focus plane, so it cannot tell locating's image
   from measuring's: making pipeline/nanowell_run.py `_locating_loader` (~2817) always `return load_phase` leaves it green.
   Parametrise it over `max` and `--z_handling plane --z_plane_index 4`. Prove it: that mutation must fail the plane case
   (reviewer saw `AssertionError: F0 is not its focus plane 1`).
2. Pin the unpinned checks:
   - `nr.locate_timepoint("T0", {}, "A01", stacked, settings)` with a stacked tile raises the tile-naming ValueError (the
     check runs before the record is read). Without the entry check the run dies on numpy's anonymous reshape error —
     prove that by mutation.
   - `register_tiles` on observations whose `fit` is None (so the lattice path is never consulted) with a stack: raises
     from register_tiles' own entry check. Prove by deleting that check.
   - overlap_constraints' checks: a case that reaches them first, if one exists; else say why not.
3. ARCHITECTURE §6.2f says "a tile with no image stays None": true only for an absent key (a None value now raises
   "0-D array"). Say "absent".

Run the row files (test_tile_register, test_zstack_nanowell_geometry, test_nanowell_run) and the guard family; ruff.
Commit, push zstack/g1, hand back with the commit id, the mutations' failure messages and counts.
