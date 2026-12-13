# T5 round 2 (review: ACCEPT WITH SMALL FIXES of zstack/t5 18b3a91cc)

Merge origin/claude/kind-hypatia-zqnzam into zstack/t5 first. ALLWELL_TEST_WORKERS=1, scripts/test.sh only, no whole
lane, no git checkout/reset in mutation proofs.

1. Share the regexes. `_EXEMPT` and `_WHOLE_TREE` in tests/test_zstack_tests_are_placed.py copy
   tests/test_the_fast_lane_stays_fast.py:486-487 and :498 (and :511 has a full-app variant). Move them into
   tests/_lanes.py as named module constants and use them from both files. The orchestrator permits the small edit to
   tests/test_the_fast_lane_stays_fast.py this needs.
2. `_reaches` (~line 67) over-matches: `name.startswith(prefix)` makes `tests._fake_remote_notes` count as
   `tests._fake_remote`. Allow a bare prefix only for prefixes ending in `_` (e.g. `pipeline.nanowell_`); others match
   exactly or as a dotted parent (`name == p or name.startswith(p + ".")`). Turn the bite case at
   tests/test_guards_bite.py ~8187 ("a prefix of a host's name is still that host", on a variable named `clean`) into a
   clears case.
3. `calls_require` (~line 72) misses `from tests._public_data import require as fetch` then `fetch("cho")`. Resolve the
   local names the ImportFrom binds (aliases too) plus the bare and `<module>.require` forms. Add the alias as a bite case.
4. The guard's docstring (~line 14) says it is a whole-tree guard because it reads through parse_source, contradicting
   the _WHOLE_TREE comment. Reword: it counts as one because its text names python_sources/parsed_sources/root_modules.
5. In _Docs/Markdowns/Z_STACK_TRACKER.md's `#### T5` spec, the "plus `parse_source`" in the whole-tree regex: add one
   sentence that it is left out, and why (four behavioural files parse one named module; none walks the tree).

Prove 2 and 3 by mutation (undo each fix, watch its bite case fail with an AssertionError). Run
tests/test_zstack_tests_are_placed.py, tests/test_guards_bite.py, tests/test_the_fast_lane_stays_fast.py and the guard
family; ruff. Commit, push zstack/t5, hand back with the commit id, the mutations' failure messages and counts.
