## 2026-12-31 10:10 UTC: being built by a8ffa63997c402387 (Sonnet) on claude/quality-a11; then an Opus review.
2026-12-31 13:05 UTC: built at 8f7d2d0b9; Opus review going on. Then whole selection, merge. tests/test_rsync_remote_paths.py belongs in REMOTE_FILES (tests/_lanes.py): harness change, separate.

## 2026-12-31: REJECTED once at 8f7d2d0b9. Fix list for the Sonnet builder a8ffa63997c402387 (starts when a fix slot frees), then re-review by Opus a8095788120badd5a
1. BLOCKING. services/remote_fetch_nanowells.py:181 passes run_csv_name's `*_A01.csv` pattern to _rsync_optional on purpose (prefix with a space, quote or /), and it is now escaped: "not pulled (rc=23)", the re-anchored well keeps its older numbers and verification ends incomplete. Pass the real name (f"{remote}/{run.csv_prefix}_{well}.csv.gz"; rsync_remote escapes it) or list first as line 327 does. Test through pull_nanowell_results with prefix `my plate`. Correct the docstring at remote_transport.py:267 ("no caller passes a pattern"); search every caller of run_csv_name.
2. A failed version probe is cached as (0,0,0) for the process, so a rsync >= 3.2.4 gets escaped paths without --old-args and an upload misses its folder silently. Do not cache a failure; tell "could not ask" (timeout, non-zero) from "openrsync answered"; test what is sent then.
3. _forget_answer (remote_hold.py:867): an sbatch wrapper printing a notice and then a job number loses the only record of a submitted job. Keep the record when the answer has a line that is only digits, and say a job may be queued.
4. `:colon` (daemon address), `a=~`, `x=~/y z`: escape every non-leading ~, prefix ./ to a leading ":".
5. RSYNC_PROTECT_ARGS=1 breaks a plain ~/ folder (default staging path) on >= 3.0: add --no-s for ~ paths too, or make docstring and ARCHITECTURE say it is not dealt with. Prefer adding it.
6. README: a leading `~/` is expanded (not `~user`). Put the option before the sources (POSIXLY_CORRECT).
7. Tests for the survivors: trailing "/" of the code-sync target; errors/ keeping its slash and alias (remote_fetch.py:1546); the bandwidth probe's alias (remote_bootstrap.py:1387); a non-zero exit of the version probe.
Row A29 has the reviewer's three older findings: leave them.
2026-12-31: fix round started by a8ffa63997c402387.
2026-12-31 14:00 UTC: fix round done at 1b00a991c; re-review by a8095788120badd5a.
ACCEPTED at 1b00a991c. Merge with a-gating-2, resumed selection, then merge.
