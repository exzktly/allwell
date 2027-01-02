# Hand-off for row A9

Built 2027-01-02T08:44:54Z from branch `claude/quality-a-remote` at `dfefe34d86bbe7a2d9cf95456d8c70746dd91ab9`, which is this commit's parent.
The row's brief, the rulings that bind it and the rules for workers are in its tracker under
`_Docs/Markdowns/` on this branch.

## The row as the tracker on this branch states it

| A9 | The OME importer's default experiment name differs from the other importers' |  | review | Measured: the one application caller (`datasets/ome_import/apply.py`) always passes a name, `params.experiment or strip_ome_suffix(src.name)`, so no plate was mislabelled; only a direct call got `"ome"`. The parameter of `explode_ome_tiff` is now required. `tests/test_ome_explode.py` pins that (`DID NOT RAISE TypeError` before) and that two sources converted with a blank name keep their own. |
| A9 | Manifest entries for `pipeline/field_quality.py` **and** `pipeline/stardist_cache.py` | `done` | `services/remote_manifest.py` | `tests/test_remote_manifest.py` |
| A9 | Tile layout test: each tile's registered position relative to the grid must not change between timepoints by a quarter pitch | done | mutation `"ok": not moved` → `"ok": True` fails the tile test |
| A9 | **Cast a reduced float32 frame back to the member's dtype when exact** | `pipeline/tracking.py:579-588`; N2's spec asks for the same (§B) | K0 | n/a | `pipeline/zstack.native_dtype(frame, dtype)` (placed in zstack by H9b; not re-exported from io) | ~8 |

## The last commits on this branch

- dfefe34d8 Set tracker row A5 to review with the evidence of its second round.
- 16e6aca2f Read a configured scratch folder in the checkpoint probe as the pipeline's export does.
- 85f68c7b7 Refuse an ssh alias that reads as an option everywhere it can be saved or used.
- 048733799 Quote the folder in the re-anchored well's listing, and guard every remote listing path.
- 8844fdd52 Require the experiment name in explode_ome_tiff instead of defaulting it to a constant.
- 547e90011 Quote every path the remote shell scripts interpolate, and refuse an ssh alias that reads as an option.
- 2b54d6135 Add the code quality tracker and the scorecard script that measures it
- 52a4b1a97 Version 11.18.1 (#1452)
- 922fea54b Merge pull request #1452 from exzktly/claude/lane-selector-round-2
- 88fd75de6 CLAUDE.md: the lane times as measured on this branch
- 76f9568b3 Two whole-tree guards the narrower runs had not included
- 23ab7e0e8 Close the lane selector tracker
- cf9bc6d24 A version set by hand has a run of its own, and it counts
- feb0db0f2 CI plan job: say what the fast lane really runs, keep each log line one line
- c27b9d193 Merge branch 'claude/lane-l3' into claude/lane-selector-round-2

## What comes next

If the row's State above is `open` or `in progress`, finish its brief. If it is `review`, an agent
that did not build it reviews it with the review brief in the tracker.
