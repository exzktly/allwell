A22/A28: second review REJECTED at 123e19230 (Opus reviewer a54e2f7b8636ff873). By the tracker's rule the reviewer itself (Opus) does this fix round, when a builder slot is free; then another Opus reviews. Its findings 1-8, all to be done:
1 BLOCKING run_problems.py:87 / tab.py:268: "Not chosen" must leave only when opening_remote names a server (or the user picks); file gone/empty says so.
2 BLOCKING job_edit.py:227: cancelling a job edit restores "Not chosen".
3 BLOCKING import_loose/apply.py:746: before finish_in_place compare every leftover well folder with its zip (archive_falls_short); short or damaged -> keep mark, name the well.
4 record schema+separator in the mark, say it when they differ. 5 a mark without folder or damaged: removable by a whole finish. 6 can_run when only the move into in/ is left. 7 empty reason for a job whose server is usable. 8 texts, README 13113, A22 row sentence.
