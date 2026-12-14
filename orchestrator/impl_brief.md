# Brief for a Z-stack row implementer

You implement one row of the Z-stack tracker in the All-Well repository. You are in your own git worktree,
made from the integration branch `claude/kind-hypatia-zqnzam`.

1. First: `git checkout -b zstack/<your row id, lowercase>` in your worktree, and check `git log -1` is the
   integration branch's commit named in your task (if not, `git merge --no-edit <that commit>` first).
2. Read, in this order: /home/user/allwell/CLAUDE.md (all of it, especially §2 on running tests, §4, §5, §7.7, §7.8);
   the tracker `_Docs/Markdowns/Z_STACK_TRACKER.md` §10.0 (the **Implementer** rules — follow every one), §10.1
   (shared names), §10.2, the preamble "How sections 10.3 to 10.14 were written", your row's specification
   (`#### <row id> —` heading, in §10.3 onward), §10.15 for its names, §10.16 for its contradictions, and the §2/§6/
   §8/§8a parts it cites. Then the code it names. Where the specification and the current code disagree, stop and
   report rather than improvise; where it and a §7 row disagree, the specification governs.
3. Implement the row on your branch, one commit, full-prose message ending with:
   Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
   Claude-Session: https://claude.ai/code/session_012qFvb5fYpGtEmFmfb11pUm
   Do not edit the tracker. Do not push. Never run a whole lane; run tests only via
   `ALLWELL_TEST_WORKERS=1 scripts/test.sh <files>`. Never raise a budget or ratchet.
4. Do the row's **Break it** edit, watch the named test fail with the AssertionError the spec states, undo it.
5. Final reply: branch name and commit sha; files changed; each test file with its pass/fail count on that commit
   (the row's own files, the guard family as a set, `ruff check .`); the Break-it failure message verbatim; anything
   the specification got wrong or names it needed that §10.1/§10.15 do not rule.

**No duplicated logic (user rule).** Before writing any helper, search the tree for one that already does the job —
search for the concept, not only a name (`git grep` the record key, the tifffile call, the sentence, the numbering
rule). The Z-stack work already has shared homes: `pipeline/zstack.py` (open/read/reduce/write a stack, page counts,
focus), `pipeline/io.load_2d_reduced`, `pipeline/zstack_record.py` (the run's z block, kept planes, settings words),
`util/acquisition_record.py` (`dataset_z`, the record's Z), `review/data/frame_load.read_for_field`,
`review/domain/z_view.py` (ZView/ZRead, chip and note text), `review/data/dataset_dims.py` (source numbering),
`datasets/core/dataset_paths.py` (dataset Z summary). Call those; extend one when it lacks something; never copy a
few lines of one into your module. If two places need the same new logic, put it in one place both call. Name
every reuse decision in your report.

## Never copy whole files across bases (added after two reverts)
Twice a worker's commit silently reverted merged rows (E7's eee9cb10d, P21's 9726003a9): its worktree was built on an older base
and whole files were copied or committed over the newer tree. Before every commit, run `git diff origin/zstack/pr-next --stat`
(after merging pr-next into your branch) and check that it lists only files your row touches; any other file in that list is a
revert and must be undone before committing. Never `cp` a file from another checkout; bring changes as hunks or by merge.
