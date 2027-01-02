# Hand-off for row A28

Built 2027-01-02T08:45:15Z from branch `claude/quality-a-gating-2` at `18585ad165cba9863456f3e5b33cc6f5f8e58d0f`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A28 | Closing the window while a Datasets tool runs can abort the process | A25 | open | Read, not run: `ToolController.shutdown` waits 2 s, then logs that a crash may follow; the desk layout asks for no confirmation. |

## The last commits on this branch

- 18585ad16 Give the curation projection's frame helper a name no test uses
- 9abf2eb07 Merge the integration branch into batch a-gating-2
- 7a2d30e2f Merge batch a21 of the quality tracker
- 31b31ffaa Add tracker row A30: a gating pass changes widgets from its worker thread
- a3fa035e9 A27: a cancelled gating pass writes no hand exclusion onto a frame
- 21f29b597 Add tracker row A29 and record A11's first review
- c969b7026 Merge batch a-gating of the quality tracker
- 17db7d986 Merge the gating batch into batch a21
- 4aea8c012 Record batch a21's acceptance and two test gaps in the tracker
- 4ea2dfad6 Record the three merged batches in the tracker
- 4efc95930 Merge the integration branch into the gating batch
- 4dffeee94 Merge batches a12, a17 and a-review of the quality tracker
- af89925d6 Add tracker rows A27 and A28 from the review of the gating batch
- d94e15326 Close the review's findings on the typed save and the text-decided outcomes
- 10c231bf8 A25: quitting with a thread still running ends the process, not aborts it

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
