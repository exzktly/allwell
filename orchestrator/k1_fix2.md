# K1 round 3 (orchestrator, after round 2 at zstack/k1 66ef0f1a5)

Work on branch zstack/k1 from 66ef0f1a5. Items 1-3 of k1_fix.md are done.

1. User ruling (tracker §8a Q108): RECORD the relink and SAY it after. K1's Files line is extended to pipeline/track_tables.py and
   its schema tests. Add an optional record key (e.g. `relinked_from_format`, the old format number) that the run writes when it
   relinks a well whose record was an older format (pipeline/tracking.py ~1790-1794 is where it relinks and prints the stderr line);
   build_record's exact-key check (_require_exact_keys / _RECORD_KEYS) must accept it as optional, read_record already tolerates
   it. The Tracking page then says, for such a well: "Linked again once because the tracking record's format changed (format N,
   now M); X saved correction(s) applied, Y no longer fit." — counts from track_store's existing EditReport
   (applied / not_applicable / stale; keep the existing 'made on images that have since changed' note for stale). Propose the
   exact words and list them verbatim as needing the user's approval. Test through the real store: a format-1 well relinked with
   two saved edits, one still applicable and one not, records the key, shows the sentence with 1 applied and 1 no longer fit, and
   leaves the *_edits.json unchanged on disk; a well that was never relinked shows no such sentence. Each must fail with an
   AssertionError when the key is not written / not read (break-it each and report).
2. Round 2's refusal tests (b) a frame of another shape and (c) a raw member of another shape than its labels: with the check
   disabled they fail with np.stack's ValueError, not an AssertionError. Make each test assert the FieldSkipped and its message
   (e.g. pytest.raises(FieldSkipped, match=<both shapes>)) so that with the check disabled the failure is "DID NOT RAISE" /
   an assertion naming the missing refusal. Re-run both break-its and report.
3. Break-it for the z_planes test (round 2 ran none): set z_planes from the label depth and report the failure.

Report: commits, tests run (ALLWELL_TEST_WORKERS=1 scripts/test.sh, files only), each break-it and the test it failed, new user-visible words verbatim.
