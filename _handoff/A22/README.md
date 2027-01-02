# Hand-off for row A22

Built 2027-01-02T08:47:26Z from branch `claude/quality-a22` at `123e19230713c983cd291befe2326d08627f1e07`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A22 | Four messages are untrue for a server left out of `remotes.toml` | A5 | review | Reproduced at `ec81de571` with one good and one left-out entry in both orders: `Unknown place to run 'bad'. Available: this computer, good.`, `Unknown saved connection 'bad'. Available: good.`, *Run on* reading `Local` with no line after a reload, and `allwell-remote` and the probe saying none is configured. Each now says A5's sentence; *Run on* keeps the server and the line under Run says why before Run is pressed, also for an entry that changes while the app is open; a saved job, a queued run, the MCP window and a request naming no place do the same; the job-closed line needs a submitted job (a refused launch and a full cache hit submit none). `tests/test_a_left_out_server_is_said_to_be_left_out.py` and new cases in `tests/test_a_remote_run_says_how_it_ended.py` and `tests/test_remote_spawn_phases.py`. Not changed: a server deleted from the file still goes to `Local` on the next Manage Remotes reload. A server deleted from the file, and a file unreadable at start, no longer fall to Local. |
| A22 | **UX review against the rendered PNGs** | `done` | subagent, measuring the pixels rather than reading the code | fifteen findings, one blocking. Rows A22a–A22j |
| A22 | **"Measured" read → `acquisition=True, kept=…`** | `review/data/frame_load.py:621` (`kept=source_planes(ctx)[0]`) · `review/features/nanowell/image_compute.py:436` (`kept=data.z_kept`, from collect's A1 copy) | P13/P17 · R11 | DIFFER through A1 (run): the two `kept` values come from two normalisations that disagree on the record above | one `frame_load.measured_read(read, ctx)` over A1's single `kept` | ~6 |

## The last commits on this branch

- 123e19230 Give the tests that run on a server an entry for it, and list the stopped-zip sentences
- 31caf9b4b Finish a stopped in-place zip from the app; never switch Run on to Local
- 68077e027 Keep the stand-in workers and the complexity ratchet in step with held job threads
- 588a08214 Closing while a Datasets job runs asks first, and leaves no output that looks whole
- 95fdb346a A server left out of remotes.toml is said to be left out, and is not run elsewhere
- ec81de571 Merge batches a-report and c9: load reports and gating messages that stay true, and declared run state in Analyze
- 377f7d169 Record how this work overlaps with the inspector branch
- d4329290e Merge batch b1b: read declared state fields directly in Review outside its features
- 9e6e22164 Record the acceptance of A33 and the combined run that is next
- 9586baa4c Merge batch c9 into a-report
- 682368374 Merge batch b1b into a-report
- da1b12898 A33: an edit after the file came and went, or after a reset without it, is not called saved
- e996866aa Record the A33 fix round and the start of batch a18
- adf2e7355 Hold a gate edit the file refuses, and say every edit that is not saved
- 24577953e Record the acceptance of C9 and hand its leftovers to B2 and D3

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
