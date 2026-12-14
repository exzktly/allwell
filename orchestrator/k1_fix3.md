# K1 round 4 (Opus REJECT of zstack/k1 302965317) + user ruling Q114

USER RULING (Q114, 2026-12-14): no tracking run has ever been made with the earlier format, so there is no transition to manage.
STRIP every piece that manages the move from the old tracking-record format:
- the `relinked_from_format` record key (pipeline/tracking.py ~1793/1806 passing it; pipeline/track_tables.py build_record's parameter,
  its docstring at :922/:960, read_record's tolerance), `relink_note` and its callers (review/data/track_store.py ~271 and ~963,
  review/data/track_join.py ~229 and summary's relinked part), tests/test_tracking_relink_is_said.py, the README/ARCHITECTURE text
  about relinking once and the page's sentence.
- any "old format -> relink once" decision itself (a format-version check whose only purpose is to relink records written before K1):
  find it (git log -S relinked_from_format / -S "linked again" on zstack/k1 and its K0 base) and remove it; a record in an unknown format is
  then simply a record the reader refuses like any other malformed record (keep whatever refusal already exists; add no new words).
  If a format version number must stay for other reasons (e.g. field_is_current reuse keys), keep it and say why in your report.
- keep everything else K1 built (3-D tracking, considered_pages/page_of, z_planes = raw depth, the refusal tests).
Reviewer findings that remain after the strip:
- pipeline/track_tables.py docs: the record's optional top-level keys must be described truthfully (the launcher's `not_tracked`,
  pipeline/tracking_launch.py:126-140, is one).
- README_WellViewer.md:2025 "Wells tracked before this was built are linked again once on the next tracked run." goes.
Prove the strip leaves nothing behind: grep for relinked/relink_note/"linked again" in code, tests and docs = no hits. Run the K1 files
(test_zstack_tracking_volume.py and the tracking files the reviewer listed: test_track_tables, test_tracking_join, test_track_step,
test_track_resume, test_reuse_is_keyed_completely, test_tracking_edits_store, test_tracking_edits, test_tracking_return_notice,
test_tracking_edit_path, test_tracking_is_wired_everywhere, test_track_feature_removable) + guard family + ruff.
