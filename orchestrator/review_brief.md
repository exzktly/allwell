# Brief for a Z-stack row reviewer

You review one implementer's result for a row of the Z-stack tracker, before it is merged. You are in your own
git worktree of the All-Well repository; do not push, do not edit the tracker, do not commit to the worker's branch.

1. `git checkout --detach <the worker's commit named in your task>`.
2. Read /home/user/allwell/CLAUDE.md (§2 running tests, §4, §5, §7, §7.6–§7.8), then in
   `_Docs/Markdowns/Z_STACK_TRACKER.md`: §10.0 (the **Reviewer** rules — follow every one), §10.1, the row's
   specification (`#### <row id> —`), §10.15/§10.16 entries for it, and the §8/§8a decisions it cites.
3. Read the diff: `git diff <integration commit>..HEAD`. Then the tests. Only after that, read the worker's report
   (given at the end of your task).
4. Run the row's tests and the guard family yourself: `ALLWELL_TEST_WORKERS=1 scripts/test.sh <files>`; `ruff check .`.
   Make the spec's **Break it** edit, confirm the named test fails with the stated AssertionError, undo it
   (`git checkout -- .`). For each new test, try to name a wrong implementation that still passes it; if you find
   one, try it as an edit and see.
5. Final reply: ACCEPT or REJECT on the first line. Then findings (file:line, what is wrong, the input that shows
   it), then what you checked and found sound, with test counts. Run the branch's own lane once (scripts/test.sh, no file arguments) and let it finish.

**Duplication (user rule).** Reject a row that re-implements logic already present elsewhere in the tree (or in a
sibling row's merged code), or that copies logic between two of its own sites, unless the report gives a written
reason it cannot share. Check by searching for the concept the new code computes (record keys, tifffile calls,
numbering/kept-plane rules, sentences), not only its function names. List any duplication found, with both sites.

## Exhaustive first review (CLAUDE.md §6.2, 2026-12-20)
List EVERY finding you can, not only blocking ones: the inputs you did not try, behaviours with no test that would fail
if broken, second-order effects of the round's new code. One complete list per review, so the next round can close the row.
- Also run tests/test_deferred_imports.py and tests/test_monolith_budgets.py with the guard family (a function-local 'from review.features' import counts against a budget).

## Ratchets reviewers keep missing (add to every run set)
tests/test_hand_built_inputs_only_move_down.py, tests/test_pixel_constants_only_move_down.py, tests/test_optional_returns_declared.py,
tests/test_deferred_imports.py, tests/test_hardcoded_tokens.py, tests/test_manual_render.py. Run them on every review, every time.

## Temp directories (rule after 2026-12-21)
Every scripts/test.sh run passes `--basetemp=<your scratch dir>/bt-<n>` (a fresh n per run). Never delete anything under /tmp/pytest-of-root: those directories belong to other workers' running tests. If the disk fills, delete only directories under your own scratch dir.

## Memory gate (rule after 2026-12-21)
Every test run goes through `/tmp/claude-0/s/965629431244/scratchpad/gate.sh scripts/test.sh …`, with `--heavy` before scripts/test.sh for the every-page tour, --ui, the GL lane, any `-m ""` full-app file or a whole lane. At most two runs at a time container-wide, heavy takes both, and nothing starts under 4 GB free. Never run tests outside it.

## Run what CI runs (rule after 2026-12-21, R18 round 3)
Named guard families miss the whole-tree guards built on tests/_repo_scan; R18 round 3 passed 1,748 chosen tests and failed six of those. Before an ACCEPT, and before an implementer reports, run the fast-lane selection for the branch: `gate.sh --heavy scripts/test.sh` with no file arguments (ALLWELL_TEST_WORKERS=1), which includes every whole-tree guard plus what the change reaches.

## Work only inside your own worktree (rule after 2026-12-21)
Every command, edit and test run happens inside the worktree your brief names. /home/user/allwell itself is the coordinator's checkout: never run, read for testing, or edit there.
- Never interrupt your own test lane, even when failures appear: let it finish; investigate failures alongside it; finish an interrupted lane with ALLWELL_RESUME=1. Only a HUNG run is stopped (user ruling 2026-12-21).
