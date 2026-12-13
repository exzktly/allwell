# V12b round 2 (review: ACCEPT WITH SMALL FIXES of zstack/v12b a41b548ef, base zstack/v4 e66104824)
Work on zstack/v12b (fetch; commit on top; push).
1. services/remote_finished_wells.finished_here (lines ~93-138) treats a well as finished locally from its CSV + settings
   marker + seal and never asks for <well>_out.zip, while the pipeline's own well_skip.finished_output requires the
   archive since V4 (one definition of finished; tests/test_one_definition_of_a_finished_well.py is the guard family for
   this — read it). Make finished_here require the archive too on a run that writes one (every run does since V4), so a
   remote re-run with the old CSV held locally but no archive sends the well again (2-D and volume). Test both. Check
   pipeline_runner._finished_here's callers still behave for a nanowell run (does a nanowell run write <well>_out.zip? if
   not, keep its rule and say so in the docstring).
2. Then narrow the README (~1334) and ARCHITECTURE (~25043) sentence to what holds: a remote Resume or re-run sends such a
   well whole and it gains its masks; a local Resume (incremental) that finds the well's CSV keeps it ("up to date"), and
   Redo it (--force) recomputes it.
3. tests/test_remote_volume_runs.py:217 (…_is_measured_again): also assert the relaunch has no --incremental and an
   --output_dir that is not the old remote_out.
4. ARCHITECTURE: "nothing in services/ reads --z_handling" → "nothing in services/ keys on --z_handling volume" (three
   places read it for the page-0 key). Move the new paragraph out of the gap between "The path, in order:" and its list,
   and wrap it at the file's ~120 characters.
5. Delete the duplicate _opts (line ~160); drop the unused archive= / sealed= parameters (lines ~117, ~132).
6. The manifest closure walk: resolve relative imports (level > 0) or assert there are none. Delete the two root-import
   scans it covers (tests/test_remote_manifest.py:45 and tests/test_remote_runner.py:1986) only if the closure test checks
   everything they check — read both first; if either checks something the closure test does not, keep it and say what.
Run test_remote_volume_runs, test_remote_manifest, test_remote_runner, test_one_definition_of_a_finished_well, the
remote-roster files naming finished_here/_finished_here, the guard family, ruff; ALLWELL_TEST_WORKERS=1. Never spawn
ssh/rsync. Break-it for 1 and 3.
