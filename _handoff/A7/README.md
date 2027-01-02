# Hand-off for row A7

Built 2027-01-02T08:46:31Z from branch `claude/quality-a-pipeline` at `4af34356f4d205f4018e08b307f05d8693b409b4`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A7 | `_process_groups_in_worker` declares two return values and returns four |  | review | Annotation and docstring now name the four values returned; the one caller (`process_well_zip_task`) unpacks four. No new test (the row needs none). |
| A7 | Hold the pre-correction arrays for the focus metric, given `_correct_image_group` rewrites in place | `declined`, retired by §D.2-1b | `process_microscopy._load_image_group` still holds them for `dyn_range` | **This row's premise is gone.** It was true of the frame-level metric: a correction reshapes local variance, which is the whole of what a whole-image focus statistic reads, so the metric had to be taken before one ran. `edge_focus` measures the width of the intensity transition at a nucleus's own boundary, which a flat-field division and a background subtraction do not change — the same property that makes it comparable between plates — and it needs the segmentation, so it is measured on the corrected frame the labels came from. Caught by reconciling the rows against the tree rather than against each other (§6.1 #6): `_load_image_group`'s own docstring was still asserting the retired reason, four lines from code that no longer does it |
| A7 | Sidecar `<well>_identity.json` with input digest; stale sidecar reads `not_checked` | done | `test_the_sidecar_is_written_read_and_goes_stale_with_its_tables` (mutation: disabling the digest check fails it) |
| A7 | Custom cell diameter / a plate format beyond 100 µm and 50 µm | `pipeline/nanowell_run.py`, `analyze/domain/nanowell_fields.py`, `analyze/nanowell_section.py` | `done` | `--nanowell_format custom` with `--nanowell_diameter_um` and `--nanowell_pitch_um` (`NanowellSettings.custom`, keyed only for custom, so known formats keep their reuse key). The form's *Custom size* shows the two fields; validation refuses a missing one and nanowells that would touch. CLI test (custom with the 100 µm geometry reads the array as 100 µm does), form tests (shown, sent, not sent for a known format, refused, restored) |
| A7 | **Max/mean over a set of pages** | `pipeline/zstack.py:466` `reduce_stack` · `review/data/zip_members.py:372` `_reduce_planes` (its docstring says "the arithmetic is reduce_stack's") | S1 · R1 | Agree today (read) | `reduce_stack` takes an explicit page list, or a `zstack._reduce_pages(stack, kind, pages)` that both call | ~15 |

## The last commits on this branch

- 4af34356f Return row A4 to review with the findings of its first review answered.
- f04c2ad8b Test that the pre-flight strip and the report cover quote the uncorrected-frame sentence, and only then.
- 2f4bee958 State the uncorrected-frame record accurately in the manual, the architecture map and the docstrings.
- d9fb0032d Bump the FOV checkpoint schema so a field saved without the uncorrected record is measured again.
- 8ac0f7963 Record the flat-field a disabled channel loses in combined empty-well mode, and pin the record's threading, totals and process hand-off.
- 44f60cf9e Record which channels a run could not correct
- f9a76410a Write an uncomputed region area as NaN, not zero
- baedaa428 Name every argument the volume path is given
- 8a9704d72 Hold the segmented-FOV label per thread
- f70026f5c Correct the return annotation of the per-well group loop to its four values
- 2b54d6135 Add the code quality tracker and the scorecard script that measures it
- 52a4b1a97 Version 11.18.1 (#1452)
- 922fea54b Merge pull request #1452 from exzktly/claude/lane-selector-round-2
- 88fd75de6 CLAUDE.md: the lane times as measured on this branch
- 76f9568b3 Two whole-tree guards the narrower runs had not included

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
