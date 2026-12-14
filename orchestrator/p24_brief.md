# P24 — lane selection follows imports between test files of a lane

Found by the E7 reviewer (harness gap, not E7's): scripts/lane_needed.py::reach_all (~lines 810-817) stops walking when it reaches a file
that is itself in a roster, so a lane test that imports another test module (or a helper inside one) is never selected when what it reaches
through that import changes. Measured on a scratch branch with `python scripts/lane_needed.py public-data --files`:
- changing MATCHED_3D or _matched's 0.5 threshold in tests/test_zstack_public_classical_seeding.py selects only that file, not
  tests/test_zstack_public_volume.py, which imports both;
- a real change to pipeline/classical_segment.py::_foreground selects cho, classical_seeding and ome — not volume, which reaches
  process_microscopy.py only through `_Plate` imported from tests/test_zstack_public_cho.py;
- E6's tracking test and the fetch test have the same gap.
Base: origin/zstack/pr-next. Branch: zstack/p24.

Do:
1. Reproduce with lane_needed.py on scratch commits (as above), for public-data and for the other lanes (nanowell-e2e, nanowell-features,
   remote, fast): find every test file that imports from another test file and check whether selection follows it.
2. Fix reach_all (and whatever builds the import graph) so a test file is reached when anything it imports — including another test
   module or a name defined in one — is reached; keep the rule that a test file which itself changed is selected. Do not widen selection
   beyond that (no 'select everything that imports anything').
3. Tests in the file(s) that already test lane_needed (find them: grep lane_needed tests/), using its existing fixture style: a temp repo
   where test B imports from test A and A's helper imports a source module; changing the source module selects A and B; changing only A's
   constant selects A and B; changing an unrelated module selects neither. Break it: restore the early stop and show the AssertionError.
4. Docs: CLAUDE.md §2 says what reaches a file ("when a changed definition reaches it through the names each importer actually takes ...
   test helpers such as tests/_fake_remote.py included") — do NOT edit CLAUDE.md; update ARCHITECTURE.md's lane-selection paragraph (§10.x)
   to state that test modules imported by other tests are followed too.
This is a harness change, so it runs whole lanes in CI; locally run the lane_needed tests, test_the_lanes_combine.py,
test_the_fast_lane_stays_fast.py, the guard family as a set, ruff. ALLWELL_TEST_WORKERS=1; never a whole lane.
Follow /tmp/claude-0/s/965629431244/scratchpad/impl_brief.md for everything else.
