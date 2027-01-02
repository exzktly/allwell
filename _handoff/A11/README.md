# Hand-off for row A11

Built 2027-01-02T08:46:34Z from branch `claude/quality-a11` at `dd8d2d8896f4a3188713c379a7c3e18f771a0a6f`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A11 | A remote folder is passed to rsync unquoted, and rsync older than 3.2.4 lets the remote shell split it | A5 | review | Reproduced with rsync 2.6.9, 3.0.9, 3.1.3, 3.2.3 (upstream and Debian 11's), 3.2.4 to 3.2.7 and 3.4.1 (upstream sources built in the scratch folder) through a local stand-in for ssh: below 3.2.4 a space splits the path and `$(touch stray)` ran on the host side; from 3.2.4 a space and `;` are safe but a backtick, a newline and `[...]` still are not. All 13 places now call `remote_transport.rsync_remote` (backslash escapes; `--old-args` from 3.2.4, `--no-s` on 3.0 to 3.2.3, also for a `~` path), measured on each version with 31 folder names, upload, file and folder pulls. `tests/test_rsync_remote_paths.py` holds the words and that no rsync command names a remote path another way; the container has no rsync, so no test transfers. openrsync was not measured. The six follow-ups from A5's review are done: the guard fails on templates filled by name and follows every part of `posixpath.join`, and 182 of its 182 noticed calls name the file that lost its quoting (142 before). After the first review: a re-anchored nanowell CSV is pulled by its real name (a `my plate` prefix had handed the `*_<well>` pattern to rsync), a failed `--version` probe is not cached, an `sbatch` answer with a number on a line keeps its record, and `~` after the start and a leading `:` are dealt with. Not covered: rsync below 3.0 refuses several `host:path` sources in one command, as before, so the tracking pull of two or more files fails there. |
| A11 | **Resume produces a partial block, and the block says so** | `done` | the quality rides in the checkpoint file with the records | Better than partial: a resumed well is measured as completely as one that ran straight through, because the two are stored together and resumed together. The partial case that remains is a well that **failed** or aborted part way, and `measured_of` is the number of FOV-groups the well HAS rather than the number that produced a measurement. `test_a_well_whose_groups_failed_declares_the_shortfall`; mutation to `measured_of=len(quality_fields)` fails two tests |
| A11 | **Range text "A:B" parsed** | `pipeline/zstack_record.py:36` `parse_range` (the one parser) · `pipeline/zstack_record.py:412` (`[int(p) for p in str(rng).split(":")]`) · `review/features/home/collect.py:732` (`split(":")`) | P1 · P13/P17 · P5 | DIFFER on bad input (read): the two inline splits raise or misread a value `parse_range` would refuse with its sentence | `parse_range` | ~5 |

## The last commits on this branch

- dd8d2d889 Merge the integration branch into batch a11
- f5f5066fb Record that batch a-gating-2's last commit is already merged
- ad1a45cc0 Merge batch a-gating-2 of the quality tracker
- 18585ad16 Give the curation projection's frame helper a name no test uses
- ec6915f88 Merge batch a-gating-2 into batch a11
- 75be8f96b Record A11's acceptance and its follow-ups in the tracker
- 1b00a991c Give the spawn harness an rsync version, now that a ~ path asks for it
- 9abf2eb07 Merge the integration branch into batch a-gating-2
- 7a2d30e2f Merge batch a21 of the quality tracker
- 874bbb3cb Fix the review findings on the rsync escaping
- 31b31ffaa Add tracker row A30: a gating pass changes widgets from its worker thread
- a3fa035e9 A27: a cancelled gating pass writes no hand exclusion onto a frame
- 21f29b597 Add tracker row A29 and record A11's first review
- 8f7d2d0b9 Give the listing stub's host the alias its glob names
- c969b7026 Merge batch a-gating of the quality tracker

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
