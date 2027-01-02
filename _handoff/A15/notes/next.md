# A15: fourth round, FIRST for the next free fix slot (as soon as the A2/A19 fixer reports)

A15 REJECTED at 45be7ce93 (claude/quality-a-datasets-r3) on one finding; A16 accepted and undisturbed.
review-3-transcript.jsonl. Fixer: that Opus reviewer af485fff138c0dce5, on a new branch claude/quality-a-datasets-r4
from 45be7ce93. The re-review of this small round goes to a46f6f2f8dfcd2deb, which did not write it.

B1: concatenate_compute.py::_join_plate_sources lists dataset 2 as one new plate even when its wells belong to different
   plates of dataset 1, so the added timepoints are pooled: 12 of 96 good fields flagged. Under ruling 5 a dataset-2 well
   that dataset 1's list holds goes on that well's plate; only wells dataset 1 lacks get a new entry. Mirror case too.
   Rewrite test_concatenate_lists_the_added_dataset_as_a_plate_of_its_own, which pins the pooling. Pin `if not ds2_raw:`.
Also: README "stays true when you analyse the merged plate again" holds only for the same output folder; a malformed list
is ignored silently (log it); `held.get(well_key(label), [])` in narrow_block has no test (an A1 record under A01).
